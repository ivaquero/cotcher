"""Tuning parameters for the matching algorithm, loaded from TOML in ``config/``.

Two files cooperate here. ``config/defaults.toml`` is the pristine baseline — it
holds every value the heuristic can read and is what :data:`DEFAULT_PARAMS` is
loaded from at import. ``config/matcher_params.toml`` is the editable override:
it is merged on top of the baseline, so a tuning session adds only the keys it
wants to change (the shipped copy is empty, meaning "no overrides"). A frozen
build also looks for ``config/matcher_params.toml`` beside the executable, so a
released app can be re-tuned without a rebuild.

The override is merged with :func:`_merge`, which walks the baseline structure
and accepts an override only where its shape matches: a missing override file,
malformed TOML or a wrong-typed value all fall back to the baseline value for
that key, and each rejection is logged under ``cotcher.params`` so it lands in
``cotcher.log``. The baseline is treated as mandatory infrastructure — if
``config/defaults.toml`` is missing or unreadable the loader raises, because
there is no safe fallback and a build that forgot to bundle it must fail loudly
rather than match on half-set numbers.
"""

import contextlib
import logging
import os
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from paths import resolve_asset_path

CONFIG_DIR_NAME = "config"
DEFAULTS_FILENAME = "defaults.toml"
MATCHER_PARAMS_FILENAME = "matcher_params.toml"

logger = logging.getLogger("cotcher.params")

# The baseline always comes from the bundle / source tree, never a user drop-in:
# it is the reference the override is validated against, so it must stay stable.
CONFIG_DIR = Path(resolve_asset_path(CONFIG_DIR_NAME))
DEFAULT_PARAMS_FILE = CONFIG_DIR / DEFAULTS_FILENAME


def _bootstrap_logging() -> None:
    """Install cotcher's rotating log handler when there is no console to warn on.

    ``config/defaults.toml`` is read at import time, before ``main()`` calls
    :func:`config.configure_logging`. A PyInstaller ``--windowed`` build sets
    ``sys.stderr`` to ``None``, so ``logging.lastResort`` has nowhere to write
    and a baseline-load failure would vanish without a trace — the
    ``RuntimeError`` alone surfaces to the user as an app that just does not
    open. Call this from the failure paths only, and only when stderr really is
    unavailable, so normal source runs (with a console) and unit tests (where
    stderr is captured but non-None) keep going without creating a log file.
    The lazy ``config`` import keeps params.py independent of the application
    config layer at rest; the re-entry guard lives in ``configure_logging``.
    """
    if sys.stderr is not None or logging.getLogger("cotcher").handlers:
        return
    # Anything that fails here must not add a second exception on top of the
    # underlying baseline/override failure the caller is about to log.
    with contextlib.suppress(Exception):
        from config import configure_logging

        configure_logging()


@dataclass(frozen=True)
class ScoringWeights:
    """The ratio / WRatio / partial_ratio blend one scoring stage uses.

    Two instances exist: the refine stage tolerates partial overlap, the merge
    stage damps that bias further by weighting ``ratio`` higher and ``partial``
    lower.
    """

    ratio: float
    weighted: float
    partial: float


def _parse(path: Path, label: str, required: bool = False) -> dict | None:
    """Read a TOML table; log failures and honour ``required``."""
    try:
        source = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        _bootstrap_logging()
        logger.error("Failed to read %s file %s: %s", label, path, error)
        if required:
            raise RuntimeError(
                f"Required matcher defaults file {path} is unreadable"
            ) from error
        return None
    if not isinstance(source, dict):
        _bootstrap_logging()
        logger.error("%s file %s is not a TOML table: %r", label.title(), path, source)
        if required:
            raise TypeError(f"Matcher defaults file {path} must contain a TOML table")
        return None
    return source


def _load_default_params(path: Path = DEFAULT_PARAMS_FILE) -> dict[str, Any]:
    """Read the baseline tree from ``config/defaults.toml``.

    The baseline is required: there is no inline copy to fall back on, so an
    unreadable or malformed file raises instead of letting the app run with an
    incomplete set of numbers.
    """
    source = _parse(path, "defaults", required=True)
    assert source is not None
    return source


# Loaded once at import; DEFAULT_PARAMS is the base the override merges onto and
# the structure _merge validates against.
DEFAULT_PARAMS: dict[str, Any] = _load_default_params()


def params_file_path() -> Path:
    """Locate the override ``matcher_params.toml``: bundled, or beside the exe.

    Mirrors :func:`config.config_file_path` — under a frozen build the copy in
    ``<exe>/config/`` wins, so a released app can be re-tuned without unpacking
    the onefile archive; otherwise the bundled / source-tree copy under
    ``config/`` is used.
    """
    if getattr(sys, "frozen", False):
        beside = Path(sys.executable).parent / CONFIG_DIR_NAME / MATCHER_PARAMS_FILENAME
        if beside.is_file():
            return beside
    return Path(
        resolve_asset_path(os.path.join(CONFIG_DIR_NAME, MATCHER_PARAMS_FILENAME))
    )


def _is_compatible(default: Any, value: Any) -> bool:
    """Whether ``value`` may stand in for ``default`` without further checks."""
    if isinstance(default, bool):
        return isinstance(value, bool)
    if isinstance(default, int):
        # bool subclasses int: exclude it or true / false quietly become 1 / 0.
        return isinstance(value, int) and not isinstance(value, bool)
    if isinstance(default, float):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if isinstance(default, str):
        return isinstance(value, str)
    if isinstance(default, list):
        # Every list-valued parameter is a set of single-character strings
        # (apostrophe forms). Reject the empty list so the tokenizer cannot end
        # up with no valid characters.
        return (
            isinstance(value, list)
            and len(value) > 0
            and all(isinstance(char, str) and len(char) == 1 for char in value)
        )
    return False


def _coerce(default: Any, value: Any) -> Any:
    """Cast an int up to a float when the default is float, so math stays uniform."""
    if isinstance(default, float) and isinstance(value, int):
        return float(value)
    return value


# Keys that must never be zero or negative. They are divisors, scales or counts
# consumed deep inside a match; a perfectly legal TOML ``0`` used to raise
# ZeroDivisionError (or silently disable the sweep) long after the merge, with
# no clue which override caused it. Clamp here, where the key is still known.
_MINIMUM_VALUES: dict[str, float] = {
    "stride_divisor": 1.0,
    "step_divisor": 1.0,
    "length_step_divisor": 1.0,
    "backtrack_divisor": 1.0,
    "length_tolerance_divisor": 1.0,
    "span_multiplier": 1.0,
    "candidates_per_core": 1.0,
    "percent_scale": 1.0,
    "max_candidates": 1.0,
    "min_candidates": 1.0,
}


def _apply_minimum(default: Any, value: Any, path: str) -> Any:
    """Raise a value to its documented minimum, logging the correction."""
    minimum = _MINIMUM_VALUES.get(path.rsplit(".", 1)[-1])
    if minimum is None or value >= minimum:
        return value
    logger.warning(
        "Params %s = %r is below the minimum %r; using %r",
        path,
        value,
        minimum,
        minimum,
    )
    return int(minimum) if isinstance(default, int) else float(minimum)


def _merge(default: Any, override: Any, path: str) -> Any:
    """Recursively overlay ``override`` onto ``default``, logging every rejection."""
    if isinstance(default, dict):
        if override is not None and not isinstance(override, dict):
            logger.warning(
                "Params %s is not a table: %r; using defaults",
                path or "<root>",
                override,
            )
        sub = override if isinstance(override, dict) else {}
        # A mistyped key is dropped by the walk below; say so, or a tuning
        # session silently edits a key nothing reads.
        for key in sub:
            if key not in default:
                logger.warning(
                    "Params %s has unknown key %r; ignored",
                    f"{path}.{key}" if path else key,
                    key,
                )
        merged: dict[str, Any] = {}
        for key, sub_default in default.items():
            child_path = f"{path}.{key}" if path else key
            if key in sub:
                merged[key] = _merge(sub_default, sub[key], child_path)
            else:
                merged[key] = sub_default
        return merged

    if not _is_compatible(default, override):
        logger.warning(
            "Params %s has unexpected value: %r; using %r", path, override, default
        )
        return default
    return _apply_minimum(default, _coerce(default, override), path)


def _read_source(path: Path) -> dict[str, Any]:
    """Parse the override TOML file. Every failure degrades to an empty dict."""
    if not path.is_file():
        _bootstrap_logging()
        logger.warning("Override file not found at %s, using baseline defaults", path)
        return {}
    return _parse(path, "override") or {}


def load_matcher_params() -> dict[str, Any]:
    """Merge the override onto :data:`DEFAULT_PARAMS`; the result is always total."""
    return _merge(DEFAULT_PARAMS, _read_source(params_file_path()), "")


# Load once at import so the module-level UPPER_CASE bindings below stay in
# sync with the TOML without a filesystem hit per matcher call.
_MATCHER_PARAMS = load_matcher_params()

_WINDOW = _MATCHER_PARAMS["window"]
_CONTEXT = _MATCHER_PARAMS["context"]
_COARSE = _MATCHER_PARAMS["coarse"]
_REFINE = _MATCHER_PARAMS["refine"]
_SCORING = _MATCHER_PARAMS["scoring"]
_RECOVERY = _MATCHER_PARAMS["recovery"]
_CHUNK = _MATCHER_PARAMS["chunk"]
_MERGE = _MATCHER_PARAMS["merge"]

WINDOW_BASE_MIN_RATIO = _WINDOW["base_min_ratio"]
WINDOW_BASE_MAX_RATIO = _WINDOW["base_max_ratio"]
WINDOW_MIN_RATIO_FLOOR = _WINDOW["min_ratio_floor"]
WINDOW_MIN_RATIO_SPAN = _WINDOW["min_ratio_span"]
WINDOW_MIN_SCALE = _WINDOW["min_scale"]

CONTEXT_EXTENSION_RATIO = _CONTEXT["extension_ratio"]
CONTEXT_EXTENSION_MIN = _CONTEXT["extension_min"]
CONTEXT_EXTENSION_SIDES = _CONTEXT["extension_sides"]

COARSE_STRIDE_DIVISOR = _COARSE["stride_divisor"]
COARSE_MAX_CANDIDATES = _COARSE["max_candidates"]
COARSE_MIN_CANDIDATES = _COARSE["min_candidates"]
COARSE_SPAN_MULTIPLIER = _COARSE["span_multiplier"]
COARSE_CANDIDATES_PER_CORE = _COARSE["candidates_per_core"]

REFINE_MIN_RADIUS = _REFINE["min_radius"]
REFINE_RADIUS_FACTOR = _REFINE["radius_factor"]
REFINE_STEP_DIVISOR = _REFINE["step_divisor"]
LENGTH_STEP_DIVISOR = _REFINE["length_step_divisor"]
EXACT_LENGTH_ENUMERATION_SPAN = _REFINE["exact_length_enumeration_span"]
REFINE_MIN_STARTS = _REFINE["min_starts"]
REFINE_STARTS_PER_COARSE = _REFINE["starts_per_coarse"]
REFINE_GATE_BEST_SLACK = _REFINE["gate_best_slack"]
REFINE_GATE_THRESHOLD_SLACK = _REFINE["gate_threshold_slack"]
REFINE_GATE_ABSOLUTE_MIN = _REFINE["gate_absolute_min"]

PERCENT_SCALE = _SCORING["percent_scale"]
PERFECT_SIMILARITY = _SCORING["perfect_similarity"]

EDGE_SCAN_MAX = _RECOVERY["edge_scan_max"]
PUNCT_SCAN_MAX = _RECOVERY["punct_scan_max"]
TRAILING_PUNCTUATION = _RECOVERY["trailing_punctuation"]
APOSTROPHE_CHARS = frozenset(_RECOVERY["apostrophe_chars"])
RECOVERY_MIN_EXPAND = _RECOVERY["min_expand"]
RECOVERY_EXPAND_RATIO = _RECOVERY["expand_ratio"]
RECOVERY_SCORE_TOLERANCE = _RECOVERY["score_tolerance"]

CHUNK_BACKTRACK_MIN = _CHUNK["backtrack_min"]
CHUNK_BACKTRACK_DIVISOR = _CHUNK["backtrack_divisor"]

MERGE_LENGTH_TOLERANCE_MIN = _MERGE["length_tolerance_min"]
MERGE_LENGTH_TOLERANCE_DIVISOR = _MERGE["length_tolerance_divisor"]
MERGE_CONTIGUOUS_SLACK = _MERGE["contiguous_slack"]
MERGE_CONTIGUOUS_OVERRIDE = _MERGE["contiguous_override"]

REFINE_WEIGHTS = ScoringWeights(**_REFINE["weights"])
MERGE_WEIGHTS = ScoringWeights(**_MERGE["weights"])

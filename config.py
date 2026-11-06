"""Application configuration: built-in defaults plus config.toml overrides."""

import logging
import sys
import tomllib
from collections.abc import Mapping
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import TypedDict

from paths import resolve_asset_path

APP_CONFIG_FILENAME = "config.toml"

LOGGER_NAME = "cotcher"
LOG_FILENAME = "cotcher.log"
# Source runs keep the log out of the repository root. A frozen build still writes it
# beside the executable, which is where a user can actually find it.
LOG_SUBDIR = "logs"
LOG_MAX_BYTES = 512 * 1024
LOG_BACKUP_COUNT = 3

logger = logging.getLogger(f"{LOGGER_NAME}.config")


class MatcherConfig(TypedDict):
    """Default values for the search parameters."""

    similarity_threshold: float
    time_threshold: float
    chunk_size: int
    candidate_window_width_percent: int


class UiConfig(TypedDict):
    """Startup state of the UI controls."""

    auto_paste_enabled: bool
    always_on_top: bool


class WindowConfig(TypedDict):
    """Default window geometry, in pixels."""

    width: int
    height: int
    min_width: int
    min_height: int
    right_margin: int


class RuntimeConfig(TypedDict):
    """Runtime timer periods, in milliseconds."""

    clipboard_poll_interval: int
    match_debounce: int


class AppConfig(TypedDict):
    """Full structure of config.toml."""

    matcher: MatcherConfig
    ui: UiConfig
    window: WindowConfig
    runtime: RuntimeConfig


DEFAULT_APP_CONFIG: AppConfig = {
    "matcher": {
        "similarity_threshold": 0.8,
        "time_threshold": 20.0,
        "chunk_size": 100,
        "candidate_window_width_percent": 100,
    },
    "ui": {
        "auto_paste_enabled": False,
        "always_on_top": True,
    },
    "window": {
        "width": 500,
        "height": 750,
        "min_width": 380,
        "min_height": 550,
        "right_margin": 24,
    },
    "runtime": {
        "clipboard_poll_interval": 500,
        "match_debounce": 500,
    },
}


# Accepted range for every numeric key the UI exposes. Single source of truth:
# ``load_app_config`` below clamps to these bounds, and ``main.py`` uses the
# same values for its spin box / slider ranges so widening the clamp cannot
# leave the widget stuck at the old ceiling.
# Values are in backend units — ``similarity_threshold`` and the window scale
# are ratios, ``time_threshold`` is seconds, ``chunk_size`` is characters.
PARAM_RANGES: dict[str, tuple[float, float]] = {
    "similarity_threshold": (0.01, 1.0),
    "time_threshold": (1.0, 60.0),
    "chunk_size": (50, 2_000),
    "candidate_window_width_percent": (50, 200),
}


def _config_table(source: Mapping[str, object], key: str) -> Mapping[str, object]:
    """Return one TOML sub-table; treat a missing or mistyped one as empty."""
    value = source.get(key)
    if isinstance(value, dict):
        return value
    if value is not None:
        logger.warning("Config section [%s] is not a table: %r", key, value)
    return {}


def _read_number(
    source: Mapping[str, object],
    key: str,
    default: float,
    low: float,
    high: float,
) -> int | float:
    """Read a number and clamp it to the range; fall back on a type mismatch."""
    value = source.get(key, default)
    # bool subclasses int, so it must be excluded first, or true / false become 1 / 0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        logger.warning(
            "Config value %s has unexpected type: %r, using %r", key, value, default
        )
        return default

    clamped = min(high, max(low, value))
    if clamped != value:
        logger.warning(
            "Config value %s = %r out of [%s, %s], clamped to %r",
            key,
            value,
            low,
            high,
            clamped,
        )
    return clamped


def _read_float(
    source: Mapping[str, object], key: str, default: float, low: float, high: float
) -> float:
    """Read a float value."""
    return float(_read_number(source, key, default, low, high))


def _read_int(
    source: Mapping[str, object], key: str, default: int, low: int, high: int
) -> int:
    """Read an integer value."""
    return int(_read_number(source, key, default, low, high))


def _read_bool(source: Mapping[str, object], key: str, default: bool) -> bool:
    """Read a boolean; fall back on a type mismatch."""
    value = source.get(key, default)
    if isinstance(value, bool):
        return value
    logger.warning(
        "Config value %s has unexpected type: %r, using %r", key, value, default
    )
    return default


def config_file_path() -> Path:
    """Locate config.toml: the copy beside the executable, else the bundled one."""
    if getattr(sys, "frozen", False):
        beside_executable = Path(sys.executable).parent / APP_CONFIG_FILENAME
        if beside_executable.is_file():
            return beside_executable
    return Path(resolve_asset_path(APP_CONFIG_FILENAME))


def log_file_path() -> Path:
    """Locate cotcher.log: beside the executable, else in the repository's logs/."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / LOG_FILENAME
    return Path(resolve_asset_path(LOG_SUBDIR)) / LOG_FILENAME


def configure_logging() -> None:
    """Send diagnostics to a rotating log file.

    A PyInstaller ``--windowed`` build has no ``sys.stdout`` and no
    ``sys.stderr`` at all, so a file is the only place a released build can
    leave a trace. Calling this twice is a no-op, and a log path that cannot be
    created disables logging instead of keeping the window from opening.
    """
    root = logging.getLogger(LOGGER_NAME)
    if root.handlers:
        return

    handler: logging.Handler
    try:
        path = log_file_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            path,
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
    except OSError:
        # A read-only install directory must not stop the program from starting
        handler = logging.NullHandler()

    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    # The application owns this logger; do not echo the records into the root one
    root.propagate = False


def load_app_config() -> AppConfig:
    """Read config.toml, clamping each key; fall back to the built-in defaults."""
    path = config_file_path()
    source: Mapping[str, object] = {}
    if path.is_file():
        try:
            source = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            logger.error("Failed to read config file %s: %s", path, error)
    else:
        logger.warning("Config file not found at %s, using built-in defaults", path)

    defaults = DEFAULT_APP_CONFIG
    matcher_source = _config_table(source, "matcher")
    ui_source = _config_table(source, "ui")
    window_source = _config_table(source, "window")
    runtime_source = _config_table(source, "runtime")

    width = _read_int(window_source, "width", defaults["window"]["width"], 200, 10_000)
    height = _read_int(
        window_source, "height", defaults["window"]["height"], 200, 10_000
    )
    min_width = min(
        width,
        _read_int(
            window_source, "min_width", defaults["window"]["min_width"], 100, 10_000
        ),
    )
    min_height = min(
        height,
        _read_int(
            window_source, "min_height", defaults["window"]["min_height"], 100, 10_000
        ),
    )

    return AppConfig(
        matcher=MatcherConfig(
            similarity_threshold=_read_float(
                matcher_source,
                "similarity_threshold",
                defaults["matcher"]["similarity_threshold"],
                *PARAM_RANGES["similarity_threshold"],
            ),
            time_threshold=_read_float(
                matcher_source,
                "time_threshold",
                defaults["matcher"]["time_threshold"],
                *PARAM_RANGES["time_threshold"],
            ),
            chunk_size=_read_int(
                matcher_source,
                "chunk_size",
                defaults["matcher"]["chunk_size"],
                *PARAM_RANGES["chunk_size"],
            ),
            candidate_window_width_percent=_read_int(
                matcher_source,
                "candidate_window_width_percent",
                defaults["matcher"]["candidate_window_width_percent"],
                *PARAM_RANGES["candidate_window_width_percent"],
            ),
        ),
        ui=UiConfig(
            auto_paste_enabled=_read_bool(
                ui_source, "auto_paste_enabled", defaults["ui"]["auto_paste_enabled"]
            ),
            always_on_top=_read_bool(
                ui_source, "always_on_top", defaults["ui"]["always_on_top"]
            ),
        ),
        window=WindowConfig(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            right_margin=_read_int(
                window_source,
                "right_margin",
                defaults["window"]["right_margin"],
                0,
                500,
            ),
        ),
        runtime=RuntimeConfig(
            clipboard_poll_interval=_read_int(
                runtime_source,
                "clipboard_poll_interval",
                defaults["runtime"]["clipboard_poll_interval"],
                50,
                60_000,
            ),
            match_debounce=_read_int(
                runtime_source,
                "match_debounce",
                defaults["runtime"]["match_debounce"],
                1,
                60_000,
            ),
        ),
    )

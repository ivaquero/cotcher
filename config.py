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
    "ui": {"auto_paste_enabled": False, "always_on_top": True},
    "window": {
        "width": 500,
        "height": 750,
        "min_width": 380,
        "min_height": 550,
        "right_margin": 24,
    },
    "runtime": {"clipboard_poll_interval": 500, "match_debounce": 500},
}


# Accepted range for every numeric key the UI exposes: ``load_app_config`` clamps
# to these bounds and ``main.py`` uses them for its widget ranges, so the two
# cannot drift. Units: ratios, seconds, characters.
PARAM_RANGES: dict[str, tuple[float, float]] = {
    "similarity_threshold": (0.01, 1.0),
    "time_threshold": (1.0, 60.0),
    "chunk_size": (50, 2_000),
    "candidate_window_width_percent": (50, 200),
}


def _config_table(source: Mapping[str, object], key: str) -> Mapping[str, object]:
    """Return one TOML sub-table; treat a missing or mistyped one as empty."""
    value = source.get(key)
    if not isinstance(value, dict) and value is not None:
        logger.warning("Config section [%s] is not a table: %r", key, value)
    return value if isinstance(value, dict) else {}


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
            path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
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

    mt, ui, wn, rt = (
        _config_table(source, name) for name in ("matcher", "ui", "window", "runtime")
    )
    md = DEFAULT_APP_CONFIG["matcher"]
    ud = DEFAULT_APP_CONFIG["ui"]
    wd = DEFAULT_APP_CONFIG["window"]
    rd = DEFAULT_APP_CONFIG["runtime"]

    def read(table, key, cast):
        low, high = PARAM_RANGES[key]
        return cast(table, key, md[key], low, high)

    def read_int(table, defaults_table, key, low, high):
        return _read_int(table, key, defaults_table[key], low, high)

    width = read_int(wn, wd, "width", 200, 10_000)
    height = read_int(wn, wd, "height", 200, 10_000)
    mw = min(width, read_int(wn, wd, "min_width", 100, 10_000))
    mh = min(height, read_int(wn, wd, "min_height", 100, 10_000))
    sim = round(read(mt, "similarity_threshold", _read_float), 2)
    # The timeout spin box is whole seconds; round here so the widget and the
    # matcher agree. Otherwise setValue() truncates 1.5 to 1 at startup and the
    # UI quietly contradicts the value config.toml declared.
    tm = float(round(read(mt, "time_threshold", _read_float)))
    ck = read(mt, "chunk_size", _read_int)
    pct = read(mt, "candidate_window_width_percent", _read_int)
    auto = _read_bool(ui, "auto_paste_enabled", ud["auto_paste_enabled"])
    top = _read_bool(ui, "always_on_top", ud["always_on_top"])
    rm = read_int(wn, wd, "right_margin", 0, 500)
    clip = read_int(rt, rd, "clipboard_poll_interval", 50, 60_000)
    debounce = read_int(rt, rd, "match_debounce", 1, 60_000)

    return AppConfig(
        matcher=MatcherConfig(
            similarity_threshold=sim,
            time_threshold=tm,
            chunk_size=ck,
            candidate_window_width_percent=pct,
        ),
        ui=UiConfig(auto_paste_enabled=auto, always_on_top=top),
        window=WindowConfig(
            width=width,
            height=height,
            min_width=mw,
            min_height=mh,
            right_margin=rm,
        ),
        runtime=RuntimeConfig(clipboard_poll_interval=clip, match_debounce=debounce),
    )

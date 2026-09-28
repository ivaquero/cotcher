"""Application configuration: built-in defaults plus config.toml overrides."""

import sys
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import TypedDict

from paths import resolve_asset_path

APP_CONFIG_FILENAME = "config.toml"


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
        "chunk_size": 200,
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


def _config_table(source: Mapping[str, object], key: str) -> Mapping[str, object]:
    """Return one TOML sub-table; treat a missing or mistyped one as empty."""
    value = source.get(key)
    if isinstance(value, dict):
        return value
    if value is not None:
        print(f"Config section [{key}] is not a table: {value!r}")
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
        print(f"Config value {key} has unexpected type: {value!r}, using {default!r}")
        return default

    clamped = min(high, max(low, value))
    if clamped != value:
        print(
            f"Config value {key} = {value!r} out of [{low}, {high}], "
            f"clamped to {clamped!r}"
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
    print(f"Config value {key} has unexpected type: {value!r}, using {default!r}")
    return default


def config_file_path() -> Path:
    """Locate config.toml: the copy beside the executable, else the bundled one."""
    if getattr(sys, "frozen", False):
        beside_executable = Path(sys.executable).parent / APP_CONFIG_FILENAME
        if beside_executable.is_file():
            return beside_executable
    return Path(resolve_asset_path(APP_CONFIG_FILENAME))


def load_app_config() -> AppConfig:
    """Read config.toml, clamping each key; fall back to the built-in defaults."""
    path = config_file_path()
    source: Mapping[str, object] = {}
    if path.is_file():
        try:
            source = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            print(f"Failed to read config file {path}: {error!s}")
    else:
        print(f"Config file not found at {path}, using built-in defaults")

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
                0.01,
                1.0,
            ),
            time_threshold=_read_float(
                matcher_source,
                "time_threshold",
                defaults["matcher"]["time_threshold"],
                1.0,
                60.0,
            ),
            chunk_size=_read_int(
                matcher_source,
                "chunk_size",
                defaults["matcher"]["chunk_size"],
                50,
                2_000,
            ),
            candidate_window_width_percent=_read_int(
                matcher_source,
                "candidate_window_width_percent",
                defaults["matcher"]["candidate_window_width_percent"],
                50,
                200,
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

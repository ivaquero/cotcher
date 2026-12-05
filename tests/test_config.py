"""Regression net for the configuration layer: defaults, clamping and lookup.

Standard library only, so ``python -m unittest tests.test_config`` runs it with
no extra dependency. It imports ``config`` rather than ``main`` on purpose: the
whole point of the split is that this file runs with no PySide6 installed.
"""

import contextlib
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import config


@contextlib.contextmanager
def frozen_at(root: Path):
    """Pretend to be a PyInstaller onefile build rooted at ``root``."""
    meipass = root / "_MEI00000"
    meipass.mkdir(parents=True, exist_ok=True)
    exe = root / "cotcher.exe"
    exe.write_bytes(b"")
    with (
        mock.patch.object(sys, "frozen", True, create=True),
        mock.patch.object(sys, "executable", str(exe)),
        mock.patch.object(sys, "_MEIPASS", str(meipass), create=True),
    ):
        yield root


class _CaptureHandler(logging.Handler):
    """Collect emitted messages instead of writing them anywhere."""

    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


@contextlib.contextmanager
def capture_log():
    """Capture whatever the configuration layer logs, and silence the rest."""
    handler = _CaptureHandler()
    target = logging.getLogger(config.LOGGER_NAME)
    previous_level, previous_propagate = target.level, target.propagate
    target.addHandler(handler)
    target.setLevel(logging.DEBUG)
    # Without this the records reach the root logger and print to stderr
    target.propagate = False
    try:
        yield handler.messages
    finally:
        target.removeHandler(handler)
        target.setLevel(previous_level)
        target.propagate = previous_propagate


class ConfigFileLookupTests(unittest.TestCase):
    """config_file_path() must find the right copy in source and frozen runs."""

    def test_source_run_resolves_next_to_the_module(self):
        with mock.patch.object(sys, "frozen", False, create=True):
            path = config.config_file_path()
        expected_dir = os.path.dirname(os.path.abspath(config.__file__))
        self.assertEqual(str(path.parent), expected_dir)
        self.assertEqual(path.name, config.APP_CONFIG_FILENAME)

    def test_frozen_prefers_the_copy_beside_the_executable(self):
        with tempfile.TemporaryDirectory() as tmp, frozen_at(Path(tmp)) as root:
            beside = root / config.APP_CONFIG_FILENAME
            beside.write_text("[matcher]\n", encoding="utf-8")
            self.assertEqual(config.config_file_path(), beside)

    def test_frozen_falls_back_to_the_bundled_copy(self):
        with tempfile.TemporaryDirectory() as tmp, frozen_at(Path(tmp)) as root:
            path = config.config_file_path()
            self.assertEqual(path, root / "_MEI00000" / config.APP_CONFIG_FILENAME)


class LoadAppConfigTests(unittest.TestCase):
    """Every key must clamp, fall back, or keep the default - never raise."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        stack = contextlib.ExitStack()
        stack.enter_context(frozen_at(self.root))
        self.addCleanup(stack.close)

    def load(self, text: str | None):
        """Write ``text`` as the config file and return (loaded config, log text)."""
        target = self.root / config.APP_CONFIG_FILENAME
        if text is None:
            target.unlink(missing_ok=True)
        else:
            target.write_text(text, encoding="utf-8")
        with capture_log() as messages:
            loaded = config.load_app_config()
        return loaded, "\n".join(messages)

    def test_missing_file_falls_back_to_defaults(self):
        loaded, log = self.load(None)
        self.assertEqual(loaded, config.DEFAULT_APP_CONFIG)
        self.assertIn("Config file not found", log)

    def test_malformed_toml_falls_back_to_defaults(self):
        loaded, log = self.load("[matcher\nsimilarity_threshold = 0.8\n")
        self.assertEqual(loaded, config.DEFAULT_APP_CONFIG)
        self.assertIn("Failed to read config file", log)

    def test_empty_file_keeps_every_default(self):
        loaded, _ = self.load("")
        self.assertEqual(loaded, config.DEFAULT_APP_CONFIG)

    def test_threshold_above_range_is_clamped(self):
        loaded, log = self.load("[matcher]\nsimilarity_threshold = 80\n")
        self.assertEqual(loaded["matcher"]["similarity_threshold"], 1.0)
        self.assertIn("out of", log)

    def test_threshold_below_range_is_clamped(self):
        loaded, log = self.load("[matcher]\nsimilarity_threshold = -1\n")
        self.assertEqual(loaded["matcher"]["similarity_threshold"], 0.01)
        self.assertIn("out of", log)

    def test_string_threshold_falls_back_to_default(self):
        loaded, log = self.load('[matcher]\nsimilarity_threshold = "0.8"\n')
        self.assertEqual(
            loaded["matcher"]["similarity_threshold"],
            config.DEFAULT_APP_CONFIG["matcher"]["similarity_threshold"],
        )
        self.assertIn("unexpected type", log)

    def test_boolean_is_not_accepted_as_a_number(self):
        # bool subclasses int, so "true" must not silently become 1
        loaded, log = self.load("[matcher]\nsimilarity_threshold = true\n")
        self.assertEqual(
            loaded["matcher"]["similarity_threshold"],
            config.DEFAULT_APP_CONFIG["matcher"]["similarity_threshold"],
        )
        self.assertIn("unexpected type", log)

    def test_integer_is_not_accepted_as_a_boolean(self):
        loaded, log = self.load("[ui]\nauto_paste_enabled = 1\n")
        self.assertIs(
            loaded["ui"]["auto_paste_enabled"],
            config.DEFAULT_APP_CONFIG["ui"]["auto_paste_enabled"],
        )
        self.assertIn("unexpected type", log)

    def test_boolean_flags_are_read_when_they_are_real_booleans(self):
        loaded, log = self.load("[ui]\nauto_paste_enabled = true\n")
        self.assertTrue(loaded["ui"]["auto_paste_enabled"])
        self.assertEqual(log, "")

    def test_minimum_size_never_exceeds_the_window(self):
        loaded, _ = self.load("[window]\nwidth = 300\nmin_width = 900\n")
        self.assertEqual(loaded["window"]["width"], 300)
        self.assertEqual(loaded["window"]["min_width"], 300)

    def test_minimum_height_never_exceeds_the_window(self):
        # Folding min_height into height is not a clamp, so it logs nothing
        loaded, log = self.load("[window]\nheight = 300\nmin_height = 900\n")
        self.assertEqual(loaded["window"]["height"], 300)
        self.assertEqual(loaded["window"]["min_height"], 300)
        self.assertEqual(log, "")

    def test_time_threshold_is_clamped_to_its_range(self):
        for raw, expected in ((0, 1.0), (999, 60.0)):
            with self.subTest(raw=raw):
                loaded, log = self.load(f"[matcher]\ntime_threshold = {raw}\n")
                self.assertEqual(loaded["matcher"]["time_threshold"], expected)
                self.assertIn("out of", log)

    def test_candidate_window_width_percent_is_clamped_to_its_range(self):
        for raw, expected in ((10, 50), (500, 200)):
            with self.subTest(raw=raw):
                loaded, log = self.load(
                    f"[matcher]\ncandidate_window_width_percent = {raw}\n"
                )
                self.assertEqual(
                    loaded["matcher"]["candidate_window_width_percent"], expected
                )
                self.assertIn("out of", log)

    def test_right_margin_is_clamped_to_its_range(self):
        for raw, expected in ((-5, 0), (9999, 500)):
            with self.subTest(raw=raw):
                loaded, log = self.load(f"[window]\nright_margin = {raw}\n")
                self.assertEqual(loaded["window"]["right_margin"], expected)
                self.assertIn("out of", log)

    def test_window_width_and_height_are_clamped_to_their_range(self):
        loaded, log = self.load("[window]\nwidth = 50\nheight = 99999\n")
        self.assertEqual(loaded["window"]["width"], 200)
        self.assertEqual(loaded["window"]["height"], 10_000)
        self.assertIn("out of", log)

    def test_runtime_intervals_are_clamped_to_their_range(self):
        for raw, key, expected in (
            (1, "clipboard_poll_interval", 50),
            (0, "match_debounce", 1),
            (99999, "match_debounce", 60_000),
        ):
            with self.subTest(key=key, raw=raw):
                loaded, log = self.load(f"[runtime]\n{key} = {raw}\n")
                self.assertEqual(loaded["runtime"][key], expected)
                self.assertIn("out of", log)

    def test_in_range_values_are_kept_verbatim(self):
        # Clamping must leave a legal value untouched and stay silent about it
        loaded, log = self.load(
            "[matcher]\nsimilarity_threshold = 0.5\ntime_threshold = 45\n"
            "[runtime]\nmatch_debounce = 250\n"
        )
        self.assertEqual(loaded["matcher"]["similarity_threshold"], 0.5)
        self.assertEqual(loaded["matcher"]["time_threshold"], 45.0)
        self.assertEqual(loaded["runtime"]["match_debounce"], 250)
        self.assertEqual(log, "")

    def test_chunk_size_below_range_is_clamped(self):
        loaded, log = self.load("[matcher]\nchunk_size = 0\n")
        self.assertEqual(loaded["matcher"]["chunk_size"], 50)
        self.assertIn("out of", log)

    def test_unknown_keys_and_tables_are_ignored(self):
        loaded, log = self.load("[matcher]\nunknown_key = 1\n[unknown_table]\nx = 1\n")
        self.assertEqual(loaded, config.DEFAULT_APP_CONFIG)
        self.assertEqual(log, "")

    def test_fractional_ui_values_are_rounded_to_the_widget_grid(self):
        # The similarity box is percent-based and the timeout box is whole
        # seconds. Rounding at the config boundary keeps the widget from
        # silently truncating what config.toml declared (1.5 -> 1).
        loaded, log = self.load(
            "[matcher]\nsimilarity_threshold = 0.855\ntime_threshold = 1.5\n"
        )
        self.assertEqual(loaded["matcher"]["similarity_threshold"], 0.85)
        self.assertEqual(loaded["matcher"]["time_threshold"], 2.0)
        self.assertEqual(log, "")

    def test_mistyped_section_is_reported_and_ignored(self):
        loaded, log = self.load("matcher = 3\n")
        self.assertEqual(loaded, config.DEFAULT_APP_CONFIG)
        self.assertIn("is not a table", log)


class LoggingSetupTests(unittest.TestCase):
    """Diagnostics must land in a file: a windowed build has no stdout at all."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.addCleanup(self._reset_logging)

    def _reset_logging(self):
        """Undo configure_logging() so the next test starts from a clean slate."""
        target = logging.getLogger(config.LOGGER_NAME)
        for handler in list(target.handlers):
            target.removeHandler(handler)
            handler.close()
        target.setLevel(logging.NOTSET)
        target.propagate = True

    def test_log_file_sits_beside_the_executable_when_frozen(self):
        with frozen_at(self.root):
            self.assertEqual(config.log_file_path(), self.root / config.LOG_FILENAME)

    def test_log_file_sits_under_logs_for_a_source_run(self):
        with mock.patch.object(sys, "frozen", False, create=True):
            path = config.log_file_path()
        module_dir = Path(os.path.abspath(config.__file__)).parent
        self.assertEqual(path.parent, module_dir / config.LOG_SUBDIR)
        self.assertEqual(path.name, config.LOG_FILENAME)

    def test_records_are_written_to_the_log_file(self):
        with frozen_at(self.root):
            config.configure_logging()
            config.logger.warning("probe %s", "message")
        text = (self.root / config.LOG_FILENAME).read_text(encoding="utf-8")
        self.assertIn("probe message", text)
        self.assertIn("WARNING", text)
        self.assertIn(config.logger.name, text)

    def test_configure_logging_is_idempotent(self):
        with frozen_at(self.root):
            config.configure_logging()
            config.configure_logging()
            handlers = logging.getLogger(config.LOGGER_NAME).handlers
        self.assertEqual(len(handlers), 1)

    def test_unusable_log_path_falls_back_to_a_null_handler(self):
        # A file where the directory should be: mkdir() refuses, logging gives up
        blocker = self.root / "not-a-directory"
        blocker.write_text("", encoding="utf-8")
        with mock.patch.object(
            config, "log_file_path", return_value=blocker / config.LOG_FILENAME
        ):
            config.configure_logging()
            handlers = logging.getLogger(config.LOGGER_NAME).handlers
            self.assertEqual(len(handlers), 1)
            self.assertIsInstance(handlers[0], logging.NullHandler)


class ShippedConfigTests(unittest.TestCase):
    """The shipped config.toml must stay in sync with DEFAULT_APP_CONFIG."""

    def test_real_config_file_reproduces_the_built_in_defaults(self):
        # Pin the precondition first: with no shipped file the comparison below
        # would still compare defaults against defaults, so state the intent.
        with mock.patch.object(sys, "frozen", False, create=True):
            self.assertTrue(config.config_file_path().is_file())
        with (
            mock.patch.object(sys, "frozen", False, create=True),
            capture_log() as messages,
        ):
            loaded = config.load_app_config()
        self.assertEqual(loaded, config.DEFAULT_APP_CONFIG)
        self.assertEqual(messages, [])


class ParamRangesSingleSourceTests(unittest.TestCase):
    """``PARAM_RANGES`` is the one authority for the four UI-facing bounds.

    ``main.py`` feeds these tuples into ``setRange`` on its spin boxes and
    slider, and ``load_app_config`` unpacks the same values into ``_read_int``
    / ``_read_float`` — a divergence would mean the widget ceiling and the
    TOML clamp drift apart. Pinning the shape here is the cheapest guard
    without pulling PySide6 into this suite.
    """

    UI_KEYS = (
        "similarity_threshold",
        "time_threshold",
        "chunk_size",
        "candidate_window_width_percent",
    )

    def test_every_ui_facing_key_has_a_range(self):
        for key in self.UI_KEYS:
            with self.subTest(key=key):
                self.assertIn(key, config.PARAM_RANGES)
                low, high = config.PARAM_RANGES[key]
                self.assertLess(low, high)

    def test_defaults_sit_inside_their_own_range(self):
        matcher_defaults = config.DEFAULT_APP_CONFIG["matcher"]
        for key in self.UI_KEYS:
            low, high = config.PARAM_RANGES[key]
            default = matcher_defaults[key]
            with self.subTest(key=key):
                self.assertGreaterEqual(default, low)
                self.assertLessEqual(default, high)


if __name__ == "__main__":
    unittest.main()

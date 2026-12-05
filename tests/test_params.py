"""Contract for params.py: the config/ TOML files drive the tuning constants.

Two files are involved: ``config/defaults.toml`` is the baseline that becomes
:data:`params.DEFAULT_PARAMS` (and the loader refuses to import without it),
while ``config/matcher_params.toml`` is the override merged on top. Standard
library only; these tests exercise the loader, which is what decides the numbers
matcher.py ultimately runs on.
"""

import contextlib
import copy
import logging
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import params

# A syntactically broken TOML document, used to drive the "malformed file" paths.
BAD_TOML = "[window\nbase_min_ratio = "


@contextlib.contextmanager
def capture_log():
    """Collect what the params loader logs; keep the root logger quiet."""

    class _Handler(logging.Handler):
        def __init__(self):
            super().__init__()
            self.messages = []

        def emit(self, record):
            self.messages.append(record.getMessage())

    handler = _Handler()
    target = logging.getLogger("cotcher.params")
    previous_level, previous_propagate = target.level, target.propagate
    target.addHandler(handler)
    target.setLevel(logging.DEBUG)
    target.propagate = False
    try:
        yield handler.messages
    finally:
        target.removeHandler(handler)
        target.setLevel(previous_level)
        target.propagate = previous_propagate


def _override(**sections):
    """Deep-copy the baseline and patch whole sections onto it."""
    merged = copy.deepcopy(params.DEFAULT_PARAMS)
    for name, patch in sections.items():
        merged[name] = {**merged[name], **patch}
    return merged


class DefaultsIntegrityTests(unittest.TestCase):
    """The baseline file is the safety net every override failure falls back to."""

    def test_default_tree_matches_every_key_the_module_exposes(self):
        # Every UPPER_CASE name re-exported to matcher.py must be sourced from
        # DEFAULT_PARAMS; a missing key here would surface as a KeyError at
        # import instead of a graceful fallback.
        required_paths = [
            ("window", "base_min_ratio"),
            ("window", "base_max_ratio"),
            ("window", "min_ratio_floor"),
            ("window", "min_ratio_span"),
            ("window", "min_scale"),
            ("context", "extension_ratio"),
            ("context", "extension_min"),
            ("context", "extension_sides"),
            ("coarse", "stride_divisor"),
            ("coarse", "max_candidates"),
            ("coarse", "min_candidates"),
            ("coarse", "span_multiplier"),
            ("coarse", "candidates_per_core"),
            ("refine", "min_radius"),
            ("refine", "radius_factor"),
            ("refine", "step_divisor"),
            ("refine", "length_step_divisor"),
            ("refine", "exact_length_enumeration_span"),
            ("refine", "min_starts"),
            ("refine", "starts_per_coarse"),
            ("refine", "gate_best_slack"),
            ("refine", "gate_threshold_slack"),
            ("refine", "gate_absolute_min"),
            ("refine", "weights"),
            ("scoring", "percent_scale"),
            ("scoring", "perfect_similarity"),
            ("recovery", "edge_scan_max"),
            ("recovery", "punct_scan_max"),
            ("recovery", "trailing_punctuation"),
            ("recovery", "apostrophe_chars"),
            ("recovery", "min_expand"),
            ("recovery", "expand_ratio"),
            ("recovery", "score_tolerance"),
            ("chunk", "backtrack_min"),
            ("chunk", "backtrack_divisor"),
            ("merge", "length_tolerance_min"),
            ("merge", "length_tolerance_divisor"),
            ("merge", "contiguous_slack"),
            ("merge", "contiguous_override"),
            ("merge", "weights"),
        ]
        for section, key in required_paths:
            with self.subTest(section=section, key=key):
                self.assertIn(section, params.DEFAULT_PARAMS)
                self.assertIn(key, params.DEFAULT_PARAMS[section])

    def test_defaults_file_is_the_source_of_default_params(self):
        """config/defaults.toml round-trips into exactly DEFAULT_PARAMS."""
        defaults_file = params.CONFIG_DIR / params.DEFAULTS_FILENAME
        self.assertTrue(defaults_file.is_file(), f"missing {defaults_file}")
        loaded = tomllib.loads(defaults_file.read_text(encoding="utf-8"))
        self.assertEqual(loaded, params.DEFAULT_PARAMS)

    def test_shipped_override_is_empty_or_a_valid_subset(self):
        """The shipped override may change keys, but never introduce unknowns.

        _merge walks the baseline and ignores extra override keys, so a typo in
        the override would be silently dropped. This asserts every section / key
        present in the override also exists in the baseline.
        """
        override_file = params.CONFIG_DIR / params.MATCHER_PARAMS_FILENAME
        self.assertTrue(override_file.is_file(), f"missing {override_file}")
        override = tomllib.loads(override_file.read_text(encoding="utf-8"))
        self.assertIsInstance(override, dict)

        def check(sub_override, base, path):
            for key, value in sub_override.items():
                child_path = f"{path}.{key}" if path else key
                with self.subTest(key=child_path):
                    self.assertIn(key, base)
                    if isinstance(value, dict):
                        self.assertIsInstance(base[key], dict)
                        check(value, base[key], child_path)

        check(override, params.DEFAULT_PARAMS, "")


class OverrideMergeTests(unittest.TestCase):
    """load_matcher_params merges an override dict onto the baseline safely."""

    def _load(self, override):
        with (
            mock.patch.object(params, "_read_source", return_value=override),
            capture_log() as messages,
        ):
            return params.load_matcher_params(), messages

    def test_empty_override_returns_baseline(self):
        merged, messages = self._load({})
        self.assertEqual(merged, params.DEFAULT_PARAMS)
        self.assertEqual(messages, [])

    def test_full_override_is_accepted(self):
        merged, messages = self._load(_override(window={"base_min_ratio": 0.75}))
        self.assertEqual(merged["window"]["base_min_ratio"], 0.75)
        self.assertEqual(messages, [])

    def test_wrong_type_scalar_falls_back_per_key(self):
        merged, messages = self._load(_override(window={"base_min_ratio": "nope"}))
        self.assertEqual(
            merged["window"]["base_min_ratio"],
            params.DEFAULT_PARAMS["window"]["base_min_ratio"],
        )
        self.assertTrue(any("window.base_min_ratio" in m for m in messages))

    def test_bool_is_rejected_for_int_and_float_keys(self):
        # bool subclasses int; without the guard True would slip in as 1.
        merged, _ = self._load(
            _override(
                coarse={"stride_divisor": True},
                scoring={"percent_scale": False},
            )
        )
        self.assertEqual(
            merged["coarse"]["stride_divisor"],
            params.DEFAULT_PARAMS["coarse"]["stride_divisor"],
        )
        self.assertEqual(
            merged["scoring"]["percent_scale"],
            params.DEFAULT_PARAMS["scoring"]["percent_scale"],
        )

    def test_int_is_promoted_to_float_for_float_keys(self):
        merged, _ = self._load(_override(scoring={"percent_scale": 200}))
        self.assertIsInstance(merged["scoring"]["percent_scale"], float)
        self.assertEqual(merged["scoring"]["percent_scale"], 200.0)

    def test_section_shape_mismatch_uses_baseline(self):
        payload = copy.deepcopy(params.DEFAULT_PARAMS)
        payload["window"] = "not a table"
        merged, messages = self._load(payload)
        self.assertEqual(merged["window"], params.DEFAULT_PARAMS["window"])
        self.assertTrue(any("window is not a table" in m for m in messages))

    def test_empty_apostrophe_list_is_rejected(self):
        merged, _ = self._load(_override(recovery={"apostrophe_chars": []}))
        self.assertEqual(
            merged["recovery"]["apostrophe_chars"],
            params.DEFAULT_PARAMS["recovery"]["apostrophe_chars"],
        )

    def test_multi_char_apostrophe_entry_is_rejected(self):
        merged, _ = self._load(_override(recovery={"apostrophe_chars": ["ab", "'"]}))
        self.assertEqual(
            merged["recovery"]["apostrophe_chars"],
            params.DEFAULT_PARAMS["recovery"]["apostrophe_chars"],
        )

    def test_missing_section_leaves_baseline_untouched(self):
        merged, _ = self._load({"window": {"base_min_ratio": 0.70}})
        self.assertEqual(merged["window"]["base_min_ratio"], 0.70)
        untouched = (
            "context",
            "coarse",
            "refine",
            "scoring",
            "recovery",
            "chunk",
            "merge",
        )
        for other in untouched:
            self.assertEqual(merged[other], params.DEFAULT_PARAMS[other])

    def test_weights_override_still_produces_all_three_fields(self):
        merged, _ = self._load(_override(refine={"weights": {"ratio": 0.60}}))
        self.assertEqual(
            merged["refine"]["weights"],
            {
                "ratio": 0.60,
                "weighted": params.DEFAULT_PARAMS["refine"]["weights"]["weighted"],
                "partial": params.DEFAULT_PARAMS["refine"]["weights"]["partial"],
            },
        )

    def test_unknown_override_key_is_ignored_not_added(self):
        merged, _ = self._load({"window": {"nonsense": 1}})
        self.assertEqual(merged["window"], params.DEFAULT_PARAMS["window"])
        self.assertNotIn("nonsense", merged["window"])

    def test_zero_divisor_is_raised_to_one(self):
        # A legal TOML 0 used to reach the matcher and raise ZeroDivisionError.
        merged, messages = self._load(_override(coarse={"stride_divisor": 0}))
        self.assertEqual(merged["coarse"]["stride_divisor"], 1)
        self.assertTrue(any("below the minimum" in m for m in messages))

    def test_zero_percent_scale_is_raised_to_one(self):
        merged, messages = self._load(_override(scoring={"percent_scale": 0}))
        self.assertEqual(merged["scoring"]["percent_scale"], 1.0)
        self.assertTrue(any("below the minimum" in m for m in messages))

    def test_unknown_override_key_is_reported(self):
        # A typo must not look like a successful tuning session: the key is
        # still dropped, but now the log says why nothing changed.
        merged, messages = self._load({"window": {"base_mix_ratio": 0.8}})
        self.assertEqual(merged["window"], params.DEFAULT_PARAMS["window"])
        self.assertTrue(any("unknown key" in m for m in messages))


class OverrideFileReadTests(unittest.TestCase):
    """_read_source is tolerant: a bad override file never raises."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_missing_override_file_returns_empty_dict(self):
        missing = self.root / params.MATCHER_PARAMS_FILENAME
        with capture_log() as messages:
            self.assertEqual(params._read_source(missing), {})
        self.assertTrue(any("not found" in m for m in messages))

    def test_malformed_override_file_returns_empty_dict(self):
        path = self.root / params.MATCHER_PARAMS_FILENAME
        path.write_text(BAD_TOML, encoding="utf-8")
        with capture_log() as messages:
            self.assertEqual(params._read_source(path), {})
        self.assertTrue(any("Failed to read" in m for m in messages))


class DefaultParamsFileTests(unittest.TestCase):
    """The baseline file is mandatory: unreadable input raises at import."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def _file(self, text):
        path = self.root / params.DEFAULTS_FILENAME
        path.write_text(text, encoding="utf-8")
        return path

    def test_valid_file_returns_parsed_table(self):
        path = self._file("[window]\nbase_min_ratio = 0.9\n")
        self.assertEqual(
            params._load_default_params(path), {"window": {"base_min_ratio": 0.9}}
        )

    def test_missing_file_raises(self):
        with capture_log(), self.assertRaises(RuntimeError):
            params._load_default_params(self.root / "absent.toml")

    def test_malformed_toml_raises(self):
        path = self._file(BAD_TOML)
        with capture_log(), self.assertRaises(RuntimeError):
            params._load_default_params(path)


class FrozenPathLookupTests(unittest.TestCase):
    """params_file_path looks under <exe>/config/ first, then the bundle."""

    def test_prefers_the_copy_beside_the_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "_MEI00000").mkdir()
            exe = root / "cotcher.exe"
            exe.write_bytes(b"")
            beside = root / params.CONFIG_DIR_NAME / params.MATCHER_PARAMS_FILENAME
            beside.parent.mkdir()
            beside.write_text("", encoding="utf-8")
            with (
                mock.patch.object(sys, "frozen", True, create=True),
                mock.patch.object(sys, "executable", str(exe)),
                mock.patch.object(
                    sys, "_MEIPASS", str(root / "_MEI00000"), create=True
                ),
            ):
                self.assertEqual(params.params_file_path(), beside)

    def test_falls_back_to_the_bundled_copy_when_not_beside_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            meipass = root / "_MEI00000"
            (meipass / params.CONFIG_DIR_NAME).mkdir(parents=True)
            exe = root / "cotcher.exe"
            exe.write_bytes(b"")
            bundled = meipass / params.CONFIG_DIR_NAME / params.MATCHER_PARAMS_FILENAME
            with (
                mock.patch.object(sys, "frozen", True, create=True),
                mock.patch.object(sys, "executable", str(exe)),
                mock.patch.object(sys, "_MEIPASS", str(meipass), create=True),
            ):
                self.assertEqual(params.params_file_path(), bundled)


class BootstrapLoggingTests(unittest.TestCase):
    """_bootstrap_logging must not raise, and stays quiet when stderr is live.

    The windowed ``--windowed`` build sets ``sys.stderr`` to ``None``, so the
    baseline loader's failure path would otherwise call ``logger.error`` into
    nothing and only ``RuntimeError`` would surface — invisible to a user
    staring at a closed app. The bootstrap is what closes that gap.
    """

    def setUp(self):
        cotcher = logging.getLogger("cotcher")
        self._saved = list(cotcher.handlers)
        cotcher.handlers.clear()
        self.addCleanup(self._restore)

    def _restore(self):
        cotcher = logging.getLogger("cotcher")
        cotcher.handlers.clear()
        for handler in self._saved:
            cotcher.addHandler(handler)

    def test_short_circuits_when_stderr_exists(self):
        # Every non-windowed run (including this test process) has sys.stderr
        # and logging.lastResort will already deliver the warning to a console.
        with mock.patch("config.configure_logging") as spy:
            params._bootstrap_logging()
        spy.assert_not_called()

    def test_installs_handler_when_stderr_is_missing(self):
        with (
            mock.patch.object(sys, "stderr", None),
            mock.patch("config.configure_logging") as spy,
        ):
            params._bootstrap_logging()
        spy.assert_called_once()

    def test_is_idempotent_when_handler_already_present(self):
        # If cotcher already has a sink, we leave it alone even when stderr
        # has gone missing — the point is only to guarantee a handler exists.
        logging.getLogger("cotcher").addHandler(logging.NullHandler())
        with (
            mock.patch.object(sys, "stderr", None),
            mock.patch("config.configure_logging") as spy,
        ):
            params._bootstrap_logging()
        spy.assert_not_called()

    def test_bootstrap_never_swallows_by_raising_itself(self):
        # If config.configure_logging blows up for any reason, the bootstrap
        # must not add a second exception on top of the underlying failure.
        with (
            mock.patch.object(sys, "stderr", None),
            mock.patch("config.configure_logging", side_effect=OSError("disk gone")),
        ):
            params._bootstrap_logging()  # must not raise

    def test_failure_paths_trigger_the_bootstrap(self):
        # The bootstrap only pays off if the loader actually calls it before
        # logging + raising. Pin that for both defaults and override failures.
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(params, "_bootstrap_logging") as spy,
            capture_log(),
        ):
            bad = Path(tmp) / params.DEFAULTS_FILENAME
            bad.write_text(BAD_TOML, encoding="utf-8")
            with self.assertRaises(RuntimeError):
                params._load_default_params(bad)
        spy.assert_called_once()

        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(params, "_bootstrap_logging") as spy,
            capture_log(),
        ):
            bad_override = Path(tmp) / params.MATCHER_PARAMS_FILENAME
            bad_override.write_text(BAD_TOML, encoding="utf-8")
            self.assertEqual(params._read_source(bad_override), {})
        spy.assert_called_once()


class MatcherImportSmokeTests(unittest.TestCase):
    """matcher.py's UPPER_CASE names must line up with the baseline TOML.

    This is the one test that touches matcher.py: it verifies the re-export
    layer, which is otherwise only exercised at runtime.
    """

    def test_constants_line_up_with_defaults(self):
        import matcher

        window = params.DEFAULT_PARAMS["window"]
        scoring = params.DEFAULT_PARAMS["scoring"]
        recovery = params.DEFAULT_PARAMS["recovery"]

        pairs = [
            (matcher.WINDOW_BASE_MIN_RATIO, window["base_min_ratio"]),
            (matcher.WINDOW_BASE_MAX_RATIO, window["base_max_ratio"]),
            (matcher.WINDOW_MIN_SCALE, window["min_scale"]),
            (matcher.PERCENT_SCALE, scoring["percent_scale"]),
            (matcher.PERFECT_SIMILARITY, scoring["perfect_similarity"]),
            (matcher.TRAILING_PUNCTUATION, recovery["trailing_punctuation"]),
            (matcher.APOSTROPHE_CHARS, frozenset(recovery["apostrophe_chars"])),
        ]
        for actual, expected in pairs:
            self.assertEqual(actual, expected)

    def test_weights_are_scoring_weights_instances(self):
        import matcher

        self.assertIsInstance(matcher.REFINE_WEIGHTS, params.ScoringWeights)
        self.assertIsInstance(matcher.MERGE_WEIGHTS, params.ScoringWeights)


if __name__ == "__main__":
    unittest.main()

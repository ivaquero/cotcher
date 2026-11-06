"""Unit tests for the packaging helpers in tools/build.py.

Both dist helpers take their directory as an argument, so this module works on a
temporary directory and never touches the repository's own dist/. The icon and
signing helpers read module constants and the platform at call time, so they are
driven with mocks instead of being run for real.
"""

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import build


@contextlib.contextmanager
def captured_stdout():
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        yield buffer


def make_file(path: Path, size: int = 16) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


class TemporaryDistTestCase(unittest.TestCase):
    """Shared scaffolding: a throwaway dist directory per test."""

    def setUp(self):
        temp_root = tempfile.TemporaryDirectory(prefix="cotcher-build-")
        self.addCleanup(temp_root.cleanup)
        self.temp_dir = Path(temp_root.name)
        self.dist = self.temp_dir / "dist"

    def without(self, name: str):
        """Patch os.environ with ``name`` removed for the duration of the context."""
        env = {key: value for key, value in os.environ.items() if key != name}
        return mock.patch.dict(os.environ, env, clear=True)


class EnvFlagTests(unittest.TestCase):
    """Both opt-in switches accept the same spellings and default to off."""

    def assert_flag(self, name: str, reader):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(name, None)
            self.assertFalse(reader(), f"{name} must default to off")
        for value in ("1", "true", "TRUE", " yes ", "on"):
            with self.subTest(value=value), mock.patch.dict(os.environ, {name: value}):
                self.assertTrue(reader())
        for value in ("", "0", "no", "off", "maybe"):
            with self.subTest(value=value), mock.patch.dict(os.environ, {name: value}):
                self.assertFalse(reader())

    def test_dist_cleanup_flag(self):
        self.assert_flag(build.DIST_CLEAN_ENABLED_ENV, build._is_dist_cleanup_enabled)

    def test_windows_signing_flag(self):
        self.assert_flag(build.WINDOWS_SIGN_ENABLED_ENV, build._is_windows_sign_enabled)


class CleanBuildFilesTests(unittest.TestCase):
    """clean_build_files() removes the previous build artifacts."""

    def test_removes_known_artifact_directories(self):
        temp_root = tempfile.TemporaryDirectory(prefix="cotcher-build-")
        self.addCleanup(temp_root.cleanup)
        root = Path(temp_root.name)
        targets = [root / name for name in ("build", "dist", "__pycache__")]
        for target in targets:
            make_file(target / "leftover.bin")
        keep = make_file(root / "config.toml")

        with contextlib.chdir(root), captured_stdout() as out:
            build.clean_build_files()

        for target in targets:
            self.assertFalse(target.exists(), target)
        self.assertTrue(keep.exists())
        self.assertIn("Deleted: dist", out.getvalue())


class CleanUnnecessaryFilesTests(TemporaryDistTestCase):
    """Leftovers are listed by default and only removed when told to."""

    def test_missing_dist_directory_is_a_no_op(self):
        with captured_stdout() as out:
            build.clean_unnecessary_files(self.dist)
        self.assertEqual(out.getvalue(), "")

    def test_the_default_pass_only_reports(self):
        leftovers = [
            make_file(self.dist / "__pycache__" / "main.cpython-314.pyc"),
            make_file(self.dist / "cotcher.dSYM" / "Contents" / "Info.plist"),
            make_file(self.dist / "cotcher.pdb"),
            make_file(self.dist / "cotcher-2.0.dist-info" / "METADATA"),
        ]
        with self.without(build.DIST_CLEAN_ENABLED_ENV), captured_stdout() as out:
            build.clean_unnecessary_files(self.dist)

        for path in leftovers:
            self.assertTrue(path.exists(), path)
        self.assertIn("would remove:", out.getvalue())
        self.assertIn(build.DIST_CLEAN_ENABLED_ENV, out.getvalue())

    def test_the_enabled_pass_removes_them(self):
        leftover = make_file(self.dist / "__pycache__" / "main.cpython-314.pyc")
        with (
            mock.patch.dict(os.environ, {build.DIST_CLEAN_ENABLED_ENV: "1"}),
            captured_stdout() as out,
        ):
            build.clean_unnecessary_files(self.dist)

        self.assertFalse(leftover.exists())
        self.assertIn("unnecessary files", out.getvalue())

    def test_an_unremovable_target_is_warned_not_silently_skipped(self):
        # Antivirus, an open handle, or a read-only directory can all make
        # unlink fail. Previously that was swallowed, so a build with residue
        # looked identical to a clean pass. Now the warning names the path.
        make_file(self.dist / "cotcher.pdb")
        with (
            mock.patch.dict(os.environ, {build.DIST_CLEAN_ENABLED_ENV: "1"}),
            mock.patch(
                "pathlib.Path.unlink", side_effect=OSError("locked by test")
            ),
            captured_stdout() as out,
        ):
            build.clean_unnecessary_files(self.dist)

        output = out.getvalue()
        self.assertIn("Warning: could not remove", output)
        self.assertIn("locked by test", output)

    def test_runtime_libraries_and_test_named_modules_are_never_targets(self):
        """The R10 regression: pattern cleanup must not gut a working bundle."""
        survivors = [
            make_file(self.dist / "Qt6Test.dll"),
            make_file(self.dist / "cotcher.exe"),
            make_file(self.dist / "cotcher"),
            make_file(self.dist / "_internal" / "python314.dll"),
            make_file(self.dist / "_internal" / "libQt6Core.so"),
            make_file(self.dist / "_internal" / "libQt6Core.dylib"),
            make_file(self.dist / "_internal" / "python3.dll"),
        ]
        doomed = make_file(self.dist / "__pycache__" / "junk.pyc")

        with (
            mock.patch.dict(os.environ, {build.DIST_CLEAN_ENABLED_ENV: "1"}),
            captured_stdout(),
        ):
            build.clean_unnecessary_files(self.dist)

        for path in survivors:
            self.assertTrue(path.exists(), path)
        self.assertFalse(doomed.exists())


class AnalyzeDistSizeTests(TemporaryDistTestCase):
    """analyze_dist_size() measures the bundle and hints at what to drop."""

    def test_missing_dist_directory_is_a_no_op(self):
        with captured_stdout() as out:
            build.analyze_dist_size(self.dist)
        self.assertEqual(out.getvalue(), "")

    def test_an_empty_dist_directory_reports_an_empty_bundle(self):
        self.dist.mkdir(parents=True)
        with captured_stdout() as out:
            build.analyze_dist_size(self.dist)
        self.assertIn("Total dist size: 0.0 MB", out.getvalue())

    def test_reports_size_largest_files_and_every_hint(self):
        make_file(self.dist / "cotcher.exe", 4096)
        big_lib = self.dist / "numpy" / "core" / "libopenblas.dll"
        big_lib.parent.mkdir(parents=True)
        with big_lib.open("wb") as handle:
            handle.truncate(6 * 1024 * 1024)
        make_file(self.dist / "cotcher.pdb", 128)
        make_file(self.dist / "docs" / "manual.txt")

        with captured_stdout() as out:
            build.analyze_dist_size(self.dist)
        text = out.getvalue()

        self.assertIn("Largest files:", text)
        self.assertIn("libopenblas.dll", text)
        self.assertIn("Consider excluding large scientific libraries", text)
        self.assertIn("Found 1 debug symbol files that can be removed", text)
        self.assertIn("Found 1 potentially unnecessary files", text)

    def test_library_names_are_matched_on_whole_path_parts(self):
        """A substring test would flag working libraries such as Qt6Test.dll."""
        make_file(self.dist / "Qt6Test.dll", 8 * 1024 * 1024)
        with captured_stdout() as out:
            build.analyze_dist_size(self.dist)
        text = out.getvalue()

        self.assertNotIn("Consider excluding large scientific libraries", text)
        self.assertNotIn("Found 1 potentially unnecessary files", text)


class RunCommandTests(unittest.TestCase):
    """run_command() is silent on success and prints the child output on failure."""

    def test_success_is_silent(self):
        with captured_stdout() as out:
            self.assertTrue(build.run_command([sys.executable, "-c", "pass"], "boom"))
        self.assertEqual(out.getvalue(), "")

    def test_failure_prints_the_prefix_and_both_streams(self):
        script = "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"
        with captured_stdout() as out:
            ok = build.run_command([sys.executable, "-c", script], "boom")
        text = out.getvalue()

        self.assertFalse(ok)
        self.assertIn("boom", text)
        self.assertIn("out", text)
        self.assertIn("err", text)


class RepositoryAnchorTests(unittest.TestCase):
    """The script is nested one level down, so its anchor must still be the root.

    Every path handed to PyInstaller derives from ``BASE_DIR``. A wrong anchor
    produces a build that succeeds and then fails at run time for want of
    ``config.toml`` and the icon, which no other test would catch.
    """

    def test_base_dir_is_the_repository_root(self):
        self.assertEqual(build.BASE_DIR, Path(__file__).resolve().parent.parent)

    def test_every_derived_path_exists(self):
        for path in (
            build.APP_CONFIG_PATH,
            build.MATCHER_PARAMS_PATH,
            build.MATCHER_DEFAULTS_PATH,
            build.MACOS_SVG_ICON_PATH,
            build.MACOS_ICNS_ICON_PATH,
            build.WINDOWS_ICO_ICON_PATH,
        ):
            with self.subTest(path=path.name):
                self.assertTrue(path.exists(), f"missing build input: {path}")

    def test_the_entry_point_sits_next_to_the_anchor(self):
        self.assertTrue((build.BASE_DIR / "main.py").is_file())


class IconHelperTests(TemporaryDistTestCase):
    """Icon lookup falls back instead of failing the build."""

    def test_windows_icon_is_skipped_off_windows(self):
        with mock.patch.object(build.platform, "system", return_value="Darwin"):
            self.assertIsNone(build.prepare_windows_icon_ico())

    def test_windows_icon_is_returned_when_present(self):
        icon = make_file(self.temp_dir / "icon.ico")
        with (
            mock.patch.object(build.platform, "system", return_value="Windows"),
            mock.patch.object(build, "WINDOWS_ICO_ICON_PATH", icon),
        ):
            self.assertEqual(build.prepare_windows_icon_ico(), str(icon))

    def test_windows_icon_warns_when_missing(self):
        with (
            mock.patch.object(build.platform, "system", return_value="Windows"),
            mock.patch.object(build, "WINDOWS_ICO_ICON_PATH", self.temp_dir / "no.ico"),
            captured_stdout() as out,
        ):
            self.assertIsNone(build.prepare_windows_icon_ico())
        self.assertIn("not found", out.getvalue())

    def test_macos_icon_is_skipped_off_macos(self):
        with mock.patch.object(build.platform, "system", return_value="Windows"):
            self.assertIsNone(build.prepare_macos_icon_icns())

    def test_macos_icon_reuses_an_existing_icns_when_the_svg_is_gone(self):
        icns = make_file(self.temp_dir / "icon.icns")
        with (
            mock.patch.object(build.platform, "system", return_value="Darwin"),
            mock.patch.object(build, "MACOS_SVG_ICON_PATH", self.temp_dir / "no.svg"),
            mock.patch.object(build, "MACOS_ICNS_ICON_PATH", icns),
        ):
            self.assertEqual(build.prepare_macos_icon_icns(), str(icns))

    def test_macos_icon_warns_when_the_conversion_tools_are_absent(self):
        svg = make_file(self.temp_dir / "icon.svg")
        with (
            mock.patch.object(build.platform, "system", return_value="Darwin"),
            mock.patch.object(build, "MACOS_SVG_ICON_PATH", svg),
            mock.patch.object(
                build, "MACOS_ICNS_ICON_PATH", self.temp_dir / "icon.icns"
            ),
            mock.patch.object(shutil, "which", return_value=None),
            captured_stdout() as out,
        ):
            self.assertIsNone(build.prepare_macos_icon_icns())
        self.assertIn("missing tools", out.getvalue())


class SigningGateTests(TemporaryDistTestCase):
    """Signing never runs on its own and fails loudly when it cannot work."""

    def test_signing_is_skipped_off_windows(self):
        with mock.patch.object(build.platform, "system", return_value="Darwin"):
            self.assertTrue(build.sign_windows_executable())

    def test_signing_is_skipped_unless_enabled(self):
        with (
            mock.patch.object(build.platform, "system", return_value="Windows"),
            self.without(build.WINDOWS_SIGN_ENABLED_ENV),
            captured_stdout() as out,
        ):
            self.assertTrue(build.sign_windows_executable())
        self.assertIn("Skipping Windows code signing", out.getvalue())

    def test_signing_fails_when_the_executable_is_missing(self):
        with (
            mock.patch.object(build.platform, "system", return_value="Windows"),
            mock.patch.dict(os.environ, {build.WINDOWS_SIGN_ENABLED_ENV: "1"}),
            contextlib.chdir(self.temp_dir),
            captured_stdout() as out,
        ):
            self.assertFalse(build.sign_windows_executable())
        self.assertIn("not found", out.getvalue())

    def test_signing_fails_without_a_certificate(self):
        make_file(self.temp_dir / "dist" / "cotcher.exe")
        with (
            mock.patch.object(build.platform, "system", return_value="Windows"),
            mock.patch.dict(os.environ, {build.WINDOWS_SIGN_ENABLED_ENV: "1"}),
            contextlib.chdir(self.temp_dir),
            captured_stdout() as out,
        ):
            self.assertFalse(build.sign_windows_executable())
        self.assertIn("no certificate provided", out.getvalue())


if __name__ == "__main__":
    unittest.main()

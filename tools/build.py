#!/usr/bin/env python3
"""Build script - package Cotcher with PyInstaller."""

import os
import platform
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

AUTHOR_SIGNATURE = "Yáng Xīnbīn"
AUTHOR_COPYRIGHT = f"© {AUTHOR_SIGNATURE}"

# The script lives in tools/, but every path it feeds to PyInstaller is relative to
# the repository root, so the anchor must be the parent of this file's directory.
BASE_DIR = Path(__file__).resolve().parent.parent
APP_CONFIG_PATH = BASE_DIR / "config.toml"
CONFIG_DIR_PATH = BASE_DIR / "config"
MATCHER_PARAMS_PATH = CONFIG_DIR_PATH / "matcher_params.toml"
MATCHER_DEFAULTS_PATH = CONFIG_DIR_PATH / "defaults.toml"
MACOS_SVG_ICON_PATH = BASE_DIR / "assets" / "icon.svg"
MACOS_ICNS_ICON_PATH = BASE_DIR / "assets" / "icon.icns"
WINDOWS_ICO_ICON_PATH = BASE_DIR / "assets" / "icon.ico"

WINDOWS_SIGN_ENABLED_ENV = "COTCHER_WINDOWS_SIGN"
WINDOWS_SIGNTOOL_ENV = "WINDOWS_SIGNTOOL_PATH"
WINDOWS_CERT_FILE_ENV = "WINDOWS_SIGN_CERT_FILE"
WINDOWS_CERT_PASSWORD_ENV = "WINDOWS_SIGN_CERT_PASSWORD"  # noqa: S105
WINDOWS_CERT_SHA1_ENV = "WINDOWS_SIGN_CERT_SHA1"
WINDOWS_TIMESTAMP_URL_ENV = "WINDOWS_SIGN_TIMESTAMP_URL"
DEFAULT_TIMESTAMP_URL = "http://timestamp.digicert.com"

DIST_CLEAN_ENABLED_ENV = "COTCHER_CLEAN_DIST"

# Relative on purpose: main() chdirs to BASE_DIR first, so this resolves inside
# the repository. Both dist helpers take it as an argument so they can be pointed
# at a temporary directory in tests.
DEFAULT_DIST_DIR = Path("dist")


def clean_build_files() -> None:
    """Remove previous build artifacts."""
    dirs_to_remove = ["build", "dist", "__pycache__"]
    for dir_name in dirs_to_remove:
        if os.path.exists(dir_name):
            shutil.rmtree(dir_name)
            print(f"Deleted: {dir_name}")


def analyze_dist_size(dist_dir: Path = DEFAULT_DIST_DIR) -> None:
    """Measure the dist directory and print size optimization hints."""
    if not dist_dir.exists():
        return

    print("\nAnalyzing dist directory size...")

    total_size = 0
    file_sizes = []

    # Accumulate the total size and collect per-file information
    for file_path in dist_dir.rglob("*"):
        if file_path.is_file():
            size = file_path.stat().st_size
            total_size += size
            file_sizes.append((file_path, size))

    # Sort by size, largest first
    file_sizes.sort(key=lambda x: x[1], reverse=True)

    print(f"Total dist size: {total_size / (1024 * 1024):.1f} MB")
    print("\nLargest files:")

    # List the ten largest files
    for i, (file_path, size) in enumerate(file_sizes[:10]):
        size_mb = size / (1024 * 1024)
        rel_path = file_path.relative_to(dist_dir)
        print(f"{i + 1:2d}. {rel_path} - {size_mb:.1f} MB")

    # Print optimization hints
    print("\nOptimization suggestions:")

    # Check for oversized scientific libraries
    large_libs = [
        path
        for path, size in file_sizes
        if size > 5 * 1024 * 1024
        and any(
            lib in str(path)
            for lib in ["numpy", "scipy", "pandas", "matplotlib", "tensorflow", "torch"]
        )
    ]
    if large_libs:
        print("- Consider excluding large scientific libraries if not needed")

    # Check for debug symbol files
    debug_files = [
        path for path, size in file_sizes if str(path).endswith((".pdb", ".dSYM"))
    ]
    if debug_files:
        print(f"- Found {len(debug_files)} debug symbol files that can be removed")

    # Check for likely unnecessary files. Match whole path components and suffixes
    # only: a substring test would flag legitimate libraries whose names merely
    # contain one of these words (e.g. "Qt6Test.dll", "libQt6Core.dylib").
    unnecessary_components = {
        "__pycache__",
        "test",
        "tests",
        "doc",
        "docs",
        "example",
        "examples",
        "demo",
        "demos",
    }
    unnecessary_suffixes = (".pyc", ".pyo")
    unnecessary_files = [
        path
        for path, size in file_sizes
        if path.suffix.lower() in unnecessary_suffixes
        or any(part.lower() in unnecessary_components for part in path.parts)
    ]
    if unnecessary_files:
        print(f"- Found {len(unnecessary_files)} potentially unnecessary files")


def _is_dist_cleanup_enabled() -> bool:
    """Whether removing leftover dist files is explicitly enabled."""
    value = os.getenv(DIST_CLEAN_ENABLED_ENV, "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def clean_unnecessary_files(dist_dir: Path = DEFAULT_DIST_DIR) -> None:
    """Report leftover files in dist, removing them only when told to.

    Matching filenames by pattern is unsafe for frozen output: a ``--onedir``
    bundle keeps ``*.pyd`` / ``*.so`` / ``*.dylib`` next to the executable, so
    deleting them breaks the product while the build still reports success. The
    pass is a dry run unless COTCHER_CLEAN_DIST is set, and it only targets
    leftovers that are never loaded at runtime.
    """
    if not dist_dir.exists():
        return

    # Never-loaded leftovers. Extension modules and shared libraries are
    # deliberately absent: one-file builds pack them into the archive, and
    # one-dir builds need them on disk next to the executable.
    patterns_to_remove = [
        "__pycache__",
        "*.dist-info",
        "*.egg-info",
        "*.dSYM",
        "*.pdb",
        "*.pyc",
        "*.pyo",
    ]
    targets = [
        path for pattern in patterns_to_remove for path in dist_dir.rglob(pattern)
    ]
    if not targets:
        return

    if not _is_dist_cleanup_enabled():
        print(f"Found {len(targets)} unnecessary files in dist (report only)")
        for path in targets:
            print(f"  would remove: {path}")
        print(f"Set {DIST_CLEAN_ENABLED_ENV}=1 to remove them")
        return

    removed_count = 0
    total_size_removed = 0

    for file_path in targets:
        try:
            if file_path.is_file():
                total_size_removed += file_path.stat().st_size
                file_path.unlink()
                removed_count += 1
            elif file_path.is_dir():
                # Add up the directory size before removing it
                for sub_path in file_path.rglob("*"):
                    if sub_path.is_file():
                        total_size_removed += sub_path.stat().st_size
                shutil.rmtree(file_path)
                removed_count += 1
        except OSError as error:
            # Surface the miss so an antivirus or an open handle does not
            # masquerade as a clean "nothing to remove" pass.
            print(f"Warning: could not remove {file_path}: {error}")
            continue

    if removed_count > 0:
        size_mb = total_size_removed / (1024 * 1024)
        print(f"Removed {removed_count} unnecessary files ({size_mb:.1f} MB) from dist")


def run_command(cmd: list[str], error_prefix: str) -> bool:
    """Run a command and print stdout/stderr when it fails."""
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode == 0:
        return True

    print(error_prefix)
    if result.stdout:
        print(result.stdout)
    if result.stderr:
        print(result.stderr)
    return False


def prepare_macos_icon_icns() -> str | None:
    """Generate the macOS .icns from assets/icon.svg when possible."""
    if platform.system() != "Darwin":
        return None

    if not MACOS_SVG_ICON_PATH.exists() and MACOS_ICNS_ICON_PATH.exists():
        return str(MACOS_ICNS_ICON_PATH)
    if not MACOS_SVG_ICON_PATH.exists():
        print(
            f"Warning: {MACOS_SVG_ICON_PATH} not found. "
            "Using PyInstaller default macOS icon."
        )
        return None

    missing_tools = [
        tool for tool in ["rsvg-convert", "iconutil"] if shutil.which(tool) is None
    ]
    if missing_tools:
        print(
            "Warning: missing tools for macOS icon generation ("
            + ", ".join(missing_tools)
            + "). Using PyInstaller default macOS icon."
        )
        return None

    iconset_dir = Path("build/icon.iconset")
    if iconset_dir.exists():
        shutil.rmtree(iconset_dir)
    iconset_dir.mkdir(parents=True, exist_ok=True)

    icon_sizes = [
        ("icon_16x16.png", 16),
        ("icon_16x16@2x.png", 32),
        ("icon_32x32.png", 32),
        ("icon_32x32@2x.png", 64),
        ("icon_128x128.png", 128),
        ("icon_128x128@2x.png", 256),
        ("icon_256x256.png", 256),
        ("icon_256x256@2x.png", 512),
        ("icon_512x512.png", 512),
        ("icon_512x512@2x.png", 1024),
    ]

    for filename, size in icon_sizes:
        output_path = iconset_dir / filename
        if not run_command(
            [
                "rsvg-convert",
                "-w",
                str(size),
                "-h",
                str(size),
                str(MACOS_SVG_ICON_PATH),
                "-o",
                str(output_path),
            ],
            "Warning: failed to render macOS icon PNG. Using default macOS icon:",
        ):
            return None

    if not run_command(
        ["iconutil", "-c", "icns", str(iconset_dir), "-o", str(MACOS_ICNS_ICON_PATH)],
        "Warning: failed to build .icns icon. Using PyInstaller default macOS icon:",
    ):
        return None

    print(f"Prepared macOS app icon: {MACOS_ICNS_ICON_PATH}")
    return str(MACOS_ICNS_ICON_PATH)


def prepare_windows_icon_ico() -> str | None:
    """Return the custom Windows .ico icon path when available."""
    if platform.system() != "Windows":
        return None

    if WINDOWS_ICO_ICON_PATH.exists():
        return str(WINDOWS_ICO_ICON_PATH)

    print(
        f"Warning: {WINDOWS_ICO_ICON_PATH} not found. "
        "Using PyInstaller default Windows icon."
    )
    return None


def embed_author_signature_in_artifacts() -> None:
    """Embed the author signature into the build artifacts metadata."""
    app_plist_path = Path("dist/cotcher.app/Contents/Info.plist")
    if not app_plist_path.exists():
        return

    try:
        with app_plist_path.open("rb") as plist_file:
            plist_data = plistlib.load(plist_file)

        plist_data["CotcherAuthorSignature"] = AUTHOR_SIGNATURE
        plist_data["NSHumanReadableCopyright"] = AUTHOR_COPYRIGHT

        with app_plist_path.open("wb") as plist_file:
            plistlib.dump(plist_data, plist_file, sort_keys=False)

        print(f"Embedded author signature into: {app_plist_path}")
    except Exception as error:  # noqa: BLE001 - signature injection failure only warns
        print(f"Warning: failed to embed author signature: {error!s}")


def _is_windows_sign_enabled() -> bool:
    """Whether Windows Authenticode signing is explicitly enabled."""
    value = os.getenv(WINDOWS_SIGN_ENABLED_ENV, "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def sign_windows_executable() -> bool:
    """Sign dist/cotcher.exe with signtool when signing is enabled."""
    if platform.system() != "Windows":
        return True

    if not _is_windows_sign_enabled():
        print(
            "Skipping Windows code signing "
            f"(set {WINDOWS_SIGN_ENABLED_ENV}=1 to enable)."
        )
        return True

    exe_path = Path("dist/cotcher.exe")
    if not exe_path.exists():
        print(f"Error: executable to sign not found: {exe_path}")
        return False

    signtool = os.getenv(WINDOWS_SIGNTOOL_ENV, "").strip() or "signtool"

    cert_file = os.getenv(WINDOWS_CERT_FILE_ENV, "").strip()
    cert_sha1 = os.getenv(WINDOWS_CERT_SHA1_ENV, "").strip()
    cert_password = os.getenv(WINDOWS_CERT_PASSWORD_ENV, "")
    timestamp_url = os.getenv(WINDOWS_TIMESTAMP_URL_ENV, "").strip()
    timestamp_url = timestamp_url or DEFAULT_TIMESTAMP_URL

    if not cert_file and not cert_sha1:
        print(
            "Error: signing enabled but no certificate provided. "
            f"Set {WINDOWS_CERT_FILE_ENV} or {WINDOWS_CERT_SHA1_ENV}."
        )
        return False

    cmd = [signtool, "sign", "/fd", "SHA256", "/td", "SHA256"]

    if cert_file:
        cmd.extend(["/f", cert_file])
        if cert_password:
            cmd.extend(["/p", cert_password])
    else:
        cmd.extend(["/sha1", cert_sha1])

    if timestamp_url:
        cmd.extend(["/tr", timestamp_url])

    cmd.append(str(exe_path))

    print(f"Signing Windows executable: {exe_path}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError as error:
        print(f"Windows signing failed: {error!s}")
        return False

    if result.returncode != 0:
        print("Windows signing failed:")
        if result.stdout:
            print(result.stdout)
        if result.stderr:
            print(result.stderr)
        return False

    print("Windows executable signed successfully.")
    return True


def build_executable() -> bool:
    """Build the executable with size optimization flags."""
    print("Starting build executable...")

    # Base PyInstaller command with size optimization flags
    data_separator = ";" if platform.system() == "Windows" else ":"

    base_cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "main.py",
        "--name=cotcher",
        "--windowed",
        "--onefile",
        "--clean",
        "--noconfirm",
        # Keep the generated .spec inside build/ instead of dropping it in the root.
        "--specpath=build",
        "--strip",
        "--optimize=2",
        "--noupx",
        f"--add-data={MACOS_SVG_ICON_PATH}{data_separator}assets",
        f"--add-data={APP_CONFIG_PATH}{data_separator}.",
        f"--add-data={MATCHER_PARAMS_PATH}{data_separator}config",
        f"--add-data={MATCHER_DEFAULTS_PATH}{data_separator}config",
    ]

    # Platform-specific flags
    if platform.system() == "Darwin":
        macos_icon_path = prepare_macos_icon_icns()
        cmd = [*base_cmd, "--osx-bundle-identifier=com.cotcher.app"]
        if macos_icon_path:
            cmd.append(f"--icon={macos_icon_path}")
    elif platform.system() == "Windows":
        windows_icon_path = prepare_windows_icon_ico()
        if windows_icon_path:
            print(f"Using Windows executable icon: {windows_icon_path}")
        cmd = (
            [*base_cmd, f"--icon={windows_icon_path}"]
            if windows_icon_path
            else base_cmd
        )
    else:
        cmd = base_cmd

    result = subprocess.run(cmd, capture_output=True, text=True, check=False)

    if result.returncode != 0:
        print("Build failed:")
        print(result.stderr)
        return False

    print("Build successful!")

    embed_author_signature_in_artifacts()

    if not sign_windows_executable():
        return False

    # Strip unnecessary files to shrink the output
    clean_unnecessary_files()

    # Measure the final size and report optimization feedback
    analyze_dist_size()

    return True


def create_package() -> None:
    """Create the distribution package."""
    system = platform.system()

    if system == "Windows":
        create_windows_package()
    elif system == "Darwin":
        create_macos_package()
    elif system == "Linux":
        create_linux_package()
    else:
        print(f"Unsupported platform: {system}")


def create_windows_package() -> None:
    """Create the Windows ZIP package."""
    print("Creating Windows ZIP package...")

    # Check that the Windows executable (.exe) exists
    exe_file = Path("dist/cotcher.exe")
    if exe_file.exists():
        # Archive the executable into a ZIP
        shutil.make_archive("cotcher-windows", "zip", "dist")
        print("Created: cotcher-windows.zip")
    else:
        print("Error: dist/cotcher.exe does not exist")
        return


def create_macos_package() -> None:
    """Create the macOS DMG image."""
    print("Creating macOS DMG package...")

    # Check that the .app bundle or the plain executable exists
    app_dir = Path("dist/cotcher.app")

    if app_dir.exists():
        source_dir = app_dir
    else:
        print("Error: dist/cotcher.app or dist/cotcher does not exist")
        return

    # Call hdiutil to create the DMG
    dmg_name = "cotcher-macos.dmg"
    result = subprocess.run(
        [
            "/usr/bin/hdiutil",
            "create",
            "-volname",
            "Cotcher",
            "-srcfolder",
            str(source_dir),
            "-ov",
            "-format",
            "UDZO",
            dmg_name,
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    if result.returncode == 0:
        print(f"Created: {dmg_name}")
    else:
        print("DMG creation failed:")
        print(result.stderr)


def create_linux_package() -> None:
    """Create the Linux tar.gz package."""
    print("Creating Linux tar.gz package...")

    exe_file = Path("dist/cotcher")
    if not exe_file.exists():
        print("Error: dist/cotcher does not exist")
        return

    shutil.make_archive("cotcher-linux", "gztar", "dist")
    print("Created: cotcher-linux.tar.gz")


def main() -> None:
    """Entry point."""
    print("Cotcher Build Tool")
    print("==================")
    os.chdir(BASE_DIR)

    # Remove previous build artifacts
    clean_build_files()

    # Build the executable
    if build_executable():
        # Create the distribution package
        create_package()
        # build_minimal_version()
        print("\nPackaging complete!")
    else:
        print("\nPackaging failed!")
        sys.exit(1)


if __name__ == "__main__":
    main()

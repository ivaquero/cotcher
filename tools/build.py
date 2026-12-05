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
    file_sizes = [
        (path, path.stat().st_size) for path in dist_dir.rglob("*") if path.is_file()
    ]
    file_sizes.sort(key=lambda x: x[1], reverse=True)
    total_size = sum(size for _, size in file_sizes)
    print(f"Total dist size: {total_size / (1024 * 1024):.1f} MB")
    print("\nLargest files:")
    for i, (file_path, size) in enumerate(file_sizes[:10]):
        rel_path = file_path.relative_to(dist_dir)
        print(f"{i + 1:2d}. {rel_path} - {size / (1024 * 1024):.1f} MB")
    print("\nOptimization suggestions:")
    libraries = ("numpy", "scipy", "pandas", "matplotlib", "tensorflow", "torch")
    if any(
        size > 5 * 1024 * 1024 and any(lib in str(path) for lib in libraries)
        for path, size in file_sizes
    ):
        print("- Consider excluding large scientific libraries if not needed")
    if debug_count := sum(str(p).endswith((".pdb", ".dSYM")) for p, _ in file_sizes):
        print(f"- Found {debug_count} debug symbol files that can be removed")
    # Match whole path components and suffixes only: a substring test would flag
    # legitimate libraries such as "Qt6Test.dll" or "libQt6Core.dylib".
    dir_names = "__pycache__ test tests doc docs example examples demo demos"
    dirs = set(dir_names.split())
    unnecessary = [
        p
        for p, _ in file_sizes
        if p.suffix.lower() in (".pyc", ".pyo")
        or any(part.lower() in dirs for part in p.parts)
    ]
    if unnecessary:
        print(f"- Found {len(unnecessary)} potentially unnecessary files")


def _is_env_flag_enabled(name: str) -> bool:
    """Whether an opt-in environment flag is explicitly enabled."""
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _is_dist_cleanup_enabled() -> bool:
    """Whether removing leftover dist files is explicitly enabled."""
    return _is_env_flag_enabled(DIST_CLEAN_ENABLED_ENV)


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
    # Never-loaded leftovers; extension modules and shared libraries stay because
    # one-file builds pack them and one-dir builds need them on disk.
    pattern_text = "__pycache__ *.dist-info *.egg-info *.dSYM *.pdb *.pyc *.pyo"
    patterns = pattern_text.split()
    targets = [path for pattern in patterns for path in dist_dir.rglob(pattern)]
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
            elif file_path.is_dir():
                total_size_removed += sum(
                    p.stat().st_size for p in file_path.rglob("*") if p.is_file()
                )
                shutil.rmtree(file_path)
            else:
                continue
            removed_count += 1
        except OSError as error:
            # Surface the miss so an open handle cannot masquerade as a clean pass.
            print(f"Warning: could not remove {file_path}: {error}")
    if removed_count > 0:
        size_mb = total_size_removed / (1024 * 1024)
        print(f"Removed {removed_count} unnecessary files ({size_mb:.1f} MB) from dist")


def run_command(cmd: list[str], error_prefix: str) -> bool:
    """Run a command and print stdout/stderr when it fails."""
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode == 0:
        return True

    print(error_prefix)
    for stream in filter(None, (result.stdout, result.stderr)):
        print(stream)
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
    missing = [t for t in ("rsvg-convert", "iconutil") if shutil.which(t) is None]
    if missing:
        print(
            "Warning: missing tools for macOS icon generation ("
            + ", ".join(missing)
            + "). Using PyInstaller default macOS icon."
        )
        return None
    iconset_dir = Path("build/icon.iconset")
    if iconset_dir.exists():
        shutil.rmtree(iconset_dir)
    iconset_dir.mkdir(parents=True, exist_ok=True)
    sizes = (16, 32, 128, 256, 512)
    icon_sizes = [
        (f"icon_{n}x{n}{suffix}.png", px)
        for n in sizes
        for suffix, px in zip(("", "@2x"), (n, n * 2))
    ]
    err = "Warning: failed to render macOS icon PNG. Using default macOS icon:"
    for filename, size in icon_sizes:
        output = iconset_dir / filename
        args = ["rsvg-convert", "-w", str(size), "-h", str(size)]
        args += [str(MACOS_SVG_ICON_PATH), "-o", str(output)]
        if not run_command(args, err):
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
    return _is_env_flag_enabled(WINDOWS_SIGN_ENABLED_ENV)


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
        cmd += ["/f", cert_file]
        if cert_password:
            cmd += ["/p", cert_password]
    else:
        cmd += ["/sha1", cert_sha1]
    if timestamp_url:
        cmd += ["/tr", timestamp_url]
    cmd.append(str(exe_path))

    print(f"Signing Windows executable: {exe_path}")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except OSError as error:
        print(f"Windows signing failed: {error!s}")
        return False

    if result.returncode != 0:
        print("Windows signing failed:")
        for stream in filter(None, (result.stdout, result.stderr)):
            print(stream)
        return False
    print("Windows executable signed successfully.")
    return True


def build_executable() -> bool:
    """Build the executable with size optimization flags."""
    print("Starting build executable...")
    # Base PyInstaller command with size optimization flags
    system = platform.system()
    data_separator = ";" if system == "Windows" else ":"
    base_cmd = [sys.executable, "-m", "PyInstaller", "main.py", "--name=cotcher"]
    base_cmd += ["--windowed", "--onefile", "--clean", "--noconfirm"]
    # Keep the generated .spec inside build/ instead of dropping it in the root.
    base_cmd += ["--specpath=build", "--strip", "--optimize=2", "--noupx"]
    # Bundle every icon form: the runtime prefers a raster icon because a frozen
    # build may lack Qt's SVG image plugin, and the raster file has to be inside
    # the archive for that fallback to exist.
    for icon_asset in (
        MACOS_SVG_ICON_PATH,
        WINDOWS_ICO_ICON_PATH,
        MACOS_ICNS_ICON_PATH,
    ):
        if icon_asset.is_file():
            base_cmd += [f"--add-data={icon_asset}{data_separator}assets"]
    base_cmd += [f"--add-data={APP_CONFIG_PATH}{data_separator}."]
    base_cmd += [f"--add-data={MATCHER_PARAMS_PATH}{data_separator}config"]
    base_cmd += [f"--add-data={MATCHER_DEFAULTS_PATH}{data_separator}config"]

    # Platform-specific flags
    icon_path = None
    cmd = [*base_cmd]
    if system == "Darwin":
        icon_path = prepare_macos_icon_icns()
        cmd.append("--osx-bundle-identifier=com.cotcher.app")
    elif system == "Windows":
        icon_path = prepare_windows_icon_ico()
        if icon_path:
            print(f"Using Windows executable icon: {icon_path}")
    if icon_path:
        cmd.append(f"--icon={icon_path}")
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        print("Build failed:")
        print(result.stderr)
        return False
    print("Build successful!")
    embed_author_signature_in_artifacts()
    if not sign_windows_executable():
        return False
    # Strip unnecessary files, then measure the final size for optimization hints.
    clean_unnecessary_files()
    analyze_dist_size()
    return True


def create_package() -> None:
    """Build the platform's distribution archive from dist/."""
    system = platform.system()
    if system == "Darwin":
        source = Path("dist/cotcher.app")
        if not source.exists():
            print("Error: dist/cotcher.app does not exist")
            return
        print("Creating macOS DMG package...")
        cmd = ["/usr/bin/hdiutil", "create", "-volname", "Cotcher", "-srcfolder"]
        cmd += [str(source), "-ov", "-format", "UDZO", "cotcher-macos.dmg"]
        result = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if result.returncode == 0:
            print("Created: cotcher-macos.dmg")
        else:
            print("DMG creation failed:")
            print(result.stderr)
        return

    spec = {
        "Windows": ("Windows ZIP", "cotcher-windows", "zip", "dist/cotcher.exe", "zip"),
        "Linux": ("Linux tar.gz", "cotcher-linux", "gztar", "dist/cotcher", "tar.gz"),
    }.get(system)
    if spec is None:
        print(f"Unsupported platform: {system}")
        return
    label, name, fmt, exe, extension = spec
    if not Path(exe).exists():
        print(f"Error: {exe} does not exist")
        return
    print(f"Creating {label} package...")
    shutil.make_archive(name, fmt, "dist")
    print(f"Created: {name}.{extension}")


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
        print("\nPackaging complete!")
    else:
        print("\nPackaging failed!")
        sys.exit(1)


if __name__ == "__main__":
    main()

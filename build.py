#!/usr/bin/env python3
"""Build script - Package Cotcher application using PyInstaller."""

import os
import platform
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

AUTHOR_SIGNATURE = "Yáng Xīnbīn"
AUTHOR_COPYRIGHT = f"© {AUTHOR_SIGNATURE}"

BASE_DIR = Path(__file__).resolve().parent
MACOS_SVG_ICON_PATH = BASE_DIR / "assets" / "icon.svg"
MACOS_ICNS_ICON_PATH = BASE_DIR / "assets" / "icon.icns"
WINDOWS_ICO_ICON_PATH = BASE_DIR / "assets" / "icon.ico"
WINDOWS_DIST_DIR = Path("dist/cotcher")
WINDOWS_EXE_PATH = WINDOWS_DIST_DIR / "cotcher.exe"

WINDOWS_SIGN_ENABLED_ENV = "COTCHER_WINDOWS_SIGN"
WINDOWS_SIGNTOOL_ENV = "WINDOWS_SIGNTOOL_PATH"
WINDOWS_CERT_FILE_ENV = "WINDOWS_SIGN_CERT_FILE"
WINDOWS_CERT_PASSWORD_ENV = "WINDOWS_SIGN_CERT_PASSWORD"  # noqa: S105
WINDOWS_CERT_SHA1_ENV = "WINDOWS_SIGN_CERT_SHA1"
WINDOWS_TIMESTAMP_URL_ENV = "WINDOWS_SIGN_TIMESTAMP_URL"
DEFAULT_TIMESTAMP_URL = "http://timestamp.digicert.com"


def clean_build_files():
    """Clean build files."""
    dirs_to_remove = ["build", "dist", "__pycache__"]
    for dir_name in dirs_to_remove:
        if os.path.exists(dir_name):
            shutil.rmtree(dir_name)
            print(f"Deleted: {dir_name}")


def analyze_dist_size():
    """Analyze the size of files in dist directory and provide optimization suggestions."""
    if not os.path.exists("dist"):
        return None

    print("\nAnalyzing dist directory size...")

    total_size = 0
    file_sizes = []

    # Calculate total size and collect file information
    for file_path in Path("dist").rglob("*"):
        if file_path.is_file():
            size = file_path.stat().st_size
            total_size += size
            file_sizes.append((file_path, size))

    # Sort by size (largest first)
    file_sizes.sort(key=lambda x: x[1], reverse=True)

    print(f"Total dist size: {total_size / (1024 * 1024):.1f} MB")
    print("\nLargest files:")

    # Show top 10 largest files
    for i, (file_path, size) in enumerate(file_sizes[:10]):
        size_mb = size / (1024 * 1024)
        rel_path = file_path.relative_to(Path("dist"))
        print(f"{i + 1:2d}. {rel_path} - {size_mb:.1f} MB")

    # Provide optimization suggestions
    print("\nOptimization suggestions:")

    # Check for large Python libraries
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

    # Check for debug symbols
    debug_files = [
        path for path, size in file_sizes if str(path).endswith((".pdb", ".dSYM"))
    ]
    if debug_files:
        print(f"- Found {len(debug_files)} debug symbol files that can be removed")

    # Check for unnecessary files
    unnecessary_patterns = [
        "test",
        "doc",
        "example",
        "demo",
        "__pycache__",
        ".pyc",
        ".pyo",
    ]
    unnecessary_files = [
        path
        for path, size in file_sizes
        if any(pattern in str(path).lower() for pattern in unnecessary_patterns)
    ]
    if unnecessary_files:
        print(f"- Found {len(unnecessary_files)} potentially unnecessary files")

    return total_size


def clean_unnecessary_files():
    """Clean unnecessary files from dist directory to reduce size."""
    if not os.path.exists("dist"):
        return

    # Files and patterns to remove
    patterns_to_remove = [
        "*.pyc",
        "*.pyo",
        "*.pyd",  # Python bytecode
        "*.so",
        "*.dylib",  # Shared libraries (keep only essential ones)
        "__pycache__",
        "*.egg-info",  # Python cache and metadata
        "*.dist-info",
        "*.egg",  # Package metadata
        "test*",
        "*test*",  # Test files
        "doc*",
        "*doc*",  # Documentation
        "example*",
        "*example*",  # Examples
        "demo*",
        "*demo*",  # Demos
        "*.pdb",  # Windows debug symbols
        "*.dSYM",  # macOS debug symbols
    ]

    removed_count = 0
    total_size_removed = 0

    for pattern in patterns_to_remove:
        for file_path in Path("dist").rglob(pattern):
            try:
                file_size = 0
                if file_path.is_file():
                    file_size = file_path.stat().st_size
                    file_path.unlink()
                    removed_count += 1
                    total_size_removed += file_size
                elif file_path.is_dir():
                    # Calculate directory size before removal
                    for sub_path in file_path.rglob("*"):
                        if sub_path.is_file():
                            total_size_removed += sub_path.stat().st_size
                    shutil.rmtree(file_path)
                    removed_count += 1
            except (OSError, PermissionError):
                # Skip files that can't be removed
                continue

    if removed_count > 0:
        size_mb = total_size_removed / (1024 * 1024)
        print(f"Removed {removed_count} unnecessary files ({size_mb:.1f} MB) from dist")


def run_command(cmd: list[str], error_prefix: str) -> bool:
    """Run a command and print stdout/stderr when it fails."""
    result = subprocess.run(cmd, capture_output=True, text=True)  # noqa: S603
    if result.returncode == 0:
        return True

    print(error_prefix)
    if result.stdout:
        print(result.stdout)
    if result.stderr:
        print(result.stderr)
    return False


def prepare_macos_icon_icns() -> str | None:
    """Generate macOS .icns from assets/icon.svg when possible."""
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
            "Warning: failed to render macOS icon PNG. Using PyInstaller default macOS icon:",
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
    """Return custom Windows .ico icon path when available."""
    if platform.system() != "Windows":
        return None

    if WINDOWS_ICO_ICON_PATH.exists():
        return str(WINDOWS_ICO_ICON_PATH)

    print(
        f"Warning: {WINDOWS_ICO_ICON_PATH} not found. "
        "Using PyInstaller default Windows icon."
    )
    return None


def create_spec_file():
    """Create optimized PyInstaller spec file for minimal size."""
    spec_content = """# -*- mode: python ; coding: utf-8 -*-

import platform

block_cipher = None
app_icon = 'assets/icon.ico' if platform.system() == 'Windows' else 'assets/icon.icns'

# Exclude large unnecessary modules to reduce size (基于import分析结果)
EXCLUDED_MODULES = [
    # 标准库模块 (基于实际分析结果)
    'uuid', 'codecs', 'email', 'socket', 'itertools', 'ftplib', 'secrets', 'html', 'math', 'hashlib', 'trace', 'locale', 'keyword', 'pickletools', 'atexit', 'tempfile', 'rlcompleter', 'inspect', 'xml', 'csv', 'abc', 'dis', 'gettext', 'pdb', 'enum', 'contextvars', 'functools', 'timeit', 'statistics', 'hmac', 'gc', 'dbm', 'weakref', 'struct', 'calendar', 'symbol', 'signal', 'pickle', 'mailbox', 'ctypes', 'code', 'multiprocessing', 'faulthandler', 'shelve', 'asyncio', 'os', 'dataclasses', 'stringprep', 'copy', 'sqlite3', 'threading', 'token', 'tokenize', 'pprint', 'cmath', 'profile', 'fractions', 'typing', 'subprocess', 'py_compile', 'gzip', 'pyclbr', 'lzma', 'random', 'shutil', 'bz2', 'array', 'xmlrpc', 'http', 'datetime', 'mmap', 'pstats', 'reprlib', 'codeop', 'readline', 'graphlib', 'wsgiref', 'decimal', '__future__', 'tracemalloc', 'json', 'concurrent', 'encodings', 'smtplib', 'collections', 'urllib', 'tarfile', 'warnings', 'cProfile', 'symtable', 'linecache', 'compileall', 'numbers', 'filecmp', 'zipfile', 'ssl', 'contextlib', 'types', 'unicodedata', 'traceback',
    # 其他大型模块
    'tkinter', 'idlelib', 'turtle', 'pygame', 'PIL', 'pillow',
    # 开发工具
    'pdb', 'profile', 'cProfile', 'trace', 'traceback', 'doctest',
    # 测试框架
    'pytest', 'unittest', 'test', 'testing',
    # Qt未使用的模块
    'PySide6.QtDBus', 'PySide6.QtNetwork', 'PySide6.QtSvg',
    'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets',
    'PySide6.QtMultimedia', 'PySide6.QtOpenGL', 'PySide6.QtSql',
    'PySide6.QtTest', 'PySide6.QtXml',
]

# PySide6 minimal imports - 基于实际分析结果
PYSIDE6_MODULES = [
    'PySide6.QtCore',
    'PySide6.QtGui',
    'PySide6.QtWidgets',
]

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('assets/icon.svg', 'assets')],
    hiddenimports=PYSIDE6_MODULES + ['rapidfuzz'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDED_MODULES,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
    optimize=2,  # Enable Python bytecode optimization
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher, optimize=2)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='cotcher',
    debug=False,
    bootloader_ignore_signals=False,
    strip=True,  # Enable binary stripping
    upx=True,
    upx_exclude=['vcruntime140.dll'],  # Exclude problematic DLLs from UPX
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=True,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=app_icon,
)

# Create macOS .app package
if platform.system() == 'Darwin':
    app = BUNDLE(
        exe,
        name='cotcher.app',
        icon='assets/icon.icns',
        bundle_identifier='com.cotcher.app',
        info_plist={
            'CFBundleName': 'Cotcher',
            'CFBundleDisplayName': 'Cotcher',
            'CFBundleShortVersionString': '1.0.0',
            'CFBundleVersion': '1.0.0',
            'CFBundleIdentifier': 'com.cotcher.app',
            'NSHighResolutionCapable': 'True',
            'LSUIElement': 'False',  # Show in dock
            'CotcherAuthorSignature': 'Yáng Xīnbīn',
            'NSHumanReadableCopyright': '© Yáng Xīnbīn',
        },
    )
"""

    with open("cotcher.spec", "w", encoding="utf-8") as f:
        f.write(spec_content)
    print("Created: cotcher.spec")


def embed_author_signature_in_artifacts():
    """Embed author signature into compiled artifacts metadata."""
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
    except Exception as error:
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
            f"Skipping Windows code signing (set {WINDOWS_SIGN_ENABLED_ENV}=1 to enable)."
        )
        return True

    exe_path = WINDOWS_EXE_PATH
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
        result = subprocess.run(cmd, capture_output=True, text=True)  # noqa: S603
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


def build_executable():
    """Build executable file with size optimization."""
    print("Starting build executable...")

    # Base PyInstaller command with optimization flags
    data_separator = ";" if platform.system() == "Windows" else ":"
    package_mode = "--onedir" if platform.system() == "Windows" else "--onefile"

    base_cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "main.py",
        "--name=cotcher",
        "--windowed",
        package_mode,
        "--clean",
        "--noconfirm",
        "--strip",  # Strip debug symbols
        "--optimize=2",  # Python bytecode optimization
        "--noupx",  # Disable UPX for now to avoid potential issues
        f"--add-data={MACOS_SVG_ICON_PATH}{data_separator}assets",
    ]

    # Platform-specific options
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

    result = subprocess.run(cmd, capture_output=True, text=True)  # noqa: S603

    if result.returncode != 0:
        print("Build failed:")
        print(result.stderr)
        return False

    print("Build successful!")

    embed_author_signature_in_artifacts()

    if not sign_windows_executable():
        return False

    # Clean unnecessary files to reduce size
    clean_unnecessary_files()

    # Analyze final size and provide optimization feedback
    analyze_dist_size()

    return True


def create_package():
    """Create distribution package."""
    system = platform.system()

    if system == "Windows":
        create_windows_package()
    elif system == "Darwin":
        create_macos_package()
    else:
        print(f"Unsupported platform: {system}")


def create_windows_package():
    """Create Windows ZIP package."""
    print("Creating Windows ZIP package...")

    # Check for Windows executable inside the onedir package.
    exe_file = WINDOWS_EXE_PATH
    if exe_file.exists():
        # Create ZIP file containing the executable and runtime DLLs.
        shutil.make_archive("cotcher-windows", "zip", WINDOWS_DIST_DIR, ".")
        print("Created: cotcher-windows.zip")
    else:
        print(f"Error: {exe_file} does not exist")
        return


def create_macos_package():
    """Create macOS DMG package."""
    print("Creating macOS DMG package...")

    # Check if .app package or regular executable exists
    app_dir = Path("dist/cotcher.app")

    if app_dir.exists():
        source_dir = app_dir
    else:
        print("Error: dist/cotcher.app or dist/cotcher does not exist")
        return

    # Use hdiutil to create DMG
    dmg_name = "cotcher-macos.dmg"
    result = subprocess.run(  # noqa: S603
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
    )

    if result.returncode == 0:
        print(f"Created: {dmg_name}")
    else:
        print("DMG creation failed:")
        print(result.stderr)


def main():
    """Main function."""
    print("Cotcher Build Tool")
    print("==================")
    os.chdir(BASE_DIR)

    # Clean old build files
    clean_build_files()

    # Create spec file
    create_spec_file()

    # Build executable file
    if build_executable():
        # Create distribution package
        create_package()
        # build_minimal_version()
        print("\nPackaging complete!")
    else:
        print("\nPackaging failed!")
        sys.exit(1)


if __name__ == "__main__":
    main()

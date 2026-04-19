#!/usr/bin/env python3
"""Build script - Package Cotcher application using PyInstaller."""

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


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


def create_spec_file():
    """Create optimized PyInstaller spec file for minimal size."""
    spec_content = """# -*- mode: python ; coding: utf-8 -*-

import platform

block_cipher = None

# Exclude large unnecessary modules to reduce size (基于import分析结果)
EXCLUDED_MODULES = [
    # 标准库模块 (基于实际分析结果)
    'uuid', 'codecs', 'email', 'socket', 'itertools', 'ftplib', 'secrets', 'html', 'math', 'hashlib', 'trace', 'locale', 'keyword', 'pickletools', 'atexit', 'tempfile', 'rlcompleter', 'inspect', 'xml', 'csv', 'abc', 'dis', 'gettext', 'pdb', 'enum', 'contextvars', 'functools', 'timeit', 'statistics', 'hmac', 'gc', 'dbm', 'weakref', 'struct', 'calendar', 'symbol', 'signal', 'pickle', 'mailbox', 'ctypes', 'code', 'multiprocessing', 'faulthandler', 'shelve', 'asyncio', 'os', 'dataclasses', 'stringprep', 'copy', 'sqlite3', 'threading', 'token', 'tokenize', 'pprint', 'cmath', 'profile', 'fractions', 'typing', 'subprocess', 'py_compile', 'gzip', 'pyclbr', 'lzma', 'random', 'shutil', 'bz2', 'array', 'xmlrpc', 'http', 'datetime', 'mmap', 'pstats', 'reprlib', 'codeop', 'readline', 'graphlib', 'wsgiref', 'decimal', '__future__', 'tracemalloc', 'json', 'concurrent', 'encodings', 'smtplib', 'collections', 'urllib', 'tarfile', 'warnings', 'cProfile', 'symtable', 'linecache', 'compileall', 'numbers', 'filecmp', 'zipfile', 'ssl', 'contextlib', 'types', 'unicodedata', 'traceback',
    # 大型科学计算库
    'numpy', 'scipy', 'pandas', 'matplotlib', 'sklearn', 'tensorflow', 'torch',
    # Web框架
    'django', 'flask', 'tornado', 'fastapi', 'requests', 'urllib3', 'aiohttp',
    # 数据库库
    'sqlalchemy', 'pymongo', 'redis',
    # 其他大型模块
    'tkinter', 'idlelib', 'turtle', 'pygame', 'PIL', 'pillow',
    # 开发工具
    'pdb', 'profile', 'cProfile', 'trace', 'traceback', 'doctest',
    # 测试框架
    'pytest', 'unittest', 'test', 'testing',
    # Qt未使用的模块
    'PyQt6.QtWebEngine', 'PyQt6.QtWebKit', 'PyQt6.QtMultimedia', 'PyQt6.QtNetwork',
    'PyQt6.QtOpenGL', 'PyQt6.QtSql', 'PyQt6.QtTest', 'PyQt6.QtXml',
]

# PyQt6 minimal imports - 基于实际分析结果
PYQT6_MODULES = [
    'PyQt6.QtCore',
    'PyQt6.QtGui',
    'PyQt6.QtWidgets',
]

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=PYQT6_MODULES + ['rapidfuzz'],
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
    icon=None,
)

# Create macOS .app package
if platform.system() == 'Darwin':
    app = BUNDLE(
        exe,
        name='cotcher.app',
        icon=None,
        bundle_identifier='com.cotcher.app',
        info_plist={
            'CFBundleName': 'Cotcher',
            'CFBundleDisplayName': 'Cotcher',
            'CFBundleShortVersionString': '1.0.0',
            'CFBundleVersion': '1.0.0',
            'CFBundleIdentifier': 'com.cotcher.app',
            'NSHighResolutionCapable': 'True',
            'LSUIElement': 'False',  # Show in dock
        },
    )
"""

    with open("cotcher.spec", "w", encoding="utf-8") as f:
        f.write(spec_content)
    print("Created: cotcher.spec")


def build_executable():
    """Build executable file with size optimization."""
    print("Starting build executable...")

    # Base PyInstaller command with optimization flags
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
        "--strip",  # Strip debug symbols
        "--optimize=2",  # Python bytecode optimization
        "--noupx",  # Disable UPX for now to avoid potential issues
    ]

    # Platform-specific options
    if platform.system() == "Darwin":
        cmd = [*base_cmd, "--osx-bundle-identifier=com.cotcher.app"]
    else:
        cmd = base_cmd

    result = subprocess.run(cmd, capture_output=True, text=True)  # noqa: S603

    if result.returncode != 0:
        print("Build failed:")
        print(result.stderr)
        return False

    print("Build successful!")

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

    # Check for Windows executable (with .exe extension)
    exe_file = Path("dist/cotcher.exe")
    if exe_file.exists():
        # Create ZIP file containing the executable
        shutil.make_archive("cotcher-windows", "zip", "dist")
        print("Created: cotcher-windows.zip")
    else:
        print("Error: dist/cotcher.exe does not exist")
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


def build_minimal_version():
    """Build minimal version using only essential dependencies."""
    print("\nBuilding minimal version...")

    # Create a temporary virtual environment
    venv_path = Path(".venv")

    # Create virtual environment
    # subprocess.run(["uv", "venv"], check=True)
    # subprocess.run(["uv", "add", "rapidfuzz", "pyqt6", "pyinstaller"], check=True)

    # Get the Python executable in the virtual environment
    if platform.system() == "Windows":
        venv_python = venv_path / "Scripts" / "python.exe"
    else:
        venv_python = venv_path / "bin" / "python"

    # Install minimal requirements

    # Build with minimal dependencies
    cmd = [
        str(venv_python),
        "-m",
        "PyInstaller",
        "main.py",
        "--name=cotcher-minimal",
        "--windowed",
        "--onefile",
        "--clean",
        "--noconfirm",
        "--strip",
        "--optimize=2",
        "--noupx",
    ]

    if platform.system() == "Darwin":
        cmd.append("--osx-bundle-identifier=com.cotcher.app")

    result = subprocess.run(cmd, capture_output=True, text=True)  # noqa: S603

    # Clean up virtual environment
    # shutil.rmtree(venv_path)

    if result.returncode == 0:
        print("Minimal build successful!")
        # Analyze the minimal version
        if os.path.exists("dist/cotcher-minimal") or os.path.exists(
            "dist/cotcher-minimal.exe"
        ):
            print("\nAnalyzing minimal version size:")
            minimal_size = 0
            for file_path in Path("dist").rglob("cotcher-minimal*"):
                if file_path.is_file():
                    minimal_size += file_path.stat().st_size

            print(f"Minimal version size: {minimal_size / (1024 * 1024):.1f} MB")
            return True
    else:
        print("Minimal build failed:")
        print(result.stderr)
        return False
    return None


def main():
    """Main function."""
    print("Cotcher Build Tool")
    print("==================")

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

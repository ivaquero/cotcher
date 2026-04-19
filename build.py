#!/usr/bin/env python3
"""Build script - Package Cotcher application using Nuitka."""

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


def analyze_build_size():
    """Analyze the size of built executable and provide optimization suggestions."""
    # Look for executable files
    patterns = ["cotcher", "cotcher.exe", "cotcher-minimal", "cotcher-minimal.exe"]
    executable_files = [
        file_path
        for pattern in patterns
        for file_path in Path(".").rglob(pattern)
        if file_path.is_file()
    ]

    if not executable_files:
        print("No executable files found to analyze.")
        return None

    print("\nAnalyzing build size...")

    total_size = 0
    file_sizes = []

    # Calculate total size and collect file information
    for exe_path in executable_files:
        size = exe_path.stat().st_size
        total_size += size
        file_sizes.append((exe_path, size))

    # Sort by size (largest first)
    file_sizes.sort(key=lambda x: x[1], reverse=True)

    print(f"Total build size: {total_size / (1024 * 1024):.1f} MB")
    print("\nBuilt executables:")

    # Show all executable files
    for i, (file_path, size) in enumerate(file_sizes):
        size_mb = size / (1024 * 1024)
        print(f"{i + 1:2d}. {file_path} - {size_mb:.1f} MB")

    # Provide optimization suggestions
    print("\nNuitka optimization suggestions:")
    print("- Use --lto=yes for link-time optimization")
    print("- Use --strip to remove debug symbols")
    print("- Use --python-flag=-O2 for Python bytecode optimization")
    print("- Exclude unnecessary modules with --nofollow-import-to")
    print("- Consider using --low-memory for memory-constrained builds")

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


def create_nuitka_config():
    """Create Nuitka configuration file for optimal build settings."""
    config_content = """# Nuitka configuration for Cotcher application

# Main application settings
main:
  script: main.py
  output: cotcher
  mode: app  # GUI application mode

# Optimization settings
optimization:
  python_flags: -O2  # Python optimization level 2
  strip: true        # Strip debug symbols
  lto: true          # Link-time optimization

# Include/exclude modules
include:
  # Required PyQt6 modules
  - PyQt6.QtCore
  - PyQt6.QtGui
  - PyQt6.QtWidgets
  - rapidfuzz

exclude:
  # Exclude unnecessary standard library modules
  - tkinter
  - turtle
  - idlelib
  - test
  - unittest
  - pytest
  - numpy
  - scipy
  - pandas
  - matplotlib
  - sklearn
  - tensorflow
  - torch
  - django
  - flask
  - requests
  - urllib3
  - sqlalchemy
  - pymongo
  - redis

# Platform-specific settings
macos:
  bundle: true
  bundle_name: Cotcher
  bundle_identifier: com.cotcher.app
  app_icon: null

windows:
  console: false  # GUI application (no console)
  icon: null
"""

    with open("nuitka_config.yml", "w", encoding="utf-8") as f:
        f.write(config_content)
    print("Created: nuitka_config.yml")


def build_executable():
    """Build executable file with size optimization using Nuitka."""
    print("Starting build executable with Nuitka...")

    # Base Nuitka command with optimization flags
    base_cmd = [
        "uv",
        "run",
        "python",
        "-m",
        "nuitka",
        "main.py",
        "--output-filename=cotcher",
        "--standalone",  # Create standalone executable
        "--remove-output",  # Clean build files after successful build
        "--strip",  # remove debug symbols
        "--enable-plugin=pyside6",
        "--assume-yes-for-downloads",  # Auto-download dependencies
        "--python-flag=no_asserts",  # Python optimization: remove asserts
        "--python-flag=-O2",  # Python bytecode optimization
        "--lto=yes",  # Link-time optimization
    ]

    # Platform-specific options
    if platform.system() == "Darwin":
        cmd = [
            *base_cmd,
            "--macos-create-app-bundle",  # Create macOS app bundle
            "--macos-app-name=Cotcher",
            "--macos-app-version=1.0.0",
            "--macos-signed-app-name=com.cotcher.app",
            "--macos-app-console-mode=disable",  # Disable console on macOS
            "--output-filename=cotcher",  # Ensure the app is named cotcher.app
        ]
    elif platform.system() == "Windows":
        cmd = [
            *base_cmd,
            "--windows-console-mode=disable",  # Disable console window
        ]
    else:  # Linux
        # Linux doesn't have a direct console disable option in Nuitka
        # The console behavior is controlled by how the application is launched
        cmd = base_cmd

    # Add module includes for required packages
    include_modules = [
        "--include-package=PySide6.QtCore",
        "--include-package=PySide6.QtGui",
        "--include-package=PySide6.QtWidgets",
        "--include-package=rapidfuzz",
    ]
    cmd.extend(include_modules)

    # Exclude unnecessary modules to reduce size
    exclude_modules = [
        "--nofollow-import-to=tkinter",
        "--nofollow-import-to=turtle",
        "--nofollow-import-to=idlelib",
        "--nofollow-import-to=test",
        "--nofollow-import-to=unittest",
        "--nofollow-import-to=urllib3",
    ]
    cmd.extend(exclude_modules)

    print(f"Running command: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)  # noqa: S603

    if result.returncode != 0:
        print("Build failed:")
        print(result.stderr)
        return False

    print("Build successful!")

    # Analyze final size and provide optimization feedback
    analyze_build_size()

    # Compress executable with UPX if available
    compress_with_upx()

    return True


def compress_with_upx():
    """Compress executable with UPX if available."""
    system = platform.system()

    if system == "Darwin":
        exe_path = "dist/cotcher.app/Contents/MacOS/cotcher"
    elif system == "Windows":
        exe_path = "cotcher.exe"
    else:
        exe_path = "cotcher"

    if not Path(exe_path).exists():
        print(f"Executable {exe_path} not found, skipping UPX compression")
        return

    try:
        # Check if UPX is available
        subprocess.run(
            ["upx", "--version"],
            capture_output=True,
            text=True,
            check=True,
        )
        print("UPX found, compressing executable...")

        # Compress with UPX (skip macOS due to compatibility issues)
        if system == "Darwin":
            # macOS has compatibility issues with UPX compression, skip compression
            print("Skipping UPX compression on macOS due to compatibility issues")
            return
        compress_result = subprocess.run(
            ["upx", "--best", "--lzma", exe_path],
            capture_output=True,
            text=True,
        )

        if compress_result.returncode == 0:
            print("UPX compression successful!")
            # Show compression ratio
            original_size = Path(exe_path).stat().st_size
            print(f"Compressed executable size: {original_size / 1024 / 1024:.1f} MB")
        else:
            print("UPX compression failed:")
            print(compress_result.stderr)

    except (subprocess.CalledProcessError, FileNotFoundError):
        print("UPX not found, skipping compression")
        print("Install UPX with: brew install upx")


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
    exe_file = Path("cotcher.exe")
    if exe_file.exists():
        # Create dist directory if it doesn't exist
        Path("dist").mkdir(exist_ok=True)

        # Move executable to dist directory
        shutil.move(str(exe_file), "dist/cotcher.exe")

        # Create ZIP file containing the executable
        shutil.make_archive("cotcher-windows", "zip", "dist")
        print("Created: cotcher-windows.zip")
    elif Path("main.dist/cotcher.exe").exists():
        # Create ZIP file containing the executable
        shutil.make_archive("cotcher-windows", "zip", "main.dist")
        print("Created: cotcher-windows.zip")
    else:
        print("Error: cotcher.exe does not exist")
        return


def create_macos_package():
    """Create macOS DMG package."""
    print("Creating macOS DMG package...")

    # Check if .app package or regular executable exists
    # Nuitka creates main.app by default, but we want cotcher.app
    main_app = Path("main.app")
    app_dir = Path("cotcher.app")
    exe_file = Path("cotcher")

    if main_app.exists():
        # Rename main.app to cotcher.app for consistency
        if app_dir.exists():
            shutil.rmtree(str(app_dir))
        shutil.move(str(main_app), str(app_dir))
        source_dir = app_dir
    elif app_dir.exists():
        source_dir = app_dir
    elif exe_file.exists():
        # Create dist directory and move executable
        Path("dist").mkdir(exist_ok=True)
        shutil.move(str(exe_file), "dist/cotcher")
        source_dir = Path("dist")
    else:
        print("Error: main.app, cotcher.app or cotcher executable does not exist")
        return

    # Move .app to dist if it exists
    if app_dir.exists():
        Path("dist").mkdir(exist_ok=True)
        shutil.move(str(app_dir), "dist/cotcher.app")
        source_dir = Path("dist/cotcher.app")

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
    """Build minimal version using only essential dependencies with Nuitka."""
    print("\nBuilding minimal version with Nuitka...")

    # Build with minimal dependencies using Nuitka
    cmd = [
        "uv",
        "run",
        "python",
        "-m",
        "nuitka",
        "main.py",
        "--output-filename=cotcher-minimal",
        "--standalone",
        "--onefile",
        "--remove-output",
        "--assume-yes-for-downloads",
        "--python-flag=-O2",
        "--lto=yes",
        "--strip",
        "--disable-console",
        # Include only essential modules
        "--include-package=PySide6.QtCore",
        "--include-package=PySide6.QtGui",
        "--include-package=PySide6.QtWidgets",
        "--include-package=rapidfuzz",
        # Aggressive exclusion of unnecessary modules
        "--nofollow-import-to=tkinter",
        "--nofollow-import-to=turtle",
        "--nofollow-import-to=idlelib",
        "--nofollow-import-to=test",
        "--nofollow-import-to=unittest",
        "--nofollow-import-to=urllib3",
    ]

    if platform.system() == "Darwin":
        cmd.extend(
            [
                "--macos-create-app-bundle",
                "--macos-app-name=Cotcher-Minimal",
                "--macos-app-version=1.0.0",
                "--macos-signed-app-name=com.cotcher.app.minimal",
            ]
        )

    result = subprocess.run(cmd, capture_output=True, text=True)  # noqa: S603

    if result.returncode == 0:
        print("Minimal build successful!")
        # Analyze the minimal version
        if os.path.exists("cotcher-minimal") or os.path.exists("cotcher-minimal.exe"):
            print("\nAnalyzing minimal version size:")
            analyze_build_size()
            return True
    else:
        print("Minimal build failed:")
        print(result.stderr)
        return False
    return None


def check_nuitka_installation():
    """Check if Nuitka is installed and provide installation instructions if not."""
    try:
        result = subprocess.run(
            ["uv", "run", "python", "-m", "nuitka", "--version"],
            capture_output=True,
            text=True,
            check=True,
        )
        print(f"Nuitka version: {result.stdout.strip()}")
        return True
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("Nuitka is not installed or not accessible.")
        print("Please install Nuitka using one of these methods:")
        print("  uv add nuitka")
        print("  uv pip install -e .  # If using the project with pyproject.toml")
        return False


def main():
    """Main function."""
    print("Cotcher Build Tool (Nuitka Edition)")
    print("===================================")

    # Check Nuitka installation
    if not check_nuitka_installation():
        sys.exit(1)

    # Clean old build files
    clean_build_files()

    # Create Nuitka configuration file
    create_nuitka_config()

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

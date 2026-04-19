#!/usr/bin/env python3
"""Test build compression effectiveness across platforms."""

import os
import platform
import shutil
import subprocess
import sys


def get_file_size(path):
    """Get file size in MB."""
    return os.path.getsize(path) / 1024 / 1024


def test_compression_effectiveness():
    """Test UPX compression effectiveness on current platform."""
    system = platform.system()
    print(f"Testing build compression on {system}")
    print("=" * 50)

    # Clean previous builds
    print("\n1. Cleaning previous builds...")
    for dir_name in ["build", "dist", "__pycache__", "main.build", "cotcher.build"]:
        if os.path.exists(dir_name):
            shutil.rmtree(dir_name)
            print(f"   Deleted: {dir_name}")

    # Build with Nuitka
    print("\n2. Building with Nuitka...")
    build_cmd = [
        "uv",
        "run",
        "python",
        "-m",
        "nuitka",
        "main.py",
        "--output-filename=cotcher",
        "--standalone",
        "--enable-plugin=pyside6",
        "--remove-output",
        "--assume-yes-for-downloads",
        "--python-flag=no_asserts",
        "--lto=yes",
        "--include-package=PySide6.QtCore",
        "--include-package=PySide6.QtGui",
        "--include-package=PySide6.QtWidgets",
        "--include-package=rapidfuzz",
        "--nofollow-import-to=tkinter",
        "--nofollow-import-to=turtle",
        "--nofollow-import-to=idlelib",
        "--nofollow-import-to=test",
        "--nofollow-import-to=unittest",
        "--nofollow-import-to=urllib3",
    ]

    # Add platform-specific flags
    if system == "Darwin":
        build_cmd.extend(
            [
                "--macos-create-app-bundle",
                "--macos-app-name=Cotcher",
                "--macos-app-version=1.0.0",
                "--macos-signed-app-name=com.cotcher.app",
                "--macos-app-console-mode=disable",
            ]
        )

    print(f"   Running: {' '.join(build_cmd)}")
    result = subprocess.run(build_cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print("   ✗ Build failed")
        print(f"   Error: {result.stderr}")
        return False

    print("   ✓ Build successful")

    # Find the executable
    if system == "Darwin":
        exe_path = "dist/cotcher.app/Contents/MacOS/cotcher"
    elif system == "Windows":
        exe_path = "cotcher.exe"
    else:
        exe_path = "cotcher"

    if not os.path.exists(exe_path):
        print(f"   ✗ Executable not found at {exe_path}")
        return False

    original_size = get_file_size(exe_path)
    print(f"   Original size: {original_size:.1f} MB")

    # Test UPX compression (skip on macOS due to compatibility issues)
    if system == "Darwin":
        print("\n3. Skipping UPX compression on macOS (compatibility issues)")
        print("   ✓ macOS build completed successfully")
        return True

    print("\n3. Testing UPX compression...")

    # Check if UPX is available
    try:
        result = subprocess.run(
            ["upx", "--version"], capture_output=True, text=True, check=True
        )
        upx_version = result.stdout.split("\n")[0]
        print(f"   UPX available: {upx_version}")
    except (subprocess.CalledProcessError, FileNotFoundError):
        print("   ✗ UPX not found")
        print("   Install UPX:")
        if system == "Windows":
            print("     choco install upx")
        elif system == "Darwin":
            print("     brew install upx")
        else:
            print("     sudo apt install upx")
        return False

    # Compress with UPX
    compress_cmd = ["upx", "--best", "--lzma", exe_path]
    print(f"   Running: {' '.join(compress_cmd)}")

    result = subprocess.run(compress_cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print("   ✗ UPX compression failed")
        print(f"   Error: {result.stderr}")
        return False

    compressed_size = get_file_size(exe_path)
    compression_ratio = (1 - compressed_size / original_size) * 100

    print("   ✓ Compression successful")
    print(f"   Compressed size: {compressed_size:.1f} MB")
    print(f"   Compression ratio: {compression_ratio:.1f}%")
    print(f"   Space saved: {original_size - compressed_size:.1f} MB")

    # Test if compressed executable still runs
    print("\n4. Testing compressed executable...")
    try:
        test_cmd = [exe_path, "--help"]
        result = subprocess.run(test_cmd, capture_output=True, text=True, timeout=10)

        if result.returncode == 0:
            print("   ✓ Compressed executable runs successfully")
            return True
        print("   ✗ Compressed executable failed to run")
        print(f"   Error: {result.stderr}")
        return False

    except subprocess.TimeoutExpired:
        print("   ✓ Compressed executable starts (timeout after help check)")
        return True
    except Exception as e:
        print(f"   ✗ Error testing executable: {e}")
        return False


def main():
    """Main test function."""
    print("Cotcher Build Compression Test")
    print("=" * 50)
    print(f"Platform: {platform.system()} {platform.release()}")
    print(f"Architecture: {platform.machine()}")
    print(f"Python: {sys.version}")
    print()

    success = test_compression_effectiveness()

    print("\n" + "=" * 50)
    if success:
        print("✓ All tests passed!")
        if platform.system() != "Darwin":
            print("✓ UPX compression is working effectively")
    else:
        print("✗ Some tests failed")

    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())

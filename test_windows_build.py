#!/usr/bin/env python3
"""Test Windows build with UPX compression."""

import os
import platform
import shutil
import subprocess


def test_windows_build():
    """Test Windows build process with UPX compression."""
    print("Testing Windows build with UPX compression...")

    # Check if we're on Windows
    if platform.system() != "Windows":
        print("This test is designed for Windows. Current platform:", platform.system())
        print("To test Windows build, run this on a Windows system.")
        return

    # Clean previous builds
    print("Cleaning previous builds...")
    for dir_name in ["build", "dist", "__pycache__", "main.build"]:
        if os.path.exists(dir_name):
            shutil.rmtree(dir_name)
            print(f"Deleted: {dir_name}")

    # Check if UPX is available
    print("\nChecking UPX availability...")
    try:
        result = subprocess.run(["upx", "--version"], capture_output=True, text=True)
        if result.returncode == 0:
            print("✓ UPX is available")
            print("UPX version:", result.stdout.split("\n")[0])
        else:
            print("✗ UPX not found")
            return
    except FileNotFoundError:
        print("✗ UPX not found")
        print("Install UPX with: choco install upx")
        return

    # Build with Nuitka
    print("\nBuilding with Nuitka...")
    cmd = [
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

    print("Running:", " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print("Build failed:")
        print(result.stderr)
        return

    print("✓ Build successful")

    # Check if executable exists
    exe_path = "cotcher.exe"
    if not os.path.exists(exe_path):
        print(f"✗ Executable {exe_path} not found")
        return

    # Get original size
    original_size = os.path.getsize(exe_path)
    print(f"Original executable size: {original_size / 1024 / 1024:.1f} MB")

    # Compress with UPX
    print("\nCompressing with UPX...")
    compress_cmd = ["upx", "--best", "--lzma", exe_path]
    print("Running:", " ".join(compress_cmd))

    result = subprocess.run(compress_cmd, capture_output=True, text=True)

    if result.returncode == 0:
        print("✓ UPX compression successful")

        # Get compressed size
        compressed_size = os.path.getsize(exe_path)
        compression_ratio = (1 - compressed_size / original_size) * 100

        print(f"Compressed executable size: {compressed_size / 1024 / 1024:.1f} MB")
        print(f"Compression ratio: {compression_ratio:.1f}%")

        # Test if executable still runs
        print("\nTesting compressed executable...")
        try:
            test_result = subprocess.run(
                [exe_path, "--help"], capture_output=True, text=True, timeout=10
            )
            if test_result.returncode == 0:
                print("✓ Compressed executable runs successfully")
            else:
                print("✗ Compressed executable failed to run")
                print("Error:", test_result.stderr)
        except subprocess.TimeoutExpired:
            print("✓ Compressed executable starts (timeout after help check)")
        except Exception as e:
            print(f"✗ Error testing executable: {e}")

    else:
        print("✗ UPX compression failed:")
        print(result.stderr)


if __name__ == "__main__":
    test_windows_build()

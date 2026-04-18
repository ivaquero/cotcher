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


def create_spec_file():
    """Create PyInstaller spec file."""
    spec_content = """# -*- mode: python ; coding: utf-8 -*-

import platform

block_cipher = None

    a = Analysis(
        ['main.py'],
        pathex=[],
        binaries=[],
        datas=[],
        hiddenimports=[
            'PyQt6.QtCore',
            'PyQt6.QtGui',
            'PyQt6.QtWidgets',
            'rapidfuzz',
        ],
        hookspath=[],
        hooksconfig={},
        runtime_hooks=[],
        excludes=[],
        win_no_prefer_redirects=False,
        win_private_assemblies=False,
        cipher=block_cipher,
        noarchive=False,
    )

    pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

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
        strip=False,
        upx=True,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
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
            },
        )
    """

    with open("cotcher.spec", "w", encoding="utf-8") as f:
        f.write(spec_content)
    print("Created: cotcher.spec")


def build_executable():
    """Build executable file."""
    print("Starting build executable...")

    # macOS build .app package
    if platform.system() == "Darwin":
        cmd = [
            sys.executable,
            "-m",
            "PyInstaller",
            "main.py",
            "--name=cotcher",
            "--windowed",
            "--onefile",
            "--clean",
            "--noconfirm",
            "--osx-bundle-identifier=com.cotcher.app",
        ]
    else:
        # Other platforms build regular executable
        cmd = [
            sys.executable,
            "-m",
            "PyInstaller",
            "main.py",
            "--name=cotcher",
            "--windowed",
            "--onefile",
            "--clean",
            "--noconfirm",
        ]

    result = subprocess.run(cmd, capture_output=True, text=True)

    if result.returncode != 0:
        print("Build failed:")
        print(result.stderr)
        return False

    print("Build successful!")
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

    dist_dir = Path("dist/cotcher")
    if not dist_dir.exists():
        print("Error: dist/cotcher directory does not exist")
        return

    # Create ZIP file
    shutil.make_archive("cotcher-windows", "zip", "dist", "cotcher")
    print("Created: cotcher-windows.zip")


def create_macos_package():
    """Create macOS DMG package."""
    print("Creating macOS DMG package...")

    # Check if .app package or regular executable exists
    app_dir = Path("dist/cotcher.app")
    exe_dir = Path("dist/cotcher")

    if app_dir.exists():
        source_dir = app_dir
    elif exe_dir.exists():
        source_dir = exe_dir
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

    # Clean old build files
    clean_build_files()

    # Create spec file
    create_spec_file()

    # Build executable file
    if build_executable():
        # Create distribution package
        create_package()
        print("\nPackaging complete!")
    else:
        print("\nPackaging failed!")
        sys.exit(1)


if __name__ == "__main__":
    main()

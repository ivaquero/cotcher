#!/usr/bin/env python3
"""打包脚本 - 使用PyInstaller打包Cotcher应用."""

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path


def clean_build_files():
    """清理构建文件."""
    dirs_to_remove = ["build", "dist", "__pycache__"]
    for dir_name in dirs_to_remove:
        if os.path.exists(dir_name):
            shutil.rmtree(dir_name)
            print(f"已删除: {dir_name}")


def create_spec_file():
    """创建PyInstaller spec文件."""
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

    # 创建macOS .app包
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
    print("已创建: cotcher.spec")


def build_executable():
    """构建可执行文件."""
    print("开始构建可执行文件...")

    # macOS 构建 .app 包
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
        # 其他平台构建普通可执行文件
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
        print("构建失败:")
        print(result.stderr)
        return False

    print("构建成功!")
    return True


def create_package():
    """创建分发包."""
    system = platform.system()

    if system == "Windows":
        create_windows_package()
    elif system == "Darwin":
        create_macos_package()
    else:
        print(f"不支持的平台: {system}")


def create_windows_package():
    """创建Windows ZIP包."""
    print("创建Windows ZIP包...")

    dist_dir = Path("dist/cotcher")
    if not dist_dir.exists():
        print("错误: dist/cotcher 目录不存在")
        return

    # 创建ZIP文件
    shutil.make_archive("cotcher-windows", "zip", "dist", "cotcher")
    print("已创建: cotcher-windows.zip")


def create_macos_package():
    """创建macOS DMG包."""
    print("创建macOS DMG包...")

    # 检查是否存在.app包或普通可执行文件
    app_dir = Path("dist/cotcher.app")
    exe_dir = Path("dist/cotcher")

    if app_dir.exists():
        source_dir = app_dir
    elif exe_dir.exists():
        source_dir = exe_dir
    else:
        print("错误: dist/cotcher.app 或 dist/cotcher 不存在")
        return

    # 使用hdiutil创建DMG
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
        print(f"已创建: {dmg_name}")
    else:
        print("DMG创建失败:")
        print(result.stderr)


def main():
    """主函数."""
    print("Cotcher 打包工具")
    print("==================")

    # 清理旧的构建文件
    clean_build_files()

    # 创建spec文件
    create_spec_file()

    # 构建可执行文件
    if build_executable():
        # 创建分发包
        create_package()
        print("\n打包完成!")
    else:
        print("\n打包失败!")
        sys.exit(1)


if __name__ == "__main__":
    main()

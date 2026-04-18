#!/usr/bin/env python3
"""
Cotcher 打包脚本
用于创建 Windows 和 macOS 的可执行文件
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path


def install_pyinstaller():
    """安装 PyInstaller"""
    try:
        # 使用UV安装PyInstaller
        subprocess.check_call(["uv", "add", "pyinstaller"])
        print("PyInstaller 安装成功")
    except subprocess.CalledProcessError as e:
        print(f"安装 PyInstaller 失败: {e}")
        return False
    return True


def build_executable():
    """构建可执行文件"""
    # PyInstaller 命令参数
    pyinstaller_cmd = [
        "uv",
        "run",
        "pyinstaller",
        "--onefile",  # 打包成单个文件
        "--windowed",  # 不显示控制台窗口 (GUI应用)
        "--name",
        "Cotcher",
        "--add-data",
        f"requirements.txt{os.pathsep}.",  # 包含requirements文件
        "--clean",  # 清理临时文件
        "--noconfirm",  # 覆盖现有文件
        "src/cotcher/main.py",  # 指向新的主文件路径
    ]

    try:
        print("开始构建可执行文件...")
        result = subprocess.run(pyinstaller_cmd, capture_output=True, text=True)

        if result.returncode == 0:
            print("构建成功!")
            return True
        else:
            print("构建失败:")
            print(f"标准输出: {result.stdout}")
            print(f"错误输出: {result.stderr}")
            return False

    except Exception as e:
        print(f"构建过程中出现错误: {e}")
        return False


def create_distribution():
    """创建发布包"""
    # 创建发布目录
    dist_dir = Path("dist")
    release_dir = Path("release")

    if release_dir.exists():
        shutil.rmtree(release_dir)
    release_dir.mkdir(exist_ok=True)

    # 复制可执行文件到发布目录
    exe_name = "Cotcher.exe" if sys.platform == "win32" else "Cotcher"
    src_exe = dist_dir / exe_name
    dst_exe = release_dir / exe_name

    if src_exe.exists():
        shutil.copy2(src_exe, dst_exe)
        print(f"已复制 {src_exe} 到 {dst_exe}")
    else:
        print(f"警告: 找不到 {src_exe}")

    # 复制README文件
    readme_files = ["README.md", "requirements.txt", "pyproject.toml"]
    for file in readme_files:
        src_file = Path(file)
        if src_file.exists():
            dst_file = release_dir / file
            shutil.copy2(src_file, dst_file)
            print(f"已复制 {src_file} 到 {dst_file}")

    # 创建示例文本文件
    sample_text = """这是一个示例文本文件，用于测试Cotcher的文本匹配功能。

您可以将任何文本内容复制到剪切板，Cotcher会在这个文件中查找最相似的段落。

文本匹配基于TF-IDF算法和余弦相似度计算。
相似度阈值可以调整，默认值为80%。

当找到相似度超过阈值的文本时，匹配结果会自动复制到剪切板。"""

    sample_file = release_dir / "示例文本.txt"
    sample_file.write_text(sample_text, encoding="utf-8")
    print(f"已创建示例文本文件: {sample_file}")

    print(f"发布包已创建在: {release_dir}")


def main():
    """主函数"""
    print("Cotcher 打包工具")
    print("=" * 30)

    # 检查依赖
    print("检查依赖...")
    try:
        import tkinter

        import pyperclip
        import sklearn

        print("✓ 所有依赖项已安装")
    except ImportError as e:
        print(f"✗ 缺少依赖项: {e}")
        print("请先运行: uv sync")
        return

    # 安装 PyInstaller
    if not install_pyinstaller():
        return

    # 构建可执行文件
    if build_executable():
        # 创建发布包
        create_distribution()
        print("\n打包完成! 🎉")
        print(
            f"可执行文件位置: dist/Cotcher{'.exe' if sys.platform == 'win32' else ''}"
        )
        print("发布包位置: release/")
    else:
        print("\n打包失败! 😞")


if __name__ == "__main__":
    main()

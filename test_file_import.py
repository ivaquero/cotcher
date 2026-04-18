#!/usr/bin/env python3
"""测试文件导入功能."""

import os
import sys
import tempfile

from PyQt6.QtWidgets import QApplication

from main import MainWindow


def test_file_import():
    """测试文件导入功能."""
    print("🚀 开始测试文件导入功能")
    print("=" * 50)

    # 创建测试文件
    test_content = """Python is a high-level programming language.
It is widely used in web development, data science, and AI.
Python supports multiple programming paradigms."""

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".txt", delete=False, encoding="utf-8"
    ) as f:
        f.write(test_content)
        test_file_path = f.name

    try:
        # 创建QApplication实例
        _ = QApplication(sys.argv)

        # 创建主窗口
        main_window = MainWindow()

        print(f"测试文件路径: {test_file_path}")
        print(f"测试文件内容: {len(test_content)} 字符")

        # 直接调用load_file方法进行测试
        success = main_window.load_file(test_file_path)

        # 验证文件内容是否被正确加载
        loaded_content = main_window.text_a_content

        print(f"加载的内容: {loaded_content[:50]}...")
        print(f"内容长度: {len(loaded_content)} 字符")

        # 验证文件路径标签
        file_path_label = main_window.file_path_label.text()
        print(f"文件路径标签: {file_path_label}")

        # 验证状态标签
        status_label = main_window.status_label.text()
        print(f"状态标签: {status_label}")

        # 检查结果
        success = (
            loaded_content == test_content
            and test_file_path in file_path_label
            and "文件加载成功" in status_label
        )

        print(f"\n结果: {'✅ 通过' if success else '❌ 失败'}")

        if success:
            print("✅ 文件导入功能正常工作")
        else:
            print("❌ 文件导入功能存在问题")

        return success

    finally:
        # 清理测试文件
        if os.path.exists(test_file_path):
            os.unlink(test_file_path)


if __name__ == "__main__":
    success = test_file_import()
    exit(0 if success else 1)

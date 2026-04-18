#!/usr/bin/env python3
"""测试按钮显示逻辑."""

import sys
from pathlib import Path

from PyQt6.QtWidgets import QApplication, QCheckBox, QPushButton, QVBoxLayout, QWidget

# 将当前目录添加到Python路径
current_dir = Path(__file__).parent
sys.path.insert(0, str(current_dir))


def test_button_visibility_logic():
    """测试按钮显示逻辑."""
    print("测试按钮显示逻辑")
    print("=" * 40)

    # 创建虚拟的QApplication实例（用于测试）
    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    # 创建测试窗口
    window = QWidget()
    window.setWindowTitle("按钮显示逻辑测试")
    layout = QVBoxLayout()

    # 创建复选框
    checkbox = QCheckBox("自动复制")
    checkbox.setChecked(True)  # 默认启用
    layout.addWidget(checkbox)

    # 创建按钮
    copy_button = QPushButton("复制文本C到剪切板")
    layout.addWidget(copy_button)

    window.setLayout(layout)

    # 测试用例
    test_cases = [
        (True, "自动复制开启时"),
        (False, "自动复制关闭时"),
    ]

    for checked, description in test_cases:
        checkbox.setChecked(checked)

        # 模拟更新按钮显示的逻辑
        if checkbox.isChecked():
            copy_button.hide()
            status = "隐藏"
        else:
            copy_button.show()
            status = "显示"

        print(f"{description}: 按钮{status}")

    print("\n测试完成!")
    # 不显示窗口，只测试逻辑


if __name__ == "__main__":
    test_button_visibility_logic()

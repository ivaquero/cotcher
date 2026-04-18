#!/usr/bin/env python3
"""测试自动复制功能."""

import sys
from pathlib import Path

from PyQt6.QtWidgets import QApplication, QCheckBox

# 将当前目录添加到Python路径
current_dir = Path(__file__).parent
sys.path.insert(0, str(current_dir))


def test_auto_copy():
    """测试自动复制功能."""
    print("测试自动复制功能")
    print("=" * 40)

    # 创建虚拟的QApplication实例（用于测试）
    app = QApplication.instance()
    if app is None:
        app = QApplication([])

    # 创建复选框
    checkbox = QCheckBox("自动复制")

    # 测试用例
    test_cases = [(True, "启用自动复制"), (False, "禁用自动复制")]

    for enabled, description in test_cases:
        checkbox.setChecked(enabled)
        status = "✅ 已启用" if checkbox.isChecked() else "❌ 已禁用"
        print(f"{description}: {status}")

    print("\n测试完成!")


if __name__ == "__main__":
    test_auto_copy()

#!/usr/bin/env python3
"""测试UI中搜索时间的显示功能."""

import sys
import time

from PyQt6.QtWidgets import QApplication

from main import MainWindow


def test_ui_search_time_display():
    """测试UI中搜索时间的显示功能."""
    print("🚀 开始测试UI搜索时间显示功能")
    print("=" * 60)

    # 创建应用和主窗口
    _ = QApplication(sys.argv)
    main_window = MainWindow()

    # 设置测试文本
    test_text_a = """
    Python is a high-level programming language.
    Python supports multiple programming paradigms.
    Python is widely used in web development, data science, and artificial intelligence.
    The Python programming language was created by Guido van Rossum.
    """

    test_text_b = "Python programming language"

    # 设置文本A
    main_window.text_a_edit.setPlainText(test_text_a)
    main_window.text_a_content = test_text_a

    # 设置相似度阈值（确保匹配成功）
    main_window.similarity_threshold = 0.6
    main_window.similarity_spinbox.setValue(60)  # 设置为60%

    # 直接调用perform_match来确保匹配被执行
    print(f"执行匹配: '{test_text_b}'")
    main_window.perform_match(test_text_b)

    # 等待一小段时间确保UI更新
    time.sleep(0.1)

    # 获取状态标签文本
    status_text = main_window.status_label.text()

    print(f"状态标签文本: {status_text}")

    # 检查是否包含搜索时间信息
    if "用时:" in status_text and "秒" in status_text:
        # 提取时间数值
        try:
            # 从文本中提取时间数值
            import re

            time_match = re.search(r"用时: (\d+\.\d+)秒", status_text)
            if time_match:
                search_time = float(time_match.group(1))
                print(f"✅ 搜索时间显示正常: {search_time:.3f}秒")

                # 验证时间是否合理（0.001到10秒之间）
                if 0.001 <= search_time <= 10.0:
                    print("✅ 搜索时间数值合理")
                    result = True
                else:
                    print(f"❌ 搜索时间数值不合理: {search_time}秒")
                    result = False
            else:
                print("❌ 无法从状态文本中提取搜索时间")
                result = False
        except Exception as e:
            print(f"❌ 解析搜索时间时出错: {e}")
            result = False
    else:
        print("❌ 状态标签中未显示搜索时间")
        print("期望包含: '用时: X.XXX秒'")
        print(f"实际文本: '{status_text}'")
        result = False

    # 测试快速匹配
    print("\n测试快速匹配...")
    test_text_b2 = "Python"
    print(f"执行快速匹配: '{test_text_b2}'")
    main_window.perform_match(test_text_b2)
    time.sleep(0.1)

    status_text2 = main_window.status_label.text()
    print(f"快速匹配状态: {status_text2}")

    if "用时:" in status_text2:
        print("✅ 快速匹配也显示了搜索时间")
    else:
        print("❌ 快速匹配未显示搜索时间")

    print("\n" + "=" * 60)
    if result:
        print("🎉 UI搜索时间显示功能测试通过！")
    else:
        print("❌ UI搜索时间显示功能测试失败！")

    return result


if __name__ == "__main__":
    success = test_ui_search_time_display()
    sys.exit(0 if success else 1)

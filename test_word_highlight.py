#!/usr/bin/env python3
"""测试新的单词级高亮功能."""

import re
import sys

from PyQt6.QtWidgets import QApplication


def test_word_highlight():
    """测试单词级高亮功能."""
    print("测试新的单词级高亮功能")
    print("=" * 50)

    # 测试数据
    test_cases = [
        {
            "name": "基本单词匹配",
            "text_b": "Python编程",
            "text_c": "Python是一种解释型编程语言，支持多种编程范式",
            "expected_words": ["python", "编程"],
        },
        {
            "name": "多个相同单词",
            "text_b": "编程语言",
            "text_c": "Python是一种编程语言，Java也是一种编程语言，它们都是编程语言",
            "expected_words": ["编程", "语言"],
        },
        {
            "name": "大小写不敏感",
            "text_b": "PYTHON",
            "text_c": "Python是一种解释型编程语言，python支持多种编程范式",
            "expected_words": ["python"],
        },
        {
            "name": "部分匹配",
            "text_b": "解释型编程",
            "text_c": "Python是一种解释型编程语言，支持多种编程范式",
            "expected_words": ["解释型", "编程"],
        },
    ]

    for i, case in enumerate(test_cases, 1):
        print(f"\n测试用例 {i}: {case['name']}")
        print(f"文本B: {case['text_b']}")
        print(f"文本C: {case['text_c']}")
        print(f"预期高亮的单词: {case['expected_words']}")

        # 模拟高亮逻辑
        b_words = re.findall(r"\w+", case["text_b"].lower())
        text_c_lower = case["text_c"].lower()

        found_words = []
        for word in b_words:
            if len(word) > 1:  # 只处理长度大于1的单词
                if word in text_c_lower:
                    found_words.append(word)

        print(f"实际找到的单词: {found_words}")

        # 检查是否包含所有预期单词
        all_found = all(word in found_words for word in case["expected_words"])
        print(f"结果: {'✅ 通过' if all_found else '❌ 失败'}")

        # 显示高亮位置
        if found_words:
            positions = []
            for word in found_words:
                start_pos = 0
                while True:
                    pos = text_c_lower.find(word, start_pos)
                    if pos == -1:
                        break
                    positions.append(f"{word}@{pos}")
                    start_pos = pos + 1
            print(f"高亮位置: {positions}")


def main():
    """主函数."""
    app = QApplication(sys.argv)
    test_word_highlight()
    print("\n" + "=" * 50)
    print("测试完成！")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""测试单词边界高亮 - 优化版本."""

import re


def extract_words_optimized(text):
    """优化提取文本中的所有单词（支持中英文）- 优先长单词."""
    words = []

    # 提取英文单词
    english_words = re.findall(r"[a-zA-Z]+", text)
    words.extend(english_words)

    # 提取中文（按字符提取，然后尝试组合）
    chinese_chars = re.sub(r"[a-zA-Z0-9\s\W]+", "", text)

    # 将中文文本按字符拆分，然后尝试2-3字符组合
    if chinese_chars:
        # 优先添加更长的组合（3字符）
        three_char_words = [
            chinese_chars[i] + chinese_chars[i + 1] + chinese_chars[i + 2]
            for i in range(len(chinese_chars) - 2)
        ]
        words.extend(three_char_words)

        # 然后添加2字符组合
        two_char_words = [
            chinese_chars[i] + chinese_chars[i + 1]
            for i in range(len(chinese_chars) - 1)
        ]
        words.extend(two_char_words)

        # 最后添加单个中文字符（长度大于1）
        words.extend(list(chinese_chars))

    # 去除重复和单字符（英文除外）
    words = list(set(words))
    words = [word for word in words if len(word) > 1 or re.match(r"[a-zA-Z]", word)]

    # 按长度排序（长的优先）
    words.sort(key=len, reverse=True)

    return words


def test_word_highlight_optimized():
    """测试优化后的单词边界高亮."""
    print("测试优化后的单词边界高亮")
    print("=" * 50)

    # 测试数据
    test_cases = [
        {
            "name": "部分匹配测试",
            "text_b": "Py",
            "text_c": "Python是一种解释型编程语言",
            "expected_words": [],
        },
        {
            "name": "完整单词匹配",
            "text_b": "Python",
            "text_c": "Python是一种解释型编程语言",
            "expected_words": ["Python"],
        },
        {
            "name": "边界测试1",
            "text_b": "解释",
            "text_c": "Python是一种解释型编程语言",
            "expected_words": ["解释"],
        },
        {
            "name": "边界测试2",
            "text_b": "解释型",
            "text_c": "Python是一种解释型编程语言",
            "expected_words": ["解释型"],
        },
        {
            "name": "多个单词测试",
            "text_b": "Python编程",
            "text_c": "Python是一种解释型编程语言，编程很有趣",
            "expected_words": ["Python", "编程"],
        },
        {
            "name": "长单词优先测试",
            "text_b": "解释型编程语言",
            "text_c": "Python是一种解释型编程语言，编程语言很重要",
            "expected_words": ["解释型", "编程语言"],
        },
    ]

    for i, case in enumerate(test_cases, 1):
        print(f"\n测试用例 {i}: {case['name']}")
        print(f"文本B: {case['text_b']}")
        print(f"文本C: {case['text_c']}")
        print(f"预期高亮的单词: {case['expected_words']}")

        # 模拟高亮逻辑
        b_words = extract_words_optimized(case["text_b"])
        text_c_lower = case["text_c"].lower()

        found_words = []
        used_positions = set()  # 记录已使用的位置

        for word in b_words:
            word_lower = word.lower()
            start_pos = 0
            while True:
                start_pos = text_c_lower.find(word_lower, start_pos)
                if start_pos == -1:
                    break

                end_pos = start_pos + len(word)

                # 检查是否是完整单词边界
                # 检查左边边界
                left_boundary_ok = True
                if start_pos > 0:
                    char_before = case["text_c"][start_pos - 1]
                    # 如果左边是字母或数字，则不是完整单词
                    if re.match(r"[a-zA-Z0-9]", char_before):
                        left_boundary_ok = False

                # 检查右边边界
                right_boundary_ok = True
                if end_pos < len(case["text_c"]):
                    char_after = case["text_c"][end_pos]
                    # 如果右边是字母或数字，则不是完整单词
                    if re.match(r"[a-zA-Z0-9]", char_after):
                        right_boundary_ok = False

                # 检查是否与已使用的位置重叠
                position_overlap = False
                for pos in range(start_pos, end_pos):
                    if pos in used_positions:
                        position_overlap = True
                        break

                # 只有当左右边界都正确且没有位置重叠时，才认为找到了完整单词
                if left_boundary_ok and right_boundary_ok and not position_overlap:
                    found_words.append(word)
                    # 标记这些位置为已使用
                    for pos in range(start_pos, end_pos):
                        used_positions.add(pos)

                # 继续查找下一个匹配
                start_pos += 1

        print(f"从文本B提取的单词: {b_words}")
        print(f"在文本C中找到的完整单词: {found_words}")

        # 检查是否包含关键单词
        key_found = [
            expected for expected in case["expected_words"] if expected in found_words
        ]

        print(f"找到的关键单词: {key_found}")
        print(
            f"结果: {'✅ 通过' if len(key_found) == len(case['expected_words']) else '❌ 失败'}"
        )


def main():
    """主函数."""
    test_word_highlight_optimized()
    print("\n" + "=" * 50)
    print("测试完成！")


if __name__ == "__main__":
    main()

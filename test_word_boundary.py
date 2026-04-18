#!/usr/bin/env python3
"""测试单词高亮边界情况."""

import re


def extract_words_simple(text):
    """简单提取文本中的所有单词（支持中英文）."""
    words = []

    # 提取英文单词
    english_words = re.findall(r"[a-zA-Z]+", text)
    words.extend(english_words)

    # 提取中文（按字符提取，然后尝试组合）
    chinese_chars = re.sub(r"[a-zA-Z0-9\s\W]+", "", text)

    # 将中文文本按字符拆分，然后尝试2-3字符组合
    if chinese_chars:
        # 先添加单个中文字符（长度大于1）
        words.extend(list(chinese_chars))

        # 添加2字符组合
        words.extend(
            [
                chinese_chars[i] + chinese_chars[i + 1]
                for i in range(len(chinese_chars) - 1)
            ]
        )

        # 添加3字符组合
        words.extend(
            [
                chinese_chars[i] + chinese_chars[i + 1] + chinese_chars[i + 2]
                for i in range(len(chinese_chars) - 2)
            ]
        )

    # 去除重复和单字符（英文除外）
    return [
        word
        for word in list(set(words))
        if len(word) > 1 or re.match(r"[a-zA-Z]", word)
    ]


def test_word_boundary_highlight():
    """测试单词边界高亮，确保不部分高亮单词."""
    print("测试单词边界高亮")
    print("=" * 50)

    # 测试数据
    test_cases = [
        {
            "name": "部分匹配测试",
            "text_b": "Py",
            "text_c": "Python是一种解释型编程语言",
            "should_highlight": [],  # 不应该高亮，因为"Py"只是"Python"的一部分
        },
        {
            "name": "完整单词匹配",
            "text_b": "Python",
            "text_c": "Python是一种解释型编程语言",
            "should_highlight": ["Python"],  # 应该高亮完整单词
        },
        {
            "name": "边界测试1",
            "text_b": "解释",
            "text_c": "Python是一种解释型编程语言",
            "should_highlight": ["解释"],  # 应该高亮完整词
        },
        {
            "name": "边界测试2",
            "text_b": "解释型",
            "text_c": "Python是一种解释型编程语言",
            "should_highlight": ["解释型"],  # 应该高亮完整词
        },
        {
            "name": "多个单词测试",
            "text_b": "Python编程",
            "text_c": "Python是一种解释型编程语言，编程很有趣",
            "should_highlight": ["Python", "编程"],  # 应该高亮两个完整词
        },
    ]

    for i, case in enumerate(test_cases, 1):
        print(f"\n测试用例 {i}: {case['name']}")
        print(f"文本B: {case['text_b']}")
        print(f"文本C: {case['text_c']}")
        print(f"预期高亮的单词: {case['should_highlight']}")

        # 提取文本B中的单词
        b_words = extract_words_simple(case["text_b"])
        text_c_lower = case["text_c"].lower()

        # 查找匹配，但只高亮完整单词
        found_words = []
        for word in b_words:
            word_lower = word.lower()
            start_pos = 0
            while True:
                start_pos = text_c_lower.find(word_lower, start_pos)
                if start_pos == -1:
                    break

                # 检查是否是完整单词（边界检查）
                # 检查左边边界
                left_boundary_ok = True
                if start_pos > 0:
                    char_before = case["text_c"][start_pos - 1]
                    # 如果左边是字母或数字，则不是完整单词
                    if re.match(r"[a-zA-Z0-9]", char_before):
                        left_boundary_ok = False

                # 检查右边边界
                right_boundary_ok = True
                end_pos = start_pos + len(word)
                if end_pos < len(case["text_c"]):
                    char_after = case["text_c"][end_pos]
                    # 如果右边是字母或数字，则不是完整单词
                    if re.match(r"[a-zA-Z0-9]", char_after):
                        right_boundary_ok = False

                # 只有当左右边界都正确时，才认为找到了完整单词
                if left_boundary_ok and right_boundary_ok:
                    found_words.append(word)

                start_pos += 1

        print(f"从文本B提取的单词: {b_words}")
        print(f"在文本C中找到的完整单词: {found_words}")

        # 验证结果
        expected = case["should_highlight"]
        if set(found_words) == set(expected):
            print("✅ 通过")
        else:
            print(f"❌ 失败 - 预期: {expected}, 实际: {found_words}")


if __name__ == "__main__":
    test_word_boundary_highlight()

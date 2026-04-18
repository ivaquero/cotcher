#!/usr/bin/env python3
"""测试新的单词级高亮功能."""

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
            "expected_words": ["Python", "编程"],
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
            "expected_words": ["Python", "python"],
        },
        {
            "name": "混合中英文",
            "text_b": "解释型programming",
            "text_c": "Python是一种解释型编程语言，programming支持多种范式",
            "expected_words": ["解释", "解释型", "programming"],
        },
    ]

    for i, case in enumerate(test_cases, 1):
        print(f"\n测试用例 {i}: {case['name']}")
        print(f"文本B: {case['text_b']}")
        print(f"文本C: {case['text_c']}")
        print(f"预期高亮的单词: {case['expected_words']}")

        # 模拟高亮逻辑
        b_words = extract_words_simple(case["text_b"])
        text_c_lower = case["text_c"].lower()

        found_words = []
        for word in b_words:
            word_lower = word.lower()
            start_pos = 0
            while True:
                start_pos = text_c_lower.find(word_lower, start_pos)
                if start_pos == -1:
                    break
                found_words.append(word)
                start_pos += 1

        print(f"从文本B提取的单词: {b_words}")
        print(f"在文本C中找到的单词: {found_words}")

        # 检查是否包含关键单词（大小写不敏感）
        key_found = []
        for expected in case["expected_words"]:
            expected_lower = expected.lower()
            for found in found_words:
                if found.lower() == expected_lower:
                    key_found.append(expected)
                    break

        print(f"找到的关键单词: {key_found}")
        print(f"结果: {'✅ 通过' if len(key_found) > 0 else '❌ 失败'}")


def main():
    """主函数."""
    test_word_highlight()
    print("\n" + "=" * 50)
    print("测试完成！")


if __name__ == "__main__":
    main()

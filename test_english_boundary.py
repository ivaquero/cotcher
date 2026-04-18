#!/usr/bin/env python3
"""英文单词边界高亮测试 - 优先测试英文文本."""

import re


def extract_words_english_priority(text):
    """优先提取英文单词，然后提取中文."""
    words = []

    # 1. 优先提取英文单词（按长度排序，长的优先）
    english_words = re.findall(r"[a-zA-Z]+", text)
    english_words.sort(key=len, reverse=True)  # 长的优先
    words.extend(english_words)

    # 2. 提取中文（按长度排序，长的优先）
    chinese_chars = re.sub(r"[a-zA-Z0-9\s\W]+", "", text)
    if chinese_chars:
        # 先添加更长的组合（3字符）
        three_char_words = [
            chinese_chars[i] + chinese_chars[i + 1] + chinese_chars[i + 2]
            for i in range(len(chinese_chars) - 2)
        ]
        three_char_words.sort(key=len, reverse=True)
        words.extend(three_char_words)

        # 然后添加2字符组合
        two_char_words = [
            chinese_chars[i] + chinese_chars[i + 1]
            for i in range(len(chinese_chars) - 1)
        ]
        two_char_words.sort(key=len, reverse=True)
        words.extend(two_char_words)

        # 最后添加单个中文字符
        words.extend(list(chinese_chars))

    # 去除重复和单字符（英文除外）
    seen = set()
    unique_words = []
    for word in words:
        if word not in seen and (len(word) > 1 or re.match(r"[a-zA-Z]", word)):
            seen.add(word)
            unique_words.append(word)

    return unique_words


def test_english_word_boundary():
    """英文单词边界测试 - 优先测试英文文本."""
    print("英文单词边界高亮测试")
    print("=" * 60)

    # 英文为主的测试数据
    test_cases = [
        {
            "name": "英文部分匹配 - Py vs Python",
            "text_b": "Py",
            "text_c": "Python is a programming language",
            "expected_words": [],
        },
        {
            "name": "英文完整单词 - Python",
            "text_b": "Python",
            "text_c": "Python is a programming language",
            "expected_words": ["Python"],
        },
        {
            "name": "英文边界测试 - program vs programming",
            "text_b": "program",
            "text_c": "Python is a programming language",
            "expected_words": [],
        },
        {
            "name": "英文多个单词",
            "text_b": "Python programming",
            "text_c": "Python is a programming language, programming is fun",
            "expected_words": ["Python", "programming"],
        },
        {
            "name": "英文大小写测试",
            "text_b": "PYTHON",
            "text_c": "Python is a programming language",
            "expected_words": ["Python"],
        },
        {
            "name": "英文混合大小写",
            "text_b": "Program",
            "text_c": "Python is a PROGRAMMING language",
            "expected_words": [],
        },
        {
            "name": "英文单词边界 - 数字前缀",
            "text_b": "test",
            "text_c": "This is a 123test456 case",
            "expected_words": [],
        },
        {
            "name": "英文单词边界 - 下划线前缀",
            "text_b": "test",
            "text_c": "This is a _test_ case",
            "expected_words": ["test"],
        },
        {
            "name": "英文单词边界 - 连字符前缀",
            "text_b": "test",
            "text_c": "This is a test-case",
            "expected_words": ["test"],
        },
        {
            "name": "英文长单词优先",
            "text_b": "programming language",
            "text_c": "Python is a programming language, language is important",
            "expected_words": ["programming", "language"],
        },
    ]

    all_passed = True

    for i, case in enumerate(test_cases, 1):
        print(f"\n测试用例 {i}: {case['name']}")
        print(f"文本B: {case['text_b']}")
        print(f"文本C: {case['text_c']}")
        print(f"预期高亮的单词: {case['expected_words']}")

        # 提取单词（英文优先）
        b_words = extract_words_english_priority(case["text_b"])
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
                    break  # 找到完整匹配后跳出循环

                # 继续查找下一个匹配
                start_pos += 1

        print(f"从文本B提取的单词: {b_words}")
        print(f"在文本C中找到的完整单词: {found_words}")

        # 检查是否包含关键单词
        key_found = [
            expected for expected in case["expected_words"] if expected in found_words
        ]

        passed = len(key_found) == len(case["expected_words"])
        all_passed = all_passed and passed

        print(f"找到的关键单词: {key_found}")
        print(f"结果: {'✅ 通过' if passed else '❌ 失败'}")

        if not passed:
            print(f"失败原因: 预期 {case['expected_words']}, 实际找到 {found_words}")

    print(f"\n{'=' * 60}")
    print(f"总体结果: {'✅ 所有测试通过' if all_passed else '❌ 部分测试失败'}")
    return all_passed


def main():
    """主函数."""
    success = test_english_word_boundary()
    print(f"\n英文单词边界测试完成: {'成功' if success else '失败'}")


if __name__ == "__main__":
    main()

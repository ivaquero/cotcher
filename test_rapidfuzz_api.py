#!/usr/bin/env python3
"""测试 rapidfuzz API 用法."""

from rapidfuzz import fuzz, process


def test_rapidfuzz_api():
    """测试 rapidfuzz API 的正确用法."""
    print("测试 rapidfuzz API...")

    # 测试数据
    text_a = """
    Python is a high-level, interpreted programming language with dynamic semantics.
    Its high-level built-in data structures, combined with dynamic typing and dynamic binding,
    make it very attractive for Rapid Application Development, as well as for use as a scripting
    or glue language to connect existing components together.
    """

    text_b = "Python programming language"

    print(f"文本B: {text_b}")

    # 测试不同的 rapidfuzz 方法
    print("\n1. 使用 fuzz.ratio 直接计算相似度:")
    similarity = fuzz.ratio(text_b, text_a)
    print(f"相似度: {similarity}")

    print("\n2. 使用 process.extractOne 查找最佳匹配:")
    try:
        # 正确的参数格式
        result = process.extractOne(
            text_b,
            [text_a],  # 候选列表
            scorer=fuzz.ratio,
            score_cutoff=70,  # 分数阈值 (0-100)
        )

        if result:
            match_text, score, position = result
            print(f"最佳匹配: {match_text[:50]}...")
            print(f"分数: {score}")
            print(f"位置: {position}")
        else:
            print("未找到匹配")

    except Exception as e:
        print(f"错误: {e}")

    print("\n3. 使用 process.extract 查找多个匹配:")
    try:
        results = process.extract(
            text_b, [text_a], scorer=fuzz.ratio, limit=3, score_cutoff=50
        )

        for i, (match_text, score, position) in enumerate(results):
            print(f"匹配 {i + 1}: 分数={score}, 位置={position}")
            print(f"  文本: {match_text[:50]}...")

    except Exception as e:
        print(f"错误: {e}")


if __name__ == "__main__":
    test_rapidfuzz_api()

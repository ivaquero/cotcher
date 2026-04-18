#!/usr/bin/env python3
"""测试 rapidfuzz 集成."""

from main import TextMatcher


def test_rapidfuzz_integration():
    """测试 rapidfuzz 集成功能."""
    print("测试 rapidfuzz 集成...")

    # 创建测试数据
    text_a = """
    Python is a high-level, interpreted programming language with dynamic semantics.
    Its high-level built-in data structures, combined with dynamic typing and dynamic binding,
    make it very attractive for Rapid Application Development, as well as for use as a scripting
    or glue language to connect existing components together.
    """

    text_b = "Python programming language"

    # 创建匹配器
    matcher = TextMatcher(text_a, similarity_threshold=0.7)

    # 执行匹配
    best_match, similarity, position = matcher.find_best_match(text_b)

    print(f"文本B: {text_b}")
    print(f"最佳匹配: {best_match}")
    print(f"相似度: {similarity:.3f}")
    print(f"位置: {position}")

    if similarity >= 0.7:
        print("✅ 匹配成功！")
    else:
        print("❌ 匹配失败！")

    return similarity >= 0.7


if __name__ == "__main__":
    success = test_rapidfuzz_integration()
    print(f"\n测试{'通过' if success else '失败'}")

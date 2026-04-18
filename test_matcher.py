#!/usr/bin/env python3
"""测试 TextMatcher 类."""

from main import TextMatcher


def test_find_best_match():
    """测试 find_best_match 函数."""
    # 测试数据
    text_a = """
    这是一个很长的文本，包含了各种各样的内容。我们可以在这里测试文本匹配的功能。
    文本匹配是一个很有趣的功能，它可以帮助我们找到相似的文本片段。
    这个功能可以用于很多场景，比如文本去重、相似内容查找等等。
    """

    text_b = "文本匹配功能"

    # 创建匹配器
    matcher = TextMatcher(text_a, similarity_threshold=0.5, time_threshold=5.0)

    # 执行匹配
    result, similarity, position, search_time = matcher.find_best_match(text_b)

    print(f"文本A: {text_a[:50]}...")
    print(f"文本B: {text_b}")
    print(f"最佳匹配: {result}")
    print(f"相似度: {similarity:.3f}")
    print(f"匹配位置: {position}")
    print(f"搜索用时: {search_time:.3f}秒")

    # 验证结果
    assert len(result) >= len(text_b) * 0.9, (
        f"匹配结果长度太短: {len(result)} < {len(text_b) * 0.9}"
    )
    assert len(result) <= len(text_b) * 1.1, (
        f"匹配结果长度太长: {len(result)} > {len(text_b) * 1.1}"
    )
    assert similarity >= 0.0, f"相似度不能为负: {similarity}"
    assert search_time >= 0.0, f"搜索时间不能为负: {search_time}"

    print("✓ 所有测试通过!")


def test_timeout():
    """测试超时情况."""
    # 创建一个很长的文本A
    text_a = "这是一个很长的文本。" * 1000
    text_b = "测试文本"

    # 设置很短的时间阈值
    matcher = TextMatcher(text_a, similarity_threshold=0.5, time_threshold=0.001)

    result, similarity, position, search_time = matcher.find_best_match(text_b)

    print("超时测试结果:")
    print(f"结果: {result}")
    print(f"相似度: {similarity}")
    print(f"搜索用时: {search_time:.6f}秒")

    assert result == "无匹配文本", f"应该返回超时结果: {result}"
    assert similarity == 0.0, f"超时情况下相似度应该为0: {similarity}"
    assert position == -1, f"超时情况下位置应该为-1: {position}"

    print("✓ 超时测试通过!")


if __name__ == "__main__":
    test_find_best_match()
    test_timeout()
    print("所有测试完成!")

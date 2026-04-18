#!/usr/bin/env python3
"""测试时间阈值功能."""

import time

from main import TextMatcher


def test_time_threshold():
    """测试时间阈值功能."""
    print("🚀 开始测试时间阈值功能")
    print("=" * 50)

    # 创建一个很长的文本A来模拟耗时的搜索
    text_a = "Python programming language " * 1000  # 重复1000次，创建长文本
    text_b = "Python programming"

    print(f"文本A长度: {len(text_a)} 字符")
    print(f"文本B长度: {len(text_b)} 字符")

    # 测试1: 正常时间阈值（10秒）
    print("\n测试1: 正常时间阈值（10秒）")
    matcher = TextMatcher(text_a, similarity_threshold=0.6, time_threshold=10.0)

    start_time = time.time()
    best_match, similarity, position, search_time = matcher.find_best_match(text_b)
    elapsed_time = time.time() - start_time

    print(f"搜索用时: {search_time:.3f}秒")
    print(f"最佳匹配: {best_match[:30]}...")
    print(f"相似度: {similarity:.3f}")
    print(f"位置: {position}")

    if best_match != "无匹配文本":
        print("✅ 正常搜索完成")
    else:
        print("❌ 意外超时")

    # 测试2: 极短时间阈值（0.001秒）
    print("\n测试2: 极短时间阈值（0.001秒）")
    matcher_fast = TextMatcher(text_a, similarity_threshold=0.6, time_threshold=0.001)

    start_time = time.time()
    best_match, similarity, position, search_time = matcher_fast.find_best_match(text_b)
    elapsed_time = time.time() - start_time

    print(f"搜索用时: {search_time:.3f}秒")
    print(f"最佳匹配: {best_match}")
    print(f"相似度: {similarity:.3f}")
    print(f"位置: {position}")

    if best_match == "无匹配文本":
        print("✅ 正确触发时间阈值，返回'无匹配文本'")
    else:
        print("❌ 时间阈值未生效")

    # 测试3: 中等时间阈值（1秒）
    print("\n测试3: 中等时间阈值（1秒）")
    matcher_medium = TextMatcher(text_a, similarity_threshold=0.6, time_threshold=1.0)

    start_time = time.time()
    best_match, similarity, position, search_time = matcher_medium.find_best_match(
        text_b
    )
    elapsed_time = time.time() - start_time

    print(f"搜索用时: {search_time:.3f}秒")
    print(f"最佳匹配: {best_match[:30]}...")
    print(f"相似度: {similarity:.3f}")
    print(f"位置: {position}")

    if best_match != "无匹配文本":
        print("✅ 在1秒内完成搜索")
    else:
        print("❌ 1秒内未完成搜索")

    print("\n" + "=" * 50)
    print("🎯 时间阈值功能测试完成")


if __name__ == "__main__":
    test_time_threshold()

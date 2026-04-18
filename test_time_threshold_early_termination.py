#!/usr/bin/env python3
"""测试时间阈值能够及时终止搜索的功能."""

import sys
import time

from main import TextMatcher


def test_early_time_threshold_termination():
    """测试时间阈值能够及时终止搜索."""
    print("🚀 开始测试时间阈值及时终止功能")
    print("=" * 60)

    # 创建一个超长的文本A，确保生成候选列表会很耗时
    test_text_a = "Python " * 10000  # 50000个字符的超长文本
    test_text_b = "Python programming language"

    # 设置很短的时间阈值（0.1秒）
    time_threshold = 0.1
    similarity_threshold = 0.6

    print(f"文本A长度: {len(test_text_a)} 字符")
    print(f"文本B: {test_text_b}")
    print(f"时间阈值: {time_threshold} 秒")
    print(f"相似度阈值: {similarity_threshold}")
    print()

    # 创建匹配器
    matcher = TextMatcher(test_text_a, similarity_threshold, time_threshold)

    # 记录开始时间
    start_time = time.time()

    # 执行匹配
    result = matcher.find_best_match(test_text_b)

    # 记录结束时间
    end_time = time.time()
    actual_time = end_time - start_time

    print(f"实际搜索时间: {actual_time:.3f} 秒")
    print(f"返回结果: {result}")

    # 验证结果
    if result[0] == "无匹配文本":
        print("✅ 正确返回了超时结果")

        # 验证时间是否接近阈值（允许一定的误差）
        if actual_time <= time_threshold + 0.1:  # 允许0.1秒的误差
            print("✅ 搜索在时间阈值附近及时终止")

            # 验证返回的时间信息
            if len(result) == 4 and result[3] > 0:
                print(f"✅ 返回了正确的搜索时间: {result[3]:.3f}秒")
                success = True
            else:
                print("❌ 未返回正确的搜索时间信息")
                success = False
        else:
            print(f"❌ 搜索时间 {actual_time:.3f}秒 远超过阈值 {time_threshold}秒")
            success = False
    else:
        print("❌ 未返回超时结果")
        success = False

    print("\n" + "=" * 60)
    if success:
        print("🎉 时间阈值及时终止功能测试通过！")
    else:
        print("❌ 时间阈值及时终止功能测试失败！")

    return success


if __name__ == "__main__":
    success = test_early_time_threshold_termination()
    sys.exit(0 if success else 1)

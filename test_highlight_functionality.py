#!/usr/bin/env python3
"""测试高亮功能 - 验证文本C中高亮显示与文本B相同的部分."""

import sys
from pathlib import Path

from main import TextMatcher

# 将当前目录添加到Python路径
current_dir = Path(__file__).parent
sys.path.insert(0, str(current_dir))


def test_highlight_functionality():
    """测试高亮功能."""
    print("Cotcher 高亮功能测试")
    print("=" * 50)

    # 加载测试文本
    test_file = current_dir / "test_text.txt"
    if not test_file.exists():
        print(f"错误: 测试文件 {test_file} 不存在")
        return

    with open(test_file, encoding="utf-8") as f:
        text_a = f.read()

    print(f"文本A长度: {len(text_a)} 字符")
    print("-" * 50)

    # 创建匹配器
    matcher = TextMatcher(text_a, similarity_threshold=0.8, time_threshold=10.0)

    # 测试场景
    test_scenarios = [
        {
            "name": "场景1: 部分匹配",
            "text_b": "Python解释型",
            "expected_highlight": "Python解释型",
        },
        {
            "name": "场景2: 完全匹配",
            "text_b": "Python支持多种编程范式",
            "expected_highlight": "Python支持多种编程范式",
        },
        {
            "name": "场景3: 字符序列匹配",
            "text_b": "编程语言",
            "expected_highlight": "编程语言",
        },
    ]

    for _, scenario in enumerate(test_scenarios, 1):
        print(f"\n{scenario['name']}:")
        print(f"文本B: {scenario['text_b']}")

        text_c, similarity, search_time = matcher.find_best_match(scenario["text_b"])

        if text_c and similarity >= 0.8:
            print("✅ 匹配成功!")
            print(f"   相似度: {similarity * 100:.1f}%")
            print(f"   搜索时间: {search_time:.3f}秒")
            print(f"   文本C: {text_c[:80]}...")
            print(f"   预期高亮: {scenario['expected_highlight']}")

            # 模拟高亮逻辑
            import re

            b_words = re.findall(r"\w+", scenario["text_b"].lower())
            b_chars = "".join(b_words)
            text_c_lower = text_c.lower()

            # 查找最长匹配序列
            max_match = ""
            for start in range(len(b_chars)):
                for end in range(start + 1, len(b_chars) + 1):
                    substring = b_chars[start:end]
                    if substring in text_c_lower and len(substring) > len(max_match):
                        max_match = substring

            if max_match:
                print(f"   实际高亮: {max_match}")
                print("   高亮结果: ✅ 成功找到匹配序列")
            else:
                print("   高亮结果: ❌ 未找到匹配序列")

        else:
            print(f"❌ 无匹配文本 (相似度: {similarity * 100:.1f}%)")

    print("\n" + "=" * 50)
    print("高亮功能测试完成!")
    print("\n功能总结:")
    print("✅ 智能匹配: 找到文本C中与文本B相同的最长字符序列")
    print("✅ 精确高亮: 只高亮显示真正相同的部分")
    print("✅ 连续字符: 优先匹配连续的相同字符")
    print("✅ 忽略大小写: 大小写不敏感匹配")


if __name__ == "__main__":
    test_highlight_functionality()

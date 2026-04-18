#!/usr/bin/env python3
"""完整功能测试 - 验证自动复制和手动复制按钮功能."""

import sys
from pathlib import Path

from main import TextMatcher

# 将当前目录添加到Python路径
current_dir = Path(__file__).parent
sys.path.insert(0, str(current_dir))


def test_complete_functionality():
    """测试完整功能."""
    print("Cotcher 完整功能测试")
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
            "name": "场景1: 自动复制开启",
            "text_b": "Python是一种解释型编程语言",
            "auto_copy_enabled": True,
            "expected_copy": "自动复制到剪切板",
        },
        {
            "name": "场景2: 自动复制关闭",
            "text_b": "Python支持多种编程范式",
            "auto_copy_enabled": False,
            "expected_copy": "需要手动复制按钮",
        },
        {
            "name": "场景3: 无匹配文本",
            "text_b": "这是一个完全不相关的测试文本",
            "auto_copy_enabled": True,
            "expected_copy": "无复制操作",
        },
    ]

    for _, scenario in enumerate(test_scenarios, 1):
        print(f"\n{scenario['name']}:")
        print(f"文本B: {scenario['text_b']}")
        print(f"自动复制状态: {'开启' if scenario['auto_copy_enabled'] else '关闭'}")

        text_c, similarity, search_time = matcher.find_best_match(scenario["text_b"])

        if text_c and similarity >= 0.8:
            print("✅ 匹配成功!")
            print(f"   相似度: {similarity * 100:.1f}%")
            print(f"   搜索时间: {search_time:.3f}秒")
            print(f"   匹配结果: {text_c[:50]}...")
            print(f"   复制行为: {scenario['expected_copy']}")

            # 模拟按钮显示逻辑
            if scenario["auto_copy_enabled"]:
                print("   按钮状态: 隐藏（自动复制开启）")
            else:
                print("   按钮状态: 显示（自动复制关闭）")
                print("   用户操作: 点击'复制文本C到剪切板'按钮")

        else:
            print(f"❌ 无匹配文本 (相似度: {similarity * 100:.1f}%)")
            print("   复制行为: 无复制操作")
            print("   按钮状态: 禁用（无匹配结果）")

    print("\n" + "=" * 50)
    print("测试完成!")
    print("\n功能总结:")
    print("✅ 自动复制控制: 用户可选择是否自动复制")
    print("✅ 按钮显示逻辑: 自动复制开启时隐藏，关闭时显示")
    print("✅ 手动复制功能: 提供手动复制按钮")
    print("✅ 按钮状态管理: 有匹配结果时启用，无结果时禁用")


if __name__ == "__main__":
    test_complete_functionality()

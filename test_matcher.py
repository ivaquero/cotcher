#!/usr/bin/env python3
"""测试Cotcher的文本匹配功能."""

import time

from rapidfuzz import fuzz


def test_text_matcher():
    """测试文本匹配器."""
    # 测试文本A
    text_a = """Python是一种解释型、高级和通用的编程语言。Python的设计哲学强调代码的可读性和简洁的语法（尤其是使用空格缩进划分代码块，而非使用大括号或者关键词）。相比于C++或Java，Python让开发者能够用更少的代码表达想法，不管是小型还是大型程序。

Python解释器本身几乎可以在所有的操作系统中运行。Python的官方解释器CPython是用C语言编写的，是一个由社区驱动的自由软件，目前由Python软件基金会管理。

Python支持多种编程范式，包括结构化、面向对象和函数式编程。它拥有动态类型系统和垃圾回收功能，能够自动管理内存使用，并且支持自动内存管理。"""

    # 测试文本B
    text_b = "Python是一种解释型编程语言"

    print(f"文本A长度: {len(text_a)}")
    print(f"文本B长度: {len(text_b)}")
    print(f"文本B内容: {text_b}")
    print("-" * 50)

    # 执行匹配
    start_time = time.time()
    text_b_length = len(text_b)
    min_length = int(text_b_length * 0.9)
    max_length = int(text_b_length * 1.1)

    best_match = None
    best_similarity = 0.0
    comparisons = 0

    print(f"搜索范围: 长度 {min_length} - {max_length}")

    # 滑动窗口搜索
    for i in range(len(text_a) - min_length + 1):
        for length in range(min_length, min(max_length + 1, len(text_a) - i + 1)):
            candidate = text_a[i : i + length]
            similarity = fuzz.ratio(text_b, candidate) / 100.0
            comparisons += 1

            if similarity > best_similarity:
                best_similarity = similarity
                best_match = candidate
                print(
                    f"找到更好的匹配: 相似度 {similarity:.3f}, 位置 {i}, 长度 {length}"
                )

    search_time = time.time() - start_time

    print("-" * 50)
    print("搜索完成!")
    print(f"比较次数: {comparisons}")
    print(f"搜索时间: {search_time:.3f}秒")
    print(f"最佳匹配相似度: {best_similarity:.3f}")
    print(f"最佳匹配文本: {best_match}")

    return best_match, best_similarity, search_time


if __name__ == "__main__":
    test_text_matcher()

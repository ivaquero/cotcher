#!/usr/bin/env python3
"""Cotcher 主程序 - 文本匹配工具."""

import re
import sys
import time

from PyQt6.QtCore import QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from rapidfuzz import fuzz, process


class TextMatcher:
    """文本匹配器 - 使用 rapidfuzz 进行高效匹配."""

    def __init__(
        self,
        text_a: str,
        similarity_threshold: float = 0.8,
        time_threshold: float = 15.0,
    ):
        self.text_a = text_a
        self.similarity_threshold = similarity_threshold
        self.time_threshold = time_threshold

    def find_best_match(self, text_b: str) -> tuple[str, float, int, float]:
        """在文本A中找到与文本B最匹配的段落，返回(匹配文本, 相似度, 位置, 搜索时间)."""
        if not text_b or not self.text_a:
            return "", 0.0, 0, 0.0

        start_time = time.time()

        # 使用 rapidfuzz 进行高效匹配
        try:
            # 计算搜索范围 - 基于文本B的长度
            b_length = len(text_b)
            min_length = max(1, int(b_length * 0.8))  # 最小长度
            max_length = min(len(self.text_a), int(b_length * 1.2))  # 最大长度

            best_match = ""
            best_similarity = 0.0
            best_position = 0

            # 生成候选子串
            candidates = []
            for length in range(min_length, max_length + 1):
                for start in range(len(self.text_a) - length + 1):
                    substring = self.text_a[start : start + length]
                    candidates.append((substring, start))

                    # 定期检查时间阈值 - 每1000个候选检查一次
                    if len(candidates) % 1000 == 0:
                        elapsed_time = time.time() - start_time
                        if elapsed_time > self.time_threshold:
                            print(
                                f"搜索超时! 用时: {elapsed_time:.3f}秒, 阈值: {self.time_threshold}秒"
                            )
                            return "无匹配文本", 0.0, 0, elapsed_time

            # 使用 rapidfuzz 在所有候选中找到最佳匹配
            if candidates:
                # 检查是否超过时间阈值
                elapsed_time = time.time() - start_time
                if elapsed_time > self.time_threshold:
                    print(
                        f"搜索超时! 用时: {elapsed_time:.3f}秒, 阈值: {self.time_threshold}秒"
                    )
                    return "无匹配文本", 0.0, 0

                # 提取所有候选文本
                candidate_texts = [candidate[0] for candidate in candidates]

                # 使用 process.extractOne 找到最佳匹配
                result = process.extractOne(
                    text_b.lower(),  # 转换为小写
                    candidate_texts,
                    scorer=fuzz.ratio,
                    processor=str.lower,  # 处理器确保大小写不敏感
                    score_cutoff=self.similarity_threshold * 100,  # 分数阈值
                )

                if result:
                    match_text, score, _ = result
                    # 找到对应的位置
                    for substring, start_pos in candidates:
                        if substring == match_text:
                            best_match = substring
                            best_similarity = score / 100.0  # 转换为 0-1 范围
                            best_position = start_pos
                            break

                    # 检查最终用时
                    total_time = time.time() - start_time
                    print("搜索完成!")
                    print(f"候选数量: {len(candidates)}")
                    print(f"搜索时间: {total_time:.3f}秒")
                    print(f"最佳匹配相似度: {best_similarity:.3f}")
                    print(f"最佳匹配文本: {best_match[:50]}...")

                    return best_match, best_similarity, best_position, total_time

            print("未找到匹配!")
            return "", 0.0, 0, time.time() - start_time

        except Exception as e:
            print(f"匹配过程中出现错误: {e}")
            return "", 0.0, 0, time.time() - start_time


class ClipboardMonitor(QThread):
    """剪切板监控线程."""

    text_detected = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.last_text = ""
        self.monitoring = True

    def run(self):
        """监控剪切板."""
        while self.monitoring:
            try:
                # 获取剪切板文本
                clipboard = QApplication.clipboard()
                text = clipboard.text()

                # 如果文本发生变化且不为空
                if text and text != self.last_text:
                    self.last_text = text
                    self.text_detected.emit(text)

                # 等待一段时间
                self.msleep(500)  # 500ms

            except Exception as e:
                print(f"剪切板监控错误: {e}")
                self.msleep(1000)  # 出错时等待更长时间

    def stop(self):
        """停止监控."""
        self.monitoring = False


class MainWindow(QMainWindow):
    """主窗口."""

    def __init__(self):
        super().__init__()
        self.text_a_content = ""
        self.similarity_threshold = 0.8
        self.time_threshold = 30.0
        self.init_ui()
        self.setup_clipboard_monitor()

    def init_ui(self):
        """初始化UI."""
        self.setWindowTitle("Cotcher - 文本匹配工具")
        self.setGeometry(100, 100, 1200, 800)

        # 创建中央部件
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        # 创建主布局
        main_layout = QHBoxLayout(central_widget)

        # 左侧面板
        left_panel = QVBoxLayout()

        # 文件选择区域
        file_layout = QHBoxLayout()
        self.file_path_label = QLabel("文本A文件路径: 未选择")
        file_layout.addWidget(self.file_path_label)

        self.select_file_btn = QPushButton("选择文件")
        self.select_file_btn.clicked.connect(self.select_file)
        file_layout.addWidget(self.select_file_btn)

        left_panel.addLayout(file_layout)

        # 文本A区域
        text_a_label = QLabel("文本A (参考文本) - 可直接编辑或从文件加载:")
        left_panel.addWidget(text_a_label)

        self.text_a_edit = QTextEdit()
        self.text_a_edit.setPlainText(self.text_a_content)
        self.text_a_edit.textChanged.connect(self.on_text_a_changed)
        left_panel.addWidget(self.text_a_edit)

        # 参数设置
        params_layout = QHBoxLayout()

        # 相似度阈值
        params_layout.addWidget(QLabel("相似度阈值:"))
        self.similarity_spinbox = QSpinBox()
        self.similarity_spinbox.setRange(1, 100)
        self.similarity_spinbox.setValue(int(self.similarity_threshold * 100))
        self.similarity_spinbox.valueChanged.connect(self.on_similarity_changed)
        params_layout.addWidget(self.similarity_spinbox)

        # 时间阈值
        params_layout.addWidget(QLabel("时间阈值(秒):"))
        self.time_spinbox = QSpinBox()
        self.time_spinbox.setRange(1, 60)
        self.time_spinbox.setValue(int(self.time_threshold))
        self.time_spinbox.valueChanged.connect(self.on_time_changed)
        params_layout.addWidget(self.time_spinbox)

        params_layout.addStretch()
        left_panel.addLayout(params_layout)

        main_layout.addLayout(left_panel, 1)

        # 右侧面板
        right_panel = QVBoxLayout()

        # 文本B区域
        text_b_label = QLabel("文本B (待匹配文本):")
        right_panel.addWidget(text_b_label)

        self.text_b_edit = QTextEdit()
        self.text_b_edit.setPlaceholderText("输入或粘贴待匹配的文本...")
        self.text_b_edit.textChanged.connect(self.on_text_b_changed)
        right_panel.addWidget(self.text_b_edit)

        # 控制按钮
        button_layout = QHBoxLayout()

        self.match_button = QPushButton("手动匹配")
        self.match_button.clicked.connect(self.manual_match)
        button_layout.addWidget(self.match_button)

        # 自动复制选项
        self.auto_copy_checkbox = QCheckBox("自动复制匹配结果")
        self.auto_copy_checkbox.setChecked(False)  # 默认关闭
        self.auto_copy_checkbox.stateChanged.connect(self.on_auto_copy_changed)
        button_layout.addWidget(self.auto_copy_checkbox)

        button_layout.addStretch()
        right_panel.addLayout(button_layout)

        # 结果显示区域
        result_label = QLabel("匹配结果 (文本C):")
        right_panel.addWidget(result_label)

        self.result_text_edit = QTextEdit()
        self.result_text_edit.setReadOnly(True)
        self.result_text_edit.setPlaceholderText("匹配结果将在这里显示...")
        right_panel.addWidget(self.result_text_edit)

        # 复制按钮
        self.copy_button = QPushButton("复制文本C")
        self.copy_button.clicked.connect(self.manual_copy_text_c)
        self.copy_button.setVisible(True)  # 默认显示
        right_panel.addWidget(self.copy_button)

        # 状态标签
        self.status_label = QLabel("状态: 等待输入...")
        right_panel.addWidget(self.status_label)

        main_layout.addLayout(right_panel, 1)

    def setup_clipboard_monitor(self):
        """设置剪切板监控."""
        self.clipboard_monitor = ClipboardMonitor()
        self.clipboard_monitor.text_detected.connect(self.on_clipboard_text)
        self.clipboard_monitor.start()

    def on_text_a_changed(self):
        """文本A改变时的处理."""
        self.text_a_content = self.text_a_edit.toPlainText()

    def select_file(self):
        """选择文本文件."""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择文本文件", "", "文本文件 (*.txt);;Markdown文件 (*.md)"
        )
        if file_path:
            self.load_file(file_path)

    def load_file(self, file_path: str):
        """加载指定路径的文本文件."""
        """Load text file from specified path."""
        try:
            with open(file_path, encoding="utf-8") as f:
                file_content = f.read()
            self.text_a_content = file_content
            self.text_a_edit.setPlainText(file_content)
            self.file_path_label.setText(f"文本A文件路径: {file_path}")
            self.status_label.setText("状态: 文件加载成功")
            return True
        except Exception as e:
            QMessageBox.critical(self, "错误", f"文件读取失败: {e!s}")
            self.status_label.setText("状态: 文件加载失败")
            return False

    def on_text_b_changed(self):
        """文本B改变时的处理."""
        # 延迟匹配，避免频繁计算
        QTimer.singleShot(500, self.delayed_match)

    def on_similarity_changed(self, value):
        """相似度阈值改变."""
        self.similarity_threshold = value / 100.0

    def on_time_changed(self, value):
        """时间阈值改变."""
        self.time_threshold = value

    def on_auto_copy_changed(self, state):
        """自动复制选项改变."""
        # 根据自动复制状态显示/隐藏复制按钮
        self.copy_button.setVisible(not self.auto_copy_checkbox.isChecked())

    def on_clipboard_text(self, text):
        """剪切板文本检测."""
        self.text_b_edit.setPlainText(text)

    def delayed_match(self):
        """延迟匹配."""
        text_b = self.text_b_edit.toPlainText().strip()
        if text_b and self.text_a_content:
            self.perform_match(text_b)

    def manual_match(self):
        """手动匹配."""
        text_b = self.text_b_edit.toPlainText().strip()
        if not text_b:
            QMessageBox.warning(self, "警告", "请先输入文本B！")
            return

        if not self.text_a_content:
            QMessageBox.warning(self, "警告", "请先输入文本A！")
            return

        self.perform_match(text_b)

    def perform_match(self, text_b: str):
        """执行匹配."""
        try:
            # 创建匹配器
            matcher = TextMatcher(
                self.text_a_content, self.similarity_threshold, self.time_threshold
            )

            # 查找最佳匹配
            best_match, similarity, _, search_time = matcher.find_best_match(text_b)

            if similarity >= self.similarity_threshold:
                # 显示结果
                self.result_text_edit.setPlainText(best_match)
                self.status_label.setText(
                    f"状态: 匹配成功！相似度: {similarity:.3f}，用时: {search_time:.3f}秒"
                )

                # 高亮相同部分
                self.highlight_common_parts(text_b, best_match)

                # 如果启用了自动复制，复制到剪切板
                if self.auto_copy_checkbox.isChecked():
                    clipboard = QApplication.clipboard()
                    clipboard.setText(best_match)
                    self.status_label.setText(
                        f"状态: 匹配成功！已自动复制到剪切板。相似度: {similarity:.3f}，用时: {search_time:.3f}秒"
                    )

            else:
                self.result_text_edit.setPlainText("未找到足够相似的匹配")
                self.status_label.setText(
                    f"状态: 未找到匹配。最佳相似度: {similarity:.3f}，用时: {search_time:.3f}秒"
                )

        except Exception as e:
            QMessageBox.critical(self, "错误", f"匹配过程中出现错误:\n{e!s}")
            self.status_label.setText("状态: 匹配失败")

    def is_word_boundary(self, text: str, start: int, end: int) -> bool:
        """检查是否是单词边界."""
        # 检查左边边界
        left_ok = True
        if start > 0:
            char_before = text[start - 1]
            # 如果左边是字母或数字，则不是完整单词
            if re.match(r"[a-zA-Z0-9]", char_before):
                left_ok = False

        # 检查右边边界
        right_ok = True
        if end < len(text):
            char_after = text[end]
            # 如果右边是字母或数字，则不是完整单词
            if re.match(r"[a-zA-Z0-9]", char_after):
                right_ok = False

        return left_ok and right_ok

    def highlight_common_parts(self, text_b, text_c):
        """高亮显示相同部分 - 高亮所有文本C和文本B相同的单词（不一定连续）."""
        # 清除之前的高亮
        cursor = self.result_text_edit.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        normal_format = QTextCharFormat()
        cursor.setCharFormat(normal_format)

        # 设置红色高亮格式
        format_red = QTextCharFormat()
        format_red.setForeground(QColor("red"))
        format_red.setFontWeight(QFont.Weight.Bold)

        # 提取文本B中的所有单词（支持中英文）
        b_words = []

        # 提取英文单词
        english_words = re.findall(r"[a-zA-Z]+", text_b)
        b_words.extend(english_words)

        # 提取中文（按字符提取，然后尝试组合）
        chinese_chars = re.sub(r"[a-zA-Z0-9\s\W]+", "", text_b)

        # 将中文文本按字符拆分，然后尝试2-3字符组合
        if chinese_chars:
            # 先添加单个中文字符（长度大于1）
            b_words.extend(list(chinese_chars))

            # 添加2字符组合
            b_words.extend(
                [
                    chinese_chars[i] + chinese_chars[i + 1]
                    for i in range(len(chinese_chars) - 1)
                ]
            )

            # 添加3字符组合
            b_words.extend(
                [
                    chinese_chars[i] + chinese_chars[i + 1] + chinese_chars[i + 2]
                    for i in range(len(chinese_chars) - 2)
                ]
            )

        # 去除重复和单字符（英文除外）
        b_words = list(set(b_words))
        b_words = [
            word for word in b_words if len(word) > 1 or re.match(r"[a-zA-Z]", word)
        ]

        # 在文本C中查找所有匹配的单词
        text_c_lower = text_c.lower()

        # 高亮所有匹配的单词
        for word in b_words:
            word_lower = word.lower()
            start_pos = 0
            while True:
                start_pos = text_c_lower.find(word_lower, start_pos)
                if start_pos == -1:
                    break

                # 检查是否是完整单词边界
                if self.is_word_boundary(text_c, start_pos, start_pos + len(word)):
                    # 高亮这个单词
                    cursor.setPosition(start_pos)
                    cursor.movePosition(
                        QTextCursor.MoveOperation.Right,
                        QTextCursor.MoveMode.KeepAnchor,
                        len(word),
                    )
                    cursor.setCharFormat(format_red)

                # 继续查找下一个匹配
                start_pos += 1

    def manual_copy_text_c(self):
        """手动复制文本C到剪切板."""
        text_c = self.result_text_edit.toPlainText()
        if text_c:
            clipboard = QApplication.clipboard()
            clipboard.setText(text_c)
            self.status_label.setText("状态: 已复制到剪切板")
        else:
            QMessageBox.warning(self, "警告", "没有可复制的内容！")

    def closeEvent(self, event):
        """关闭事件."""
        # 停止剪切板监控
        if hasattr(self, "clipboard_monitor"):
            self.clipboard_monitor.stop()
            self.clipboard_monitor.wait()
        event.accept()


def main():
    """主函数."""
    app = QApplication(sys.argv)

    # 设置应用样式
    app.setStyle("Fusion")

    # 创建并显示主窗口
    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Cotcher 主程序 - 文本匹配工具."""

import re
import sys
import time

from PySide6.QtCore import QSettings, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from rapidfuzz import fuzz


class TextMatcher:
    """文本匹配器 - 使用 rapidfuzz 进行高效匹配."""

    def __init__(
        self,
        text_a: str,
        similarity_threshold: float,
        time_threshold: float,
    ):
        self.text_a = text_a
        self.similarity_threshold = similarity_threshold
        self.time_threshold = time_threshold
        self.last_search_end_pos = 0  # 记录上次搜索的结束位置，用于继续搜索

    def find_best_match(
        self, text_b: str, start_from_last_pos: bool = False
    ) -> tuple[str, float, int, float]:
        """在文本A中搜索与文本B相似度最高的片段.

        Args:
            text_b: 待匹配的文本
            start_from_last_pos: 是否从上次搜索结束位置开始，默认为False（从头开始）

        Returns:
            tuple: (最佳匹配片段, 相似度, 匹配位置, 搜索用时)
                  如果超时或找不到匹配，返回 ("无匹配文本", 0.0, -1, 超时时间)
        """
        start_time = time.time()

        if not text_b or not self.text_a:
            return ("无匹配文本", 0.0, -1, time.time() - start_time)

        text_b_length = len(text_b)
        min_length = int(text_b_length * 0.9)  # -10%
        max_length = int(text_b_length * 1.1)  # +10%

        # 确保最小长度至少为1
        min_length = max(1, min_length)

        best_match = ""
        best_similarity = 0.0
        best_position = -1

        # 滑动窗口搜索
        text_a_length = len(self.text_a)
        extra_length = 2

        # 确定搜索起始位置
        search_start_pos = self.last_search_end_pos if start_from_last_pos else 0

        for window_start in range(search_start_pos, text_a_length):
            # 检查是否超时
            current_time = time.time()
            if current_time - start_time > self.time_threshold:
                return ("无匹配文本", 0.0, -1, current_time - start_time)

            # 尝试不同长度的窗口
            for window_length in range(
                min_length, min(max_length + 1, text_a_length - window_start + 1)
            ):
                window_end = window_start + window_length
                current_window = self.text_a[
                    max(0, window_start - extra_length) : min(
                        text_a_length, window_end + extra_length
                    )
                ]

                # 计算相似度
                similarity = fuzz.ratio(text_b, current_window) / 100.0

                # 更新最佳匹配
                if similarity > best_similarity:
                    best_similarity = similarity
                    best_match = current_window
                    best_position = window_start

                # 如果找到完全匹配，可以提前返回
                if similarity >= 1.0:
                    search_time = time.time() - start_time
                    # 更新下次搜索的起始位置为当前匹配位置的下一个位置
                    self.last_search_end_pos = best_position + 1
                    return (best_match, best_similarity, best_position, search_time)

        search_time = time.time() - start_time

        # 如果没有找到任何匹配，返回默认值
        if best_similarity == 0.0:
            return ("无匹配文本", 0.0, -1, search_time)

        # 更新下次搜索的起始位置为当前最佳匹配位置的下一个位置
        self.last_search_end_pos = best_position + 1
        return (best_match, best_similarity, best_position, search_time)


class ClipboardMonitor(QThread):
    """剪切板监控线程."""

    text_detected = Signal(str)

    def __init__(self, monitor_interval=500):
        super().__init__()
        self.last_text = ""
        self.monitoring = True
        self.monitor_interval = monitor_interval  # 监控间隔（毫秒）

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
                self.msleep(self.monitor_interval)

            except Exception as e:
                print(f"剪切板监控错误: {e}")
                self.msleep(1000)  # 出错时等待更长时间

    def stop(self):
        """停止监控."""
        self.monitoring = False

    def set_monitor_interval(self, interval):
        """设置监控间隔."""
        self.monitor_interval = interval


class MainWindow(QMainWindow):
    """主窗口."""

    def __init__(self):
        super().__init__()
        self.text_a_content = ""
        self.similarity_threshold = 0.8
        self.time_threshold = 20.0
        self.monitor_frequency = 1_000  # 监控频率（毫秒）

        # 初始化设置
        self.settings = QSettings("Cotcher", "TextMatcher")
        self.last_directory = self.settings.value("last_directory", "")

        self.init_ui()
        self.setup_clipboard_monitor()

    def init_ui(self):
        """初始化UI - 可拉伸布局."""
        self.setWindowTitle("Cotcher - 文本匹配工具")
        self.setGeometry(100, 100, 600, 700)  # 更合理的初始尺寸

        # 创建中央部件
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        # 创建主布局
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(5, 5, 5, 5)  # 减小边距

        # 顶部工具栏
        toolbar = QHBoxLayout()
        toolbar.setSpacing(5)  # 减小间距

        # 文件选择
        self.file_path_label = QLabel("参考文本: 未选择文件")
        toolbar.addWidget(self.file_path_label)

        self.select_file_btn = QPushButton("选择参考文件")
        self.select_file_btn.clicked.connect(self.select_file)
        toolbar.addWidget(self.select_file_btn)

        toolbar.addStretch()

        # 参数设置 - 更紧凑的布局
        params_layout = QHBoxLayout()
        params_layout.setSpacing(2)  # 极小间距

        params_layout.addWidget(QLabel("相似度:"))
        self.similarity_spinbox = QSpinBox()
        self.similarity_spinbox.setRange(1, 100)
        self.similarity_spinbox.setValue(int(self.similarity_threshold * 100))
        self.similarity_spinbox.valueChanged.connect(self.on_similarity_changed)
        self.similarity_spinbox.setFixedWidth(50)
        params_layout.addWidget(self.similarity_spinbox)

        params_layout.addWidget(QLabel("%"))

        params_layout.addWidget(QLabel("超时:"))
        self.time_spinbox = QSpinBox()
        self.time_spinbox.setRange(1, 60)
        self.time_spinbox.setValue(int(self.time_threshold))
        self.time_spinbox.valueChanged.connect(self.on_time_changed)
        self.time_spinbox.setFixedWidth(50)
        params_layout.addWidget(self.time_spinbox)
        params_layout.addWidget(QLabel("秒"))

        params_layout.addWidget(QLabel("监控:"))
        self.monitor_spinbox = QSpinBox()
        self.monitor_spinbox.setRange(100, 5000)  # 100ms到5秒
        self.monitor_spinbox.setValue(self.monitor_frequency)
        self.monitor_spinbox.setSingleStep(100)  # 步长100ms
        self.monitor_spinbox.valueChanged.connect(self.on_monitor_frequency_changed)
        self.monitor_spinbox.setFixedWidth(60)
        params_layout.addWidget(self.monitor_spinbox)
        params_layout.addWidget(QLabel("ms"))

        # 添加保持最前复选框
        self.always_on_top_checkbox = QCheckBox("保持最前")
        self.always_on_top_checkbox.setChecked(False)
        self.always_on_top_checkbox.stateChanged.connect(self.on_always_on_top_changed)
        params_layout.addWidget(self.always_on_top_checkbox)

        toolbar.addLayout(params_layout)
        main_layout.addLayout(toolbar)

        # 创建可拉伸的内容区域
        # 上半部分：文本B输入
        text_b_label = QLabel("待匹配文本:")
        main_layout.addWidget(text_b_label)

        self.text_b_edit = QTextEdit()
        self.text_b_edit.setPlaceholderText("输入或粘贴待匹配的文本...")
        self.text_b_edit.textChanged.connect(self.on_text_b_changed)
        # 设置尺寸策略为可拉伸
        self.text_b_edit.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        main_layout.addWidget(self.text_b_edit, 1)  # 设置拉伸因子

        # 控制按钮 - 更紧凑
        button_layout = QHBoxLayout()
        button_layout.setSpacing(5)

        self.match_button = QPushButton("手动匹配")
        self.match_button.clicked.connect(self.manual_match)
        button_layout.addWidget(self.match_button)

        self.auto_copy_checkbox = QCheckBox("自动复制")
        self.auto_copy_checkbox.setChecked(False)
        self.auto_copy_checkbox.stateChanged.connect(self.on_auto_copy_changed)
        button_layout.addWidget(self.auto_copy_checkbox)

        button_layout.addStretch()
        main_layout.addLayout(button_layout)

        # 下半部分：结果显示
        result_label = QLabel("匹配结果:")
        main_layout.addWidget(result_label)

        self.result_text_edit = QTextEdit()
        self.result_text_edit.setReadOnly(True)
        self.result_text_edit.setPlaceholderText("匹配结果将在这里显示...")
        # 设置尺寸策略为可拉伸
        self.result_text_edit.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        main_layout.addWidget(self.result_text_edit, 1)  # 设置拉伸因子

        # 复制按钮
        self.copy_button = QPushButton("复制结果")
        self.copy_button.clicked.connect(self.manual_copy_text_c)
        self.copy_button.setVisible(True)
        main_layout.addWidget(self.copy_button)

        # 状态栏 - 固定在最底部
        self.status_label = QLabel("状态: 等待输入...")
        main_layout.addWidget(self.status_label)

    def setup_clipboard_monitor(self):
        """设置剪切板监控."""
        self.clipboard_monitor = ClipboardMonitor()
        self.clipboard_monitor.text_detected.connect(self.on_clipboard_text)
        self.clipboard_monitor.start()

    def on_text_a_changed(self):
        """文本A改变时的处理 - 现在通过文件加载."""
        # 文本A现在只通过文件加载，不通过编辑区域

    def select_file(self):
        """选择文本文件."""
        # 使用上一次的目录作为默认目录，如果没有则使用应用所在目录
        default_dir = (
            self.last_directory
            if self.last_directory
            else QApplication.applicationDirPath()
        )

        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择文本文件", default_dir, "文本文件 (*.txt);;Markdown文件 (*.md)"
        )
        if file_path:
            # 保存文件所在目录
            file_dir = file_path[: file_path.rfind("/")]
            self.last_directory = file_dir
            self.settings.setValue("last_directory", file_dir)

            self.load_file(file_path)

    def load_file(self, file_path: str):
        """加载指定路径的文本文件."""
        try:
            with open(file_path, encoding="utf-8") as f:
                file_content = f.read()
            self.text_a_content = file_content
            # 更新标签显示文件名而非完整路径
            file_name = (
                file_path.split("/")[-1]
                if "/" in file_path
                else file_path.split("\\")[-1]
            )
            self.file_path_label.setText(f"参考文本: {file_name}")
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

    def on_monitor_frequency_changed(self, value):
        """监控频率改变."""
        self.monitor_frequency = value
        if hasattr(self, "clipboard_monitor"):
            self.clipboard_monitor.set_monitor_interval(value)

    def on_always_on_top_changed(self, state):
        """保持最前状态改变."""
        if state == 2:  # Qt.Checked
            self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        else:
            self.setWindowFlags(
                self.windowFlags() & ~Qt.WindowType.WindowStaysOnTopHint
            )
        self.show()  # 重新显示窗口以应用更改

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
            QMessageBox.warning(self, "警告", "请先输入待匹配文本！")
            return

        if not self.text_a_content:
            QMessageBox.warning(self, "警告", "请先选择参考文本文件！")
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

import re
import sys
import time

from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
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
from rapidfuzz import fuzz


class ClipboardMonitor(QThread):
    """剪切板监控线程."""

    clipboard_changed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.clipboard = None
        self.last_text = ""
        self.running = True

    def run(self):
        """监控剪切板变化."""
        # 在线程中初始化剪切板访问
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        if app is None:
            return

        self.clipboard = app.clipboard()
        if self.clipboard is None:
            return

        while self.running:
            try:
                text = self.clipboard.text()
                if text != self.last_text:
                    self.last_text = text
                    self.clipboard_changed.emit(text)
                self.msleep(500)  # 每500ms检查一次
            except Exception:
                # 静默处理剪切板访问异常
                self.msleep(1000)

    def stop(self):
        """停止监控."""
        self.running = False


class TextMatcher:
    """文本匹配器."""

    def __init__(self, text_a: str, similarity_threshold: float, time_threshold: float):
        self.text_a = text_a
        self.similarity_threshold = similarity_threshold
        self.time_threshold = time_threshold

    def find_best_match(self, text_b: str):
        """在文本A中查找与文本B最相似的片段."""
        if not text_b or not self.text_a:
            return None, 0.0, 0.0

        start_time = time.time()
        text_b_length = len(text_b)
        min_length = int(text_b_length * 0.9)
        max_length = int(text_b_length * 1.1)

        best_match = None
        best_similarity = 0.0

        # 滑动窗口搜索
        for i in range(len(self.text_a) - min_length + 1):
            for length in range(
                min_length, min(max_length + 1, len(self.text_a) - i + 1)
            ):
                candidate = self.text_a[i : i + length]
                similarity = fuzz.ratio(text_b, candidate) / 100.0

                if similarity > best_similarity:
                    best_similarity = similarity
                    best_match = candidate

                # 检查时间限制
                if time.time() - start_time > self.time_threshold:
                    return None, 0.0, time.time() - start_time

        search_time = time.time() - start_time
        return best_match, best_similarity, search_time


class MainWindow(QMainWindow):
    """主窗口."""

    def __init__(self):
        super().__init__()
        self.text_a_content = ""
        self.similarity_threshold = 0.8
        self.time_threshold = 10.0
        self.init_ui()
        self.setup_clipboard_monitor()

    def init_ui(self):
        """初始化UI."""
        self.setWindowTitle("Cotcher - 文本匹配自动化程序")
        self.setGeometry(100, 100, 1200, 800)

        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)

        # 控制面板
        control_group = QGroupBox("控制面板")
        control_layout = QGridLayout(control_group)

        # 文件选择
        control_layout.addWidget(QLabel("文本A路径:"), 0, 0)
        self.file_path_label = QLabel("未选择文件")
        control_layout.addWidget(self.file_path_label, 0, 1)
        self.select_file_btn = QPushButton("选择文件")
        self.select_file_btn.clicked.connect(self.select_file)
        control_layout.addWidget(self.select_file_btn, 0, 2)

        # 相似度阈值
        control_layout.addWidget(QLabel("相似度阈值 (%)"), 1, 0)
        self.similarity_spinbox = QSpinBox()
        self.similarity_spinbox.setRange(0, 100)
        self.similarity_spinbox.setValue(80)
        self.similarity_spinbox.valueChanged.connect(self.update_similarity_threshold)
        control_layout.addWidget(self.similarity_spinbox, 1, 1)

        # 时间阈值
        control_layout.addWidget(QLabel("时间阈值 (秒)"), 2, 0)
        self.time_spinbox = QDoubleSpinBox()
        self.time_spinbox.setRange(0.1, 60.0)
        self.time_spinbox.setValue(10.0)
        self.time_spinbox.setSingleStep(0.5)
        self.time_spinbox.valueChanged.connect(self.update_time_threshold)
        control_layout.addWidget(self.time_spinbox, 2, 1)

        # 自动复制选项
        control_layout.addWidget(QLabel("自动复制"), 3, 0)
        self.auto_copy_checkbox = QCheckBox("匹配成功后自动复制文本C到剪切板")
        self.auto_copy_checkbox.setChecked(False)  # 默认关闭
        self.auto_copy_checkbox.stateChanged.connect(self.update_copy_button_visibility)
        control_layout.addWidget(self.auto_copy_checkbox, 3, 1)

        layout.addWidget(control_group)

        # 显示区域
        display_group = QGroupBox("匹配结果")
        display_layout = QGridLayout(display_group)

        # 剪切板文本
        display_layout.addWidget(QLabel("剪切板文本 (文本B)"), 0, 0)
        self.clipboard_text_edit = QTextEdit()
        self.clipboard_text_edit.setReadOnly(True)
        self.clipboard_text_edit.setMaximumHeight(150)
        display_layout.addWidget(self.clipboard_text_edit, 1, 0)

        # 匹配结果
        display_layout.addWidget(QLabel("匹配结果 (文本C)"), 0, 1)
        self.result_text_edit = QTextEdit()
        self.result_text_edit.setReadOnly(True)
        self.result_text_edit.setMaximumHeight(150)
        display_layout.addWidget(self.result_text_edit, 1, 1)

        # 状态信息
        status_layout = QHBoxLayout()
        self.status_label = QLabel("状态: 等待剪切板内容")
        self.similarity_label = QLabel("相似度: 0%")
        self.time_label = QLabel("搜索时间: 0.0秒")
        status_layout.addWidget(self.status_label)
        status_layout.addWidget(self.similarity_label)
        status_layout.addWidget(self.time_label)
        display_layout.addLayout(status_layout, 2, 0, 1, 2)

        # 手动复制按钮
        self.copy_button = QPushButton("复制文本C到剪切板")
        self.copy_button.clicked.connect(self.manual_copy_text_c)
        self.copy_button.setEnabled(False)  # 初始禁用
        display_layout.addWidget(self.copy_button, 3, 0, 1, 2)

        layout.addWidget(display_group)

        # 文本A内容显示
        text_a_group = QGroupBox("文本A内容")
        text_a_layout = QVBoxLayout(text_a_group)
        self.text_a_edit = QTextEdit()
        self.text_a_edit.setReadOnly(True)
        text_a_layout.addWidget(self.text_a_edit)
        layout.addWidget(text_a_group)

    def setup_clipboard_monitor(self):
        """设置剪切板监控."""
        self.monitor = ClipboardMonitor()
        self.monitor.clipboard_changed.connect(self.on_clipboard_change)
        self.monitor.start()

    def select_file(self):
        """选择文本文件."""
        file_path, _ = QFileDialog.getOpenFileName(
            self, "选择文本文件", "", "文本文件 (*.txt);;所有文件 (*.*)"
        )
        if file_path:
            try:
                with open(file_path, encoding="utf-8") as f:
                    self.text_a_content = f.read()
                self.file_path_label.setText(file_path)
                self.text_a_edit.setPlainText(self.text_a_content)
            except Exception as e:
                QMessageBox.critical(self, "错误", f"文件读取失败: {e!s}")

    def update_similarity_threshold(self, value):
        """更新相似度阈值."""
        self.similarity_threshold = value / 100.0

    def update_time_threshold(self, value):
        """更新时间阈值."""
        self.time_threshold = value

    def update_copy_button_visibility(self):
        """根据自动复制状态更新复制按钮的显示."""
        if self.auto_copy_checkbox.isChecked():
            # 自动复制开启时，隐藏手动复制按钮
            self.copy_button.hide()
        else:
            # 自动复制关闭时，显示手动复制按钮
            self.copy_button.show()

    def on_clipboard_change(self, text_b):
        """处理剪切板变化."""
        self.clipboard_text_edit.setPlainText(text_b)

        if not self.text_a_content:
            self.status_label.setText("状态: 请先选择文本A文件")
            return

        if not text_b:
            self.status_label.setText("状态: 剪切板为空")
            return

        # 执行匹配
        matcher = TextMatcher(
            self.text_a_content, self.similarity_threshold, self.time_threshold
        )
        text_c, similarity, search_time = matcher.find_best_match(text_b)

        self.time_label.setText(f"搜索时间: {search_time:.2f}秒")

        if text_c is None or similarity < self.similarity_threshold:
            self.status_label.setText("状态: 无匹配文本")
            self.similarity_label.setText(f"相似度: {similarity * 100:.1f}%")
            self.result_text_edit.clear()
            self.copy_button.setEnabled(False)  # 禁用复制按钮
        else:
            self.status_label.setText("状态: 匹配成功")
            self.similarity_label.setText(f"相似度: {similarity * 100:.1f}%")
            self.result_text_edit.setPlainText(text_c)

            # 高亮显示相同部分
            self.highlight_common_parts(text_b, text_c)

            # 根据复选框状态决定是否复制到剪切板
            if self.auto_copy_checkbox.isChecked():
                clipboard = QApplication.clipboard()
                clipboard.setText(text_c)

            # 启用复制按钮（只有在有匹配结果时）
            self.copy_button.setEnabled(True)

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

    def closeEvent(self, event):
        """关闭事件."""
        self.monitor.stop()
        self.monitor.wait()
        event.accept()


def main():
    """主函数."""
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

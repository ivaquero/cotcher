import os
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import pyperclip
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


class CotcherApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Cotcher - 文本匹配自动化程序")
        self.root.geometry("800x600")

        # 配置
        self.text_a_path = tk.StringVar()
        self.similarity_threshold = tk.DoubleVar(value=0.8)
        self.text_a_content = ""
        self.is_monitoring = False
        self.monitoring_thread = None

        self.setup_ui()
        self.load_text_a()

    def setup_ui(self):
        # 主框架
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))

        # 配置区域
        config_frame = ttk.LabelFrame(main_frame, text="配置", padding="10")
        config_frame.grid(
            row=0, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(0, 10)
        )

        # 文本A路径选择
        ttk.Label(config_frame, text="文本A路径:").grid(
            row=0, column=0, sticky=tk.W, padx=(0, 5)
        )
        ttk.Entry(config_frame, textvariable=self.text_a_path, width=50).grid(
            row=0, column=1, padx=5
        )
        ttk.Button(config_frame, text="浏览", command=self.browse_file).grid(
            row=0, column=2, padx=5
        )

        # 相似度阈值
        ttk.Label(config_frame, text="相似度阈值:").grid(
            row=1, column=0, sticky=tk.W, padx=(0, 5), pady=(5, 0)
        )
        threshold_frame = ttk.Frame(config_frame)
        threshold_frame.grid(row=1, column=1, sticky=tk.W, pady=(5, 0))

        ttk.Scale(
            threshold_frame,
            from_=0.1,
            to=1.0,
            variable=self.similarity_threshold,
            orient=tk.HORIZONTAL,
            length=200,
            command=self.update_threshold_label,
        ).pack(side=tk.LEFT, padx=(0, 10))
        self.threshold_label = ttk.Label(
            threshold_frame, text=f"{self.similarity_threshold.get():.1%}"
        )
        self.threshold_label.pack(side=tk.LEFT)

        # 控制按钮
        button_frame = ttk.Frame(config_frame)
        button_frame.grid(row=2, column=0, columnspan=3, pady=(10, 0))

        self.start_button = ttk.Button(
            button_frame, text="开始监控", command=self.start_monitoring
        )
        self.start_button.pack(side=tk.LEFT, padx=5)

        self.stop_button = ttk.Button(
            button_frame,
            text="停止监控",
            command=self.stop_monitoring,
            state=tk.DISABLED,
        )
        self.stop_button.pack(side=tk.LEFT, padx=5)

        # 状态显示区域
        status_frame = ttk.LabelFrame(main_frame, text="状态", padding="10")
        status_frame.grid(
            row=1, column=0, columnspan=2, sticky=(tk.W, tk.E, tk.N, tk.S), pady=(0, 10)
        )

        # 监控状态
        ttk.Label(status_frame, text="监控状态:").grid(row=0, column=0, sticky=tk.W)
        self.status_label = ttk.Label(status_frame, text="未开始监控", foreground="red")
        self.status_label.grid(row=0, column=1, sticky=tk.W, padx=10)

        # 当前相似度
        ttk.Label(status_frame, text="当前相似度:").grid(
            row=1, column=0, sticky=tk.W, pady=(5, 0)
        )
        self.similarity_label = ttk.Label(
            status_frame, text="无匹配", foreground="gray"
        )
        self.similarity_label.grid(row=1, column=1, sticky=tk.W, padx=10, pady=(5, 0))

        # 文本显示区域
        text_frame = ttk.LabelFrame(main_frame, text="文本内容", padding="10")
        text_frame.grid(row=2, column=0, columnspan=2, sticky=(tk.W, tk.E, tk.N, tk.S))

        # 剪切板文本
        ttk.Label(text_frame, text="剪切板文本 (文本B):").grid(
            row=0, column=0, sticky=tk.W
        )
        self.clipboard_text = tk.Text(text_frame, height=6, width=40, wrap=tk.WORD)
        self.clipboard_text.grid(
            row=1, column=0, padx=(0, 10), sticky=(tk.W, tk.E, tk.N, tk.S)
        )
        clipboard_scroll = ttk.Scrollbar(
            text_frame, orient=tk.VERTICAL, command=self.clipboard_text.yview
        )
        clipboard_scroll.grid(row=1, column=1, sticky=(tk.N, tk.S))
        self.clipboard_text.config(yscrollcommand=clipboard_scroll.set)

        # 匹配文本
        ttk.Label(text_frame, text="匹配文本 (文本C):").grid(
            row=0, column=2, sticky=tk.W
        )
        self.matched_text = tk.Text(
            text_frame, height=6, width=40, wrap=tk.WORD, state=tk.DISABLED
        )
        self.matched_text.grid(row=1, column=2, sticky=(tk.W, tk.E, tk.N, tk.S))
        matched_scroll = ttk.Scrollbar(
            text_frame, orient=tk.VERTICAL, command=self.matched_text.yview
        )
        matched_scroll.grid(row=1, column=3, sticky=(tk.N, tk.S))
        self.matched_text.config(yscrollcommand=matched_scroll.set)

        # 配置行列权重
        main_frame.columnconfigure(0, weight=1)
        main_frame.rowconfigure(2, weight=1)
        text_frame.columnconfigure(0, weight=1)
        text_frame.columnconfigure(2, weight=1)
        text_frame.rowconfigure(1, weight=1)

        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

    def update_threshold_label(self, value):
        self.threshold_label.config(text=f"{float(value):.1%}")

    def browse_file(self):
        filename = filedialog.askopenfilename(
            title="选择文本文件", filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")]
        )
        if filename:
            self.text_a_path.set(filename)
            self.load_text_a()

    def load_text_a(self):
        if self.text_a_path.get() and os.path.exists(self.text_a_path.get()):
            try:
                with open(self.text_a_path.get(), "r", encoding="utf-8") as file:
                    self.text_a_content = file.read()
                messagebox.showinfo(
                    "成功", f"已加载文本A，共 {len(self.text_a_content)} 字符"
                )
            except Exception as e:
                messagebox.showerror("错误", f"无法读取文件: {str(e)}")
                self.text_a_content = ""

    def start_monitoring(self):
        if not self.text_a_content:
            messagebox.showwarning("警告", "请先选择有效的文本A文件")
            return

        self.is_monitoring = True
        self.start_button.config(state=tk.DISABLED)
        self.stop_button.config(state=tk.NORMAL)
        self.status_label.config(text="正在监控...", foreground="green")

        self.monitoring_thread = threading.Thread(
            target=self.monitor_clipboard, daemon=True
        )
        self.monitoring_thread.start()

    def stop_monitoring(self):
        self.is_monitoring = False
        self.start_button.config(state=tk.NORMAL)
        self.stop_button.config(state=tk.DISABLED)
        self.status_label.config(text="监控已停止", foreground="red")

    def monitor_clipboard(self):
        last_clipboard_text = ""

        while self.is_monitoring:
            try:
                current_clipboard = pyperclip.paste()

                if current_clipboard != last_clipboard_text:
                    last_clipboard_text = current_clipboard
                    self.root.after(0, self.update_clipboard_display, current_clipboard)

                    if current_clipboard.strip():
                        self.find_best_match(current_clipboard)

                time.sleep(0.5)  # 每500ms检查一次

            except Exception as e:
                print(f"监控过程中出现错误: {e}")
                time.sleep(1)

    def update_clipboard_display(self, text):
        self.clipboard_text.delete(1.0, tk.END)
        self.clipboard_text.insert(1.0, text)

    def find_best_match(self, text_b):
        try:
            if not self.text_a_content.strip():
                return

            # 将文本A分割成段落或句子进行匹配
            segments = self.split_text_into_segments(self.text_a_content)

            if not segments:
                return

            # 使用TF-IDF计算相似度
            vectorizer = TfidfVectorizer(stop_words=None, max_features=1000)

            # 为每个段落计算相似度
            best_similarity = 0
            best_match = ""

            for segment in segments:
                if len(segment.strip()) < 10:  # 跳过太短的段落
                    continue

                try:
                    # 计算TF-IDF相似度
                    tfidf_matrix = vectorizer.fit_transform([segment, text_b])
                    similarity = cosine_similarity(
                        tfidf_matrix[0:1], tfidf_matrix[1:2]
                    )[0][0]

                    if similarity > best_similarity:
                        best_similarity = similarity
                        best_match = segment
                except:
                    continue

            # 更新UI显示
            self.root.after(0, self.update_match_result, best_match, best_similarity)

            # 如果相似度超过阈值，复制到剪切板
            if best_similarity >= self.similarity_threshold.get() and best_match:
                pyperclip.copy(best_match)

        except Exception as e:
            print(f"匹配过程中出现错误: {e}")
            self.root.after(0, self.update_match_result, "", 0)

    def split_text_into_segments(self, text):
        # 首先尝试按段落分割
        paragraphs = text.split("\n\n")
        if len(paragraphs) > 1:
            return [p.strip() for p in paragraphs if p.strip()]

        # 如果段落太少，尝试按句子分割
        import re

        sentences = re.split(r"[。！？.!?]", text)
        return [s.strip() for s in sentences if s.strip()]

    def update_match_result(self, matched_text, similarity):
        self.matched_text.config(state=tk.NORMAL)
        self.matched_text.delete(1.0, tk.END)

        if matched_text and similarity > 0:
            self.matched_text.insert(1.0, matched_text)
            self.similarity_label.config(text=f"{similarity:.1%}", foreground="green")
        else:
            self.matched_text.insert(1.0, "无匹配文本")
            self.similarity_label.config(text="无匹配", foreground="gray")

        self.matched_text.config(state=tk.DISABLED)


def main():
    root = tk.Tk()
    app = CotcherApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()

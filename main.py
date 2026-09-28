#!/usr/bin/env python3
"""Cotcher main program - the window, the thread-pool bridge, and the entry point.

The code sits in four layers that no longer share a file:

``matcher``   the matching algorithm, free of Qt
``clipboard`` the clipboard polling state machine
``paste``     paste-key injection, one branch per platform
``layout``    the wrapping parameter-row layout

Their public names are re-exported below, so ``from main import TextMatcher``
keeps working for callers written before the split.
"""

import logging
import os
import re
import sys

from PySide6.QtCore import (
    QObject,
    QRunnable,
    QSettings,
    QThreadPool,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QTextCharFormat,
    QTextCursor,
)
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
    QSlider,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from clipboard import ClipboardMonitor
from config import LOGGER_NAME, configure_logging, load_app_config
from layout import FlowLayout
from matcher import (
    MatchOutcome,
    TextMatcher,
    is_ascii_word_char,
    is_word_boundary,
    run_match,
)
from paste import auto_paste
from paths import resolve_asset_path

# Compatibility surface: these four modules were one file, so their public
# names stay importable from here. Listing them in __all__ is what marks the
# two the window does not call itself as deliberate re-exports.
__all__ = [
    "ClipboardMonitor",
    "FlowLayout",
    "MainWindow",
    "MatchOutcome",
    "MatchSignals",
    "MatchTask",
    "TextMatcher",
    "auto_paste",
    "is_ascii_word_char",
    "is_word_boundary",
    "main",
    "run_match",
]

logger = logging.getLogger(f"{LOGGER_NAME}.main")


class MatchSignals(QObject):
    """Signal carrier for MatchTask, which cannot own signals as a QRunnable.

    Deliberately left unparented: a run in flight outlives the window, and
    emitting from a destroyed Qt object is fatal while emitting from a live one
    with no receivers is harmless.
    """

    finished = Signal(object)


class MatchTask(QRunnable):
    """One matching run, executed on the window's thread pool."""

    def __init__(
        self,
        signals: MatchSignals,
        text_a: str,
        text_b: str,
        similarity_threshold: float,
        time_threshold: float,
        chunk_size: int,
        window_width_scale: float,
    ) -> None:
        super().__init__()
        self.signals = signals
        self.text_a = text_a
        self.text_b = text_b
        self.similarity_threshold = similarity_threshold
        self.time_threshold = time_threshold
        self.chunk_size = chunk_size
        self.window_width_scale = window_width_scale

    def run(self) -> None:
        """Compute the match and report back; never touch widgets in here."""
        outcome: object
        try:
            outcome = run_match(
                self.text_a,
                self.text_b,
                self.similarity_threshold,
                self.time_threshold,
                self.chunk_size,
                self.window_width_scale,
            )
        except Exception as error:  # Re-raised on the GUI thread, so log it here
            logger.exception("Match failed")
            outcome = error
        self.signals.finished.emit(outcome)


def _build_spin_group(
    label_text: str,
    spinbox: QSpinBox,
    suffix_text: str = "",
) -> QWidget:
    """Wrap a spin box with a leading label and an optional trailing suffix."""
    group = QWidget()
    group_layout = QHBoxLayout(group)
    group_layout.setContentsMargins(0, 0, 0, 0)
    group_layout.setSpacing(4)
    group_layout.addWidget(QLabel(label_text))
    group_layout.addWidget(spinbox)
    if suffix_text:
        group_layout.addWidget(QLabel(suffix_text))
    return group


class MainWindow(QMainWindow):
    """Main window."""

    def __init__(self) -> None:
        super().__init__()
        self.text_a_content = ""
        self.config = load_app_config()
        matcher_config = self.config["matcher"]
        self.similarity_threshold = matcher_config["similarity_threshold"]
        self.time_threshold = matcher_config["time_threshold"]
        self.chunk_size = matcher_config["chunk_size"]
        self.candidate_window_width_percent = matcher_config[
            "candidate_window_width_percent"
        ]
        self.auto_paste_enabled = self.config["ui"]["auto_paste_enabled"]
        self.always_on_top_enabled = self.config["ui"]["always_on_top"]

        # Initialize persistent settings
        self.settings = QSettings("Cotcher", "TextMatcher")
        stored_directory = self.settings.value("last_directory", "")
        self.last_directory = (
            stored_directory if isinstance(stored_directory, str) else ""
        )
        self.match_debounce_timer = QTimer(self)
        self.match_debounce_timer.setSingleShot(True)
        self.match_debounce_timer.setInterval(self.config["runtime"]["match_debounce"])
        self.match_debounce_timer.timeout.connect(self.delayed_match)

        # One match at a time, off the GUI thread: a long text B used to freeze
        # the window for seconds. A request arriving mid-run replaces the pending
        # one, so a burst of edits costs a single extra pass instead of a backlog.
        self.match_pool = QThreadPool(self)
        self.match_pool.setMaxThreadCount(1)
        self.match_signals = MatchSignals()
        self.match_signals.finished.connect(self.on_match_finished)
        self.match_task: MatchTask | None = None
        self.match_in_flight = False
        self.pending_text_b: str | None = None
        self.shutting_down = False

        self.init_ui()
        self.apply_always_on_top(self.always_on_top_enabled)
        self.setup_clipboard_monitor()

    def init_ui(self) -> None:
        """Initialize the UI - sectioned layout."""
        self.setWindowTitle("Cotcher - Text Matcher")
        window_config = self.config["window"]
        self.setGeometry(
            100,
            100,
            window_config["width"],
            window_config["height"],
        )
        self.setMinimumSize(window_config["min_width"], window_config["min_height"])
        self.move_to_desktop_right()

        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)

        # Top to bottom: file selection, parameters, content, status bar
        self._build_file_section(main_layout)
        self._build_parameter_section(main_layout)
        self._build_content_section(main_layout)
        self._build_status_bar(main_layout)

    def _build_file_section(self, main_layout: QVBoxLayout) -> None:
        """Top section: reference file selection."""
        file_layout = QHBoxLayout()
        file_layout.setSpacing(6)
        self.file_path_label = QLabel("Reference Text: No file selected")
        self.file_path_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        file_layout.addWidget(self.file_path_label, 1)

        self.select_file_btn = QPushButton("Select Reference File")
        self.select_file_btn.clicked.connect(self.select_file)
        file_layout.addWidget(self.select_file_btn)
        main_layout.addLayout(file_layout)

    def _build_parameter_section(self, main_layout: QVBoxLayout) -> None:
        """Parameter section: flow layout so it wraps in narrow windows."""
        params_widget = QWidget()
        params_layout = FlowLayout(params_widget, margin=0, hspacing=8, vspacing=6)

        self.similarity_spinbox = QSpinBox()
        self.similarity_spinbox.setRange(1, 100)
        self.similarity_spinbox.setValue(int(self.similarity_threshold * 100))
        self.similarity_spinbox.valueChanged.connect(self.on_similarity_changed)
        self.similarity_spinbox.setFixedWidth(50)
        params_layout.addWidget(
            _build_spin_group("Similarity:", self.similarity_spinbox, suffix_text="%")
        )

        self.time_spinbox = QSpinBox()
        self.time_spinbox.setRange(1, 60)
        self.time_spinbox.setValue(int(self.time_threshold))
        self.time_spinbox.valueChanged.connect(self.on_time_changed)
        self.time_spinbox.setFixedWidth(50)
        params_layout.addWidget(_build_spin_group("Timeout:", self.time_spinbox))

        self.chunk_size_spinbox = QSpinBox()
        self.chunk_size_spinbox.setRange(50, 2_000)
        self.chunk_size_spinbox.setValue(self.chunk_size)
        self.chunk_size_spinbox.setSingleStep(50)
        self.chunk_size_spinbox.valueChanged.connect(self.on_chunk_size_changed)
        self.chunk_size_spinbox.setFixedWidth(60)
        params_layout.addWidget(_build_spin_group("Chunk:", self.chunk_size_spinbox))

        # Give every parameter control the same height so a row shares one center line
        param_control_height = self.similarity_spinbox.sizeHint().height()

        window_width_widget = QWidget()
        window_width_layout = QHBoxLayout(window_width_widget)
        window_width_layout.setContentsMargins(0, 0, 0, 0)
        window_width_layout.setSpacing(4)
        window_width_layout.addWidget(QLabel("Win%:"))

        self.candidate_window_width_slider = QSlider(Qt.Orientation.Horizontal)
        self.candidate_window_width_slider.setRange(50, 200)
        self.candidate_window_width_slider.setSingleStep(10)
        self.candidate_window_width_slider.setPageStep(10)
        self.candidate_window_width_slider.setValue(self.candidate_window_width_percent)
        self.candidate_window_width_slider.valueChanged.connect(
            self.on_candidate_window_width_changed
        )
        self.candidate_window_width_slider.setFixedWidth(120)
        self.candidate_window_width_slider.setFixedHeight(param_control_height)
        window_width_layout.addWidget(self.candidate_window_width_slider)

        self.candidate_window_width_value_label = QLabel(
            f"{self.candidate_window_width_percent}%"
        )
        self.candidate_window_width_value_label.setFixedWidth(40)
        window_width_layout.addWidget(self.candidate_window_width_value_label)

        params_layout.addWidget(window_width_widget)

        self.always_on_top_checkbox = QCheckBox("Always on top")
        self.always_on_top_checkbox.setChecked(self.always_on_top_enabled)
        self.always_on_top_checkbox.stateChanged.connect(self.on_always_on_top_changed)
        params_layout.addWidget(self.always_on_top_checkbox)
        main_layout.addWidget(params_widget)

    def _build_content_section(self, main_layout: QVBoxLayout) -> None:
        """Middle section: draggable splitter, input on top, result below."""
        content_splitter = QSplitter(Qt.Orientation.Vertical)
        content_splitter.setChildrenCollapsible(False)

        content_splitter.addWidget(self._build_input_pane())
        content_splitter.addWidget(self._build_result_pane())

        content_splitter.setStretchFactor(0, 1)
        content_splitter.setStretchFactor(1, 1)
        main_layout.addWidget(content_splitter, 1)

    def _build_input_pane(self) -> QWidget:
        """Upper half of the splitter: the text B input."""
        input_widget = QWidget()
        input_layout = QVBoxLayout(input_widget)
        input_layout.setContentsMargins(0, 0, 0, 0)
        input_layout.setSpacing(6)

        text_b_header_layout = QHBoxLayout()
        text_b_label = QLabel("Input Text:")
        self.text_b_length_label = QLabel("Length: 0")
        text_b_header_layout.addWidget(text_b_label)
        text_b_header_layout.addStretch()
        text_b_header_layout.addWidget(self.text_b_length_label)
        input_layout.addLayout(text_b_header_layout)

        self.text_b_edit = QTextEdit()
        self.text_b_edit.setPlaceholderText("Type or paste text to match...")
        self.text_b_edit.textChanged.connect(self.on_text_b_changed)
        self.text_b_edit.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        input_layout.addWidget(self.text_b_edit, 1)

        input_action_layout = QHBoxLayout()
        input_action_layout.addStretch()
        self.match_button = QPushButton("Match Now")
        self.match_button.clicked.connect(self.manual_match)
        input_action_layout.addWidget(self.match_button)
        input_layout.addLayout(input_action_layout)
        return input_widget

    def _build_result_pane(self) -> QWidget:
        """Lower half of the splitter: the result display."""
        result_widget = QWidget()
        result_layout = QVBoxLayout(result_widget)
        result_layout.setContentsMargins(0, 0, 0, 0)
        result_layout.setSpacing(6)

        result_header_layout = QHBoxLayout()
        result_header_layout.addWidget(QLabel("Match Result:"))
        result_header_layout.addStretch()
        self.auto_paste_checkbox = QCheckBox("Auto paste")
        self.auto_paste_checkbox.setChecked(self.auto_paste_enabled)
        self.auto_paste_checkbox.stateChanged.connect(self.on_auto_paste_changed)
        result_header_layout.addWidget(self.auto_paste_checkbox)
        self.copy_button = QPushButton("Copy Result")
        self.copy_button.clicked.connect(self.manual_copy_text_c)
        result_header_layout.addWidget(self.copy_button)
        result_layout.addLayout(result_header_layout)

        self.result_text_edit = QTextEdit()
        self.result_text_edit.setReadOnly(True)
        self.result_text_edit.setPlaceholderText("Matched text will appear here...")
        self.result_text_edit.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        result_layout.addWidget(self.result_text_edit, 1)
        return result_widget

    def _build_status_bar(self, main_layout: QVBoxLayout) -> None:
        """Bottom status bar."""
        status_bar_layout = QHBoxLayout()
        status_bar_layout.setContentsMargins(0, 0, 0, 0)
        status_bar_layout.setSpacing(8)

        self.status_label = QLabel("Status: Waiting for input...")
        self.status_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        status_bar_layout.addWidget(self.status_label, 1)

        self.clipboard_state_label = QLabel()
        self.clipboard_state_label.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred
        )
        status_bar_layout.addWidget(self.clipboard_state_label, 0)

        main_layout.addLayout(status_bar_layout)

    def move_to_desktop_right(self) -> None:
        """Place the initial window position on the right side of the desktop."""
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return

        available_rect = screen.availableGeometry()
        right_margin = self.config["window"]["right_margin"]
        x = available_rect.right() - self.width() - right_margin
        y = available_rect.top() + max(
            0,
            (available_rect.height() - self.height()) // 2,
        )
        self.move(max(available_rect.left(), x), y)

    def update_clipboard_state_label(self) -> None:
        """Update the clipboard monitor status indicator."""
        if not hasattr(self, "clipboard_state_label"):
            return

        if (
            hasattr(self, "clipboard_monitor")
            and self.clipboard_monitor.timer.isActive()
        ):
            self.clipboard_state_label.setText("● Auto-monitoring clipboard")
            self.clipboard_state_label.setStyleSheet(
                "color: #15803d; font-weight: 600;"
            )
            return

        self.clipboard_state_label.setText("● Clipboard monitor stopped")
        self.clipboard_state_label.setStyleSheet("color: #6b7280; font-weight: 600;")

    def setup_clipboard_monitor(self) -> None:
        """Set up clipboard monitoring (syncs external copies into text B)."""
        self.clipboard_monitor = ClipboardMonitor(
            self.config["runtime"]["clipboard_poll_interval"], parent=self
        )
        self.clipboard_monitor.text_detected.connect(self.on_clipboard_text)
        self.clipboard_monitor.start()
        self.update_clipboard_state_label()

    def copy_text_c_to_clipboard(self, text_c: str) -> None:
        """Copy the result text and suppress the self-copy echo from re-detection."""
        if not text_c:
            return

        if hasattr(self, "clipboard_monitor"):
            self.clipboard_monitor.set_clipboard_text(
                text_c,
                suppress_next_detect=True,
            )
            return

        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(text_c)

    def select_file(self) -> None:
        """Select a text file."""
        # Default to the last used directory, falling back to the application directory
        default_dir = (
            self.last_directory
            if self.last_directory
            else QApplication.applicationDirPath()
        )

        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Select Text File",
            default_dir,
            "Text Files (*.txt);;Markdown Files (*.md)",
        )
        if file_path:
            # Remember the file's directory
            file_dir = os.path.dirname(file_path)
            self.last_directory = file_dir
            self.settings.setValue("last_directory", file_dir)

            self.load_file(file_path)

    def load_file(self, file_path: str) -> bool:
        """Load the text file at the given path."""
        try:
            with open(file_path, encoding="utf-8") as f:
                file_content = f.read()
            self.text_a_content = file_content
            # Show the file name rather than the full path
            file_name = (
                file_path.split("/")[-1]
                if "/" in file_path
                else file_path.split("\\")[-1]
            )
            self.file_path_label.setText(f"Reference Text: {file_name}")
            self.status_label.setText("Status: File loaded successfully")
            return True
        except (OSError, UnicodeDecodeError) as e:
            QMessageBox.critical(self, "Error", f"Failed to read file: {e!s}")
            self.status_label.setText("Status: File load failed")
            return False

    def on_text_b_changed(self) -> None:
        """Handle a change to text B."""
        self.update_text_b_length()
        # Debounce matching so a burst of edits does not queue up singleShot callbacks
        self.match_debounce_timer.start()

    def update_text_b_length(self) -> None:
        """Update the text B length display."""
        text_b = self.text_b_edit.toPlainText()
        self.text_b_length_label.setText(f"Length: {len(text_b)}")

    def on_similarity_changed(self, value: int) -> None:
        """The similarity threshold changed."""
        self.similarity_threshold = value / 100.0

    def on_time_changed(self, value: int) -> None:
        """The timeout threshold changed."""
        self.time_threshold = value

    def on_chunk_size_changed(self, value: int) -> None:
        self.chunk_size = value

    def on_candidate_window_width_changed(self, value: int) -> None:
        self.candidate_window_width_percent = value
        if hasattr(self, "candidate_window_width_value_label"):
            self.candidate_window_width_value_label.setText(f"{value}%")

    def apply_always_on_top(self, enabled: bool) -> None:
        """Apply the always-on-top window flag."""
        flags = self.windowFlags()
        if enabled:
            self.setWindowFlags(flags | Qt.WindowType.WindowStaysOnTopHint)
        else:
            self.setWindowFlags(flags & ~Qt.WindowType.WindowStaysOnTopHint)

    def on_always_on_top_changed(self, state: int) -> None:
        """The always-on-top state changed."""
        self.always_on_top_enabled = state == Qt.CheckState.Checked.value
        self.apply_always_on_top(self.always_on_top_enabled)
        self.show()  # Re-show the window to apply the change

    def on_auto_paste_changed(self, state: int) -> None:
        """The auto-paste toggle changed."""
        self.auto_paste_enabled = state == Qt.CheckState.Checked.value

    def on_clipboard_text(self, text: str) -> None:
        """Clipboard text detected."""
        self.text_b_edit.setPlainText(text)

    def delayed_match(self) -> None:
        """Debounced match."""
        text_b = self.text_b_edit.toPlainText().strip()
        if text_b and self.text_a_content:
            self.perform_match(text_b)

    def manual_match(self) -> None:
        """Manually triggered match."""
        text_b = self.text_b_edit.toPlainText().strip()
        if not text_b:
            QMessageBox.warning(self, "Warning", "Please enter text to match first!")
            return

        if not self.text_a_content:
            QMessageBox.warning(
                self, "Warning", "Please select a reference text file first!"
            )
            return

        self.perform_match(text_b)

    def perform_match(self, text_b: str) -> None:
        """Request a match, keeping only the newest request while one is running."""
        if self.match_in_flight:
            self.pending_text_b = text_b
            return
        self.start_match(text_b)

    def start_match(self, text_b: str) -> None:
        """Hand one match to the thread pool so the window stays responsive."""
        self.match_in_flight = True
        self.status_label.setText("Status: Matching...")
        task = MatchTask(
            self.match_signals,
            self.text_a_content,
            text_b,
            self.similarity_threshold,
            self.time_threshold,
            self.chunk_size,
            self.candidate_window_width_percent / 100.0,
        )
        # Keep the task referenced until the pool is done with it
        self.match_task = task
        self.match_pool.start(task)

    def on_match_finished(self, outcome: object) -> None:
        """Render a finished match; stale results are dropped for the newer one."""
        self.match_in_flight = False
        if self.shutting_down:
            return

        pending = self.pending_text_b
        self.pending_text_b = None
        if pending is not None:
            # A newer text B arrived while this one ran; it supersedes the result
            self.start_match(pending)
            return

        if not isinstance(outcome, MatchOutcome):
            QMessageBox.critical(self, "错误", f"匹配过程中出现错误:\n{outcome!s}")
            self.status_label.setText("Status: Match failed")
            return

        self.apply_match_outcome(outcome)

    def apply_match_outcome(self, outcome: MatchOutcome) -> None:
        """Show a match result and drive auto-copy / auto-paste on the GUI thread."""
        try:
            best_match = outcome.match
            similarity = outcome.similarity
            search_time = outcome.elapsed

            if similarity >= self.similarity_threshold:
                # Show the result
                self.result_text_edit.setPlainText(best_match)
                self.status_label.setText(
                    "Status: Match successful! "
                    f"Similarity: {similarity:.3f}, Time: {search_time:.3f}s"
                )

                # Highlight the shared parts
                self.highlight_common_parts(outcome.text_b, best_match)

                # Auto-copy when text C is non-empty (suppress the echo as next text B)
                if best_match:
                    self.copy_text_c_to_clipboard(best_match)
                    if self.auto_paste_enabled:
                        pasted = auto_paste()
                        if pasted:
                            self.status_label.setText(
                                "Status: Match successful! Auto-copied and "
                                f"auto-pasted. Similarity: {similarity:.3f}, "
                                f"Time: {search_time:.3f}s"
                            )
                        else:
                            self.status_label.setText(
                                "Status: Match successful! Auto-copied; "
                                "auto-paste failed/unsupported. "
                                f"Similarity: {similarity:.3f}, "
                                f"Time: {search_time:.3f}s"
                            )
                    else:
                        self.status_label.setText(
                            "Status: Match successful! Auto-copied to clipboard. "
                            f"Similarity: {similarity:.3f}, Time: {search_time:.3f}s"
                        )

            else:
                self.result_text_edit.setPlainText(
                    "No sufficiently similar match found"
                )
                self.status_label.setText(
                    "Status: No match found. "
                    f"Best similarity: {similarity:.3f}, "
                    f"Time: {search_time:.3f}s"
                )

            if outcome.window_report:
                self.status_label.setText(
                    f"{self.status_label.text()} | {outcome.window_report}"
                )

        except Exception as e:  # GUI boundary guard keeps the UI alive
            logger.exception("Failed to render the match result")
            QMessageBox.critical(self, "错误", f"匹配过程中出现错误:\n{e!s}")
            self.status_label.setText("Status: Match failed")

    def highlight_common_parts(self, text_b: str, text_c: str) -> None:
        """Highlight every word text C and text B have in common, contiguous or not."""
        # Clear the previous highlight
        cursor = self.result_text_edit.textCursor()
        cursor.select(QTextCursor.SelectionType.Document)
        normal_format = QTextCharFormat()
        cursor.setCharFormat(normal_format)

        # Set up the red highlight format
        format_red = QTextCharFormat()
        format_red.setForeground(QColor("red"))
        format_red.setFontWeight(QFont.Weight.Bold)

        # English mode: ASCII words only (contractions such as don't are supported)
        b_words = re.findall(r"[A-Za-z]+(?:'[A-Za-z]+)?", text_b)

        # Deduplicate and drop tokens that are too short
        b_words = sorted({word for word in b_words if len(word) > 1})

        # Look up every matching word in text C
        text_c_lower = text_c.lower()

        # Highlight every matching word
        for word in b_words:
            word_lower = word.lower()
            start_pos = 0
            while True:
                start_pos = text_c_lower.find(word_lower, start_pos)
                if start_pos == -1:
                    break

                # Check for whole-word boundaries
                if is_word_boundary(text_c, start_pos, start_pos + len(word)):
                    # Highlight this word
                    cursor.setPosition(start_pos)
                    cursor.movePosition(
                        QTextCursor.MoveOperation.Right,
                        QTextCursor.MoveMode.KeepAnchor,
                        len(word),
                    )
                    cursor.setCharFormat(format_red)

                # Keep looking for the next match
                start_pos += 1

    def manual_copy_text_c(self) -> None:
        """Copy text C to the clipboard manually."""
        text_c = self.result_text_edit.toPlainText()
        if text_c:
            self.copy_text_c_to_clipboard(text_c)
            self.status_label.setText("Status: Copied to clipboard")
        else:
            QMessageBox.warning(self, "Warning", "There is no content to copy!")

    def closeEvent(self, event: QCloseEvent) -> None:
        """Close event."""
        # Stop the clipboard monitor
        if hasattr(self, "clipboard_monitor"):
            self.clipboard_monitor.stop()

        # Detach the result slot and drain the pool before the widgets go away.
        # A run in flight blocks here, but only for as long as its own timeout,
        # which is what the frozen window used to cost anyway.
        self.shutting_down = True
        self.match_signals.finished.disconnect()
        self.match_pool.clear()
        self.match_pool.waitForDone()
        event.accept()


def main() -> None:
    """Entry point."""
    configure_logging()
    app = QApplication(sys.argv)

    # Set the application style
    app.setStyle("Fusion")

    icon_path = resolve_asset_path(os.path.join("assets", "icon.svg"))
    if os.path.exists(icon_path):
        app_icon = QIcon(icon_path)
        if not app_icon.isNull():
            app.setWindowIcon(app_icon)

    # Create and show the main window
    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()

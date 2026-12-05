#!/usr/bin/env python3
"""Cotcher main program - the window, the thread-pool bridge, and the entry point.

The code sits in five layers that no longer share a file, each imported by name
below:

``matcher``    the matching algorithm, free of Qt
``controller`` the policy between a finished match and the window, free of Qt
``clipboard``  the clipboard polling state machine
``paste``      paste-key injection, one branch per platform
``layout``     the wrapping parameter-row layout
"""

import logging
import os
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
from config import LOGGER_NAME, PARAM_RANGES, configure_logging, load_app_config
from controller import MatchController
from layout import FlowLayout
from matcher import (
    MatchOutcome,
    extract_highlight_tokens,
    is_word_boundary,
    normalize_apostrophes,
    run_match,
)
from paste import auto_paste
from paths import read_text_file, resolve_asset_path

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


def _h_layout(*items: QWidget | None) -> QHBoxLayout:
    """Build a horizontal row; None inserts a stretch at that position."""
    layout = QHBoxLayout()
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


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
        # Policy lives in the controller: which of the status lines to show, when
        # to highlight, when to copy and when to paste. It holds no state, so the
        # two actions it needs are handed over per run.
        self.match_controller = MatchController()
        self.init_ui()
        self.apply_always_on_top(self.always_on_top_enabled)
        self.setup_clipboard_monitor()

    def init_ui(self) -> None:
        """Initialize the UI - sectioned layout."""
        self.setWindowTitle("Cotcher - Text Matcher")
        window_config = self.config["window"]
        self.setGeometry(100, 100, window_config["width"], window_config["height"])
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
        spin_specs = {
            "similarity": ("Similarity:", "similarity_threshold", 100, 50, "%", 1),
            "time": ("Timeout:", "time_threshold", 1, 50, "", 0),
            "chunk_size": ("Chunk:", "chunk_size", 1, 60, "", 50),
        }

        def add_spin(key: str, value: int, slot: object) -> QSpinBox:
            label, range_key, scale, width, suffix, step = spin_specs[key]
            lo, hi = PARAM_RANGES[range_key]
            spin = QSpinBox()
            spin.setRange(int(lo * scale), int(hi * scale))
            spin.setValue(value)
            if step:
                spin.setSingleStep(step)
            spin.valueChanged.connect(slot)
            spin.setFixedWidth(width)
            setattr(self, f"{key}_spinbox", spin)
            params_layout.addWidget(_build_spin_group(label, spin, suffix_text=suffix))
            return spin

        similar = add_spin(
            "similarity",
            round(self.similarity_threshold * 100),
            self.on_similarity_changed,
        )
        add_spin("time", round(self.time_threshold), self.on_time_changed)
        add_spin("chunk_size", self.chunk_size, self.on_chunk_size_changed)
        # Give every parameter control the same height so a row shares one center line
        param_control_height = similar.sizeHint().height()
        window_width_widget = QWidget()
        window_width_layout = QHBoxLayout(window_width_widget)
        window_width_layout.setContentsMargins(0, 0, 0, 0)
        window_width_layout.setSpacing(4)
        window_width_layout.addWidget(QLabel("Win%:"))
        win_lo, win_hi = PARAM_RANGES["candidate_window_width_percent"]
        self.candidate_window_width_slider = QSlider(Qt.Orientation.Horizontal)
        self.candidate_window_width_slider.setRange(int(win_lo), int(win_hi))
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
        text_b_label = QLabel("Input Text:")
        self.text_b_length_label = QLabel("Length: 0")
        input_layout.addLayout(_h_layout(text_b_label, None, self.text_b_length_label))
        self.text_b_edit = QTextEdit()
        self.text_b_edit.setPlaceholderText("Type or paste text to match...")
        self.text_b_edit.textChanged.connect(self.on_text_b_changed)
        self.text_b_edit.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        input_layout.addWidget(self.text_b_edit, 1)
        self.match_button = QPushButton("Match Now")
        self.match_button.clicked.connect(self.manual_match)
        input_layout.addLayout(_h_layout(None, self.match_button))
        return input_widget

    def _build_result_pane(self) -> QWidget:
        """Lower half of the splitter: the result display."""
        result_widget = QWidget()
        result_layout = QVBoxLayout(result_widget)
        result_layout.setContentsMargins(0, 0, 0, 0)
        result_layout.setSpacing(6)
        result_header_layout = _h_layout(QLabel("Match Result:"), None)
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
        default_dir = self.last_directory or QApplication.applicationDirPath()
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
            file_content = read_text_file(file_path)
            self.text_a_content = file_content
            # Show the file name rather than the full path
            file_name = os.path.basename(file_path)
            self.file_path_label.setText(f"Reference Text: {file_name}")
            self.status_label.setText("Status: File loaded successfully")
            return True
        except OSError as e:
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

    def _schedule_rematch(self) -> None:
        """Re-run the current text B after a parameter change.

        Without this the result pane keeps showing a verdict reached under the
        old threshold or chunk size until the user edits the text again.
        """
        if not self.text_a_content:
            return
        if not hasattr(self, "text_b_edit"):
            return
        if not self.text_b_edit.toPlainText().strip():
            return
        self.match_debounce_timer.start()

    def on_similarity_changed(self, value: int) -> None:
        """The similarity threshold changed."""
        self.similarity_threshold = value / 100.0
        self._schedule_rematch()

    def on_time_changed(self, value: int) -> None:
        """The timeout threshold changed."""
        self.time_threshold = value
        self._schedule_rematch()

    def on_chunk_size_changed(self, value: int) -> None:
        """The chunk size changed."""
        self.chunk_size = value
        self._schedule_rematch()

    def on_candidate_window_width_changed(self, value: int) -> None:
        """The candidate window width changed."""
        self.candidate_window_width_percent = value
        if hasattr(self, "candidate_window_width_value_label"):
            self.candidate_window_width_value_label.setText(f"{value}%")
        self._schedule_rematch()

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
        if self.shutting_down:
            return
        if self.match_in_flight:
            self.pending_text_b = text_b
            return
        self.start_match(text_b)

    def start_match(self, text_b: str) -> None:
        """Hand one match to the thread pool so the window stays responsive."""
        if self.shutting_down:
            return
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
            QMessageBox.critical(self, "Error", f"Matching failed:\n{outcome!s}")
            self.status_label.setText("Status: Match failed")
            return
        self.apply_match_outcome(outcome)

    def apply_match_outcome(self, outcome: MatchOutcome) -> None:
        """Render what the controller decided; the controller drove the effects."""
        try:
            # auto_paste sends the shortcut to whichever window is active now. If
            # Cotcher itself is active - the user typed in the input pane or clicked
            # Match Now - the paste would land in our own read-only result pane, so
            # only the clipboard-monitor path (focus stays in the external app) may
            # paste.
            paste_requested = self.auto_paste_enabled and not self.isActiveWindow()
            presentation = self.match_controller.present(
                outcome,
                self.similarity_threshold,
                paste_requested,
                copy_text=self.copy_text_c_to_clipboard,
                paste=auto_paste,
            )
            self.result_text_edit.setPlainText(presentation.result_text)
            if presentation.matched:
                self.highlight_common_parts(outcome.text_b, outcome.match)
            self.status_label.setText(presentation.status_text)
        except Exception as error:  # GUI boundary guard keeps the UI alive
            logger.exception("Failed to render the match result")
            QMessageBox.critical(self, "Error", f"Matching failed:\n{error!s}")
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
        # English mode: ASCII words only (contractions such as don't are supported).
        # The token definition lives in matcher, not here, so the highlighter and
        # the algorithm can never drift apart on what counts as a word.
        b_words = extract_highlight_tokens(text_b)
        # Look up every matching word in text C. Fold curly apostrophes onto
        # the ASCII one so "don’t" in the document matches "don't" in text B;
        # the fold is one character for one, so the offsets stay valid.
        text_c_lower = normalize_apostrophes(text_c).lower()
        # Highlight every matching word
        for word in b_words:
            word_lower = word.lower()
            start_pos = 0
            while (start_pos := text_c_lower.find(word_lower, start_pos)) != -1:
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
        # Stop the debounce timer first: a callback queued by the last keystroke
        # would otherwise fire after shutting_down is set and hand a task to a
        # pool that is already being drained.
        self.match_debounce_timer.stop()
        # Stop the clipboard monitor and refresh the status label so the
        # grey "stopped" branch actually reflects what just happened, even
        # if the window is only moments from tearing down.
        if hasattr(self, "clipboard_monitor"):
            self.clipboard_monitor.stop()
            self.update_clipboard_state_label()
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
    # Prefer a raster icon: a frozen build may not carry Qt's SVG image plugin,
    # and a null QIcon would leave the window iconless with no visible error.
    for icon_name in ("icon.ico", "icon.icns", "icon.svg"):
        icon_path = resolve_asset_path(os.path.join("assets", icon_name))
        if not os.path.exists(icon_path):
            continue
        app_icon = QIcon(icon_path)
        if not app_icon.isNull():
            app.setWindowIcon(app_icon)
            break
    # Create and show the main window
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

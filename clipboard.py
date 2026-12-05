"""Clipboard monitor: poll the system clipboard and report newly copied text.

The QTimer runs on the main thread on purpose: reading the clipboard from
another thread is not safe, and the poll cost is a string compare.
"""

import logging
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from config import LOGGER_NAME

logger = logging.getLogger(f"{LOGGER_NAME}.clipboard")


class ClipboardMonitor(QObject):
    """Clipboard monitor (polled on the main thread to avoid cross-thread GUI)."""

    text_detected = Signal(str)

    def __init__(
        self,
        monitor_interval: float = 500,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.last_text = ""
        self.monitor_interval = max(
            50, int(monitor_interval)
        )  # Polling interval (milliseconds)
        self.suppressed_text = ""
        self.suppressed_until = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(self.monitor_interval)
        self.timer.timeout.connect(self.poll_clipboard)

    def start(self) -> None:
        """Start monitoring."""
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            self.last_text = clipboard.text()
        self.timer.start()

    def poll_clipboard(self) -> None:
        """Poll for clipboard text changes (picks up every external copy)."""
        try:
            clipboard = QApplication.clipboard()
            if clipboard is None:
                return

            text = clipboard.text()
            if text == self.last_text:
                return

            self.last_text = text
            if not text:
                return

            if self._is_suppressed_text(text):
                return

            self.text_detected.emit(text)
        except Exception:  # A failed poll must not break the loop
            logger.exception("Clipboard monitor poll failed")

    def _is_suppressed_text(self, text: str) -> bool:
        """Ignore the first clipboard change after this program wrote text C.

        The entry is consumed by the first changed text, whether that is our own
        echo or a genuine external copy. Leaving it armed when a different text
        arrives used to swallow a later copy of the same text: the program had
        already moved on, but the stale entry still called it "our echo".
        """
        if not self.suppressed_text:
            return False

        now = time.monotonic()
        expired = now > self.suppressed_until
        armed_text = self.suppressed_text
        # Single use, whatever the text: the clipboard has changed once.
        self.suppressed_text = ""
        self.suppressed_until = 0.0
        return not expired and text == armed_text

    def set_clipboard_text(self, text: str, suppress_next_detect: bool = True) -> bool:
        """Write text to the clipboard and suppress the next self-induced detection."""
        if not text:
            return False

        clipboard = QApplication.clipboard()
        if clipboard is None:
            return False

        if suppress_next_detect:
            window_seconds = max(1.0, self.monitor_interval / 1_000.0 + 0.2)
            self.suppressed_text = text
            self.suppressed_until = time.monotonic() + window_seconds
            clipboard.setText(text)
            # Deliberately leave last_text at its old value: the next poll must
            # see a change, so it consumes the armed entry. Updating it here
            # would skip that poll and leave the entry armed past its purpose.
            return True

        clipboard.setText(text)
        self.last_text = text
        return True

    def stop(self) -> None:
        """Stop monitoring."""
        self.timer.stop()
        self.suppressed_text = ""
        self.suppressed_until = 0.0

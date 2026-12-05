"""Regression net for ClipboardMonitor's self-copy suppression.

The monitor writes match results back to the clipboard, so the suppression
window has to swallow exactly one follow-up detection of that same text -
otherwise the program feeds its own output back in as the next text B. Only the
state machine is exercised here; the Qt clipboard is never touched, and no
QApplication is needed.
"""

import time
import unittest

from clipboard import ClipboardMonitor


class SuppressionStateTests(unittest.TestCase):
    """_is_suppressed_text() must consume a pending entry exactly once."""

    def setUp(self):
        self.monitor = ClipboardMonitor(500)

    def arm(self, text: str, window_seconds: float = 5.0) -> None:
        """Arm an entry the way set_clipboard_text() does."""
        self.monitor.suppressed_text = text
        self.monitor.suppressed_until = time.monotonic() + window_seconds

    def test_matching_text_is_suppressed_once_then_released(self):
        self.arm("matched result")
        self.assertTrue(self.monitor._is_suppressed_text("matched result"))
        # Single use: the next poll of the same text is a genuine detection.
        self.assertFalse(self.monitor._is_suppressed_text("matched result"))
        self.assertEqual(self.monitor.suppressed_text, "")
        self.assertEqual(self.monitor.suppressed_until, 0.0)

    def test_expired_window_clears_the_entry(self):
        self.arm("matched result", window_seconds=-1.0)
        self.assertFalse(self.monitor._is_suppressed_text("matched result"))
        self.assertEqual(self.monitor.suppressed_text, "")
        self.assertEqual(self.monitor.suppressed_until, 0.0)

    def test_different_text_releases_the_entry(self):
        """The first changed text consumes the entry, matching text or not.

        Keeping the entry armed after a different text arrived used to swallow
        the user's next copy of the same text: the program had already written
        and moved on, but the stale entry still treated that copy as its echo.
        """
        self.arm("matched result")
        self.assertFalse(self.monitor._is_suppressed_text("something else"))
        self.assertEqual(self.monitor.suppressed_text, "")
        self.assertEqual(self.monitor.suppressed_until, 0.0)
        # A genuine copy of the same text is now detected, not suppressed.
        self.assertFalse(self.monitor._is_suppressed_text("matched result"))


class MonitorIntervalTests(unittest.TestCase):
    """The polling interval is clamped so the timer can never spin."""

    def test_interval_has_a_lower_bound(self):
        self.assertEqual(ClipboardMonitor(10).monitor_interval, 50)

    def test_interval_is_converted_to_an_integer(self):
        self.assertEqual(ClipboardMonitor(750.9).monitor_interval, 750)


if __name__ == "__main__":
    unittest.main()

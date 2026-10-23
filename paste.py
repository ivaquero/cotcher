"""Paste-key injection: send Ctrl+V (Cmd+V on macOS) to the active window.

Deliberately free of Qt and of the window: it takes no arguments and returns a
plain bool, so each platform branch can be exercised on its own.
"""

import logging
import subprocess
import sys

from config import LOGGER_NAME

logger = logging.getLogger(f"{LOGGER_NAME}.paste")


def auto_paste() -> bool:
    """Send the paste shortcut to the currently active window."""
    try:
        if sys.platform == "darwin":
            result = subprocess.run(
                [
                    "/usr/bin/osascript",
                    "-e",
                    (
                        'tell application "System Events" to keystroke "v" '
                        "using command down"
                    ),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            return result.returncode == 0

        if sys.platform.startswith("win"):
            # Skip PowerShell and post Win32 key events directly.
            import ctypes

            vk_control = 0x11
            vk_v = 0x56
            keyeventf_keyup = 0x0002
            user32 = ctypes.windll.user32
            user32.keybd_event(vk_control, 0, 0, 0)
            user32.keybd_event(vk_v, 0, 0, 0)
            user32.keybd_event(vk_v, 0, keyeventf_keyup, 0)
            user32.keybd_event(vk_control, 0, keyeventf_keyup, 0)
            return True
    except Exception:  # Injection is best-effort, the caller only needs a bool
        logger.exception("Auto paste failed")
        return False

    return False

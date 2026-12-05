"""Filesystem helpers shared by the entry point and the configuration layer."""

import locale
import os
import sys
from pathlib import Path

# utf-8-sig first (it also drops a BOM), then GB18030 for the files a Chinese
# Windows editor still produces. The locale encoding and a lossy UTF-8 pass are
# the final fallbacks, so a file with a few bad bytes still opens.
TEXT_ENCODINGS = ("utf-8-sig", "gb18030")


def resolve_asset_path(relative_path: str) -> str:
    """Resolve an asset path for both source runs and PyInstaller onefile mode."""
    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, relative_path)


def read_text_file(file_path: str) -> str:
    """Read a text file, tolerating UTF-8/GBK/UTF-16 and a stray BOM.

    Windows editors still emit GB18030, and an unreadable reference file used to
    leave the app with no text A at all. The final lossy pass guarantees the file
    opens even when a few bytes are undecodable.
    """
    data = Path(file_path).read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for encoding in (*TEXT_ENCODINGS, locale.getpreferredencoding(False)):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError, LookupError:
            continue
    return data.decode("utf-8", errors="replace")

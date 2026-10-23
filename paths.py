"""Filesystem helpers shared by the entry point and the configuration layer."""

import os
import sys


def resolve_asset_path(relative_path: str) -> str:
    """Resolve an asset path for both source runs and PyInstaller onefile mode."""
    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, relative_path)

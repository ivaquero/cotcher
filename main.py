#!/usr/bin/env python3
"""Cotcher main program - text matching tool."""

import heapq
import os
import re
import subprocess
import sys
import time
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict, cast

from PySide6.QtCore import (
    QObject,
    QPoint,
    QRect,
    QSettings,
    QSize,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtGui import (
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
    QLayout,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStyle,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from rapidfuzz import fuzz

APP_CONFIG_FILENAME = "config.toml"


class MatcherConfig(TypedDict):
    """Default values for the search parameters."""

    similarity_threshold: float
    time_threshold: float
    chunk_size: int
    candidate_window_width_percent: int


class UiConfig(TypedDict):
    """Startup state of the UI controls."""

    auto_paste_enabled: bool
    always_on_top: bool


class WindowConfig(TypedDict):
    """Default window geometry, in pixels."""

    width: int
    height: int
    min_width: int
    min_height: int
    right_margin: int


class RuntimeConfig(TypedDict):
    """Runtime timer periods, in milliseconds."""

    clipboard_poll_interval: int
    match_debounce: int


class AppConfig(TypedDict):
    """Full structure of config.toml."""

    matcher: MatcherConfig
    ui: UiConfig
    window: WindowConfig
    runtime: RuntimeConfig


DEFAULT_APP_CONFIG: AppConfig = {
    "matcher": {
        "similarity_threshold": 0.8,
        "time_threshold": 20.0,
        "chunk_size": 200,
        "candidate_window_width_percent": 100,
    },
    "ui": {
        "auto_paste_enabled": False,
        "always_on_top": True,
    },
    "window": {
        "width": 500,
        "height": 750,
        "min_width": 380,
        "min_height": 550,
        "right_margin": 24,
    },
    "runtime": {
        "clipboard_poll_interval": 500,
        "match_debounce": 500,
    },
}


def _config_table(source: Mapping[str, object], key: str) -> Mapping[str, object]:
    """Return one TOML sub-table; treat a missing or mistyped one as empty."""
    value = source.get(key)
    if isinstance(value, dict):
        return value
    if value is not None:
        print(f"Config section [{key}] is not a table: {value!r}")
    return {}


def _read_number(
    source: Mapping[str, object],
    key: str,
    default: float,
    low: float,
    high: float,
) -> int | float:
    """Read a number and clamp it to the range; fall back on a type mismatch."""
    value = source.get(key, default)
    # bool subclasses int, so it must be excluded first, or true / false become 1 / 0
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        print(f"Config value {key} has unexpected type: {value!r}, using {default!r}")
        return default

    clamped = min(high, max(low, value))
    if clamped != value:
        print(
            f"Config value {key} = {value!r} out of [{low}, {high}], "
            f"clamped to {clamped!r}"
        )
    return clamped


def _read_float(
    source: Mapping[str, object], key: str, default: float, low: float, high: float
) -> float:
    """Read a float value."""
    return float(_read_number(source, key, default, low, high))


def _read_int(
    source: Mapping[str, object], key: str, default: int, low: int, high: int
) -> int:
    """Read an integer value."""
    return int(_read_number(source, key, default, low, high))


def _read_bool(source: Mapping[str, object], key: str, default: bool) -> bool:
    """Read a boolean; fall back on a type mismatch."""
    value = source.get(key, default)
    if isinstance(value, bool):
        return value
    print(f"Config value {key} has unexpected type: {value!r}, using {default!r}")
    return default


def config_file_path() -> Path:
    """Locate config.toml: the copy beside the executable, else the bundled one."""
    if getattr(sys, "frozen", False):
        beside_executable = Path(sys.executable).parent / APP_CONFIG_FILENAME
        if beside_executable.is_file():
            return beside_executable
    return Path(resolve_asset_path(APP_CONFIG_FILENAME))


def load_app_config() -> AppConfig:
    """Read config.toml, clamping each key; fall back to the built-in defaults."""
    path = config_file_path()
    source: Mapping[str, object] = {}
    if path.is_file():
        try:
            source = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            print(f"Failed to read config file {path}: {error!s}")
    else:
        print(f"Config file not found at {path}, using built-in defaults")

    defaults = DEFAULT_APP_CONFIG
    matcher_source = _config_table(source, "matcher")
    ui_source = _config_table(source, "ui")
    window_source = _config_table(source, "window")
    runtime_source = _config_table(source, "runtime")

    width = _read_int(window_source, "width", defaults["window"]["width"], 200, 10_000)
    height = _read_int(
        window_source, "height", defaults["window"]["height"], 200, 10_000
    )
    min_width = min(
        width,
        _read_int(
            window_source, "min_width", defaults["window"]["min_width"], 100, 10_000
        ),
    )
    min_height = min(
        height,
        _read_int(
            window_source, "min_height", defaults["window"]["min_height"], 100, 10_000
        ),
    )

    return AppConfig(
        matcher=MatcherConfig(
            similarity_threshold=_read_float(
                matcher_source,
                "similarity_threshold",
                defaults["matcher"]["similarity_threshold"],
                0.01,
                1.0,
            ),
            time_threshold=_read_float(
                matcher_source,
                "time_threshold",
                defaults["matcher"]["time_threshold"],
                1.0,
                60.0,
            ),
            chunk_size=_read_int(
                matcher_source,
                "chunk_size",
                defaults["matcher"]["chunk_size"],
                50,
                2_000,
            ),
            candidate_window_width_percent=_read_int(
                matcher_source,
                "candidate_window_width_percent",
                defaults["matcher"]["candidate_window_width_percent"],
                50,
                200,
            ),
        ),
        ui=UiConfig(
            auto_paste_enabled=_read_bool(
                ui_source, "auto_paste_enabled", defaults["ui"]["auto_paste_enabled"]
            ),
            always_on_top=_read_bool(
                ui_source, "always_on_top", defaults["ui"]["always_on_top"]
            ),
        ),
        window=WindowConfig(
            width=width,
            height=height,
            min_width=min_width,
            min_height=min_height,
            right_margin=_read_int(
                window_source,
                "right_margin",
                defaults["window"]["right_margin"],
                0,
                500,
            ),
        ),
        runtime=RuntimeConfig(
            clipboard_poll_interval=_read_int(
                runtime_source,
                "clipboard_poll_interval",
                defaults["runtime"]["clipboard_poll_interval"],
                50,
                60_000,
            ),
            match_debounce=_read_int(
                runtime_source,
                "match_debounce",
                defaults["runtime"]["match_debounce"],
                1,
                60_000,
            ),
        ),
    )


class FlowLayout(QLayout):
    """Flow layout: wrap child widgets onto a new row when horizontal space runs out."""

    def __init__(self, parent=None, margin=0, hspacing=-1, vspacing=-1):
        super().__init__(parent)
        self._item_list = []
        self._hspace = hspacing
        self._vspace = vspacing
        self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self):
        item = self.takeAt(0)
        while item:
            item = self.takeAt(0)

    def addItem(self, item):
        self._item_list.append(item)

    def count(self):
        return len(self._item_list)

    def itemAt(self, index):
        if 0 <= index < len(self._item_list):
            return self._item_list[index]
        return None

    def takeAt(self, index):
        if 0 <= index < len(self._item_list):
            return self._item_list.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._item_list:
            size = size.expandedTo(item.minimumSize())
        # PySide6 stubs type getContentsMargins as object; narrow it to the Qt contract.
        left, top, right, bottom = cast(
            tuple[int, int, int, int],
            self.getContentsMargins(),
        )
        size += QSize(left + right, top + bottom)
        return size

    def horizontalSpacing(self):
        if self._hspace >= 0:
            return self._hspace
        return self._smart_spacing(QStyle.PixelMetric.PM_LayoutHorizontalSpacing)

    def verticalSpacing(self):
        if self._vspace >= 0:
            return self._vspace
        return self._smart_spacing(QStyle.PixelMetric.PM_LayoutVerticalSpacing)

    def _do_layout(self, rect, test_only):
        left, top, right, bottom = cast(
            tuple[int, int, int, int],
            self.getContentsMargins(),
        )
        effective_rect = rect.adjusted(+left, +top, -right, -bottom)
        x = effective_rect.x()
        y = effective_rect.y()
        line_height = 0

        for item in self._item_list:
            widget = item.widget()
            space_x = self.horizontalSpacing()
            if space_x == -1:
                space_x = widget.style().layoutSpacing(
                    QSizePolicy.ControlType.PushButton,
                    QSizePolicy.ControlType.PushButton,
                    Qt.Orientation.Horizontal,
                )
            space_y = self.verticalSpacing()
            if space_y == -1:
                space_y = widget.style().layoutSpacing(
                    QSizePolicy.ControlType.PushButton,
                    QSizePolicy.ControlType.PushButton,
                    Qt.Orientation.Vertical,
                )

            next_x = x + item.sizeHint().width() + space_x
            if next_x - space_x > effective_rect.right() and line_height > 0:
                x = effective_rect.x()
                y = y + line_height + space_y
                next_x = x + item.sizeHint().width() + space_x
                line_height = 0

            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item.sizeHint()))

            x = next_x
            line_height = max(line_height, item.sizeHint().height())

        return y + line_height - rect.y() + bottom

    def _smart_spacing(self, pm):
        parent = self.parent()
        if isinstance(parent, QWidget):
            return parent.style().pixelMetric(pm, None, parent)
        if isinstance(parent, QLayout):
            return parent.spacing()
        return -1


@dataclass(frozen=True)
class WindowPlan:
    """Length plan for candidate windows before and after context expansion."""

    core_min_length: int
    core_mid_length: int
    core_max_length: int
    opened_min_length: int
    opened_mid_length: int
    opened_max_length: int
    extra_length: int
    coarse_stride: int
    refine_radius: int
    length_step: int


class WindowDebug(TypedDict):
    """Window diagnostics aggregated over a single search run."""

    chunk_count: int
    before_min: int
    before_max: int
    after_min: int
    after_max: int
    coarse_candidates: int
    evaluated_windows: int
    chunk_debugs: list[dict[str, int]]


class TextMatcher:
    """Text matcher: two-stage matching on rapidfuzz (coarse screen, then refine)."""

    def __init__(
        self,
        text_a: str,
        similarity_threshold: float,
        time_threshold: float,
        chunk_size: int = 400,
        candidate_window_width_scale: float = 1.0,
    ):
        self.text_a = text_a
        self.similarity_threshold = similarity_threshold
        self.time_threshold = time_threshold
        self.chunk_size = max(1, int(chunk_size))
        self.candidate_window_width_scale = max(
            0.2, float(candidate_window_width_scale)
        )
        self.last_search_end_pos = 0
        self.last_match_debug: WindowDebug | None = None

    def _build_window_plan(self, text_b_length: int) -> WindowPlan:
        """Compute the window length ranges before and after context expansion."""
        base_min_ratio = 0.90
        base_max_ratio = 1.35
        center_ratio = (base_min_ratio + base_max_ratio) / 2.0
        half_width = (
            (base_max_ratio - base_min_ratio) / 2.0 * self.candidate_window_width_scale
        )
        min_ratio = max(0.55, center_ratio - half_width)
        max_ratio = max(min_ratio + 0.05, center_ratio + half_width)

        core_min = max(1, int(text_b_length * min_ratio))
        core_max = max(core_min, int(text_b_length * max_ratio))
        core_mid = max(core_min, min(core_max, text_b_length))

        # Widen the context so a match is less likely to be clipped at either end.
        extra_length = max(4, int(text_b_length * 0.08))
        text_a_length = len(self.text_a)
        opened_min = min(text_a_length, core_min + extra_length * 2)
        opened_mid = min(text_a_length, core_mid + extra_length * 2)
        opened_max = min(text_a_length, core_max + extra_length * 2)

        coarse_stride = max(1, core_mid // 6)
        refine_radius = max(2, coarse_stride * 3)
        length_step = max(1, (core_max - core_min) // 8)

        return WindowPlan(
            core_min_length=core_min,
            core_mid_length=core_mid,
            core_max_length=core_max,
            opened_min_length=opened_min,
            opened_mid_length=opened_mid,
            opened_max_length=opened_max,
            extra_length=extra_length,
            coarse_stride=coarse_stride,
            refine_radius=refine_radius,
            length_step=length_step,
        )

    def _is_timeout(self, start_time: float, timeout_limit: float) -> bool:
        return (time.time() - start_time) > timeout_limit

    def _make_window(
        self, window_start: int, core_length: int, extra_length: int
    ) -> tuple[str, int]:
        text_a_length = len(self.text_a)
        core_end = min(text_a_length, window_start + core_length)
        opened_start = max(0, window_start - extra_length)
        opened_end = min(text_a_length, core_end + extra_length)
        return self.text_a[opened_start:opened_end], (opened_end - 1)

    def _build_length_candidates(self, plan: WindowPlan) -> list[int]:
        range_size = plan.core_max_length - plan.core_min_length
        if range_size <= 14:
            return list(range(plan.core_min_length, plan.core_max_length + 1))

        candidates: set[int] = {
            plan.core_min_length,
            plan.core_mid_length,
            plan.core_max_length,
        }
        for length in range(
            plan.core_min_length,
            plan.core_max_length + 1,
            plan.length_step,
        ):
            candidates.add(length)
        return sorted(candidates)

    def _collect_coarse_starts(
        self,
        text_b: str,
        search_start_pos: int,
        plan: WindowPlan,
        start_time: float,
        timeout_limit: float,
    ) -> tuple[list[int], bool]:
        text_a_length = len(self.text_a)
        if search_start_pos >= text_a_length:
            return [], False

        max_candidates = min(
            48, max(10, text_a_length // max(80, plan.core_mid_length * 2))
        )
        candidate_heap: list[tuple[float, int]] = []
        forced_starts = {
            search_start_pos,
            max(search_start_pos, text_a_length - plan.core_mid_length),
        }

        for forced_start in forced_starts:
            window, _ = self._make_window(
                forced_start,
                plan.core_mid_length,
                plan.extra_length,
            )
            score = fuzz.WRatio(text_b, window)
            heapq.heappush(candidate_heap, (score, forced_start))

        for window_start in range(search_start_pos, text_a_length, plan.coarse_stride):
            if self._is_timeout(start_time, timeout_limit):
                return [], True

            window, _ = self._make_window(
                window_start,
                plan.core_mid_length,
                plan.extra_length,
            )
            score = fuzz.WRatio(text_b, window)
            if len(candidate_heap) < max_candidates:
                heapq.heappush(candidate_heap, (score, window_start))
            elif score > candidate_heap[0][0]:
                heapq.heapreplace(candidate_heap, (score, window_start))

        # Walk candidate starts in ascending position order. Refinement keeps the
        # highest score, so ordering only decides ties, and a tie must go to the
        # earliest position: a later occurrence would push last_search_end_pos to
        # the end of text A and starve the following chunk of search space.
        starts = [item[1] for item in sorted(candidate_heap, key=lambda item: item[1])]
        return list(dict.fromkeys(starts)), False

    def _calculate_similarity(
        self, text_b: str, window_text: str, best_similarity: float
    ) -> float:
        weighted_score = fuzz.WRatio(text_b, window_text)
        floor_score = max(
            best_similarity * 100.0 - 10.0,
            self.similarity_threshold * 100.0 - 20.0,
            30.0,
        )
        if weighted_score < floor_score:
            return weighted_score / 100.0

        ratio_score = fuzz.ratio(text_b, window_text)
        partial_score = fuzz.partial_ratio(text_b, window_text)
        return (
            ratio_score * 0.50 + weighted_score * 0.35 + partial_score * 0.15
        ) / 100.0

    @staticmethod
    def _is_ascii_word_char(char: str) -> bool:
        """Treat only ASCII letters, digits and underscores as word characters."""
        return char.isascii() and (char.isalnum() or char == "_")

    @staticmethod
    def _is_ascii_apostrophe(char: str) -> bool:
        """Apostrophes used in English contractions."""
        return char in {"'", "’"}

    def _is_token_join(self, left_index: int, right_index: int) -> bool:
        """Whether two adjacent characters belong to the same English token."""
        text_len = len(self.text_a)
        if left_index < 0 or right_index >= text_len:
            return False

        left_char = self.text_a[left_index]
        right_char = self.text_a[right_index]

        if self._is_ascii_word_char(left_char) and self._is_ascii_word_char(right_char):
            return True

        # Keep contractions intact: it|'s, don|'t, I|'m.
        if self._is_ascii_apostrophe(left_char) and self._is_ascii_word_char(
            right_char
        ):
            left_prev = self.text_a[left_index - 1] if left_index - 1 >= 0 else ""
            return self._is_ascii_word_char(left_prev)

        if self._is_ascii_apostrophe(right_char) and self._is_ascii_word_char(
            left_char
        ):
            right_next = (
                self.text_a[right_index + 1] if right_index + 1 < text_len else ""
            )
            return self._is_ascii_word_char(right_next)

        return False

    @staticmethod
    def _is_trailing_punctuation_char(char: str) -> bool:
        """Punctuation characters that should stay attached to the sentence ending."""
        return char in '.,!?;:)]}"'

    def _extend_trailing_punctuation(self, start: int, end: int) -> int:
        """Include punctuation that directly follows the end of the matched span."""
        text_len = len(self.text_a)
        if end <= start or end >= text_len:
            return end

        prev_char = self.text_a[end - 1]
        if not (
            self._is_ascii_word_char(prev_char)
            or self._is_trailing_punctuation_char(prev_char)
        ):
            return end

        current = end
        max_scan = 8
        scanned = 0
        while current < text_len and scanned < max_scan:
            char = self.text_a[current]
            if self._is_trailing_punctuation_char(char):
                current += 1
                scanned += 1
                continue
            break

        return current

    def _snap_to_word_boundaries(self, start: int, end: int) -> tuple[int, int]:
        """Expand the range so that no ASCII word is cut at either boundary."""
        text_len = len(self.text_a)
        start = max(0, min(start, text_len))
        end = max(start, min(end, text_len))

        max_scan = 64
        left_scan = 0
        while (
            start > 0
            and start < text_len
            and left_scan < max_scan
            and self._is_token_join(start - 1, start)
        ):
            start -= 1
            left_scan += 1

        right_scan = 0
        while (
            end > 0
            and end < text_len
            and right_scan < max_scan
            and self._is_token_join(end - 1, end)
        ):
            end += 1
            right_scan += 1

        return (start, end)

    def _recover_missing_edges(
        self,
        text_b: str,
        match_start: int,
        match_end: int,
    ) -> tuple[str, int, int]:
        """Realign the boundaries: restore head/tail words and trim window noise."""
        if match_start < 0 or match_end <= match_start or not text_b:
            return ("", match_start, match_end)

        original_text = self.text_a[match_start:match_end]
        if not original_text:
            return ("", match_start, match_end)

        alignment = fuzz.partial_ratio_alignment(text_b, original_text)
        if alignment is None:
            # Keep the original window when alignment fails; never dereference None.
            return (original_text, match_start, match_end)

        src_start = int(alignment.src_start)
        src_end = int(alignment.src_end)
        dest_start = int(alignment.dest_start)
        dest_end = int(alignment.dest_end)

        # Anchor on the aligned span: drop noise and restore uncovered head/tail words.
        aligned_start = match_start + dest_start
        aligned_end = match_start + dest_end
        candidate_start = aligned_start - src_start
        candidate_end = aligned_end + (len(text_b) - src_end)

        max_expand = max(10, int(len(text_b) * 0.45))
        candidate_start = max(match_start - max_expand, candidate_start)
        candidate_end = min(match_end + max_expand, candidate_end)
        candidate_start = max(0, candidate_start)
        candidate_end = min(len(self.text_a), candidate_end)
        candidate_start, candidate_end = self._snap_to_word_boundaries(
            candidate_start,
            candidate_end,
        )
        candidate_end = self._extend_trailing_punctuation(
            candidate_start,
            candidate_end,
        )

        if candidate_end <= candidate_start:
            return (original_text, match_start, match_end)

        candidate_text = self.text_a[candidate_start:candidate_end]
        if not candidate_text:
            return (original_text, match_start, match_end)

        base_ratio = fuzz.ratio(text_b, original_text)
        candidate_ratio = fuzz.ratio(text_b, candidate_text)
        base_weighted = fuzz.WRatio(text_b, original_text)
        candidate_weighted = fuzz.WRatio(text_b, candidate_text)

        if (
            candidate_ratio + 1.0 < base_ratio
            and candidate_weighted + 1.0 < base_weighted
        ):
            return (original_text, match_start, match_end)

        return (candidate_text, candidate_start, candidate_end)

    def _score_full_match_candidate(self, text_b: str, candidate_text: str) -> float:
        """Score a full-length candidate, damping the partial-match bias."""
        if not text_b or not candidate_text:
            return 0.0

        ratio_score = fuzz.ratio(text_b, candidate_text)
        weighted_score = fuzz.WRatio(text_b, candidate_text)
        partial_score = fuzz.partial_ratio(text_b, candidate_text)
        return (
            ratio_score * 0.55 + weighted_score * 0.35 + partial_score * 0.10
        ) / 100.0

    def _merge_chunk_matches(
        self,
        text_b: str,
        matched_chunks: list[str],
        chunk_ranges: list[tuple[int, int]],
    ) -> tuple[str, float, int]:
        """Pick between concatenating the chunks and recovering one contiguous span."""
        concat_match = "".join(matched_chunks)
        concat_score = self._score_full_match_candidate(text_b, concat_match)
        concat_end = chunk_ranges[-1][1] - 1 if chunk_ranges else -1

        if not chunk_ranges:
            return (concat_match, concat_score, concat_end)

        merged_start = min(item[0] for item in chunk_ranges)
        merged_end = max(item[1] for item in chunk_ranges)
        if merged_end <= merged_start:
            return (concat_match, concat_score, concat_end)

        contiguous_match = self.text_a[merged_start:merged_end]
        if not contiguous_match:
            return (concat_match, concat_score, concat_end)

        contiguous_match, _, contiguous_end = self._recover_missing_edges(
            text_b,
            merged_start,
            merged_end,
        )
        contiguous_score = self._score_full_match_candidate(text_b, contiguous_match)
        contiguous_last_pos = contiguous_end - 1

        concat_gap = abs(len(concat_match) - len(text_b))
        contiguous_gap = abs(len(contiguous_match) - len(text_b))
        length_tolerance = max(6, len(text_b) // 25)
        prefer_contiguous = (
            contiguous_score >= concat_score - 0.015
            and contiguous_gap <= concat_gap + length_tolerance
        )

        if prefer_contiguous or contiguous_score > concat_score + 0.01:
            return (contiguous_match, contiguous_score, contiguous_last_pos)

        return (concat_match, concat_score, concat_end)

    def _build_single_debug(
        self,
        text_b_length: int,
        plan: WindowPlan,
        coarse_candidates: int,
        evaluated_windows: int,
        candidate_lengths: int,
    ) -> dict[str, int]:
        return {
            "text_b_length": text_b_length,
            "before_min": plan.core_min_length,
            "before_mid": plan.core_mid_length,
            "before_max": plan.core_max_length,
            "after_min": plan.opened_min_length,
            "after_mid": plan.opened_mid_length,
            "after_max": plan.opened_max_length,
            "coarse_stride": plan.coarse_stride,
            "coarse_candidates": coarse_candidates,
            "candidate_lengths": candidate_lengths,
            "evaluated_windows": evaluated_windows,
        }

    def _store_last_debug(self, chunk_debugs: list[dict[str, int]]) -> None:
        if not chunk_debugs:
            self.last_match_debug = None
            return

        self.last_match_debug = WindowDebug(
            chunk_count=len(chunk_debugs),
            before_min=min(item["before_min"] for item in chunk_debugs),
            before_max=max(item["before_max"] for item in chunk_debugs),
            after_min=min(item["after_min"] for item in chunk_debugs),
            after_max=max(item["after_max"] for item in chunk_debugs),
            coarse_candidates=sum(item["coarse_candidates"] for item in chunk_debugs),
            evaluated_windows=sum(item["evaluated_windows"] for item in chunk_debugs),
            chunk_debugs=chunk_debugs,
        )

    def get_last_window_report(self) -> str:
        debug = self.last_match_debug
        if debug is None:
            return ""

        before_min = debug["before_min"]
        before_max = debug["before_max"]
        after_min = debug["after_min"]
        after_max = debug["after_max"]
        chunk_count = debug["chunk_count"]
        coarse_candidates = debug["coarse_candidates"]
        evaluated_windows = debug["evaluated_windows"]

        chunk_part = f", chunks: {chunk_count}" if chunk_count > 1 else ""
        return (
            f"Window length before expansion: {before_min}~{before_max}, "
            f"after expansion: {after_min}~{after_max}{chunk_part}, "
            f"coarse candidates: {coarse_candidates}, "
            f"refined windows: {evaluated_windows}"
        )

    def _advance_search_position(
        self,
        search_start_pos: int,
        best_core_end: int,
        best_position: int,
    ) -> None:
        """Move the forward cursor to the end of the matched span.

        The winning window core can reach past the text that actually matched, and
        advancing by its end would skip the true position of the next chunk, so the
        end of the recovered span caps it.
        """
        if best_position < 0:
            self.last_search_end_pos = max(search_start_pos, best_core_end)
            return

        limit = best_position + 1
        if best_core_end >= 0:
            limit = min(limit, best_core_end)
        self.last_search_end_pos = max(search_start_pos, limit)

    def _find_best_match_single(
        self,
        text_b: str,
        start_from_last_pos: bool = True,
        timeout_limit: float | None = None,
    ) -> tuple[str, float, int, float, dict[str, int]]:
        """Single-chunk matching: screen candidate start points, then refine locally."""
        start_time = time.time()
        if timeout_limit is None:
            timeout_limit = self.time_threshold

        if timeout_limit <= 0:
            return ("无匹配文本", 0.0, -1, 0.0, {})

        if not text_b or not self.text_a:
            return ("无匹配文本", 0.0, -1, time.time() - start_time, {})

        text_b_length = len(text_b)
        plan = self._build_window_plan(text_b_length)
        candidate_lengths = self._build_length_candidates(plan)

        best_match = ""
        best_similarity = 0.0
        best_position = -1
        best_opened_start = -1
        best_opened_end = -1
        best_core_end = -1
        evaluated_windows = 0
        text_a_length = len(self.text_a)
        search_start_pos = self.last_search_end_pos if start_from_last_pos else 0

        coarse_starts, timed_out = self._collect_coarse_starts(
            text_b=text_b,
            search_start_pos=search_start_pos,
            plan=plan,
            start_time=start_time,
            timeout_limit=timeout_limit,
        )
        if timed_out:
            debug_info = self._build_single_debug(
                text_b_length=text_b_length,
                plan=plan,
                coarse_candidates=0,
                evaluated_windows=0,
                candidate_lengths=len(candidate_lengths),
            )
            return ("无匹配文本", 0.0, -1, time.time() - start_time, debug_info)

        if not coarse_starts:
            debug_info = self._build_single_debug(
                text_b_length=text_b_length,
                plan=plan,
                coarse_candidates=0,
                evaluated_windows=0,
                candidate_lengths=len(candidate_lengths),
            )
            return ("无匹配文本", 0.0, -1, time.time() - start_time, debug_info)

        refine_step = max(1, plan.coarse_stride // 2)
        max_refine_starts = max(120, len(coarse_starts) * 30)
        refined_starts: set[int] = set()
        stop_refine = False

        for coarse_start in coarse_starts:
            refine_start = max(search_start_pos, coarse_start - plan.refine_radius)
            refine_end = min(text_a_length - 1, coarse_start + plan.refine_radius)
            for window_start in range(refine_start, refine_end + 1, refine_step):
                if len(refined_starts) >= max_refine_starts:
                    stop_refine = True
                    break
                if window_start in refined_starts:
                    continue
                if text_a_length - window_start < plan.core_min_length:
                    continue
                if self._is_timeout(start_time, timeout_limit):
                    debug_info = self._build_single_debug(
                        text_b_length=text_b_length,
                        plan=plan,
                        coarse_candidates=len(coarse_starts),
                        evaluated_windows=evaluated_windows,
                        candidate_lengths=len(candidate_lengths),
                    )
                    return (
                        "无匹配文本",
                        0.0,
                        -1,
                        time.time() - start_time,
                        debug_info,
                    )

                refined_starts.add(window_start)
                for window_length in candidate_lengths:
                    if text_a_length - window_start < window_length:
                        continue
                    current_window, current_last_char_index = self._make_window(
                        window_start, window_length, plan.extra_length
                    )
                    core_end = min(text_a_length, window_start + window_length)
                    opened_start = max(0, window_start - plan.extra_length)
                    opened_end = min(text_a_length, core_end + plan.extra_length)
                    similarity = self._calculate_similarity(
                        text_b,
                        current_window,
                        best_similarity,
                    )
                    evaluated_windows += 1
                    if similarity > best_similarity:
                        best_similarity = similarity
                        best_match = current_window
                        best_position = current_last_char_index
                        best_opened_start = opened_start
                        best_opened_end = opened_end
                        best_core_end = core_end

                    if similarity >= 1.0:
                        search_time = time.time() - start_time
                        if (
                            best_opened_start >= 0
                            and best_opened_end > best_opened_start
                        ):
                            best_match, best_opened_start, best_opened_end = (
                                self._recover_missing_edges(
                                    text_b,
                                    best_opened_start,
                                    best_opened_end,
                                )
                            )
                            best_position = best_opened_end - 1

                        self._advance_search_position(
                            search_start_pos,
                            best_core_end,
                            best_position,
                        )

                        debug_info = self._build_single_debug(
                            text_b_length=text_b_length,
                            plan=plan,
                            coarse_candidates=len(coarse_starts),
                            evaluated_windows=evaluated_windows,
                            candidate_lengths=len(candidate_lengths),
                        )
                        return (
                            best_match,
                            best_similarity,
                            best_position,
                            search_time,
                            debug_info,
                        )
            if stop_refine:
                break

        search_time = time.time() - start_time
        debug_info = self._build_single_debug(
            text_b_length=text_b_length,
            plan=plan,
            coarse_candidates=len(coarse_starts),
            evaluated_windows=evaluated_windows,
            candidate_lengths=len(candidate_lengths),
        )
        if best_similarity == 0.0:
            return ("无匹配文本", 0.0, -1, search_time, debug_info)

        if best_opened_start >= 0 and best_opened_end > best_opened_start:
            best_match, best_opened_start, best_opened_end = (
                self._recover_missing_edges(
                    text_b,
                    best_opened_start,
                    best_opened_end,
                )
            )
            best_position = best_opened_end - 1

        self._advance_search_position(
            search_start_pos,
            best_core_end,
            best_position,
        )

        return (best_match, best_similarity, best_position, search_time, debug_info)

    def find_best_match(
        self, text_b: str, start_from_last_pos: bool = True
    ) -> tuple[str, float, int, float]:
        """Find the best match for text B inside text A."""
        start_time = time.time()
        self.last_match_debug = None
        if not text_b or not self.text_a:
            return ("无匹配文本", 0.0, -1, time.time() - start_time)

        chunk_size = self.chunk_size
        if len(text_b) <= chunk_size:
            match, similarity, position, search_time, debug_info = (
                self._find_best_match_single(
                    text_b,
                    start_from_last_pos,
                    self.time_threshold,
                )
            )
            if debug_info:
                self._store_last_debug([debug_info])
            return (match, similarity, position, search_time)

        text_b_chunks = [
            text_b[i : i + chunk_size] for i in range(0, len(text_b), chunk_size)
        ]
        matched_chunks: list[str] = []
        chunk_ranges: list[tuple[int, int]] = []
        chunk_similarities: list[float] = []
        chunk_debugs: list[dict[str, int]] = []
        last_chunk_end_pos = -1

        for chunk_index, chunk_text in enumerate(text_b_chunks):
            elapsed = time.time() - start_time
            remaining_time = self.time_threshold - elapsed
            if remaining_time <= 0:
                self._store_last_debug(chunk_debugs)
                return ("无匹配文本", 0.0, -1, elapsed)

            if chunk_index > 0:
                # Back off slightly so a deep hit does not skip across sentences.
                backtrack = max(4, len(chunk_text) // 8)
                self.last_search_end_pos = max(0, self.last_search_end_pos - backtrack)

            use_last_pos = start_from_last_pos if chunk_index == 0 else True
            chunk_match, chunk_similarity, chunk_end_pos, _, debug_info = (
                self._find_best_match_single(
                    chunk_text,
                    use_last_pos,
                    remaining_time,
                )
            )
            if debug_info:
                chunk_debugs.append(debug_info)

            if chunk_end_pos < 0 or chunk_similarity <= 0.0:
                self._store_last_debug(chunk_debugs)
                return ("无匹配文本", 0.0, -1, time.time() - start_time)

            matched_chunks.append(chunk_match)
            chunk_similarities.append(chunk_similarity)
            chunk_start_pos = max(0, chunk_end_pos - len(chunk_match) + 1)
            chunk_ranges.append((chunk_start_pos, chunk_end_pos + 1))
            last_chunk_end_pos = chunk_end_pos

        merged_match, merged_similarity, merged_end_pos = self._merge_chunk_matches(
            text_b,
            matched_chunks,
            chunk_ranges,
        )
        final_similarity = max(
            sum(chunk_similarities) / len(chunk_similarities),
            merged_similarity,
        )
        final_end_pos = merged_end_pos if merged_end_pos >= 0 else last_chunk_end_pos

        self._store_last_debug(chunk_debugs)
        return (
            merged_match,
            final_similarity,
            final_end_pos,
            time.time() - start_time,
        )


class ClipboardMonitor(QObject):
    """Clipboard monitor (polled on the main thread to avoid cross-thread GUI)."""

    text_detected = Signal(str)

    def __init__(self, monitor_interval=500, parent=None):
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

    def start(self):
        """Start monitoring."""
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            self.last_text = clipboard.text()
        self.timer.start()

    def poll_clipboard(self):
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
        except Exception as e:  # noqa: BLE001 - a failed poll must not break the loop
            print(f"Clipboard monitor error: {e}")

    def _is_suppressed_text(self, text: str) -> bool:
        """Ignore clipboard content written by this program itself."""
        now = time.monotonic()
        if now > self.suppressed_until:
            self.suppressed_text = ""
            self.suppressed_until = 0.0
            return False

        if text != self.suppressed_text:
            return False

        # Suppression is single-use: clear it as soon as it matches once.
        self.suppressed_text = ""
        self.suppressed_until = 0.0
        return True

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
        self.last_text = text
        return True

    def stop(self):
        """Stop monitoring."""
        self.timer.stop()
        self.suppressed_text = ""
        self.suppressed_until = 0.0

    def set_monitor_interval(self, interval):
        """Set the polling interval."""
        self.monitor_interval = max(50, int(interval))
        self.timer.setInterval(self.monitor_interval)


class MainWindow(QMainWindow):
    """Main window."""

    def __init__(self):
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

        self.init_ui()
        self.apply_always_on_top(self.always_on_top_enabled)
        self.setup_clipboard_monitor()

    def init_ui(self):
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

        # Create the central widget
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        # Create the main layout
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(8, 8, 8, 8)
        main_layout.setSpacing(8)

        # Top section: file selection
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

        # Parameter section: flow layout so it wraps in narrow windows
        params_widget = QWidget()
        params_layout = FlowLayout(params_widget, margin=0, hspacing=8, vspacing=6)

        def build_spin_group(label_text, spinbox, suffix_text=""):
            group = QWidget()
            group_layout = QHBoxLayout(group)
            group_layout.setContentsMargins(0, 0, 0, 0)
            group_layout.setSpacing(4)
            group_layout.addWidget(QLabel(label_text))
            group_layout.addWidget(spinbox)
            if suffix_text:
                group_layout.addWidget(QLabel(suffix_text))
            return group

        self.similarity_spinbox = QSpinBox()
        self.similarity_spinbox.setRange(1, 100)
        self.similarity_spinbox.setValue(int(self.similarity_threshold * 100))
        self.similarity_spinbox.valueChanged.connect(self.on_similarity_changed)
        self.similarity_spinbox.setFixedWidth(50)
        params_layout.addWidget(
            build_spin_group("Similarity:", self.similarity_spinbox, suffix_text="%")
        )

        self.time_spinbox = QSpinBox()
        self.time_spinbox.setRange(1, 60)
        self.time_spinbox.setValue(int(self.time_threshold))
        self.time_spinbox.valueChanged.connect(self.on_time_changed)
        self.time_spinbox.setFixedWidth(50)
        params_layout.addWidget(build_spin_group("Timeout:", self.time_spinbox))

        self.chunk_size_spinbox = QSpinBox()
        self.chunk_size_spinbox.setRange(50, 2_000)
        self.chunk_size_spinbox.setValue(self.chunk_size)
        self.chunk_size_spinbox.setSingleStep(50)
        self.chunk_size_spinbox.valueChanged.connect(self.on_chunk_size_changed)
        self.chunk_size_spinbox.setFixedWidth(60)
        params_layout.addWidget(build_spin_group("Chunk:", self.chunk_size_spinbox))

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
        self.candidate_window_width_spinbox = self.candidate_window_width_slider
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

        # Middle section: draggable splitter, input on top, result below
        content_splitter = QSplitter(Qt.Orientation.Vertical)
        content_splitter.setChildrenCollapsible(False)

        # Upper half: text B input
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
        content_splitter.addWidget(input_widget)

        # Lower half: result display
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
        content_splitter.addWidget(result_widget)

        content_splitter.setStretchFactor(0, 1)
        content_splitter.setStretchFactor(1, 1)
        main_layout.addWidget(content_splitter, 1)

        # Bottom status bar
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

    def move_to_desktop_right(self):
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

    def update_clipboard_state_label(self):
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

    def setup_clipboard_monitor(self):
        """Set up clipboard monitoring (syncs external copies into text B)."""
        self.clipboard_monitor = ClipboardMonitor(
            self.config["runtime"]["clipboard_poll_interval"], parent=self
        )
        self.clipboard_monitor.text_detected.connect(self.on_clipboard_text)
        self.clipboard_monitor.start()
        self.update_clipboard_state_label()

    def copy_text_c_to_clipboard(self, text_c: str):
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

    def on_text_a_changed(self):
        """Handle a change to text A - it is loaded from a file only."""
        # Text A is loaded from a file only now, never from an edit area

    def select_file(self):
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

    def load_file(self, file_path: str):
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

    def on_text_b_changed(self):
        """Handle a change to text B."""
        self.update_text_b_length()
        # Debounce matching so a burst of edits does not queue up singleShot callbacks
        self.match_debounce_timer.start()

    def update_text_b_length(self):
        """Update the text B length display."""
        text_b = self.text_b_edit.toPlainText()
        self.text_b_length_label.setText(f"Length: {len(text_b)}")

    def on_similarity_changed(self, value):
        """The similarity threshold changed."""
        self.similarity_threshold = value / 100.0

    def on_time_changed(self, value):
        """The timeout threshold changed."""
        self.time_threshold = value

    def on_chunk_size_changed(self, value):
        self.chunk_size = value

    def on_candidate_window_width_changed(self, value):
        self.candidate_window_width_percent = value
        if hasattr(self, "candidate_window_width_value_label"):
            self.candidate_window_width_value_label.setText(f"{value}%")

    def apply_always_on_top(self, enabled: bool):
        """Apply the always-on-top window flag."""
        flags = self.windowFlags()
        if enabled:
            self.setWindowFlags(flags | Qt.WindowType.WindowStaysOnTopHint)
        else:
            self.setWindowFlags(flags & ~Qt.WindowType.WindowStaysOnTopHint)

    def on_always_on_top_changed(self, state):
        """The always-on-top state changed."""
        self.always_on_top_enabled = state == Qt.CheckState.Checked.value
        self.apply_always_on_top(self.always_on_top_enabled)
        self.show()  # Re-show the window to apply the change

    def on_auto_paste_changed(self, state):
        """The auto-paste toggle changed."""
        self.auto_paste_enabled = state == Qt.CheckState.Checked.value

    def auto_paste_clipboard(self) -> bool:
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
        except Exception as error:  # noqa: BLE001 - shortcut injection failed
            print(f"Auto paste failed: {error!s}")
            return False

        return False

    def on_clipboard_text(self, text):
        """Clipboard text detected."""
        self.text_b_edit.setPlainText(text)

    def delayed_match(self):
        """Debounced match."""
        text_b = self.text_b_edit.toPlainText().strip()
        if text_b and self.text_a_content:
            self.perform_match(text_b)

    def manual_match(self):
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

    def perform_match(self, text_b: str):
        """Run the match."""
        try:
            # Build the matcher
            matcher = TextMatcher(
                self.text_a_content,
                self.similarity_threshold,
                self.time_threshold,
                self.chunk_size,
                self.candidate_window_width_percent / 100.0,
            )

            # Find the best match
            best_match, similarity, _, search_time = matcher.find_best_match(text_b)
            best_match = best_match.lstrip(" ")
            window_report = matcher.get_last_window_report()

            if similarity >= self.similarity_threshold:
                # Show the result
                self.result_text_edit.setPlainText(best_match)
                self.status_label.setText(
                    "Status: Match successful! "
                    f"Similarity: {similarity:.3f}, Time: {search_time:.3f}s"
                )

                # Highlight the shared parts
                self.highlight_common_parts(text_b, best_match)

                # Auto-copy when text C is non-empty (suppress the echo as next text B)
                if best_match:
                    self.copy_text_c_to_clipboard(best_match)
                    if self.auto_paste_enabled:
                        pasted = self.auto_paste_clipboard()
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

            if window_report:
                self.status_label.setText(
                    f"{self.status_label.text()} | {window_report}"
                )

        except Exception as e:  # noqa: BLE001 - GUI boundary guard keeps the UI alive
            QMessageBox.critical(self, "错误", f"匹配过程中出现错误:\n{e!s}")
            self.status_label.setText("Status: Match failed")

    def is_word_boundary(self, text: str, start: int, end: int) -> bool:
        """Whether the range starts and ends on word boundaries."""
        # Check the left boundary
        left_ok = True
        if start > 0:
            char_before = text[start - 1]
            # A letter or digit on the left means it is not a whole word
            if re.match(r"[a-zA-Z0-9]", char_before):
                left_ok = False

        # Check the right boundary
        right_ok = True
        if end < len(text):
            char_after = text[end]
            # A letter or digit on the right means it is not a whole word
            if re.match(r"[a-zA-Z0-9]", char_after):
                right_ok = False

        return left_ok and right_ok

    def highlight_common_parts(self, text_b, text_c):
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
                if self.is_word_boundary(text_c, start_pos, start_pos + len(word)):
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

    def manual_copy_text_c(self):
        """Copy text C to the clipboard manually."""
        text_c = self.result_text_edit.toPlainText()
        if text_c:
            self.copy_text_c_to_clipboard(text_c)
            self.status_label.setText("Status: Copied to clipboard")
        else:
            QMessageBox.warning(self, "Warning", "There is no content to copy!")

    def closeEvent(self, event):
        """Close event."""
        # Stop the clipboard monitor
        if hasattr(self, "clipboard_monitor"):
            self.clipboard_monitor.stop()
        event.accept()


def resolve_asset_path(relative_path: str) -> str:
    """Resolve an asset path for both source runs and PyInstaller onefile mode."""
    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, relative_path)


def main():
    """Entry point."""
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

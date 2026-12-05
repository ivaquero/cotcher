"""Two-stage fuzzy matching on rapidfuzz: a coarse screen, then a local refine.

This is the algorithm layer and it imports no Qt: it takes plain strings and
returns plain strings and numbers, so it can be tested and evolved without an
application object or an event loop.

Every numeric knob the heuristic reads lives in the ``config/`` TOML files
(baseline ``defaults.toml`` plus the optional ``matcher_params.toml`` override)
and is surfaced here through :mod:`params`, so a tuning session edits those
files rather than this one. See :mod:`params` for how the override is merged and
how a missing or malformed override falls back to :data:`params.DEFAULT_PARAMS`.
"""

import heapq
import re
import time
from dataclasses import dataclass
from typing import Protocol, TypedDict

from rapidfuzz import fuzz

from params import (
    APOSTROPHE_CHARS,
    CHUNK_BACKTRACK_DIVISOR,
    CHUNK_BACKTRACK_MIN,
    COARSE_CANDIDATES_PER_CORE,
    COARSE_MAX_CANDIDATES,
    COARSE_MIN_CANDIDATES,
    COARSE_SPAN_MULTIPLIER,
    COARSE_STRIDE_DIVISOR,
    CONTEXT_EXTENSION_MIN,
    CONTEXT_EXTENSION_RATIO,
    CONTEXT_EXTENSION_SIDES,
    EDGE_SCAN_MAX,
    EXACT_LENGTH_ENUMERATION_SPAN,
    LENGTH_STEP_DIVISOR,
    MERGE_CONTIGUOUS_OVERRIDE,
    MERGE_CONTIGUOUS_SLACK,
    MERGE_LENGTH_TOLERANCE_DIVISOR,
    MERGE_LENGTH_TOLERANCE_MIN,
    MERGE_WEIGHTS,
    PERCENT_SCALE,
    PERFECT_SIMILARITY,
    PUNCT_SCAN_MAX,
    RECOVERY_EXPAND_RATIO,
    RECOVERY_MIN_EXPAND,
    RECOVERY_SCORE_TOLERANCE,
    REFINE_GATE_ABSOLUTE_MIN,
    REFINE_GATE_BEST_SLACK,
    REFINE_GATE_THRESHOLD_SLACK,
    REFINE_MIN_RADIUS,
    REFINE_MIN_STARTS,
    REFINE_RADIUS_FACTOR,
    REFINE_STARTS_PER_COARSE,
    REFINE_STEP_DIVISOR,
    REFINE_WEIGHTS,
    TRAILING_PUNCTUATION,
    WINDOW_BASE_MAX_RATIO,
    WINDOW_BASE_MIN_RATIO,
    WINDOW_MIN_RATIO_FLOOR,
    WINDOW_MIN_RATIO_SPAN,
    WINDOW_MIN_SCALE,
)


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


class ChunkDebug(TypedDict):
    """Window diagnostics of one chunk or one single-block run."""

    text_b_length: int
    core_min: int
    core_mid: int
    core_max: int
    opened_min: int
    opened_mid: int
    opened_max: int
    coarse_stride: int
    coarse_candidates: int
    candidate_lengths: int
    evaluated_windows: int


class WindowDebug(TypedDict):
    """Window diagnostics aggregated over a single search run."""

    chunk_count: int
    core_min: int
    core_max: int
    opened_min: int
    opened_max: int
    coarse_candidates: int
    evaluated_windows: int
    chunk_debugs: list[ChunkDebug]


@dataclass(frozen=True)
class MatchResult:
    """One search result: what was found, how well, and where it ends.

    ``found`` is derived instead of stored, so the flag and the offsets it is
    read from can never disagree. It replaces the sentinel string a miss used to
    be reported with: that text could not be told apart from a document that
    genuinely contained it.
    """

    text: str
    similarity: float
    end_index: int
    elapsed: float

    @property
    def found(self) -> bool:
        """Whether anything was found; a miss carries ``end_index == -1``."""
        return self.end_index >= 0

    @classmethod
    def miss(cls, elapsed: float) -> MatchResult:
        """The one shape every failed search returns."""
        return cls(text="", similarity=0.0, end_index=-1, elapsed=elapsed)


class Tokenizer(Protocol):
    """The "what counts as a word" policy shared by the matcher and the UI.

    Every language-specific tokenising decision lives behind this interface, so
    ``TextMatcher``'s tokenizer is the single seam a non-ASCII or CJK
    implementation would plug into instead of editing predicates in two places.
    """

    def is_word_char(self, char: str) -> bool: ...

    def is_apostrophe(self, char: str) -> bool: ...

    def is_trailing_punctuation(self, char: str) -> bool: ...

    def is_boundary(self, text: str, start: int, end: int) -> bool: ...

    def extract_tokens(self, text: str) -> list[str]: ...


# Apostrophe forms are one character each, so folding them onto "'" preserves
# every index: the highlighter can normalise text C and still use the offsets it
# found there. A text B typed with "'" must match a document that uses "’".
_APOSTROPHE_TRANSLATION = str.maketrans({char: "'" for char in APOSTROPHE_CHARS})


def normalize_apostrophes(text: str) -> str:
    """Fold every apostrophe form onto the ASCII ``'`` without changing length."""
    return text.translate(_APOSTROPHE_TRANSLATION)


class EnglishTokenizer:
    """ASCII letters, digits and underscores form tokens; contractions stay whole."""

    # Mirrors ``is_word_char``: a token may contain digits and underscores, so
    # the token set and the whole-word boundary test can never disagree.
    _TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_]+(?:'[A-Za-z0-9_]+)?")

    def is_word_char(self, char: str) -> bool:
        """Treat only ASCII letters, digits and underscores as word characters."""
        return char.isascii() and (char.isalnum() or char == "_")

    def is_apostrophe(self, char: str) -> bool:
        """Apostrophes used in English contractions."""
        return char in APOSTROPHE_CHARS

    def is_trailing_punctuation(self, char: str) -> bool:
        """Punctuation that should stay attached to the end of a matched span."""
        return char in TRAILING_PUNCTUATION

    def is_boundary(self, text: str, start: int, end: int) -> bool:
        """Whether the range starts and ends on word boundaries."""
        left_ok = start <= 0 or not self.is_word_char(text[start - 1])
        right_ok = end >= len(text) or not self.is_word_char(text[end])
        return left_ok and right_ok

    def extract_tokens(self, text: str) -> list[str]:
        """Return every ASCII word token, contractions kept intact."""
        return self._TOKEN_PATTERN.findall(normalize_apostrophes(text))


# The default policy; TextMatcher uses it unless another tokenizer is injected.
ENGLISH_TOKENIZER = EnglishTokenizer()


def is_ascii_word_char(char: str, tokenizer: Tokenizer = ENGLISH_TOKENIZER) -> bool:
    """Whole-word test; ``tokenizer`` lets callers pick a non-English policy."""
    return tokenizer.is_word_char(char)


def is_word_boundary(
    text: str,
    start: int,
    end: int,
    tokenizer: Tokenizer = ENGLISH_TOKENIZER,
) -> bool:
    """Whether the range starts and ends on word boundaries.

    Shared by the matcher's token walk and the highlighter so the two agree on
    where a word starts and ends: an underscore joins a token, it does not split
    one. Pass a different ``tokenizer`` to shift the definition of "word" for
    both callers at once — the default is the ASCII policy ``TextMatcher`` uses
    unless another one is injected.
    """
    return tokenizer.is_boundary(text, start, end)


def extract_highlight_tokens(
    text: str, tokenizer: Tokenizer = ENGLISH_TOKENIZER
) -> list[str]:
    """Sorted, de-duplicated tokens eligible for highlighting in the result pane.

    Drops single-character tokens. This lives in the algorithm layer so the word
    definition has one home and the GUI never carries its own copy of the token
    regex. When a ``TextMatcher`` is constructed with a non-default ``tokenizer``,
    pass the same instance here so the UI agrees with the matcher about which
    spans count as words.
    """
    return sorted({token for token in tokenizer.extract_tokens(text) if len(token) > 1})


@dataclass
class _WindowSearch:
    """Running best of one single-chunk search, updated as windows are scored."""

    match: str = ""
    similarity: float = 0.0
    position: int = -1
    opened_start: int = -1
    opened_end: int = -1
    core_end: int = -1
    evaluated_windows: int = 0


@dataclass
class _ChunkWalk:
    """Outcome of one pass through text B's chunks.

    ``aborted_at`` is ``None`` when every chunk matched; a non-``None`` value
    is the elapsed time the walk gave up on (either the budget ran out or a
    chunk did not match well enough to trust), and the caller turns that into
    the canonical miss. Bundling the per-chunk lists into one object keeps
    ``find_best_match`` focused on the merge decision rather than on
    bookkeeping the loop.
    """

    matched: list[str]
    ranges: list[tuple[int, int]]
    similarities: list[float]
    last_end_pos: int
    debugs: list[ChunkDebug]
    aborted_at: float | None = None


class TextMatcher:
    """Text matcher: two-stage matching on rapidfuzz (coarse screen, then refine)."""

    def __init__(
        self,
        text_a: str,
        similarity_threshold: float,
        time_threshold: float,
        chunk_size: int,
        candidate_window_width_scale: float = 1.0,
        tokenizer: Tokenizer = ENGLISH_TOKENIZER,
    ) -> None:
        self.text_a = text_a
        self.similarity_threshold = similarity_threshold
        self.time_threshold = time_threshold
        self.chunk_size = max(1, int(chunk_size))
        self.candidate_window_width_scale = max(
            WINDOW_MIN_SCALE, float(candidate_window_width_scale)
        )
        self.tokenizer = tokenizer
        self.last_search_end_pos = 0
        self.last_match_debug: WindowDebug | None = None

    def _build_window_plan(self, text_b_length: int) -> WindowPlan:
        """Compute the window length ranges before and after context expansion."""
        base_min_ratio = WINDOW_BASE_MIN_RATIO
        base_max_ratio = WINDOW_BASE_MAX_RATIO
        center_ratio = (base_min_ratio + base_max_ratio) / 2.0
        half_width = (
            (base_max_ratio - base_min_ratio) / 2.0 * self.candidate_window_width_scale
        )
        min_ratio = max(WINDOW_MIN_RATIO_FLOOR, center_ratio - half_width)
        max_ratio = max(min_ratio + WINDOW_MIN_RATIO_SPAN, center_ratio + half_width)

        core_min = max(1, int(text_b_length * min_ratio))
        core_max = max(core_min, int(text_b_length * max_ratio))
        core_mid = max(core_min, min(core_max, text_b_length))

        # Widen the context so a match is less likely to be clipped at either end.
        extra_length = max(
            CONTEXT_EXTENSION_MIN, int(text_b_length * CONTEXT_EXTENSION_RATIO)
        )
        text_a_length = len(self.text_a)
        opened_min = min(
            text_a_length, core_min + extra_length * CONTEXT_EXTENSION_SIDES
        )
        opened_mid = min(
            text_a_length, core_mid + extra_length * CONTEXT_EXTENSION_SIDES
        )
        opened_max = min(
            text_a_length, core_max + extra_length * CONTEXT_EXTENSION_SIDES
        )

        coarse_stride = max(1, core_mid // COARSE_STRIDE_DIVISOR)
        refine_radius = max(REFINE_MIN_RADIUS, coarse_stride * REFINE_RADIUS_FACTOR)
        length_step = max(1, (core_max - core_min) // LENGTH_STEP_DIVISOR)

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

    def _window_bounds(
        self, window_start: int, core_length: int, extra_length: int
    ) -> tuple[int, int, int]:
        """Return ``(opened_start, opened_end, core_end)`` for one candidate.

        The context window keeps a constant length at the document edges by
        sliding inward instead of being truncated. A truncated window is closer
        in length to text B, and WRatio rewards that, so the tail copy of a
        passage used to outscore an identical earlier one and could leave the
        following chunk with no search space at all.
        """
        text_len = len(self.text_a)
        core_end = min(text_len, window_start + core_length)
        opened_length = min(
            text_len, core_length + extra_length * CONTEXT_EXTENSION_SIDES
        )
        opened_start = max(0, window_start - extra_length)
        opened_end = min(text_len, core_end + extra_length)
        if opened_end - opened_start < opened_length:
            if opened_start == 0:
                opened_end = min(text_len, opened_length)
            else:
                opened_start = max(0, opened_end - opened_length)
        return opened_start, opened_end, core_end

    def _make_window(
        self, window_start: int, core_length: int, extra_length: int
    ) -> tuple[str, int]:
        opened_start, opened_end, _ = self._window_bounds(
            window_start, core_length, extra_length
        )
        return self.text_a[opened_start:opened_end], (opened_end - 1)

    def _build_length_candidates(self, plan: WindowPlan) -> list[int]:
        range_size = plan.core_max_length - plan.core_min_length
        if range_size <= EXACT_LENGTH_ENUMERATION_SPAN:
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
            COARSE_MAX_CANDIDATES,
            max(
                COARSE_MIN_CANDIDATES,
                text_a_length
                // max(
                    COARSE_SPAN_MULTIPLIER,
                    plan.core_mid_length * COARSE_CANDIDATES_PER_CORE,
                ),
            ),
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
            best_similarity * PERCENT_SCALE - REFINE_GATE_BEST_SLACK,
            self.similarity_threshold * PERCENT_SCALE - REFINE_GATE_THRESHOLD_SLACK,
            REFINE_GATE_ABSOLUTE_MIN,
        )
        if weighted_score < floor_score:
            return weighted_score / PERCENT_SCALE

        ratio_score = fuzz.ratio(text_b, window_text)
        partial_score = fuzz.partial_ratio(text_b, window_text)
        return (
            ratio_score * REFINE_WEIGHTS.ratio
            + weighted_score * REFINE_WEIGHTS.weighted
            + partial_score * REFINE_WEIGHTS.partial
        ) / PERCENT_SCALE

    def _is_token_join(self, left_index: int, right_index: int) -> bool:
        """Whether two adjacent characters belong to the same token."""
        text_len = len(self.text_a)
        if left_index < 0 or right_index >= text_len:
            return False

        tokenizer = self.tokenizer
        left_char = self.text_a[left_index]
        right_char = self.text_a[right_index]

        if tokenizer.is_word_char(left_char) and tokenizer.is_word_char(right_char):
            return True

        # Keep contractions intact: it|’s, don|’t, I|’m.
        if tokenizer.is_apostrophe(left_char) and tokenizer.is_word_char(right_char):
            left_prev = self.text_a[left_index - 1] if left_index - 1 >= 0 else ""
            return tokenizer.is_word_char(left_prev)

        if tokenizer.is_apostrophe(right_char) and tokenizer.is_word_char(left_char):
            right_next = (
                self.text_a[right_index + 1] if right_index + 1 < text_len else ""
            )
            return tokenizer.is_word_char(right_next)

        return False

    def _extend_trailing_punctuation(self, start: int, end: int) -> int:
        """Include punctuation that directly follows the end of the matched span."""
        text_len = len(self.text_a)
        if end <= start or end >= text_len:
            return end

        tokenizer = self.tokenizer
        prev_char = self.text_a[end - 1]
        if not (
            tokenizer.is_word_char(prev_char)
            or tokenizer.is_trailing_punctuation(prev_char)
        ):
            return end

        current = end
        max_scan = PUNCT_SCAN_MAX
        scanned = 0
        while current < text_len and scanned < max_scan:
            char = self.text_a[current]
            if tokenizer.is_trailing_punctuation(char):
                current += 1
                scanned += 1
                continue
            break

        return current

    def _snap_to_word_boundaries(self, start: int, end: int) -> tuple[int, int]:
        """Expand the range so that no word is cut at either boundary."""
        text_len = len(self.text_a)
        start = max(0, min(start, text_len))
        end = max(start, min(end, text_len))

        max_scan = EDGE_SCAN_MAX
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

        max_expand = max(RECOVERY_MIN_EXPAND, int(len(text_b) * RECOVERY_EXPAND_RATIO))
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
            candidate_ratio + RECOVERY_SCORE_TOLERANCE < base_ratio
            and candidate_weighted + RECOVERY_SCORE_TOLERANCE < base_weighted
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
            ratio_score * MERGE_WEIGHTS.ratio
            + weighted_score * MERGE_WEIGHTS.weighted
            + partial_score * MERGE_WEIGHTS.partial
        ) / PERCENT_SCALE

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

        # Chunks that matched *different* places concatenate into text the
        # document does not contain. Handing that back would make the controller
        # copy and paste a sentence text A never had, so only keep the concat
        # branch when the joined text really occurs in text A.
        if not contiguous_match or not concat_match or concat_match not in self.text_a:
            return (contiguous_match, contiguous_score, contiguous_last_pos)

        concat_gap = abs(len(concat_match) - len(text_b))
        contiguous_gap = abs(len(contiguous_match) - len(text_b))
        length_tolerance = max(
            MERGE_LENGTH_TOLERANCE_MIN, len(text_b) // MERGE_LENGTH_TOLERANCE_DIVISOR
        )
        prefer_contiguous = (
            contiguous_score >= concat_score - MERGE_CONTIGUOUS_SLACK
            and contiguous_gap <= concat_gap + length_tolerance
        )

        if prefer_contiguous or (
            contiguous_score > concat_score + MERGE_CONTIGUOUS_OVERRIDE
        ):
            return (contiguous_match, contiguous_score, contiguous_last_pos)

        return (concat_match, concat_score, concat_end)

    def _build_single_debug(
        self,
        text_b_length: int,
        plan: WindowPlan,
        coarse_candidates: int,
        evaluated_windows: int,
        candidate_lengths: int,
    ) -> ChunkDebug:
        return {
            "text_b_length": text_b_length,
            "core_min": plan.core_min_length,
            "core_mid": plan.core_mid_length,
            "core_max": plan.core_max_length,
            "opened_min": plan.opened_min_length,
            "opened_mid": plan.opened_mid_length,
            "opened_max": plan.opened_max_length,
            "coarse_stride": plan.coarse_stride,
            "coarse_candidates": coarse_candidates,
            "candidate_lengths": candidate_lengths,
            "evaluated_windows": evaluated_windows,
        }

    def _store_last_debug(self, chunk_debugs: list[ChunkDebug]) -> None:
        if not chunk_debugs:
            self.last_match_debug = None
            return
        pick = lambda key, fn: fn(item[key] for item in chunk_debugs)  # noqa: E731
        self.last_match_debug = WindowDebug(
            chunk_count=len(chunk_debugs),
            core_min=pick("core_min", min),
            core_max=pick("core_max", max),
            opened_min=pick("opened_min", min),
            opened_max=pick("opened_max", max),
            coarse_candidates=pick("coarse_candidates", sum),
            evaluated_windows=pick("evaluated_windows", sum),
            chunk_debugs=chunk_debugs,
        )

    def get_last_window_report(self) -> str:
        debug = self.last_match_debug
        if debug is None:
            return ""
        count = debug["chunk_count"]
        chunk_part = f", chunks: {count}" if count > 1 else ""
        before = f"{debug['core_min']}~{debug['core_max']}"
        after = f"{debug['opened_min']}~{debug['opened_max']}"
        return (
            f"Window length before expansion: {before}, "
            f"after expansion: {after}{chunk_part}, "
            f"coarse candidates: {debug['coarse_candidates']}, "
            f"refined windows: {debug['evaluated_windows']}"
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

    def _finalize_best(
        self,
        text_b: str,
        search_start_pos: int,
        best_match: str,
        best_position: int,
        best_opened_start: int,
        best_opened_end: int,
        best_core_end: int,
    ) -> tuple[str, int]:
        """Recover the true span edges, then advance the cursor past the match.

        Shared by the early-exit (perfect score) path and the normal path so both
        report the same recovered end offset.
        """
        if best_opened_start >= 0 and best_opened_end > best_opened_start:
            best_match, _, best_opened_end = self._recover_missing_edges(
                text_b,
                best_opened_start,
                best_opened_end,
            )
            best_position = best_opened_end - 1

        self._advance_search_position(
            search_start_pos,
            best_core_end,
            best_position,
        )
        return best_match, best_position

    def _find_best_match_single(
        self,
        text_b: str,
        start_from_last_pos: bool = True,
        timeout_limit: float | None = None,
    ) -> tuple[MatchResult, ChunkDebug | None]:
        """Single-chunk matching: screen candidate start points, then refine locally.

        The debug entry is ``None`` only when no window was scored at all - a
        spent budget, or nothing to search - which is how a caller tells an
        interrupted run apart from a completed one that found nothing.
        """
        start_time = time.time()
        if timeout_limit is None:
            timeout_limit = self.time_threshold

        if timeout_limit <= 0:
            return (MatchResult.miss(0.0), None)

        if not text_b or not self.text_a:
            return (MatchResult.miss(time.time() - start_time), None)

        text_b_length = len(text_b)
        plan = self._build_window_plan(text_b_length)
        candidate_lengths = self._build_length_candidates(plan)

        search_start_pos = self.last_search_end_pos if start_from_last_pos else 0

        # Exact substring: str.find is a C-level scan and returns the earliest
        # occurrence, which is the same tie-break the two-stage sweep emulates
        # with its position-sorted heap. Skip the whole coarse/refine sweep when
        # this span is a legal core window length; _recover_missing_edges keeps
        # the boundary behaviour identical to the slow path.
        if plan.core_min_length <= text_b_length <= plan.core_max_length:
            found = self.text_a.find(text_b, search_start_pos)
            if found >= 0:
                opened_start, opened_end, core_end = self._window_bounds(
                    found, text_b_length, plan.extra_length
                )
                match, _, opened_end = self._recover_missing_edges(
                    text_b, opened_start, opened_end
                )
                position = opened_end - 1
                self._advance_search_position(search_start_pos, core_end, position)
                debug = self._build_single_debug(text_b_length, plan, 1, 1, 1)
                return (
                    MatchResult(
                        match,
                        self._score_full_match_candidate(text_b, match),
                        position,
                        time.time() - start_time,
                    ),
                    debug,
                )

        coarse_starts, timed_out = self._collect_coarse_starts(
            text_b=text_b,
            search_start_pos=search_start_pos,
            plan=plan,
            start_time=start_time,
            timeout_limit=timeout_limit,
        )

        state = _WindowSearch()
        if coarse_starts and not timed_out:
            state, timed_out = self._refine_candidates(
                text_b=text_b,
                search_start_pos=search_start_pos,
                plan=plan,
                candidate_lengths=candidate_lengths,
                coarse_starts=coarse_starts,
                start_time=start_time,
                timeout_limit=timeout_limit,
            )

        search_time = time.time() - start_time
        debug_info = self._build_single_debug(
            text_b_length=text_b_length,
            plan=plan,
            coarse_candidates=len(coarse_starts),
            evaluated_windows=state.evaluated_windows,
            candidate_lengths=len(candidate_lengths),
        )
        if timed_out or not coarse_starts or state.similarity == 0.0:
            return (MatchResult.miss(search_time), debug_info)

        state.match, state.position = self._finalize_best(
            text_b,
            search_start_pos,
            state.match,
            state.position,
            state.opened_start,
            state.opened_end,
            state.core_end,
        )
        # Refine scores the window *with* its context, which reads below 1.0
        # even when the recovered span is byte-identical to text B. Score the
        # text that will actually be shown (and copied); it keeps this path and
        # the chunked one on the same scale and lets a high threshold accept an
        # exact hit.
        similarity = max(
            state.similarity,
            self._score_full_match_candidate(text_b, state.match),
        )
        result = MatchResult(
            text=state.match,
            similarity=similarity,
            end_index=state.position,
            elapsed=search_time,
        )
        return (result, debug_info)

    def _refine_candidates(
        self,
        text_b: str,
        search_start_pos: int,
        plan: WindowPlan,
        candidate_lengths: list[int],
        coarse_starts: list[int],
        start_time: float,
        timeout_limit: float,
    ) -> tuple[_WindowSearch, bool]:
        """Refine around every coarse start, reporting a timeout separately."""
        text_a_length = len(self.text_a)
        refine_step = max(1, plan.coarse_stride // REFINE_STEP_DIVISOR)
        # Bound the work per coarse start rather than across the whole run: a
        # single global counter could be spent by the first few starts and leave
        # the rest unscored, hiding a real match behind an override such as
        # min_starts = 1. The total ceiling still keeps the run finite and is
        # always large enough for every start to be visited once.
        per_start_limit = max(1, REFINE_STARTS_PER_COARSE)
        total_limit = max(
            len(coarse_starts),
            REFINE_MIN_STARTS,
            len(coarse_starts) * REFINE_STARTS_PER_COARSE,
        )
        refined_starts: set[int] = set()
        state = _WindowSearch()

        for coarse_start in coarse_starts:
            refine_start = max(search_start_pos, coarse_start - plan.refine_radius)
            refine_end = min(text_a_length - 1, coarse_start + plan.refine_radius)
            refined_here = 0
            for window_start in range(refine_start, refine_end + 1, refine_step):
                if (
                    refined_here >= per_start_limit
                    or len(refined_starts) >= total_limit
                ):
                    break
                if window_start in refined_starts:
                    continue
                if text_a_length - window_start < plan.core_min_length:
                    continue
                if self._is_timeout(start_time, timeout_limit):
                    return (state, True)

                refined_starts.add(window_start)
                refined_here += 1
                perfect, timed_out = self._score_window_at_start(
                    text_b,
                    window_start,
                    plan,
                    candidate_lengths,
                    state,
                    start_time,
                    timeout_limit,
                )
                if timed_out:
                    return (state, True)
                if perfect:
                    # A perfect score ends the search; the caller finalizes it.
                    return (state, False)

        return (state, False)

    def _score_window_at_start(
        self,
        text_b: str,
        window_start: int,
        plan: WindowPlan,
        candidate_lengths: list[int],
        state: _WindowSearch,
        start_time: float,
        timeout_limit: float,
    ) -> tuple[bool, bool]:
        """Score every candidate length at one start; report perfect / timeout."""
        text_a_length = len(self.text_a)
        for window_length in candidate_lengths:
            # A long text B has many candidate lengths, and one start alone can
            # overshoot the budget; check here too, not only between starts.
            if self._is_timeout(start_time, timeout_limit):
                return (False, True)
            if text_a_length - window_start < window_length:
                continue
            opened_start, opened_end, core_end = self._window_bounds(
                window_start, window_length, plan.extra_length
            )
            current_window = self.text_a[opened_start:opened_end]
            current_last_char_index = opened_end - 1
            similarity = self._calculate_similarity(
                text_b,
                current_window,
                state.similarity,
            )
            state.evaluated_windows += 1
            if similarity > state.similarity:
                state.similarity = similarity
                state.match = current_window
                state.position = current_last_char_index
                state.opened_start = opened_start
                state.opened_end = opened_end
                state.core_end = core_end

            if similarity >= PERFECT_SIMILARITY:
                return (True, False)
        return (False, False)

    def _walk_chunks(
        self,
        text_b_chunks: list[str],
        start_from_last_pos: bool,
        start_time: float,
    ) -> _ChunkWalk:
        """Iterate text B's chunks and record per-chunk match stats.

        Each chunk is matched independently via :meth:`_find_best_match_single`
        with the time budget that is left when the chunk begins. Between
        chunks the search cursor is backed off a little so a deep hit inside
        one chunk cannot skip past the sentence boundary that separates it
        from the next. The walk stops the moment either the budget runs out
        or a chunk fails; that ``aborted_at`` timestamp is what the caller
        turns into a canonical miss, so the merge step only ever sees a
        complete walk.
        """
        walk = _ChunkWalk(
            matched=[],
            ranges=[],
            similarities=[],
            last_end_pos=-1,
            debugs=[],
        )
        for chunk_index, chunk_text in enumerate(text_b_chunks):
            elapsed = time.time() - start_time
            remaining_time = self.time_threshold - elapsed
            if remaining_time <= 0:
                walk.aborted_at = elapsed
                return walk

            if chunk_index > 0:
                # Back off slightly so a deep hit does not skip across sentences.
                backtrack = max(
                    CHUNK_BACKTRACK_MIN, len(chunk_text) // CHUNK_BACKTRACK_DIVISOR
                )
                self.last_search_end_pos = max(0, self.last_search_end_pos - backtrack)

            use_last_pos = start_from_last_pos if chunk_index == 0 else True
            chunk_result, debug_info = self._find_best_match_single(
                chunk_text,
                use_last_pos,
                remaining_time,
            )
            if debug_info is not None:
                walk.debugs.append(debug_info)

            if not chunk_result.found or chunk_result.similarity <= 0.0:
                walk.aborted_at = time.time() - start_time
                return walk

            chunk_end_pos = chunk_result.end_index
            walk.matched.append(chunk_result.text)
            walk.similarities.append(chunk_result.similarity)
            chunk_start_pos = max(0, chunk_end_pos - len(chunk_result.text) + 1)
            walk.ranges.append((chunk_start_pos, chunk_end_pos + 1))
            walk.last_end_pos = chunk_end_pos

        return walk

    def find_best_match(
        self, text_b: str, start_from_last_pos: bool = True
    ) -> MatchResult:
        """Find the best match for text B inside text A.

        Short texts go through one single-chunk pass; longer ones are split
        and walked by :meth:`_walk_chunks`, then stitched back together by
        :meth:`_merge_chunk_matches`. The final similarity takes the better
        of the per-chunk mean and the merged span's own score, so a strong
        contiguous hit outranks an average of partials while a uniformly good
        chunk sequence still wins when the merge cannot find one.
        """
        start_time = time.time()
        self.last_match_debug = None
        if not text_b or not self.text_a:
            return MatchResult.miss(time.time() - start_time)

        chunk_size = self.chunk_size
        if len(text_b) <= chunk_size:
            result, debug_info = self._find_best_match_single(
                text_b,
                start_from_last_pos,
                self.time_threshold,
            )
            if debug_info is not None:
                self._store_last_debug([debug_info])
            return result

        text_b_chunks = [
            text_b[i : i + chunk_size] for i in range(0, len(text_b), chunk_size)
        ]
        walk = self._walk_chunks(text_b_chunks, start_from_last_pos, start_time)
        if walk.aborted_at is not None:
            self._store_last_debug(walk.debugs)
            return MatchResult.miss(walk.aborted_at)

        merged_match, merged_similarity, merged_end_pos = self._merge_chunk_matches(
            text_b,
            walk.matched,
            walk.ranges,
        )
        final_similarity = max(
            sum(walk.similarities) / len(walk.similarities),
            merged_similarity,
        )
        final_end_pos = merged_end_pos if merged_end_pos >= 0 else walk.last_end_pos

        self._store_last_debug(walk.debugs)
        return MatchResult(
            text=merged_match,
            similarity=final_similarity,
            end_index=final_end_pos,
            elapsed=time.time() - start_time,
        )


@dataclass(frozen=True)
class MatchOutcome:
    """Everything the window needs after one matching run."""

    text_b: str
    match: str
    similarity: float
    elapsed: float
    window_report: str
    found: bool


def run_match(
    text_a: str,
    text_b: str,
    similarity_threshold: float,
    time_threshold: float,
    chunk_size: int,
    window_width_scale: float,
    tokenizer: Tokenizer = ENGLISH_TOKENIZER,
) -> MatchOutcome:
    """Run one match and package the result; safe to call off the GUI thread.

    ``tokenizer`` is forwarded to the underlying :class:`TextMatcher`; the
    default is :data:`ENGLISH_TOKENIZER`. Any future CLI or HTTP front end that
    wants to swap the word policy can pass a different implementation here
    without touching Qt.
    """
    matcher = TextMatcher(
        text_a,
        similarity_threshold,
        time_threshold,
        chunk_size,
        window_width_scale,
        tokenizer=tokenizer,
    )
    result = matcher.find_best_match(text_b)
    return MatchOutcome(
        text_b=text_b,
        match=result.text.lstrip(" "),
        similarity=result.similarity,
        elapsed=result.elapsed,
        window_report=matcher.get_last_window_report(),
        found=result.found,
    )

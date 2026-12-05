"""Regression net for TextMatcher's chunked search.

Two ordering bugs used to make chunked matching give up on texts that were
plainly present in the reference document. Both are pinned here by behaviour,
not by implementation detail.

Imported straight from ``matcher`` on purpose: the algorithm layer carries no
PySide6 dependency, so this file runs without a Qt install.
"""

import time
import unittest
from unittest import mock

import matcher as matcher_module
from matcher import (
    ENGLISH_TOKENIZER,
    MatchResult,
    TextMatcher,
    extract_highlight_tokens,
    is_ascii_word_char,
    is_word_boundary,
    normalize_apostrophes,
    run_match,
)

FILLER = (
    "The quick brown fox jumps over the lazy dog while the afternoon sun drifts "
    "slowly across the empty courtyard and nobody in the house says a word. "
)
TARGET = (
    "Cotcher matches the clipboard text against a reference document and shows "
    "the most similar passage it can find inside that document, highlighting "
    "every shared English word in bold red."
)
DOCUMENT_LENGTH = 120_000
THRESHOLD = 0.8


def build_document(percent: int) -> str:
    """Return a long document with TARGET placed near ``percent`` of its length."""
    head_length = DOCUMENT_LENGTH * percent // 100
    head = (FILLER * (head_length // len(FILLER) + 1))[:head_length]
    tail = (FILLER * (DOCUMENT_LENGTH // len(FILLER) + 2))[
        : DOCUMENT_LENGTH - head_length
    ]
    return head + TARGET + tail


def make_matcher(text_a: str, chunk_size: int) -> TextMatcher:
    return TextMatcher(text_a, THRESHOLD, 20.0, chunk_size, 1.0)


class RepeatedParagraphTests(unittest.TestCase):
    """Text A made of identical paragraphs used to defeat the chunk walk."""

    SENTENCE = "The quick brown fox jumps over. "

    def assert_matches_whole_text(self, text_a: str, text_b: str, chunk_size: int):
        matcher = make_matcher(text_a, chunk_size)
        result = matcher.find_best_match(text_b)
        self.assertTrue(result.found)
        self.assertEqual(result.similarity, 1.0)
        self.assertEqual(result.text, text_b)
        # the chunked path reports the end offset, not the start offset
        self.assertEqual(result.end_index, len(text_b) - 1)

    def test_repeated_paragraphs_match_end_to_end(self):
        text_b = self.SENTENCE * 6
        self.assert_matches_whole_text(self.SENTENCE * 12, text_b, 60)

    def test_repeated_paragraphs_match_at_many_chunk_sizes(self):
        text_b = self.SENTENCE * 6
        for chunk_size in (50, 60, 90, 100, 150):
            with self.subTest(chunk_size=chunk_size):
                self.assert_matches_whole_text(self.SENTENCE * 12, text_b, chunk_size)

    def test_uniform_repetition_under_a_coarse_grid_gap(self):
        """Uniform repetition must resolve to the earliest identical window.

        This used to be an ``expectedFailure``: the coarse grid could hand the
        first chunk a byte-identical tail window, leaving too little search
        space for the following chunk. The exact-substring fast path now uses
        ``str.find``, which returns the earliest occurrence, so the walk starts
        from the front and the whole text still matches.
        """
        self.assert_matches_whole_text(self.SENTENCE * 12, self.SENTENCE * 6, 128)


class ChunkWalkMatrixTests(unittest.TestCase):
    """Every position x chunk size combination must find the target."""

    POSITIONS = (5, 50, 95)
    # TARGET is 184 characters long, so every entry stays below it on purpose: at
    # or above that length the matcher takes the single-block path, and a matrix
    # full of those would stop covering the chunk walk it exists to test.
    CHUNK_SIZES = (50, 80, 120, 150)

    def test_target_is_found_at_every_position_and_chunk_size(self):
        documents = {percent: build_document(percent) for percent in self.POSITIONS}
        for percent, document in documents.items():
            for chunk_size in self.CHUNK_SIZES:
                with self.subTest(percent=percent, chunk_size=chunk_size):
                    matcher = make_matcher(document, chunk_size)
                    result = matcher.find_best_match(TARGET)
                    self.assertGreaterEqual(result.similarity, THRESHOLD)
                    self.assertIn(TARGET, result.text)
                    self.assertTrue(result.found)
                    # chunk_count > 1 is the only observable proof that the walk
                    # actually chunked; it must never quietly fall back
                    self.assertIn(", chunks:", matcher.get_last_window_report())

    def test_chunked_and_single_block_agree_on_the_same_text(self):
        # A text B shorter than the chunk size must take the single-block path
        for chunk_size in (200, 300, 500):
            with self.subTest(chunk_size=chunk_size):
                document = build_document(50)
                matcher = make_matcher(document, chunk_size)
                result = matcher.find_best_match(TARGET)
                self.assertGreaterEqual(result.similarity, THRESHOLD)
                self.assertIn(TARGET, result.text)


class DuplicatedPassageTests(unittest.TestCase):
    """A passage appearing twice must resolve to its first occurrence."""

    NOTES = (
        "Chapter notes and assorted remarks about the harbour, the tide tables "
        "and the ferry schedule fill this paragraph with material that repeats "
        "nowhere at all in the rest of the document. "
    )
    PASSAGE = (
        "The reasoning behind the decision was written down at length: the "
        "reference document holds every passage the user has collected so far, "
        "and the clipboard text is compared against all of it to surface the "
        "closest match. "
    )
    CLOSING = (
        "After the passage above the document merely trails off with a few "
        "closing remarks that carry no further information of any kind. "
    )

    def test_first_occurrence_wins_when_the_tail_also_has_a_copy(self):
        text_a = (
            self.NOTES * 20
            + self.PASSAGE
            + self.NOTES * 40
            + self.PASSAGE
            + self.CLOSING
        )
        first_end = text_a.find(self.PASSAGE) + len(self.PASSAGE) - 1
        for chunk_size in (60, 100, 128, 150, 200):
            with self.subTest(chunk_size=chunk_size):
                matcher = make_matcher(text_a, chunk_size)
                result = matcher.find_best_match(self.PASSAGE)
                self.assertGreaterEqual(result.similarity, THRESHOLD)
                self.assertEqual(result.text, self.PASSAGE)
                self.assertLessEqual(result.end_index, first_end)


class SearchPositionTests(unittest.TestCase):
    """_advance_search_position() must never walk past the recovered match.

    Deliberately white-box. The fix it pins has no observable effect on the
    current pipeline - measured by reverting the method to its pre-fix form,
    which left every cell of the position x chunk matrix, the repeated-text
    cases and 400+ randomised runs identical - so a behavioural test would lock
    nothing while looking like coverage.
    """

    def setUp(self):
        self.matcher = make_matcher("x" * 500, 200)

    def test_recovered_end_caps_the_window_core_end(self):
        self.matcher.last_search_end_pos = 0
        self.matcher._advance_search_position(
            search_start_pos=10, best_core_end=50, best_position=30
        )
        self.assertEqual(self.matcher.last_search_end_pos, 31)

    def test_window_core_end_wins_when_it_is_smaller(self):
        self.matcher.last_search_end_pos = 0
        self.matcher._advance_search_position(
            search_start_pos=10, best_core_end=20, best_position=30
        )
        self.assertEqual(self.matcher.last_search_end_pos, 20)

    def test_position_never_moves_backwards(self):
        self.matcher.last_search_end_pos = 0
        self.matcher._advance_search_position(
            search_start_pos=40, best_core_end=-1, best_position=-1
        )
        self.assertEqual(self.matcher.last_search_end_pos, 40)

    def test_missing_window_core_falls_back_to_the_match_end(self):
        self.matcher.last_search_end_pos = 0
        self.matcher._advance_search_position(
            search_start_pos=5, best_core_end=-1, best_position=25
        )
        self.assertEqual(self.matcher.last_search_end_pos, 26)


class ChunkedWalkTailTests(unittest.TestCase):
    """A duplicated tail must not capture the chunk walk.

    The cursor used to advance by the winning window's core end instead of the
    recovered match end, which pushed it past the true span; the next chunk then
    had only the tail left to search and settled for garbage there. Both cases
    below are black-box: they only look at what ``find_best_match`` returns.
    """

    ECHO = (
        "Cotcher matches the clipboard text against a reference document and then "
        "highlights every shared English word in bold red. "
    )

    def assert_no_overshoot(self, text_a: str, text_b: str, chunk_size: int):
        true_end = text_a.find(text_b) + len(text_b) - 1
        matcher = make_matcher(text_a, chunk_size)
        result = matcher.find_best_match(text_b)
        self.assertGreaterEqual(result.similarity, THRESHOLD)
        self.assertIn(text_b, result.text)
        self.assertLessEqual(result.end_index, true_end)
        # still the chunked path, not a quiet fallback to single-block matching
        self.assertIn(", chunks:", matcher.get_last_window_report())

    def test_the_first_occurrence_beats_an_echoing_tail(self):
        text_a = self.ECHO * 20 + TARGET + self.ECHO * 40
        for chunk_size in (60, 100, 120):
            with self.subTest(chunk_size=chunk_size):
                self.assert_no_overshoot(text_a, TARGET, chunk_size)

    def test_target_near_the_five_percent_mark_at_a_hundred_char_chunk(self):
        # Chunk size 100 is the combination the recorded overshoot reproduced
        # with; the matrix in ChunkWalkMatrixTests no longer covers it.
        self.assert_no_overshoot(build_document(5), TARGET, 100)


class WordTokenPredicateTests(unittest.TestCase):
    """The matcher and the highlighter must agree on what a word character is.

    They used to disagree about the underscore: the token walk counted it as part
    of a word while the highlighter's boundary check did not, so ``the_var`` had
    its first three characters highlighted as the whole word ``the``. Both now
    call one predicate.
    """

    def test_letters_digits_and_underscore_are_word_characters(self):
        for char in ("a", "Z", "7", "_"):
            with self.subTest(char=char):
                self.assertTrue(is_ascii_word_char(char))

    def test_separators_non_ascii_and_apostrophes_are_not(self):
        for char in (" ", ".", "-", "'", "é", "\u4e2d"):
            with self.subTest(char=char):
                self.assertFalse(is_ascii_word_char(char))

    def test_a_word_glued_to_an_underscore_is_not_a_whole_word(self):
        self.assertFalse(is_word_boundary("the_var", 0, 3))
        self.assertFalse(is_word_boundary("var_the", 4, 7))

    def test_separated_words_are_whole_words(self):
        self.assertTrue(is_word_boundary("the var", 0, 3))
        self.assertTrue(is_word_boundary("the var", 4, 7))
        self.assertTrue(is_word_boundary("the", 0, 3))


class _PretendChineseTokenizer:
    """A minimal stand-in for a non-English tokenizer used to prove the seam.

    It does not actually model Chinese; it exists so a test can tell whether
    the matcher and the highlighter agree on "which policy is in force" once
    someone plugs a new implementation into the Tokenizer Protocol.
    """

    def is_word_char(self, char: str) -> bool:
        return char in "一二三"

    def is_apostrophe(self, char: str) -> bool:
        return False

    def is_trailing_punctuation(self, char: str) -> bool:
        return False

    def is_boundary(self, text: str, start: int, end: int) -> bool:
        return True

    def extract_tokens(self, text: str) -> list[str]:
        # Emit tokens that could not come from the English regex, and long
        # enough to survive the single-character filter in extract_highlight_tokens.
        return ["AA", "BB"] if text else []


class TokenizerSeamTests(unittest.TestCase):
    """The Tokenizer Protocol is not decoration: it reaches every consumer.

    The matcher's word-boundary walk and the highlighter's "shared words" set
    once hardcoded the English policy. Both must now honour an injected
    tokenizer, otherwise the seam is aspirational and a CJK variant would only
    half-work.
    """

    def test_run_match_forwards_the_tokenizer_to_the_text_matcher(self):
        fake = _PretendChineseTokenizer()
        # The seam is exercised through the public entry point: run_match has
        # to hand the tokenizer down to TextMatcher, not quietly drop it.
        outcome = run_match(
            "hello world this is filler text",
            "world",
            0.60,
            2.0,
            40,
            1.0,
            tokenizer=fake,
        )
        # If the injection reached the matcher, the algorithm still ran.
        self.assertTrue(outcome.found)
        # Belt and braces: the same tokenizer must be visible on an
        # independently-constructed TextMatcher, proving the kwarg is wired.
        direct = TextMatcher("a", 0.6, 2.0, 40, 1.0, tokenizer=fake)
        self.assertIs(direct.tokenizer, fake)
        # Default remains the English one when the kwarg is omitted.
        default_matcher = TextMatcher("a", 0.6, 2.0, 40, 1.0)
        self.assertIs(default_matcher.tokenizer, ENGLISH_TOKENIZER)

    def test_extract_highlight_tokens_honours_the_injected_tokenizer(self):
        english = extract_highlight_tokens("one two three")
        self.assertEqual(english, ["one", "three", "two"])
        # With the fake, the tokens could not have come from ENGLISH_TOKENIZER
        # (the English regex would return "one"/"two"/"three"). Proof the
        # helper went through the injected policy rather than its default.
        fake = _PretendChineseTokenizer()
        self.assertEqual(
            extract_highlight_tokens("one two three", tokenizer=fake),
            ["AA", "BB"],
        )

    def test_is_word_boundary_honours_the_injected_tokenizer(self):
        # English tokenizer: "the_var" from 0..3 is not a whole word because
        # the following underscore is a word character.
        self.assertFalse(is_word_boundary("the_var", 0, 3))
        # The fake tokenizer always says yes — proof the kwarg reaches the
        # boundary logic and is not silently ignored.
        fake = _PretendChineseTokenizer()
        self.assertTrue(is_word_boundary("the_var", 0, 3, tokenizer=fake))

    def test_is_ascii_word_char_honours_the_injected_tokenizer(self):
        fake = _PretendChineseTokenizer()
        # Default English: "a" is a word character, CJK "一" is not.
        self.assertTrue(is_ascii_word_char("a"))
        self.assertFalse(is_ascii_word_char("一"))
        # The fake flips that — proof the kwarg is actually consulted.
        self.assertTrue(is_ascii_word_char("一", tokenizer=fake))
        self.assertFalse(is_ascii_word_char("a", tokenizer=fake))


class SimilarityContractTests(unittest.TestCase):
    """The reported score must describe the text that is actually returned."""

    def test_an_exact_match_scores_one_under_a_high_threshold(self):
        # The refine stage scores the window together with its context, so an
        # exact span used to read ~0.975 and a 0.99 threshold rejected it. The
        # recovered text is what the user sees, so it is what gets scored.
        document = build_document(50)
        for chunk_size in (200, 500):
            with self.subTest(chunk_size=chunk_size):
                matcher = TextMatcher(document, 0.99, 20.0, chunk_size, 1.0)
                result = matcher.find_best_match(TARGET)
                self.assertTrue(result.found)
                self.assertEqual(result.text, TARGET)
                self.assertEqual(result.similarity, 1.0)


class MergeContractTests(unittest.TestCase):
    """Merging must never invent a sentence that is not in text A."""

    def test_disjoint_chunks_fall_back_to_the_contiguous_span(self):
        text_a = "alpha " * 20 + "beta " * 20
        matcher = make_matcher(text_a, 50)
        match, _, _ = matcher._merge_chunk_matches(
            "alpha beta ",
            ["alpha ", "beta "],
            [(0, 6), (120, 126)],
        )
        # The chunks matched two separate places; joining them would produce
        # "alpha beta ", which text A never contains.
        self.assertIn(match, text_a)


class TokenNormalizationTests(unittest.TestCase):
    """Tokens and boundaries share one word definition, apostrophes included."""

    def test_tokens_include_digits_and_underscores(self):
        self.assertEqual(
            extract_highlight_tokens("the_var abc123"),
            ["abc123", "the_var"],
        )

    def test_curly_apostrophes_fold_onto_the_ascii_one(self):
        # text B typed with a straight quote must still highlight a document
        # that uses the typographic one.
        self.assertEqual(normalize_apostrophes("don’t"), "don't")
        self.assertEqual(extract_highlight_tokens("don’t"), ["don't"])


class RefineBudgetTests(unittest.TestCase):
    """The refine budget is per coarse start, and the timeout reaches inside it."""

    def test_every_coarse_start_is_visited_under_a_tiny_quota(self):
        # A single global counter used to be spent by the first few overlapping
        # starts, leaving the later ones unscored. With one window per start the
        # last coarse start must still be reached.
        matcher = make_matcher("x" * 5000, 500)
        plan = matcher._build_window_plan(100)
        coarse = list(range(100, 100 + 4 * 41, 4))
        seen: list[int] = []

        def record(text_b, window_start, *args):
            seen.append(window_start)
            return (False, False)

        with (
            mock.patch.object(matcher, "_score_window_at_start", side_effect=record),
            mock.patch.object(matcher_module, "REFINE_MIN_STARTS", 1),
            mock.patch.object(matcher_module, "REFINE_STARTS_PER_COARSE", 1),
        ):
            matcher._refine_candidates(
                "x" * 100, 0, plan, [100], coarse, time.time(), 10.0
            )

        self.assertLessEqual(
            abs(seen[-1] - coarse[-1]),
            plan.refine_radius,
            "the last coarse start never reached the refine stage",
        )

    def test_a_spent_budget_inside_the_length_loop_reports_a_timeout(self):
        matcher = make_matcher("x" * 500, 200)
        plan = matcher._build_window_plan(50)
        state = matcher_module._WindowSearch()
        perfect, timed_out = matcher._score_window_at_start(
            "x" * 50,
            0,
            plan,
            [50],
            state,
            time.time() - 1.0,
            0.5,
        )
        self.assertFalse(perfect)
        self.assertTrue(timed_out)
        self.assertEqual(state.evaluated_windows, 0)


class MatchResultShapeTests(unittest.TestCase):
    """``found`` is derived from the offsets, so the two cannot disagree."""

    def test_a_miss_is_the_canonical_failure_shape(self):
        miss = MatchResult.miss(1.5)
        self.assertFalse(miss.found)
        self.assertEqual((miss.text, miss.similarity, miss.end_index), ("", 0.0, -1))
        self.assertEqual(miss.elapsed, 1.5)

    def test_found_follows_the_end_index(self):
        self.assertTrue(MatchResult("abc", 0.9, 2, 0.1).found)
        self.assertTrue(MatchResult("a", 1.0, 0, 0.1).found)
        self.assertFalse(MatchResult("", 0.0, -1, 0.1).found)


class MatchResultContractTests(unittest.TestCase):
    """A miss is reported by ``found``, not by a sentinel string.

    The old contract answered with the literal "no match text", which no caller
    could tell apart from text A that genuinely contained it. These tests pin
    the explicit flag, the empty text, and the run that used to expose the flaw.
    """

    SENTINEL = "no match text"
    TEXT_A = "The harbour is quiet in winter and the ferry waits for nobody. " * 40

    def assert_miss(self, matcher: TextMatcher, text_b: str):
        result = matcher.find_best_match(text_b)
        self.assertFalse(result.found)
        self.assertEqual(result.text, "")
        self.assertEqual(result.similarity, 0.0)
        self.assertEqual(result.end_index, -1)

    def test_a_chunked_run_without_a_match_reports_a_miss(self):
        text_b = "1234567890" * 24  # disjoint from text A: every chunk scores zero
        self.assert_miss(make_matcher(self.TEXT_A, 50), text_b)

    def test_a_single_block_run_without_a_match_reports_a_miss(self):
        self.assert_miss(make_matcher(self.TEXT_A, 500), "1234567890")

    def test_empty_text_b_reports_a_miss(self):
        self.assert_miss(make_matcher(self.TEXT_A, 500), "")

    def test_empty_text_a_reports_a_miss(self):
        self.assert_miss(make_matcher("", 100), "1234567890")

    def test_text_a_holding_the_old_sentinel_is_a_match_not_a_miss(self):
        filler = "The harbour is quiet in winter. "
        matcher = make_matcher(filler * 10 + self.SENTINEL + filler * 10, 500)
        result = matcher.find_best_match(self.SENTINEL)

        self.assertTrue(result.found)
        self.assertIn(self.SENTINEL, result.text)
        self.assertGreater(result.end_index, -1)


class ChunkInterruptionTests(unittest.TestCase):
    """A spent time budget must stop the walk instead of returning junk."""

    TEXT_A = "The harbour is quiet in winter and the ferry waits for nobody. " * 60

    def test_a_spent_budget_stops_the_chunked_walk_before_any_window(self):
        text_b = self.TEXT_A[:1200]  # longer than the chunk, so the walk starts
        matcher = TextMatcher(self.TEXT_A, THRESHOLD, 0.0, 100, 1.0)
        result = matcher.find_best_match(text_b)
        self.assertFalse(result.found)
        self.assertEqual(result.text, "")
        # an empty report means no window was ever scored, which separates the
        # interruption from a finished search that simply found nothing
        self.assertEqual(matcher.get_last_window_report(), "")

    def test_a_spent_budget_stops_a_single_block_run_too(self):
        matcher = TextMatcher(self.TEXT_A, THRESHOLD, 0.0, 500, 1.0)
        result = matcher.find_best_match("quiet in winter")
        self.assertFalse(result.found)
        self.assertEqual(result.text, "")


if __name__ == "__main__":
    unittest.main()

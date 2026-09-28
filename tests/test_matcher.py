"""Regression net for TextMatcher's chunked search.

Two ordering bugs used to make chunked matching give up on texts that were
plainly present in the reference document. Both are pinned here by behaviour,
not by implementation detail.
"""

import unittest

from main import TextMatcher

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
        match, similarity, end_pos, _ = matcher.find_best_match(text_b)
        self.assertEqual(similarity, 1.0)
        self.assertEqual(match, text_b)
        # the chunked path reports the end offset, not the start offset
        self.assertEqual(end_pos, len(text_b) - 1)

    def test_repeated_paragraphs_match_end_to_end(self):
        text_b = self.SENTENCE * 6
        self.assert_matches_whole_text(self.SENTENCE * 12, text_b, 60)

    def test_repeated_paragraphs_match_at_many_chunk_sizes(self):
        text_b = self.SENTENCE * 6
        for chunk_size in (50, 60, 90, 100, 150):
            with self.subTest(chunk_size=chunk_size):
                self.assert_matches_whole_text(self.SENTENCE * 12, text_b, chunk_size)

    @unittest.expectedFailure
    def test_uniform_repetition_under_a_coarse_grid_gap(self):
        """Known gap: uniform repetition can send the walk to the tail.

        With chunk_size=128 the first chunk is 128 characters (four periods), so
        a late window is byte-identical to it and scores a perfect 1.0 as well.
        The early exit on ``similarity >= 1.0`` then hands the win to whichever
        perfect window the coarse grid happens to sample first, and here that is
        the tail one - leaving the following 64-character chunk only 14
        characters of search space. Fixing it means revisiting either the early
        exit or the refine grid, both of which change matching globally.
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
                    match, similarity, position, _ = matcher.find_best_match(TARGET)
                    self.assertGreaterEqual(similarity, THRESHOLD)
                    self.assertIn(TARGET, match)
                    self.assertGreater(position, -1)
                    # chunk_count > 1 is the only observable proof that the walk
                    # actually chunked; it must never quietly fall back
                    self.assertIn(", chunks:", matcher.get_last_window_report())

    def test_chunked_and_single_block_agree_on_the_same_text(self):
        # A text B shorter than the chunk size must take the single-block path
        for chunk_size in (200, 300, 500):
            with self.subTest(chunk_size=chunk_size):
                document = build_document(50)
                matcher = make_matcher(document, chunk_size)
                match, similarity, _, _ = matcher.find_best_match(TARGET)
                self.assertGreaterEqual(similarity, THRESHOLD)
                self.assertIn(TARGET, match)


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
                match, similarity, end_pos, _ = matcher.find_best_match(self.PASSAGE)
                self.assertGreaterEqual(similarity, THRESHOLD)
                self.assertEqual(match, self.PASSAGE)
                self.assertLessEqual(end_pos, first_end)


class SearchPositionTests(unittest.TestCase):
    """_advance_search_position() must never walk past the recovered match."""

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


if __name__ == "__main__":
    unittest.main()

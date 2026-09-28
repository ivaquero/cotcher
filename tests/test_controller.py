"""Regression net for the match controller: status wording and side effects.

Imported straight from ``controller`` / ``matcher`` on purpose: neither carries a
PySide6 dependency, so the four status lines and the copy/paste branches can be
pinned without an application object or an event loop.
"""

import unittest

from controller import NO_MATCH_RESULT_TEXT, MatchController
from matcher import MatchOutcome

MATCH = "The reference document holds every passage the user has collected."
TIME = 0.5
SUFFIX = ", Time: 0.500s"


class Recorder:
    """Stands in for the two window actions the controller has to call out to."""

    def __init__(self, paste_result: bool = True) -> None:
        self.copied: list[str] = []
        self.pastes = 0
        self.paste_result = paste_result

    def copy(self, text: str) -> None:
        self.copied.append(text)

    def paste(self) -> bool:
        self.pastes += 1
        return self.paste_result


def make_outcome(
    match: str = MATCH,
    similarity: float = 1.0,
    window_report: str = "",
    found: bool = True,
) -> MatchOutcome:
    return MatchOutcome(
        text_b="text b",
        match=match,
        similarity=similarity,
        elapsed=TIME,
        window_report=window_report,
        found=found,
    )


class MatchControllerTests(unittest.TestCase):
    """The four "match successful" wordings and what each of them copies."""

    def present(self, outcome: MatchOutcome, recorder: Recorder, **kwargs):
        controller = MatchController()
        threshold = kwargs.pop("threshold", 0.8)
        auto_paste = kwargs.pop("auto_paste", False)
        self.assertEqual(kwargs, {})
        return controller.present(
            outcome,
            threshold,
            auto_paste,
            copy_text=recorder.copy,
            paste=recorder.paste,
        )

    def test_a_result_with_auto_paste_off_is_copied_and_says_so(self):
        recorder = Recorder()
        presentation = self.present(make_outcome(), recorder)

        self.assertTrue(presentation.matched)
        self.assertEqual(presentation.result_text, MATCH)
        self.assertEqual(recorder.copied, [MATCH])
        self.assertEqual(recorder.pastes, 0)
        self.assertEqual(
            presentation.status_text,
            "Status: Match successful! Auto-copied to clipboard. "
            f"Similarity: 1.000{SUFFIX}",
        )

    def test_a_successful_auto_paste_is_named_in_the_status(self):
        recorder = Recorder(paste_result=True)
        presentation = self.present(make_outcome(), recorder, auto_paste=True)

        self.assertEqual(recorder.pastes, 1)
        self.assertEqual(
            presentation.status_text,
            "Status: Match successful! Auto-copied and auto-pasted. "
            f"Similarity: 1.000{SUFFIX}",
        )

    def test_a_failed_auto_paste_is_named_in_the_status(self):
        recorder = Recorder(paste_result=False)
        presentation = self.present(make_outcome(), recorder, auto_paste=True)

        self.assertEqual(recorder.pastes, 1)
        self.assertEqual(
            presentation.status_text,
            "Status: Match successful! Auto-copied; auto-paste failed/unsupported. "
            f"Similarity: 1.000{SUFFIX}",
        )

    def test_an_empty_match_is_neither_copied_nor_pasted(self):
        recorder = Recorder()
        presentation = self.present(make_outcome(match=""), recorder, auto_paste=True)

        self.assertTrue(presentation.matched)
        self.assertEqual(presentation.result_text, "")
        self.assertEqual(recorder.copied, [])
        self.assertEqual(recorder.pastes, 0)
        self.assertEqual(
            presentation.status_text,
            f"Status: Match successful! Similarity: 1.000{SUFFIX}",
        )

    def test_the_window_report_is_appended_to_the_status(self):
        recorder = Recorder()
        report = "Window length before expansion: 27~216, chunks: 2"
        presentation = self.present(make_outcome(window_report=report), recorder)

        self.assertTrue(presentation.status_text.endswith(f" | {report}"))

    def test_the_threshold_is_inclusive(self):
        recorder = Recorder()
        presentation = self.present(
            make_outcome(similarity=0.8), recorder, threshold=0.8
        )

        self.assertTrue(presentation.matched)

    def test_a_result_below_the_threshold_is_not_shared(self):
        recorder = Recorder()
        presentation = self.present(
            make_outcome(similarity=0.4), recorder, threshold=0.8, auto_paste=True
        )

        self.assertFalse(presentation.matched)
        self.assertEqual(presentation.result_text, NO_MATCH_RESULT_TEXT)
        self.assertEqual(recorder.copied, [])
        self.assertEqual(recorder.pastes, 0)
        self.assertEqual(
            presentation.status_text,
            f"Status: No match found. Best similarity: 0.400{SUFFIX}",
        )

    def test_a_miss_is_not_a_match_even_at_a_perfect_similarity(self):
        """``found`` decides, not the score: a miss never shares anything."""
        recorder = Recorder()
        presentation = self.present(
            make_outcome(similarity=1.0, found=False), recorder, auto_paste=True
        )

        self.assertFalse(presentation.matched)
        self.assertEqual(presentation.result_text, NO_MATCH_RESULT_TEXT)
        self.assertEqual(recorder.copied, [])
        self.assertEqual(recorder.pastes, 0)


class MatchControllerLifetimeTests(unittest.TestCase):
    """The controller must not keep anything from the window.

    A bound method stored on it would make ``window -> controller -> window`` a
    reference cycle, and a cycle changes when Qt destroys the window: measured
    with the entry-point probe, the window stops being collectable as soon as
    ``main()`` returns. White-box on purpose - ``vars`` is the whole invariant.
    """

    def test_it_holds_no_state(self):
        self.assertEqual(vars(MatchController()), {})

    def test_it_can_be_built_without_anything_from_the_window(self):
        self.assertIsInstance(MatchController(), MatchController)


if __name__ == "__main__":
    unittest.main()

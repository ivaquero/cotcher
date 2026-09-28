"""Policy between a finished match and the window: decide, act, then describe.

The window used to fold the whole decision into one long method - which of the
four status lines to show, whether the result cleared the threshold, whether to
highlight, whether to copy, whether to paste. None of that is widget work, so it
lives here and the window renders what comes back.

This module imports no Qt. The two actions that do need the window - writing
text C to the clipboard and injecting a paste - arrive with each call instead of
being kept here, so the controller never holds a reference back to the window;
that is also what makes it testable without an event loop.
"""

from collections.abc import Callable
from dataclasses import dataclass

from matcher import MatchOutcome

NO_MATCH_RESULT_TEXT = "No sufficiently similar match found"


@dataclass(frozen=True)
class MatchPresentation:
    """A finished match reduced to what the window has to render.

    ``result_text`` replaces the whole result pane, ``status_text`` replaces the
    status bar, and ``matched`` says whether the result pane should also be
    highlighted.
    """

    matched: bool
    result_text: str
    status_text: str


class MatchController:
    """Turns one MatchOutcome into a presentation, driving the side effects."""

    def present(
        self,
        outcome: MatchOutcome,
        similarity_threshold: float,
        auto_paste_enabled: bool,
        copy_text: Callable[[str], None],
        paste: Callable[[], bool],
    ) -> MatchPresentation:
        """Judge the outcome, share the result, and describe both.

        ``copy_text`` writes text C to the clipboard with the self-copy echo
        suppressed, and ``paste`` injects a paste and reports whether it worked.
        Both come from the window, which owns the clipboard monitor.
        """
        if not outcome.found or outcome.similarity < similarity_threshold:
            return MatchPresentation(
                matched=False,
                result_text=NO_MATCH_RESULT_TEXT,
                status_text=self._status_line(
                    "No match found.",
                    f"Best similarity: {outcome.similarity:.3f}",
                    outcome,
                ),
            )

        headline = "Match successful!" + self._share(
            outcome,
            auto_paste_enabled,
            copy_text,
            paste,
        )
        return MatchPresentation(
            matched=True,
            result_text=outcome.match,
            status_text=self._status_line(
                headline,
                f"Similarity: {outcome.similarity:.3f}",
                outcome,
            ),
        )

    @staticmethod
    def _share(
        outcome: MatchOutcome,
        auto_paste_enabled: bool,
        copy_text: Callable[[str], None],
        paste: Callable[[], bool],
    ) -> str:
        """Copy text C, optionally paste it, and say which of the three it was."""
        if not outcome.match:
            # Nothing worth sharing: leave the bare "Match successful!" headline.
            return ""

        copy_text(outcome.match)
        if not auto_paste_enabled:
            return " Auto-copied to clipboard."
        if paste():
            return " Auto-copied and auto-pasted."
        return " Auto-copied; auto-paste failed/unsupported."

    @staticmethod
    def _status_line(headline: str, similarity: str, outcome: MatchOutcome) -> str:
        """Compose the status bar, appending the window report when there is one.

        The similarity clause differs by branch - a miss reads "Best similarity"
        while a hit reads "Similarity" - so the caller spells it out.
        """
        line = f"Status: {headline} {similarity}, Time: {outcome.elapsed:.3f}s"
        if outcome.window_report:
            return f"{line} | {outcome.window_report}"
        return line

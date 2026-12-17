"""Generate cross-language contract fixtures for the C++ matcher port.

Runs the Python TextMatcher over a fixed case list and writes
tests/fixtures/contract.toml. The C++ suite replays the same cases and must
reproduce found / similarity / end_index / match / window_report exactly
(elapsed is machine-dependent and excluded).

Regenerate with:  python tools/gen_contract_fixtures.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from matcher import TextMatcher  # noqa: E402

FILLER = (
    "The quick brown fox jumps over the lazy dog while the afternoon sun drifts "
    "slowly across the empty courtyard and nobody in the house says a word. "
)
TARGET = (
    "Cotcher matches the clipboard text against a reference document and shows "
    "the most similar passage it can find inside that document, highlighting "
    "every shared English word in bold red."
)
SENTENCE = "The quick brown fox jumps over. "
HARBOUR = "The harbour is quiet in winter and the ferry waits for nobody. "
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
ECHO = (
    "Cotcher matches the clipboard text against a reference document and then "
    "highlights every shared English word in bold red. "
)


def build_document(percent: int, length: int) -> str:
    head_length = length * percent // 100
    head = (FILLER * (head_length // len(FILLER) + 1))[:head_length]
    tail = (FILLER * (length // len(FILLER) + 2))[: length - head_length]
    return head + TARGET + tail


def q(text: str) -> str:
    # json.dumps with ensure_ascii=False is a valid TOML basic string: the
    # escape sets agree, and raw Unicode is legal in TOML.
    return json.dumps(text, ensure_ascii=False)


CASES = []


def add(name, text_a, text_b, *, threshold=0.8, chunk=100, scale=1.0, from_last=True):
    CASES.append(
        {
            "name": name,
            "text_a": text_a,
            "text_b": text_b,
            "similarity_threshold": threshold,
            "time_threshold": 20.0,
            "chunk_size": chunk,
            "window_width_scale": scale,
            "start_from_last_pos": from_last,
        }
    )


def add_doc(name, percent, length, text_b, **kwargs):
    CASES.append(
        {
            "name": name,
            "doc_percent": percent,
            "doc_length": length,
            "text_b": text_b,
            "similarity_threshold": kwargs.get("threshold", 0.8),
            "time_threshold": 20.0,
            "chunk_size": kwargs.get("chunk", 100),
            "window_width_scale": kwargs.get("scale", 1.0),
            "start_from_last_pos": kwargs.get("from_last", True),
        }
    )


# Exact and near-exact single-block behaviour.
add("exact-small", "hello world", "hello world")
add("exact-high-threshold", "a " * 50 + "hello world" + " b " * 50, "hello world", threshold=0.99)
add("case-difference", "Hello World", "hello world")
add("typo-fuzzy", "the quick brown fox jumps over the lazy dog", "the quikc brown fox jumps over the lazy dog")
add("empty-b", "some reference text", "")
add("empty-a", "", "some query")
add("disjoint-single", HARBOUR * 10, "1234567890", chunk=500)
add("sentinel-is-a-match", "filler. " * 10 + "no match text" + " filler." * 10, "no match text", chunk=500)
add("contraction-and-punct", "He said don't go! Then he left.", "don't go!", chunk=500)
add("underscore-token", "call the_var now and see", "the_var", chunk=500)
add("leading-spaces-lstrip", "alpha beta gamma", " beta", chunk=500)

# Chunked walks over generated documents.
for percent in (5, 50, 95):
    for chunk in (50, 80, 120, 150):
        add_doc(f"matrix-p{percent}-c{chunk}", percent, 20000, TARGET, chunk=chunk)
for chunk in (200, 500):
    add_doc(f"single-block-c{chunk}", 50, 20000, TARGET, chunk=chunk, threshold=0.99)
for scale in (0.5, 2.0):
    add_doc(f"width-scale-{scale}", 50, 20000, TARGET, chunk=100, scale=scale)
add_doc("from-last-false", 50, 20000, TARGET, chunk=100, from_last=False)

# Repetition and duplicate-passage tie-breaks.
for chunk in (60, 128):
    add(f"repeated-c{chunk}", SENTENCE * 12, SENTENCE * 6, chunk=chunk)
for chunk in (60, 100, 200):
    add(
        f"duplicate-passage-c{chunk}",
        NOTES * 20 + PASSAGE + NOTES * 40 + PASSAGE + CLOSING,
        PASSAGE,
        chunk=chunk,
    )
for chunk in (60, 100, 120):
    add(f"echoing-tail-c{chunk}", ECHO * 20 + TARGET + ECHO * 40, TARGET, chunk=chunk)

# Misses.
add("disjoint-chunked", HARBOUR * 40, "1234567890" * 24, chunk=50)
add("no-match-text", HARBOUR * 40, "completely unrelated vocabulary here", chunk=500)


def main() -> None:
    lines = [
        "# Generated by tools/gen_contract_fixtures.py; do not edit by hand.",
        "# The C++ matcher must reproduce every expected field exactly.",
        "",
        "[constants]",
        f"filler = {q(FILLER)}",
        f"target = {q(TARGET)}",
        "",
    ]
    for case in CASES:
        if "doc_percent" in case:
            text_a = build_document(case["doc_percent"], case["doc_length"])
        else:
            text_a = case["text_a"]
        matcher = TextMatcher(
            text_a,
            case["similarity_threshold"],
            case["time_threshold"],
            case["chunk_size"],
            case["window_width_scale"],
        )
        result = matcher.find_best_match(case["text_b"], case["start_from_last_pos"])
        report = matcher.get_last_window_report()

        lines.append("[[case]]")
        lines.append(f"name = {q(case['name'])}")
        if "doc_percent" in case:
            lines.append(f"doc_percent = {case['doc_percent']}")
            lines.append(f"doc_length = {case['doc_length']}")
        else:
            lines.append(f"text_a = {q(text_a)}")
        lines.append(f"text_b = {q(case['text_b'])}")
        lines.append(f"similarity_threshold = {case['similarity_threshold']}")
        lines.append(f"time_threshold = {case['time_threshold']}")
        lines.append(f"chunk_size = {case['chunk_size']}")
        lines.append(f"window_width_scale = {case['window_width_scale']}")
        lines.append(f"start_from_last_pos = {str(case['start_from_last_pos']).lower()}")
        lines.append(f"expected_found = {str(result.found).lower()}")
        lines.append(f"expected_similarity = {result.similarity!r}")
        lines.append(f"expected_end_index = {result.end_index}")
        lines.append(f"expected_match = {q(result.text)}")
        lines.append(f"expected_report = {q(report)}")
        lines.append("")

    out = ROOT / "tests" / "fixtures" / "contract.toml"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {len(CASES)} cases to {out}")


if __name__ == "__main__":
    main()
# Cotcher — Design

Algorithm reference: the problem being solved, the design philosophy behind the matcher,
the search pipeline, and the algorithm itself. Engineering concerns — module layout,
threading, clipboard and paste handling, UI, configuration and tests — live in
[development.md](development.md). For installation and usage, start with the
[README](../README.md).

中文版本：[design.zh.md](design.zh.md)；开发文档中文版：[development.zh.md](development.zh.md).

## Contents

- [1. Problem and scope](#1-problem-and-scope)
- [2. Algorithm design philosophy](#2-algorithm-design-philosophy)
- [3. Algorithm pipeline](#3-algorithm-pipeline)
- [4. Matching algorithm](#4-matching-algorithm)
- [5. Known boundaries](#5-known-boundaries)

## 1. Problem and scope

The matcher solves a **local approximate-match problem**, not document alignment: given a
large, mostly static reference text A and a short, user-copied text B, return the span C of A
that best corresponds to B. Inputs are Unicode strings (`std::u32string`); the output is a
`MatchResult` carrying C, its similarity, the end index in A, and elapsed time.

Two constraints shape every algorithm choice: C must be trustworthy enough to paste into
another application, and the answer must arrive inside an interactive time budget (default
20 s). Explicit non-goals are whole-document alignment, reconstructing heavily reordered
input, and semantic paraphrase matching.

The implementation resolves the tension between precision and latency with a small set of
deliberate choices; the reasoning is in [section 2](#2-algorithm-design-philosophy), the
mechanics in [section 4](#4-matching-algorithm).

## 2. Algorithm design philosophy

### 2.1 Precision is the primary objective

A false positive is more expensive than a miss: a wrong excerpt pasted into an email or a
document costs time to detect and undo, while a miss only asks the user to copy again.
Accordingly the algorithm is tuned to abstain. A run fails when any chunk misses, when the
deadline expires, or when the final similarity stays below the threshold; partial hits are
never stitched into a plausible-looking answer. Even boundary recovery carries a guard:
if the recovered span scores more than one point worse on both `ratio` and `WRatio`, the
original window is kept. The design accepts lower recall in exchange for a predictable
failure mode — `No sufficiently similar match found` is always preferable to a confidently
wrong result.

### 2.2 Coarse-to-fine is cost management, not a heuristic flourish

Scoring every offset of A at every candidate length with the full blend would be quadratic
in the product of those dimensions. The two-stage search instead separates **where to look**
from **how precisely to score**: a cheap `WRatio` pass at `coarse_stride` steps keeps only
the best starts in a bounded min-heap (at most 48, at least 10), and the expensive blend plus
length enumeration runs only within `±refine_radius` of those starts. The cost is roughly
`O(|A|/stride · C_wratio + K · R/step · |L| · C_blend)`, with `K`, `R` and `|L|` bounded
independently of `|A|`. The exact-substring check before the scan is the same cascade taken
to its limit: for the common verbatim case it returns the earliest occurrence in one `find`
call, and it also fixes the earliest-occurrence tie-break that the positional sweep emulates.

### 2.3 Search scales with the query, not with the document

Window bounds derive from `len(B)` rather than `len(A)`: the core spans 0.90–1.35 × len(B),
centred at 1.125, and context extends by `max(4, 8% × len(B))` on each side. This encodes the
assumption that B is a cropped or lightly edited excerpt of C, so the plausible length of C
is a neighbourhood of B's length regardless of how large A is. Length candidates are
enumerated exhaustively when the interval is narrow (≤ 14 characters) and sampled by
`length_step` when it is wide; the same budget idea keeps refine work roughly constant as B
grows. `Win%` scales the half-width of the interval, letting the user widen the hypothesis
space for heavily paraphrased input at a predictable cost in time.

### 2.4 Scoring is itself a cascade

Refine starts with a single cheap `WRatio` and computes the full blend only when that value
clears a floor of `max(best×100−10, threshold×100−20, 30)`. The floor is adaptive: it
tightens as a better candidate is found and relaxes toward the user threshold early in the
search, so pruning never depends on a fixed magic number. The blend combines `ratio` (global
character-level overlap), `WRatio` (case- and partial-tolerant), and `partial_ratio` (best
local alignment) at 0.50 / 0.35 / 0.15 — partial evidence is useful for locating a span but
is deliberately down-weighted when deciding its quality. Merge uses 0.55 / 0.35 / 0.10
because, once all chunks are present, the question is whether the whole concatenation
matches B, not whether some sub-span does.

### 2.5 Determinism and monotone cursor advance

Coarse starts are refined in ascending position order, ties go to the earliest position, and
the exact path uses `find`'s first occurrence. After a hit the cursor moves to the end of the
recovered match, capped by the window core end and never rewound past the start of the
current search. These rules make a match series monotone and reproducible: a later duplicate
occurrence cannot win a tie and push the cursor to the end of A, which would starve the
remaining chunks of search space. Reproducibility is also what makes the cross-language
golden in `tests/fixtures/contract.toml` meaningful.

### 2.6 Locate and present are separate decisions

Fuzzy scoring optimises similarity over a context window; the user, however, wants a clean
excerpt, not a window padded with surrounding noise. `partial_ratio_alignment` supplies an
anchor, after which the algorithm drops noise and restores characters missing at both ends,
snaps to word boundaries (including contractions), and consumes trailing punctuation.
Crucially, the final similarity is recomputed on the text that will actually be shown and
copied — not on the padded window — so an exact hit can clear a high threshold even when its
surrounding context lowers the window score. This separation keeps the displayed result
linguistically clean without letting presentation logic inflate the score.

### 2.7 Chunking trades continuity for tractability

A long B cannot be scored against a single window without losing locality, so it is split
into fixed-size sequential chunks. Each later chunk resumes from the previous hit with a
small backtrack (`max(4, chunk/8)`) to avoid skipping across sentence boundaries, and the
remaining time budget is passed down chunk by chunk. The all-or-nothing rule is a consequence
of the precision priority: concatenated partial hits can look coherent while actually
spanning unrelated regions of A, so any missing chunk fails the run. When all chunks hit, the
merge compares concatenation with the smallest contiguous span covering all hits, prefers the
contiguous span when it is close in score and length, and only keeps the concatenated branch
if that text really occurs in A. The 100-character default is an empirical balance: on a
600-character B, 100-character chunks took 0.61 s versus 0.75 s at 200; on 8 000 characters,
7.7 s at 100 versus 18.3 s at 500 — close to the 20 s default timeout.

## 3. Algorithm pipeline

The search is a pure data flow from (A, B, parameters) to a result. The deadline is shared
by the whole run: it is checked inside the coarse sweep, the refine loops, and before each
chunk, so no stage can overrun the budget on its own.

```mermaid
flowchart TD
    A["text A: reference corpus"] --> PLAN["build window plan from len(B)"]
    B(["text B: copied input"]) --> PLAN
    PLAN --> CHUNK{"len(B) > Chunk?"}
    CHUNK -- No --> SINGLE["single-block search"]
    CHUNK -- Yes --> MULTI["split into sequential chunks<br/>any miss fails the run"]
    SINGLE --> EXACT["exact substring fast path"]
    MULTI --> EXACT
    EXACT --> COARSE["coarse WRatio scan → bounded top-K starts"]
    COARSE --> REFINE["refine starts: length candidates + weighted scoring"]
    REFINE --> RECOVER["boundary recovery + rescoring on recovered span"]
    RECOVER --> DECIDE{"similarity >= threshold?"}
    DECIDE -- Yes --> HIT(["text C + similarity"])
    DECIDE -- No --> MISS(["explicit miss"])
```

- Chunking applies only when text B is longer than Chunk; the search itself is always two stages
- The threshold comparison is an algorithmic decision; what happens to the result afterwards
  (display, clipboard, paste) is an engineering concern documented in [development.md](development.md)

## 4. Matching algorithm

### 4.1 Search parameters

The values below derive from the length of text B and the UI settings.

| Parameter | Code | Value |
| --- | --- | --- |
| Window length base ratio | `base_min_ratio` / `base_max_ratio` | 0.90 ~ 1.35 × len(B) |
| Window width scale | `candidate_window_width_scale` | Win% / 100 (UI 0.5 ~ 2.0) |
| Context extension | `extra_length` | max(4, 8% × len(B)), once on each side |
| Coarse stride | `coarse_stride` | max(1, core_mid // 6) |
| Refine radius | `refine_radius` | max(2, coarse_stride × 3) |
| Length step | `length_step` | max(1, (core_max − core_min) // 8) |

The window-length interval is centred at 1.125; Win% scales its half-width
proportionally, floored at 0.55.

### 4.2 Two-stage search

0. Exact substring: before the fuzzy search, `std::u32string::find` scans text A for text B
   from the cursor and, on a hit, returns the earliest occurrence directly. This both
   short-circuits the common paste-back case and keeps uniform-repetition inputs walking
   from the front instead of latching onto an identical tail window.
1. Coarse: slide a window of core_mid length along text A in `coarse_stride` steps, score
   with `fuzz.WRatio`, and keep the best start positions (at most 48, at least 10); the
   current position and the end of text A are always included.
2. Refine: for each coarse start, search within `±refine_radius` at half-step granularity,
   evaluating candidate lengths one by one (all lengths enumerated when the span is
   <= 14, otherwise sampled by `length_step`).
3. Return immediately when similarity reaches 1.0.

### 4.3 Similarity scoring

Refining a single window first runs a fast `fuzz.WRatio` gate: below
`max(best score × 100 − 10, threshold × 100 − 20, 30)` the WRatio value is returned as is
and the rest is skipped; otherwise the weighted blend is returned:

```text
ratio × 0.50 + WRatio × 0.35 + partial_ratio × 0.15
```

### 4.4 Chunked matching

When text B is longer than Chunk (100 characters by default) it is split into chunks
searched in order:

- Each chunk continues from the previous hit and backs up `max(4, chunk length / 8)`
  characters so sentences are not skipped
- Any chunk without a match, or insufficient remaining time, fails the whole run
  (**deliberate**: stitching partial hits cannot guarantee continuity, and an explicit
  miss beats a half match)
- When every chunk hits, the run picks the better of "chunks concatenated" and "one
  continuous span (smallest start → largest end, after boundary recovery)"; the final
  similarity is the larger of the mean chunk similarity and the merged similarity

100 characters is the default: smaller chunks mean shorter strings per refine pass, so
total cost drops (measured on a 600-character text B: 0.61 s at 100 chars/chunk, 0.75 s at
200; on 8 000 characters: 7.7 s at 100, 18.3 s at 500 — the latter close to the 20 s
default timeout).

Coarse starts are refined in ascending position order and ties go to the earliest
position — awarding a tie to a later occurrence would push the cursor to the end of the
text and starve the remaining chunks.

Merging uses a different weight set: `ratio × 0.55 + WRatio × 0.35 + partial_ratio × 0.10`,
weakening the partial-match bias further than the refine stage does.

### 4.5 Boundary recovery

Using the alignment from `fuzz.partial_ratio_alignment` as an anchor, the window drops
noise and takes back characters missing at both ends, then two finishing steps:

- Word snapping: ASCII words and contractions (`it's`, `don't`) are never cut
- Sentence-tail punctuation: consume up to 8 of `.,!?;:)]}"`

If both ratio and WRatio end up more than 1 point below the original window, recovery is
discarded and the original window kept.

### 4.6 Position advance

After a hit the cursor advances to the **end of the recovered match**; if the window core
ends earlier, the core end is used, and it never rewinds past the start of this search.
The next match continues from there by default, forming a sequentially advancing match
series.

## 5. Known boundaries

The scoring functions are character-based and the tokenizer is English-oriented (ASCII word
characters and contractions), so word snapping has little effect on scripts without
space-delimited words, and similarity scores should be interpreted cautiously for CJK text.
The window ratios, heap sizes and weights are empirically tuned against the fixtures rather
than derived from a probabilistic model; they are stable because the golden tests pin them,
not because they are theoretically optimal. Finally, sequential chunk matching assumes B maps
to an ordered, mostly contiguous region of A; heavily reordered or interleaved source text
produces a miss rather than a reconstructed match — a direct consequence of choosing
precision over recall.

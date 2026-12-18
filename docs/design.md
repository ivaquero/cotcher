# Cotcher — Design

Algorithm reference: the problem being solved, the design philosophy behind the matcher,
the algorithm pipeline, and the algorithms themselves. Engineering concerns — module layout,
threading, clipboard and paste handling, UI, configuration and tests — live in
[development.md](development.md). For installation and usage, start with the
[README](../README.md).

## Contents

- [1. Problem and scope](#1-problem-and-scope)
- [2. Algorithm design philosophy](#2-algorithm-design-philosophy)
- [3. Algorithm pipeline](#3-algorithm-pipeline)
- [4. Sorting algorithms](#4-sorting-algorithms)
- [5. Search algorithms](#5-search-algorithms)
- [6. Matching algorithms](#6-matching-algorithms)
- [7. Known boundaries](#7-known-boundaries)

## 1. Problem and scope

The matcher solves a **local approximate-match problem**, not document alignment: given a
large, mostly static reference text A and a short, user-copied text B, find an interval
`[l, r)` in A that maximises `sim(A[l..r), B)` subject to `sim >= τ`, and return the span C.
Inputs are Unicode strings (`std::u32string`); the output is a `MatchResult` carrying C, its
similarity, the end index in A, and elapsed time.

In algorithmic terms this is a **constrained approximate substring search**: exact substring
search is the special case (τ = 1.0), and allowing edits or cropping turns it into a search
for the substring of A most similar to B. Two constraints shape every choice:

- **Correctness**: C must be trustworthy enough to paste into another application, so
  false positives are penalised more heavily than false negatives
- **Complexity**: the answer must arrive inside an interactive time budget (default 20 s),
  so scoring every position and length of A is not an option

Explicit non-goals are whole-document alignment, reconstructing heavily reordered input, and
semantic paraphrase matching.

The reasoning is in [section 2](#2-algorithm-design-philosophy); the mechanics are in
[sections 4](#4-sorting-algorithms), [5](#5-search-algorithms) and [6](#6-matching-algorithms).

## 2. Algorithm design philosophy

This chapter explains only the rationale behind the trade-offs; concrete steps and
parameters live in sections 4–6. The overall structure is a
**filter-and-refine pipeline**: cheap measures screen candidates before expensive ones
score them. It is not a direct application of any single textbook algorithm.

### 2.1 Precision is the primary objective

Pasting a wrong excerpt into an external application costs more than a miss, so the
algorithm is tuned to abstain: an explicit failure is preferable to a plausible but
unreliable result. This is a **precision–recall trade-off**; the concrete failure conditions
and the boundary guard are in [section 6](#6-matching-algorithms).

### 2.2 Coarse-to-fine is cost management

Scoring every offset of A at every candidate length with the full blend is untenable. The
design separates **where to look** from **how precisely to score**: a coarse pass locates a
few candidates, then refinement scores them. The cost model and the two-stage steps are in
[section 5](#5-search-algorithms).

### 2.3 Search space scales with the query, not with the document

Candidate window lengths derive from `len(B)` rather than `len(A)` — B is treated as a
cropped or lightly edited excerpt of C. The window interval and length-candidate strategy are
in [5.1 Search parameters](#51-search-parameters).

### 2.4 Scoring is itself a cascade

Cheap measures should discard obviously poor candidates before the expensive weighted score
is computed, and the pruning bound should tighten adaptively as a better candidate is found.
The gate formula and weights are in
[5.3 Similarity scoring](#53-similarity-scoring-filter-and-weighted-score).

### 2.5 Determinism and monotone advance

Results must be reproducible: ties need a deterministic rule, and the cursor advances only
forward to avoid rescanning and search-space starvation. The sorting and cursor rules are in
[section 4](#4-sorting-algorithms) and
[5.4 Position advance](#54-position-advance-monotone-pointer).

### 2.6 Locate and present are separate decisions

The window used for locating and the excerpt shown to the user are different objects: the
former may contain context noise, the latter must be clean. The alignment anchor and
post-processing are in [6.2 Boundary recovery](#62-boundary-recovery-alignment-anchor-and-interval-extension).

### 2.7 Chunking trades continuity for tractability

Long input is processed in segments because a single window loses locality; when continuity
cannot be assured, failure is preferred to stitched partial hits. The chunking strategy and
merge decision are in [6.1 Chunked matching](#61-chunked-matching-sequential-scan-and-all-or-nothing).

## 3. Algorithm pipeline

The search is a pure data flow from (A, B, parameters) to a result. The deadline is an
**algorithm budget** combined with **early exit**: it is checked inside the coarse sweep, the
refine loops, and before each chunk, so no stage can overrun it on its own.

```mermaid
flowchart TD
    A["text A: reference corpus"] --> PLAN["build window plan from len(B)"]
    B(["text B: copied input"]) --> PLAN
    PLAN --> CHUNK{"len(B) > Chunk?"}
    CHUNK -- No --> SORT["Sorting algorithms<br/>select → order → dedup"]
    CHUNK -- Yes --> SORT
    SORT --> SEARCH["Search algorithms<br/>exact find + sliding-window coarse + local refine"]
    SEARCH --> MATCH["Matching algorithms<br/>chunk merge + boundary recovery + rescoring"]
    MATCH --> DECIDE{"similarity >= threshold?"}
    DECIDE -- Yes --> HIT(["text C + similarity"])
    DECIDE -- No --> MISS(["explicit miss"])
```

- Chunking applies only when text B is longer than Chunk; the search itself is always two stages
- The diagram reduces the fine-grained steps to three nodes — **sorting algorithms**, **search
  algorithms** and **matching algorithms** — to show the backbone. In execution they are not
  strictly serial: sorting is embedded in coarse and refine, and matching builds on search
  results. See [section 4](#4-sorting-algorithms), [section 5](#5-search-algorithms) and
  [section 6](#6-matching-algorithms)
- The threshold comparison is an algorithmic decision; what happens to the result afterwards
  (display, clipboard, paste) is an engineering concern documented in
  [development.md](development.md)

## 4. Sorting algorithms

Sorting does not happen once; it occurs at three points in the pipeline, and **each step's
output is the next step's input**. It sits between exact substring lookup, coarse scanning and
refinement in the [algorithm pipeline](#3-algorithm-pipeline), connecting localisation to
refinement.

This section corresponds to the textbook topics of **selection** and **sorting**:
**min-heap Top-K selection** is the heap-sort idea applied when only the top K items are
needed. Heap insertion/replacement costs `O(log K)`, better than sorting all `|A|` scores at
`O(|A| log |A|)`.

```mermaid
flowchart TB
    IN["window score sequence<br/>len(A)/stride entries (score, start)"] --> S1["① min-heap Top-K selection<br/>filter: keep only top K"]
    S1 --> O1["K high-scoring starts<br/>unordered"]
    O1 --> S2["② ascending position sort<br/>order: earliest wins ties"]
    S2 --> O2["ordered candidate starts"]
    O2 --> S3["③ ordered-set dedup<br/>dedup: lengths and starts"]
    S3 --> O3["position × length grid<br/>for refinement"]
```

| Order | Stage              | Sorting algorithm / structure                                         | Role at this step                                                                              | Code                                            |
| ----- | ------------------ | --------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- | ----------------------------------------------- |
| ①     | During coarse scan | **min-heap Top-K selection** (`push_heap` / `pop_heap`, sift up/down) | Keep only the top K of `len(A)/stride` window scores at `O(n log K)`, avoiding a full sort     | `collect_coarse_starts`                         |
| ②     | Coarse output      | **ascending position sort** (`std::sort`)                             | Order the K starts, fixing refine order, earliest-wins ties and the monotone cursor            | `collect_coarse_starts`                         |
| ③     | Before refine      | **ordered-set dedup** (`std::set`, implicit ascending order)          | Enumerate candidate lengths in ascending order without duplicates; skip already-refined starts | `build_length_candidates` / `refine_candidates` |

Moving ② before ① would require a full sort of all `|A|` scores; skipping ② would let a later
duplicate break the monotone cursor and starve later chunks; omitting ③ would rescore the same
length or start repeatedly.

## 5. Search algorithms

This section describes how candidate windows are located in A: build a window plan, then run
exact substring lookup, sliding-window coarse scanning, local grid refinement and score
gating; a hit advances the cursor, and chunks repeat the process.

```mermaid
flowchart TD
    P["window plan<br/>core_min / core_mid / core_max"] --> E{"exact substring hit?"}
    E -- Yes --> R["return earliest occurrence and rescore"]
    E -- No --> C["sliding-window coarse scan<br/>WRatio + min-heap Top-K"]
    C --> G["local 2-D grid search<br/>threshold pruning + early exit"]
    G --> SC["score gate<br/>WRatio filter + weighted score"]
    SC --> AD["advance monotone cursor"]
```

### 5.1 Search parameters

The values below derive from the length of text B and the UI settings.

| Parameter                | Code                                | Value                                  |
| ------------------------ | ----------------------------------- | -------------------------------------- |
| Window length base ratio | `base_min_ratio` / `base_max_ratio` | 0.90 ~ 1.35 × len(B)                   |
| Window width scale       | `candidate_window_width_scale`      | Win% / 100 (UI 0.5 ~ 2.0)              |
| Context extension        | `extra_length`                      | max(4, 8% × len(B)), once on each side |
| Coarse stride            | `coarse_stride`                     | max(1, core_mid // 6)                  |
| Refine radius            | `refine_radius`                     | max(2, coarse_stride × 3)              |
| Length step              | `length_step`                       | max(1, (core_max − core_min) // 8)     |

The window-length interval is centred at 1.125; Win% scales its half-width
proportionally, floored at 0.55.

### 5.2 Two-stage search: sliding window + heap selection + local grid search

0. **Exact substring lookup (substring search)**: before fuzzy search, `std::u32string::find`
   scans text A from the cursor and returns the earliest occurrence on a hit. This
   short-circuits the common paste-back case and keeps uniform-repetition inputs walking from
   the front instead of latching onto an identical tail window.
1. **Coarse (sliding window + min-heap Top-K selection)**: slide a window of core_mid length
   along A in `coarse_stride` steps, score with `fuzz.WRatio`, and keep the best starts in a
   min-heap on `(score, start)` (at most 48, at least 10); the current position and the end of
   A are always included. Heap sift costs `O(log K)`. **After the scan, an ascending position
   sort (`std::sort`) runs immediately**, producing the ordered candidate list that alone
   determines refine order.
2. **Refine (local 2-D grid search + ordered-set dedup)**: in ascending position order, search
   within `±refine_radius` at half-step granularity and evaluate candidate lengths one by one
   (all lengths enumerated when the span is ≤ 14, otherwise sampled by `length_step`).
   Candidate lengths come from **ordered-set dedup**, and already-refined starts are recorded
   by **ordered-set dedup** as well, avoiding rescoring. This is a two-dimensional local
   enumeration over start × length, limited to the coarse candidate region.
3. **Early exit**: return immediately when similarity reaches 1.0.

The cost is roughly `O(|A|/stride · C_wratio + K · R/step · |L| · C_blend)`, with `K`, `R` and
`|L|` bounded independently of `|A|` — the cost model of the two-stage filter.

The ordering of the sorting steps is fixed (see [section 4](#4-sorting-algorithms)):
**min-heap Top-K selection (filter) → ascending position sort (order) → ordered-set dedup
during refine (dedup)**. The order cannot be reversed: sorting before selection would sort all
windows; skipping position sorting would break the monotone cursor; omitting dedup would
rescore candidates. There is no binary search here: similarity is not monotone in window
position, so the maximum may occur at any offset and the candidate interval must be scanned
linearly.

### 5.3 Similarity scoring: filter and weighted score

Refining a single window first runs a fast `fuzz.WRatio` gate: below
`max(best score × 100 − 10, threshold × 100 − 20, 30)` the WRatio value is returned as is and
the rest is skipped; otherwise the weighted blend is returned:

```text
ratio × 0.50 + WRatio × 0.35 + partial_ratio × 0.15
```

`ratio`, `WRatio` and `partial_ratio` are normalised edit-distance similarities: `ratio`
measures global character overlap, `WRatio` tolerates case and partial differences, and
`partial_ratio` takes the best local alignment.

The gate is a **filter**: the cheapest measure removes obviously poor candidates before the
expensive weighted score. Merge uses a different set of weights,
`ratio × 0.55 + WRatio × 0.35 + partial_ratio × 0.10`, reducing the partial-match bias further.

### 5.4 Position advance: monotone pointer

After a hit the cursor advances to the **end of the recovered match**; if the window core
ends earlier, the core end is used, and it never rewinds past the start of this search.
Because the pointer is monotone, the same region of A is never rescanned and chunks do not
compete for search space.

## 6. Matching algorithms

Matching builds on the search algorithms to handle chunk order, boundary recovery and the
final decision. The diagram shows the full internal flow of the matcher; search details are
in [section 5](#5-search-algorithms).

```mermaid
flowchart TD
    START(["input: text A, text B, parameters"]) --> PLAN["build window plan<br/>core_min / core_mid / core_max"]
    PLAN --> EXACT{"exact substring hit?"}
    EXACT -- Yes --> REC0["boundary recovery + rescoring"]
    EXACT -- No --> COARSE["sliding-window coarse scan<br/>WRatio + min-heap Top-K"]
    COARSE --> REFINE["local 2-D grid search<br/>threshold pruning + early exit"]
    REFINE --> RECOVER["boundary recovery<br/>alignment anchor + token/punctuation cleanup"]
    REC0 --> SCORE["rescore on recovered span"]
    RECOVER --> SCORE
    SCORE --> ADV["advance monotone cursor<br/>cursor = recovered end"]
    ADV --> MORE{"more chunks?"}
    MORE -- Yes (after backtrack) --> EXACT
    MORE -- No --> RESULT(["return MatchResult"])
```

### 6.1 Chunked matching: sequential scan and all-or-nothing

When text B is longer than Chunk (100 characters by default) it is split by
**chunking + sequential scan + monotone pointer** and searched in order:

- Each chunk continues from the previous hit and backs up `max(4, chunk length / 8)`
  characters so sentences are not skipped
- Any chunk without a match, or insufficient remaining time, fails the whole run
  (**deliberate**: stitched partial hits cannot guarantee continuity, and an explicit miss
  beats a half match)
- When every chunk hits, the run makes a two-way greedy choice between "chunks concatenated"
  and "one continuous span (smallest start → largest end, after boundary recovery)", taking
  the higher score; the final similarity is the larger of the mean chunk similarity and the
  merged similarity

100 characters is the default: smaller chunks mean shorter strings per refine pass, so total
cost drops (measured on a 600-character B: 0.61 s at 100 chars/chunk, 0.75 s at 200; on
8 000 characters: 7.7 s at 100, 18.3 s at 500 — close to the 20 s default timeout).

Coarse starts are refined in ascending position order and ties go to the earliest position —
awarding a tie to a later occurrence would push the cursor to the end of the text and starve
the remaining chunks.

### 6.2 Boundary recovery: alignment anchor and interval extension

Using the **sequence-alignment (alignment) interval** from
`fuzz.partial_ratio_alignment` as an anchor, the window drops noise and takes back characters
missing at both ends, then two finishing steps:

- Word snapping: ASCII words and contractions (`it's`, `don't`) are never cut
- Sentence-tail punctuation: consume up to 8 of `.,!?;:)]}"`

If both ratio and WRatio end up more than 1 point below the original window, recovery is
discarded and the original window kept — a **guard** against post-processing degrading the
solution. The final similarity is recomputed on the recovered text, not on the padded window,
so the score used for decision making matches the text actually shown.

## 7. Known boundaries

This is a **heuristic search**: it does not guarantee the globally most similar window —
coarse sampling, Top-K truncation, score gating and early exit all trade optimality for
interactive latency. It is neither dynamic programming nor a longest-common-subsequence
algorithm, and its output should not be read as a globally optimal solution.

The scoring functions are character-based and the tokenizer is English-oriented (ASCII word
characters and contractions), so word snapping has little effect on scripts without
space-delimited words, and similarity scores should be interpreted cautiously for CJK text.
The window ratios, heap sizes and weights are empirically tuned against the fixtures rather
than derived from a probabilistic model; they are stable because the golden tests pin them,
not because they are theoretically optimal. Finally, sequential chunk matching assumes B maps
to an ordered, mostly contiguous region of A; heavily reordered or interleaved source text
produces a miss rather than a reconstructed match — a direct consequence of choosing
precision over recall.

# Cotcher — Design

Engineering reference for contributors: module layering, the execution model, the matching
algorithm, clipboard and auto-paste behavior, and UI internals. For installation and usage,
start with the [README](../README.md); for configuration, packaging, and tests, see
[development.md](development.md).

## Contents

- [1. Module map and dependency layering](#1-module-map-and-dependency-layering)
- [2. Execution model](#2-execution-model)
  - [Watch and trigger](#watch-and-trigger)
  - [Search and output](#search-and-output)
- [3. Matching algorithm](#3-matching-algorithm)
- [4. Clipboard monitoring and self-copy suppression](#4-clipboard-monitoring-and-self-copy-suppression)
- [5. Auto paste](#5-auto-paste)
- [6. UI internals](#6-ui-internals)

## 1. Module map and dependency layering

The source is split into a Qt-free **algorithm core** (`cotcher_core`, a static library)
and a **Qt Widgets GUI shell** (`cotcher`). Dependencies are one-way: the GUI shell
(`main_window`, `clipboard_monitor`, `flow_layout`, `paste`) depends on the core;
`controller` depends only on `matcher`'s data types; `matcher`, `text`, `encoding`,
`params`, `config`, `paths`, and `logging` import no Qt. `packaging` is Qt-free too and is
exercised both by the test suite and by the `cotcher_pack` CLI used during CPack install.

The core resolves resources through `paths::resolve_asset_path`: from source it anchors at
the repository root (`COTCHER_ASSET_DIR`, baked in at compile time); in a deployed build it
finds `config/defaults.toml` beside the executable — or in `Contents/Resources` inside a
macOS `.app` — and uses that directory instead (`paths::is_deployed`). The executable path
comes from `GetModuleFileNameW` (Windows), `_NSGetExecutablePath` (macOS) and
`readlink("/proc/self/exe")` (Linux). This is what lets a released app be re-tuned by editing
the files next to the exe without a rebuild.

```text
cotcher/
├── CMakeLists.txt                 # Build: cotcher_core / cotcher / cotcher_pack / tests / CPack
├── CMakePresets.json              # windows-ucrt64 (MSYS2) and macos-arm64 (Homebrew) presets
├── win.rc.in                      # Windows resource script: embeds assets/icon.ico
├── src/
│   ├── main.cpp                   # Entry point: logging, QApplication, icon, MainWindow
│   ├── main_window.{hpp,cpp}      # Window, thread-pool bridge: MainWindow / MatchSignals / MatchTask
│   ├── matcher.{hpp,cpp}          # Matching algorithm, no Qt: TextMatcher / run_match / MatchResult
│   ├── controller.{hpp,cpp}       # Result decisions and wording, no Qt: MatchController
│   ├── clipboard_monitor.{hpp,cpp}# Clipboard polling and self-copy suppression (Qt QTimer)
│   ├── paste.{hpp,cpp}            # Paste-key injection, branched per platform: auto_paste()
│   ├── flow_layout.{hpp,cpp}      # Flow layout for the parameter row: FlowLayout
│   ├── config.{hpp,cpp}           # Config layer: defaults, config.toml reading/clamping, logging setup
│   ├── params.{hpp,cpp}           # Matcher tuning loader: config/defaults.toml + override, no Qt
│   ├── paths.{hpp,cpp}            # Resource path resolution, source runs and deployed builds alike
│   ├── encoding.{hpp,cpp}         # Reference-file decoding ladder (UTF-8/GB18030/UTF-16/lossy)
│   ├── text.{hpp,cpp}             # Text utilities and highlight token extraction
│   ├── logging.{hpp,cpp}          # Sink-based logger, no Qt
│   ├── packaging.{hpp,cpp}        # Dist cleanup/size analysis, icon lookup, signing, ICU trim (injectable hooks)
│   ├── pack_main.cpp              # cotcher_pack CLI wrapping the packaging library
│   └── gen_contract_fixtures.cpp  # Regenerates tests/fixtures/contract.toml from the C++ matcher
├── config.toml                    # External source of startup defaults, shipped with the package
├── config/                        # Matcher tuning TOML, shipped with the package
│   ├── defaults.toml              # Baseline tuning constants (default_params() is loaded from here)
│   └── matcher.toml               # Editable override merged on top of defaults.toml (ships empty)
├── tests/
│   ├── fixtures/
│   │   ├── reference.txt          # Manual GUI run: reference text A
│   │   ├── input.txt              # Manual GUI run: text B, about 85 % of text A
│   │   └── contract.toml          # Cross-language matcher golden (38 cases)
│   ├── test_util.hpp              # TempDir and shared test helpers
│   ├── test_config.cpp            # Config layer regression tests
│   ├── test_params.cpp            # Matcher tuning loader: TOML overrides, per-key fallback, lookup
│   ├── test_encoding.cpp          # Reference-file decoding ladder
│   ├── test_matcher.cpp           # Chunked matching regression tests, algorithm layer only
│   ├── test_controller.cpp        # Result decisions and wording branches, policy layer only
│   ├── test_smoke.cpp             # Text utilities and highlight tokens
│   ├── test_contract.cpp          # Replays the matcher golden
│   ├── test_packaging.cpp         # Packaging helper regression tests (injectable hooks)
│   └── test_clipboard.cpp         # Self-copy suppression state machine; needs Qt but no QApplication
├── assets/
│   ├── icon.svg                   # Source icon (window icon, also the macOS .icns source)
│   ├── icon.icns                  # macOS icon
│   └── icon.ico                   # Windows icon
├── docs/                          # design.md / development.md
├── .github/workflows/             # ci.yml (build+test) and release.yml (build+publish)
├── README.md
└── LICENSE
```

## 2. Execution model

- Searching runs in a **thread pool** (one serial worker); the GUI thread only dispatches
  requests and renders results, so a long text B no longer freezes the window
- Results return to the GUI thread through a signal and are rendered there —
  highlighting, clipboard writes, and paste injection all happen on the main thread
- `controller.cpp` decides hit or miss, whether to copy, whether to paste, and which status
  line to write; the module does not depend on Qt, and both side effects (clipboard write,
  paste injection) are passed in with the call, so the window only renders what it returns.
  The controller holds no reference to the window — binding a window method into it would
  create a `window → controller → window` cycle and change when Qt destroys the window
- Only one match runs at a time: a text B arriving mid-run **keeps only the newest**, and
  the earlier result is dropped along with its side effects, so continuous editing never
  builds a queue
- Closing the window waits for the in-flight match, bounded by that match's own time
  threshold; the shutdown sequence is `shutting_down` → `disconnect` → `pool.clear()` →
  `waitForDone()`

The in-process view splits into two paths: **watch and trigger** (how a clipboard
change becomes text B) and **search and output** (how text B becomes a result and its
side effects).

### Watch and trigger

```mermaid
flowchart TD
    START(["Start Cotcher"]) --> PICK["Pick reference text file"]
    PICK --> LOAD["text A = full file content"]
    LOAD --> POLL[/"Poll clipboard every 500 ms"/]
    POLL --> CHANGED{"Content changed?"}
    CHANGED -- No --> POLL
    CHANGED -- Yes --> SELF{"Change written by the app itself?"}
    SELF -- Yes --> POLL
    SELF -- No --> BLANK{"Content purely blank?"}
    BLANK -- Yes --> POLL
    BLANK -- No --> FEED["Fill Input Text and reset the 500 ms debounce"]
    FEED --> FIRE{"Debounce elapsed or Match Now clicked"}
    FIRE --> TEXTB(["text B = input pane content"])
```

- Unchanged content, self-written content, and blank content all loop back to polling without triggering a match
- Every fill restarts the 500 ms debounce; only its expiry or a manual Match Now click actually enters matching

### Search and output

```mermaid
flowchart TD
    TEXTB(["text B = input pane content"]) --> CHUNK{"text B longer than Chunk?"}
    CHUNK -- No --> SINGLE["single-block search"]
    CHUNK -- Yes --> MULTI["split into chunks, searched forward<br/>any missing chunk fails the whole run"]
    SINGLE --> SCORE["two-stage search, then boundary recovery and scoring"]
    MULTI --> SCORE
    SCORE --> FOUND{"Timeout or no candidate found?"}
    FOUND -- Yes --> FAIL["result pane shows No sufficiently similar match found<br/>status bar records No match found and the best similarity"]
    FOUND -- No --> PASS{"Similarity >= threshold?"}
    PASS -- No --> WEAK["same pane as the branch above<br/>status bar records Match successful and the similarity"]
    PASS -- Yes --> SHOW["show text C<br/>shared English words in bold red"]
    SHOW --> COPY["write text C to the clipboard"]
    COPY --> AUTO{"Auto paste checked?"}
    AUTO -- No --> DONE(["exit"])
    AUTO -- Yes --> PASTE["inject Ctrl/Cmd+V into the active window"]
    PASTE --> DONE
    FAIL --> DONE
    WEAK --> DONE
```

- The chunk branch applies only when text B is longer than Chunk; the search itself is always two stages
- Text C is shown and written back only when similarity passes; Auto paste is an independent switch after that

## 3. Matching algorithm

### 3.1 Search parameters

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

### 3.2 Two-stage search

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

### 3.3 Similarity scoring

Refining a single window first runs a fast `fuzz.WRatio` gate: below
`max(best score × 100 − 10, threshold × 100 − 20, 30)` the WRatio value is returned as is
and the rest is skipped; otherwise the weighted blend is returned:

```text
ratio × 0.50 + WRatio × 0.35 + partial_ratio × 0.15
```

### 3.4 Chunked matching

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

### 3.5 Boundary recovery

Using the alignment from `fuzz.partial_ratio_alignment` as an anchor, the window drops
noise and takes back characters missing at both ends, then two finishing steps:

- Word snapping: ASCII words and contractions (`it's`, `don't`) are never cut
- Sentence-tail punctuation: consume up to 8 of `.,!?;:)]}"`

If both ratio and WRatio end up more than 1 point below the original window, recovery is
discarded and the original window kept.

### 3.6 Position advance

After a hit the cursor advances to the **end of the recovered match**; if the window core
ends earlier, the core end is used, and it never rewinds past the start of this search.
The next match continues from there by default, forming a sequentially advancing match
series.

## 4. Clipboard monitoring and self-copy suppression

- Monitoring polls on the main thread with a QTimer, 500 ms by default (50 ms floor); a
  content change fills the input pane and arms the 500 ms match debounce
- Empty text never triggers a match
- When the app writes the clipboard itself (auto-copying a result) it registers a
  suppression entry: a window of `max(1.0, interval / 1000 + 0.2)` seconds, consumed once,
  swallowing only the immediately following detection of the same content so a result is
  not taken as the next text B
- Stopping the monitor or closing the window clears the suppression state

## 5. Auto paste

After the result is written to the clipboard, an enabled Auto paste injects the paste
shortcut into the active window:

| Platform | Implementation |
| --- | --- |
| Windows | Win32 `keybd_event` injects Ctrl+V |
| macOS | `osascript` makes System Events send Cmd+V |
| Linux | unsupported; the status bar reports auto-paste failed/unsupported |

Auto paste is suppressed whenever Cotcher itself is the active window — a match
triggered by typing in the input pane or clicking Match Now would otherwise paste the
result back into its own read-only pane. Only the clipboard-monitor path, which leaves
focus in the external application, actually injects the shortcut; the other paths still
copy the result and report "Auto-copied to clipboard".

## 6. UI internals

The window opens at 500 × 750 (minimum 380 × 550), docked to the right screen edge and
vertically centred, with the Fusion style and `assets/icon.svg` as its icon.

### 6.1 Reference file

- The label shows the selected filename; `Reference Text: No file selected` when none is
  chosen
- The file dialog defaults to the last used directory, or the program directory when there
  is no record; filters `*.txt` and `*.md`
- The directory is stored in QSettings (organisation `Cotcher`, application `TextMatcher`,
  key `last_directory`)
- Decoding is tolerant of editor-produced files: `encoding::read_text_file` tries UTF-8 with BOM
  stripping, then GB18030, then the locale encoding, with a UTF-16 BOM check up front and a
  lossy UTF-8 final pass, so a reference file with a few bad bytes still opens

### 6.2 Parameter row

| Control | Range | Default | Effect |
| --- | --- | --- | --- |
| Similarity | 1 ~ 100 % | 80 % | Similarity threshold |
| Timeout | 1 ~ 60 s | 20 s | Match time limit |
| Chunk | 50 ~ 2000 chars (step 50) | 100 | Chunk size for text B |
| Win% | 50 ~ 200 % (step 10) | 100 % | Candidate window width scale |
| Always on top | checked state | checked | Keep the window on top |
| Auto paste | checked state | unchecked | Paste automatically after a match |

The Default column is the startup value taken from `config.toml`. The parameter row uses a
flow layout and wraps as the window narrows.

### 6.3 Input and result

A vertically draggable split:

- Top: the editable Input Text pane (live character count `Length: N` in its top-right)
  and the Match Now button
- Bottom: the read-only Match Result pane and the Copy Result button

### 6.4 Status bar

The left side is the status text, covering waiting for input, file load success or
failure, match success (with the three auto-copy and auto-paste outcomes), no match, and
copied to the clipboard; after a match it appends window diagnostics:

```text
Window length before expansion: X~Y, after expansion: A~B, chunks: N, coarse candidates: C, refined windows: R
```

`chunks: N` appears only when the run used more than one chunk.

The right side is the monitor indicator:

- `● Auto-monitoring clipboard` (green) — polling
- `● Clipboard monitor stopped` (grey) — stopped

# Cotcher — Development

Engineering reference for maintainers: architecture, runtime behavior, configuration, packaging, and the test net. For the algorithm and its design
rationale, see [design.md](design.md); 中文算法说明见 [design.zh.md](design.zh.md). For
installation and usage, start with the [README](../README.md).

中文版本：[development.zh.md](development.zh.md).

## Contents

- [1. Architecture and module map](#1-architecture-and-module-map)
- [2. Runtime execution model](#2-runtime-execution-model)
  - [2.1 Input path: watch and trigger](#21-input-path-watch-and-trigger)
  - [2.2 Clipboard monitoring and self-copy suppression](#22-clipboard-monitoring-and-self-copy-suppression)
  - [2.3 Auto paste](#23-auto-paste)
  - [2.4 Window and controls](#24-window-and-controls)
    - [2.4.1 Reference file](#241-reference-file)
    - [2.4.2 Parameter row](#242-parameter-row)
    - [2.4.3 Input and result](#243-input-and-result)
    - [2.4.4 Status bar](#244-status-bar)
- [3. Configuration reference](#3-configuration-reference)
  - [3.1 Matcher tuning files](#31-matcher-tuning-files)
- [4. Packaging](#4-packaging)
- [5. Tests](#5-tests)

## 1. Architecture and module map

The source is split into a Qt-free **algorithm core** (`cotcher_core`, a static library)
and a **Qt Widgets GUI shell** (`cotcher`). Dependencies are one-way: the GUI shell
(`main_window`, `clipboard_monitor`, `flow_layout`, `paste`) depends on the core;
`controller` depends only on `matcher`'s data types; `matcher`, `text`, `encoding`,
`params`, `config`, `paths`, and `logging` import no Qt. `packaging` is Qt-free too and is
exercised both by the test suite and by the `cotcher_pack` CLI used during CPack install.
The algorithm itself and its rationale are documented separately in [design.md](design.md).

The core resolves resources through `paths::resolve_asset_path`: from source it anchors at
the repository root (`COTCHER_ASSET_DIR`, baked in at compile time); in a deployed build it
finds `config/defaults.toml` beside the executable — or in `Contents/Resources` inside a
macOS `.app` — and uses that directory instead (`paths::is_deployed`). The executable path
comes from `GetModuleFileNameW` (Windows), `_NSGetExecutablePath` (macOS) and
`readlink("/proc/self/exe")` (Linux). This is what lets a released app be re-tuned by editing
the files next to the exe without a rebuild.

## 2. Runtime execution model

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

The search itself is an algorithm-level data flow documented in
[design.md §3](design.md#3-algorithm-pipeline); the runtime wraps it with input acquisition
and result side effects.

### 2.1 Input path: watch and trigger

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

### 2.2 Clipboard monitoring and self-copy suppression

- Monitoring polls on the main thread with a QTimer, 500 ms by default (50 ms floor); a
  content change fills the input pane and arms the 500 ms match debounce
- Empty text never triggers a match
- When the app writes the clipboard itself (auto-copying a result) it registers a
  suppression entry: a window of `max(1.0, interval / 1000 + 0.2)` seconds, consumed once,
  swallowing only the immediately following detection of the same content so a result is
  not taken as the next text B
- Stopping the monitor or closing the window clears the suppression state

### 2.3 Auto paste

After the result is written to the clipboard, an enabled Auto paste injects the paste
shortcut into the active window:

| Platform | Implementation                                                    |
| -------- | ----------------------------------------------------------------- |
| Windows  | Win32 `keybd_event` injects Ctrl+V                                |
| macOS    | `osascript` makes System Events send Cmd+V                        |
| Linux    | unsupported; the status bar reports auto-paste failed/unsupported |

Auto paste is suppressed whenever Cotcher itself is the active window — a match
triggered by typing in the input pane or clicking Match Now would otherwise paste the
result back into its own read-only pane. Only the clipboard-monitor path, which leaves
focus in the external application, actually injects the shortcut; the other paths still
copy the result and report "Auto-copied to clipboard".

### 2.4 Window and controls

The window opens at 500 × 750 (minimum 380 × 550), docked to the right screen edge and
vertically centred, with the Fusion style and `assets/icon.svg` as its icon.

#### 2.4.1 Reference file

- The label shows the selected filename; `Reference Text: No file selected` when none is
  chosen
- The file dialog defaults to the last used directory, or the program directory when there
  is no record; filters `*.txt` and `*.md`
- The directory is stored in QSettings (organisation `Cotcher`, application `TextMatcher`,
  key `last_directory`)
- Decoding is tolerant of editor-produced files: `encoding::read_text_file` tries UTF-8 with BOM
  stripping, then GB18030, then the locale encoding, with a UTF-16 BOM check up front and a
  lossy UTF-8 final pass, so a reference file with a few bad bytes still opens

#### 2.4.2 Parameter row

| Control       | Range                     | Default   | Effect                            |
| ------------- | ------------------------- | --------- | --------------------------------- |
| Similarity    | 1 ~ 100 %                 | 80 %      | Similarity threshold              |
| Timeout       | 1 ~ 60 s                  | 20 s      | Match time limit                  |
| Chunk         | 50 ~ 2000 chars (step 50) | 100       | Chunk size for text B             |
| Win%          | 50 ~ 200 % (step 10)      | 100 %     | Candidate window width scale      |
| Always on top | checked state             | checked   | Keep the window on top            |
| Auto paste    | checked state             | unchecked | Paste automatically after a match |

The Default column is the startup value taken from `config.toml`. The parameter row uses a
flow layout and wraps as the window narrows.

#### 2.4.3 Input and result

A vertically draggable split:

- Top: the editable Input Text pane (live character count `Length: N` in its top-right)
  and the Match Now button
- Bottom: the read-only Match Result pane and the Copy Result button

#### 2.4.4 Status bar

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

## 3. Configuration reference

The project has three "config"-shaped surfaces and it is worth keeping them
straight: the root **`config.toml`** file holds the 13 startup keys the user
can edit; the **`config.cpp`** module loads that file, clamps every value, and
owns the `default_app_config()` fallback; and the **`config/`** directory holds
the algorithm's tuning TOML (`defaults.toml` baseline + `matcher.toml`
override) which is loaded by `params.cpp`. They share a name but not a purpose
— a user editing startup behaviour touches only `config.toml`; a maintainer
re-tuning the matcher touches only the `config/` directory. `QSettings`, which
remembers UI geometry between runs, is a fourth and separate store.

`config.toml` is the **only external source** of startup defaults, shipped with the
package and holding 13 keys. Lookup order:

1. `config.toml` next to the executable — drop it beside the exe after packaging to change
   parameters without rebuilding
2. The copy installed beside the executable by CMake (`install(FILES config.toml DESTINATION .)`)
3. The repository root when running from source (`paths::resolve_asset_path`, anchored at
   `COTCHER_ASSET_DIR`)

If all three miss, the built-in `default_app_config()` in `config.cpp` applies. A missing
key, a typo, or an out-of-range value falls back to the same-named default; nothing raises.
UI changes affect only the current
run and are **never written back** to this file.

| Key                            | Table   | Range       | Default | Notes                                                             |
| ------------------------------ | ------- | ----------- | ------- | ----------------------------------------------------------------- |
| similarity_threshold           | matcher | 0.01 ~ 1.00 | 0.8     | Similarity threshold as a ratio (UI shows percent, 0.8 = 80%)     |
| time_threshold                 | matcher | 1 ~ 60      | 20.0    | Search timeout, seconds                                           |
| chunk_size                     | matcher | 50 ~ 2000   | 100     | Chunk threshold for text B, characters                            |
| candidate_window_width_percent | matcher | 50 ~ 200    | 100     | Candidate window width scale, integer percent; 100 does not scale |
| auto_paste_enabled             | ui      | boolean     | false   | Auto paste checked at startup                                     |
| always_on_top                  | ui      | boolean     | true    | Always on top checked at startup                                  |
| width                          | window  | 200 ~ 10000 | 500     | Initial window width, pixels                                      |
| height                         | window  | 200 ~ 10000 | 750     | Initial window height, pixels                                     |
| min_width                      | window  | 100 ~ 10000 | 380     | Minimum window width; collapses to `width` when larger            |
| min_height                     | window  | 100 ~ 10000 | 550     | Minimum window height; collapses to `height` when larger          |
| right_margin                   | window  | 0 ~ 500     | 24      | Distance from the right screen edge, pixels                       |
| clipboard_poll_interval        | runtime | 50 ~ 60000  | 500     | Clipboard poll interval, milliseconds                             |
| match_debounce                 | runtime | 1 ~ 60000   | 500     | Match debounce delay, milliseconds                                |

`similarity_threshold` is a ratio, not a percentage: `0.8` matches the UI's `80%`, while
`80` is clamped to `1.00` with a log line and no silent conversion. `min_width` /
`min_height` collapse rather than clamp: a value above `width` / `height` loses to the
latter. A boolean is read strictly from the TOML type — an integer never substitutes for a
boolean key.

`config.toml` and `default_app_config()` in `config.cpp` are two parallel sources of defaults
that must stay in sync — a test asserts they are equal.

### 3.1 Matcher tuning files

The algorithm's numeric knobs (window ratios, strides, gates, weights, punctuation sets
and so on) live as two TOML files in **`config/`**, surfaced through `params.cpp`, which
exposes every value under the same UPPER_CASE names so `matcher.cpp` and its callers stay
unchanged:

- `config/defaults.toml` — the **baseline** the loader reads to build `default_params()`.
  There is no inline copy of these numbers in C++ any more, so this file is treated
  as mandatory infrastructure: if it is missing or malformed, `params.cpp` logs the
  failure and raises rather than let the app match on an incomplete set of
  numbers. A build that forgot to bundle it must fail loudly.
- `config/matcher.toml` — the **override** merged on top of the baseline. It
  ships empty (no overrides). To tune a knob, add only that section and key here; the
  baseline is the reference for what is valid.

The override is looked up the same way `config.toml` is: in a deployed build the copy in
`<exe>/config/` wins (so a released app can be re-tuned without a rebuild), otherwise the
repository's `config/` resolved through `paths::resolve_asset_path`. If the
override is missing, malformed, or a value has the wrong type, that key falls back to the
baseline value and the rejection is logged to `cotcher.log`; the override never raises.

The merge is deliberately strict: an override is accepted only where it has the same shape
as the baseline, `bool` never substitutes for `int` or `float`, an integer is promoted to
`float` when the baseline value is `float`, and single-character list values (the
apostrophe forms) reject empty or multi-character entries. `tests/test_params.cpp` locks
these behaviours in, asserts `config/defaults.toml` is the source of `default_params()`, and
asserts the shipped override introduces no unknown keys.

## 4. Packaging

Packaging is driven by CMake's `package` target: CPack creates the archive and, during
install, calls `windeployqt` / `macdeployqt` to bundle the Qt runtime.

Windows (MSYS2 UCRT64 shell):

```bash
pacman -S mingw-w64-ucrt-x86_64-{gcc,cmake,ninja,qt6-base,tomlplusplus,catch}
cmake --preset windows-ucrt64
cmake --build --preset windows-ucrt64 --target package
```

macOS (Homebrew):

```bash
brew install cmake ninja qt tomlplusplus catch2
cmake --preset macos-arm64
cmake --build --preset macos-arm64 --target package
```

CMake builds three targets: `cotcher_core` (the Qt-free algorithm static library), `cotcher`
(the Qt Widgets executable), and `cotcher_pack` (a small CLI carrying the testable packaging
logic). The `package` target's install rules run in order:

1. Install `cotcher`, `config.toml`, and the `config/` and `assets/` directories — inside
   `cotcher.app/Contents/Resources` on macOS, beside the executable elsewhere
2. Run `windeployqt` / `macdeployqt` to deploy the Qt runtime; on Windows the MinGW runtime
   DLLs are additionally copied from the compiler's bin directory
3. Trim the ICU data DLL (Windows only)
4. Apply the author signature (macOS plist); Windows code signing is off by default and must
   be explicitly enabled
5. Run `cotcher_pack clean-dist` (redundancy check) and `cotcher_pack analyze` (size report)

Any failing step exits non-zero.

Artifacts land under `build/<platform>/dist/`:

| Platform | Artifact                 | Generator       |
| -------- | ------------------------ | --------------- |
| Windows  | `cotcher-windows.zip`    | CPack ZIP       |
| macOS    | `cotcher-macos.dmg`      | CPack DragNDrop |
| Linux    | `cotcher-linux.tar.gz`   | CPack TGZ       |

`rapidfuzz-cpp` is fetched and pinned by CMake via `FetchContent` (v3.4.0); no separate
install is needed.

## 5. Tests

Every layer has regression tests under `tests/`, using Catch2 3:

```bash
ctest --preset windows-ucrt64
```

140 cases, all passing. The Qt-free core suites link only `cotcher_core`:

| Suite                 | Cases | Covers                                                                                                                |
| --------------------- | ----- | --------------------------------------------------------------------------------------------------------------------- |
| `test_config.cpp`     | 32    | defaults, range clamps, type fallbacks, log output, config/log lookup order                                           |
| `test_params.cpp`     | 31    | matcher tuning loader: baseline source, per-key override merge, range guards and fallback                             |
| `test_matcher.cpp`    | 32    | chunked-match position advance, repeated content, window-plan and search-position assertions                          |
| `test_controller.cpp` | 8     | result decisions and the four status-line branches                                                                    |
| `test_encoding.cpp`   | 6     | reference-file decoding ladder: UTF-8 BOM, GB18030, UTF-16, lossy fallback                                            |
| `test_smoke.cpp`      | 3     | text utilities and highlight token extraction                                                                         |
| `test_contract.cpp`   | 1     | cross-language golden: 38 matcher cases regenerated by the C++ fixture generator                                      |
| `test_packaging.cpp`  | 22    | dist helpers (size accounting, redundancy cleanup), env flags, shell-guard, signing gates, ICU whitelist and PE carve |

`test_clipboard.cpp` (5 cases) is the exception: the clipboard suppression state machine
needs Qt (`QObject`/`QTimer`) but no `QApplication`, so it builds as a separate
`cotcher_ui_tests` executable linking `Qt6::Widgets`. It still runs without a display.

The core suites need no Qt at all — `cotcher_core` is a plain static library with no Qt
dependency, so they run on a host without Qt installed.

- `test_config.cpp` covers defaults, range clamps, type fallbacks, log output, and the
  `config.toml` / `cotcher.log` lookup order (next to the executable → asset dir →
  built-in defaults)
- `test_params.cpp` covers the matcher tuning loader: `config/defaults.toml` is the
  source of `default_params()` and its loader raises when the baseline file is missing or
  malformed; the `config/matcher.toml` override merges per key,
  whole-file / per-section / per-key fallbacks reach the baseline, `bool` cannot substitute
  for a numeric key, `int` is promoted when the baseline is `float`, the shipped override
  introduces no unknown keys, and the deployed lookup prefers the copy under `<exe>/config/`
- `test_encoding.cpp` covers the reference-file decoding ladder: UTF-8 with and without
  a BOM, GB18030, UTF-16 with a BOM, and a lossy final pass for undecodable bytes. Every
  supported encoding decodes to the same text, so a file written by a Chinese Windows
  editor still loads as text A
- `test_clipboard.cpp` covers the self-copy suppression state machine (single
  consumption, clearing on timeout, staying armed on a content mismatch) and the
  poll-interval floor
- `test_matcher.cpp` covers chunked-match position advance and repeated-content
  cases, including the uniform-repetition case: the exact-substring fast path returns the
  earliest occurrence, so the walk starts from the front and later chunks keep their search
  space. The suite keeps both a black-box layer and a white-box layer (window-plan and
  search-position assertions)
- `test_controller.cpp` covers result decisions and the four status-line branches
  (auto-paste success, failure, not enabled, and miss). `MatchController` receives its two
  side effects as callables, so tests swap in recorders; a further assertion pins that the
  controller carries no instance state
- `test_packaging.cpp` covers the dist helpers (size accounting and redundancy cleanup),
  env-flag parsing, icon lookup, signing gates, and the ICU trim logic (whitelist
  keep/drop decisions, the remove-list complement, and a synthetic-PE carve parser). The
  helpers accept injectable hooks (platform, environment, tool discovery, removal,
  child-process execution) so tests pin only what they need and point cleanup at a
  temporary directory
- `test_contract.cpp` replays a 38-case golden (`tests/fixtures/contract.toml`) regenerated
  by `src/gen_contract_fixtures.cpp` from the C++ `TextMatcher`, locking the algorithm's
  numeric output against the original Python implementation

The chunk diagnostics have a trap worth knowing: `CHUNK_SIZES` must all stay below
`len(TARGET)`, otherwise a test falls back to a single block and silently stops covering
the chunked path; asserting on the status-bar report (`chunks:` present) is the only
observable proof that chunking actually ran.

For manual runs of the GUI there is a matched fixture pair: `tests/fixtures/reference.txt`
(2 186 characters, seven paragraphs) and `tests/fixtures/input.txt` (1 861 characters,
about 85 % of text A)
— the six paragraphs following the opening one, with four phrases edited. Load the first as
the reference text and paste the second as text B; under the defaults (80 %, chunk 100) the
run reports roughly 97 % similarity across 19 chunks and recovers the span starting at
offset 301. The edits are deliberate: a verbatim copy would highlight every word and prove
nothing about the highlighter. Both files are tracked even though `*.txt` is ignored
repository-wide.

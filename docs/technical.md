# Cotcher — Technical Documentation

Engineering details behind the README: module layering, threading, the matching
algorithm, UI internals, the configuration reference, logging, the release pipeline,
and the test net.

## Contents

- [1. Module map and dependency layering](#1-module-map-and-dependency-layering)
- [2. Execution model](#2-execution-model)
- [3. Matching algorithm](#3-matching-algorithm)
- [4. Clipboard monitoring and self-copy suppression](#4-clipboard-monitoring-and-self-copy-suppression)
- [5. Auto paste](#5-auto-paste)
- [6. UI internals](#6-ui-internals)
- [7. Configuration reference](#7-configuration-reference)
- [8. Logging](#8-logging)
- [9. Packaging, signing and release](#9-packaging-signing-and-release)
- [10. Tests](#10-tests)

## 1. Module map and dependency layering

The source is layered with one-way dependencies: `main` depends on the five
responsibility modules plus `config` / `paths`; `controller` depends only on `matcher`'s
data types; `clipboard` and `paste` take only the logger name from `config`; `matcher`,
`layout`, and `paste` import nothing from this project.

All modules stay at the repository root and never move into a subpackage:
`resolve_asset_path` resolves against the directory holding `paths.py` (replaced by
`sys._MEIPASS` when frozen), so moving `paths.py` into a subpackage breaks **source runs**
for `config.toml` and `assets/icon.svg` while the frozen build keeps working — a failure
that appears only when running from source and is therefore hard to spot, which is why
"every module at the repository root" is a hard constraint.

```text
cotcher/
├── main.py                        # Window, thread-pool bridge, entry point: MainWindow / MatchSignals / MatchTask / main()
├── matcher.py                     # Matching algorithm, no Qt: TextMatcher / run_match / MatchResult / MatchOutcome
├── controller.py                  # Result decisions and wording, no Qt: MatchController / MatchPresentation
├── clipboard.py                   # Clipboard polling and self-copy suppression: ClipboardMonitor
├── paste.py                       # Paste-key injection, branched per platform: auto_paste()
├── layout.py                      # Flow layout for the parameter row: FlowLayout
├── config.py                      # Config layer: built-in defaults, config.toml reading and clamping
├── params.py                      # Matcher tuning loader: reads config/defaults.toml, merges the override, no Qt
├── paths.py                       # Resource path resolution, source runs and onefile builds alike
├── config.toml                    # External source of startup defaults, shipped with the package
├── config/                        # Matcher tuning TOML, shipped with the package
│   ├── defaults.toml              # Baseline tuning constants (DEFAULT_PARAMS is loaded from here)
│   └── matcher_params.toml        # Editable override merged on top of defaults.toml (ships empty)
├── tests/
│   ├── __init__.py                # Package marker so unittest discovery recurses into tests/
│   ├── fixtures/
│   │   ├── reference.txt          # Manual GUI run: reference text A
│   │   └── input.txt              # Manual GUI run: text B, about 85 % of text A
│   ├── test_config.py             # Config layer regression tests, standard library only
│   ├── test_params.py             # Matcher tuning loader: TOML overrides, per-key fallback, frozen lookup
│   ├── test_clipboard.py          # Self-copy suppression state machine, no QApplication needed
│   ├── test_matcher.py            # Chunked matching regression tests, algorithm layer only
│   ├── test_controller.py         # Result decisions and wording branches, policy layer only
│   └── test_build.py              # Build script dist/ helper regression tests
├── logs/                          # Created on the first source run; holds cotcher.log (git-ignored)
├── tools/
│   ├── __init__.py                # Package marker so the tests can import tools.build
│   └── build.py                   # PyInstaller build script anchored at the repository root
├── pyproject.toml                 # Project metadata, dependencies, ruff config
├── uv.lock                        # uv lockfile
├── assets/
│   ├── icon.svg                   # Source icon (window icon, also the macOS .icns source)
│   ├── icon.icns                  # macOS icon
│   └── icon.ico                   # Windows icon
├── .github/workflows/
│   ├── ci.yml
│   └── release.yml
├── README.md
└── LICENSE
```

## 2. Execution model

- Searching runs in a **thread pool** (one serial worker); the GUI thread only dispatches
  requests and renders results, so a long text B no longer freezes the window
- Results return to the GUI thread through a signal and are rendered there —
  highlighting, clipboard writes, and paste injection all happen on the main thread
- `controller.py` decides hit or miss, whether to copy, whether to paste, and which status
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

The two in-process flowcharts (watch and trigger; search and output) are in the README
under *Workflow*.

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
| Windows | `ctypes` injects Ctrl+V through `keybd_event` |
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

## 7. Configuration reference

The project has three "config"-shaped surfaces and it is worth keeping them
straight: the root **`config.toml`** file holds the 13 startup keys the user
can edit; the **`config.py`** module loads that file, clamps every value, and
owns the `DEFAULT_APP_CONFIG` fallback; and the **`config/`** directory holds
the algorithm's tuning TOML (`defaults.toml` baseline + `matcher_params.toml`
override) which is loaded by `params.py`. They share a name but not a purpose
— a user editing startup behaviour touches only `config.toml`; a maintainer
re-tuning the matcher touches only the `config/` directory. `QSettings`, which
remembers UI geometry between runs, is a fourth and separate store.

`config.toml` is the **only external source** of startup defaults, shipped with the
package and holding 13 keys. Lookup order:

1. `config.toml` next to the executable — drop it beside the exe after packaging to change
   parameters without rebuilding
2. The copy bundled in the package (injected by `tools/build.py` through
   `--add-data=config.toml:.`; under onefile it unpacks to a temporary directory and is
   deleted on exit)
3. The repository root when running from source

If all three miss, the built-in `DEFAULT_APP_CONFIG` in `config.py` applies. A missing
key, a typo, or an out-of-range value falls back to the same-named default and is written
to the log (see [Logging](#8-logging)); nothing raises. UI changes affect only the current
run and are **never written back** to this file.

| Key | Table | Range | Default | Notes |
| --- | --- | --- | --- | --- |
| similarity_threshold | matcher | 0.01 ~ 1.00 | 0.8 | Similarity threshold as a ratio (UI shows percent, 0.8 = 80%) |
| time_threshold | matcher | 1 ~ 60 | 20.0 | Search timeout, seconds |
| chunk_size | matcher | 50 ~ 2000 | 100 | Chunk threshold for text B, characters |
| candidate_window_width_percent | matcher | 50 ~ 200 | 100 | Candidate window width scale, integer percent; 100 does not scale |
| auto_paste_enabled | ui | boolean | false | Auto paste checked at startup |
| always_on_top | ui | boolean | true | Always on top checked at startup |
| width | window | 200 ~ 10000 | 500 | Initial window width, pixels |
| height | window | 200 ~ 10000 | 750 | Initial window height, pixels |
| min_width | window | 100 ~ 10000 | 380 | Minimum window width; collapses to `width` when larger |
| min_height | window | 100 ~ 10000 | 550 | Minimum window height; collapses to `height` when larger |
| right_margin | window | 0 ~ 500 | 24 | Distance from the right screen edge, pixels |
| clipboard_poll_interval | runtime | 50 ~ 60000 | 500 | Clipboard poll interval, milliseconds |
| match_debounce | runtime | 1 ~ 60000 | 500 | Match debounce delay, milliseconds |

`similarity_threshold` is a ratio, not a percentage: `0.8` matches the UI's `80%`, while
`80` is clamped to `1.00` with a log line and no silent conversion. `min_width` /
`min_height` collapse rather than clamp: a value above `width` / `height` loses to the
latter. A boolean is read strictly — since `bool` is a subclass of `int`, the numeric
reader must exclude `bool` before accepting an integer.

`config.toml` and `DEFAULT_APP_CONFIG` in `config.py` are two parallel sources of defaults
that must stay in sync — a test asserts they are equal.

### 7.1 Matcher tuning files

The algorithm's numeric knobs (window ratios, strides, gates, weights, punctuation sets
and so on) used to sit as module-level constants at the top of `matcher.py`. They now
live as two TOML files in **`config/`**, surfaced through `params.py`, which re-exports
every value under the same UPPER_CASE names so `matcher.py` and its callers stay
unchanged:

- `config/defaults.toml` — the **baseline** the loader reads to build `DEFAULT_PARAMS`.
  There is no inline copy of these numbers in Python any more, so this file is treated
  as mandatory infrastructure: if it is missing or malformed, `params.py` logs the
  failure and raises at import rather than let the app match on an incomplete set of
  numbers. A build that forgot to bundle it must fail loudly.
- `config/matcher_params.toml` — the **override** merged on top of the baseline. It
  ships empty (no overrides). To tune a knob, add only that section and key here; the
  baseline is the reference for what is valid.

The override is looked up the same way `config.toml` is: under a frozen build the copy in
`<exe>/config/` wins (so a released app can be re-tuned without a rebuild), otherwise the
bundled copy under `_MEIPASS/config/`, and from source the repository's `config/`. If the
override is missing, malformed, or a value has the wrong type, that key falls back to the
baseline value and the rejection is logged to `cotcher.log`; the override never raises.

The merge is deliberately strict: an override is accepted only where it has the same shape
as the baseline, `bool` never substitutes for `int` or `float`, an integer is promoted to
`float` when the baseline value is `float`, and single-character list values (the
apostrophe forms) reject empty or multi-character entries. `tests/test_params.py` locks
these behaviours in, asserts `config/defaults.toml` is the source of `DEFAULT_PARAMS`, and
asserts the shipped override introduces no unknown keys.

## 8. Logging

Diagnostics go to `cotcher.log` next to the executable, or to `logs/cotcher.log` when
running from source. The file rotates at 512 KiB and keeps 3 backups.

Builds use `--windowed`, where PyInstaller sets `sys.stdout` / `sys.stderr` to `None` and
built-in `print()` is silently dropped — this file is therefore the GUI build's only
after-the-fact trail. It records:

- `config.toml` read failures, plus each key's range clamp and type fallback
- Clipboard polling errors and auto-paste failures
- Match and result-rendering exceptions, with tracebacks

Each line is `time level logger: message`. If the log path is not writable (a read-only
install directory, for example) records are dropped and the program still starts.

## 9. Packaging, signing and release

```bash
uv run python tools/build.py
```

The flow is: clean `build/` `dist/` `__pycache__/` → PyInstaller → author signature →
optional Windows code signing → `dist/` redundancy check → size report → platform
installer. Any failing step exits non-zero.

### 9.1 Redundancy check

The check **reports only, never deletes** by default: every hit is listed, and deletion
needs `COTCHER_CLEAN_DIST=1`. Pattern-based bulk deletion is unsafe for frozen artifacts —
a `--onedir` bundle keeps `*.pyd` / `*.so` / `*.dylib` right beside the executable, and
removing them breaks the artifact while the build still reports success. Use PyInstaller's
`--exclude-module` to actually slim it down.

### 9.2 Artifacts

| Platform | Artifact |
| --- | --- |
| Windows | `cotcher-windows.zip` (contains `dist/cotcher.exe`) |
| macOS | `cotcher-macos.dmg` (UDZO, contains `dist/cotcher.app`) |
| Linux | `cotcher-linux.tar.gz` (contains `dist/cotcher`) |

Linux artifacts are not produced by Release: `release.yml` builds only on Windows and
macOS; run `uv run python tools/build.py` on a Linux host when needed.

### 9.3 PyInstaller arguments

```bash
python -m PyInstaller main.py \
    --name=cotcher --windowed --onefile --clean --noconfirm \
    --strip --optimize=2 --noupx \
    --add-data=assets/icon.svg:assets \
    --add-data=config.toml:. \
    --add-data=config/defaults.toml:config \
    --add-data=config/matcher_params.toml:config
```

`--add-data` uses `;` on Windows and `:` elsewhere. macOS additionally gets
`--osx-bundle-identifier=com.cotcher.app`, plus `--icon=<generated .icns>` when available;
Windows gets `--icon` when `assets/icon.ico` exists.

### 9.4 Icons

| Platform | Source | Fallback |
| --- | --- | --- |
| Windows | `assets/icon.ico` | omit `--icon` and use the PyInstaller default |
| macOS | `assets/icon.svg` generates `assets/icon.icns`; an existing `.icns` is used directly | omit `--icon` when the SVG, a tool, or the conversion is missing |

macOS icon generation relies on the system tools `rsvg-convert` and `iconutil`.

### 9.5 Author signature

After building, `CotcherAuthorSignature` and `NSHumanReadableCopyright` are written into
`dist/cotcher.app/Contents/Info.plist`, taking their values from `AUTHOR_SIGNATURE` in
`tools/build.py`. A failure here only warns and does not stop the build.

### 9.6 Windows code signing

Off by default, explicitly enabled. It signs `dist/cotcher.exe` with a SHA256 file digest
and a timestamp.

| Variable | Meaning |
| --- | --- |
| `COTCHER_WINDOWS_SIGN` | `1`/`true`/`yes`/`on` enables signing |
| `WINDOWS_SIGN_CERT_FILE` | Certificate file (.pfx), optionally paired with `WINDOWS_SIGN_CERT_PASSWORD` |
| `WINDOWS_SIGN_CERT_SHA1` | Certificate thumbprint, an alternative to the file |
| `WINDOWS_SIGNTOOL_PATH` | `signtool` path, defaults to `signtool` on PATH |
| `WINDOWS_SIGN_TIMESTAMP_URL` | Timestamp service, defaults to `http://timestamp.digicert.com` |

Enabled without a certificate, or a non-zero `signtool` exit, fails the build with an error
message.

PowerShell example:

```powershell
$env:COTCHER_WINDOWS_SIGN = "1"
$env:WINDOWS_SIGN_CERT_FILE = "C:\cert\cotcher.pfx"
$env:WINDOWS_SIGN_CERT_PASSWORD = "your-password"
python .\tools\build.py
```

### 9.7 Continuous integration

| Workflow | Trigger | Contents |
| --- | --- | --- |
| `ci.yml` | Push to `main`/`develop` (except `v*` tags), PR to `main` | On the windows-latest and macos-latest matrix: `uv sync --locked`, regression tests, and `uv run python tools/build.py` |
| `release.yml` | `v*` tag push or manual dispatch | Creates a Release, builds on Windows and macOS, and uploads `cotcher-windows.zip` and `cotcher-macos.dmg` |

Both workflows pin Python 3.14.

## 10. Tests

The config layer, the matcher, the clipboard suppression state machine, the result
decisions, and the build script each have regression tests under `tests/`, using the
standard library `unittest` with no extra dependencies:

```bash
uv run python -m unittest discover -s tests -t .
```

118 cases plus one `expectedFailure`: config 29, params 23, matcher 25, controller 10,
build 26, clipboard 5. Both `-t .` and `tests/__init__.py` are required for discovery to
recurse.

All six suites need no Qt at all (config, params, matcher, controller, build, clipboard):
with PySide6 and shiboken6 blocked through `sys.meta_path`, every one of their cases still
passes and `sys.modules` ends up with zero Qt entries. Each can therefore run on the
system interpreter:

```bash
python -m unittest tests.test_config
python -m unittest tests.test_params
python -m unittest tests.test_matcher
python -m unittest tests.test_controller
```

- `tests/test_config.py` covers defaults, range clamps, type fallbacks, log output, and the
  `config.toml` / `cotcher.log` lookup order (next to the executable → `_MEIPASS` →
  built-in defaults)
- `tests/test_params.py` covers the matcher tuning loader: `config/defaults.toml` is the
  source of `DEFAULT_PARAMS` and its loader raises when the baseline file is missing or
  malformed; the `config/matcher_params.toml` override merges per key,
  whole-file / per-section / per-key fallbacks reach the baseline, `bool` cannot substitute
  for a numeric key, `int` is promoted when the baseline is `float`, the shipped override
  introduces no unknown keys, and the frozen lookup prefers the copy under `<exe>/config/`
- `tests/test_clipboard.py` covers the self-copy suppression state machine (single
  consumption, clearing on timeout, staying armed on a content mismatch) and the
  poll-interval floor; `ClipboardMonitor` constructs without a `QApplication`, so this
  suite needs no Qt event loop either
- `tests/test_matcher.py` covers chunked-match position advance and repeated-content
  cases. One case is marked `expectedFailure`, recording an unfixed edge case: when text A
  repeats a single sentence evenly, a perfect-scoring window may land at the tail and push
  later chunks out of the search space. The suite keeps both a black-box layer and a
  white-box layer (window-plan and search-position assertions); mutation runs showed the
  black-box assertions alone have no discriminating power there
- `tests/test_controller.py` covers result decisions and the four status-line branches
  (auto-paste success, failure, not enabled, and miss). `MatchController` receives its two
  side effects as callables, so tests swap in recorders; a further assertion pins that the
  controller carries no instance state
- `tests/test_build.py` covers the two `dist/` helpers in the build script (size accounting
  and redundancy cleanup): both accept a `dist_dir` so they can point at a temporary
  directory, and cleanup reports only by default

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

# Cotcher

Cotcher (Copy-and-Matcher) is a clipboard-driven text matching tool: it watches the system clipboard, searches a reference text file for the passage most similar to the clipboard content, and displays the result with the shared words highlighted.

The UI is built on PySide6, fuzzy matching uses rapidfuzz, and packaging uses PyInstaller.

## Features

- Watches the system clipboard and feeds every new copy into matching — no manual paste
- Two-stage search over the reference text (coarse pass + refine pass) returning the best passage
- Live similarity percentage and elapsed time; timeouts and below-threshold results report an explicit miss
- Highlights, in bold red, the words of the result that also appear in the input text
- Writes the match back to the clipboard, with optional auto-paste (injects Ctrl/Cmd+V)
- Similarity threshold, timeout, chunk size, and window width scale are adjustable in the UI
- Remembers the directory of the last opened reference file

## Workflow

1. Pick a reference text file; its full content is text A (reference text)
2. Copy text in any application; the monitor takes the clipboard content as text B
3. Search text A for the passage most similar to text B; that passage is text C
4. Judge against the similarity threshold:
   - similarity >= threshold: show text C with shared English words in bold red, plus similarity and elapsed time
   - similarity < threshold: the result pane shows `No sufficiently similar match found`
5. On success, write text C to the clipboard; if Auto paste is enabled, also inject the paste shortcut into the active window

A search timeout (elapsed time over the time threshold), an empty text B, and the absence of any candidate start position all return a result with `found == False`. That flag alone decides a hit — no longer a comparison against a sentinel string, which was indistinguishable from real content and which made empty text and timeouts share one branch.

The in-process paths of this workflow follow, split into "watch and trigger" and "search and output".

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

### Execution model

- Searching runs in a **thread pool** (one serial worker); the GUI thread only dispatches requests and renders results, so a long text B no longer freezes the window
- Results return to the GUI thread through a signal and are rendered there — highlighting, clipboard writes, and paste injection all happen on the main thread
- `controller.py` decides hit or miss, whether to copy, whether to paste, and which status line to write; the module does not depend on Qt, and both side effects (clipboard write, paste injection) are passed in with the call, so the window only renders what it returns
- Only one match runs at a time: a text B arriving mid-run **keeps only the newest**, and the earlier result is dropped along with its side effects, so continuous editing never builds a queue
- Closing the window waits for the in-flight match, bounded by that match's own time threshold

## Matching algorithm

### Search parameters

The values below derive from the length of text B and the UI settings.

| Parameter | Code | Value |
| --- | --- | --- |
| Window length base ratio | `base_min_ratio` / `base_max_ratio` | 0.90 ~ 1.35 × len(B) |
| Window width scale | `candidate_window_width_scale` | Win% / 100 (UI 0.5 ~ 2.0) |
| Context extension | `extra_length` | max(4, 8% × len(B)), once on each side |
| Coarse stride | `coarse_stride` | max(1, core_mid // 6) |
| Refine radius | `refine_radius` | max(2, coarse_stride × 3) |

The window-length interval is centred at 1.125; Win% scales its half-width proportionally, floored at 0.55.

### Two-stage search

1. Coarse: slide a window of core_mid length along text A in `coarse_stride` steps, score with `fuzz.WRatio`, and keep the best start positions (at most 48); the current position and the end of text A are always included.
2. Refine: for each coarse start, search within `±refine_radius` at half-step granularity, evaluating candidate lengths one by one (all lengths enumerated when the span is <= 14, otherwise sampled by `length_step`).
3. Return immediately when similarity reaches 1.0.

### Similarity scoring

Refining a single window first runs a fast `fuzz.WRatio` gate: below `max(best score × 100 − 10, threshold × 100 − 20, 30)` the WRatio value is returned as is and the rest is skipped; otherwise the weighted blend is returned:

```text
ratio × 0.50 + WRatio × 0.35 + partial_ratio × 0.15
```

### Chunked matching

When text B is longer than Chunk (100 characters by default in the UI) it is split into chunks searched in order:

- Each chunk continues from the previous hit and backs up `max(4, chunk length / 8)` characters so sentences are not skipped
- Any chunk without a match, or insufficient remaining time, fails the whole run (**deliberate**: stitching partial hits cannot guarantee continuity, and an explicit miss beats a half match)
- When every chunk hits, the run picks the better of "chunks concatenated" and "one continuous span (smallest start → largest end, after boundary recovery)"; the final similarity is the larger of the mean chunk similarity and the merged similarity

100 characters is the UI default: smaller chunks mean shorter strings per refine pass, so total cost drops (measured on a 600-character text B: 0.61 s at 100 chars/chunk, 0.75 s at 200; on 8 000 characters: 7.7 s at 100, 18.3 s at 500 — the latter close to the 20 s default timeout).

Coarse starts are refined in ascending position order and ties go to the earliest position — awarding a tie to a later occurrence would push the cursor to the end of the text and starve the remaining chunks.

Merging uses a different weight set: `ratio × 0.55 + WRatio × 0.35 + partial_ratio × 0.10`, weakening the partial-match bias further than the refine stage does.

### Boundary recovery

Using the alignment from `fuzz.partial_ratio_alignment` as an anchor, the window drops noise and takes back characters missing at both ends, then two finishing steps:

- Word snapping: ASCII words and contractions (`it's`, `don't`) are never cut
- Sentence-tail punctuation: consume up to 8 of `.,!?;:)]}"`

If both ratio and WRatio end up more than 1 point below the original window, recovery is discarded and the original window kept.

### Position advance

After a hit the cursor advances to the **end of the recovered match**; if the window core ends earlier, the core end is used, and it never rewinds past the start of this search. The next match continues from there by default, forming a sequentially advancing match series.

## UI

The window opens at 500 × 750 (minimum 380 × 550), docked to the right screen edge and vertically centred, with the Fusion style and `assets/icon.svg` as its icon.

### Reference file

- The label shows the selected filename; `Reference Text: No file selected` when none is chosen
- The file dialog defaults to the last used directory, or the program directory when there is no record; filters `*.txt` and `*.md`
- The directory is stored in QSettings (organisation `Cotcher`, application `TextMatcher`, key `last_directory`)

### Parameter row

| Control | Range | Default | Effect |
| --- | --- | --- | --- |
| Similarity | 1 ~ 100 % | 80 % | Similarity threshold |
| Timeout | 1 ~ 60 s | 20 s | Match time limit |
| Chunk | 50 ~ 2000 chars (step 50) | 200 | Chunk size for text B |
| Win% | 50 ~ 200 % (step 10) | 100 % | Candidate window width scale |
| Always on top | checked state | checked | Keep the window on top |
| Auto paste | checked state | unchecked | Paste automatically after a match |

The parameter row uses a flow layout and wraps as the window narrows.

### Input and result

A vertically draggable split:

- Top: the editable Input Text pane (live character count `Length: N` in its top-right) and the Match Now button
- Bottom: the read-only Match Result pane and the Copy Result button

### Status bar

The left side is the status text, covering waiting for input, file load success or failure, match success (with the three auto-copy and auto-paste outcomes), no match, and copied to the clipboard; after a match it appends window diagnostics:

```text
Window length before expansion: X~Y, after expansion: A~B, chunks: N, coarse candidates: C, refined windows: R
```

The right side is the monitor indicator:

- `● Auto-monitoring clipboard` (green) — polling
- `● Clipboard monitor stopped` (grey) — stopped

## Clipboard monitoring and self-copy suppression

- Monitoring polls on the main thread with a QTimer, 500 ms by default (50 ms floor); a content change fills the input pane and arms the 500 ms match debounce
- Empty text never triggers a match
- When the app writes the clipboard itself (auto-copying a result) it registers a suppression entry: a window of `max(1.0, interval / 1000 + 0.2)` seconds, consumed once, swallowing only the immediately following detection of the same content so a result is not taken as the next text B
- Stopping the monitor or closing the window clears the suppression state

## Auto paste

After the result is written to the clipboard, an enabled Auto paste injects the paste shortcut into the active window:

| Platform | Implementation |
| --- | --- |
| Windows | `ctypes` injects Ctrl+V through `keybd_event` |
| macOS | `osascript` makes System Events send Cmd+V |
| Linux | unsupported; the status bar reports auto-paste failed/unsupported |

## Install and run

### Requirements

- Python >= 3.14
- Runtime dependencies: `pyside6-essentials`, `rapidfuzz`
- Packaging dependency: `pyinstaller`

The project is managed with uv; dependencies are declared in `pyproject.toml` and pinned in `uv.lock`.

### Install

```bash
uv sync
```

### Run

```bash
uv run python main.py
```

With `.venv` activated, `python main.py` works as well.

## Startup configuration (config.toml)

`config.toml` is the **only external source** of startup defaults, shipped with the package and holding 13 keys. Lookup order:

1. `config.toml` next to the executable — drop it beside the exe after packaging to change parameters without rebuilding
2. The copy bundled in the package (injected by `build.py` through `--add-data=config.toml:.`; under onefile it unpacks to a temporary directory and is deleted on exit)
3. The repository root when running from source

If all three miss, the built-in `DEFAULT_APP_CONFIG` in `config.py` applies. A missing key, a typo, or an out-of-range value falls back to the same-named default and is written to the log (see "Logging"); nothing raises. UI changes affect only the current run and are **never written back** to this file.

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

`similarity_threshold` is a ratio, not a percentage: `0.8` matches the UI's `80%`, while `80` is clamped to `1.00` with a log line and no silent conversion. `min_width` / `min_height` collapse rather than clamp: a value above `width` / `height` loses to the latter.

`config.toml` and `DEFAULT_APP_CONFIG` in `config.py` are two parallel sources of defaults that must stay in sync — a test asserts they are equal.

## Logging

Diagnostics go to `cotcher.log` next to the executable, or to the repository root when running from source. The file rotates at 512 KiB and keeps 3 backups.

Builds use `--windowed`, where PyInstaller sets `sys.stdout` / `sys.stderr` to `None` and built-in `print()` is silently dropped — this file is therefore the GUI build's only after-the-fact trail. It records:

- `config.toml` read failures, plus each key's range clamp and type fallback
- Clipboard polling errors and auto-paste failures
- Match and result-rendering exceptions, with tracebacks

Each line is `time level logger: message`. If the log path is not writable (a read-only install directory, for example) records are dropped and the program still starts.

## Packaging

```bash
uv run python build.py
```

The flow is: clean `build/` `dist/` `__pycache__/` → PyInstaller → author signature → optional Windows code signing → `dist/` redundancy check → size report → platform installer. Any failing step exits non-zero.

The redundancy check **reports only, never deletes** by default: every hit is listed, and deletion needs `COTCHER_CLEAN_DIST=1`. Pattern-based bulk deletion is unsafe for frozen artifacts — a `--onedir` bundle keeps `*.pyd` / `*.so` / `*.dylib` right beside the executable, and removing them breaks the artifact while the build still reports success. Use PyInstaller's `--exclude-module` to actually slim it down.

### Artifacts

| Platform | Artifact |
| --- | --- |
| Windows | `cotcher-windows.zip` (contains `dist/cotcher.exe`) |
| macOS | `cotcher-macos.dmg` (UDZO, contains `dist/cotcher.app`) |
| Linux | `cotcher-linux.tar.gz` (contains `dist/cotcher`) |

Linux artifacts are not produced by Release: `release.yml` builds only on Windows and macOS; run `uv run python build.py` on a Linux host when needed.

### PyInstaller arguments

```bash
python -m PyInstaller main.py \
    --name=cotcher --windowed --onefile --clean --noconfirm \
    --strip --optimize=2 --noupx \
    --add-data=assets/icon.svg:assets \
    --add-data=config.toml:.
```

`--add-data` uses `;` on Windows and `:` elsewhere. macOS additionally gets `--osx-bundle-identifier=com.cotcher.app`, plus `--icon=<generated .icns>` when available; Windows gets `--icon` when `assets/icon.ico` exists.

### Icons

| Platform | Source | Fallback |
| --- | --- | --- |
| Windows | `assets/icon.ico` | omit `--icon` and use the PyInstaller default |
| macOS | `assets/icon.svg` generates `assets/icon.icns`; an existing `.icns` is used directly | omit `--icon` when the SVG, a tool, or the conversion is missing |

macOS icon generation relies on the system tools `rsvg-convert` and `iconutil`.

### Author signature

After building, `CotcherAuthorSignature` and `NSHumanReadableCopyright` are written into `dist/cotcher.app/Contents/Info.plist`, taking their values from `AUTHOR_SIGNATURE` in `build.py`. A failure here only warns and does not stop the build.

### Windows code signing

Off by default, explicitly enabled. It signs `dist/cotcher.exe` with a SHA256 file digest and a timestamp.

| Variable | Meaning |
| --- | --- |
| `COTCHER_WINDOWS_SIGN` | `1`/`true`/`yes`/`on` enables signing |
| `WINDOWS_SIGN_CERT_FILE` | Certificate file (.pfx), optionally paired with `WINDOWS_SIGN_CERT_PASSWORD` |
| `WINDOWS_SIGN_CERT_SHA1` | Certificate thumbprint, an alternative to the file |
| `WINDOWS_SIGNTOOL_PATH` | `signtool` path, defaults to `signtool` on PATH |
| `WINDOWS_SIGN_TIMESTAMP_URL` | Timestamp service, defaults to `http://timestamp.digicert.com` |

Enabled without a certificate, or a non-zero `signtool` exit, fails the build with an error message.

PowerShell example:

```powershell
$env:COTCHER_WINDOWS_SIGN = "1"
$env:WINDOWS_SIGN_CERT_FILE = "C:\cert\cotcher.pfx"
$env:WINDOWS_SIGN_CERT_PASSWORD = "your-password"
python .\build.py
```

## Continuous integration

| Workflow | Trigger | Contents |
| --- | --- | --- |
| `ci.yml` | Push to `main`/`develop` (except `v*` tags), PR to `main` | On the windows-latest and macos-latest matrix: `uv sync --locked`, regression tests, and `uv run python build.py` |
| `release.yml` | `v*` tag push or manual dispatch | Creates a Release, builds on Windows and macOS, and uploads `cotcher-windows.zip` and `cotcher-macos.dmg` |

Both workflows pin Python 3.14.

## Tests

The config layer, the matcher, the clipboard suppression state machine, and the build script each have regression tests under `tests/`, using the standard library `unittest` with no extra dependencies:

```bash
uv run python -m unittest discover -s tests -t .
```

`tests/test_config.py` covers defaults, range clamps, type fallbacks, log output, and the `config.toml` / `cotcher.log` lookup order (next to the executable → `_MEIPASS` → built-in defaults). It imports only `config` and **needs no PySide6**, so the system interpreter can run it directly:

```bash
python -m unittest tests.test_config
```

`tests/test_clipboard.py` covers the self-copy suppression state machine (single consumption, clearing on timeout, staying armed on a content mismatch) and the poll-interval floor; `ClipboardMonitor` constructs without a `QApplication`, so this suite needs no Qt event loop either.

`tests/test_matcher.py` covers chunked-match position advance and repeated-content cases. It imports the algorithm layer `matcher`, and `matcher.py` does not depend on PySide6, so nothing beyond rapidfuzz is required:

```bash
python -m unittest tests.test_matcher
```

One case is marked `expectedFailure`, recording an unfixed edge case: when text A repeats a single sentence evenly, a perfect-scoring window may land at the tail first and push later chunks out of the search space.

`tests/test_controller.py` covers result decisions and the four status-line branches (auto-paste success, failure, not enabled, and miss), again with no Qt: `MatchController` receives its two side effects as callables, so tests can swap in recorders.

```bash
python -m unittest tests.test_controller
```

`tests/test_build.py` covers the two `dist/` helpers in the build script (size accounting and redundancy cleanup): both accept a `dist_dir` so they can point at a temporary directory, and cleanup reports only by default.

## Project layout

The source is layered with one-way dependencies: `main` depends on the five responsibility modules plus `config` / `paths`; `controller` depends only on `matcher`'s data types; `clipboard` and `paste` take only the logger name from `config`; `matcher`, `layout`, and `paste` import nothing from this project.

Public names that were split out are still re-exported by `main` (see its `__all__`), so `from main import TextMatcher` keeps working.

All modules stay at the repository root and never move into a subpackage: `resolve_asset_path` resolves against the directory holding `paths.py` (replaced by `sys._MEIPASS` when frozen), so moving `paths.py` into a subpackage breaks **source runs** for `config.toml` and `assets/icon.svg` while the frozen build keeps working — a failure that appears only when running from source and is therefore hard to spot, which is why "every module at the repository root" is a hard constraint.

```text
cotcher/
├── main.py                        # Window, thread-pool bridge, entry point: MainWindow / MatchSignals / MatchTask / main()
├── matcher.py                     # Matching algorithm, no Qt: TextMatcher / run_match / MatchResult / MatchOutcome
├── controller.py                  # Result decisions and wording, no Qt: MatchController / MatchPresentation
├── clipboard.py                   # Clipboard polling and self-copy suppression: ClipboardMonitor
├── paste.py                       # Paste-key injection, branched per platform: auto_paste()
├── layout.py                      # Flow layout for the parameter row: FlowLayout
├── config.py                      # Config layer: built-in defaults, config.toml reading and clamping
├── paths.py                       # Resource path resolution, source runs and onefile builds alike
├── config.toml                    # External source of startup defaults, shipped with the package
├── build.py                       # PyInstaller build script
├── tests/
│   ├── __init__.py                # Package marker so unittest discovery recurses into tests/
│   ├── test_config.py             # Config layer regression tests, standard library only
│   ├── test_clipboard.py          # Self-copy suppression state machine, no QApplication needed
│   ├── test_matcher.py            # Chunked matching regression tests, algorithm layer only
│   ├── test_controller.py         # Result decisions and wording branches, policy layer only
│   └── test_build.py              # Build script dist/ helper regression tests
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

## License

GNU General Public License v3.0; see `LICENSE` for the full text.

# Cotcher — Development

Engineering reference for maintainers: configuration, logging, packaging/signing/release,
and the test net. For system design and behavior, see [design.md](design.md); for
installation and usage, start with the [README](../README.md).

## Contents

- [1. Configuration reference](#1-configuration-reference)
  - [1.1 Matcher tuning files](#11-matcher-tuning-files)
- [2. Logging](#2-logging)
- [3. Packaging, signing and release](#3-packaging-signing-and-release)
  - [3.1 Redundancy check](#31-redundancy-check)
  - [3.2 Artifacts](#32-artifacts)
  - [3.3 PyInstaller arguments](#33-pyinstaller-arguments)
  - [3.4 Icons](#34-icons)
  - [3.5 Author signature](#35-author-signature)
  - [3.6 Windows code signing](#36-windows-code-signing)
  - [3.7 Continuous integration](#37-continuous-integration)
- [4. Tests](#4-tests)

## 1. Configuration reference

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
to the log (see [Logging](#2-logging)); nothing raises. UI changes affect only the current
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

### 1.1 Matcher tuning files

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

## 2. Logging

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

## 3. Packaging, signing and release

```bash
uv run python tools/build.py
```

The flow is: clean `build/` `dist/` `__pycache__/` → PyInstaller → author signature →
optional Windows code signing → `dist/` redundancy check → size report → platform
installer. Any failing step exits non-zero.

### 3.1 Redundancy check

The check **reports only, never deletes** by default: every hit is listed, and deletion
needs `COTCHER_CLEAN_DIST=1`. Pattern-based bulk deletion is unsafe for frozen artifacts —
a `--onedir` bundle keeps `*.pyd` / `*.so` / `*.dylib` right beside the executable, and
removing them breaks the artifact while the build still reports success. Use PyInstaller's
`--exclude-module` to actually slim it down.

### 3.2 Artifacts

| Platform | Artifact |
| --- | --- |
| Windows | `cotcher-windows.zip` (contains `dist/cotcher.exe`) |
| macOS | `cotcher-macos.dmg` (UDZO, contains `dist/cotcher.app`) |
| Linux | `cotcher-linux.tar.gz` (contains `dist/cotcher`) |

Linux artifacts are not produced by Release: `release.yml` builds only on Windows and
macOS; run `uv run python tools/build.py` on a Linux host when needed.

### 3.3 PyInstaller arguments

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

### 3.4 Icons

| Platform | Source | Fallback |
| --- | --- | --- |
| Windows | `assets/icon.ico` | omit `--icon` and use the PyInstaller default |
| macOS | `assets/icon.svg` generates `assets/icon.icns`; an existing `.icns` is used directly | omit `--icon` when the SVG, a tool, or the conversion is missing |

macOS icon generation relies on the system tools `rsvg-convert` and `iconutil`.

### 3.5 Author signature

After building, `CotcherAuthorSignature` and `NSHumanReadableCopyright` are written into
`dist/cotcher.app/Contents/Info.plist`, taking their values from `AUTHOR_SIGNATURE` in
`tools/build.py`. A failure here only warns and does not stop the build.

### 3.6 Windows code signing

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

### 3.7 Continuous integration

| Workflow | Trigger | Contents |
| --- | --- | --- |
| `ci.yml` | Push to `main`/`develop` (except `v*` tags), PR to `main` | On the windows-latest and macos-latest matrix: `uv sync --locked`, regression tests, and `uv run python tools/build.py` |
| `release.yml` | `v*` tag push or manual dispatch | Creates a Release, builds on Windows and macOS, and uploads `cotcher-windows.zip` and `cotcher-macos.dmg` |

Both workflows pin Python 3.14.

## 4. Tests

Every layer has regression tests under `tests/`, using the standard library `unittest`
with no extra dependencies:

```bash
uv run python -m unittest discover -s tests -t .
```

145 cases in seven suites, all passing: config 32, params 31, paths 5, matcher 35,
controller 10, clipboard 5, build 27. Both `-t .` and `tests/__init__.py` are required
for discovery to recurse.

Six of the seven suites need no Qt at all (config, params, paths, matcher, controller,
build): with PySide6 and shiboken6 blocked through `sys.meta_path`, all 140 of their
cases still pass and `sys.modules` ends up with zero Qt entries. Each can therefore run
on a Python interpreter without PySide6 installed:

```bash
python -m unittest tests.test_config
python -m unittest tests.test_params
python -m unittest tests.test_paths
python -m unittest tests.test_matcher
python -m unittest tests.test_controller
python -m unittest tests.test_build
```

`tests/test_clipboard.py` is the exception: `clipboard.py` imports `PySide6.QtCore` and
`PySide6.QtWidgets` at module scope, so the suite needs PySide6 importable. It still
constructs `ClipboardMonitor` without a `QApplication` or event loop, so it runs without
a display.

- `tests/test_config.py` covers defaults, range clamps, type fallbacks, log output, and the
  `config.toml` / `cotcher.log` lookup order (next to the executable → `_MEIPASS` →
  built-in defaults)
- `tests/test_params.py` covers the matcher tuning loader: `config/defaults.toml` is the
  source of `DEFAULT_PARAMS` and its loader raises when the baseline file is missing or
  malformed; the `config/matcher_params.toml` override merges per key,
  whole-file / per-section / per-key fallbacks reach the baseline, `bool` cannot substitute
  for a numeric key, `int` is promoted when the baseline is `float`, the shipped override
  introduces no unknown keys, and the frozen lookup prefers the copy under `<exe>/config/`
- `tests/test_paths.py` covers the reference-file decoding ladder: UTF-8 with and without
  a BOM, GB18030, UTF-16 with a BOM, and a lossy final pass for undecodable bytes. Every
  supported encoding decodes to the same text, so a file written by a Chinese Windows
  editor still loads as text A
- `tests/test_clipboard.py` covers the self-copy suppression state machine (single
  consumption, clearing on timeout, staying armed on a content mismatch) and the
  poll-interval floor
- `tests/test_matcher.py` covers chunked-match position advance and repeated-content
  cases, including the uniform-repetition case that once needed an `expectedFailure`: the
  exact-substring `str.find` fast path now returns the earliest occurrence, so the walk
  starts from the front and later chunks keep their search space. The suite keeps both a
  black-box layer and a white-box layer (window-plan and search-position assertions);
  mutation runs showed the black-box assertions alone have no discriminating power there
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

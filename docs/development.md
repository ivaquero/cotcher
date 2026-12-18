# Cotcher — Development

Engineering reference for maintainers: configuration, logging, packaging/signing/release,
and the test net. For system design and behavior, see [design.md](design.md); for
installation and usage, start with the [README](../README.md).

## Contents

- [Contents](#contents)
- [1. Configuration reference](#1-configuration-reference)
  - [1.1 Matcher tuning files](#11-matcher-tuning-files)
- [2. Logging](#2-logging)
- [3. Packaging, signing and release](#3-packaging-signing-and-release)
  - [3.1 Build and package](#31-build-and-package)
  - [3.2 Redundancy check](#32-redundancy-check)
  - [3.3 Artifacts](#33-artifacts)
  - [3.4 Qt runtime deployment](#34-qt-runtime-deployment)
  - [3.5 ICU data trimming (Windows)](#35-icu-data-trimming-windows)
  - [3.6 Icons](#36-icons)
  - [3.7 Author signature](#37-author-signature)
  - [3.8 Windows code signing](#38-windows-code-signing)
  - [3.9 Continuous integration](#39-continuous-integration)
- [4. Tests](#4-tests)

## 1. Configuration reference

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
key, a typo, or an out-of-range value falls back to the same-named default and is written
to the log (see [Logging](#2-logging)); nothing raises. UI changes affect only the current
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

### 1.1 Matcher tuning files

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

## 2. Logging

Diagnostics go to `cotcher.log` next to the executable, or to `logs/cotcher.log` when
running from source. The file rotates at 512 KiB and keeps 3 backups.

The Windows GUI build uses the `WIN32` executable subsystem, so there is no console and
`stderr` is unavailable — this file is therefore the GUI build's only after-the-fact
trail. It records:

- `config.toml` read failures, plus each key's range clamp and type fallback
- Clipboard polling errors and auto-paste failures
- Match and result-rendering exceptions

Each line is `time level logger: message`. If the log path is not writable (a read-only
install directory, for example) records are dropped and the program still starts.

## 3. Packaging, signing and release

### 3.1 Build and package

```bash
cmake --preset windows-ucrt64
cmake --build --preset windows-ucrt64 --target package
```

CMake builds three targets: `cotcher_core` (the Qt-free algorithm/static library),
`cotcher` (the Qt Widgets GUI executable), and `cotcher_pack` (a small CLI carrying the
testable packaging logic). The `package` target runs CPack, whose install rules:

1. Install `cotcher`, `config.toml`, and the `config/` and `assets/` directories
   (on macOS these go inside `cotcher.app/Contents/Resources` so dragging the app to
   Applications carries its config; elsewhere they sit beside the executable)
2. Run `windeployqt`/`macdeployqt` to bundle the Qt runtime beside the executable
3. Trim the ICU data DLL (Windows only, see [3.5](#35-icu-data-trimming-windows))
4. Apply the author signature (macOS plist) and optional Windows code signing
5. Run `cotcher_pack clean-dist` (redundancy check) and `cotcher_pack analyze` (size report)

Any failing install step exits non-zero. The packaging logic itself lives in
`src/packaging.cpp` behind injectable hooks and is covered by `tests/test_packaging.cpp`;
`src/pack_main.cpp` is the thin CLI wrapper CPack invokes.

### 3.2 Redundancy check

The check **reports only, never deletes** by default: every hit is listed, and deletion
needs `COTCHER_CLEAN_DIST=1`. Pattern-based bulk deletion is unsafe for a deployed bundle —
it keeps shared libraries right beside the executable, and removing them breaks the
artifact while the build still reports success. The matcher targets only never-loaded
leftovers (`__pycache__`, `*.dist-info`, `*.egg-info`, `*.dSYM`, `*.pdb`, `*.pyc`, `*.pyo`);
runtime libraries are never touched.

### 3.3 Artifacts

| Platform | Artifact                                                    | Generator       |
| -------- | ----------------------------------------------------------- | --------------- |
| Windows  | `cotcher-windows.zip` (contains `cotcher.exe` + Qt runtime) | CPack ZIP       |
| macOS    | `cotcher-macos.dmg` (contains `cotcher.app`)                | CPack DragNDrop |
| Linux    | `cotcher-linux.tar.gz` (contains `cotcher`)                 | CPack TGZ       |

Artifacts land under `build/<platform>/dist/`. CI builds the macOS target but does not run
its packaging; produce the dmg on a macOS host with `--target package` when needed.

### 3.4 Qt runtime deployment

`windeployqt` (Windows) and `macdeployqt` (macOS) copy the Qt DLLs/dylibs, platform plugins
(`platforms/qwindows.dll`), and image-format plugins into the install tree. CMake locates
them with `find_program` and runs them in an `install(CODE ...)` step; a non-zero exit fails
the install. `windeployqt` does **not** deploy the MinGW compiler runtime the executable
itself links (`libstdc++-6.dll`, `libgcc_s_seh-1.dll`, `libwinpthread-1.dll`), so a separate
`install(FILES ...)` rule copies those three from the compiler's bin directory
(`CMAKE_CXX_COMPILER`'s parent) into the install root. Without them the packaged exe fails
to start on a machine without MSYS2.

### 3.5 ICU data trimming (Windows)

`windeployqt` copies the full ICU data DLL (`libicudt<ver>.dll`, ~32 MB at ICU 79), most of
which Cotcher never loads: other locales, `.cnv` charset converters, transliteration and
stringprep tables. The `package` flow rebuilds a smaller DLL in place, cutting it to
~7.7 MB and the Windows zip from ~33 MB to ~25 MB. The version tracks the toolchain's ICU
(the trim logic derives all names from the DLL filename, so it is version-agnostic).

`cotcher_pack trim-icu <dll>` (logic in `src/packaging.cpp`, `trim_icu_data`) does the work:

1. Carve the ICU `.dat` package out of the DLL's PE image — the section whose raw bytes
   carry the package magic (`0x27da` at +2, `CmnD` at +12). The package fills the whole
   section, so it is extracted on section boundaries, not to EOF.
2. List the package items with `icupkg -l` and keep a whitelist (`icu_item_kept`): break
   iterators including the CJK dictionaries (`brkitr/*`), algorithmic Unicode data
   (`.icu`/`.nrm`/`.cfu`), global tables, and `root`/`en`/`zh` locales. Everything else is
   removed with `icupkg -r --ignore-deps` (the dependency flag lets locale fallback chains
   resolve to `root` instead of failing on a dropped sibling).
3. Regenerate the DLL with `genccode` + `gcc -shared`, preserving the `icudt<ver>_dat`
   export, and overwrite the deployed DLL.

The carved `.dat` must be named `icudt<ver>l.dat` (e.g. `icudt79l.dat`) so `icupkg` infers
the matching internal package prefix. The step needs `icupkg`, `genccode` and `gcc` on PATH
(all present in the MSYS2 UCRT64 toolchain); a missing tool or DLL fails the install. It is
Windows-only and a no-op success elsewhere. Case/property mappings live in `libicuuc` code,
not the data DLL, so trimming locales and converters leaves Unicode behaviour intact.

### 3.6 Icons

| Platform | Source             | Handling                                               |
| -------- | ------------------ | ------------------------------------------------------ |
| Windows  | `assets/icon.ico`  | embedded through `win.rc.in` (`IDI_ICON1 ICON`)        |
| macOS    | `assets/icon.icns` | bundled into `cotcher.app/Contents/Resources` by CMake |

`main.cpp` falls back to the next available raster icon (`.ico`, then `.icns`) and
finally the SVG when an icon cannot be loaded.

### 3.7 Author signature

On macOS, `CotcherAuthorSignature` and `NSHumanReadableCopyright` are written into
`cotcher.app/Contents/Info.plist` with `PlistBuddy`, taking their values from
`COTCHER_AUTHOR_SIGNATURE` in `CMakeLists.txt`. A failure here only warns and does not stop
the build.

### 3.8 Windows code signing

Off by default, explicitly enabled. It signs `cotcher.exe` with a SHA256 file digest
and a timestamp.

| Variable                     | Meaning                                                                      |
| ---------------------------- | ---------------------------------------------------------------------------- |
| `COTCHER_WINDOWS_SIGN`       | `1`/`true`/`yes`/`on` enables signing                                        |
| `WINDOWS_SIGN_CERT_FILE`     | Certificate file (.pfx), optionally paired with `WINDOWS_SIGN_CERT_PASSWORD` |
| `WINDOWS_SIGN_CERT_SHA1`     | Certificate thumbprint, an alternative to the file                           |
| `WINDOWS_SIGNTOOL_PATH`      | `signtool` path, defaults to `signtool` on PATH                              |
| `WINDOWS_SIGN_TIMESTAMP_URL` | Timestamp service, defaults to `http://timestamp.digicert.com`               |

Enabled without a certificate, or a non-zero `signtool` exit, fails the build with an error
message.

PowerShell example:

```powershell
$env:COTCHER_WINDOWS_SIGN = "1"
$env:WINDOWS_SIGN_CERT_FILE = "C:\cert\cotcher.pfx"
$env:WINDOWS_SIGN_CERT_PASSWORD = "your-password"
cmake --build --preset windows-ucrt64 --target package
```

### 3.9 Continuous integration

| Workflow      | Trigger                                                                                                                  | Contents                                                                                                                                                                    |
| ------------- | ------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ci.yml`      | Push to `main`/`develop`, PR to `main` (paths: `src/**`, `tests/**`, `CMakeLists.txt`, `CMakePresets.json`, `win.rc.in`) | Windows (MSYS2 UCRT64): configure, build, `ctest`. macOS (Homebrew arm64): configure with `BUILD_TESTING=OFF` and build the `cotcher` target only                           |
| `release.yml` | `v*` tag push or manual dispatch (version input)                                                                         | Creates a GitHub Release, then builds and packages on Windows and macOS (`--target package`, `BUILD_TESTING=OFF`) and uploads `cotcher-windows.zip` and `cotcher-macos.dmg` |
| `retry.yml`   | `workflow_run` completion of CI/Release                                                                                  | If the first attempt failed, re-runs its failed jobs once (`run_attempt == 1` guard prevents loops)                                                                         |

The Windows job installs `gcc`, `cmake`, `ninja`, `qt6-base`, `tomlplusplus`, and `catch`
through `msys2/setup-msys2`; the release job additionally lists `icu` explicitly because
the ICU trim step needs `icupkg`/`genccode` (also a transitive `qt6-base` dependency). The
macOS job installs `cmake`, `ninja`, `qt`, and `tomlplusplus` through Homebrew.
`rapidfuzz-cpp` is fetched by CMake on both.

`release.yml` builds the `package` target on each platform: CPack runs `windeployqt`/
`macdeployqt`, the Windows ICU data trim, the author signature, optional signing, and the
dist checks, then archives the bundle. The macOS job adds `/opt/homebrew/opt/qt/bin` to
`PATH` so `find_program` locates `macdeployqt`. Assets land in `build/ci/dist/` (Windows)
and `build/macos/dist/` (macOS) and are attached to the release with
`softprops/action-gh-release`.

macOS arm64 hosted runners intermittently fail to acquire a runner and time out in the
queue. Because the job never starts, step-level retry cannot help; `retry.yml` instead
re-runs the failed jobs once at the job level when the first attempt of CI or Release
fails.

## 4. Tests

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

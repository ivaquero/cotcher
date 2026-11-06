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
4. Judge text C against the similarity threshold: at or above it, show text C with shared English words in bold red plus similarity and elapsed time; below it, the result pane shows `No sufficiently similar match found`
5. On success, write text C to the clipboard; if Auto paste is enabled, also inject the paste shortcut into the active window

A search timeout, an empty text B, and the absence of any candidate start position all return a result with `found == False`; that flag alone decides a hit, so no sentinel string can be mistaken for real content.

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

The threading model, the shutdown order, and the remaining internals are in [docs/technical.md](docs/technical.md).

## Install and run

Python >= 3.14 is required. Runtime dependencies are `pyside6-essentials` and `rapidfuzz`; `pyinstaller` is the packaging dependency. The project is managed with uv — `pyproject.toml` declares the dependencies and `uv.lock` pins them.

```bash
uv sync
uv run python main.py
```

With `.venv` activated, `python main.py` works as well.

## Configuration

Startup defaults come from `config.toml`, the only user-facing source of defaults. It holds 13 keys — similarity threshold, timeout, chunk size, window width scale, window geometry, clipboard poll interval, and match debounce. A copy placed next to the executable overrides the bundled one, so parameters can change without rebuilding.

The deeper matching-algorithm tuning constants live separately as TOML under `config/` (`defaults.toml` baseline plus an optional `matcher_params.toml` override); see [docs/technical.md](docs/technical.md) for details.

Not to be confused: the root `config.toml`, the `config.py` module that loads it, and the `config/` directory holding the tuning files all share the same word but cover different surfaces — startup defaults, clamping logic, and matcher knobs respectively.

A missing key, a typo, or an out-of-range value falls back to the built-in default and is logged; nothing raises. UI changes apply to the current run only and are never written back.

The full key table with ranges and defaults, plus the `cotcher.log` diagnostic trail, is in [docs/technical.md](docs/technical.md).

## Build

```bash
uv run python tools/build.py
```

The script cleans, runs PyInstaller, applies the author signature and optional Windows code signing, then produces `cotcher-windows.zip`, `cotcher-macos.dmg`, or `cotcher-linux.tar.gz` for the host platform. PyInstaller arguments, icon conversion, signing variables, and the CI workflows are documented in [docs/technical.md](docs/technical.md).

## Tests

```bash
uv run python -m unittest discover -s tests -t .
```

118 cases plus one `expectedFailure`, covering the config layer, the matcher tuning loader, the matching algorithm, the result decisions, the clipboard suppression state machine, and the build script. All six suites need no Qt, so they run on the system interpreter as well.

## Documentation

Engineering details live in [docs/technical.md](docs/technical.md): module map and dependency layering, execution model, matching algorithm internals, clipboard monitor state machine, UI internals and status-bar diagnostics, configuration reference, logging, packaging and release pipeline, and the test net.

## License

GNU General Public License v3.0; see `LICENSE` for the full text.

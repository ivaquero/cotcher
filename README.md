# Cotcher

Cotcher (Copy-and-Matcher) is a clipboard-driven text matching tool. It watches the system clipboard, finds the passage in a reference text file most similar to what you copied, and shows the result with shared words highlighted.

Built with PySide6 (UI), rapidfuzz (fuzzy matching), and PyInstaller (packaging).

**New to Cotcher?** Start with [Quick start](#quick-start) and [Using Cotcher](#using-cotcher). Looking for internals? See [Design](docs/design.md) and [Development](docs/development.md).

## What it does

- Copy text in any application — no manual paste needed; Cotcher monitors the clipboard and searches automatically
- Two-stage search (coarse + refine) finds the best-matching passage in the reference text
- Shared words are highlighted in bold red; similarity and elapsed time are shown live
- Below-threshold, timed-out, or empty input yields an explicit miss, never a misleading result
- A successful match is written back to the clipboard; optional **Auto paste** injects Ctrl/Cmd+V into the active window
- Similarity, timeout, chunk size, and window width are adjustable in the UI

## Quick start

Requires Python 3.14 or newer and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run python main.py
```

With `.venv` activated, `python main.py` works as well. To build a standalone executable instead, see [Build](#build).

## Using Cotcher

1. **Pick a reference file.** Click the reference-file row and choose a `.txt` or `.md` file. Its full content is text A. The last used directory is remembered across runs.
2. **Copy text in any application.** The clipboard monitor picks up the copied text as text B and triggers a match after a short debounce. You can also paste text into the Input Text pane and click **Match Now**.
3. **Read the result.** The Match Result pane shows text C with shared English words in bold red. A successful match also reports the similarity percentage and elapsed time; otherwise the pane shows `No sufficiently similar match found`.
4. **Paste it.** On success, text C is written to the clipboard. If **Auto paste** is enabled and another window is active, Cotcher injects Ctrl/Cmd+V there automatically; if Cotcher itself has focus, only the clipboard is written.

The window docks to the right screen edge by default. **Always on top**, the parameter row, and the draggable splitter between input and result can all be adjusted in place. Match parameters changed in the UI apply to the current run only and are never saved.

For the in-process flow (clipboard polling, debounce, chunking, and result decisions), see [Execution model](docs/design.md#2-execution-model).

## Configuration

Startup defaults come from `config.toml` in the project root — the only user-facing source of defaults. It holds 13 keys covering the similarity threshold, timeout, chunk size, window-width scale, window geometry, clipboard poll interval, and match debounce.

To change a parameter without rebuilding, place a `config.toml` next to the executable; it overrides the bundled copy. A missing key, a typo, or an out-of-range value falls back to the built-in default and is logged — nothing raises.

Algorithm-level tuning lives separately in `config/` (`defaults.toml` baseline plus an optional `matcher_params.toml` override). The full key table with ranges and defaults, the three similarly named config surfaces, and the `cotcher.log` trail are documented in [Configuration reference](docs/development.md#1-configuration-reference) and [Logging](docs/development.md#2-logging).

## Build

```bash
uv run python tools/build.py
```

The script cleans, runs PyInstaller, applies the author signature and optional Windows code signing, then produces `cotcher-windows.zip`, `cotcher-macos.dmg`, or `cotcher-linux.tar.gz` for the host platform. PyInstaller arguments, icon conversion, signing variables, and the CI workflows are in [Packaging, signing and release](docs/development.md#3-packaging-signing-and-release).

## Tests

```bash
uv run python -m unittest discover -s tests -t .
```

145 tests across seven suites, all passing, covering the config layer, the matcher tuning loader, path resolution, the matching algorithm, result decisions, the clipboard suppression state machine, and the build script. Six of the seven suites need no Qt; see [Tests](docs/development.md#4-tests) for the breakdown and how to run them individually.

## Documentation

- [README.md](README.md) — what Cotcher does, how to run it, and how to use it (this file)
- [docs/design.md](docs/design.md) — module layering, execution model, matching algorithm, clipboard state machine, auto paste, and UI internals
- [docs/development.md](docs/development.md) — configuration reference, logging, packaging/release pipeline, and the test net
- [docs/technical.md](docs/technical.md) — redirect index to the two documents above

## License

GNU General Public License v3.0; see `LICENSE` for the full text.

# MDQ Studio (mdq_reader)

MDQ Studio reads and edits MDQ documents. It compiles `.md` and `.mdq` files with the [mdq library](https://github.com/vik000/mdq)
and shows the result as sanitised HTML: first as a local FastAPI server viewed in a browser, later as a Tauri app.

Status: milestones R1-R6 done, R7 (desktop app) on branch `r7`. See `docs/ROADMAP.md`.

## Development tool

`uv run mdq-reader render FILE --open` and `uv run mdq-reader serve FILE|FOLDER` are for testing by hand during
development (see `samples/README.md`). The reader itself is the browser page, later a Tauri app; it has no CLI.

## Desktop app (R7)

A Tauri app around the same page, with the Python server bundled inside it. Build and run it: `desktop/README.md`.

## Network (R5)

The reader never fetches anything when it opens a document. A document's network values are replayed from the
project's `.mdq-reader/snapshots/`; to record new ones, turn the network on in **Settings** (it is off by default),
approve the document in its **Sources** section, and press **Refresh**. Settings, approvals and the audit log are
yours, in the app's settings folder (macOS `~/Library/Application Support/dev.mdq.reader`, Linux
`~/.config/dev.mdq.reader`, Windows `%APPDATA%\dev.mdq.reader`; `MDQ_READER_HOME` to use another folder), never in
a project. A `~/.mdq-reader/` folder from before R8 is copied there once.

## Setup

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and the Rust toolchain (`rustup`), because mdq is built from
source until it publishes wheels.

```
uv sync          # clones mdq at the pinned commit and builds it with maturin
uv run playwright install chromium webkit   # once, for the browser tests
uv run pytest -q
```

`uv run pytest -q -m browser` runs only the real-browser tests; `-m "not browser"` skips them.

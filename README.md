# mdq_reader

A reader for MDQ documents. It compiles `.md` and `.mdq` files with the [mdq library](https://github.com/vik000/mdq)
and shows the result as sanitised HTML: first as a local FastAPI server viewed in a browser, later as a Tauri app.

Status: milestone R1 (render one file) in progress. See `docs/ROADMAP.md`.

## Setup

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and the Rust toolchain (`rustup`), because mdq is built from
source until it publishes wheels.

```
uv sync          # clones mdq at the pinned commit and builds it with maturin
uv run pytest -q
```

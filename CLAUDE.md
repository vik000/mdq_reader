# mdq_reader — instructions for Claude Code

Reader app for MDQ documents. The mdq library (github.com/vik000/mdq) is a dependency, never vendored or edited here.
Roadmap: `docs/ROADMAP.md`. The owner is a Python developer learning Rust: explain any Rust clearly.

## Layers (frontend -> API -> render adapter -> host layer -> mdq)
- `host/mdq_adapter.py` is the ONLY module that imports `mdq`. Public API only (`mdq.compile`, `mdq.DirectoryFS`,
  `mdq.MdqError`, ...); never `mdq._internal`.
- `render/` turns Markdown into safe HTML (markdown-it-py + nh3). Nothing else knows which renderer is used.
- `api/` is the FastAPI app: `path -> {html, diagnostics}`. Bound to 127.0.0.1, per-launch token, Host check, CSP.
- `static/`: plain HTML/CSS/JS. `api.js` is the only file that calls `fetch`. Nothing is loaded from the network.
- `cli.py` (`mdq-reader render|serve`) is a dev-only tool for testing by hand, not a product surface. The app
  must never depend on it.
- The reader never reimplements parsing, metadata, calc or anything else the library owns.

## Rules
- One feature at a time (R<milestone>.<n>): one branch, one commit, one PR. The owner reviews and merges.
- Propose a commit message naming milestone and task, e.g. `R1 / R1.1: ...`. No co-author or session trailers.
- All tests are Python (`tests/`), one file per feature (`test_r<milestone>_<n>_<name>.py`), never overwrite existing test files.
- Decisions, sacrifices and open questions go in `docs/DECISIONS.md`, not in replies. Replies short.
- Update `docs/ROADMAP.md` status with every feature.
- Untrusted input everywhere: document HTML is always sanitised; file access stays under the launch root.

## Commands
```
uv sync
uv run playwright install chromium webkit   # once
uv run pytest -q                            # -m "not browser" to skip the real-browser tests
uv run ruff check
```
After changing Rust in a local `../mdq` (path override in pyproject): `uv sync --reinstall-package mdq`.

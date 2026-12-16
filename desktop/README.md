# MDQ Studio desktop app (R7)

(Called MDQ Reader before R14.13. Only the visible name changed: the identifier `dev.mdq.reader`, the
settings folder and the `.mdq-reader/` project folders are the same.)

A thin native shell, made with [Tauri 2](https://v2.tauri.app/), around the same reader page you use in the
browser. The page and its Python server are not rewritten: the app starts the server as a child process (the
"sidecar") and shows its page in a native window.

```
┌──────────── MDQ Studio.app ─────────────┐
│  Rust shell (desktop/src-tauri)         │   start window, Open dialogs, one window per document
│    │ starts, reads ONE stdout line,     │
│    │ closes stdin to stop               │
│    ▼                                    │
│  Python sidecar (PyInstaller folder)    │   the same FastAPI server as `mdq-reader serve`
│    = mdq_reader + mdq + Python itself   │   on 127.0.0.1 with a per-launch token
└─────────────────────────────────────────┘
```

## Build it on your Mac

Once: Xcode command line tools (`xcode-select --install`), Rust (`rustup`), and the Tauri command:

```
cargo install tauri-cli --version "^2" --locked
```

Then, from the repository root:

```
uv sync
uv run python scripts/build_sidecar.py --check      # the Python backend, ~15 s; prints its self-test
cd desktop/src-tauri
cargo tauri build                                   # ~3-5 min the first time
open "target/release/bundle/macos/MDQ Studio.app"
```

`cargo tauri build` makes only the `.app` (`bundle.targets` in `src-tauri/tauri.conf.json`). The app is not
signed, so macOS only runs it on the machine that built it (a downloaded copy would be blocked by Gatekeeper).

To also make a `.dmg` for a GitHub release, ask for it explicitly:

```
cargo tauri build --bundles app,dmg                 # .dmg lands in target/release/bundle/dmg/
```

If that fails with `hdiutil: couldn't unmount "diskN" - Resource busy`, the step that lays out the DMG window
in Finder (an AppleScript) is holding the temporary disk image open. Detach what the failed try left behind, then
build with `CI=true`, which makes Tauri skip that Finder step (the DMG works the same, with a plain window):

```
hdiutil info | grep -E "rw\.|/dev/disk"            # find the leftover rw.*.dmg and its /dev/diskN
hdiutil detach -force /dev/diskN                    # N from the line above; repeat for each one
find target/release/bundle -name 'rw.*.dmg' -delete # the half-made image(s)
CI=true cargo tauri build --bundles app,dmg
```

## Try changes quickly

No need to rebuild the Python bundle while working on Python code: point the app at your development Python.

```
cd desktop/src-tauri
MDQ_READER_DEV_PYTHON=../../.venv/bin/python cargo run                         # start window
MDQ_READER_DEV_PYTHON=../../.venv/bin/python cargo run -- ../../samples/06-wiki  # open a folder directly
```

`MDQ_READER_SIDECAR=/path/to/mdq-reader-sidecar` uses a specific built backend instead.

## Files

| Path | What it is |
|---|---|
| `src-tauri/src/lib.rs` | The app: start window, Open dialogs, one sidecar per document window, cleanup |
| `src-tauri/src/sidecar.rs` | Starting the sidecar, reading its handshake line, stopping it |
| `src-tauri/src/links.rs` | What a document window may load; web and mail links go to the system (R7.4) |
| `src-tauri/src/appdir.rs` | The app's settings folder, the same one the Python server uses (R8.1) |
| `src-tauri/src/store.rs` | Small JSON files: tolerant reading, atomic writing (R8.2, R8.5) |
| `src-tauri/src/recent.rs` | Recent files, `recent.json` (R8.2) |
| `src-tauri/src/session.rs` | Reopen windows, `session.json` and `desktop.json` (R8.5) |
| `src-tauri/src/main.rs` | Entry point (calls `lib.rs`) |
| `src-tauri/tauri.conf.json` | App name, identifier, icons, bundled resources (the sidecar folder) |
| `src-tauri/capabilities/start.json` | What pages may ask the app: only the start window, only the two Open dialogs |
| `src-tauri/build.rs` | Tauri's build step; declares our commands so they are denied unless allowed |
| `ui/` | The start window's page |
| `sidecar_main.py` | What PyInstaller freezes (calls `mdq_reader.sidecar.main`) |
| `icon-src/icon.png` | Source icon (R12.7: Victor's L3, a Q with an inkwell; `icon.svg` beside it), turned into `src-tauri/icons/` by `uv run --with pillow python scripts/make_icons.py` |

## Desktop behaviour (R8)

- **Settings folder**: macOS `~/Library/Application Support/dev.mdq.reader` (Linux `~/.config/dev.mdq.reader`,
  Windows `%APPDATA%\dev.mdq.reader`; `MDQ_READER_HOME` overrides). It holds the server's `settings.json`,
  `grants.json` and `audit.jsonl`, and the shell's `recent.json`, `session.json` and `desktop.json`. A
  `~/.mdq-reader` from before R8 is copied there once (it stays, with a `MOVED.txt`).
- **File > Open Recent** and the start window list the last 10 things opened (paths only; an encrypted package asks
  for its key again).
- **View > Reload** (Cmd+R) reloads the window in front and stays on its document.
- **Windows come back** at the next launch (size, position, document). File > Reopen Windows at Launch turns it
  off. Closing a window forgets it; quitting keeps them all.
- **One app**: on Linux and Windows a second launch opens its file in the running app (macOS does this itself).

Checks without a window (used by the tests): `--app-dir`, `--recent-check list|add|remove|prune|clear`,
`--session-check write|plan|reopen`, besides R7's `--sidecar-check` and `--classify-link`.

## Side pane, projects and drops (R9)

- **Activity bar** (left edge): Explorer, Projects and Settings. Clicking the shown view again, or `b`, hides the
  side pane.
- **Explorer**: every file and folder of the project at any depth, with icons. Documents open, data files open
  as text, other files are listed. Folded folders are remembered per project.
- **Projects**: the folders opened before (File > Open Recent's folders). Click one to show it (its window comes to
  the front, or it opens in a new one); "Open folder…" picks another.
- **Drop on the start window**: files and folders open, one window each (at most 10).
- **Drop on the Explorer**: files and folders are **copied** into the folder under the pointer (a file row means
  its folder, empty space the project's top). Nothing is overwritten: a taken name becomes "name 2". Document
  windows give drops to the page for this (`disable_drag_drop_handler`); the start window keeps the native one.

`--drop-check PATH...` prints what a drop on the start window would open (tests).

## Rust and Tauri in five minutes (for a Python developer)

- **Cargo** is Rust's `uv` + `pyproject.toml`: `Cargo.toml` lists dependencies ("crates"), `cargo build` compiles,
  `cargo run` compiles and runs. `target/` is the build folder (like `dist/` + caches).
- **Tauri** gives the app a native window with the operating system's own web view (WebKit on macOS, the same
  engine as Safari, which is why the WebKit browser tests matter). It does not bundle a browser.
- A **command** (`#[tauri::command] fn open_file`) is a Rust function a page may call from JavaScript with
  `invoke("open_file")`. **Capabilities** (`capabilities/*.json`) say which window may call which command. Only the
  start window may call ours; document windows can call nothing.
- **Ownership**: each value has one owner, and when the owner goes away the value is cleaned up (`Drop`, like a
  `with` block's exit that can't be forgotten). We keep each sidecar in a map keyed by its window; when the window
  is closed we remove it, its `Drop` closes the pipe, and the server stops.
- **`Result<T, E>`** replaces exceptions: a function returns either `Ok(value)` or `Err(error)`, and `?` means
  "if this is an error, return it now".

## Why the page gets no native API

The same page will also run in the browser (`mdq-reader serve`) and, later, as a hosted web app. Everything
desktop-specific stays in the Rust shell; the page never checks whether it runs on the desktop. It also keeps native
powers away from the one place that shows untrusted documents. See `docs/DECISIONS.md` (R7 plan).

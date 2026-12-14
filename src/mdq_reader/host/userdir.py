"""The user's own folder (R8.1): where settings, approvals and the audit log live, outside every project.

Since R8 this is the operating system's usual place for an app's settings, named after the app's identifier
(`dev.mdq.reader`, as in desktop/src-tauri/tauri.conf.json), so the desktop shell and the Python server agree:

    macOS    ~/Library/Application Support/dev.mdq.reader
    Linux    $XDG_CONFIG_HOME/dev.mdq.reader   (usually ~/.config/dev.mdq.reader)
    Windows  %APPDATA%\\dev.mdq.reader

`MDQ_READER_HOME` still overrides it (tests, several setups side by side). The shell computes the same folder in
Rust (`desktop/src-tauri/src/appdir.rs`); a test checks that both give the same answer.

Before R8 the folder was `~/.mdq-reader`. `prepare()` copies it across ONCE: each file that the new folder does not
have yet is copied (nothing in the new folder is ever overwritten), the old folder is left where it was, and a note
(`MOVED.txt`) is written in it. The note is also the "already done" mark. A failure to migrate never stops the app:
it is reported on stderr and the reader starts with whatever the new folder holds.
"""
from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path

__all__ = ["APP_ID", "ENV", "LEGACY_DIR", "MOVED_NOTE", "app_dir", "migrate", "prepare", "user_dir"]

APP_ID = "dev.mdq.reader"
ENV = "MDQ_READER_HOME"
LEGACY_DIR = ".mdq-reader"
MOVED_NOTE = "MOVED.txt"


def app_dir(system: str | None = None) -> Path:
    """The operating system's settings folder for the app. `system` is `sys.platform` (a parameter for tests)."""
    system = sys.platform if system is None else system
    if system == "darwin":
        # Written out instead of platformdirs.macos: recent platformdirs versions (seen with 4.14.10) honour XDG_CONFIG_HOME on macOS
        # too, and the shell (appdir.rs) does not, so a Mac with XDG_CONFIG_HOME set would get two folders (R9.7).
        return Path(os.path.expanduser("~")) / "Library" / "Application Support" / APP_ID
    # Each platformdirs class is chosen explicitly (not `platformdirs.user_config_dir`, which picks by the running
    # system) so tests can ask for any of the three. appauthor=False: no "vendor" folder level on Windows.
    if system == "win32":
        from platformdirs.windows import Windows as Dirs
    else:
        from platformdirs.unix import Unix as Dirs
    return Path(Dirs(APP_ID, appauthor=False, roaming=True).user_config_dir)


def user_dir(environ: Mapping[str, str] | None = None, system: str | None = None) -> Path:
    """`$MDQ_READER_HOME` if set (and not empty), else `app_dir()`."""
    env = (os.environ if environ is None else environ).get(ENV)
    return Path(env) if env else app_dir(system)


def migrate(legacy: Path, target: Path) -> list[str]:
    """Copy `legacy`'s files into `target` once. Returns the names copied (empty if there was nothing to do).

    Only regular files directly in `legacy` are copied (settings.json, grants.json, audit.jsonl, ...); links and
    sub-folders are not followed. A file `target` already has is kept as it is, so newer settings always win."""
    if not legacy.is_dir() or legacy.is_symlink() or (legacy / MOVED_NOTE).exists():
        return []
    if legacy.resolve() == target.resolve():
        return []
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    copied: list[str] = []
    for item in sorted(legacy.iterdir()):
        if item.name == MOVED_NOTE or item.is_symlink() or not item.is_file():
            continue
        destination = target / item.name
        if destination.exists():
            continue  # never overwrite: what is already in the new folder is newer
        shutil.copy2(item, destination)
        os.chmod(destination, 0o600)
        copied.append(item.name)
    (legacy / MOVED_NOTE).write_text(
        "MDQ Reader no longer uses this folder.\n\n"
        f"Its files were copied to:\n  {target}\n\n"
        "Settings are read from there from now on. You can delete this folder.\n",
        encoding="utf-8",
    )
    return copied


def prepare(environ: Mapping[str, str] | None = None, home: Path | None = None) -> Path:
    """The folder to use, after the one-time move from `~/.mdq-reader` (skipped when MDQ_READER_HOME is set)."""
    environ = os.environ if environ is None else environ
    folder = user_dir(environ)
    if environ.get(ENV):
        return folder
    legacy = (Path.home() if home is None else home) / LEGACY_DIR
    try:
        copied = migrate(legacy, folder)
    except OSError as e:
        print(f"mdq-reader: could not copy the old settings from {legacy} to {folder}: {e}", file=sys.stderr)
        return folder
    if copied:
        print(f"mdq-reader: moved settings from {legacy} to {folder} ({', '.join(copied)})", file=sys.stderr)
    return folder

"""Where a launch starts: from a path the user gave (a file or a folder) to `(root, entry)`, and a socket on
127.0.0.1. Shared by the development tool (`cli.py`) and the desktop sidecar (`sidecar.py`, R7.1), so the app never
depends on the development tool.

`locate(path, root)` raises `LaunchError` with a message a person can read; the caller decides how to show it.
"""
from __future__ import annotations

import socket
from pathlib import Path

from mdq_reader.host.project import default_entry

__all__ = ["LaunchError", "bind_loopback", "default_root", "locate", "locate_file", "locate_folder"]


class LaunchError(ValueError):
    """The path the user gave cannot be opened (missing, or outside the root)."""


def default_root(file: Path) -> Path:
    """The folder a document may read from when no root is given: its project folder.

    Walks up from the file's folder and keeps the OUTERMOST folder that holds a `.mdq.yaml` (mdq's project and
    directory metadata), because a document may read anything under its project. It never climbs above the
    enclosing git repository or the home folder. Without any `.mdq.yaml` it is the file's own folder."""
    start = file.resolve().parent
    home = Path.home().resolve()
    chosen = start
    for folder in (start, *start.parents):
        if (folder / ".mdq.yaml").is_file():
            chosen = folder
        if (folder / ".git").exists() or folder == home:
            break
    return chosen


def locate_file(file_arg: Path, root_arg: Path | None) -> tuple[Path, str]:
    """(root, entry relative to root) for a document."""
    file = file_arg.resolve()
    if not file.is_file():
        # Without this, a mistyped path was served as a document named after it and showed only MDQ_MISSING_IMPORT.
        raise LaunchError(f"no such file or folder: {file_arg}")
    root = root_arg.resolve() if root_arg else default_root(file)
    if not root.is_dir():
        raise LaunchError(f"--root is not a folder: {root}")
    if not file.is_relative_to(root):
        raise LaunchError(f"{file_arg} is not inside --root {root}")
    return root, file.relative_to(root).as_posix()


def locate_folder(folder_arg: Path, root_arg: Path | None) -> tuple[Path, str | None]:
    """(root, its index document or None) for a folder. The folder is the root unless `root_arg` says otherwise;
    then the folder must be inside it."""
    folder = folder_arg.resolve()
    root = root_arg.resolve() if root_arg else folder
    if not root.is_dir():
        raise LaunchError(f"--root is not a folder: {root}")
    if not folder.is_relative_to(root):
        raise LaunchError(f"{folder_arg} is not inside --root {root}")
    rel = folder.relative_to(root).as_posix()
    return root, default_entry(root, "" if rel == "." else rel)


def locate(path: Path, root_arg: Path | None = None) -> tuple[Path, str | None]:
    """A folder or a file, whichever `path` is."""
    return locate_folder(path, root_arg) if path.is_dir() else locate_file(path, root_arg)


def bind_loopback(port: int = 0) -> socket.socket:
    """A listening socket on 127.0.0.1 only (port 0: the OS picks a free one). Binding it here, before the
    server starts, tells us the real port, which the Host check needs."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    sock.listen()
    return sock

"""The user's projects (R9.3): folders they opened before, for the Projects view.

A project is a folder of documents at any depth (like an Obsidian vault). The desktop shell remembers what was
opened in `recent.json` in the user's folder (R8.2); the folders in it are the user's projects. This module only
READS that file (the shell is its only writer), tolerantly: a missing or damaged file is no projects.
The project being shown comes first, even if it is not in the file (e.g. `mdq-reader serve` in a terminal).
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

__all__ = ["RECENT_FILE", "Project", "list_projects"]

RECENT_FILE = "recent.json"
MAX_BYTES = 1024 * 1024
MAX_PROJECTS = 10


@dataclass(frozen=True)
class Project:
    name: str
    path: str  # absolute
    where: str  # the folder it is in, `~` for the home folder (for showing)
    current: bool
    missing: bool


def _where(path: Path) -> str:
    parent = str(path.parent)
    home = str(Path.home())
    if len(home) > 1 and (parent == home or parent.startswith(home + os.sep)):
        return "~" + parent[len(home):]
    return parent


def _recent_folders(folder: Path | None) -> list[str]:
    if folder is None:
        return []
    file = folder / RECENT_FILE
    try:
        if file.is_symlink() or file.stat().st_size > MAX_BYTES:
            return []
        data = json.loads(file.read_text(encoding="utf-8"), parse_float=Decimal)  # never a float (R4.6)
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("entries"), list):
        return []
    found: list[str] = []
    for entry in data["entries"]:
        if isinstance(entry, dict) and entry.get("kind") == "folder" and isinstance(entry.get("path"), str):
            path = entry["path"]
            if os.path.isabs(path) and "\0" not in path and path not in found:
                found.append(path)
    return found


def list_projects(user_folder: Path | None, root: Path) -> list[Project]:
    root = Path(root).resolve()
    paths = [str(root)] + [p for p in _recent_folders(user_folder) if p != str(root)]
    projects = []
    for path in paths[:MAX_PROJECTS]:
        p = Path(path)
        projects.append(Project(name=p.name or path, path=path, where=_where(p), current=path == str(root),
                                missing=not p.is_dir()))
    return projects

"""The reader's appearance (R10.2): Light, Dark or System (follow the computer). One small file in the user's folder,
`appearance.json` {"version": 1, "theme": "system" | "light" | "dark"}, read by the server (to start the page in the
right theme, so there is no white flash) and by the desktop shell (R10.4: start window and title bars).

Kept apart from settings.json on purpose: that file is the network policy, where a damaged file means "network
off". A damaged appearance file only means "system".
"""
from __future__ import annotations

import json
import os
import tempfile
from decimal import Decimal
from pathlib import Path

__all__ = ["FILE", "THEMES", "Appearance"]

FILE = "appearance.json"
THEMES = ("system", "light", "dark")
MAX_BYTES = 4096


class Appearance:
    """The theme choice in `folder` (None: kept in memory only, e.g. tests without a user folder)."""

    def __init__(self, folder: Path | None) -> None:
        self.folder = folder
        self._memory = "system"

    def load(self) -> str:
        if self.folder is None:
            return self._memory
        path = self.folder / FILE
        try:
            if path.is_symlink() or path.stat().st_size > MAX_BYTES:
                return "system"
            data = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)  # R4.6: no floats anywhere
        except (OSError, ValueError):
            return "system"
        theme = data.get("theme") if isinstance(data, dict) and data.get("version") == 1 else None
        return theme if theme in THEMES else "system"

    def save(self, theme: str) -> None:
        if theme not in THEMES:
            raise ValueError(f"theme must be one of {', '.join(THEMES)}")
        if self.folder is None:
            self._memory = theme
            return
        self.folder.mkdir(parents=True, exist_ok=True)
        # Write a temporary file, then rename: a crash never leaves half a file.
        fd, temp = tempfile.mkstemp(prefix=".appearance-", dir=self.folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "theme": theme}, f)
            os.replace(temp, self.folder / FILE)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise

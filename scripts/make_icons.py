"""R12.7: make the desktop app's icons from one 1024x1024 PNG (the source artwork).

    uv run --with pillow python scripts/make_icons.py [desktop/icon-src/icon.png]

Writes desktop/src-tauri/icons/: the PNG sizes tauri.conf.json lists, icon.png (512), icon.icns (macOS, 16 to
1024 with @2x) and icon.ico (Windows, 16 to 256). Same files as `cargo tauri icon` makes for these entries, without
needing tauri-cli. Pillow is only needed to run this script, never by the app.
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "desktop" / "icon-src" / "icon.png"
OUT = REPO / "desktop" / "src-tauri" / "icons"
PNGS = {"32x32.png": 32, "64x64.png": 64, "128x128.png": 128, "128x128@2x.png": 256, "icon.png": 512}
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)]


def main(source: Path) -> None:
    art = Image.open(source).convert("RGBA")
    if art.size != (1024, 1024):
        raise SystemExit(f"{source}: expected 1024x1024, got {art.size[0]}x{art.size[1]}")
    OUT.mkdir(parents=True, exist_ok=True)
    for name, size in PNGS.items():
        art.resize((size, size), Image.LANCZOS).save(OUT / name)
    art.save(OUT / "icon.icns")  # Pillow writes every macOS size from the 1024 original
    art.save(OUT / "icon.ico", sizes=ICO_SIZES)
    print(f"icons written to {OUT.relative_to(REPO)} from {source.name}")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else SOURCE)

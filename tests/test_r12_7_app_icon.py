"""R12.7: the desktop app's icon is Victor's L3 concept (a Q with an inkwell). The platform icons in
desktop/src-tauri/icons are made from desktop/icon-src/icon.png by scripts/make_icons.py."""
from __future__ import annotations

import json
import struct
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ICONS = REPO / "desktop" / "src-tauri" / "icons"
SOURCE = REPO / "desktop" / "icon-src" / "icon.png"


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def test_the_source_is_the_l3_artwork():
    assert png_size(SOURCE) == (1024, 1024)
    assert (REPO / "desktop" / "icon-src" / "icon.svg").read_text().lstrip().startswith(("<svg", "<?xml"))
    # the old generated blue page icon is gone, with the script that drew it
    assert not (REPO / "scripts" / "make_app_icon.py").exists()


def test_every_icon_tauri_lists_exists_with_its_size():
    conf = json.loads((REPO / "desktop" / "src-tauri" / "tauri.conf.json").read_text())
    listed = conf["bundle"]["icon"]
    sizes = {"icons/32x32.png": 32, "icons/128x128.png": 128, "icons/128x128@2x.png": 256}
    for entry in listed:
        path = REPO / "desktop" / "src-tauri" / entry
        assert path.is_file(), entry
        if entry in sizes:
            assert png_size(path) == (sizes[entry], sizes[entry]), entry
    assert png_size(ICONS / "icon.png") == (512, 512)


def test_icns_and_ico_hold_the_big_sizes():
    icns = (ICONS / "icon.icns").read_bytes()
    assert icns[:4] == b"icns"
    kinds, i = set(), 8
    while i < len(icns):
        kind, length = icns[i:i + 4], struct.unpack(">I", icns[i + 4:i + 8])[0]
        kinds.add(kind)
        i += length
    assert {b"ic10", b"ic09", b"ic08"} <= kinds  # 1024 (512@2x), 512, 256
    ico = (ICONS / "icon.ico").read_bytes()
    count = struct.unpack("<H", ico[4:6])[0]
    widths = {ico[6 + 16 * n] or 256 for n in range(count)}
    assert {16, 32, 48, 256} <= widths


def test_how_to_remake_them_is_documented():
    assert b"make_icons" in (REPO / "scripts" / "make_icons.py").read_bytes()
    assert "make_icons.py" in (REPO / "desktop" / "README.md").read_text()

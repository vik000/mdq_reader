"""Draw the app's source icon (R7.3): desktop/icon-src/icon.png, 1024x1024, no dependencies.

A blue rounded square with a white page and three text lines. Regenerate the platform icons from it with
`cd desktop && cargo tauri icon icon-src/icon.png -o src-tauri/icons`."""
import struct
import zlib
from pathlib import Path

N = 1024
OUT = Path(__file__).resolve().parents[1] / "desktop" / "icon-src" / "icon.png"


def inside_round_rect(x, y, x0, y0, x1, y1, r):
    if not (x0 <= x < x1 and y0 <= y < y1):
        return False
    cx = min(max(x, x0 + r), x1 - r - 1)
    cy = min(max(y, y0 + r), y1 - r - 1)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def pixel(x, y):
    if not inside_round_rect(x, y, 64, 64, 960, 960, 200):
        return (0, 0, 0, 0)
    if inside_round_rect(x, y, 300, 220, 724, 804, 36):
        for top, right in ((340, 604), (430, 644), (520, 644), (610, 560)):
            if top <= y < top + 40 and 380 <= x < right:
                return (37, 99, 235, 255)
        return (255, 255, 255, 255)
    return (37, 99, 235, 255)


def png(width, height, rows):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + bytes(c for px in row for c in px) for row in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(png(N, N, ([pixel(x, y) for x in range(N)] for y in range(N))))
    print(f"wrote {OUT}")

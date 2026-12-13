"""Shared helpers for the R6 tests: build `.mdq` packages (good and hostile) in memory, deterministically."""
from __future__ import annotations

import io
import struct
import zipfile
import zlib

MANIFEST = "format: mdq\nversion: '0.1'\nentrypoint: document.md\nfeatures: [core, package]\n"
FIXED_TIME = (2026, 12, 13, 0, 0, 0)


def zip_bytes(files: dict[str, str | bytes], *, compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    """A ZIP archive holding `files` (name -> text or bytes) in this order, with fixed timestamps."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression) as zf:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = compression
            info.external_attr = 0o644 << 16
            zf.writestr(info, data.encode() if isinstance(data, str) else data)
    return out.getvalue()


def package(files: dict[str, str | bytes], manifest: str = MANIFEST) -> bytes:
    """A package: `manifest.yaml` (unless `files` has its own) then `files`."""
    return zip_bytes({"manifest.yaml": manifest, **files} if "manifest.yaml" not in files else files)


REPORT = {
    "manifest.yaml": MANIFEST + "title: Quarterly report\nauthor: Ana\n",
    "document.md": "# {{document.title}}\n\nBy {{document.author}}. See [costs](sections/costs.md#costs) and "
                   "[the team](sections/team.md).\n\n![Chart](assets/chart.png)\n",
    "sections/costs.md": "# Costs\n\n[Back](../document.md)\n",
    "sections/team.md": "# Team\n\nLed by {{document.author}}.\n",
    "assets/chart.png": b"\x89PNG\r\n\x1a\n" + b"\0" * 32,
}


def report() -> bytes:
    return package(REPORT)


def raw_zip(entries: list[tuple[str, bytes]], *, symlink: str | None = None) -> bytes:
    """A ZIP written by hand, so names Python's zipfile would refuse or fix (duplicates, symbolic links) are kept."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as zf:
        for name, data in entries:
            info = zipfile.ZipInfo(name, FIXED_TIME)
            if name == symlink:
                info.create_system = 3
                info.external_attr = (0o120777 << 16)
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # duplicate names are the point
                zf.writestr(info, data)
    return out.getvalue()


def zip_bomb(size: int = 200 * 1024 * 1024) -> bytes:
    """A small archive whose one member expands to `size` bytes of zeros."""
    comp = zlib.compressobj(9, zlib.DEFLATED, -15)
    chunk = b"\0" * (1 << 20)
    body = b"".join(comp.compress(chunk) for _ in range(size >> 20)) + comp.flush()
    crc = 0
    for _ in range(size >> 20):
        crc = zlib.crc32(chunk, crc)
    name = b"document.md"
    manifest = MANIFEST.encode()
    out = io.BytesIO()
    central = []
    for n, data, method, usize, c in ((b"manifest.yaml", manifest, 0, len(manifest), zlib.crc32(manifest)),
                                       (name, body, 8, size, crc)):
        offset = out.tell()
        out.write(struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, 0, method, 0, 0x21, c, len(data), usize, len(n), 0))
        out.write(n + data)
        central.append(struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, 0, method, 0, 0x21, c, len(data),
                                   usize, len(n), 0, 0, 0, 0, 0, offset) + n)
    start = out.tell()
    for c in central:
        out.write(c)
    out.write(struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, 2, 2, out.tell() - start, start, 0))
    return out.getvalue()

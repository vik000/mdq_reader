"""Write the R6 gate's hostile-archive fixtures (`hostile/*.mdq`). Run from the repository root:

    uv run python tests/fixtures/r6/make_hostile.py

Each file is an archive a reader must refuse without extracting, following or expanding anything. The bytes are
committed, so the gate tests exactly these files; this script documents how they were made.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))  # tests/, for r6_helpers

from r6_helpers import MANIFEST, package, raw_zip, zip_bomb

M = MANIFEST.encode()
DOC = b"# Looks harmless\n"
FIXTURES = {
    "traversal.mdq": raw_zip([("manifest.yaml", M), ("document.md", DOC), ("../../escaped.md", b"x")]),
    "absolute.mdq": raw_zip([("manifest.yaml", M), ("document.md", DOC), ("/tmp/mdq-reader-absolute.md", b"x")]),
    "backslash.mdq": raw_zip([("manifest.yaml", M), ("document.md", DOC), ("..\\..\\escaped.md", b"x")]),
    "duplicate.mdq": raw_zip([("manifest.yaml", M), ("document.md", DOC), ("document.md", b"# Shadow\n")]),
    "symlink.mdq": raw_zip([("manifest.yaml", M), ("document.md", DOC), ("passwd", b"/etc/passwd")], symlink="passwd"),
    "zip-bomb.mdq": zip_bomb(200 * 1024 * 1024),
    "truncated.mdq": package({"document.md": DOC})[:-30],
    "not-a-zip.mdq": b"PK\x03\x04" + b"\0" * 60,
    "no-manifest.mdq": raw_zip([("document.md", DOC)]),
    "manifest-not-mdq.mdq": package({"document.md": DOC},
                                    manifest="format: zip\nversion: '0.1'\nentrypoint: document.md\n"
                                             "features: [core, package]\n"),
    "entrypoint-escapes.mdq": package({"document.md": DOC},
                                      manifest="format: mdq\nversion: '0.1'\nentrypoint: ../outside.md\n"
                                               "features: [core, package]\n"),
    "entrypoint-missing.mdq": package({"other.md": DOC}),
    "manifest-yaml-bomb.mdq": package({"document.md": DOC}, manifest=MANIFEST + "a: &a [x, x, x, x, x, x, x, x, x]\n"
                                      + "".join(f"{c}: &{c} [*{p}, *{p}, *{p}, *{p}, *{p}, *{p}, *{p}, *{p}, *{p}]\n"
                                                for p, c in zip("abcdefgh", "bcdefghi"))),
}


def main() -> None:
    out = HERE / "hostile"
    out.mkdir(exist_ok=True)
    for name, data in FIXTURES.items():
        (out / name).write_bytes(data)
        print(f"{name}: {len(data)} bytes")


if __name__ == "__main__":
    main()

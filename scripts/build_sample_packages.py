"""Build the sample packages in `samples/` from their sources (R6, extended for hand-testing the app).

    uv run python scripts/build_sample_packages.py          # write them
    uv run python scripts/build_sample_packages.py --check  # exit 1 if a committed package differs from its build

Each sample folder in `SETS` has its package sources in `<folder>/.src/<name>/`. A package is a plain ZIP
(spec/package.md): `manifest.yaml` first, then every other file in name order, with fixed timestamps and permissions,
so the same sources always give the same bytes (the R6 gate's round-trip fixture).

Encrypted packages are that ZIP encrypted with `age`, either with a passphrase or to the sample identity in the
folder's `sample-identity.txt` (both need the dev dependency `pyrage`). Encryption is random, so a file is
re-encrypted only when its plaintext changed, and `--check` compares the plaintext.

`12-package-problems` holds packages that are broken on purpose; they are made by `broken_packages()`, not from
sources, and are deterministic too.
"""
from __future__ import annotations

import io
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
FIXED_TIME = (2026, 12, 13, 0, 0, 0)
IDENTITY_NAME = "sample-identity.txt"  # published on purpose: never protect anything real with it


@dataclass
class SampleSet:
    folder: str
    packages: dict[str, str] = field(default_factory=dict)  # package file -> its source folder under .src/
    passphrase: dict[str, tuple[str, str]] = field(default_factory=dict)  # file -> (source, passphrase)
    keyed: dict[str, str] = field(default_factory=dict)  # file -> source, encrypted to <folder>/sample-identity.txt


SETS = [
    SampleSet("10-packages", packages={"report.mdq": "report"},
              passphrase={"secret.mdq.age": ("secret", "harbour cafe")}, keyed={"keyed.mdq.age": "report"}),
    SampleSet("11-package-shelf",
              packages={"recipe.mdq": "recipe", "field-guide.mdq": "field-guide", "quote.mdq": "quote"},
              passphrase={"diary.mdq.age": ("diary", "lighthouse keeper")}, keyed={"ledger.mdq.age": "ledger"}),
]
PROBLEMS = SAMPLES / "12-package-problems"


def members(folder: Path) -> list[tuple[str, bytes]]:
    names = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    names.sort(key=lambda n: n != "manifest.yaml")  # stable: manifest first, the rest stay in name order
    return [(n, (folder / n).read_bytes()) for n in names]


def zip_of(files: list[tuple[str, bytes]]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files:
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 3  # always "Unix", whatever machine builds it
            zf.writestr(info, data)
    return out.getvalue()


def build(folder: Path) -> bytes:
    return zip_of(members(folder))


MANIFEST = b"format: mdq\nversion: '0.1'\nentrypoint: document.md\nfeatures: [core, package]\n"


def broken_packages() -> dict[str, bytes]:
    """Packages a user might really meet, each failing in its own way. The reader must show a problem, not crash."""
    hostile = (b"# Hostile package\n\nNothing below may run or load.\n\n<script>alert('script ran')</script>\n\n"
               b"<img src=x onerror=\"alert('onerror ran')\">\n\n[a javascript link](javascript:alert('link ran'))\n\n"
               b"<iframe src=\"https://example.com\"></iframe>\n")
    good = zip_of([("manifest.yaml", MANIFEST + b"title: Fine\n"), ("document.md", b"# Fine\n\nAll good.\n")])
    return {
        "not-a-zip.mdq": b"PK\x03\x04 this starts like a ZIP but is just text\n",
        "truncated.mdq": good[: len(good) // 2],
        "no-manifest.mdq": zip_of([("document.md", b"# No manifest\n")]),
        "missing-entrypoint.mdq": zip_of([("manifest.yaml", MANIFEST), ("other.md", b"# Not the entrypoint\n")]),
        "path-traversal.mdq": zip_of([("manifest.yaml", MANIFEST), ("document.md", b"# Hi\n"),
                                      ("../escaped.md", b"# Should never be read\n")]),
        "bad-variable.mdq": zip_of([("manifest.yaml", MANIFEST + b"title: Typo\n"),
                                    ("document.md", b"# {{document.title}}\n\nHello {{nmae}}.\n")]),
        "hostile-html.mdq": zip_of([("manifest.yaml", MANIFEST + b"title: Hostile\n"), ("document.md", hostile)]),
        "garbled.mdq.age": b"age-encryption.org/v1\n-> scrypt AAAAAAAAAAAAAAAAAAAAAA 18\nnot a real stanza\n--- x\n"
                           + bytes(range(256)),
    }


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = 0

    def emit(target: Path, data: bytes, what: str) -> None:
        nonlocal stale
        if check:
            if not target.is_file() or target.read_bytes() != data:
                print(f"{target} differs from {what}", file=sys.stderr)
                stale += 1
        else:
            target.write_bytes(data)
            print(f"wrote {target} ({len(data)} bytes)")

    for s in SETS:
        root = SAMPLES / s.folder
        for package, source in s.packages.items():
            emit(root / package, build(root / ".src" / source), f"a build of .src/{source}")
    for name, data in broken_packages().items():
        emit(PROBLEMS / name, data, "broken_packages()")

    import pyrage  # dev dependency

    for s in SETS:
        root = SAMPLES / s.folder
        jobs = [(p, src, lambda b, pw=pw: pyrage.passphrase.decrypt(b, pw),
                 lambda d, pw=pw: pyrage.passphrase.encrypt(d, pw)) for p, (src, pw) in s.passphrase.items()]
        if s.keyed:
            identity = pyrage.x25519.Identity.from_str(next(
                line for line in (root / IDENTITY_NAME).read_text().splitlines()
                if line.startswith("AGE-SECRET-KEY-1")))
            jobs += [(p, src, lambda b, i=identity: pyrage.decrypt(b, [i]),
                      lambda d, i=identity: pyrage.encrypt(d, [i.to_public()])) for p, src in s.keyed.items()]
        for package, source, decrypt, encrypt in jobs:
            data = build(root / ".src" / source)
            target = root / package
            try:
                current = decrypt(target.read_bytes()) if target.is_file() else None
            except pyrage.DecryptError:
                current = None
            if current == data:
                continue
            if check:
                print(f"{target} does not decrypt to a build of .src/{source}", file=sys.stderr)
                stale += 1
            else:
                target.write_bytes(encrypt(data))
                print(f"wrote {target} (encrypted)")
    return 1 if stale else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

"""Build the sample packages in `samples/10-packages/` from their sources in `samples/10-packages/.src/` (R6).

    uv run python scripts/build_sample_packages.py          # write them
    uv run python scripts/build_sample_packages.py --check  # exit 1 if a committed package differs from its build

A package is a plain ZIP (spec/package.md): `manifest.yaml` first, then every other file in name order, with fixed
timestamps and permissions, so the same sources always give the same bytes (the R6 gate's round-trip fixture).

`secret.mdq.age` is that ZIP encrypted with `age` and the sample passphrase, `keyed.mdq.age` encrypted to the
sample identity in `sample-identity.txt` (both need the dev dependency `pyrage`).
Encryption is random, so it is re-encrypted only when its plaintext changed, and `--check` compares the plaintext.
"""
from __future__ import annotations

import io
import sys
import zipfile
from pathlib import Path

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "10-packages"
FIXED_TIME = (2026, 12, 13, 0, 0, 0)
PACKAGES = {"report.mdq": "report"}  # package file -> its source folder under .src/
ENCRYPTED = {"secret.mdq.age": "secret"}  # encrypted with SAMPLE_PASSPHRASE
SAMPLE_PASSPHRASE = "harbour cafe"  # a sample: never protect anything real with a published passphrase
KEYED = {"keyed.mdq.age": "report"}  # encrypted to the identity in sample-identity.txt (published on purpose)
IDENTITY_FILE = SAMPLE / "sample-identity.txt"


def members(folder: Path) -> list[tuple[str, bytes]]:
    names = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    names.sort(key=lambda n: n != "manifest.yaml")  # stable: manifest first, the rest stay in name order
    return [(n, (folder / n).read_bytes()) for n in names]


def build(folder: Path) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members(folder):
            info = zipfile.ZipInfo(name, FIXED_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 3  # always "Unix", whatever machine builds it
            zf.writestr(info, data)
    return out.getvalue()


def main(argv: list[str]) -> int:
    check = "--check" in argv
    stale = 0
    for package, source in PACKAGES.items():
        data = build(SAMPLE / ".src" / source)
        target = SAMPLE / package
        if check:
            if not target.is_file() or target.read_bytes() != data:
                print(f"{target} differs from a build of .src/{source}", file=sys.stderr)
                stale += 1
        else:
            target.write_bytes(data)
            print(f"wrote {target} ({len(data)} bytes)")
    import pyrage  # dev dependency

    identity = pyrage.x25519.Identity.from_str(next(
        line for line in IDENTITY_FILE.read_text().splitlines() if line.startswith("AGE-SECRET-KEY-1")))
    jobs = [(p, s, lambda b: pyrage.passphrase.decrypt(b, SAMPLE_PASSPHRASE),
             lambda d: pyrage.passphrase.encrypt(d, SAMPLE_PASSPHRASE)) for p, s in ENCRYPTED.items()]
    jobs += [(p, s, lambda b: pyrage.decrypt(b, [identity]), lambda d: pyrage.encrypt(d, [identity.to_public()]))
             for p, s in KEYED.items()]
    for package, source, decrypt, encrypt in jobs:
        data = build(SAMPLE / ".src" / source)
        target = SAMPLE / package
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

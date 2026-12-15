"""Fetch the browser libraries bundled with the reader (R3.5 KaTeX, R3.6 Mermaid) into src/mdq_reader/static/vendor/.

Run from the repository root:   uv run python scripts/vendor_assets.py
Downloads each package's tarball from the npm registry, checks it against the registry's sha512 `integrity`
value recorded below, and copies only the files the page uses, plus the licence. The page never fetches anything
at view time: these files are committed. To upgrade, change a version and its integrity here, run this again and
re-run the tests (`tests/test_r3_5_maths.py` checks VENDOR.json against the files).
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "mdq_reader" / "static" / "vendor"

PACKAGES = {
    "katex": {
        "version": "0.19.1",
        "integrity": "sha512-jG8uKntjSEcm2EpQOh0XturpPuuC9r3Sq5HLHdsFdWZT27E672SF19QEi+of0/YeOy15lDgRhKvr5614uRrEfA==",
        # the woff2 fonts only: every browser the reader targets reads woff2, so the woff/ttf fallbacks named in
        # katex.min.css are never requested
        "files": ["LICENSE", "dist/katex.min.js", "dist/katex.min.css", "dist/fonts/*.woff2"],
    },
    "mermaid": {
        "version": "12.4.1",
        "integrity": "sha512-8uCLCSeow+N6CrNzAB54lbNFipC1DOPXZeOTeSlfvJaNUohg0A9eebmJNxs4Ik/OyEDqmF2thvyCzkwkmNnTtg==",
        # the single-file classic bundle (sets globalThis.mermaid); the ESM build is 200+ lazily loaded chunks
        "files": ["LICENSE", "dist/mermaid.min.js"],
    },
}


def fetch(name: str, spec: dict) -> dict[str, str]:
    url = f"https://registry.npmjs.org/{name}/-/{name}-{spec['version']}.tgz"
    data = urllib.request.urlopen(url, timeout=60).read()
    algo, _, expected = spec["integrity"].partition("-")
    got = base64.b64encode(hashlib.new(algo, data).digest()).decode()
    if got != expected:
        sys.exit(f"{name}: integrity mismatch (expected {expected}, got {got})")
    target = OUT / name
    shutil.rmtree(target, ignore_errors=True)
    hashes: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for member in tar.getmembers():
            rel = member.name.removeprefix("package/")
            if not member.isfile() or not any(Path(rel).match(p) for p in spec["files"]):
                continue
            dest = target / rel.removeprefix("dist/")
            dest.parent.mkdir(parents=True, exist_ok=True)
            content = tar.extractfile(member).read()  # type: ignore[union-attr]
            dest.write_bytes(content)
            hashes[dest.relative_to(OUT).as_posix()] = hashlib.sha256(content).hexdigest()
    return hashes


def main() -> None:
    # R13.1: keep what other scripts recorded (the editor bundle, scripts/build_editor.py)
    path = OUT / "VENDOR.json"
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"packages": {}, "files": {}}
    manifest = {
        "packages": {k: v for k, v in old["packages"].items() if k not in PACKAGES},
        "files": {k: v for k, v in old["files"].items() if k.split("/", 1)[0] not in PACKAGES},
    }
    for name, spec in PACKAGES.items():
        manifest["packages"][name] = {"version": spec["version"], "integrity": spec["integrity"]}
        manifest["files"].update(fetch(name, spec))
    manifest["files"] = dict(sorted(manifest["files"].items()))
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(manifest['files'])} files to {OUT}")


if __name__ == "__main__":
    main()

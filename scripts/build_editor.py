"""Build the source editor (R13.1) into src/mdq_reader/static/vendor/codemirror/.

Run from the repository root:   uv run python scripts/build_editor.py
Needs Node.js (npm). Installs the exact versions in editor-src/package-lock.json (`npm ci`, which checks every
package against the lockfile's integrity hashes), bundles editor-src/editor.js with esbuild into one minified ES
module, collects the licences, and records the files in vendor/VENDOR.json. The page never fetches anything at
view time: the output is committed. To upgrade, change versions in editor-src/package.json, run `npm install`
there to refresh the lockfile, run this again and re-run the tests.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "editor-src"
VENDOR = REPO / "src" / "mdq_reader" / "static" / "vendor"
OUT = VENDOR / "codemirror"


def main() -> None:
    npm = shutil.which("npm")
    if npm is None:
        raise SystemExit("npm not found: install Node.js to build the editor")
    subprocess.run([npm, "ci", "--no-audit", "--no-fund"], cwd=SRC, check=True)
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    esbuild = SRC / "node_modules" / ".bin" / "esbuild"
    subprocess.run([str(esbuild), "editor.js", "--bundle", "--format=esm", "--minify", "--legal-comments=none",
                    "--target=es2020", f"--outfile={OUT / 'editor.js'}"], cwd=SRC, check=True)
    lock = json.loads((SRC / "package-lock.json").read_text(encoding="utf-8"))
    licences = []
    versions = {}
    for key, info in sorted(lock["packages"].items()):
        if not key.startswith("node_modules/") or info.get("dev"):
            continue
        name = key.removeprefix("node_modules/")
        versions[name] = info["version"]
        folder = SRC / key
        text = next((f.read_text(encoding="utf-8") for f in sorted(folder.glob("LICEN[CS]E*"))), None)
        licences.append(f"== {name} {info['version']} ({info.get('license', '?')}) ==\n{text or '(no licence file)'}\n")
    (OUT / "LICENSES.txt").write_text("\n".join(licences), encoding="utf-8")

    manifest_path = VENDOR / "VENDOR.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["packages"]["codemirror"] = {
        "built_from": "editor-src/package-lock.json",
        "lock_sha256": hashlib.sha256((SRC / "package-lock.json").read_bytes()).hexdigest(),
        "versions": versions,
    }
    manifest["files"] = {k: v for k, v in manifest["files"].items() if not k.startswith("codemirror/")}
    for f in sorted(OUT.iterdir()):
        manifest["files"][f"codemirror/{f.name}"] = hashlib.sha256(f.read_bytes()).hexdigest()
    manifest["files"] = dict(sorted(manifest["files"].items()))
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"built {OUT / 'editor.js'} ({(OUT / 'editor.js').stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()

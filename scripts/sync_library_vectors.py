"""Copy mdq's calc, unit and currency conformance cases into tests/fixtures/r4/library-vectors.json (R4.6 gate).

The reader's gate runs every one of them through its own API and checks it gets the library's expected result.
Run from the repository root with a checkout of the mdq commit that pyproject.toml pins:

    uv run python scripts/sync_library_vectors.py ../mdq

Re-run it whenever the pin moves. Cases are copied unchanged; nothing here is computed.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "r4" / "library-vectors.json"
FILES = ("conformance/cases/extended-markdown-8-11.json", "conformance/cases/units-sources-package.json")
# Rule families of F11-F15 (calc grammar, scopes, decimals, units, currency) plus located calc diagnostics.
FAMILIES = ("CALC-", "UCAT-", "UNIT-", "FX-")


def main(mdq: Path) -> None:
    commit = subprocess.run(["git", "-C", str(mdq), "rev-parse", "--short=7", "HEAD"], check=True,
                            capture_output=True, text=True).stdout.strip()
    cases, sources = [], {}
    for name in FILES:
        raw = (mdq / name).read_bytes()
        sources[name] = hashlib.sha256(raw).hexdigest()
        for case in json.loads(raw):
            if any(rule.startswith(FAMILIES) for rule in case["rules"]):
                cases.append(case)
    OUT.write_text(json.dumps({"mdq_commit": commit, "sources": sources, "cases": cases}, indent=1,
                              ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(cases)} cases from mdq {commit} to {OUT.relative_to(Path.cwd())}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: sync_library_vectors.py PATH_TO_MDQ_CHECKOUT")
    main(Path(sys.argv[1]))

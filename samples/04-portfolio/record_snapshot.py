"""Record snapshot.json the way a reader will in R5: one explicit, authorised fetch per declared source.

The transport here is FAKE (it never touches the network) and always answers {"price": 187.25}.
Run from the repository root:  uv run python samples/04-portfolio/record_snapshot.py
"""
import json
import re
from decimal import Decimal
from pathlib import Path

import mdq

HERE = Path(__file__).resolve().parent
ENTRY = "portfolio.mdq"


def fake_transport(request: dict) -> dict:
    if request["op"] == "resolve":  # DNS lookup
        return {"addresses": ["93.184.216.34"]}
    return {"status": 200, "headers": {}, "body": b'{"price": 187.25}', "peer": request["address"]}


def to_json(entries: list) -> str:
    """JSON with Decimals written as exact numbers (never through float)."""
    text = json.dumps(entries, indent=2, default=lambda d: f"__DEC__{d}__" if isinstance(d, Decimal) else str(d))
    return re.sub(r'"__DEC__(-?[0-9.]+)__"', r"\1", text) + "\n"


def main() -> None:
    fs = mdq.DirectoryFS(HERE)
    allow = {"network": "allow"}
    entries = [
        mdq.test_source(ENTRY, fs, name=d.name, transport=fake_transport, retrieved_at="2026-12-10T09:00:00Z",
                        host_policy=allow, library_policy=allow)
        for d in mdq.validate_sources(ENTRY, fs)
        if d.source is not None
    ]
    (HERE / "snapshot.json").write_text(to_json(entries))
    print(f"wrote snapshot.json ({len(entries)} entries)")


if __name__ == "__main__":
    main()

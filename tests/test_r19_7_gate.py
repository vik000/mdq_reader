"""R19.7 Gate. On every sample document: the calc results the reader shows (the render's data, which the calc editor
and the {{ picker use) equal what `mdq.evaluate` returns for the same files, rates and inputs; renaming each variable a
document declares, everywhere, compiles to the same output (or, when another file also uses it, to mdq's
undefined-variable problem naming it), and renaming it back gives the file byte for byte; the uses the reader lists
are mdq's. Nothing is written by the API."""
from __future__ import annotations

import shutil
from decimal import Decimal
from pathlib import Path

import mdq
import pytest

from mdq_reader.host.mdq_adapter import read_metadata
from mdq_reader.host.rates import choose_valuation, load_rates
from mdq_reader.host.snapshots import load_snapshot
from r5_helpers import SAMPLES, client


def documents() -> list[Path]:
    found = []
    for f in sorted(SAMPLES.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in (".md", ".mdq") or ".src" in f.parts or f.parent == SAMPLES:
            continue
        data = f.read_bytes()
        if data.startswith((b"PK\x03\x04", b"age-encryption")):
            continue
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        found.append(f)
    return found


DOCS = documents()
IDS = [str(d.relative_to(SAMPLES)) for d in DOCS]


def sample_root(doc: Path) -> Path:
    return SAMPLES / doc.relative_to(SAMPLES).parts[0]


def test_there_are_samples_with_calc():
    assert len(DOCS) >= 15
    assert sum("```calc" in d.read_text() for d in DOCS) >= 4


def declared_inputs(root: Path, path: str) -> dict[str, str]:
    """A value for every host-supplied (typed, no source) variable, as the page would type it."""
    meta, _ = read_metadata((root / path).read_text())
    out = {}
    for name, spec in ((meta or {}).get("variables") or {}).items():
        if isinstance(spec, dict) and "type" in spec and "source" not in spec:
            out[name] = {"number": "3", "boolean": "true", "date": "2026-01-01"}.get(spec["type"], "x")
    return out


@pytest.mark.parametrize("doc", DOCS, ids=IDS)
def test_calc_results_shown_equal_mdq_evaluate(doc):
    root = sample_root(doc)
    path = doc.relative_to(root).as_posix()
    inputs = declared_inputs(root, path)
    c = client(root, path)
    r = c.post("/api/render", json={"path": path, "mode": "plain", "inputs": inputs})
    assert r.status_code == 200
    data = r.json()["data"]
    rates = load_rates(root)
    valuation, _ = choose_valuation(rates, None)
    declared = read_metadata((root / path).read_text())[0]["variables"] if inputs else {}
    typed = {}
    for name, value in inputs.items():
        kind = declared[name]["type"]
        typed[name] = Decimal(value) if kind == "number" else (value == "true") if kind == "boolean" else value
    try:
        snapshot = load_snapshot(root, path)
        ev = mdq.evaluate(path, mdq.DirectoryFS(str(root)), inputs=typed or None,
                          observations=[dict(o) for o in rates.observations] or None, valuation=valuation.value,
                          snapshot=[dict(e) for e in snapshot.entries] if snapshot else None)
    except mdq.MdqError:
        assert data is None  # mdq refuses it: the reader shows no results either (sources, problems)
        return
    assert data is not None
    shown = [(b["path"], b["line"], [(x["name"], x["line"], x["display"]) for x in b["results"]]) for b in data["calc"]]
    want = [(b.path, b.line, [(x.name, x.line, x.display) for x in b.results]) for b in ev.calc]
    assert shown == want


@pytest.mark.parametrize("doc", DOCS, ids=IDS)
def test_uses_listed_are_mdqs(doc):
    root = sample_root(doc)
    path = doc.relative_to(root).as_posix()
    text = doc.read_text()
    got = client(root, path).post("/api/variables/uses", json={"path": path, "text": text}).json()
    try:
        want = [(u.kind, u.name, u.start, u.end) for u in mdq.variable_uses(text)]
    except mdq.MdqError:
        assert got["problem"] is not None and got["uses"] == []
        return
    assert [(u["kind"], u["name"], u["start"], u["end"]) for u in got["uses"]] == want


def own_variables(text: str) -> list[str]:
    meta, _ = read_metadata(text)
    variables = (meta or {}).get("variables")
    return list(variables) if isinstance(variables, dict) else []


@pytest.mark.parametrize("doc", DOCS, ids=IDS)
def test_rename_everywhere_compiles_the_same_and_back_is_byte_exact(tmp_path, doc):
    root = sample_root(doc)
    folder = tmp_path / "s"
    shutil.copytree(root, folder)
    path = doc.relative_to(root).as_posix()
    text = doc.read_text()
    names = own_variables(text)
    if not names:
        return
    c = client(folder, path)
    inputs = declared_inputs(folder, path)

    def render(t, renamed=None):
        (folder / path).write_text(t)
        given = {(f"{k}_renamed" if k == renamed else k): v for k, v in inputs.items()}
        r = c.post("/api/render", json={"path": path, "mode": "plain", "inputs": given}).json()
        return r["html"], r["diagnostics"]

    before = render(text)
    for name in names:
        new = f"{name}_renamed"
        got = c.post("/api/variables/rename", json={"path": path, "text": text, "name": name, "new_name": new}).json()
        if got["problem"]:
            assert got["problem"]["code"] in ("MDQ_INVALID_SYNTAX", "MDQ_CALC_ERROR", "MDQ_UNSUPPORTED_FEATURE")
            continue  # mdq cannot list this document's uses (a problem sample): nothing is renamed
        after = render(got["text"], name)
        if before[0] is not None and after != before:
            assert not after[0] and any(name in d["message"] for d in after[1]), name  # used by another file
        back = c.post("/api/variables/rename", json={"path": path, "text": got["text"], "name": new,
                                                     "new_name": name}).json()
        assert back["text"] == text, name
    (folder / path).write_text(text)


def test_nothing_is_written(tmp_path):
    folder = tmp_path / "s"
    shutil.copytree(SAMPLES / "08-calc", folder)
    before = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    c = client(folder, "solar.mdq")
    text = (folder / "solar.mdq").read_text()
    c.post("/api/variables/uses", json={"path": "solar.mdq", "text": text})
    c.post("/api/variables/rename", json={"path": "solar.mdq", "text": text, "name": "panels", "new_name": "n"})
    c.post("/api/metadata", json={"path": "solar.mdq", "text": text, "op": "set", "key": ["variables", "vat"],
                                  "value": "20.5", "number": True})
    c.get("/api/units")
    after = {p: p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    assert after == before

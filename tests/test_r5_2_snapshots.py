"""R5.2: recorded source values live in the project (`.mdq-reader/snapshots/<document>.json`) and are replayed
offline every time a document is opened. Opening never fetches; a value not recorded yet is a request, not a
failure."""
import json
import os
import re
import shutil
import socket
from decimal import Decimal

import pytest

from mdq_reader.host.mdq_adapter import BAD_SNAPSHOT_HINT, CHANGED_HINT, SNAPSHOT_HINT, compile_file
from mdq_reader.host.snapshots import SnapshotError, load_snapshot, recorded, save_snapshot, snapshot_path
from r5_helpers import SAMPLES, client, serve5  # noqa: F401

KEY = "a" * 64
SRC = {"kind": "http", "named": None, "origin": "https://api.example.org:443", "key": KEY}


def doc(tmp_path, body="Price {{price}}, open {{open}}, note {{note}}\n", sources=None):
    sources = sources or {"price": "number", "open": "boolean", "note": "string"}
    decl = "".join(f"  {n}:\n    type: {t}\n    source:\n      kind: http\n      url: https://api.example.org/{n}\n"
                   f"      format: json\n" for n, t in sources.items())
    (tmp_path / "d.mdq").write_text(f"---\nvariables:\n{decl}---\n{body}")
    return tmp_path


def entry(name, type_, value, key=KEY):
    return {"name": name, "type": type_, "value": value, "unit": None, "retrieved_at": "2026-12-12T10:00:00Z",
            "source": {**SRC, "key": key}}


def real_entries(root, names=("price", "open", "note"), values=(Decimal("1234567890.1234567890123456789"), True,
                                                                   "hé")):
    """Entries with the keys mdq computes for these declarations (through mdq's own resolver, fake transport)."""
    import mdq
    out = []
    for name, value in zip(names, values, strict=True):
        body = json.dumps(value if not isinstance(value, Decimal) else "X").encode()
        if isinstance(value, Decimal):
            body = str(value).encode()

        def t(req, body=body):
            if req["op"] == "resolve":
                return {"addresses": ["93.184.216.34"]}
            return {"status": 200, "headers": {}, "body": body, "peer": req["address"]}
        out.append(mdq.test_source("d.mdq", mdq.DirectoryFS(root), name=name, transport=t,
                                   retrieved_at="2026-12-12T10:00:00Z", host_policy={"network": "allow"},
                                   library_policy={"network": "allow"}))
    return out


# --- the snapshot file --------------------------------------------------------------------------------------------


def test_snapshot_path():
    assert snapshot_path("a/b.mdq") == ".mdq-reader/snapshots/a/b.mdq.json"
    for bad in ("", "/etc/x.md", "../x.md", "a/../../x.md"):
        with pytest.raises(ValueError):
            snapshot_path(bad)


def test_no_snapshot(tmp_path):
    s = load_snapshot(tmp_path, "d.mdq")
    assert s.entries == () and not s.exists and s.problem is None and s.path == ".mdq-reader/snapshots/d.mdq.json"


def test_round_trip_is_exact(tmp_path):
    doc(tmp_path)
    entries = real_entries(tmp_path)
    rel = save_snapshot(tmp_path, "d.mdq", entries, "2026-12-12T10:00:01Z")
    raw = json.loads((tmp_path / rel).read_text())
    assert raw["entries"][0]["value"] == "1234567890.1234567890123456789"  # text, never a JSON float
    s = load_snapshot(tmp_path, "d.mdq")
    assert s.refreshed_at == "2026-12-12T10:00:01Z" and s.exists and s.problem is None
    assert [e["value"] for e in s.entries] == [Decimal("1234567890.1234567890123456789"), True, "hé"]
    out = compile_file(tmp_path, "d.mdq", snapshot=s.entries)
    assert out.markdown == "Price 1234567890.1234567890123456789, open true, note hé\n"
    assert [(x.name, x.status, x.value) for x in out.sources] == [
        ("price", "recorded", "1234567890.1234567890123456789"), ("open", "recorded", "true"), ("note", "recorded", "hé")]


@pytest.mark.parametrize("text", [
    "nope", "[]", '{"version": 1}',
    '{"version": 2, "document": "d.mdq", "refreshed_at": "t", "entries": []}',
    '{"version": 1, "document": "other.mdq", "refreshed_at": "t", "entries": []}',
    '{"version": 1, "document": "d.mdq", "refreshed_at": "t", "entries": [{"name": "price"}]}',
    ('{"version": 1, "document": "d.mdq", "refreshed_at": "t", "entries": [{"name": "price", "type": "number", '
    '"value": 1.5, "unit": null, "retrieved_at": "t", "source": {"kind": "http", "named": null, "origin": "o", '
    '"key": "k"}}]}'),
    ('{"version": 1, "document": "d.mdq", "refreshed_at": "t", "entries": [{"name": "price", "type": "number", '
    '"value": "1e5", "unit": null, "retrieved_at": "t", "source": {"kind": "http", "named": null, "origin": "o", '
    '"key": "k"}}]}'),
])
def test_a_broken_snapshot_is_one_warning(tmp_path, text):
    doc(tmp_path)
    (tmp_path / ".mdq-reader/snapshots").mkdir(parents=True)
    (tmp_path / ".mdq-reader/snapshots/d.mdq.json").write_text(text)
    s = load_snapshot(tmp_path, "d.mdq")
    assert s.entries == () and s.exists and s.problem.code == "MDQ_READER_BAD_SNAPSHOT"
    assert s.problem.severity == "warning"
    a = client(tmp_path, "d.mdq").post("/api/render", json={}).json()
    assert [d["code"] for d in a["diagnostics"]] == ["MDQ_SOURCE_UNRESOLVED", "MDQ_READER_BAD_SNAPSHOT"]
    assert a["needs_refresh"] == ["price", "open", "note"]


@pytest.mark.security
def test_symbolic_links_are_never_followed(tmp_path):
    project, outside = tmp_path / "p", tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    doc(project)
    (project / ".mdq-reader").mkdir()
    os.symlink(outside, project / ".mdq-reader" / "snapshots")
    with pytest.raises(SnapshotError):
        save_snapshot(project, "d.mdq", [], "2026-12-12T10:00:00Z")
    assert list(outside.iterdir()) == []
    (outside / "d.mdq.json").write_text('{"version": 1, "document": "d.mdq", "refreshed_at": "t", "entries": []}')
    assert load_snapshot(project, "d.mdq").problem.code == "MDQ_READER_BAD_SNAPSHOT"
    # a link AS the snapshot file is replaced, not written through
    (project / ".mdq-reader" / "snapshots").unlink()
    (project / ".mdq-reader" / "snapshots").mkdir()
    victim = outside / "victim.txt"
    victim.write_text("keep")
    os.symlink(victim, project / ".mdq-reader/snapshots/d.mdq.json")
    assert load_snapshot(project, "d.mdq").problem is not None
    with pytest.raises(SnapshotError):
        save_snapshot(project, "d.mdq", [], "2026-12-12T10:00:00Z")
    assert victim.read_text() == "keep"


# --- replay ------------------------------------------------------------------------------------------------------


def test_missing_value_is_a_request_not_a_failure(tmp_path):
    doc(tmp_path)
    out = compile_file(tmp_path, "d.mdq")
    assert out.markdown is None and out.needs_refresh == ("price", "open", "note")
    assert out.diagnostics[0].hint == SNAPSHOT_HINT
    assert [s.status for s in out.sources] == ["missing"] * 3
    assert out.sources[0].host == "api.example.org" and out.sources[0].url == "https://api.example.org/price"


def test_leftover_entries_are_left_out_and_shown(tmp_path):
    doc(tmp_path)
    entries = [*real_entries(tmp_path), entry("gone", "string", "x")]
    out = compile_file(tmp_path, "d.mdq", snapshot=entries)
    assert out.ok and out.unused == ("gone",)


def test_changed_declaration_asks_for_a_refresh(tmp_path):
    doc(tmp_path)
    entries = real_entries(tmp_path)
    doc(tmp_path, sources={"price": "string", "open": "boolean", "note": "string"})  # price's type changed
    out = compile_file(tmp_path, "d.mdq", snapshot=entries)
    assert out.diagnostics[0].hint == CHANGED_HINT and out.needs_refresh == ("price",)
    assert [s.status for s in out.sources] == ["changed", "recorded", "recorded"]


def test_mdq_refuses_a_malformed_entry(tmp_path):
    doc(tmp_path)
    out = compile_file(tmp_path, "d.mdq", snapshot=[entry("price", "number", Decimal(1), key="nothex")])
    assert out.diagnostics[0].code == "MDQ_SOURCE_INVALID" and out.diagnostics[0].hint == BAD_SNAPSHOT_HINT
    assert out.needs_refresh == ()


def test_sample_portfolio_replays_its_snapshot():
    root = SAMPLES / "04-portfolio"
    assert len(recorded(root, "portfolio.mdq")) == 1
    a = client(root, "portfolio.mdq").post("/api/render", json={"inputs": {"quarter": "Q4"}}).json()
    assert "ACME trades at 187.25 USD" in a["html"] and a["needs_refresh"] == []
    assert a["sources"] == {
        "declared": [{"name": "price", "type": "number", "unit": "USD", "url": "https://quotes.example.invalid/v1/ACME",
                      "host": "quotes.example.invalid", "kind": "http", "named": "quotes", "status": "recorded",
                      "value": "187.25", "retrieved_at": "2026-12-10T09:00:00Z",
                      "fetched_here": False}],  # fetched_here: R5.5
        "snapshot": {"path": ".mdq-reader/snapshots/portfolio.mdq.json", "exists": True,
                     "refreshed_at": "2026-12-10T09:00:00Z"},
        "unused": [],
    }


def test_api_without_snapshot(tmp_path):
    shutil.copytree(SAMPLES / "04-portfolio", tmp_path / "p")
    shutil.rmtree(tmp_path / "p/.mdq-reader")
    a = client(tmp_path / "p", "portfolio.mdq").post("/api/render", json={"inputs": {"quarter": "Q4"}}).json()
    assert a["html"] == "" and a["needs_refresh"] == ["price"]
    assert a["sources"]["snapshot"] == {"path": ".mdq-reader/snapshots/portfolio.mdq.json", "exists": False,
                                        "refreshed_at": None}
    assert a["diagnostics"][0]["hint"] == SNAPSHOT_HINT


@pytest.mark.security
def test_opening_never_touches_the_network(tmp_path, monkeypatch):
    calls = []

    def refuse(*args, **kwargs):
        calls.append(args)
        raise AssertionError("network")

    c = client(SAMPLES / "04-portfolio", "portfolio.mdq")
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    for body in ({}, {"inputs": {"quarter": "Q4"}}, {"mode": "plain", "show_calc": True}):
        assert c.post("/api/render", json=body).status_code == 200
    assert calls == []


def test_dev_tool_replays_too(tmp_path, capsys):
    from mdq_reader import cli
    from mdq_reader.check import check_project
    out = tmp_path / "o.html"
    cli.main(["render", str(SAMPLES / "04-portfolio" / "portfolio.mdq"), "-o", str(out)])
    # the dev tool has no inputs, so `quarter` is what stops it, never the price (which is recorded)
    assert "quarter" in capsys.readouterr().err
    problems = check_project(SAMPLES / "04-portfolio")["portfolio.mdq"]
    assert [d.message for d in problems] == ["no value for the host-supplied variable 'quarter' (pass it in inputs)"]


# --- the page ----------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_sources_section_and_request_card(serve5, open_page, tmp_path):  # noqa: F811
    w = open_page(serve5(SAMPLES / "04-portfolio", "portfolio.mdq"))
    p = w.page
    p.fill("#mdqr-input-quarter", "Q4")
    p.click(".mdqr-inputs button[type=submit]")
    expect(p.locator("#mdqr-document")).to_contain_text("ACME trades at 187.25 USD")
    src = p.locator(".mdqr-sources")
    expect(src).to_contain_text("187.25 USD · retrieved 2026-12-10T09:00:00Z")
    expect(src).to_contain_text("from quotes.example.invalid")
    expect(p.locator(".mdqr-snapshot")).to_contain_text("Recorded in .mdq-reader/snapshots/portfolio.mdq.json")

    shutil.copytree(SAMPLES / "04-portfolio", tmp_path / "p")
    shutil.rmtree(tmp_path / "p/.mdq-reader")
    w2 = open_page(serve5(tmp_path / "p", "portfolio.mdq"))
    p2 = w2.page
    p2.fill("#mdqr-input-quarter", "Q4")
    p2.click(".mdqr-inputs button[type=submit]")
    card = p2.locator(".mdqr-needs-refresh")
    expect(card).to_contain_text("This document gets values from the network")
    expect(card).to_contain_text("price is not recorded yet (from quotes.example.invalid)")
    expect(card).to_contain_text("Nothing has been fetched")
    expect(p2.locator("#mdqr-problems")).to_be_hidden()
    expect(p2.locator(".mdqr-sources")).to_contain_text("not fetched yet")
    assert re.search("Nothing recorded yet", p2.inner_text(".mdqr-snapshot"))
    assert w.errors == [] and w.foreign == [] and w2.errors == [] and w2.foreign == []

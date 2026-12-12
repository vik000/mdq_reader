"""R5.6, the R5 gate (roadmap M5): "Default deny holds; no network call on open; offline replay reproduces a refreshed
view".

- Default deny: with no settings, nothing is ever fetched, whatever a document requests; with the network on, nothing
  is fetched for a document the user has not approved, or one that switches the network off; mdq refuses private
  addresses even for an approved document (R5.4's tests).
- No network call on open: rendering every sample, in every mode, never calls the transport or opens a socket; the
  page makes no request to another host; only Refresh fetches.
- Offline replay: a refreshed view of `samples/09-sources` (real crates.io answers recorded on 2026-12-12 in
  tests/fixtures/r5/, served by a scripted transport) is reproduced exactly by a new server with no network at all.
"""
import re
import shutil
import socket
from pathlib import Path

import pytest

from mdq_reader.host.policy import Settings, UserPolicy
from r5_helpers import NOW, SAMPLES, FakeTransport, NoNetwork, client, serve5  # noqa: F401

FIXTURES = Path(__file__).parent / "fixtures" / "r5"
CRATES = {f"https://crates.io/api/v1/crates/{c}?include=": (FIXTURES / f"crates-{c}.json").read_bytes()
          for c in ("pyo3", "serde")}
SOURCED = [(SAMPLES / "04-portfolio", "portfolio.mdq"), (SAMPLES / "09-sources", "index.mdq")]


def every_sample_document():
    for folder in sorted(p for p in SAMPLES.iterdir() if p.is_dir()):
        for doc in sorted(folder.rglob("*.md*")):
            if doc.suffix in (".md", ".mdq") and ".mdq-reader" not in doc.parts:
                yield folder, doc.relative_to(folder).as_posix()


@pytest.fixture
def no_sockets(monkeypatch):
    calls = []

    def refuse(*args, **kwargs):
        calls.append(args)
        raise AssertionError("the network was used")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    return calls


def copy_of(tmp_path, folder):
    dest = tmp_path / folder.name
    shutil.copytree(folder, dest, ignore=shutil.ignore_patterns(".mdq-reader"))
    return dest


# --- default deny ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("root,entry", SOURCED)
def test_default_deny(tmp_path, root, entry):
    t = NoNetwork()
    c = client(root, entry, UserPolicy(tmp_path / "fresh-user"), transport=t)
    p = c.post("/api/render", json={}).json()["permission"]
    assert p["state"] == "network_off" and p["effective"]["network"] == "deny"
    a = c.post("/api/refresh", json={"path": entry}).json()
    assert a["refreshed"] is False and a["diagnostics"][0]["code"] == "MDQ_READER_NOT_APPROVED"
    assert c.post("/api/permission", json={"path": entry, "allow": True}).json()["changed"] is False
    assert t.calls == []


def test_a_documents_request_is_never_a_grant(tmp_path):
    root = copy_of(tmp_path, SAMPLES / "09-sources")
    text = (root / "index.mdq").read_text().replace("network: optional", "network: required")
    (root / "index.mdq").write_text(text)
    t = NoNetwork()
    c = client(root, "index.mdq", UserPolicy(tmp_path / "u"), transport=t)
    p = c.post("/api/render", json={}).json()["permission"]
    assert p["requested"]["network"] == "required" and p["requested"]["hosts"] == ["crates.io"]
    assert p["effective"]["network"] == "deny" and p["state"] == "network_off"
    c.put("/api/settings", json={"network": "on"})
    assert c.post("/api/render", json={}).json()["permission"]["state"] == "needs_approval"  # still the user's call
    assert c.post("/api/refresh", json={"path": "index.mdq"}).json()["refreshed"] is False
    assert t.calls == []


def test_approval_is_needed_per_document_even_with_the_network_on(tmp_path):
    root = copy_of(tmp_path, SAMPLES / "09-sources")
    (root / "other.mdq").write_text((root / "index.mdq").read_text())
    user = UserPolicy(tmp_path / "u")
    user.save(Settings("on"))
    t = FakeTransport(CRATES)
    c = client(root, "index.mdq", user, transport=t, clock=lambda: NOW)
    c.post("/api/permission", json={"path": "index.mdq", "allow": True})
    assert c.post("/api/refresh", json={"path": "other.mdq"}).json()["refreshed"] is False
    assert t.calls == []
    assert c.post("/api/refresh", json={"path": "index.mdq"}).json()["refreshed"] is True


# --- no network call on open -------------------------------------------------------------------------------------


@pytest.mark.security
def test_no_network_call_on_open(tmp_path, no_sockets):
    docs = list(every_sample_document())
    assert len(docs) > 25 and (SAMPLES / "09-sources", "index.mdq") in docs
    user = UserPolicy(tmp_path / "u")
    user.save(Settings("on", ("crates.io", "quotes.example.invalid")))  # even fully trusted, opening never fetches
    for root, entry in docs:
        t = NoNetwork()
        c = client(root, entry, user, transport=t)
        for body in ({}, {"mode": "plain"}, {"show_calc": True}):
            assert c.post("/api/render", json=body).status_code == 200
        c.get("/api/tree")
        c.get("/api/settings")
        c.get("/api/audit")
        assert t.calls == [], entry
    assert no_sockets == []


# --- offline replay ----------------------------------------------------------------------------------------------


def test_offline_replay_reproduces_a_refreshed_view(tmp_path, monkeypatch):
    root = copy_of(tmp_path, SAMPLES / "09-sources")
    user = UserPolicy(tmp_path / "u")
    user.save(Settings("on"))
    t = FakeTransport(CRATES)
    online = client(root, "index.mdq", user, transport=t, clock=lambda: NOW)
    assert online.post("/api/render", json={}).json()["needs_refresh"] == [
        "pyo3_version", "pyo3_downloads", "serde_version", "serde_downloads"]
    online.post("/api/permission", json={"path": "index.mdq", "allow": True})
    a = online.post("/api/refresh", json={"path": "index.mdq"}).json()
    assert a["refreshed"] is True and len(t.gets) == 4
    assert {g["headers"]["User-Agent"] for g in t.gets} == {"mdq-reader/0.1.0"}  # crates.io refuses requests without
    refreshed = {(m, c): online.post("/api/render", json={"mode": m, "show_calc": c}).json()
                 for m in ("rich", "plain") for c in (False, True)}
    html = refreshed[("rich", False)]["html"]
    assert "<td>0.30.1</td>" in html and "<td>1.0.230</td>" in html
    assert "334.784407" in html and "1911.999007" in html
    calls = []

    def offline_socket(*args, **kwargs):
        calls.append(args)
        raise OSError("offline")

    monkeypatch.setattr(socket, "getaddrinfo", offline_socket)
    monkeypatch.setattr(socket, "create_connection", offline_socket)
    offline = client(root, "index.mdq", UserPolicy(tmp_path / "someone-else"), transport=NoNetwork())
    for (mode, calc), before in refreshed.items():
        again = offline.post("/api/render", json={"mode": mode, "show_calc": calc}).json()
        for key in ("html", "data", "diagnostics", "needs_refresh"):
            assert again[key] == before[key], (mode, calc, key)
    assert calls == []


def test_replay_is_exact_for_every_mode(tmp_path):
    root = copy_of(tmp_path, SAMPLES / "09-sources")
    user = UserPolicy(tmp_path / "u")
    user.save(Settings("on"))
    online = client(root, "index.mdq", user, transport=FakeTransport(CRATES), clock=lambda: NOW)
    online.post("/api/permission", json={"path": "index.mdq", "allow": True})
    online.post("/api/refresh", json={"path": "index.mdq"})
    offline = client(root, "index.mdq", UserPolicy(None), transport=NoNetwork())
    for body in ({}, {"mode": "plain"}, {"show_calc": True}, {"mode": "plain", "show_calc": True}):
        a = online.post("/api/render", json=body).json()
        b = offline.post("/api/render", json=body).json()
        for key in ("html", "data", "diagnostics", "needs_refresh", "needs_inputs"):
            assert a[key] == b[key], (body, key)
        assert [s["value"] for s in a["sources"]["declared"]] == [s["value"] for s in b["sources"]["declared"]]


def test_a_later_refresh_changes_the_view_only_when_asked(tmp_path):
    root = copy_of(tmp_path, SAMPLES / "09-sources")
    user = UserPolicy(tmp_path / "u")
    user.save(Settings("on"))
    t = FakeTransport(CRATES)
    c = client(root, "index.mdq", user, transport=t, clock=lambda: NOW)
    c.post("/api/permission", json={"path": "index.mdq", "allow": True})
    c.post("/api/refresh", json={"path": "index.mdq"})
    first = c.post("/api/render", json={}).json()["html"]
    url = "https://crates.io/api/v1/crates/pyo3?include="
    t.routes[url] = t.routes[url].replace(b'"downloads":334784407', b'"downloads":334800000')
    assert c.post("/api/render", json={}).json()["html"] == first  # the source changed; the view did not
    c.post("/api/refresh", json={"path": "index.mdq"})
    assert "334.8" in c.post("/api/render", json={}).json()["html"]


# --- the page ----------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_tour(serve5, open_page, tmp_path):  # noqa: F811
    """Open the sample (a request, not an error), turn the network on, approve, refresh, then reopen it on a server
    with no network: the same table."""
    root = copy_of(tmp_path, SAMPLES / "09-sources")
    user = UserPolicy(tmp_path / "u")
    t = FakeTransport(CRATES)
    w = open_page(serve5(root, "index.mdq", user=user, transport=t, clock=lambda: NOW))
    p = w.page
    expect(p.locator(".mdqr-needs-refresh")).to_contain_text("This document gets values from the network")
    expect(p.locator(".mdqr-needs-refresh")).to_contain_text("(from crates.io)")
    expect(p.locator("#mdqr-problems")).to_be_hidden()
    box = p.locator(".mdqr-permission")
    expect(box).to_have_attribute("data-state", "network_off")
    expect(box).to_contain_text("Requested in index.mdq: network optional, hosts crates.io.")
    box.get_by_role("button", name="Open settings").click()
    p.check("input[name=network][value=on]")
    p.click("#mdqr-settings-form button[type=submit]")
    expect(p.locator("#mdqr-settings-note")).to_contain_text("Saved")
    p.click("#mdqr-settings-close")
    expect(box).to_have_attribute("data-state", "needs_approval")
    assert t.calls == []
    box.get_by_role("button", name="Allow for this document").click()
    expect(box).to_have_attribute("data-state", "approved")
    box.get_by_role("button", name="Refresh").click()
    table = p.locator("#mdqr-document table")
    expect(table).to_contain_text("0.30.1")
    expect(table).to_contain_text("1911.999007")
    expect(p.locator(".mdqr-sources")).to_contain_text("fetched here")
    refreshed = table.inner_text()
    assert len(t.gets) == 4

    offline = open_page(serve5(root, "index.mdq", user=UserPolicy(None), transport=NoNetwork()))
    expect(offline.page.locator("#mdqr-document table")).to_have_text(refreshed)
    expect(offline.page.locator(".mdqr-sources")).to_contain_text("came with the project")
    expect(offline.page.locator(".mdqr-permission")).to_have_attribute("data-state", "network_off")
    for watched in (w, offline):
        assert watched.errors == [] and watched.foreign == [] and watched.dialogs == []
    assert re.search(r"0\.30\.1", refreshed)

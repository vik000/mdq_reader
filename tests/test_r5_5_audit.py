"""R5.5: the audit log records every policy change and every use of the network, in the user's folder, without values,
URLs or response text; the Settings view shows it, and the Sources section tells a value fetched here from one that
came with the project."""
import json
import shutil
import stat

import pytest

from mdq_reader.host.audit import AuditLog
from mdq_reader.host.policy import Settings, UserPolicy
from r5_helpers import NOW, SAMPLES, FakeTransport, client, serve5  # noqa: F401

PRICE = "https://api.example.org/v1/accounts/12345/price?token=abc"


def project(tmp_path):
    root = tmp_path / "p"
    root.mkdir(exist_ok=True)
    (root / "d.mdq").write_text(
        "---\nvariables:\n  price:\n    type: number\n    source:\n      kind: http\n"
        f"      url: '{PRICE}'\n      format: json\n      select: /p\n---\nPrice {{{{price}}}}\n")
    return root


def test_log_file(tmp_path):
    log = AuditLog(tmp_path / "u")
    log.append("2026-01-01T00:00:00Z", "settings", network="on")
    log.append("2026-01-02T00:00:00Z", "approve", document="/d", hosts=["a.example"])
    f = tmp_path / "u" / "audit.jsonl"
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert [json.loads(x)["event"] for x in f.read_text().splitlines()] == ["settings", "approve"]
    with f.open("a") as h:
        h.write("{broken\n")
    assert [r["event"] for r in log.records()] == ["approve", "settings"]  # newest first; damaged line skipped
    mem = AuditLog(None)
    mem.append("t", "withdraw", document="/d")
    assert mem.records() == [{"at": "t", "event": "withdraw", "document": "/d"}]


def test_log_rotates(tmp_path, monkeypatch):
    from mdq_reader.host import audit
    monkeypatch.setattr(audit, "MAX_BYTES", 200)
    log = AuditLog(tmp_path)
    for i in range(10):
        log.append(f"t{i}", "settings", network="off")
    assert (tmp_path / "audit.1.jsonl").is_file() and (tmp_path / "audit.jsonl").stat().st_size < 400


def test_every_decision_and_fetch_is_logged_without_secrets(tmp_path):
    root = project(tmp_path)
    user = UserPolicy(tmp_path / "user")
    t = FakeTransport({PRICE: b'{"p": 42.5}'})
    c = client(root, "d.mdq", user, clock=lambda: NOW, transport=t)
    c.post("/api/refresh", json={"path": "d.mdq"})  # network off: refused
    c.put("/api/settings", json={"network": "on", "trusted_hosts": []})
    c.post("/api/permission", json={"path": "d.mdq", "allow": True})
    c.post("/api/refresh", json={"path": "d.mdq"})
    t.routes[PRICE] = b'{"p": "x"}'
    c.post("/api/refresh", json={"path": "d.mdq"})
    c.post("/api/permission", json={"path": "d.mdq", "allow": False})
    records = c.get("/api/audit").json()["records"]
    assert [r["event"] for r in records] == ["withdraw", "refresh", "refresh", "approve", "settings", "refused"]
    assert records[-1] == {"at": NOW, "event": "refused", "document": "d.mdq", "state": "network_off"}
    assert records[3] == {"at": NOW, "event": "approve", "document": "d.mdq", "hosts": ["api.example.org"]}
    ok, bad = records[2], records[1]
    assert ok["recorded"] is True and ok["snapshot"] == ".mdq-reader/snapshots/d.mdq.json"
    assert ok["policy"]["network"] == "allow" and ok["policy"]["hosts"] == ["api.example.org"]
    assert ok["values"][0]["origin"] == "https://api.example.org:443" and len(ok["values"][0]["key"]) == 64
    assert bad["recorded"] is False and bad["values"][0]["code"] == "MDQ_SOURCE_TYPE_ERROR"
    raw = (tmp_path / "user" / "audit.jsonl").read_text()
    for secret in ("12345", "token", "abc", "42.5", "/v1/"):
        assert secret not in raw  # no URL path or query, no value
    assert str(root.resolve()) in raw  # stored by real path, shown root-relative
    assert not any(p.name == "audit.jsonl" for p in root.rglob("*"))


def test_fetched_here_or_came_with_the_project(tmp_path):
    root = project(tmp_path)
    user = UserPolicy(tmp_path / "user")
    user.save(Settings("on"))
    t = FakeTransport({PRICE: b'{"p": 1}'})
    c = client(root, "d.mdq", user, clock=lambda: NOW, transport=t)
    c.post("/api/permission", json={"path": "d.mdq", "allow": True})
    c.post("/api/refresh", json={"path": "d.mdq"})
    assert c.post("/api/render", json={}).json()["sources"]["declared"][0]["fetched_here"] is True
    other = tmp_path / "other"
    shutil.copytree(root, other)  # the same project, recorded elsewhere
    d = client(other, "d.mdq", user).post("/api/render", json={}).json()["sources"]["declared"][0]
    assert d["status"] == "recorded" and d["fetched_here"] is False
    portfolio = client(SAMPLES / "04-portfolio", "portfolio.mdq").post("/api/render", json={}).json()
    assert portfolio["sources"]["declared"][0]["fetched_here"] is False


def test_audit_api(tmp_path):
    c = client(SAMPLES / "01-trip-budget", "trip.mdq")
    assert c.get("/api/audit").json() == {"records": [], "stored": False}
    assert c.get("/api/audit?limit=0").status_code == 422
    assert c.get("/api/audit", headers={"X-MDQ-Token": "x"}).status_code == 401


# --- the page ----------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_audit_in_the_settings_view(serve5, open_page, tmp_path):  # noqa: F811
    root = project(tmp_path)
    user = UserPolicy(tmp_path / "user")
    user.save(Settings("on"))
    t = FakeTransport({PRICE: b'{"p": 7}'})
    w = open_page(serve5(root, "d.mdq", user=user, clock=lambda: NOW, transport=t))
    p = w.page
    p.keyboard.press(",")
    expect(p.locator("#mdqr-audit")).to_contain_text("Nothing yet")
    p.keyboard.press("Escape")
    p.locator(".mdqr-permission").get_by_role("button", name="Allow for this document").click()
    p.locator(".mdqr-permission").get_by_role("button", name="Refresh").click()
    expect(p.locator(".mdqr-sources")).to_contain_text("7 · retrieved 2026-12-12T10:00:00Z · fetched here")
    p.keyboard.press(",")
    log = p.locator(".mdqr-audit-log")
    expect(log.locator("tr")).to_have_count(2)
    expect(log.locator("tr").nth(0)).to_contain_text("refresh")
    expect(log.locator("tr").nth(0)).to_contain_text("recorded in .mdq-reader/snapshots/d.mdq.json; price from "
                                                     "api.example.org: ok")
    expect(log.locator("tr").nth(1)).to_contain_text("approved for api.example.org")
    assert w.errors == [] and w.foreign == [] and w.dialogs == []

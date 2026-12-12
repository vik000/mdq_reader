"""R5.3: a document's network request is shown and approved per document. User settings are the only grants: a
document's `requirements` can only ask (or narrow); approvals live in the user's folder, keyed by the document's
real path."""
import json
import shutil

import pytest

from mdq_reader.host.data import SourceSpec
from mdq_reader.host.permission import decide, host_matches
from mdq_reader.host.policy import Grant, Settings, UserPolicy
from r5_helpers import NOW, SAMPLES, client, serve5  # noqa: F401

ON = Settings("on")


def src(name="price", host="api.example.org", kind="http"):
    return SourceSpec(name, "number", None, f"https://{host}/x", host, kind, None, "missing", None, None)


def project(tmp_path, front="", files=None):
    root = tmp_path / "p"
    root.mkdir(exist_ok=True)
    (root / "d.mdq").write_text(
        "---\nvariables:\n  price:\n    type: number\n    source:\n      kind: http\n"
        "      url: https://api.example.org/price\n      format: json\n      select: /p\n"
        "  rate:\n    type: number\n    source:\n      kind: http\n      url: https://data.example.net/r\n"
        f"      format: text\n{front}---\nPrice {{{{price}}}} at {{{{rate}}}}\n")
    for name, text in (files or {}).items():
        (root / name).write_text(text)
    return root


# --- rules -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("host,pattern,ok", [
    ("api.example.org", "api.example.org", True), ("API.Example.org", "api.example.org", True),
    ("api.example.org", "*.example.org", True), ("a.b.example.org", "*.example.org", True),
    ("example.org", "*.example.org", False), ("api.example.org", "example.org", False),
    ("evilexample.org", "*.example.org", False),
])
def test_host_matches(host, pattern, ok):
    assert host_matches(host, pattern) is ok


def test_states():
    s = (src(), src("rate", "data.example.net"))
    assert decide(s, "optional", None, (), Settings(), None).state == "network_off"
    p = decide(s, "optional", None, (), ON, None)
    assert p.state == "needs_approval" and p.missing == ("api.example.org", "data.example.net") and not p.may_refresh
    g = Grant("/d", ("api.example.org", "data.example.net"), NOW)
    assert decide(s, "optional", None, (), ON, g).may_refresh
    part = decide(s, "optional", None, (), ON, Grant("/d", ("api.example.org",), NOW))
    assert part.state == "needs_approval" and part.missing == ("data.example.net",) and "now also asks" in part.message
    trusted = Settings("on", ("*.example.org", "data.example.net"))
    t = decide(s, "optional", None, (), trusted, None)
    assert t.state == "approved" and t.trusted == ("api.example.org", "data.example.net")
    assert decide(s, "none", None, ("d.mdq",), ON, g).state == "document_off"
    n = decide(s, "required", ("api.example.org",), (), ON, g)
    assert n.state == "not_requested" and n.missing == ("data.example.net",)
    assert decide((src(kind="reader:x", host=None),), "optional", None, (), ON, g).state == "unsupported"


# --- the API -----------------------------------------------------------------------------------------------------


def test_no_permission_block_without_sources():
    assert client(SAMPLES / "01-trip-budget", "trip.mdq").post("/api/render", json={}).json()["permission"] is None


def test_default_deny_and_a_request_never_grants(tmp_path):
    root = project(tmp_path, "requirements:\n  network: required\n  hosts: [api.example.org, data.example.net]\n")
    a = client(root, "d.mdq", UserPolicy(tmp_path / "user")).post("/api/render", json={}).json()["permission"]
    assert a["state"] == "network_off" and a["network"] == "off" and a["effective"]["network"] == "deny"
    assert a["requested"] == {"network": "required", "hosts": ["api.example.org", "data.example.net"],
                              "files": [{"file": "d.mdq", "network": "required",
                                         "hosts": ["api.example.org", "data.example.net"],
                                         "security_network": "request"}]}


def test_approve_and_withdraw(tmp_path):
    root = project(tmp_path)
    user = UserPolicy(tmp_path / "user")
    c = client(root, "d.mdq", user, clock=lambda: NOW)
    assert c.post("/api/permission", json={"path": "d.mdq", "allow": True}).json()["changed"] is False  # network off
    c.put("/api/settings", json={"network": "on"})
    p = c.post("/api/render", json={}).json()["permission"]
    assert p["state"] == "needs_approval" and p["hosts"] == ["api.example.org", "data.example.net"]
    assert p["effective"]["network"] == "allow" and p["effective"]["hosts"] == []  # allowed nowhere yet
    a = c.post("/api/permission", json={"path": "d.mdq", "allow": True}).json()
    assert a["changed"] and a["permission"]["state"] == "approved"
    assert a["permission"]["grant"] == {"hosts": ["api.example.org", "data.example.net"], "granted_at": NOW}
    assert a["permission"]["effective"]["hosts"] == ["api.example.org", "data.example.net"]
    stored = json.loads((tmp_path / "user" / "grants.json").read_text())["grants"]
    assert stored == [{"document": str((root / "d.mdq").resolve()), "hosts": ["api.example.org", "data.example.net"],
                       "granted_at": NOW}]
    assert sorted(x.name for x in root.iterdir()) == ["d.mdq"]  # nothing written into the project
    listed = c.get("/api/settings").json()["grants"]
    assert listed == [{"document": "d.mdq", "key": str((root / "d.mdq").resolve()),
                       "hosts": ["api.example.org", "data.example.net"], "granted_at": NOW}]
    w = c.post("/api/permission", json={"path": "d.mdq", "allow": False}).json()
    assert w["permission"]["state"] == "needs_approval" and w["permission"]["grant"] is None
    c.post("/api/permission", json={"path": "d.mdq", "allow": True})
    r = c.post("/api/revoke", json={"document": listed[0]["key"]}).json()
    assert r["changed"] is True and r["settings"]["grants"] == []


def test_a_new_host_needs_a_new_approval(tmp_path):
    root = project(tmp_path)
    user = UserPolicy(tmp_path / "user")
    user.save(ON)
    user.approve(str((root / "d.mdq").resolve()), ("api.example.org",), NOW)
    p = client(root, "d.mdq", user).post("/api/render", json={}).json()["permission"]
    assert p["state"] == "needs_approval" and p["missing"] == ["data.example.net"]


def test_an_approval_is_for_one_copy_of_a_document(tmp_path):
    root = project(tmp_path)
    user = UserPolicy(tmp_path / "user")
    user.save(ON)
    client(root, "d.mdq", user).post("/api/permission", json={"path": "d.mdq", "allow": True})
    copy = tmp_path / "copy"
    shutil.copytree(root, copy)
    assert client(copy, "d.mdq", user).post("/api/render", json={}).json()["permission"]["state"] == "needs_approval"


def test_document_switching_the_network_off(tmp_path):
    root = project(tmp_path, files={".mdq.yaml": "security:\n  network: none\n"})
    user = UserPolicy(tmp_path / "user")
    user.save(ON)
    c = client(root, "d.mdq", user)
    p = c.post("/api/render", json={}).json()["permission"]
    assert p["state"] == "document_off" and ".mdq.yaml" in p["message"]
    assert c.post("/api/permission", json={"path": "d.mdq", "allow": True}).json()["changed"] is False


def test_document_host_list_narrows(tmp_path):
    root = project(tmp_path, "requirements:\n  hosts: [api.example.org]\n")
    user = UserPolicy(tmp_path / "user")
    user.save(Settings("on", ("api.example.org", "data.example.net")))
    p = client(root, "d.mdq", user).post("/api/render", json={}).json()["permission"]
    assert p["state"] == "not_requested" and p["missing"] == ["data.example.net"]


def test_trusted_hosts_need_no_approval(tmp_path):
    root = project(tmp_path)
    user = UserPolicy(tmp_path / "user")
    user.save(Settings("on", ("*.example.org", "data.example.net")))
    p = client(root, "d.mdq", user).post("/api/render", json={}).json()["permission"]
    assert p["state"] == "approved" and p["grant"] is None


def test_invalid_request_in_the_document(tmp_path):
    root = project(tmp_path, "requirements:\n  network: sometimes\n")
    p = client(root, "d.mdq").post("/api/render", json={}).json()["permission"]
    assert p["state"] == "invalid" and "requirements.network" in p["message"]


@pytest.mark.security
def test_the_page_cannot_choose_hosts_or_documents(tmp_path):
    root = project(tmp_path)
    c = client(root, "d.mdq", UserPolicy(tmp_path / "user"))
    c.put("/api/settings", json={"network": "on"})
    assert c.post("/api/permission", json={"path": "d.mdq", "allow": True, "hosts": ["evil.example"]}).status_code == 422
    assert c.post("/api/permission", json={"path": "../x.mdq", "allow": True}).status_code == 404
    assert c.post("/api/permission", json={"path": "nope.mdq", "allow": True}).status_code == 404
    assert c.post("/api/permission", json={"path": "d.mdq", "allow": "yes"}).status_code == 422
    assert c.post("/api/permission", json={"path": "d.mdq", "allow": True},
                  headers={"X-MDQ-Token": "bad"}).status_code == 401


# --- the page ----------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_permission_prompt(serve5, open_page, tmp_path):  # noqa: F811
    root = project(tmp_path)
    user = UserPolicy(tmp_path / "user")
    w = open_page(serve5(root, "d.mdq", user=user, clock=lambda: NOW))
    p = w.page
    box = p.locator(".mdqr-permission")
    expect(box).to_have_attribute("data-state", "network_off")
    expect(p.locator(".mdqr-needs-refresh")).to_contain_text("price and rate are not recorded yet")
    box.get_by_role("button", name="Open settings").click()
    expect(p.locator("#mdqr-settings")).to_be_visible()
    p.check("input[name=network][value=on]")
    p.click("#mdqr-settings-form button[type=submit]")
    expect(p.locator("#mdqr-settings-note")).to_contain_text("Saved")
    expect(p.locator("#mdqr-grants")).to_contain_text("None")
    p.click("#mdqr-settings-close")
    expect(box).to_have_attribute("data-state", "needs_approval")
    expect(box).to_contain_text("This document asks to fetch values from api.example.org, data.example.net")
    box.get_by_role("button", name="Allow for this document").click()
    expect(box).to_have_attribute("data-state", "approved")
    expect(box).to_contain_text(f"You approved it {NOW} for api.example.org, data.example.net")
    p.keyboard.press(",")
    expect(p.locator("#mdqr-grants")).to_contain_text("d.mdq")
    p.locator("#mdqr-grants").get_by_role("button", name="Withdraw").click()
    expect(p.locator("#mdqr-grants")).to_contain_text("None")
    p.keyboard.press("Escape")
    expect(box).to_have_attribute("data-state", "needs_approval")
    assert w.errors == [] and w.foreign == [] and w.dialogs == []

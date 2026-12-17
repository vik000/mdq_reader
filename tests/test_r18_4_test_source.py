"""R18.4 Test a source. Test fetches ONE sourced value now, through mdq's resolver and the R5 policy, to show it
beside the source: the value, its type and unit, when it was fetched, "not recorded". Nothing is recorded (no
snapshot; the document is unchanged) and the fetch is in the audit log. It needs the network on and the document
approved for its hosts (or the hosts trusted); otherwise it is refused with nothing fetched. Unsaved edits count: a
source just added can be tested once its host is allowed."""
from __future__ import annotations

import pytest

from mdq_reader.host.policy import Settings, UserPolicy
from r5_helpers import NOW, FakeTransport, client, serve5  # noqa: F401

PRICE = "https://api.example.org/price"
DOC = f"""---
variables:
  price:
    type: number
    unit: USD
    source:
      kind: http
      url: {PRICE}
      format: json
      select: /p
---
Price {{{{price}}}}.
"""
OK = {PRICE: b'{"p": 187.25}'}


def setup(tmp_path, transport, *, network="on", approve=True):
    root = tmp_path / "p"
    root.mkdir()
    (root / "d.md").write_text(DOC)
    user = UserPolicy(tmp_path / "user")
    user.save(Settings(network))
    if approve:
        user.approve(str((root / "d.md").resolve()), ("api.example.org",), NOW)
    return root, user, client(root, "d.md", user, clock=lambda: NOW, transport=transport)


def test(c, name="price", text=None):
    body = {"path": "d.md", "name": name}
    if text is not None:
        body["text"] = text
    r = c.post("/api/sources/test", json=body)
    assert r.status_code == 200, r.text
    return r.json()


test.__test__ = False  # a helper, not a test


def test_a_test_shows_the_value_and_records_nothing(tmp_path):
    t = FakeTransport(OK)
    root, _, c = setup(tmp_path, t)
    a = test(c)
    assert a["ok"] is True and a["refused"] is False and a["value"] == "187.25" and a["unit"] == "USD"
    assert a["type"] == "number" and a["retrieved_at"] == NOW and a["host"] == "api.example.org"
    assert [g["url"] for g in t.gets] == [PRICE]
    assert not (root / ".mdq-reader" / "snapshots").exists() and (root / "d.md").read_text() == DOC
    records = c.get("/api/audit").json()["records"]
    assert records[-1]["event"] == "test" and records[-1]["name"] == "price" and records[-1]["ok"] is True
    assert "187.25" not in str(records)  # values never go in the audit log
    # opening the document still waits for a Refresh: a test is not a recording
    assert c.post("/api/render", json={}).json()["needs_refresh"] == ["price"]


@pytest.mark.parametrize(("network", "approve"), [("off", True), ("on", False)])
def test_refused_without_the_network_or_approval(tmp_path, network, approve):
    t = FakeTransport(OK)
    _, _, c = setup(tmp_path, t, network=network, approve=approve)
    a = test(c)
    assert a["ok"] is False and a["refused"] is True and a["diagnostic"]["code"] == "MDQ_READER_NOT_APPROVED"
    assert t.calls == []
    assert c.get("/api/audit").json()["records"][-1]["event"] == "test-refused"


def test_a_failed_fetch_is_shown(tmp_path):
    t = FakeTransport({PRICE: b'{"q": 1}'})
    _, _, c = setup(tmp_path, t)
    a = test(c)
    assert a["ok"] is False and a["refused"] is False and a["diagnostic"]["code"].startswith("MDQ_")
    assert c.get("/api/audit").json()["records"][-1]["ok"] is False


def test_unsaved_text_counts(tmp_path):
    t = FakeTransport({**OK, "https://api.example.org/stock": b"12\n", "https://other.example.com/x": b"1\n"})
    _, _, c = setup(tmp_path, t)
    added = DOC.replace("---\nPrice", "  stock:\n    type: number\n    source:\n      kind: http\n"
                        "      url: https://api.example.org/stock\n      format: text\n---\nPrice")
    assert test(c, "stock", added)["value"] == "12"  # an approved host: no save needed
    new_host = added.replace("api.example.org/stock", "other.example.com/x")
    a = test(c, "stock", new_host)
    assert a["refused"] is True  # a new host needs a new approval
    assert test(c, "stock")["diagnostic"]["code"] == "MDQ_READER_NOT_DECLARED"  # not in the saved file
    assert [g["url"] for g in t.gets] == ["https://api.example.org/stock"]


@pytest.mark.browser
def test_the_test_button(serve5, open_page, tmp_path):  # noqa: F811
    from playwright.sync_api import expect
    root = tmp_path / "p"
    root.mkdir()
    (root / "d.md").write_text(DOC)
    user = UserPolicy(tmp_path / "user")
    user.save(Settings("on"))
    t = FakeTransport(OK)
    w = open_page(serve5(root, "d.md", user=user, clock=lambda: NOW, transport=t))
    p = w.page
    expect(p.locator(".mdqr-needs-refresh")).to_be_visible()
    p.keyboard.press("i")
    row = p.locator("#mdqr-properties li[data-name=price]")
    row.get_by_role("button", name="Test").click()
    expect(row.locator(".source-test")).to_contain_text("Test refused")
    assert t.calls == []
    user.approve(str((root / "d.md").resolve()), ("api.example.org",), NOW)
    row.get_by_role("button", name="Test").click()
    expect(row.locator(".source-test")).to_have_text(f"Test: 187.25 USD (number) · {NOW} · not recorded")
    assert [g["url"] for g in t.gets] == [PRICE]
    assert not (root / ".mdq-reader" / "snapshots").exists()
    expect(p.locator(".mdqr-needs-refresh")).to_be_visible()  # still waits for a Refresh
    assert w.errors == []

"""R18.3 Sources. The Properties tab lists the document's sourced variables (its own and those of metadata files it
reads, which are edited there) with where each value comes from. Unlocked, "Add source…" and Edit open a small form
(name, type, unit, URL, format, select) whose changes are keys set, removed or renamed by mdq, put in the editor as
one change. Remove asks first when the document uses the variable (`POST /api/sources/use`: mdq compiles the text
without it), or when mdq cannot tell. Nothing here fetches anything."""
from __future__ import annotations

import pytest

from r5_helpers import client  # noqa: F401

DOC = """---
title: Prices
sources:
  shop:
    kind: http
    url: https://shop.example.org/{item}
    format: json
    select: /price
variables:
  price:
    type: number
    unit: USD
    source:
      kind: http
      url: https://api.example.org/price
      format: json
      select: /p
  spare:
    type: string
    source:
      kind: http
      url: https://api.example.org/spare
      format: text
  apple:
    type: number
    source: shop
    arguments: {item: apple}
---
# Prices

Price {{price}} and {{apple}}.
"""


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    (root / "d.md").write_text(DOC)
    (root / ".mdq.yaml").write_text("variables:\n  rate:\n    type: number\n    source:\n      kind: http\n"
                                    "      url: https://data.example.net/r\n      format: text\n")
    return root


def use(c, name, text=DOC):
    r = c.post("/api/sources/use", json={"path": "d.md", "name": name, "text": text})
    assert r.status_code == 200, r.text
    return r.json()


def test_sources_are_listed_with_where_they_come_from(project):
    c = client(project, "d.md")
    a = c.post("/api/metadata", json={"path": "d.md"}).json()
    by = {s["name"]: s for s in a["sources"]}
    assert set(by) == {"price", "spare", "apple", "rate"}
    assert by["price"]["here"] and by["price"]["host"] == "api.example.org" and by["price"]["unit"] == "USD"
    assert by["price"]["format"] == "json" and by["price"]["select"] == "/p" and by["price"]["named"] is None
    assert by["apple"]["named"] == "shop" and by["apple"]["resolved_url"] == "https://shop.example.org/apple"
    assert by["rate"]["here"] is False  # declared in .mdq.yaml: edited there


def test_is_a_source_used(project):
    c = client(project, "d.md")
    assert use(c, "price")["used"] is True
    assert use(c, "apple")["used"] is True
    assert use(c, "spare") == {"path": "d.md", "name": "spare", "used": False, "message": None}
    broken = DOC.replace("Price {{price}}", "Price {{nowhere}}")
    assert use(c, "spare", broken)["used"] is None  # the document fails anyway: mdq cannot tell
    assert c.post("/api/sources/use", json={"path": "x.md", "name": "a", "text": ""}).status_code == 404
    assert c.post("/api/sources/use", json={"path": "d.md", "name": "a"}).status_code == 422  # the text is needed


def test_nothing_is_fetched_or_written(project):
    from r5_helpers import NoNetwork
    net = NoNetwork()
    c = client(project, "d.md", transport=net)
    use(c, "price")
    c.post("/api/metadata", json={"path": "d.md", "text": DOC, "op": "remove", "key": ["variables", "spare"]})
    assert net.calls == [] and (project / "d.md").read_text() == DOC
    assert not (project / ".mdq-reader" / "snapshots").exists()


def open_tab(p):
    from playwright.sync_api import expect
    expect(p.locator(".mdqr-needs-refresh")).to_be_visible()  # nothing recorded yet: the page waits for a Refresh
    p.keyboard.press("i")
    panel = p.locator("#mdqr-properties")
    expect(panel.get_by_role("list", name="Sources").locator("li")).to_have_count(4)
    p.locator("#mdqr-lock").click()
    expect(panel.get_by_role("button", name="Add source…")).to_be_visible()
    return panel


def save(p, root, version=1):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text(f"Saved as Version {version}")
    return (root / "d.md").read_text()


@pytest.mark.browser
def test_add_and_edit_a_source(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "d.md"))
    p = w.page
    panel = open_tab(p)
    rows = panel.get_by_role("list", name="Sources")
    expect(rows.locator("li[data-name=rate]")).to_contain_text("Declared in another metadata file")
    expect(rows.locator("li[data-name=rate]").get_by_role("button", name="Edit")).to_have_count(0)
    expect(rows.locator("li[data-name=apple]")).to_contain_text("Uses the named source shop")
    panel.get_by_role("button", name="Add source…").click()
    form = panel.get_by_role("form", name="New source")
    form.locator("input[name=name]").fill("price")
    form.get_by_role("button", name="Add source").click()
    expect(form.locator(".prop-form-problem")).not_to_be_empty()  # a name in use, and no URL
    form.locator("input[name=name]").fill("stock")
    form.locator("input[name=url]").fill("https://api.example.org/stock")
    form.locator("select[name=format]").select_option("text")
    form.get_by_role("button", name="Add source").click()
    expect(rows.locator("li")).to_have_count(5)
    expect(rows.locator("li[data-name=stock]")).to_contain_text("text from api.example.org")
    text = save(p, project)
    assert ("  stock:\n    type: number\n    source:\n      kind: http\n      url: https://api.example.org/stock\n"
            "      format: text\n") in text
    assert text.replace(text[text.index("  stock:"):text.index("---\n# Prices")], "") == DOC
    # edit: a new name and unit is one change (one undo step)
    rows.locator("li[data-name=price]").get_by_role("button", name="Edit").click()
    form = panel.get_by_role("form", name="Edit source price")
    form.locator("input[name=name]").fill("cost")
    form.locator("input[name=unit]").fill("EUR")
    form.get_by_role("button", name="Save source").click()
    expect(rows.locator("li[data-name=cost]")).to_contain_text("EUR")
    text = save(p, project, 2)
    assert "  cost:\n    type: number\n    unit: EUR\n    source:\n" in text and "  price:" not in text
    p.locator("#mdqr-blocks").focus()
    p.keyboard.press("ControlOrMeta+z")
    expect(rows.locator("li[data-name=price]")).to_be_visible()
    assert "  price:\n    type: number\n    unit: USD\n" in save(p, project, 3)
    assert w.errors == []


@pytest.mark.browser
def test_remove_asks_when_the_variable_is_used(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "d.md"))
    p = w.page
    panel = open_tab(p)
    rows = panel.get_by_role("list", name="Sources")
    rows.locator("li[data-name=spare]").get_by_role("button", name="Remove").click()  # unused: removed at once
    expect(rows.locator("li")).to_have_count(3)
    price = rows.locator("li[data-name=price]")
    price.get_by_role("button", name="Remove").click()
    expect(price.locator(".prop-confirm")).to_contain_text("price is used by the document")
    price.get_by_role("button", name="Keep it").click()
    expect(price.locator(".prop-confirm")).to_have_count(0)
    price.get_by_role("button", name="Remove").click()
    price.get_by_role("button", name="Remove anyway").click()
    expect(rows.locator("li")).to_have_count(2)
    text = save(p, project)
    assert "spare" not in text and "  price:" not in text and "  apple:" in text
    assert w.errors == []

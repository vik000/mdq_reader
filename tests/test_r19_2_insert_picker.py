"""R19.2 Insert picker. Typing "{{" in a block's text box opens a picker of the document's variables, its properties
(`document.title`) and its calc results (`calc.total`), each with its value as mdq computed it in the last render;
typing filters it. A pick writes `{{name}}` (eating a "}}" already there). "New variable x…" inserts `{{x}}` and opens
"Add variable" in the Properties tab with the name filled in. Lists and mappings are not offered (they cannot be put in
text). An escaped `\\{{` opens nothing."""
from __future__ import annotations

import pytest

DOC = """---
title: Quote
variables:
  panels: 18
  power: 0.43 kW
  rooms: [1, 2]
---
# {{document.title}}

Some text.

```calc
peak = power * panels
```
"""


def blocks(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/blocks.js').then((m) => m[n](...a))", [name, list(args)])


@pytest.mark.browser
def test_items(serve, open_page, tmp_path):
    (tmp_path / "d.md").write_text("# D\n")
    p = open_page(serve(tmp_path, "d.md")).page
    data = {
        "variables": [{"name": "panels", "kind": "number", "text": "18"},
                      {"name": "rooms", "kind": "list", "text": "2 items"},
                      {"name": "rooms[0]", "kind": "number", "text": "1"},
                      {"name": "site.name", "kind": "string", "text": "Barn"},
                      {"name": "note", "kind": "string", "text": ""}],
        "document": [{"name": "title", "kind": "string", "text": "Quote"}],
        "calc": [{"results": [{"name": "peak", "display": "7.74 kW"}]}],
    }
    assert [i["label"] for i in blocks(p, "variableItems", data, "")] == [
        "panels · 18", "site.name · Barn", "note · (empty)", "document.title · Quote", "calc.peak · 7.74 kW"]
    assert [i["name"] for i in blocks(p, "variableItems", data, "PEA")] == ["calc.peak", "PEA"]
    assert blocks(p, "variableItems", data, "fee") == [{"label": "New variable fee…", "name": "fee", "create": True}]
    assert [i["name"] for i in blocks(p, "variableItems", data, "panels")] == ["panels"]  # no "New" for a known name
    assert blocks(p, "variableItems", data, "site.x") == []  # not a plain name: nothing to create
    assert blocks(p, "variableItems", None, "x") == [{"label": "New variable x…", "name": "x", "create": True}]
    assert blocks(p, "variableItems", None, "calc") == []


def unlock(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1")).to_have_text("Quote")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


def save(p, path, version=1):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text(f"Saved as Version {version}")
    return path.read_text()


def type_at_end(surface, text):
    surface.locator(".kind-paragraph", has_text="Some text.").dblclick()
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(t.value.length, t.value.length)")
    box.type(text)
    return box


@pytest.mark.browser
def test_pick_a_variable_and_a_calc_result(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    doc = tmp_path / "d.md"
    doc.write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    surface = unlock(p)
    box = type_at_end(surface, " {{")
    picker = surface.get_by_role("listbox", name="Insert a variable")
    expect(picker.get_by_role("option")).to_have_count(4)  # panels, power, document.title, calc.peak (no rooms)
    box.type("pan")
    expect(picker.get_by_role("option")).to_have_text(["panels · 18", "New variable pan…"])
    box.press("Enter")
    expect(box).to_have_value("Some text. {{panels}}")
    box.type(" and {{calc.p")
    expect(picker.get_by_role("option")).to_have_count(1)  # not a plain name: nothing new to offer
    picker.get_by_role("option").click()
    expect(box).to_have_value("Some text. {{panels}} and {{calc.peak}}")
    box.press("Escape")
    text = save(p, doc)
    assert "Some text. {{panels}} and {{calc.peak}}\n" in text
    import mdq
    assert "Some text. 18 and 7.74 kW" in mdq.compile("d.md", mdq.MemoryFS({"d.md": text})).markdown
    assert w.errors == []


@pytest.mark.browser
def test_closing_braces_already_typed_are_kept_once(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    doc = tmp_path / "d.md"
    doc.write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    surface = unlock(p)
    box = type_at_end(surface, " {{}}")
    box.evaluate("(t) => { t.setSelectionRange(t.value.length - 2, t.value.length - 2); "
                 "t.dispatchEvent(new Event('input', {bubbles: true})); }")
    box.type("pow")
    surface.get_by_role("listbox", name="Insert a variable").get_by_role("option").first.click()
    expect(box).to_have_value("Some text. {{power}}")
    box.type(" \\{{")
    expect(surface.get_by_role("listbox", name="Insert a variable")).to_have_count(0)
    assert w.errors == []


@pytest.mark.browser
def test_new_variable_opens_add_variable(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    doc = tmp_path / "d.md"
    doc.write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    surface = unlock(p)
    box = type_at_end(surface, " {{fee")
    surface.get_by_role("option", name="New variable fee…").click()
    expect(box).to_have_value("Some text. {{fee}}")
    form = p.locator("#mdqr-properties").get_by_role("form", name="New variable")
    expect(form.locator("input[name=name]")).to_have_value("fee")
    expect(form.locator("input[name=value]")).to_be_focused()
    form.locator("input[name=value]").fill("120")
    form.locator("input[name=unit]").fill("EUR")
    form.get_by_role("button", name="Add variable").click()
    expect(p.locator("#mdqr-properties li[data-name=fee]")).to_be_visible()
    text = save(p, doc)
    assert "  fee: 120 EUR\n" in text and "Some text. {{fee}}\n" in text
    assert w.errors == []

"""R19.4 Calc editor. A ```calc block opens in the side editor (R17.1) as a Calculation: its source on the left and,
on the right, each line with its result as mdq computes the whole document with the text being typed (units and
money kept, as `{{calc.x}}` shows them), or the error on the line mdq names. Nothing is written while typing; Done
writes the block as one change; a block with an error can still be written (mdq reports it). /calc makes a new one.
The results shown are mdq's own (the render's calc data), never computed by the page."""
from __future__ import annotations

import mdq
import pytest

DOC = """---
title: Quote
variables:
  panels: 18
  power: 0.43 kW
  price: 310 EUR
---
# Quote

```calc
# the system
peak = power * panels

cost = price * panels
```

Peak {{calc.peak}}, cost {{calc.cost}}.
"""


def side(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/side.js').then((m) => m[n](...a))", [name, list(args)])


@pytest.mark.browser
def test_rows(serve, open_page, tmp_path):
    (tmp_path / "d.md").write_text("# D\n")
    p = open_page(serve(tmp_path, "d.md")).page
    assert side(p, "sideKind", ["```calc", "a = 1", "```"])["kind"] == "calc"
    assert side(p, "sideKind", ["```Calc", "a = 1", "```"])["kind"] == "calc"
    got = {"results": [{"line": 2, "name": "a", "display": "1"}], "error": {"line": 3, "message": "unknown name `q`"}}
    assert side(p, "calcRows", "# c\na = 1\nb = q", got) == [
        {"line": 1, "text": "# c", "result": None, "name": None, "error": None},
        {"line": 2, "text": "a = 1", "result": "1", "name": "a", "error": None},
        {"line": 3, "text": "b = q", "result": None, "name": None, "error": "unknown name `q`"},
    ]
    assert side(p, "calcRows", "a = 1", None)[0]["result"] is None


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


def evaluate(text):
    return {r.name: r.display for b in mdq.evaluate("d.md", mdq.MemoryFS({"d.md": text})).calc for r in b.results}


@pytest.mark.browser
def test_each_line_shows_mdqs_result_while_typing(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    doc = tmp_path / "d.md"
    doc.write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-code_fence").first.dblclick()
    panel = p.get_by_role("dialog", name="Side editor")
    expect(panel.locator(".side-title")).to_have_text("Calculation")
    rows = panel.get_by_role("table", name="Results").locator("tr")
    want = evaluate(DOC)
    expect(rows).to_have_count(4)
    expect(rows.nth(0).locator(".side-calc-out")).to_have_text("")  # a comment
    expect(rows.nth(1).locator(".side-calc-out")).to_have_text(f"= {want['peak']}")
    expect(rows.nth(2).locator(".side-calc-out")).to_have_text("")  # a blank line
    expect(rows.nth(3).locator(".side-calc-out")).to_have_text(f"= {want['cost']}")
    source = panel.get_by_role("textbox", name="Source")
    source.fill("# the system\npeak = power * panels\n\ncost = price * panels\nyearly = peak * 4.2 h * 365 to kWh")
    edited = DOC.replace("cost = price * panels\n", "cost = price * panels\nyearly = peak * 4.2 h * 365 to kWh\n")
    expect(rows).to_have_count(5)
    expect(rows.nth(4).locator(".side-calc-out")).to_have_text(f"= {evaluate(edited)['yearly']}")
    expect(p.locator("#mdqr-unsaved")).to_be_hidden()  # nothing written while typing
    source.press("ControlOrMeta+Enter")
    expect(panel).to_be_hidden()
    assert save(p, doc) == edited
    assert w.errors == []


@pytest.mark.browser
def test_an_error_sits_on_its_line_and_can_still_be_written(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    doc = tmp_path / "d.md"
    doc.write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-code_fence").first.dblclick()
    panel = p.get_by_role("dialog", name="Side editor")
    source = panel.get_by_role("textbox", name="Source")
    source.fill("peak = power * panels\ncost = price * pannels")
    bad = panel.locator("tr.bad")
    expect(bad).to_have_count(1)
    expect(bad).to_have_attribute("data-line", "2")
    expect(bad.locator(".side-calc-out")).to_contain_text("pannels")
    expect(panel.locator("tr[data-line='1'] .side-calc-out")).to_have_text("")  # mdq stops at the first error
    panel.get_by_role("button", name="Done").click()
    expect(panel).to_be_hidden()
    assert "cost = price * pannels\n" in save(p, doc)
    assert w.errors == []


@pytest.mark.browser
def test_slash_calc_makes_a_new_block_with_results(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    doc = tmp_path / "d.md"
    doc.write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    surface = unlock(p)
    block = surface.locator(".kind-paragraph", has_text="Peak")
    block.click()
    block.get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Text").click()
    surface.locator("textarea.block-input").type("/calc")
    surface.get_by_role("option", name="Calculation").click()
    panel = p.get_by_role("dialog", name="Side editor")
    expect(panel.locator(".side-title")).to_have_text("Calculation")
    panel.get_by_role("textbox", name="Source").fill("half = calc_total / 2\nboth = panels * 2")
    expect(panel.locator("tr[data-line='1']")).to_have_class("bad")
    panel.get_by_role("textbox", name="Source").fill("both = panels * 2")
    expect(panel.locator("tr[data-line='1'] .side-calc-out")).to_have_text("= 36")
    panel.get_by_role("button", name="Done").click()
    text = save(p, doc)
    assert text.endswith("Peak {{calc.peak}}, cost {{calc.cost}}.\n\n```calc\nboth = panels * 2\n```\n")
    assert w.errors == []

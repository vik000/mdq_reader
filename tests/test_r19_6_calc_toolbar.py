"""R19.6 Calc toolbar. The calc editor has "Add line" (a new last line, cursor on it), "Show in page" (the page's
calc switch, R4.5: shows calc blocks' source and results in the document; writes nothing), and "Uses:" with the
document variables the block reads, listed by mdq (`calc` uses of `mdq.variable_uses`, not names the block assigns);
a click shows the variable in the Properties tab."""
from __future__ import annotations

import re

import pytest

DOC = """---
variables:
  panels: 18
  power: 0.43 kW
  price: 310 EUR
---
# Toolbar

```calc
peak = power * panels
double = peak * 2
```

Peak {{calc.peak}}.
"""


def unlock(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1")).to_have_text("Toolbar")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


def open_calc(p):
    from playwright.sync_api import expect
    surface = unlock(p)
    surface.locator(".kind-code_fence").first.dblclick()
    panel = p.get_by_role("dialog", name="Side editor")
    expect(panel.locator(".side-title")).to_have_text("Calculation")
    return panel


@pytest.mark.browser
def test_add_line(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    (tmp_path / "d.md").write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    panel = open_calc(p)
    source = panel.get_by_role("textbox", name="Source")
    source.evaluate("(t) => t.setSelectionRange(0, 0)")
    panel.get_by_role("button", name="Add a line at the end").click()
    p.keyboard.type("total = double + peak")
    expect(source).to_have_value("peak = power * panels\ndouble = peak * 2\ntotal = double + peak")
    expect(panel.locator("tr[data-line='3'] .side-calc-out")).to_have_text("= 23.22 kW")
    assert w.errors == []


@pytest.mark.browser
def test_uses_lists_the_variables_read_and_shows_one(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    (tmp_path / "d.md").write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    panel = open_calc(p)
    uses = panel.locator(".side-calc-uses")
    expect(uses.get_by_role("button")).to_have_text(["power", "panels"])  # not peak: the block assigns it
    panel.get_by_role("textbox", name="Source").fill("peak = power * panels\nbill = price * 2")
    expect(uses.get_by_role("button")).to_have_text(["power", "panels", "price"])
    uses.get_by_role("button", name="price").click()
    row = p.locator("#mdqr-properties li[data-name=price]")
    expect(row).to_have_class("prop-source prop-variable prop-revealed")
    expect(row).to_be_in_viewport()
    expect(panel).to_be_visible()
    assert w.errors == []


@pytest.mark.browser
def test_show_in_page_writes_nothing(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    doc = tmp_path / "d.md"
    doc.write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    panel = open_calc(p)
    show = panel.get_by_role("button", name="Show calc blocks' source and results in the page (writes nothing)")
    expect(show).to_have_attribute("aria-pressed", "false")
    show.click()
    expect(show).to_have_attribute("aria-pressed", "true")
    expect(p.locator("#mdqr-calc")).to_have_attribute("aria-pressed", "true")
    show.click()
    expect(show).to_have_attribute("aria-pressed", "false")
    expect(p.locator("#mdqr-edit")).not_to_have_class(re.compile(r"\bdirty\b"))  # nothing unsaved
    panel.get_by_role("button", name="Cancel").click()
    assert doc.read_text() == DOC
    assert w.errors == []

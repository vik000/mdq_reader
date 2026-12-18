"""R19.5 Units. In the calc editor, letters typed where the calc language reads a unit (right after a number, or after
`to`) bring up unit suggestions from mdq's catalogue (`GET /api/units`, R19.1): symbol, name and category. Tab or
Enter takes the highlighted one, the arrows move, Esc closes them (the editor stays open). Only catalogue units are
offered. The Variables panel's unit fields offer the same catalogue (R19.1)."""
from __future__ import annotations

import mdq
import pytest

DOC = """---
variables:
  panels: 18
---
# Units

```calc
peak = 0.43 kW * panels
```
"""


def side(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/side.js').then((m) => m[n](...a))", [name, list(args)])


CAT = [{"symbol": u.symbol, "name": u.name, "category": u.category} for u in mdq.unit_catalogue().units]


@pytest.mark.browser
def test_where_units_are_suggested(serve, open_page, tmp_path):
    (tmp_path / "d.md").write_text("# D\n")
    p = open_page(serve(tmp_path, "d.md")).page
    assert side(p, "unitPrefix", "a = 12 k") == "k"
    assert side(p, "unitPrefix", "a = 12.5 km/") == "km/"
    assert side(p, "unitPrefix", "a = b to kW") == "kW"
    assert side(p, "unitPrefix", "x = 1\na = 3 d") == "d"
    assert side(p, "unitPrefix", "a = price") is None  # a name, not a unit
    assert side(p, "unitPrefix", "a = x2 k") is None  # x2 is a name, not a number
    assert side(p, "unitPrefix", "a = 3") is None
    assert side(p, "unitPrefix", "# 12 k") is None  # a comment
    assert side(p, "unitPrefix", "a = photo k") is None  # "to" only as a word


@pytest.mark.browser
def test_matches_come_from_the_catalogue(serve, open_page, tmp_path):
    (tmp_path / "d.md").write_text("# D\n")
    p = open_page(serve(tmp_path, "d.md")).page
    symbols = {u["symbol"] for u in CAT}
    for prefix in ["k", "m", "deg", "K", "w", "gal", "hour", "met"]:
        got = side(p, "unitMatches", CAT, prefix)
        assert got and len(got) <= 8 and all(u["symbol"] in symbols for u in got), prefix
    assert next(u["symbol"] for u in side(p, "unitMatches", CAT, "kW")) == "kW"
    assert side(p, "unitMatches", CAT, "kWh") == []  # complete, nothing longer
    assert side(p, "unitMatches", CAT, "zzz") == []
    assert "km" in [u["symbol"] for u in side(p, "unitMatches", CAT, "kilomet")]  # by name


def unlock(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1")).to_have_text("Units")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


@pytest.mark.browser
def test_type_a_unit_in_the_calc_editor(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    doc = tmp_path / "d.md"
    doc.write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-code_fence").first.dblclick()
    panel = p.get_by_role("dialog", name="Side editor")
    source = panel.get_by_role("textbox", name="Source")
    source.evaluate("(t) => t.setSelectionRange(t.value.length, t.value.length)")
    source.type("\nyearly = peak * 1500 h to kW")
    units = panel.get_by_role("listbox", name="Units")
    expect(units.get_by_role("option").first).to_have_attribute("data-symbol", "kW")
    source.press("ArrowDown")
    expect(units.get_by_role("option").nth(1)).to_have_attribute("aria-selected", "true")
    chosen = units.get_by_role("option").nth(1).get_attribute("data-symbol")
    source.press("Tab")
    expect(units).to_be_hidden()
    expect(source).to_have_value(f"peak = 0.43 kW * panels\nyearly = peak * 1500 h to {chosen}")
    source.press("Backspace")
    expect(units).to_be_visible()
    source.press("Escape")  # closes the suggestions only
    expect(units).to_be_hidden()
    expect(panel).to_be_visible()
    source.fill("peak = 0.43 kW * panels\nyearly = peak * 1500 h to kWh")
    expect(panel.locator("tr[data-line='2'] .side-calc-out")).to_have_text("= 11610 kWh")
    assert w.errors == []

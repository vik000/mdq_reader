"""R19.1 Variables panel. The Properties tab's Variables section lists every variable the front matter declares with
what mdq makes of it: a value written here (a number, a quantity or money like `0.43 kW`, text, true or false) is
changed in place; a typed input (asked for under Data) has its type and unit; a data file shows where it comes from.
Variables from other metadata files are listed apart, read-only. Each change is ONE key set by mdq (one undo step);
a decimal typed as text is written as a YAML number, never as a float or as quoted text. A value of the wrong type
is mdq's diagnostic when the document compiles."""
from __future__ import annotations

from decimal import Decimal

import mdq
import pytest

from r5_helpers import client

DOC = """---
title: Quote
variables:
  panels: 18
  power: 0.43 kW
  vat: 21
  ready: true
  client:
    type: string
  site: ./site.yaml
---
# {{document.title}}

{{panels}} panels of {{power}} for {{client}} at {{site.name}}, ready: {{ready}}.

```calc
peak = power * panels
```

Peak {{calc.peak}}, VAT {{vat}} %.
"""


def props(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/properties.js').then((m) => m[n](...a))", [name, list(args)])


# --- the API -------------------------------------------------------------------------------------------------------

@pytest.fixture
def c(tmp_path):
    (tmp_path / "d.md").write_text(DOC)
    (tmp_path / "site.yaml").write_text("name: Barn\n")
    return client(tmp_path, "d.md")


def test_a_decimal_is_written_as_a_yaml_number(c):
    r = c.post("/api/metadata", json={"path": "d.md", "text": DOC, "op": "set", "key": ["variables", "vat"],
                                      "value": "20.5", "number": True})
    assert r.status_code == 200, r.text
    assert "  vat: 20.5\n" in r.json()["text"]
    meta = mdq.read_metadata(r.json()["text"])
    assert meta["variables"]["vat"] == Decimal("20.5")


@pytest.mark.parametrize("value", ["12 EUR", 1.5, None, "1e5", ""])
def test_number_takes_decimal_text_only(c, value):
    r = c.post("/api/metadata", json={"path": "d.md", "text": DOC, "op": "set", "key": ["variables", "vat"],
                                      "value": value, "number": True})
    assert r.status_code == 422


def test_units_are_mdqs_catalogue(c):
    r = c.get("/api/units")
    assert r.status_code == 200
    got = r.json()
    cat = mdq.unit_catalogue()
    assert got["version"] == cat.version
    assert [u["symbol"] for u in got["units"]] == [u.symbol for u in cat.units]
    assert {"symbol": "kW", "name": cat.get("kW").name, "category": cat.get("kW").category} in got["units"]


def test_units_need_the_token(tmp_path):
    (tmp_path / "d.md").write_text("# D\n")
    c = client(tmp_path, "d.md")
    c.headers.pop("X-MDQ-Reader-Token", None)
    for name in list(c.headers):
        if name.lower().startswith("x-mdq"):
            c.headers.pop(name)
    assert c.get("/api/units").status_code in (401, 403)


# --- the page's rules ----------------------------------------------------------------------------------------------

@pytest.mark.browser
def test_value_rules(serve, open_page, tmp_path):
    (tmp_path / "d.md").write_text("# D\n")
    p = open_page(serve(tmp_path, "d.md")).page
    assert props(p, "literalValue", "20", 18) == {"value": "20", "number": True}
    assert props(p, "literalValue", " 2.5 ", 18) == {"value": "2.5", "number": True}
    assert props(p, "literalValue", "0.5 kW", "0.43 kW") == {"value": "0.5 kW", "number": False}
    assert props(p, "literalValue", "false", True) == {"value": False, "number": False}
    assert "problem" in props(p, "literalValue", "maybe", True)
    assert "problem" in props(p, "literalValue", "  ", 18)
    assert props(p, "literalValue", "12345678901234567890", 1) == {"value": "12345678901234567890", "number": True}
    form = {"name": "fee", "type": "number", "unit": "EUR", "value": "120"}
    assert props(p, "variableWrite", form) == {"value": "120 EUR", "number": False}
    assert props(p, "variableWrite", {**form, "unit": ""}) == {"value": "120", "number": True}
    assert props(p, "variableWrite", {**form, "value": ""}) == {"value": {"type": "number", "unit": "EUR"},
                                                                 "number": False}
    assert "problem" in props(p, "variableWrite", {**form, "value": "lots"})
    assert "problem" in props(p, "variableWrite", {**form, "type": "string", "value": "x"})  # a unit on text
    assert props(p, "variableWrite", {**form, "type": "boolean", "unit": "", "value": "true"}) == \
        {"value": True, "number": False}
    assert "problem" in props(p, "variableWrite", {**form, "type": "date", "unit": "", "value": "31/12/2026"})
    rows = [{"name": "site.name", "kind": "string", "text": "Barn"}]
    assert props(p, "variableKind", "site", "./site.yaml", rows) == "file"
    assert props(p, "variableKind", "note", "Barn", rows) == "value"
    assert props(p, "variableKind", "note", "./other.yaml", []) == "file"
    assert props(p, "variableKind", "client", {"type": "string"}, rows) == "input"
    assert props(p, "variableKind", "m", {"a": 1}, rows) == "other"
    assert props(p, "valueLabel", 18) == "number"
    assert props(p, "valueLabel", "0.43 kW") == "number · kW"
    assert props(p, "valueLabel", "Ann") == "text"
    assert props(p, "valueLabel", True) == "true or false"


# --- the panel -----------------------------------------------------------------------------------------------------

def unlock_tab(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-status")).to_contain_text("Rendered")
    p.locator("#mdqr-lock").click()
    if p.locator("#mdqr-right").is_visible():
        p.locator("#mdqr-tab-properties").click()
    else:
        p.get_by_role("button", name="Outline and data pane").click()
    panel = p.locator("#mdqr-properties")
    expect(panel.get_by_role("button", name="Add variable…")).to_be_visible()
    return panel


EDITOR = "document.querySelector('#mdqr-editor').shadowRoot.querySelector('.cm-content').innerText"


def wait_text(p, part, present=True):
    """Wait until the editor's text has (or no longer has) `part`."""
    p.wait_for_function(f"(part) => {EDITOR}.includes(part) === {'true' if present else 'false'}", arg=part)


def save(p, path, version=1):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text(f"Saved as Version {version}")
    return path.read_text()


@pytest.fixture
def project(tmp_path):
    (tmp_path / "d.md").write_text(DOC)
    (tmp_path / "site.yaml").write_text("name: Barn\n")
    return tmp_path


@pytest.mark.browser
def test_the_panel_lists_every_kind(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "d.md"))
    p = w.page
    panel = unlock_tab(p)
    variables = panel.get_by_role("list", name="Variables")
    expect(variables.locator("li")).to_have_count(6)
    expect(variables.locator("li[data-name=panels]")).to_have_attribute("data-kind", "value")
    expect(variables.locator("li[data-name=power] .prop-source-type")).to_have_text("number · kW")
    expect(variables.locator("li[data-name=ready] .prop-source-type")).to_have_text("true or false")
    expect(variables.locator("li[data-name=client]")).to_contain_text("string · asked for under Data")
    expect(variables.locator("li[data-name=client] .prop-var-now")).to_contain_text("No value yet")
    expect(variables.locator("li[data-name=site]")).to_contain_text("data from ./site.yaml")
    assert w.errors == []


@pytest.mark.browser
def test_change_values_in_place(serve, open_page, project):
    from playwright.sync_api import expect
    doc = project / "d.md"
    w = open_page(serve(project, "d.md"))
    p = w.page
    panel = unlock_tab(p)
    variables = panel.get_by_role("list", name="Variables")
    field = variables.get_by_label("Value of vat")
    field.fill("20.5")
    field.press("Enter")
    wait_text(p, "vat: 20.5")
    field = variables.get_by_label("Value of power")
    field.fill("0.5 kW")
    field.press("Enter")
    wait_text(p, "power: 0.5 kW")
    field = variables.get_by_label("Value of ready")
    field.fill("perhaps")
    field.press("Enter")
    expect(p.locator("#mdqr-status")).to_contain_text("true or false")
    expect(field).to_have_value("true")
    variables.get_by_label("Unit of client").fill("EUR")
    variables.get_by_label("Unit of client").press("Enter")
    wait_text(p, "unit: EUR")
    variables.get_by_label("Type of client").select_option("number")
    wait_text(p, "type: number")
    text = save(p, doc)
    assert "  vat: 20.5\n" in text
    assert "  power: 0.5 kW\n" in text
    assert "  ready: true\n" in text
    assert "  client:\n    type: number\n    unit: EUR\n" in text
    assert text.replace("vat: 20.5", "vat: 21").replace("power: 0.5 kW", "power: 0.43 kW").replace(
        "    type: number\n    unit: EUR\n", "    type: string\n") == DOC
    assert w.errors == []


@pytest.mark.browser
def test_one_change_is_one_undo_step(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "d.md"))
    p = w.page
    panel = unlock_tab(p)
    field = panel.get_by_label("Value of panels")
    field.fill("20")
    field.press("Enter")
    wait_text(p, "panels: 20")
    p.locator("#mdqr-blocks").focus()
    p.keyboard.press("ControlOrMeta+z")
    wait_text(p, "panels: 18")  # back to the file as it is on disk
    expect(panel.get_by_label("Value of panels")).to_have_value("18")
    assert w.errors == []


@pytest.mark.browser
def test_add_a_value_with_a_unit_and_see_it_computed(serve, open_page, project):
    from playwright.sync_api import expect
    doc = project / "d.md"
    w = open_page(serve(project, "d.md"))
    p = w.page
    panel = unlock_tab(p)
    panel.get_by_role("button", name="Add variable…").click()
    form = panel.get_by_role("form", name="New variable")
    form.locator("input[name=name]").fill("fee")
    form.locator("input[name=unit]").fill("EUR")
    form.locator("input[name=value]").fill("lots")
    form.get_by_role("button", name="Add variable").click()
    expect(form.locator(".prop-form-problem")).to_contain_text("A number is like")
    form.locator("input[name=value]").fill("120")
    form.get_by_role("button", name="Add variable").click()
    fee = panel.get_by_role("list", name="Variables").locator("li[data-name=fee]")
    expect(fee.locator(".prop-source-type")).to_have_text("number · EUR")
    assert "  fee: 120 EUR\n---\n" in save(p, doc)
    assert w.errors == []


@pytest.mark.browser
def test_variables_from_other_files_are_shown_not_edited(serve, open_page, project):
    from playwright.sync_api import expect
    (project / "m.md").write_text("---\nvariables:\n  rate: 2\n---\n# M\n\n{{rate}} and {{margin}}.\n")
    (project / "m.meta.yaml").write_text("variables:\n  margin: 15\n")
    w = open_page(serve(project, "m.md"))
    p = w.page
    panel = unlock_tab(p)
    others = panel.get_by_role("list", name="Variables from other files")
    expect(others.locator("li")).to_have_count(1)
    expect(others.locator("li[data-name=margin]")).to_contain_text("15")
    expect(others).to_contain_text("edit it there")
    expect(others.locator("input, button")).to_have_count(0)
    assert w.errors == []


@pytest.mark.browser
def test_the_unit_fields_offer_the_catalogue(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "d.md"))
    p = w.page
    panel = unlock_tab(p)
    expect(panel.get_by_label("Unit of client")).to_have_attribute("list", "mdqr-units")
    expect(p.locator("#mdqr-units option[value=kW]")).to_have_count(1)
    count = p.locator("#mdqr-units option").count()
    assert count == len(mdq.unit_catalogue().units)
    assert w.errors == []

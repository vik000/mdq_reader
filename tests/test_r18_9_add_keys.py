"""R18.9 Add property and Add variable. Victor (testing R18): on a new page the Properties tab had five fixed fields
and sources, so there was no way to add a property of his own or a variable. Now "Add property…" adds any key (text
value), other keys have a remove button, and a Variables section lists the variables without a source (their values
are typed under Data, Inputs) with Remove (asks first when the page uses one) and "Add variable…" (name, type,
optional unit). Each is one key changed by mdq, one undo step."""
from __future__ import annotations

import pytest


def props(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/properties.js').then((m) => m[n](...a))", [name, list(args)])


@pytest.mark.browser
def test_checks(serve, open_page, tmp_path):
    (tmp_path / "d.md").write_text("# D\n")
    p = open_page(serve(tmp_path, "d.md")).page
    assert props(p, "keyProblem", "status", []) is None
    assert props(p, "keyProblem", "title", []) is not None  # has its own field
    assert props(p, "keyProblem", "2x", []) is not None
    assert props(p, "keyProblem", "status", ["status"]) is not None
    assert props(p, "variableProblem", {"name": "rooms", "type": "number", "unit": ""}, []) is None
    assert props(p, "variableProblem", {"name": "rooms", "type": "number", "unit": ""}, ["rooms"]) is not None
    assert props(p, "variableDeclaration", {"name": "x", "type": "number", "unit": " EUR "}) == \
        {"type": "number", "unit": "EUR"}


def unlock_tab(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-status")).to_contain_text("Rendered")
    p.locator("#mdqr-lock").click()
    if p.locator("#mdqr-right").is_visible():
        p.locator("#mdqr-tab-properties").click()  # a page waiting for inputs has the focus in one: I would type there
    else:
        p.get_by_role("button", name="Outline and data pane").click()  # a new page: the pane button opens Properties
    panel = p.locator("#mdqr-properties")
    expect(panel.get_by_role("button", name="Add property…")).to_be_visible()
    return panel


def save(p, path, version=1):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text(f"Saved as Version {version}")
    return path.read_text()


@pytest.mark.browser
def test_add_a_property_and_a_variable_to_a_new_page(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    doc = tmp_path / "new.md"
    doc.write_text("# Untitled\n")
    w = open_page(serve(tmp_path, "new.md"))
    p = w.page
    panel = unlock_tab(p)
    panel.get_by_role("button", name="Add property…").click()
    form = panel.get_by_role("form", name="New property")
    form.locator("input[name=key]").fill("title")
    form.get_by_role("button", name="Add property").click()
    expect(form.locator(".prop-form-problem")).to_contain_text("already a property")
    form.locator("input[name=key]").fill("status")
    form.locator("input[name=value]").fill("draft")
    form.get_by_role("button", name="Add property").click()
    expect(panel.get_by_role("table", name="Other keys")).to_contain_text("draft")
    panel.get_by_role("button", name="Add variable…").click()
    form = panel.get_by_role("form", name="New variable")
    form.locator("input[name=name]").fill("budget")
    form.locator("input[name=unit]").fill("EUR")
    form.get_by_role("button", name="Add variable").click()
    variables = panel.get_by_role("list", name="Variables")
    expect(variables.locator("li[data-name=budget]")).to_contain_text("number · EUR")
    assert save(p, doc) == "---\nstatus: draft\nvariables:\n  budget:\n    type: number\n    unit: EUR\n---\n# Untitled\n"
    # the page now asks for the value under Data
    expect(p.locator("#mdqr-data")).to_contain_text("budget")
    assert w.errors == []


@pytest.mark.browser
def test_remove_a_property_and_a_used_variable(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    doc = tmp_path / "d.md"
    doc.write_text("---\nstatus: draft\nvariables:\n  rooms:\n    type: number\n  spare:\n    type: string\n---\n"
                   "# D\n\n{{rooms}} rooms.\n")
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    panel = unlock_tab(p)
    panel.get_by_role("button", name="Remove status").click()
    expect(panel.get_by_role("table", name="Other keys")).to_have_count(0)
    variables = panel.get_by_role("list", name="Variables")
    variables.locator("li[data-name=spare]").get_by_role("button", name="Remove").click()  # unused: at once
    expect(variables.locator("li")).to_have_count(1)
    rooms = variables.locator("li[data-name=rooms]")
    rooms.get_by_role("button", name="Remove").click()
    expect(rooms.locator(".prop-confirm")).to_contain_text("rooms is used by the document")
    rooms.get_by_role("button", name="Keep it").click()
    assert save(p, doc) == "---\nvariables:\n  rooms:\n    type: number\n---\n# D\n\n{{rooms}} rooms.\n"
    assert w.errors == []

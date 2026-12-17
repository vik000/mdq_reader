"""R19.3 Rename a variable. Rename (in the Variables panel) first shows every place the document uses the variable,
as mdq lists them (mdq PR 9, E8.1k `mdq.variable_uses`: `{{name}}` in text and attributes, :::if/:::for, bare names
in calc); then "Rename everywhere" changes the declaration (mdq's front-matter editor) and every use in ONE undo step,
or "Rename the declaration only" leaves the uses, which become mdq's problems. The reader never scans `{{` or calc
itself. A new name that is already taken here (a variable, a use, a calc result) is refused. Remove now says on which
lines a used variable is used."""
from __future__ import annotations

import mdq
import pytest

from r5_helpers import client

DOC = """---
title: Quote
variables:
  price: 120 EUR   # per panel
  site:
    name: Barn
  shown: 'yes'
---
# {{document.title}}

Each panel costs {{price}} at {{site.name}}, not `{{price}}`.

:::if {var="shown" equals="yes"}
Shown: {{ price }}.
:::

```calc
total = price * 3
net = total
```

Total {{calc.total}}.
"""


@pytest.fixture
def c(tmp_path):
    (tmp_path / "d.md").write_text(DOC)
    return client(tmp_path, "d.md")


def rename(c, name, new, everywhere=True, text=DOC):
    r = c.post("/api/variables/rename", json={"path": "d.md", "text": text, "name": name, "new_name": new,
                                              "everywhere": everywhere})
    assert r.status_code == 200, r.text
    return r.json()


def compiled(text):
    return mdq.compile("d.md", mdq.MemoryFS({"d.md": text}), profile="rich").markdown


def test_uses_come_from_mdq(c):
    r = c.post("/api/variables/uses", json={"path": "d.md", "text": DOC})
    assert r.status_code == 200
    got = r.json()
    assert got["problem"] is None
    want = [{"kind": u.kind, "name": u.name, "start": u.start, "end": u.end, "line": u.line, "column": u.column}
            for u in mdq.variable_uses(DOC)]
    assert got["uses"] == want
    assert [(u["kind"], u["name"]) for u in got["uses"] if u["name"] == "price"] == [
        ("text", "price"), ("text", "price"), ("calc", "price")]


def test_a_text_mdq_cannot_read_is_a_problem_and_no_uses(c):
    r = c.post("/api/variables/uses", json={"path": "d.md", "text": DOC + "\nBad {{ 1x }}.\n"}).json()
    assert r["uses"] == []
    assert r["problem"]["code"] == "MDQ_INVALID_SYNTAX"
    assert r["problem"]["line"] == DOC.count("\n") + 2


def test_rename_everywhere_changes_only_the_name_and_compiles_the_same(c):
    for old, new in [("price", "cost"), ("site", "place"), ("shown", "visible")]:
        got = rename(c, old, new)
        assert got["problem"] is None and got["changed"]
        assert compiled(got["text"]) == compiled(DOC), old
        assert not [u for u in mdq.variable_uses(got["text"]) if u.name == old or u.name.startswith(old + ".")]
    got = rename(c, "price", "cost")
    assert got["text"] == DOC.replace("{{price}} at", "{{cost}} at").replace("{{ price }}", "{{ cost }}").replace(
        "price * 3", "cost * 3").replace("  price: 120", "  cost: 120")  # the code span and the comment stay


def test_rename_and_back_is_byte_exact(c):
    there = rename(c, "price", "cost")["text"]
    assert rename(c, "cost", "price", text=there)["text"] == DOC


def test_declaration_only_leaves_the_uses_as_problems(c):
    got = rename(c, "price", "cost", everywhere=False)
    assert got["text"] == DOC.replace("  price: 120", "  cost: 120")
    with pytest.raises(mdq.MdqError) as e:
        compiled(got["text"])
    assert "price" in str(e.value)


@pytest.mark.parametrize("new, why", [
    ("site", "already a variable"),
    ("total", "already used"),  # a calc result: `total = ...` would capture the renamed uses
    ("calc", "reserved"),
    ("document", "reserved"),
])
def test_names_already_taken_are_refused(c, new, why):
    got = rename(c, "price", new)
    assert got["changed"] is False and got["text"] == DOC
    assert why in got["problem"]["message"]


def test_only_variables_declared_here_are_renamed(c):
    got = rename(c, "margin", "edge")
    assert got["changed"] is False
    assert "not declared" in got["problem"]["message"]


@pytest.mark.parametrize("name", ["1x", "a b", "a.b", "", "x" * 101])
def test_bad_names_are_rejected(c, name):
    r = c.post("/api/variables/rename", json={"path": "d.md", "text": DOC, "name": "price", "new_name": name})
    assert r.status_code == 422


def test_a_missing_document_is_404(c):
    r = c.post("/api/variables/uses", json={"path": "nope.md", "text": DOC})
    assert r.status_code == 404


# --- the page ------------------------------------------------------------------------------------------------------

def props(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/properties.js').then((m) => m[n](...a))", [name, list(args)])


EDITOR = "document.querySelector('#mdqr-editor').shadowRoot.querySelector('.cm-content').innerText"


def wait_text(p, part, present=True):
    p.wait_for_function(f"(part) => {EDITOR}.includes(part) === {'true' if present else 'false'}", arg=part)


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


def save(p, path, version=1):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text(f"Saved as Version {version}")
    return path.read_text()


@pytest.mark.browser
def test_rules(serve, open_page, tmp_path):
    (tmp_path / "d.md").write_text("# D\n")
    p = open_page(serve(tmp_path, "d.md")).page
    uses = [{"kind": "text", "name": "a"}, {"kind": "text", "name": "a.b"}, {"kind": "text", "name": "ab"},
            {"kind": "calc", "name": "a"}, {"kind": "calc_result", "name": "calc.a"}]
    assert [u["name"] for u in props(p, "usesOf", uses, "a")] == ["a", "a.b", "a"]
    assert props(p, "renameProblem", "a", "b", ["a"]) is None
    assert props(p, "renameProblem", "a", "a", ["a"]) is not None
    assert props(p, "renameProblem", "a", "c", ["a", "c"]) is not None
    assert props(p, "renameProblem", "a", "calc", ["a"]) is not None
    assert props(p, "renameProblem", "a", "9", ["a"]) is not None


@pytest.mark.browser
def test_rename_shows_the_uses_then_changes_them_in_one_step(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    doc = tmp_path / "d.md"
    doc.write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    panel = unlock_tab(p)
    row = panel.get_by_role("list", name="Variables").locator("li[data-name=price]")
    row.get_by_role("button", name="Rename…").click()
    form = panel.get_by_role("form", name="Rename price")
    form.get_by_role("textbox").fill("site")
    form.get_by_role("button", name="Find uses").click()
    expect(form.locator(".prop-form-problem")).to_contain_text("already a variable")
    form.get_by_role("textbox").fill("cost")
    form.get_by_role("button", name="Find uses").click()
    uses = form.get_by_role("list", name="Uses of price")
    expect(uses.locator("li")).to_have_count(3)
    expect(uses.locator("li").first).to_contain_text("Line 11: Each panel costs {{price}}")
    form.get_by_role("button", name="Rename everywhere (4 changes)").click()
    wait_text(p, "cost * 3")
    expect(panel.get_by_role("list", name="Variables").locator("li[data-name=cost]")).to_be_visible()
    text = save(p, doc)
    assert text == DOC.replace("{{price}} at", "{{cost}} at").replace("{{ price }}", "{{ cost }}").replace(
        "price * 3", "cost * 3").replace("  price: 120", "  cost: 120")
    # one undo step brings every name back
    p.locator("#mdqr-blocks").focus()
    p.keyboard.press("ControlOrMeta+z")
    wait_text(p, "price * 3")
    assert save(p, doc, 2) == DOC
    assert w.errors == []


@pytest.mark.browser
def test_rename_the_declaration_only(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    doc = tmp_path / "d.md"
    doc.write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    panel = unlock_tab(p)
    panel.locator("li[data-name=shown]").get_by_role("button", name="Rename…").click()
    form = panel.get_by_role("form", name="Rename shown")
    form.get_by_role("textbox").fill("visible")
    form.get_by_role("textbox").press("Enter")
    expect(form.get_by_role("list", name="Uses of shown").locator("li")).to_have_count(1)
    form.get_by_role("button", name="Rename the declaration only").click()
    wait_text(p, "visible: 'yes'")
    assert save(p, doc) == DOC.replace("  shown: 'yes'", "  visible: 'yes'")
    assert w.errors == []


@pytest.mark.browser
def test_remove_says_where_it_is_used(serve, open_page, tmp_path):
    from playwright.sync_api import expect
    (tmp_path / "d.md").write_text(DOC)
    w = open_page(serve(tmp_path, "d.md"))
    p = w.page
    panel = unlock_tab(p)
    row = panel.locator("li[data-name=price]")
    row.get_by_role("button", name="Remove").click()
    expect(row.locator(".prop-used-lines")).to_have_text("Used on lines 11, 14, 18.")
    row.get_by_role("button", name="Keep it").click()
    assert w.errors == []

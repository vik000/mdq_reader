"""R17.4 Footnotes. Footnote (¹) in a text box's toolbar puts `[^n]` after the selection and `[^n]: ` at the end of the
document as ONE change (one undo step), n one more than the largest number used. On the surface a footnote number
is a button that opens its note in a popover, where it is edited (Save writes one change). Notes show as notes. A
number deleted while its note stays offers to delete the note; nothing is deleted without asking."""
from __future__ import annotations

import pytest

from mdq_reader.host.mdq_adapter import outline

DOC = """# Notes

First claim.[^1] Second claim.

Third claim.[^7]

[^1]: The first note.
[^7]: The seventh note,
    on two lines.
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def blocks_js(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/blocks.js').then((m) => { const r = m[n](...a);"
                      " return r instanceof Set ? [...r].sort() : r; })", [name, list(args)])


@pytest.mark.browser
def test_ids_refs_and_notes(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    assert blocks_js(p, "nextFootnote", DOC) == "8"
    assert blocks_js(p, "nextFootnote", "no notes") == "1"
    assert blocks_js(p, "nextFootnote", "[^a] [^2x] [^3]") == "4"
    assert blocks_js(p, "footnoteRefs", DOC) == ["1", "7"]
    assert blocks_js(p, "footnoteRefs", "[^1]: only a note") == []
    assert blocks_js(p, "footnoteNotes", DOC) == ["1", "7"]
    lines = DOC.split("\n")
    assert blocks_js(p, "noteRange", lines, "7") == {"start": 7, "end": 8}
    assert blocks_js(p, "noteRange", lines, "1") == {"start": 6, "end": 6}
    assert blocks_js(p, "noteRange", lines, "9") is None
    assert blocks_js(p, "noteLines", "2", "A note\non two lines") == {"lines": ["[^2]: A note", "    on two lines"]}
    assert "blank line" in blocks_js(p, "noteLines", "2", "a\n\nb")["error"]


def test_the_surface_shows_notes(project):
    from fastapi.testclient import TestClient

    from mdq_reader.api.app import create_app
    from mdq_reader.api.security import Guard
    token = "t" * 43
    app = create_app(project, "index.md", Guard(8765, token))
    c = TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-MDQ-Token": token})
    r = c.post("/api/blocks", json={"path": "index.md", "text": DOC, "mode": "rich"})
    assert r.status_code == 200, r.text
    notes = [b for b in r.json()["blocks"] if b["kind"] == "footnote"]
    assert len(notes) == 1  # two notes on consecutive lines are one block
    got = [(n["id"], n["start_line"], n["end_line"]) for n in notes[0]["notes"]]
    assert got == [("1", 7, 7), ("7", 8, 9)]
    assert "seventh note" in notes[0]["notes"][1]["html"] and "on two lines" in notes[0]["notes"][1]["html"]
    assert "[^" not in notes[0]["notes"][1]["html"]


def unlock(p, problems=False):
    from playwright.sync_api import expect
    if not problems:
        expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


def save(p, project, version=1):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text(f"Saved as Version {version}")
    return (project / "index.md").read_text()


@pytest.mark.browser
def test_add_a_footnote_in_one_step(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-paragraph", has_text="Third claim.").dblclick()
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(5, 5)")  # after "Third"
    surface.get_by_role("button", name="Add a footnote").click()
    expect(box).to_have_value("Third[^8] claim.[^7]")
    box.press("Escape")
    text = save(p, project)
    assert text == DOC.replace("Third claim.", "Third[^8] claim.") + "\n[^8]:\n"
    assert outline(text)[1] is None
    surface.focus()
    p.keyboard.press("ControlOrMeta+z")  # one step: the number and the note go together
    expect(surface.locator(".kind-paragraph", has_text="Third")).not_to_contain_text("8")
    assert save(p, project, 2) == DOC
    assert w.errors == []


@pytest.mark.browser
def test_a_footnote_in_a_new_block(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    block = surface.locator(".kind-paragraph", has_text="Third claim.")
    block.hover()
    block.get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Text").click()
    surface.locator("textarea.block-input").type("New")
    surface.get_by_role("button", name="Add a footnote").click()
    surface.locator("textarea.block-input").press("Escape")
    expect(surface.locator(".fn-ref", has_text="8")).to_be_visible()
    text = save(p, project)
    assert "Third claim.[^7]\n\nNew[^8]\n\n[^1]:" in text and text.endswith("on two lines.\n\n[^8]:\n")
    assert w.errors == []


@pytest.mark.browser
def test_a_number_opens_its_note(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    expect(surface.locator(".fn-note")).to_have_count(2)
    expect(surface.locator(".fn-note").nth(1)).to_contain_text("on two lines")
    surface.get_by_role("button", name="Footnote 7").click()
    pop = p.get_by_role("dialog", name="Footnote 7")
    note = pop.get_by_role("textbox", name="Note of footnote 7")
    expect(note).to_have_value("The seventh note,\non two lines.")
    note.fill("A better note.")
    note.press("Enter")
    expect(pop).to_be_hidden()
    expect(surface.locator(".fn-note").nth(1)).to_contain_text("A better note.")
    assert save(p, project) == DOC.replace("[^7]: The seventh note,\n    on two lines.", "[^7]: A better note.")
    # Go to note selects the note's block
    surface.get_by_role("button", name="Footnote 1").click()
    p.get_by_role("dialog", name="Footnote 1").get_by_role("button", name="Go to note").click()
    expect(surface.locator(".kind-footnote.selected")).to_have_count(1)
    assert w.errors == []


@pytest.mark.browser
def test_a_number_without_a_note(serve, open_page, project):
    from playwright.sync_api import expect
    (project / "index.md").write_text("# Notes\n\nClaim.[^x]\n")
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-problems")).to_contain_text("[^x]")  # mdq: a number without a note is a problem
    surface = unlock(p, problems=True)
    surface.get_by_role("button", name="Footnote x").click()
    pop = p.get_by_role("dialog", name="Footnote x")
    expect(pop).to_contain_text("no note")
    pop.get_by_role("button", name="Add note").click()
    expect(surface.locator(".fn-note")).to_have_count(1)
    assert save(p, project) == "# Notes\n\nClaim.[^x]\n\n[^x]:\n"
    assert w.errors == []


@pytest.mark.browser
def test_deleting_a_number_offers_to_delete_its_note(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-paragraph", has_text="Third claim.").dblclick()
    surface.locator("textarea.block-input").fill("Third claim.")
    surface.locator("textarea.block-input").press("Escape")
    offer = p.get_by_role("alert").filter(has_text="Footnote 7 is no longer used")
    expect(offer).to_be_visible()
    expect(surface.locator(".fn-note")).to_have_count(2)  # nothing deleted without asking
    offer.get_by_role("button", name="Delete note").click()
    expect(surface.locator(".fn-note")).to_have_count(1)
    assert save(p, project) == "# Notes\n\nFirst claim.[^1] Second claim.\n\nThird claim.\n\n[^1]: The first note.\n"
    # deleting a whole block with a number offers too; Keep keeps the note
    surface.locator(".kind-paragraph", has_text="First claim.").click()
    p.keyboard.press("Delete")
    offer = p.get_by_role("alert").filter(has_text="Footnote 1 is no longer used")
    offer.get_by_role("button", name="Keep").click()
    expect(offer).to_be_hidden()
    expect(surface.locator(".fn-note")).to_have_count(1)
    assert w.errors == []

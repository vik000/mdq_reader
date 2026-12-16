"""R17.5 Citations. `[@` typed in a text box, or `/cite`, opens the citation picker: the entries of the document's
bibliography (from mdq's `bibliography()`, mdq PR 7), searched by key, author, title or year, with a locator field.
A pick writes `[@key]` or `[@key, locator]`. The picker lists only bibliography keys; a citation whose key is not in
the bibliography is marked on the surface, and compiling the document reports mdq's problem."""
from __future__ import annotations

import pytest

BIB = """@book{knuth84, author={Knuth, Donald}, title={The TeXbook}, year={1984}}
@article{lamport86, author={Lamport, Leslie}, title={LaTeX: A Document Preparation System}, year={1986}}
@misc{gang, author={Gamma, Erich and Helm, Richard and Johnson, Ralph}, title={Design Patterns}, year={1994}}
"""

DOC = """---
bibliography: refs.bib
---
# Notes

As shown before [@knuth84].

Some text.
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    (tmp_path / "refs.bib").write_text(BIB)
    return tmp_path


@pytest.fixture
def client(project):
    from fastapi.testclient import TestClient

    from mdq_reader.api.app import create_app
    from mdq_reader.api.security import Guard
    token = "t" * 43
    app = create_app(project, "index.md", Guard(8765, token))
    return TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-MDQ-Token": token})


def test_the_bibliography_api(client, project):
    r = client.post("/api/bibliography", json={"path": "index.md"})
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["problem"] is None
    assert [e["key"] for e in got["entries"]] == ["knuth84", "lamport86", "gang"]
    assert got["entries"][0]["label"] == "Knuth" and got["entries"][0]["year"] == "1984"
    assert got["entries"][2]["authors"][0] == ["Gamma", "Erich"]
    # the unsaved text counts: no bibliography declared, no entries
    r = client.post("/api/bibliography", json={"path": "index.md", "text": "# Notes\n"})
    assert r.json() == {"path": "index.md", "entries": [], "problem": None}
    # a broken bibliography is the problem, with no entries
    (project / "refs.bib").write_text("@book{broken")
    got = client.post("/api/bibliography", json={"path": "index.md"}).json()
    assert got["entries"] == [] and got["problem"]["path"] == "refs.bib"
    # only documents of the project; nothing outside it
    assert client.post("/api/bibliography", json={"path": "../x.md"}).status_code in (400, 404)
    assert client.post("/api/bibliography", json={"path": "nope.md"}).status_code == 404
    assert client.post("/api/bibliography", json={"path": "index.md", "x": 1}).status_code in (400, 422)


def test_the_api_needs_the_token(project):
    from fastapi.testclient import TestClient

    from mdq_reader.api.app import create_app
    from mdq_reader.api.security import Guard
    app = create_app(project, "index.md", Guard(8765, "t" * 43))
    plain = TestClient(app, base_url="http://127.0.0.1:8765")
    assert plain.post("/api/bibliography", json={"path": "index.md"}).status_code == 401


def js(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/blocks.js').then((m) => m[n](...a))", [name, list(args)])


ENTRIES = [
    {"key": "knuth84", "label": "Knuth", "year": "1984", "title": "The TeXbook", "container": None,
     "authors": [["Knuth", "Donald"]]},
    {"key": "gang", "label": "Gamma et al.", "year": "1994", "title": "Design Patterns", "container": None,
     "authors": [["Gamma", "Erich"], ["Helm", "Richard"]]},
]


@pytest.mark.browser
def test_search_and_citation_text(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    keys = lambda q: [e["key"] for e in js(p, "citeMatches", ENTRIES, q)]  # noqa: E731
    assert keys("") == ["knuth84", "gang"]
    assert keys("helm") == ["gang"]  # any author
    assert keys("1984") == ["knuth84"]
    assert keys("design pat") == ["gang"]
    assert keys("texbook knuth") == ["knuth84"]
    assert keys("nobody") == []
    assert js(p, "citation", "knuth84") == "[@knuth84]"
    assert js(p, "citation", "knuth84", " p. 12 ") == "[@knuth84, p. 12]"
    assert js(p, "citation", "knuth84", "ch. [3]\nx") == "[@knuth84, ch. 3 x]"
    assert js(p, "citeLabel", ENTRIES[0]) == "Knuth 1984 · The TeXbook"


def unlock(p):
    from playwright.sync_api import expect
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
def test_cite_while_typing_with_a_locator(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-paragraph", has_text="Some text.").dblclick()
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(t.value.length, t.value.length)")  # (End does not move it on a Mac)
    box.type(" See [@")
    picker = surface.get_by_role("listbox", name="Cite")
    expect(picker.get_by_role("option")).to_have_count(3)  # only the bibliography's entries
    box.type("lamp")
    expect(picker.get_by_role("option")).to_have_count(1)
    expect(picker.get_by_role("option")).to_have_text("Lamport 1986 · LaTeX: A Document Preparation System")
    locator = picker.get_by_role("textbox", name="Locator (page, chapter…)")
    locator.fill("p. 12")
    locator.press("Enter")
    expect(box).to_have_value("Some text. See [@lamport86, p. 12]")
    box.press("Escape")
    expect(surface.locator(".cite", has_text="lamport86")).to_have_attribute("title", "Lamport 1986 · LaTeX: A Document Preparation System")
    text = save(p, project)
    assert "Some text. See [@lamport86, p. 12]\n" in text
    assert w.errors == []


@pytest.mark.browser
def test_slash_cite_and_an_unknown_key(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    block = surface.locator(".kind-paragraph", has_text="Some text.")
    block.hover()
    block.get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Text").click()
    surface.locator("textarea.block-input").type("/cite")
    surface.get_by_role("option", name="Citation").click()
    picker = surface.get_by_role("listbox", name="Cite")
    expect(picker.get_by_role("option")).to_have_count(3)
    surface.locator("textarea.block-input").type("gamma")
    picker.get_by_role("option").first.click()
    expect(surface.locator("textarea.block-input")).to_have_value("[@gang]")
    surface.locator("textarea.block-input").press("Escape")
    # a key that is not in the bibliography is marked, and the document reports it
    surface.locator(".kind-paragraph", has_text="As shown before").dblclick()
    surface.locator("textarea.block-input").fill("As shown before [@nobody].")
    surface.locator("textarea.block-input").press("Escape")
    expect(surface.locator(".cite.unknown")).to_have_attribute("title", "@nobody is not in the bibliography")
    text = save(p, project)
    assert "Some text.\n\n[@gang]\n" in text and "[@nobody]" in text
    expect(p.locator("#mdqr-problems")).to_contain_text("nobody")
    assert w.errors == []


@pytest.mark.browser
def test_no_bibliography_says_how_to_add_one(serve, open_page, project):
    from playwright.sync_api import expect
    (project / "index.md").write_text("# Notes\n\nSome text.\n")
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-paragraph", has_text="Some text.").dblclick()
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(t.value.length, t.value.length)")
    box.type(" [@")
    expect(p.locator("#mdqr-status")).to_contain_text("no bibliography")
    expect(surface.get_by_role("listbox", name="Cite")).to_have_count(0)
    assert w.errors == []

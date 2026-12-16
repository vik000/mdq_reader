"""R17.7 Gate: maths, diagrams and references as a whole. Previews never load from the network or run a script
(hostile TeX and Mermaid in the side editor, hostile embedded documents); the two new routes keep the reader's
rules (token, Host check, read-only, inside the project); the CSP is unchanged; the page puts only the server's
sanitised HTML into the surface (blocks, notes, embeds), and every sample's notes and embeds are safe; and one
session in a real browser uses every R17 tool on one page, saved, with no problem left."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import SECURITY_HEADERS, Guard
from r5_helpers import TOKEN, client

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src" / "mdq_reader"
SAMPLES = REPO / "samples"

BIB = "@book{knuth84, author={Knuth, Donald}, title={The TeXbook}, year={1984}}\n"

INDEX = """---
title: Gate
bibliography: refs.bib
---
# Gate

Some text.
"""

HOSTILE_DOC = """# Hostile

## Part

<script>alert(1)</script><img src="http://example.com/x.png" onerror="alert(2)">
[click](javascript:alert(3)) <iframe src="https://example.org"></iframe>

Note[^n].

[^n]: <script>alert(4)</script><img src=x onerror=alert(5)> [x](javascript:alert(6))
"""

HOSTILE_TEX = [
    r"\href{javascript:alert(1)}{click}",
    r"\url{http://example.com/tex}",
    r"\includegraphics{http://example.com/tex.png}",
    r"\htmlClass{x}{y} \htmlId{z}{w} \htmlStyle{color:red}{v} \htmlData{a=b}{c}",
    r"\def\a{\a\a}\a",
    r"\newcommand{\b}[1]{\b{#1}\b{#1}}\b{x}",
    r"\text{<img src=x onerror=alert(7)>}",
]

HOSTILE_DIAGRAMS = [
    "flowchart LR\n  A --> B\n  click A call alert(1)",
    'flowchart LR\n  A --> B\n  click B href "javascript:alert(2)"',
    '%%{init: {"securityLevel": "loose"}}%%\nflowchart LR\n  A["<img src=\'http://example.com/m.png\' onerror=alert(3)>"]',
]


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(INDEX)
    (tmp_path / "refs.bib").write_text(BIB)
    (tmp_path / "hostile.md").write_text(HOSTILE_DOC)
    (tmp_path / "chapter.md").write_text("# Chapter\n\n## Part one\n\nOne.\n\n## Part two\n\nTwo.\n")
    return tmp_path


def test_the_csp_is_unchanged():
    assert SECURITY_HEADERS["Content-Security-Policy"] == (
        "default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' blob:; "
        "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def test_the_new_routes_need_the_token_and_the_right_host_and_write_nothing(project):
    before = sorted(p.name for p in project.iterdir())
    app = create_app(project, "index.md", Guard(8765, TOKEN))
    plain = TestClient(app, base_url="http://127.0.0.1:8765")
    wrong = TestClient(app, base_url="http://evil.example:8765", headers={"X-MDQ-Token": TOKEN})
    for route, body in (("/api/bibliography", {"path": "index.md"}), ("/api/embed", {"path": "chapter.md"})):
        assert plain.post(route, json=body).status_code == 401
        assert wrong.post(route, json=body).status_code == 400
        assert client(project, "index.md").post(route, json=body).status_code == 200
    ok = client(project, "index.md")
    assert ok.post("/api/embed", json={"path": "../etc/passwd"}).json()["text"] is None
    assert ok.post("/api/embed", json={"path": "/etc/passwd"}).json()["text"] is None
    assert ok.post("/api/bibliography", json={"path": "../x.md"}).status_code in (400, 404)
    assert sorted(p.name for p in project.iterdir()) == before  # nothing was written


def test_the_only_new_routes():
    app = (SRC / "api" / "app.py").read_text(encoding="utf-8")
    routes = set(re.findall(r'@app\.(?:get|post|put|delete)\("([^"]+)"', app))
    assert {"/api/bibliography", "/api/embed"} <= routes
    assert not [r for r in routes if any(w in r for w in ("maths", "diagram", "footnote", "cite", "side"))]


def test_page_html_comes_only_from_the_server():
    for js in (SRC / "static").glob("*.js"):
        if js.name != "api.js":
            assert "fetch(" not in js.read_text(encoding="utf-8"), js.name
    blocks = (SRC / "static" / "blocks.js").read_text(encoding="utf-8")
    # a block's, a footnote note's and an embed's HTML: all rendered and sanitised by the server
    assert sorted(re.findall(r"innerHTML\s*=\s*([^;]+);", blocks)) == ["block.html", "got.html", "note.html"]
    for name in ("side.js", "rich.js", "layout.js", "tables.js"):
        text = (SRC / "static" / name).read_text(encoding="utf-8")
        assert "innerHTML" not in text and "insertAdjacentHTML" not in text and "outerHTML" not in text, name
    assert "eval(" not in blocks and "new Function" not in blocks


class _Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags: set[str] = set()
        self.attrs: dict[str, list[str]] = {}

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        for name, value in attrs:
            self.attrs.setdefault(name, []).append(value or "")


def safe(html: str | None) -> bool:
    found = _Tags()
    found.feed(html or "")
    if found.tags & {"script", "iframe", "object", "embed", "style", "form", "base", "meta", "link"}:
        return False
    if any(a.startswith("on") for a in found.attrs):
        return False
    urls = found.attrs.get("href", []) + found.attrs.get("src", [])
    return not any(u.strip().lower().startswith(("javascript:", "data:text", "vbscript:")) for u in urls)


def test_hostile_notes_and_embeds_are_sanitised(project):
    c = client(project, "index.md")
    blocks = c.post("/api/blocks", json={"path": "hostile.md", "text": HOSTILE_DOC}).json()["blocks"]
    notes = [n for b in blocks if b["kind"] == "footnote" for n in b["notes"]]
    assert len(notes) == 1 and safe(notes[0]["html"])
    for heading in (None, "Hostile", "Part"):
        got = c.post("/api/embed", json={"path": "hostile.md", "heading": heading}).json()
        assert got["problem"] is None and safe(got["html"]), heading
        assert "alert(1)" not in (got["html"] or "").replace("&lt;script&gt;alert(1)", "")


SAMPLE_DOCS = sorted(p for p in SAMPLES.rglob("*") if p.suffix in (".md", ".mdq") and p.is_file()
                     and p.read_bytes()[:2] != b"PK" and not p.read_bytes().startswith(b"age-"))


@pytest.mark.parametrize("path", SAMPLE_DOCS, ids=lambda p: p.relative_to(SAMPLES).as_posix())
def test_every_sample_note_and_embed_is_safe(path):
    c = client(path.parent, path.name)
    text = path.read_text(encoding="utf-8", errors="replace")
    answer = c.post("/api/blocks", json={"path": path.name, "text": text}).json()
    for block in answer["blocks"]:
        for note in block.get("notes") or []:
            assert safe(note["html"]), (path, note["id"])
        if block["kind"] == "embed":
            target = block["name"].split("#")[0]
            got = c.post("/api/embed", json={"path": target}).json()
            assert safe(got["html"]), (path, target)
    got = c.post("/api/embed", json={"path": path.name}).json()
    assert safe(got["html"]), path


# --- real browsers -----------------------------------------------------------------------------------------------

def network(w):
    return [u for u in w.foreign if not u.startswith("blob:http://127.0.0.1:")]


def unlock(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1")).to_have_text("Gate")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


def add_block(surface, after="Some text."):
    block = surface.locator("[data-mdq-block]", has_text=after).last
    block.hover()
    block.get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Text").click()
    return surface.locator("textarea.block-input")


@pytest.mark.browser
def test_previews_never_load_from_the_network_or_run_scripts(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    panel = p.get_by_role("dialog", name="Side editor")
    source = panel.get_by_role("textbox", name="Source")
    preview = panel.locator(".side-preview")
    add_block(surface).type("$$")
    for tex in HOSTILE_TEX:
        source.fill(tex)
        expect(panel).to_have_attribute("data-preview", re.compile("done|error"))
        p.wait_for_timeout(150)
        assert preview.locator("a[href], img, script, iframe").count() == 0, tex
        preview.click()
    source.press("Escape")
    add_block(surface).type("/diagram")
    surface.get_by_role("option", name="Diagram: flowchart").click()
    for text in HOSTILE_DIAGRAMS:
        source.fill(text)
        expect(panel).to_have_attribute("data-preview", re.compile("done|error"))
        p.wait_for_timeout(200)
        assert preview.locator("svg, script, a, iframe").count() == 0, text
        if preview.locator("img").count():
            preview.locator("img").click()
    source.press("Escape")
    # a hostile document embedded: its card is sanitised and loads nothing
    add_block(surface).type("![[")
    surface.get_by_role("listbox", name="Embed").get_by_role("option", name="hostile.md").click()
    surface.get_by_role("listbox", name="Embed which part").get_by_role("option", name="Whole document").click()
    surface.locator("textarea.block-input").press("Escape")
    card = surface.locator(".kind-embed .embed-body")
    expect(card).to_contain_text("Note")
    assert card.locator("script, iframe, [onerror]").count() == 0
    card.get_by_text("click").click()  # a javascript: link is not a link any more; a click selects the block
    if card.locator("sup a").count():
        card.locator("sup a").first.click()  # the embedded footnote's link: selects the block, goes nowhere
    p.wait_for_timeout(300)
    assert w.dialogs == [] and network(w) == [], (w.dialogs, network(w))
    assert not [e for e in w.errors if "alert" in e]


@pytest.mark.browser
def test_an_r17_session(serve, open_page, project):
    """Every R17 tool on one page: code, maths and a diagram in the side editor, a footnote, a citation with a
    locator, an embed and a table of contents. Saved; the document compiles with no problem."""
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    panel = p.get_by_role("dialog", name="Side editor")
    source = panel.get_by_role("textbox", name="Source")
    # maths
    add_block(surface).type("$$")
    source.type("a^2 + b^2 = c^2")
    source.press("ControlOrMeta+Enter")
    expect(surface.locator(".mdq-math-display .katex")).to_be_visible()
    # a diagram
    add_block(surface, "c^2").type("/diagram")
    surface.get_by_role("option", name="Diagram: state").click()
    expect(panel).to_have_attribute("data-preview", "done")
    panel.get_by_role("button", name="Done").click()
    expect(surface.locator(".kind-code_fence img.mdq-diagram")).to_be_visible()
    # code
    surface.locator(".kind-paragraph", has_text="Some text.").hover()
    surface.locator(".kind-paragraph", has_text="Some text.").get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Code").click()
    panel.get_by_role("textbox", name="Language of the code").fill("python")
    source.fill("print('gate')")
    panel.get_by_role("button", name="Done").click()
    # a citation with a locator, then a footnote, in the first paragraph
    surface.locator(".kind-paragraph", has_text="Some text.").dblclick()
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(t.value.length, t.value.length)")
    box.type(" See [@kn")
    picker = surface.get_by_role("listbox", name="Cite")
    picker.get_by_role("textbox", name="Locator (page, chapter…)").fill("p. 7")
    picker.get_by_role("textbox", name="Locator (page, chapter…)").press("Enter")
    surface.get_by_role("button", name="Add a footnote").click()
    expect(box).to_have_value("Some text. See [@knuth84, p. 7] [^1]")  # a space after "]" (see DECISIONS)
    box.press("Escape")
    surface.get_by_role("button", name="Footnote 1").click()
    note = p.get_by_role("dialog", name="Footnote 1").get_by_role("textbox", name="Note of footnote 1")
    note.fill("The gate's note.")
    note.press("Enter")
    # an embed and a table of contents
    add_block(surface, "print('gate')").type("![[")
    surface.get_by_role("listbox", name="Embed").get_by_role("option", name="chapter.md").click()
    surface.get_by_role("listbox", name="Embed which part").get_by_role("option", name="Part two").click()
    surface.locator("textarea.block-input").press("Escape")
    expect(surface.locator(".kind-embed .embed-body")).to_contain_text("Two.")
    add_block(surface, "Two.").type("/toc")
    surface.get_by_role("option", name="Contents (TOC)").click()
    surface.locator("textarea.block-input").press("Escape")
    expect(surface.locator(".kind-toc li")).to_have_text(["Gate"])
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    text = (project / "index.md").read_text()
    assert "Some text. See [@knuth84, p. 7] [^1]" in text
    assert "```python\nprint('gate')\n```" in text and "$$\na^2 + b^2 = c^2\n$$" in text
    assert "```mermaid\nstateDiagram-v2" in text and "![[chapter.md#Part two]]" in text and "[[toc]]" in text
    assert text.endswith("[^1]: The gate's note.\n")
    # lock: the compiled document shows all of it, with no problem
    p.locator("#mdqr-lock").click()
    doc = p.locator("#mdqr-document")
    expect(doc).to_contain_text("(Knuth 1984, p. 7)")
    expect(doc).to_contain_text("The gate's note.")
    expect(doc).to_contain_text("Two.")
    expect(p.locator("#mdqr-problems")).to_be_hidden()
    assert w.errors == [] and network(w) == []

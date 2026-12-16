"""R16.6 Gate: the layout tools as a whole. No new route and no new writer (every tool is a change of the source
editor's text, saved by the version store); the CSP is unchanged; layout.js only rewrites lines (no network, no HTML);
callout blocks are sanitised like any block; and one session in a real browser lays out the rich sample with every
tool, the result compiling with mdq after each save."""
from __future__ import annotations

import re
import shutil
from html.parser import HTMLParser
from pathlib import Path

import pytest

from mdq_reader.api.security import SECURITY_HEADERS
from mdq_reader.host.mdq_adapter import compile_file, outline
from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src" / "mdq_reader"
STATIC = SRC / "static"


def test_the_csp_is_unchanged():
    assert SECURITY_HEADERS["Content-Security-Policy"] == (
        "default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' blob:; "
        "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def test_layout_js_only_rewrites_lines():
    layout = (STATIC / "layout.js").read_text(encoding="utf-8")
    for word in ("fetch(", "innerHTML", "insertAdjacentHTML", "document.", "window.", "eval(", "Function(", "import("):
        assert word not in layout, word
    blocks = (STATIC / "blocks.js").read_text(encoding="utf-8")
    # R17 (edited on purpose): footnote notes and embeds are server HTML too (test_r17_7_gate checks them)
    assert sorted(re.findall(r"innerHTML\s*=\s*([^;]+);", blocks)) == ["block.html", "got.html", "note.html"]


def test_no_new_route():
    app = (SRC / "api" / "app.py").read_text(encoding="utf-8")
    routes = re.findall(r'@app\.(?:get|post|put|delete)\("([^"]+)"', app)
    assert not [r for r in routes if "layout" in r or "column" in r or "callout" in r]


class _Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags: set[str] = set()
        self.attrs: set[str] = set()

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        self.attrs.update(name for name, _ in attrs)


HOSTILE = """> [!WARNING]
> <script>alert(1)</script><img src=x onerror=alert(1)>
> [click](javascript:alert(1))
>
> - <iframe src="https://example.org"></iframe>
"""


def test_a_hostile_callout_is_sanitised(tmp_path):
    (tmp_path / "index.md").write_text(HOSTILE)
    answer = client(tmp_path, "index.md").post("/api/blocks", json={"path": "index.md", "text": HOSTILE}).json()
    [block] = answer["blocks"]
    assert block["kind"] == "callout" and (block["start_line"], block["end_line"]) == (1, 5)
    found = _Tags()
    found.feed(block["html"])
    assert not found.tags & {"script", "iframe", "object", "embed", "style", "form"}
    assert not any(a.startswith("on") for a in found.attrs)
    assert 'href="javascript' not in block["html"]  # shown as text, never a link


# --- one session in a real browser ------------------------------------------------------------------------------


@pytest.fixture
def rich(tmp_path):
    shutil.copytree(REPO / "samples" / "07-rich", tmp_path / "rich")
    return tmp_path / "rich"


def saved(p, project, version):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text(f"Saved as Version {version}")
    text = (project / "index.mdq").read_text()
    assert outline(text)[1] is None
    outcome = compile_file(project, "index.mdq")
    assert outcome.markdown is not None, outcome.diagnostics
    return text


def heading(surface, name):
    h = surface.locator(".kind-heading").filter(has=surface.page.get_by_role("heading", name=name, exact=True))
    h.hover()
    return h


@pytest.mark.browser
def test_a_layout_session(serve, open_page, rich):
    from playwright.sync_api import expect
    w = open_page(serve(rich, "index.mdq"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Rich content tour")
    p.locator("#mdqr-lock").click()
    surface = p.locator("#mdqr-blocks")
    expect(surface.locator(".kind-callout")).to_have_count(5)  # one block per callout, the list one included
    p.locator("#mdqr-split").click()  # the compiled result beside the blocks

    # a callout's type; the preview follows
    tip = surface.locator(".kind-callout").nth(1)
    tip.click()
    tip.get_by_role("button", name="Caution callout").click()
    expect(p.locator("#mdqr-document .mdq-callout-caution")).to_have_count(2)

    # highlight a word in a paragraph
    para = surface.locator(".kind-paragraph", has_text="Everything MDQ can show")
    para.click()
    p.keyboard.press("Enter")
    box = surface.locator("textarea.block-input")
    box.evaluate("(t) => t.setSelectionRange(0, 10)")  # "Everything"
    box.press("ControlOrMeta+Shift+h")
    box.press("Escape")
    expect(surface.locator("mark", has_text="Everything")).to_be_visible()

    # rename the toggle; swap the columns
    title = surface.get_by_role("textbox", name="Toggle title")
    title.fill("When you open a file")
    title.press("Enter")
    expect(p.locator("#mdqr-document summary", has_text="When you open a file")).to_be_visible()
    second = surface.locator('[data-name="column"]').nth(1)
    second.locator(".container-label").click()
    second.get_by_role("button", name="Move the column left").click()
    expect(surface.locator('[data-name="column"]').first).to_contain_text("After")
    text = saved(p, rich, 1)
    assert "> [!CAUTION]\n> Highlights look" in text and "==Everything== MDQ" in text
    assert ':::details {title="When you open a file"}' in text
    assert text.index("### After") < text.index("### Before")

    # the Maths section in two columns, then moved up past Details and columns
    heading(surface, "Maths").get_by_role("button", name="Split the section into two columns").click()
    expect(surface.locator('[data-name="columns"]')).to_have_count(2)
    heading(surface, "Maths").get_by_role("button", name="Move the section up").click()
    expect(surface.locator(".kind-heading h2").nth(1)).to_have_text("Maths")
    text = saved(p, rich, 2)
    assert text.index("## Maths") < text.index("## Details and columns")

    # the page in two columns and back; undo once brings the two columns back
    surface.get_by_role("toolbar", name="Page layout").get_by_role("button", name="The page in 2 columns").click()
    expect(surface.locator(':scope > [data-name="columns"]')).to_have_count(1)
    saved(p, rich, 3)
    surface.get_by_role("toolbar", name="Page layout").get_by_role("button", name="The page in 1 column").click()
    expect(surface.locator(':scope > [data-name="columns"]')).to_have_count(2)  # the two that were there before
    p.keyboard.press("ControlOrMeta+z")
    expect(surface.locator(':scope > [data-name="columns"]')).to_have_count(1)
    p.keyboard.press("ControlOrMeta+Shift+z")
    text = saved(p, rich, 4)
    assert text.startswith("---\ntitle: Rich content tour\nbibliography: refs.json\n---\n# {{document.title}}\n\n==Everything==")

    # the callout with a list turns into a toggle
    important = surface.locator(".kind-callout", has_text="Callouts can hold lists")
    important.click()
    important.get_by_role("button", name="Turn into a toggle").click()
    expect(surface.locator(".kind-callout")).to_have_count(4)
    text = saved(p, rich, 5)
    assert ':::details {title="Important"}\nCallouts can hold lists:\n\n- one\n- two\n:::' in text
    assert w.errors == []

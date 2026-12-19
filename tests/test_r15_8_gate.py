"""R15.8 Gate: the block editor as a whole. The one new route keeps the reader's rules (token, Host check, nothing
written), the CSP is unchanged, block HTML is always sanitised (every sample document goes through /api/blocks), the
writers are unchanged (block edits are editor changes, saved by the version store), and one session in a real
browser edits a page block by block: type, insert, move, tick, a table cell, the live split, save, undo, lock, and
a package member."""
from __future__ import annotations

import io
import re
import shutil
import zipfile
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

DOC = """---
title: Diary
---
# {{document.title}}

Monday was quiet.

- [ ] water the plants
- [ ] call home

| Day | Steps |
| --- | ---: |
| Mon | 4000 |

Last line.
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def test_the_blocks_route_needs_the_token_and_the_right_host(project):
    app = create_app(project, "index.md", Guard(8765, TOKEN))
    body = {"path": "index.md", "text": DOC}
    assert TestClient(app, base_url="http://127.0.0.1:8765").post("/api/blocks", json=body).status_code == 401
    wrong = TestClient(app, base_url="http://evil.example:8765", headers={"X-MDQ-Token": TOKEN})
    assert wrong.post("/api/blocks", json=body).status_code == 400
    ok = client(project, "index.md").post("/api/blocks", json=body)
    assert ok.status_code == 200 and ok.json()["problem"] is None
    assert sorted(p.name for p in project.iterdir()) == ["index.md"]  # nothing was written


def test_the_csp_is_unchanged():
    assert SECURITY_HEADERS["Content-Security-Policy"] == (
        "default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' blob:; "
        "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def test_only_api_js_fetches_and_block_html_comes_only_from_the_server():
    for js in (SRC / "static").glob("*.js"):
        if js.name != "api.js":
            assert "fetch(" not in js.read_text(encoding="utf-8"), js.name
    blocks = (SRC / "static" / "blocks.js").read_text(encoding="utf-8")
    # R17 (edited on purpose): footnote notes and embeds are server HTML too (test_r17_7_gate checks them)
    assert sorted(re.findall(r"innerHTML\s*=\s*([^;]+);", blocks)) == ["block.html", "got.html", "note.html"]


def test_the_writers_are_unchanged():
    writers = {py.relative_to(SRC).as_posix() for py in SRC.rglob("*.py")
               if re.search(r"_write_atomic\(|os\.replace\(|\.write_bytes\(|\.write_text\(", py.read_text())}
    assert writers <= {"cli.py", "host/versions.py", "host/drafts.py", "host/files.py", "host/snapshots.py",
                       "host/userdir.py", "host/policy.py", "host/audit.py", "host/appearance.py",
                       "host/manage.py",  # R20.5: renamed files keep their versions
                       "host/package_history.py", "host/package_writer.py"}, writers


SAMPLE_DOCS = sorted(p for p in SAMPLES.rglob("*") if p.suffix in (".md", ".mdq") and p.is_file()
                     and not p.read_bytes().startswith((b"PK", b"age-encryption")))


class _Tags(HTMLParser):
    """Every tag and attribute name in some HTML (text, escaped or not, is not looked at)."""

    def __init__(self):
        super().__init__()
        self.tags: set[str] = set()
        self.attrs: set[str] = set()

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        self.attrs.update(name for name, _ in attrs)


@pytest.mark.parametrize("path", SAMPLE_DOCS, ids=lambda p: p.relative_to(SAMPLES).as_posix())
def test_every_sample_document_has_safe_blocks(path):
    c = client(path.parent, path.name)
    text = path.read_text(encoding="utf-8", errors="replace")
    answer = c.post("/api/blocks", json={"path": path.name, "text": text}).json()
    assert answer["problem"] is None or answer["blocks"] == []
    for block in answer["blocks"]:
        found = _Tags()
        found.feed(block["html"] or "")
        assert not found.tags & {"script", "iframe", "object", "embed", "style", "form"}, (path, block["id"])
        assert not any(a.startswith("on") for a in found.attrs), (path, block["id"], found.attrs)
        assert 1 <= block["start_line"] <= block["end_line"]


# --- one session in a real browser ------------------------------------------------------------------------------

@pytest.mark.browser
def test_a_block_editing_session(serve, open_page, project):
    from playwright.sync_api import expect
    shutil.copy(SAMPLES / "10-packages" / "report.mdq", project / "report.mdq")
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("Diary")
    p.locator("#mdqr-lock").click()  # Rendered, unlocked: the blocks
    surface = p.locator("#mdqr-blocks")
    expect(surface.locator("[data-mdq-block]").first).to_be_visible()
    p.locator("#mdqr-split").click()  # the compiled result beside them
    expect(p.locator("#mdqr-document h1")).to_have_text("Diary")
    expect(surface.locator("h1")).to_have_text("{{document.title}}")  # the blocks are what is written

    # type in a paragraph; the preview follows
    surface.locator("[data-mdq-block]", has_text="Monday").dblclick()
    # R17.8 (edited on purpose): a double click selects the word (R16.10) and End does not move a text box's caret
    # on a Mac, so the caret is put at the end directly
    surface.locator("textarea.block-input").evaluate("(t) => t.setSelectionRange(t.value.length, t.value.length)")
    p.keyboard.type(" Tuesday too.")
    expect(p.locator("#mdqr-document")).to_contain_text("Monday was quiet. Tuesday too.")
    p.keyboard.press("Escape")

    # insert a heading with "/" after it, then move it above the paragraph
    surface.locator("[data-mdq-block]", has_text="Monday").hover()
    surface.locator("[data-mdq-block]", has_text="Monday").get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Text").click()
    p.keyboard.type("/h2")
    p.keyboard.press("Enter")
    p.keyboard.type("Week")
    p.keyboard.press("Escape")
    expect(surface.locator("h2")).to_have_text("Week")
    p.keyboard.press("Alt+Shift+ArrowUp")

    # tick a box, change a table cell
    surface.locator("input.task-list-item-checkbox").first.click()
    expect(surface.locator("input.task-list-item-checkbox").first).to_be_checked()
    surface.locator("td", has_text="4000").dblclick()
    p.keyboard.type("4500")
    p.keyboard.press("Enter")
    expect(p.locator("#mdqr-document td", has_text="4500")).to_be_visible()

    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    saved = (project / "index.md").read_text()
    assert saved == ("---\ntitle: Diary\n---\n# {{document.title}}\n\n## Week\n\nMonday was quiet. Tuesday too.\n\n"
                     "- [x] water the plants\n- [ ] call home\n\n| Day | Steps |\n| --- | ----: |\n| Mon | 4500  |\n\n"
                     "Last line.\n")

    # undo after the save: unsaved again; lock: the document as saved
    p.keyboard.press("ControlOrMeta+z")
    expect(p.locator("#mdqr-edit")).to_have_class("edit dirty")
    p.keyboard.press("ControlOrMeta+Shift+z")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-edit")).to_be_hidden()
    expect(p.locator("#mdqr-document h2")).to_have_text("Week")

    # a package member, edited as blocks and saved into its package
    p.locator('#mdqr-tree li[data-path="report.mdq"] .file').click()
    expect(p.locator("#mdqr-document h1").first).to_be_visible()
    p.locator("#mdqr-lock").click()
    expect(surface.locator("[data-mdq-block]").first).to_be_visible()
    surface.get_by_role("button", name="Add a block at the end").click()
    surface.get_by_role("option", name="Text").click()
    p.keyboard.type("Added on the blocks.")
    p.keyboard.press("Escape")
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    member = zipfile.ZipFile(io.BytesIO((project / "report.mdq").read_bytes())).read("document.md").decode()
    assert member.endswith("\n\nAdded on the blocks.\n")
    assert w.errors == []

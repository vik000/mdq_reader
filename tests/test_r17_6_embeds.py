"""R17.6 Embeds and table of contents. `/embed` (or `![[` typed) picks a document of the project, then a heading (or
the whole document), and writes `![[doc#Heading]]` relative to the document. On the surface an embed is a read-only
card showing the embedded text, with Open, Change heading and Unembed (the section's exact text copied in, one
change). `/toc` writes `[[toc]]`, a card listing the document's headings. `POST /api/embed` gives a document's
headings and a section's exact source: the same section mdq's compile embeds."""
from __future__ import annotations

import re

import mdq
import pytest

INDEX = """# Notes

Some text.
"""

CHAPTER = """---
title: Chapter
---

# Chapter

Opening.

## The *Intro* part

Intro body with $x^2$.

### Detail

Deeper.

## Next

Last words.
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(INDEX)
    (tmp_path / "chapters").mkdir()
    (tmp_path / "chapters" / "b.md").write_text(CHAPTER)
    return tmp_path


@pytest.fixture
def client(project):
    from fastapi.testclient import TestClient

    from mdq_reader.api.app import create_app
    from mdq_reader.api.security import Guard
    token = "t" * 43
    app = create_app(project, "index.md", Guard(8765, token))
    return TestClient(app, base_url="http://127.0.0.1:8765", headers={"X-MDQ-Token": token})


def test_headings_and_sections(client, project):
    r = client.post("/api/embed", json={"path": "chapters/b.md"})
    assert r.status_code == 200, r.text
    got = r.json()
    assert [(h["level"], h["title"], h["anchor"]) for h in got["headings"]] == [
        (1, "Chapter", "chapter"), (2, "The Intro part", "the-intro-part"), (3, "Detail", "detail"), (2, "Next", "next")]
    assert got["text"] == CHAPTER.split("---\n\n", 1)[1].rstrip("\n")  # the whole document, no front matter
    for heading in ["Chapter", "The Intro part", "Detail", "Next"]:
        got = client.post("/api/embed", json={"path": "chapters/b.md", "heading": heading}).json()
        assert got["problem"] is None
        # the same section mdq embeds, and exactly as the file has it
        (project / "probe.md").write_text(f"![[chapters/b.md#{heading}]]\n")
        compiled = mdq.compile("probe.md", mdq.DirectoryFS(project), profile="rich").markdown
        assert compiled.strip() == got["text"].strip(), heading
        assert got["text"] in CHAPTER
    got = client.post("/api/embed", json={"path": "chapters/b.md", "heading": "The Intro part"}).json()
    assert got["text"].startswith("## The *Intro* part") and got["text"].endswith("Deeper.")
    assert "<em>Intro</em>" in got["html"] and 'class="mdq-math"' in got["html"]


def test_embed_problems(client):
    got = client.post("/api/embed", json={"path": "chapters/b.md", "heading": "Nope"}).json()
    assert got["text"] is None and got["problem"]["code"] == "MDQ_READER_NO_HEADING"
    got = client.post("/api/embed", json={"path": "../outside.md"}).json()
    assert got["text"] is None and got["problem"] is not None
    got = client.post("/api/embed", json={"path": "missing.md"}).json()
    assert got["text"] is None and got["problem"] is not None
    assert client.post("/api/embed", json={"path": "index.md", "x": 1}).status_code in (400, 422)


def test_blocks_name_embeds_and_tocs(client):
    text = "# A\n\n![[chapters/b.md#Next]]\n\n[[toc]]\n\nText ![[x.md]] inline.\n"
    blocks = client.post("/api/blocks", json={"path": "index.md", "text": text}).json()["blocks"]
    assert [(b["kind"], b["name"]) for b in blocks] == [("heading", None), ("embed", "chapters/b.md#Next"),
                                                        ("toc", None), ("paragraph", None)]


def js(p, name, *args):
    return p.evaluate("([n, a]) => import('/static/blocks.js').then((m) => m[n](...a))", [name, list(args)])


@pytest.mark.browser
def test_paths_and_targets(serve, open_page, project):
    p = open_page(serve(project, "index.md")).page
    assert js(p, "resolvePath", "index.md", "chapters/b.md") == "chapters/b.md"
    assert js(p, "resolvePath", "notes/a.md", "../chapters/b.md") == "chapters/b.md"
    assert js(p, "resolvePath", "notes/a.md", "./c.md") == "notes/c.md"
    assert js(p, "resolvePath", "a.md", "../b.md") is None  # outside the project
    assert js(p, "embedTarget", "b.md#The Intro part") == {"file": "b.md", "heading": "The Intro part"}
    assert js(p, "embedTarget", "b.md") == {"file": "b.md", "heading": None}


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


def new_text_block(surface):
    block = surface.locator(".kind-paragraph", has_text="Some text.")
    block.hover()
    block.get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Text").click()
    return surface.locator("textarea.block-input")


@pytest.mark.browser
def test_embed_a_heading_then_change_and_unembed(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    new_text_block(surface).type("/embed")
    surface.get_by_role("option", name="Embed").click()
    docs = surface.get_by_role("listbox", name="Embed")
    docs.get_by_role("option", name="chapters/b.md").click()
    parts = surface.get_by_role("listbox", name="Embed which part")
    expect(parts.get_by_role("option")).to_have_count(5)  # the whole document and four headings
    parts.get_by_role("option", name="The Intro part").click()
    box = surface.locator("textarea.block-input")
    expect(box).to_have_value("![[chapters/b.md#The Intro part]]")
    box.press("Escape")
    card = surface.locator(".kind-embed .embed-card")
    expect(card).to_contain_text("Embedded: chapters/b.md › The Intro part")
    expect(card.locator(".embed-body")).to_contain_text("Deeper.")
    expect(card.locator(".embed-body .katex")).to_be_visible()
    assert save(p, project) == INDEX + "\n![[chapters/b.md#The Intro part]]\n"
    expect(p.locator("#mdqr-problems")).to_be_hidden()  # mdq embeds it too
    # Change heading rewrites the line
    card.get_by_role("button", name="Embed another heading of this document").click()
    surface.get_by_role("listbox", name="Embed which part").get_by_role("option", name="Next").click()
    expect(surface.locator(".kind-embed .embed-body")).to_contain_text("Last words.")
    assert save(p, project, 2) == INDEX + "\n![[chapters/b.md#Next]]\n"
    # Unembed copies the exact text in, in one change
    surface.locator(".kind-embed").get_by_role("button", name="Put the embedded text here instead (a copy)").click()
    expect(surface.locator(".kind-embed")).to_have_count(0)
    expect(p.locator("#mdqr-status")).to_contain_text("relative to chapters")
    assert save(p, project, 3) == INDEX + "\n## Next\n\nLast words.\n"
    surface.focus()
    p.keyboard.press("ControlOrMeta+z")
    expect(surface.locator(".kind-embed")).to_have_count(1)
    assert w.errors == []


@pytest.mark.browser
def test_open_follows_the_embed(serve, open_page, project):
    from playwright.sync_api import expect
    (project / "index.md").write_text(INDEX + "\n![[chapters/b.md#Next]]\n")
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-embed").get_by_role("button", name="Open the embedded document").click()
    expect(p.locator("#mdqr-path")).to_have_text(re.compile("chapters/b.md"))
    assert w.errors == []


@pytest.mark.browser
def test_a_missing_embed_and_the_toc(serve, open_page, project):
    from playwright.sync_api import expect
    (project / "index.md").write_text(INDEX + "\n## Part two\n\n![[chapters/b.md#Gone]]\n")
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-problems")).to_contain_text("Gone")  # mdq: no such heading
    p.locator("#mdqr-lock").click()
    surface = p.locator("#mdqr-blocks")
    expect(surface.locator(".embed-card.missing")).to_contain_text("has no heading")
    new_text_block(surface).type("/toc")
    surface.get_by_role("option", name="Table of contents").click()
    surface.locator("textarea.block-input").press("Escape")
    toc = surface.locator(".kind-toc .toc-list li")
    expect(toc).to_have_text(["Notes", "Part two"])
    text = (project / "index.md").read_text()
    assert text == INDEX + "\n## Part two\n\n![[chapters/b.md#Gone]]\n"  # not saved yet
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text("Saved as Version 1")
    assert "Some text.\n\n[[toc]]\n" in (project / "index.md").read_text()
    assert w.errors == []

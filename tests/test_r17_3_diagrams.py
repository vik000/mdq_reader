"""R17.3 Diagrams. `/diagram` offers a flowchart, a sequence and a state template; each opens the side editor, whose
preview is the page's own Mermaid (strict security, drawn as an image). The side editor's template buttons start
again from a template. A diagram that does not parse shows Mermaid's message (the last good picture stays, dimmed)
and is still written. A hostile diagram (click handlers, javascript: links, HTML labels, its own init directive)
draws as an inert image: no dialog, no script, nothing from the network."""
from __future__ import annotations

import re

import pytest

DOC = """# Notes

Some text.
"""

HOSTILE = [
    "flowchart LR\n  A --> B\n  click A call alert(1)",
    'flowchart LR\n  A --> B\n  click B href "javascript:alert(2)"',
    "flowchart LR\n  A[\"<img src=x onerror=alert(3)>\"] --> B",
    '%%{init: {"securityLevel": "loose", "startOnLoad": true}}%%\nflowchart LR\n  A --> B\n  click A call alert(4)',
    'flowchart LR\n  A["<a href=\'http://example.com/x\'>link</a>"] --> B["<script>alert(5)</script>"]',
    "sequenceDiagram\n  A->>B: <img src='http://example.com/y.png'>",
]


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def network(w):
    return [u for u in w.foreign if not u.startswith("blob:http://127.0.0.1:")]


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
def test_every_template_draws(serve, open_page, project):
    w = open_page(serve(project, "index.md"))
    p = w.page
    templates = p.evaluate("import('/static/blocks.js').then((m) => m.DIAGRAMS)")
    assert set(templates) == {"flowchart", "sequence", "state"}
    for name, text in templates.items():
        url = p.evaluate("(t) => import('/static/rich.js').then((m) => m.previewDiagram(t))", text)
        assert url.startswith("blob:"), name
    assert w.errors == [] and network(w) == []


@pytest.mark.browser
def test_slash_diagram_and_start_again(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    new_text_block(surface).type("/diagram")
    expect(surface.get_by_role("option", name=re.compile("^Diagram: "))).to_have_count(3)
    surface.get_by_role("option", name="Diagram: sequence").click()
    panel = p.get_by_role("dialog", name="Side editor")
    expect(panel).to_have_attribute("data-kind", "diagram")
    source = panel.get_by_role("textbox", name="Source")
    expect(source).to_have_value(re.compile("^sequenceDiagram"))
    expect(panel.locator(".side-preview img.mdq-diagram")).to_be_visible()
    expect(panel).to_have_attribute("data-preview", "done")
    panel.get_by_role("button", name="Start again from a state diagram").click()
    expect(source).to_have_value(re.compile("^stateDiagram-v2"))
    expect(panel).to_have_attribute("data-preview", "done")
    panel.get_by_role("button", name="Done").click()
    expect(surface.locator(".kind-code_fence img.mdq-diagram")).to_be_visible()
    text = save(p, project)
    assert text.startswith(DOC + "\n```mermaid\nstateDiagram-v2\n") and text.endswith("Done --> [*]\n```\n")
    assert w.errors == [] and network(w) == []


@pytest.mark.browser
def test_a_broken_diagram_keeps_the_last_picture(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    new_text_block(surface).type("/diagram")
    surface.get_by_role("option", name="Diagram: flowchart").click()
    panel = p.get_by_role("dialog", name="Side editor")
    expect(panel).to_have_attribute("data-preview", "done")
    panel.get_by_role("textbox", name="Source").fill("flowchart LR\n  A --> ")
    expect(panel).to_have_attribute("data-preview", "error")
    expect(panel.locator(".side-error")).not_to_be_empty()
    expect(panel.locator(".side-preview")).to_have_class(re.compile("stale"))
    expect(panel.locator(".side-preview img.mdq-diagram")).to_have_count(1)
    panel.get_by_role("button", name="Done").click()
    assert save(p, project) == DOC + "\n```mermaid\nflowchart LR\n  A --> \n```\n"  # written as typed
    assert w.errors == []


@pytest.mark.browser
def test_hostile_diagrams_are_inert(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    new_text_block(surface).type("/diagram")
    surface.get_by_role("option", name="Diagram: flowchart").click()
    panel = p.get_by_role("dialog", name="Side editor")
    source = panel.get_by_role("textbox", name="Source")
    for text in HOSTILE:
        source.fill(text)
        expect(panel).to_have_attribute("data-preview", re.compile("done|error"))
        p.wait_for_timeout(200)
        # the preview is a picture (or nothing): no SVG, script, link or frame in the page
        assert panel.locator(".side-preview svg, .side-preview script, .side-preview a, .side-preview iframe").count() == 0
        img = panel.locator(".side-preview img")
        if img.count():
            assert img.get_attribute("src").startswith("blob:")
            img.click()  # a click on the picture runs nothing
    source.press("Escape")
    assert w.dialogs == [] and network(w) == []
    assert not [e for e in w.errors if "alert" in e]

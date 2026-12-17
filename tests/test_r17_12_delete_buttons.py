"""R17.12 Delete buttons on the helper panels and cards (Victor): a click on a block opens it for editing, so deleting
it was hard. The side editor has Delete block, an embed's and a table of contents' cards have Delete, a footnote's
note has Delete footnote (its number and its note). Each is one change: Cmd+Z brings it back."""
from __future__ import annotations

import pytest

DOC = ("# Notes\n\n[[toc]]\n\nSome text.[^1]\n\n```python\nprint('hi')\n```\n\n![[other.md]]\n\nEnd.\n\n"
       "[^1]: A note.\n")


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    (tmp_path / "other.md").write_text("## Other\n\nElsewhere.\n")
    return tmp_path


def unlock(p):
    from playwright.sync_api import expect
    expect(p.locator("#mdqr-document h1").first).to_have_text("Notes")
    p.locator("#mdqr-lock").click()
    expect(p.locator("#mdqr-blocks [data-mdq-block]").first).to_be_visible()
    return p.locator("#mdqr-blocks")


def save(p, project, version=1):
    from playwright.sync_api import expect
    p.keyboard.press("ControlOrMeta+s")
    expect(p.locator("#mdqr-status")).to_have_text(f"Saved as Version {version}")
    return (project / "index.md").read_text()


@pytest.mark.browser
def test_delete_a_block_from_the_side_editor(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-code_fence").dblclick()
    panel = p.get_by_role("dialog", name="Side editor")
    panel.get_by_role("button", name="Delete block").click()
    expect(panel).to_have_count(0)
    expect(surface.locator(".kind-code_fence")).to_have_count(0)
    p.locator("#mdqr-blocks").focus()
    p.keyboard.press("ControlOrMeta+z")
    expect(surface.locator(".kind-code_fence")).to_have_count(1)  # one change
    p.keyboard.press("ControlOrMeta+Shift+z")
    expect(surface.locator(".kind-code_fence")).to_have_count(0)
    text = save(p, project)
    assert "print" not in text and "Some text.[^1]\n\n![[other.md]]" in text
    assert w.errors == []


@pytest.mark.browser
def test_a_new_block_has_no_delete(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    end = surface.locator(".kind-paragraph", has_text="End.")
    end.hover()
    end.get_by_role("button", name="Insert a block below").click()
    surface.get_by_role("option", name="Code").click()
    panel = p.get_by_role("dialog", name="Side editor")
    expect(panel).to_be_visible()
    expect(panel.get_by_role("button", name="Delete block")).to_be_hidden()
    p.keyboard.press("Escape")
    assert w.errors == []


@pytest.mark.browser
def test_delete_an_embed_and_a_toc(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.locator(".kind-embed").get_by_role("button", name="Delete this embed").click()
    expect(surface.locator(".kind-embed")).to_have_count(0)
    surface.locator(".kind-toc").get_by_role("button", name="Delete this table of contents").click()
    expect(surface.locator(".kind-toc")).to_have_count(0)
    text = save(p, project)
    assert text == "# Notes\n\nSome text.[^1]\n\n```python\nprint('hi')\n```\n\nEnd.\n\n[^1]: A note.\n"
    assert w.errors == []


@pytest.mark.browser
def test_delete_a_footnote_from_its_note(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    surface = unlock(p)
    surface.get_by_role("button", name="Footnote 1").click()
    p.get_by_role("dialog", name="Footnote 1").get_by_role("button", name="Delete footnote").click()
    expect(surface.locator(".fn-ref")).to_have_count(0)
    expect(surface.locator(".kind-footnote")).to_have_count(0)
    expect(p.locator(".fn-offer")).to_have_count(0)  # nothing left to offer
    text = save(p, project)
    assert "[^1]" not in text and text.endswith("End.\n")
    assert "Some text.\n" in text
    assert w.errors == []

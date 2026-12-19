"""R14.8 View modes: a segmented view switch in the middle of the top bar (Rendered | MD native | Source; "Plain" is
now "MD native"), an edit lock and a split view.

- Unlocked = editing. Until the block editor (R15) only the source is edited: alone (Source) or split, beside the
  rendered page. Unlocking from a rendered view therefore opens the split.
- Split = the source on the left (editable or read-only, by the lock) and the rendered page on the right, rendered
  as the switch says (Rendered or MD native).
- Locking keeps the layout: the source stays, read-only."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "src" / "mdq_reader" / "static"

DOC = "---\ntitle: Notes\n---\n# {{document.title}}\n\n> [!NOTE]\n> A callout.\n"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "index.md").write_text(DOC)
    return tmp_path


def editor(page):
    return page.locator("#mdqr-editor .cm-content")


# --- the markup -------------------------------------------------------------------------------------------------

def test_the_switch_names_md_native_not_plain():
    html = (STATIC / "index.html").read_text()
    bar = html[html.index('<header class="bar">'): html.index("</header>")]
    picks = re.findall(r'data-pick="([^"]+)"[^>]*>([^<]+)</button>', bar)
    assert picks == [("rendered", "Rendered"), ("plain", "MD native"), ("source", "Source")]
    assert "Plain" not in bar


def test_the_switch_uses_only_theme_colours():
    css = (STATIC / "app.css").read_text()
    block = css[css.index("/* R14.8: the view switch"): css.index("/* the edit lock")]
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b|rgba?\(", block)  # colours come from theme.css
    theme = (STATIC / "theme.css").read_text()
    assert theme.count("--seg-thumb:") == 2  # light and dark


# --- in the browser --------------------------------------------------------------------------------------------

@pytest.mark.browser
def test_the_switch_is_centred(serve, open_page, project):
    w = open_page(serve(project, "index.md"))
    p = w.page
    box = p.locator("#mdqr-view").bounding_box()
    width = p.evaluate("window.innerWidth")
    centre = box["x"] + box["width"] / 2
    assert abs(centre - width / 2) < 80  # the lock and split icons sit beside it, inside the middle column
    pressed = p.locator("#mdqr-view button[aria-pressed=true]")
    expect_text(pressed, "Rendered")
    assert w.errors == []


def expect_text(locator, text):
    from playwright.sync_api import expect
    expect(locator).to_have_text(text)


@pytest.mark.browser
def test_md_native_shows_the_fallbacks(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    expect(p.locator("#mdqr-document .mdq-callout, #mdqr-document .markdown-alert").first).to_be_visible()
    p.get_by_role("button", name="MD native").click()
    expect(p.locator("#mdqr-view")).to_have_attribute("data-view", "plain")
    expect(p.locator("#mdqr-document strong", has_text="Note")).to_be_visible()  # the callout's fallback
    assert w.errors == []


@pytest.mark.browser
def test_unlocking_source_edits_it_alone(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.get_by_role("button", name="Source", exact=True).click()
    expect(p.locator("#mdqr-source")).to_be_visible()
    p.locator("#mdqr-lock").click()
    expect(editor(p)).to_be_visible()
    expect(p.locator("#mdqr-document")).to_be_hidden()  # one pane: the editor
    expect(p.locator("#mdqr-view")).to_have_attribute("data-view", "source")
    expect(p.locator("#mdqr-split")).to_have_attribute("aria-pressed", "false")

    p.keyboard.press("Escape")  # leave the editor's focus
    p.locator("#mdqr-lock").click()  # lock: the source stays, read-only
    expect(p.locator("#mdqr-edit")).to_be_hidden()
    expect(p.locator("#mdqr-source")).to_be_visible()
    expect(p.locator("#mdqr-document")).to_be_hidden()
    assert w.errors == []


@pytest.mark.skip(reason="R15.1 (edited on purpose): unlocking a rendered view now edits it as blocks; "
                         "see tests/test_r15_1_block_surface.py")
@pytest.mark.browser
def test_unlocking_a_rendered_view_opens_the_split(serve, open_page, project):
    # R14.10: the switch names the left pane, so it shows Source; picking a rendered view closes the editor
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.locator("#mdqr-lock").click()
    expect(editor(p)).to_be_visible()
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")
    expect(p.locator("#mdqr-split")).to_have_attribute("aria-pressed", "true")
    expect(p.locator("#mdqr-view")).to_have_attribute("data-view", "source")
    expect(p.locator("#mdqr-lock")).to_have_attribute("title", re.compile("block editor"))

    p.get_by_role("button", name="MD native").click()  # a rendered view alone: not editable yet
    expect(p.locator("#mdqr-view")).to_have_attribute("data-view", "plain")
    expect(p.locator("#mdqr-edit")).to_be_hidden()
    expect(p.locator("#mdqr-lock")).to_have_attribute("aria-pressed", "false")
    expect(p.locator("#mdqr-document strong", has_text="Note")).to_be_visible()
    assert w.errors == []


@pytest.mark.browser
def test_a_locked_split_shows_the_source_read_only(serve, open_page, project):
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.keyboard.press("2")
    expect(p.locator("#mdqr-source")).to_be_visible()
    expect(p.locator("#mdqr-source-text")).to_contain_text("[!NOTE]")
    expect(p.locator("#mdqr-document h1")).to_have_text("Notes")  # beside it
    expect(p.locator("#mdqr-lock")).to_have_attribute("aria-pressed", "false")
    src, doc = p.locator("#mdqr-source").bounding_box(), p.locator("#mdqr-document").bounding_box()
    assert src["x"] + src["width"] <= doc["x"] + 1  # side by side

    p.locator("#mdqr-lock").click()  # unlock: the editor takes the source's place
    expect(editor(p)).to_be_visible()
    expect(p.locator("#mdqr-source")).to_be_hidden()
    expect(p.locator("#mdqr-document h1")).to_be_visible()
    editor(p).click()
    p.keyboard.press("ControlOrMeta+End")
    p.keyboard.type("\nAdded line.")
    expect(p.locator("#mdqr-document")).to_contain_text("Added line.")  # the live preview on the right

    p.locator("#mdqr-split").click()  # split off while editing: the editor alone
    expect(p.locator("#mdqr-document")).to_be_hidden()
    expect(editor(p)).to_be_visible()
    assert w.errors == []


@pytest.mark.browser
def test_split_off_when_locked_keeps_the_source(serve, open_page, project):
    # R14.10: split only adds or hides the rendered page; the switch's Source stays
    from playwright.sync_api import expect
    w = open_page(serve(project, "index.md"))
    p = w.page
    p.locator("#mdqr-split").click()
    expect(p.locator("#mdqr-source")).to_be_visible()
    expect(p.locator("#mdqr-view")).to_have_attribute("data-view", "source")
    p.locator("#mdqr-split").click()
    expect(p.locator("#mdqr-source")).to_be_visible()
    expect(p.locator("#mdqr-document")).to_be_hidden()
    p.get_by_role("button", name="Rendered").click()
    expect(p.locator("#mdqr-source")).to_be_hidden()
    expect(p.locator("#mdqr-document h1")).to_be_visible()
    assert w.errors == []

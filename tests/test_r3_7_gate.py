"""R3.7, the R3 gate: the rich renderer and the plain-Markdown fallback both pass the shared fixtures, and maths
and Mermaid never run as trusted code. Browser tests run in Chromium and WebKit (like R1.6 and R2.6)."""
import re
from pathlib import Path

import pytest

import r3_fixtures
from mdq_reader.check import check_project
from mdq_reader.cli import main
from mdq_reader.host.mdq_adapter import compile_file, rich_profile_supported
from mdq_reader.render.html import render

SAMPLES = Path(__file__).parents[1] / "samples"
FIXTURES = r3_fixtures.load()
RICH_SAMPLES = [("07-rich", "index.mdq"), ("03-field-notes", "notes.mdq")]

# Mermaid measures each diagram in the page for a moment; the CSP refuses its <style> (and, for a hostile label,
# an event handler) there. These refusals are the defence working, not errors (DECISIONS.md R3.6).
CSP_REFUSALS = ("Applying inline style violates", "Executing inline event handler violates")


def test_every_feature_has_fixtures():
    files = {f.file for f in FIXTURES}
    for n in range(1, 7):
        assert any(name.startswith(f"r3_{n}_") for name in files), f"R3.{n} has no shared fixture"


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda f: f.file)
def test_both_renderers_pass_the_shared_fixtures(fixture):
    r3_fixtures.check(fixture)


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda f: f.file)
def test_plain_fallback_is_plain_markdown(fixture):
    """In plain mode mdq leaves no rich syntax: what is left is CommonMark/GFM (maths keeps its `$`, as in gfm)."""
    md = compile_file(r3_fixtures.ROOT, fixture.file, rich=False).markdown
    assert not re.search(r"^:{3,}[A-Za-z]", md, re.MULTILINE)  # no container fence (a `:::` code line is fine)
    assert not re.search(r"^>\s*\[!", md, re.MULTILINE)  # no callout marker
    assert not re.search(r"==[^\s=][^=]*==", md)  # no highlight (a lonely `==` is fine)


def test_the_rich_profile_is_in_use():
    # The gate is meant for an mdq with the `rich` export profile (mdq E5.5); pinned in pyproject.toml.
    assert rich_profile_supported()


@pytest.mark.parametrize("sample,entry", RICH_SAMPLES)
def test_rich_samples_have_no_problems(sample, entry):
    results = check_project(SAMPLES / sample, entry)
    assert results and not any(results.values()), results


@pytest.mark.parametrize("sample,entry", RICH_SAMPLES)
@pytest.mark.parametrize("rich", [True, False])
def test_rich_samples_are_safe_in_both_modes(sample, entry, rich):
    html = render(compile_file(SAMPLES / sample, entry, rich=rich).markdown, document=entry, rich=rich)
    assert r3_fixtures.unsafe_markup(html) == []


def test_hostile_rich_sample_leaves_the_server_as_text():
    html = render(compile_file(SAMPLES / "05-problems", "hostile-rich.md").markdown, document="hostile-rich.md",
                  rich=True)
    assert r3_fixtures.unsafe_markup(html) == []
    assert html.count('class="mdq-math"') == 3 and html.count('class="mdq-mermaid"') == 2


def test_standalone_page_has_rich_styles_and_no_scripts(tmp_path):
    out = tmp_path / "tour.html"
    assert main(["render", str(SAMPLES / "07-rich" / "index.mdq"), "-o", str(out)]) == 0
    page = out.read_text()
    assert ".mdq-callout" in page and 'class="mdq-callout mdq-callout-note"' in page
    assert "<script" not in page and "script-src" not in page  # CSP default-src 'none': nothing runs


# --- in a real browser -------------------------------------------------------------------------------------


def real_errors(w):
    return [e for e in w.errors if not e.startswith(CSP_REFUSALS)]


def foreign(w):
    return [u for u in w.foreign if not u.startswith("blob:http://127.0.0.1:")]


@pytest.mark.browser
def test_rich_tour_in_the_browser(serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(SAMPLES / "07-rich", "index.mdq"))
    page = w.page
    doc = page.locator("#mdqr-document")
    expect(doc).to_have_attribute("data-rich", "done", timeout=20000)
    expect(doc.locator(".mdq-callout")).to_have_count(5)
    expect(doc.locator("mark")).to_have_count(2)
    expect(doc.locator(".mdq-math .katex")).to_have_count(3)
    expect(doc.locator("img.mdq-diagram")).to_have_count(2)
    expect(doc.locator(".mdq-ext")).to_have_attribute("data-mdq-ext", "acme.chart")
    expect(doc.locator(".footnotes li")).to_have_count(1)
    expect(doc.get_by_text("(Gruber 2004)", exact=False)).to_be_visible()
    expect(doc.get_by_text("never shown")).to_have_count(0)

    # columns sit side by side
    left, right = (doc.locator(".mdq-column").nth(i).bounding_box() for i in range(2))
    assert left and right and right["x"] > left["x"] + left["width"] - 1 and abs(left["y"] - right["y"]) < 2

    # details open and close
    details = doc.locator("details.mdq-details")
    expect(details.locator("ol")).not_to_be_visible()
    details.locator("summary").click()
    expect(details.locator("ol")).to_be_visible()

    # Plain: mdq's fallbacks, no typesetting
    page.keyboard.press("p")
    expect(page.locator("#mdqr-view")).to_have_attribute("data-view", "plain")  # R11.2
    expect(doc.locator(".mdq-callout, .katex, img.mdq-diagram, details, mark")).to_have_count(0)
    expect(doc.locator("h3", has_text="What happens when you open a file")).to_be_visible()
    expect(doc.locator("pre code", has_text="sequenceDiagram")).to_be_visible()
    page.keyboard.press("p")
    expect(doc.locator("img.mdq-diagram")).to_have_count(2)
    assert real_errors(w) == [] and foreign(w) == [] and w.dialogs == []


@pytest.mark.browser
@pytest.mark.security
def test_hostile_rich_sample_is_inert(serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(SAMPLES / "05-problems", "hostile-rich.md"))
    doc = w.page.locator("#mdqr-document")
    expect(doc).to_have_attribute("data-rich", "done", timeout=20000)
    assert doc.locator("a, script, iframe, svg, [onclick], [onerror]").count() == 0
    assert doc.locator("img:not(.mdq-diagram)").count() == 0
    doc.locator(".mdq-callout").click()
    for i in range(doc.locator("img.mdq-diagram").count()):
        doc.locator("img.mdq-diagram").nth(i).click()
    w.page.wait_for_timeout(300)
    assert w.dialogs == [] and foreign(w) == [] and real_errors(w) == []

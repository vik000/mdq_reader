"""R4.9: Mermaid diagrams draw without a single CSP refusal, in Chromium and WebKit, and the CSP stays as strict.

Mermaid used to create a <style> in the page while measuring each diagram; the page's CSP (no 'unsafe-inline'
styles) refused it. Chromium logged that quietly enough for R3's tests to allow it, but WebKit reports it as
"Refused to apply a stylesheet...". Now the page never creates that <style> at all, and the diagram's CSS is put
back into the image's own SVG <style> (DECISIONS.md R4.9)."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

import r3_fixtures
from mdq_reader.api.security import SECURITY_HEADERS

SAMPLES = Path(__file__).parents[1] / "samples"
STATIC = Path(__file__).parents[1] / "src" / "mdq_reader" / "static"
SVG = "{http://www.w3.org/2000/svg}"

DIAGRAM_DOCS = [
    (SAMPLES / "07-rich", "index.mdq", 2),
    (SAMPLES / "05-problems", "hostile-rich.md", None),
    (r3_fixtures.ROOT, "r3_6_mermaid.mdq", 2),
]

# Keeps every blob the page makes, so the test can read the diagram images' SVG (the CSP blocks fetching them).
KEEP_BLOBS = """
(() => {
  const make = URL.createObjectURL;
  window.__mdqrBlobs = [];
  URL.createObjectURL = function (blob) { window.__mdqrBlobs.push(blob); return make.call(URL, blob); };
})();
"""


def test_csp_is_not_weakened():
    csp = SECURITY_HEADERS["Content-Security-Policy"]
    directives = dict(d.strip().split(" ", 1) for d in csp.split(";") if d.strip())
    assert directives["style-src"] == "'self'"
    assert directives["script-src"] == "'self'"
    assert "unsafe" not in directives["style-src"] and "nonce-" not in csp and "sha256-" not in csp


def test_rich_js_does_not_create_style_elements_in_the_page():
    js = (STATIC / "rich.js").read_text(encoding="utf-8")
    assert "withInertStyles(() => mermaid.render(" in js
    assert "sized(svg, css)" in js  # the CSS goes back into the image


def style_refusals(errors):
    return [e for e in errors if re.search(r"stylesheet|inline style|style-src", e, re.IGNORECASE)]


def open_watched(browser, served):
    from playwright.sync_api import expect

    from test_r1_6_browser import Watched

    ctx = browser.new_context()
    ctx.add_init_script(KEEP_BLOBS)
    w = Watched(ctx.new_page(), served.port)
    w.page.goto(served.url)
    expect(w.page.locator("#mdqr-document")).to_have_attribute("data-rich", "done", timeout=20000)
    return ctx, w


@pytest.mark.browser
@pytest.mark.parametrize(("root", "entry", "count"), DIAGRAM_DOCS, ids=lambda v: v if isinstance(v, str) else None)
def test_no_style_refusals_and_styled_images(browser, serve, root, entry, count):
    ctx, w = open_watched(browser, serve(root, entry))
    try:
        images = w.page.locator("img.mdq-diagram")
        if count is not None:
            assert images.count() == count
        assert style_refusals(w.errors) == []
        # Rendering is over: the page makes real <style> elements again.
        assert w.page.evaluate("() => document.createElement('style').localName") == "style"
        assert w.page.locator("mdqr-inert-style").count() == 0

        svgs = w.page.evaluate("() => Promise.all(window.__mdqrBlobs.map(b => b.text()))")
        assert len(svgs) == images.count()
        for text in svgs:
            root_el = ET.fromstring(text)
            assert root_el.tag == SVG + "svg"
            styles = root_el.findall(SVG + "style")
            assert len(styles) == 1 and root_el[0] is styles[0]  # first child, so it applies to everything
            css = styles[0].text or ""
            diagram_id = root_el.get("id")
            assert css.startswith(f"#{diagram_id}{{") and f"#{diagram_id} .node" in css
            assert (root_el.text or "").strip() == ""  # no CSS left behind as bare text
            assert "mdqr-inert-style" not in text
    finally:
        ctx.close()


@pytest.mark.browser
def test_diagrams_redraw_cleanly(browser, serve):
    """Plain and back draws the diagrams again: still no refusals, and each image keeps its CSS."""
    from playwright.sync_api import expect

    ctx, w = open_watched(browser, serve(SAMPLES / "07-rich", "index.mdq"))
    try:
        page = w.page
        page.keyboard.press("p")
        expect(page.locator("img.mdq-diagram")).to_have_count(0)
        page.keyboard.press("p")
        expect(page.locator("img.mdq-diagram")).to_have_count(2)
        expect(page.locator("#mdqr-document")).to_have_attribute("data-rich", "done", timeout=20000)
        svgs = page.evaluate("() => Promise.all(window.__mdqrBlobs.map(b => b.text()))")
        assert len(svgs) == 4 and all("<style>" in s for s in svgs)
        assert style_refusals(w.errors) == []
    finally:
        ctx.close()

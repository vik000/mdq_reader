"""R3.6: Mermaid. The server sends a ```mermaid fence's source as text (`pre.mdq-mermaid`); the page draws it with
the bundled Mermaid and shows the SVG as an image, which can never run scripts or load anything."""
import json
from pathlib import Path

import pytest

import r3_fixtures
from mdq_reader.api.security import SECURITY_HEADERS
from mdq_reader.render.html import render

STATIC = Path(__file__).parents[1] / "src" / "mdq_reader" / "static"

# Mermaid puts each SVG in the page for a moment to measure text; the CSP refuses its <style> there (by design).
CSP_STYLE_NOTICE = "Applying inline style violates"


@pytest.mark.parametrize("fixture", r3_fixtures.load("r3_6"), ids=lambda f: f.file)
def test_shared_fixtures(fixture):
    r3_fixtures.check(fixture)


def test_mermaid_source_is_text():
    html = render('```mermaid\ngraph TD; A["<img src=x onerror=alert(1)>"]-->B\n```\n', rich=True)
    assert html == ('<pre class="mdq-mermaid">graph TD; A["&lt;img src=x onerror=alert(1)&gt;"]--&gt;B\n'
                    "</pre>\n")


@pytest.mark.parametrize("info", ["mermaid", "mermaid {theme=dark}", " mermaid"])
def test_info_string(info):
    assert render(f"```{info}\nx\n```\n", rich=True).startswith('<pre class="mdq-mermaid">')


@pytest.mark.parametrize("info", ["mermaidjs", "Mermaid", "python mermaid", ""])
def test_other_fences_are_code(info):
    assert render(f"```{info}\nx\n```\n", rich=True).startswith("<pre><code")


def test_plain_mode_shows_the_source_as_code():
    assert render("```mermaid\nx\n```\n", rich=False) == "<pre><code>x\n</code></pre>\n"


def test_csp_allows_blob_images_only_for_the_page():
    csp = SECURITY_HEADERS["Content-Security-Policy"]
    assert "img-src 'self' blob:;" in csp
    assert "style-src 'self';" in csp  # Mermaid's inline <style> is not allowed in the page
    html = render("![x](blob:http://127.0.0.1/abc)", rich=True)
    assert "blob:" not in html  # a document cannot use blob: images itself


def test_mermaid_is_vendored():
    manifest = json.loads((STATIC / "vendor" / "VENDOR.json").read_text())
    assert manifest["packages"]["mermaid"]["version"]
    assert "mermaid/mermaid.min.js" in manifest["files"] and "mermaid/LICENSE" in manifest["files"]


# --- in a real browser -------------------------------------------------------------------------------------


def real_errors(w):
    return [e for e in w.errors if CSP_STYLE_NOTICE not in e]


def foreign(w):
    """Requests to other hosts; the page's own blob: diagram images are not requests to anyone."""
    return [u for u in w.foreign if not u.startswith("blob:http://127.0.0.1:")]


@pytest.mark.browser
def test_diagrams_are_drawn_as_images(serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(r3_fixtures.ROOT, "r3_6_mermaid.mdq"))
    doc = w.page.locator("#mdqr-document")
    expect(doc).to_have_attribute("data-rich", "done", timeout=20000)
    images = doc.locator("figure.mdq-mermaid-figure img.mdq-diagram")
    expect(images).to_have_count(2)
    for i in range(2):
        img = images.nth(i)
        assert img.get_attribute("src").startswith("blob:http://127.0.0.1")
        assert img.evaluate("i => i.complete && i.naturalWidth > 50 && i.naturalHeight > 50")
    expect(doc.locator("pre.mdq-mermaid")).to_have_count(0)
    expect(doc.locator("pre code", has_text="not a diagram")).to_have_count(1)
    assert w.page.locator("body > svg, body > div[id^=dmdqr]").count() == 0  # no scratch elements left
    assert real_errors(w) == [] and foreign(w) == [] and w.dialogs == []


HOSTILE = """# Hostile diagrams

```mermaid
%%{init: {"securityLevel": "loose", "themeCSS": "* { background: url(http://example.com/css.png) }"}}%%
graph TD
  A["<img src=http://example.com/label.png onerror=alert(1)>"] --> B["<script>alert(2)</script>"]
  click A href "javascript:alert(3)"
  click B call alert(4)
```

```mermaid
graph TD
  A[<a href="javascript:alert(5)">link</a>] --> B
```

```mermaid
not a diagram at all
```
"""


@pytest.mark.browser
@pytest.mark.security
def test_hostile_diagrams_are_inert(tmp_path, serve, open_page):
    from playwright.sync_api import expect

    (tmp_path / "h.md").write_text(HOSTILE, encoding="utf-8")
    w = open_page(serve(tmp_path, "h.md"))
    doc = w.page.locator("#mdqr-document")
    expect(doc).to_have_attribute("data-rich", "done", timeout=20000)
    assert doc.locator("svg, script, a, iframe, foreignObject").count() == 0
    assert doc.locator("img:not(.mdq-diagram)").count() == 0
    expect(doc.locator("pre.mdq-mermaid-error", has_text="not a diagram at all")).to_have_count(1)  # keeps source
    w.page.mouse.click(400, 300)
    w.page.wait_for_timeout(300)
    assert w.dialogs == [] and foreign(w) == []
    # While measuring, Mermaid (strict) briefly puts the label's `onerror` attribute in the page: the CSP refuses
    # to run it. That refusal is the only other console error allowed (see DECISIONS.md R3.6).
    assert all("Executing inline event handler violates" in e for e in real_errors(w)), real_errors(w)

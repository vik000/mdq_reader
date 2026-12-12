"""R3.5: maths. The server marks `$...$` and `$$...$$` up as text (`.mdq-math`); the page typesets it with the
bundled KaTeX, never running anything from the document."""
import hashlib
import json
import re
from pathlib import Path

import pytest

import r3_fixtures
from mdq_reader.api.security import SECURITY_HEADERS
from mdq_reader.render.html import render

VENDOR = Path(__file__).parents[1] / "src" / "mdq_reader" / "static" / "vendor"
STATIC = VENDOR.parent


@pytest.mark.parametrize("fixture", r3_fixtures.load("r3_5"), ids=lambda f: f.file)
def test_shared_fixtures(fixture):
    r3_fixtures.check(fixture)


def rich(md: str) -> str:
    return render(md, rich=True)


@pytest.mark.parametrize("md,expected", [
    ("$x$", '<p><span class="mdq-math">x</span></p>\n'),
    ("$a<b$", '<p><span class="mdq-math">a&lt;b</span></p>\n'),
    ("$ x$", "<p>$ x$</p>\n"),  # space after the opener: not maths (as in mdq)
    ("$x $", "<p>$x $</p>\n"),
    ("$x$2", "<p>$x$2</p>\n"),  # digit after the closer: not maths (as in mdq)
    ("`$x$`", "<p><code>$x$</code></p>\n"),
    (r"\$x$", "<p>$x$</p>\n"),
    ("$$x$$", '<div class="mdq-math mdq-math-display">x</div>\n'),  # alone on its line: a block
    ("a $$x$$ b", '<p>a <span class="mdq-math mdq-math-display">x</span> b</p>\n'),
    ("$$\nx\n$$", '<div class="mdq-math mdq-math-display">x</div>\n'),
])
def test_maths_markup(md, expected):
    assert rich(md) == expected


def test_tex_leaves_the_server_as_text():
    html = rich(r"$\href{javascript:alert(1)}{x}</span><script>alert(1)</script>$")
    assert "<script" not in html and 'href=' not in html
    assert html.startswith('<p><span class="mdq-math">\\href{javascript:alert(1)}{x}&lt;/span&gt;')


def test_plain_renderer_leaves_dollars():
    assert render("$x$", rich=False) == "<p>$x$</p>\n"


def test_math_class_cannot_carry_other_attributes():
    html = rich('<span class="mdq-math" data-tex="x" style="color:red">y</span>')
    assert html == '<p><span class="mdq-math">y</span></p>\n'


def test_vendored_files_match_the_manifest():
    manifest = json.loads((VENDOR / "VENDOR.json").read_text())
    assert manifest["packages"]["katex"]["version"]
    on_disk = {p.relative_to(VENDOR).as_posix() for p in VENDOR.rglob("*") if p.is_file()} - {"VENDOR.json"}
    assert on_disk == set(manifest["files"])
    for rel, digest in manifest["files"].items():
        assert hashlib.sha256((VENDOR / rel).read_bytes()).hexdigest() == digest, rel


def test_katex_css_needs_only_bundled_woff2_fonts():
    css = (VENDOR / "katex" / "katex.min.css").read_text()
    for name in set(re.findall(r"url\(fonts/([^)]+\.woff2)\)", css)):
        assert (VENDOR / "katex" / "fonts" / name).is_file(), name
    assert "http" not in css.replace("http://www.w3.org", "")


def test_csp_allows_only_own_fonts():
    csp = SECURITY_HEADERS["Content-Security-Policy"]
    assert "font-src 'self';" in csp and "unsafe-eval" not in csp and "script-src 'self';" in csp


def test_page_links_katex_stylesheet_locally():
    html = (STATIC / "index.html").read_text()
    assert '<link rel="stylesheet" href="/static/vendor/katex/katex.min.css">' in html
    assert "http" not in html


# --- in a real browser -------------------------------------------------------------------------------------

HOSTILE = r"""# Hostile maths

$\href{javascript:alert(1)}{click}$ $\url{javascript:alert(2)}$

$\includegraphics{http://example.com/pixel.png}$

$\htmlClass{x}{y}$ $\htmlStyle{color:red}{z}$

$\def\a{\a\a}\a$

$\rule{100000em}{100000em}$

$x</span><img src=x onerror=alert(3)>$
"""


@pytest.mark.browser
def test_katex_typesets_in_the_browser(serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(r3_fixtures.ROOT, "r3_5_maths.mdq"))
    doc = w.page.locator("#mdqr-document")
    expect(doc).to_have_attribute("data-rich", "done")
    expect(doc.locator(".mdq-math .katex")).to_have_count(4)
    expect(doc.locator("div.mdq-math .katex-display")).to_have_count(1)
    assert doc.locator(".katex-error").count() == 0
    assert w.errors == [] and w.foreign == []
    # plain mode shows the dollars, untouched
    w.page.keyboard.press("p")
    expect(doc.get_by_text("$E = mc^2$", exact=False)).to_be_visible()
    expect(doc.locator(".katex")).to_have_count(0)


@pytest.mark.browser
@pytest.mark.security
def test_hostile_maths_is_inert(tmp_path, serve, open_page):
    from playwright.sync_api import expect

    (tmp_path / "h.md").write_text(HOSTILE, encoding="utf-8")
    w = open_page(serve(tmp_path, "h.md"))
    doc = w.page.locator("#mdqr-document")
    expect(doc).to_have_attribute("data-rich", "done")
    assert doc.locator("a").count() == 0
    assert doc.locator("img").count() == 0
    assert doc.locator("[onerror], [onclick]").count() == 0
    assert doc.locator(".katex-error").count() >= 1  # the macro bomb stops with an error; untrusted commands are greyed text
    box = doc.bounding_box()
    assert box is not None and box["height"] < 5000  # \rule is capped by maxSize
    w.page.wait_for_timeout(300)
    assert w.dialogs == [] and w.foreign == [] and w.errors == []

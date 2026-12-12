"""R3.2: callouts (`> [!NOTE]` ...) and highlights (`==text==`) in the rich renderer."""
import pytest

import r3_fixtures
from mdq_reader.render.html import render
from mdq_reader.render.rich import CALLOUTS


@pytest.mark.parametrize("fixture", r3_fixtures.load("r3_2"), ids=lambda f: f.file)
def test_shared_fixtures(fixture):
    r3_fixtures.check(fixture)


def rich(md: str) -> str:
    return render(md, rich=True)


@pytest.mark.parametrize("kind", CALLOUTS)
def test_every_callout_type(kind):
    html = rich(f"> [!{kind.upper()}]\n> body\n")
    assert html == (f'<div class="mdq-callout mdq-callout-{kind}">\n<p class="mdq-callout-title">{kind.capitalize()}</p>\n'
                    "<p>body</p>\n</div>\n")


def test_unknown_type_is_a_quote():
    # mdq refuses unknown types when compiling; the renderer alone leaves them as a quote
    assert rich("> [!BOGUS]\n> x\n").startswith("<blockquote>")


def test_marker_must_be_alone_on_its_line():
    assert rich("> [!NOTE] Title\n> x\n").startswith("<blockquote>")


def test_callout_holds_block_content():
    html = rich("> [!TIP]\n> - a\n> - b\n>\n> ```\n> code\n> ```\n")
    assert "<ul>" in html and "<pre><code>code" in html


def test_callout_class_cannot_be_forged_from_raw_html():
    html = rich('<div class="mdq-callout-note evil" onclick="x()">hi</div>\n')
    assert "onclick" not in html and "evil" not in html


@pytest.mark.parametrize("md,expected", [
    ("==a==", "<p><mark>a</mark></p>\n"),
    ("==a *b*==", "<p><mark>a <em>b</em></mark></p>\n"),
    ("*==a==*", "<p><em><mark>a</mark></em></p>\n"),
    ("===a===", "<p>=<mark>a</mark>=</p>\n"),
    ("== a ==", "<p>== a ==</p>\n"),
    ("a == b", "<p>a == b</p>\n"),
    ("`==a==`", "<p><code>==a==</code></p>\n"),
    ("x==a==y", "<p>x<mark>a</mark>y</p>\n"),
])
def test_highlights(md, expected):
    assert rich(md) == expected


def test_plain_renderer_has_neither():
    html = render("> [!NOTE]\n> x\n\n==a==\n", rich=False)
    assert "<blockquote>" in html and "<mark>" not in html and "[!NOTE]" in html

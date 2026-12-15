"""R10.1 Colour tokens: every colour of the page is a CSS variable from theme.css, with a light set (the look the
reader always had) and a dark set chosen by data-theme on <html>."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from mdq_reader.render.page import page
from test_r1_6_browser import browser, playwright  # noqa: F401  (fixtures)

STATIC = Path(__file__).resolve().parents[1] / "src" / "mdq_reader" / "static"
LITERAL = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(|(?<![-\w])(?:white|black)(?![-\w])")


def token_sets() -> dict[str, dict[str, str]]:
    css = (STATIC / "theme.css").read_text()
    sets = {}
    for name, sel in (("light", r':root, :root\[data-theme="light"\]'), ("dark", r':root\[data-theme="dark"\]')):
        body = re.search(sel + r"\s*\{(.*?)\}", css, re.DOTALL).group(1)
        sets[name] = dict(re.findall(r"--([\w-]+):\s*([^;]+);", body))
    return sets


def test_no_colour_literal_outside_the_tokens():
    for name in ("app.css", "rich.css"):
        css = re.sub(r"/\*.*?\*/", "", (STATIC / name).read_text(), flags=re.DOTALL)
        assert not LITERAL.findall(css), name


def test_light_and_dark_define_the_same_tokens():
    sets = token_sets()
    assert set(sets["light"]) == set(sets["dark"])
    assert sets["light"]["bg"] == "#fff" and sets["light"]["fg"] == "#1f2328"  # the look the reader always had


def test_every_variable_used_is_defined():
    defined = set(token_sets()["light"]) | {"bar-height", "c"}  # --c: a callout's own colour (rich.css)
    for name in ("app.css", "rich.css"):
        used = set(re.findall(r"var\(--([\w-]+)", (STATIC / name).read_text()))
        assert used <= defined, (name, used - defined)


def test_the_page_loads_the_tokens_first():
    html = (STATIC / "index.html").read_text()
    assert html.index("/static/theme.css") < html.index("/static/app.css") < html.index("/static/rich.css")


def test_the_standalone_page_carries_the_tokens():
    out = page("t", "<p>x</p>")
    assert "--fg: #1f2328" in out and out.index("--fg:") < out.index(".mdq-callout")


@pytest.mark.browser
def test_dark_tokens_apply_with_data_theme(browser):  # noqa: F811
    p = browser.new_page()
    p.set_content("<html><head><style>" + (STATIC / "theme.css").read_text() + (STATIC / "app.css").read_text()
                  + "</style></head><body><p>x</p></body></html>")
    light = p.evaluate("getComputedStyle(document.body).backgroundColor")
    p.evaluate("document.documentElement.dataset.theme = 'dark'")
    dark = p.evaluate("getComputedStyle(document.body).backgroundColor")
    assert light == "rgb(255, 255, 255)" and dark == "rgb(13, 17, 23)"
    assert p.evaluate("getComputedStyle(document.documentElement).colorScheme") == "dark"
    p.close()

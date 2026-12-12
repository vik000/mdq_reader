"""R2.3: headings get mdq's portable anchors, so the table of contents, heading references and the outline all
land on the right heading."""
import re
from pathlib import Path
from urllib.parse import unquote

import pytest

from mdq_reader.host.mdq_adapter import compile_file
from mdq_reader.render.anchors import dedupe, slugify
from mdq_reader.render.html import render

FIXTURES = Path(__file__).parent / "fixtures" / "r2_3"
SAMPLES = Path(__file__).parents[1] / "samples"
STATIC = Path(__file__).parents[1] / "src" / "mdq_reader" / "static"


def heading_ids(html: str) -> list[str]:
    return re.findall(r'<h\d id="([^"]*)"', html)


def all_ids(html: str) -> set[str]:
    return set(re.findall(r'\sid="([^"]*)"', html))


@pytest.mark.parametrize(("text", "slug"), [
    ("First week", "first-week"),
    ("Straße & Co.", "strasse-co"),  # full case folding
    ("Café — Ünïcode", "café-ünïcode"),  # accents kept, runs of punctuation and spaces -> one hyphen
    ("Café", "café"),  # NFC first: e + combining acute == é
    ("C++ (v2)", "c-v2"),
    ("snake_case-and-dash", "snake_case-and-dash"),
    ("  --Trim--  ", "trim"),
    ("!!!", "section"),
    ("", "section"),
    ("日本語の見出し", "日本語の見出し"),
    ("ΣΊΣΥΦΟΣ", "σίσυφοσ"),
    ("Version 2.0", "version-2-0"),
])
def test_slugify(text, slug):
    assert slugify(text) == slug


def test_dedupe_numbers_from_two_and_skips_reserved_ids():
    assert dedupe(["notes", "notes", "notes"]) == ["notes", "notes-2", "notes-3"]
    assert dedupe(["notes", "notes-2", "notes"]) == ["notes", "notes-2", "notes-3"]
    assert dedupe(["golden-rule", "golden-rule"], {"golden-rule"}) == ["golden-rule-2", "golden-rule-3"]


def test_heading_ids_match_mdq_table_of_contents():
    """The cross-check that matters: mdq's [[toc]] links (its own slug code, in Rust) land on our ids."""
    outcome = compile_file(FIXTURES, "headings.md")
    assert outcome.ok, outcome.diagnostics
    toc = [unquote(h) for h in re.findall(r"\]\(#([^)]*)\)", outcome.markdown)]
    ids = heading_ids(render(outcome.markdown))
    assert len(toc) == len(ids) == 17
    assert toc == ids


def test_block_anchor_keeps_its_name_and_headings_go_around_it():
    html = render('## Golden rule\n\n> <a id="golden-rule"></a>Keep it.\n\n## golden-rule\n')
    assert heading_ids(html) == ["golden-rule-2", "golden-rule-3"]
    assert 'id="golden-rule"' in html


def test_ids_inside_formatting_use_the_visible_text():
    html = render("## `render()` and *the* **API** ![logo](x.png)\n")
    assert heading_ids(html) == ["render-and-the-api-logo"]


@pytest.mark.parametrize(("root", "entry"), [
    ("06-wiki", "index.mdq"), ("06-wiki", "guides/setup.md"), ("02-team-handbook", "handbook/handbook.mdq"),
])
def test_every_in_page_link_of_the_samples_has_a_target(root, entry):
    outcome = compile_file(SAMPLES / root, entry)
    html = render(outcome.markdown, document=entry)
    fragments = [unquote(f) for f in re.findall(r'href="#([^"]+)"', html)]
    assert fragments
    assert set(fragments) <= all_ids(html)


def test_wiki_toc_reaches_the_accented_and_duplicate_headings():
    outcome = compile_file(SAMPLES / "06-wiki", "index.mdq")
    html = render(outcome.markdown, document="index.mdq")
    assert 'href="#caf%C3%A9-open-questions"' in html and 'id="café-open-questions"' in html
    assert 'href="#notes-2"' in html and 'id="notes-2"' in html


def test_page_has_an_outline_panel():
    page = (STATIC / "index.html").read_text()
    assert 'id="mdqr-outline"' in page and 'id="mdqr-outline-list"' in page
    js = (STATIC / "main.js").read_text()
    assert "function showOutline" in js
    assert "a.textContent = h.textContent" in js  # heading text goes in as text, never as HTML

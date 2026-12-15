"""R10.3 Rich content in both themes: every piece of text in the sample documents is readable (WCAG AA contrast,
measured in the browser) in light and in dark; KaTeX takes the text colour; Mermaid diagrams are drawn again with
Mermaid's own dark theme when the page turns dark; document images are never recoloured."""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from playwright.sync_api import expect

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"
RICH = SAMPLES / "07-rich"

# Measures every visible text of the page against what is really behind it: the backgrounds of the element and its
# ancestors are painted, in order, on a 1x1 canvas (so any colour syntax and any transparency compose exactly as
# the browser does), then the text colour on top. Returns the texts below the WCAG AA ratio for their size.
CONTRAST = """(scope) => {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 1;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  const paint = (colours) => {
    ctx.globalCompositeOperation = "copy";
    ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, 1, 1);
    ctx.globalCompositeOperation = "source-over";
    for (const c of colours) { ctx.fillStyle = c; ctx.fillRect(0, 0, 1, 1); }
    return [...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3);
  };
  const lum = (rgb) => {
    const [r, g, b] = rgb.map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const bad = [];
  const seen = new Set();
  const walker = document.createTreeWalker(document.querySelector(scope), NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const el = node.parentElement;
    if (!node.data.trim() || seen.has(el)) continue;
    seen.add(el);
    if (el.closest("svg, .katex-mathml, [hidden], :disabled")) continue; // WCAG exempts disabled controls
    const style = getComputedStyle(el);
    if (style.visibility !== "visible" || el.getClientRects().length === 0) continue;
    let opacity = 1;
    const backgrounds = [];
    for (let up = el; up; up = up.parentElement) {
      const s = getComputedStyle(up);
      opacity *= Number(s.opacity);
      backgrounds.unshift(s.backgroundColor);
    }
    const bg = paint(backgrounds);
    ctx.globalAlpha = opacity;
    const fg = paint([...backgrounds, style.color]);
    ctx.globalAlpha = 1;
    const [hi, lo] = [lum(fg), lum(bg)].sort((a, b) => b - a);
    const ratio = (hi + 0.05) / (lo + 0.05);
    const size = parseFloat(style.fontSize), weight = Number(style.fontWeight) || 400;
    const large = size >= 24 || (size >= 18.66 && weight >= 700);
    if (ratio < (large ? 3 : 4.5)) {
      bad.push(`${el.tagName.toLowerCase()}.${el.className} "${node.data.trim().slice(0, 30)}" ${ratio.toFixed(2)}`);
    }
  }
  return bad;
}"""


def rendered(w):
    expect(w.page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    expect(w.page.locator("#mdqr-document[data-rich=pending]")).to_have_count(0, timeout=20000)


# the documents of the samples that open without a key (the problem samples fail on purpose)
DOCUMENTS = [
    ("01-trip-budget", "trip.mdq"),
    ("02-team-handbook/handbook", "handbook.mdq"),
    ("03-field-notes", "notes.mdq"),
    ("04-portfolio", "portfolio.mdq"),
    ("06-wiki", "index.mdq"),
    ("07-rich", "index.mdq"),
    ("08-calc", "solar.mdq"),
    ("09-sources", "index.mdq"),
    ("10-packages", "index.md"),
    ("11-package-shelf", "field-guide.mdq"),
    ("13-loose-documents", "kitchen-sink.md"),
    ("13-loose-documents", "maths-and-diagrams.mdq"),
    ("13-loose-documents", "meeting-notes.mdq"),
]


@pytest.mark.browser
@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize(("folder", "doc"), DOCUMENTS, ids=[f"{f}/{d}" for f, d in DOCUMENTS])
def test_every_text_is_readable(serve, open_page, folder, doc, scheme):
    w = open_page(serve(SAMPLES / folder, doc))
    w.page.emulate_media(color_scheme=scheme)
    w.page.reload()
    rendered(w)
    assert w.page.evaluate("document.documentElement.dataset.theme") == scheme
    assert w.page.evaluate(CONTRAST, "body") == []


@pytest.mark.browser
def test_maths_takes_the_text_colour(serve, open_page):
    w = open_page(serve(RICH, "index.mdq"))
    w.page.emulate_media(color_scheme="dark")
    rendered(w)
    colours = w.page.evaluate("""() => [...document.querySelectorAll('.katex')].map((k) => getComputedStyle(k).color)""")
    assert colours and set(colours) == {"rgb(230, 237, 243)"}  # --fg of the dark set


def diagram_themes(page) -> list[str]:
    return page.evaluate("[...document.querySelectorAll('img.mdq-diagram')].map((i) => i.dataset.theme)")


SCREENSHOT_REFUSAL = "Refused to apply a stylesheet because its hash"


def first_diagram(w) -> bytes:
    """What the first diagram looks like (a blob: image can't be fetched under the page's CSP; a picture can).
    In WebKit, taking any Playwright screenshot logs one CSP style refusal, whatever the page does (R12.11/R12.12:
    a diagnostic showed theme switches log nothing and each screenshot exactly one). Those refusals are dropped
    here, and only those: anything the page logs outside a screenshot still fails the test."""
    page = w.page
    expect(page.locator("img.mdq-diagram").first).to_have_js_property("complete", True)
    before = len(w.errors)
    picture = page.locator("img.mdq-diagram").first.screenshot(caret="initial")
    page.wait_for_timeout(300)  # the console message arrives after the picture
    w.errors[before:] = [e for e in w.errors[before:] if not e.startswith(SCREENSHOT_REFUSAL)]
    return picture


def released(page, url: str) -> bool:
    return page.evaluate("""(u) => new Promise((done) => {
      const img = new Image(); img.onload = () => done(false); img.onerror = () => done(true); img.src = u; })""", url)


@pytest.mark.browser
def test_diagrams_are_redrawn_when_the_theme_changes(serve, open_page):
    w = open_page(serve(RICH, "index.mdq"))
    w.page.emulate_media(color_scheme="light")
    rendered(w)
    count = len(diagram_themes(w.page))
    assert count >= 2 and set(diagram_themes(w.page)) == {"neutral"}
    light = first_diagram(w)
    old = w.page.evaluate("[...document.querySelectorAll('img.mdq-diagram')].map((i) => i.src)")

    w.page.emulate_media(color_scheme="dark")
    expect(w.page.locator("img.mdq-diagram[data-theme=dark]")).to_have_count(count)
    rendered(w)
    assert first_diagram(w) != light
    new = w.page.evaluate("[...document.querySelectorAll('img.mdq-diagram')].map((i) => i.src)")
    assert set(old).isdisjoint(new)

    w.page.emulate_media(color_scheme="light")
    expect(w.page.locator("img.mdq-diagram[data-theme=neutral]")).to_have_count(count)
    rendered(w)
    assert first_diagram(w) == light
    assert w.errors == []
    assert released(w.page, old[0])  # the first light pictures were let go (logs a load error, so checked last)


@pytest.mark.browser
def test_a_dark_page_draws_dark_diagrams_from_the_start(serve, open_page):
    w = open_page(serve(RICH, "index.mdq"))
    w.page.emulate_media(color_scheme="dark")
    w.page.reload()
    rendered(w)
    assert set(diagram_themes(w.page)) == {"dark"}


@pytest.mark.browser
def test_a_document_cannot_pick_the_diagram_theme(serve, open_page, tmp_path):
    graph = "graph LR\n  A --> B\n"
    (tmp_path / "plain.md").write_text(f"# D\n\n```mermaid\n{graph}```\n")
    (tmp_path / "forest.md").write_text(f"# D\n\n```mermaid\n%%{{init: {{'theme': 'forest'}}}}%%\n{graph}```\n")
    looks = []
    for doc in ("plain.md", "forest.md"):
        w = open_page(serve(tmp_path, doc))
        w.page.emulate_media(color_scheme="dark")
        w.page.reload()
        rendered(w)
        assert diagram_themes(w.page) == ["dark"]
        looks.append(first_diagram(w))
    assert looks[0] == looks[1]


@pytest.mark.browser
def test_document_images_are_never_recoloured(serve, open_page):
    w = open_page(serve(SAMPLES / "06-wiki", "index.mdq"))
    rendered(w)
    looks = []
    for scheme in ("light", "dark"):
        w.page.emulate_media(color_scheme=scheme)
        expect(w.page.locator("html")).to_have_attribute("data-theme", scheme)
        looks.append(w.page.evaluate("""() => [...document.querySelectorAll('.document img:not(.mdq-diagram)')]
          .map((i) => { const s = getComputedStyle(i); return [s.filter, s.opacity, s.mixBlendMode, s.backgroundColor]; })"""))
    assert looks[0], "the wiki sample shows images"
    assert looks[0] == looks[1] == [["none", "1", "normal", "rgba(0, 0, 0, 0)"]] * len(looks[0])

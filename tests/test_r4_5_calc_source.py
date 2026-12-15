"""R4.5: the calc source toggle shows each ```calc block's source with mdq's result after every line."""
import re
from pathlib import Path

import pytest

from mdq_reader.host.data import CalcBlockData, CalcResult
from mdq_reader.host.mdq_adapter import compile_file
from mdq_reader.render.html import render

SAMPLES = Path(__file__).parents[1] / "samples"
FENCE = "```"


def block(source: str, line: int, results: dict[int, str], path: str = "d.md") -> CalcBlockData:
    return CalcBlockData(path, line, source, tuple(
        CalcResult(f"v{n}", n, 1, "decimal", d, None, None, None, d) for n, d in results.items()))


def calc_html(html: str) -> list[str]:
    return re.findall(r'<pre class="mdq-calc"><code>(.*?)</code></pre>', html, re.DOTALL)


@pytest.mark.parametrize("rich", [True, False])
def test_results_follow_their_lines(rich):
    out = compile_file(SAMPLES / "01-trip-budget", "trip.mdq", show_calc=True, rich=rich)
    first, second = calc_html(render(out.markdown, document="trip.mdq", rich=rich, calc=out.data.calc))
    assert first.splitlines()[0] == ('hotel = hotel_rate * nights * travellers'
                                     '<span class="mdq-calc-result"> = 1710 EUR</span>')
    assert second.splitlines()[1] == 'walk_km = walk to km<span class="mdq-calc-result"> = 10.460736 km</span>'


def test_comments_and_blank_lines_keep_the_mapping(tmp_path):
    (tmp_path / "d.md").write_text(f"# t\n\n{FENCE}calc\n# price\na = 2\n\nb = a * 3 EUR\n{FENCE}\n{{{{calc.b}}}}\n")
    out = compile_file(tmp_path, "d.md", show_calc=True)
    (code,) = calc_html(render(out.markdown, document="d.md", calc=out.data.calc))
    assert code.split("\n") == ["# price", 'a = 2<span class="mdq-calc-result"> = 2</span>', "",
                                'b = a * 3 EUR<span class="mdq-calc-result"> = 6 EUR</span>']


def test_blocks_are_matched_by_source_in_order():
    md = f"{FENCE}calc\nx = 1\n{FENCE}\n\n{FENCE}calc\nx = 1\n{FENCE}\n\n{FENCE}calc\ny = 9\n{FENCE}\n"
    blocks = [block("y = 9", 9, {10: "9"}), block("x = 1", 1, {2: "1"}), block("x = 1", 5, {6: "one"})]
    a, b, c = calc_html(render(md, calc=blocks))
    assert (a, b, c) == ('x = 1<span class="mdq-calc-result"> = 1</span>',
                         'x = 1<span class="mdq-calc-result"> = one</span>',
                         'y = 9<span class="mdq-calc-result"> = 9</span>')


def test_unmatched_fence_shows_source_only_and_stays_text():
    (code,) = calc_html(render(f"{FENCE}calc\nx = '<img src=x onerror=alert(1)>'\n{FENCE}\n",
                               calc=[block("other", 1, {2: "<b>"})]))
    assert code == "x = '&lt;img src=x onerror=alert(1)&gt;'"  # nh3 re-serialises the escaped text


def test_result_text_is_escaped():
    (code,) = calc_html(render(f"{FENCE}calc\nx = 1\n{FENCE}\n", calc=[block("x = 1", 1, {2: "<script>"})]))
    assert code == 'x = 1<span class="mdq-calc-result"> = &lt;script&gt;</span>'


def test_other_fences_are_unchanged():
    html = render(f"{FENCE}python\nx = 1\n{FENCE}\n\n{FENCE}mermaid\ngraph TD\n{FENCE}\n", rich=True,
                  calc=[block("x = 1", 1, {2: "1"})])
    assert "mdq-calc" not in html and '<pre class="mdq-mermaid">' in html


def test_without_the_toggle_there_is_no_calc_source():
    out = compile_file(SAMPLES / "01-trip-budget", "trip.mdq")
    assert calc_html(render(out.markdown, calc=out.data.calc)) == []


def test_document_cannot_forge_other_classes():
    html = render('<pre class="mdq-calc evil"><span class="mdq-calc-result x">a</span></pre>\n')
    assert 'class="mdq-calc"' in html and "evil" not in html and 'class="mdq-calc-result"' in html


# --- browser -----------------------------------------------------------------------------------------------


@pytest.mark.browser
def test_calc_toggle(serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(SAMPLES / "01-trip-budget", "trip.mdq"))
    page = w.page
    doc = page.locator("#mdqr-document")
    expect(doc.locator("pre.mdq-calc")).to_have_count(0)
    page.keyboard.press("c")
    expect(page.locator("#mdqr-calc")).to_have_attribute("aria-pressed", "true")
    expect(doc.locator("pre.mdq-calc")).to_have_count(2)
    expect(doc.locator("pre.mdq-calc").first.locator(".mdq-calc-result")).to_have_count(7)
    expect(doc.locator("pre.mdq-calc").nth(1)).to_contain_text("oven_c = oven to degC = 220 degC")
    expect(doc.locator("td", has_text="3960 EUR")).to_have_count(1)  # the interpolated text is unchanged

    # it stays on for other documents and in plain mode
    page.keyboard.press("p")
    expect(page.locator("#mdqr-view")).to_have_attribute("data-view", "plain")  # R11.2
    expect(doc.locator("pre.mdq-calc")).to_have_count(2)
    page.get_by_role("button", name="Calc").click()
    expect(doc.locator("pre.mdq-calc")).to_have_count(0)
    assert w.errors == [] and w.foreign == []

"""R4.2: the variables panel shows a document's variables and declared values, and asks for its inputs."""
import re
from pathlib import Path

import pytest

from mdq_reader.api.app import STATIC_DIR

SAMPLES = Path(__file__).parents[1] / "samples"


def test_data_panel_inserts_text_only_and_does_no_arithmetic():
    js = re.sub(r"//[^\n]*|/\*.*?\*/", "", (STATIC_DIR / "data.js").read_text(), flags=re.DOTALL)  # code only
    js = js.replace("Math.min((r.name", "")  # the indentation depth of a row, not a value
    for forbidden in ("innerHTML", "outerHTML", "insertAdjacentHTML", "parseFloat", "parseInt", "Number(",
                      "eval(", "Function(", ".toFixed", "Math."):
        assert forbidden not in js, forbidden


def test_api_js_sends_inputs_as_text():
    js = (STATIC_DIR / "api.js").read_text()
    assert "inputs, show_calc: showCalc" in js


def test_page_has_the_panel_and_its_toggle():
    html = (STATIC_DIR / "index.html").read_text()
    # R11.1: the panel is the Data tab of the right pane
    assert re.search(r'<section id="mdqr-data" class="data-panel" role="tabpanel" aria-label="Document data" hidden>'
                     r'</section>', html)
    assert 'id="mdqr-data-toggle"' in html


# --- browser -----------------------------------------------------------------------------------------------


@pytest.mark.browser
def test_variables_panel_lists_the_trip_variables(serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(SAMPLES / "01-trip-budget", "trip.mdq"))
    page = w.page
    panel = page.locator("#mdqr-data")
    expect(panel).to_be_visible()
    table = panel.get_by_role("table", name="Variables")
    expect(table.locator("tr", has_text="document.title")).to_contain_text("Lisbon team trip")
    expect(table.locator("tr", has=page.locator("th", has_text=re.compile(r"^travellers$")))).to_contain_text("6")
    expect(table.locator("tr", has_text="hotel_rate")).to_contain_text("95 EUR")
    expect(table.locator("tr", has=page.locator("th", has_text=re.compile(r"^stops$")))).to_contain_text("4 items")
    expect(table.locator("tr", has_text="rooms[1].name")).to_contain_text("Grace")
    expect(panel.locator("form")).to_have_count(0)  # no inputs in this document

    # D hides and shows it; the choice holds across documents
    page.keyboard.press("d")
    expect(panel).to_be_hidden()
    expect(page.locator("#mdqr-data-toggle")).to_have_attribute("aria-pressed", "false")
    page.keyboard.press("d")
    expect(panel).to_be_visible()
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_inputs_form_fills_host_supplied_variables(serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(SAMPLES / "08-calc", "solar.mdq"))
    page = w.page
    panel = page.locator("#mdqr-data")
    problems = page.locator("#mdqr-problem-list")
    # R4.8: a document waiting for inputs asks for them instead of reporting a problem
    expect(page.locator("#mdqr-document .mdqr-needs-inputs")).to_be_visible()
    expect(page.locator("#mdqr-problems")).to_be_hidden()
    expect(panel.get_by_label("client")).to_be_visible()

    # typing in a field does not trigger the page's keyboard shortcuts
    panel.get_by_label("client").fill("Ada Lovelace (r and d)")
    panel.get_by_label("discount").fill("1e3")
    panel.get_by_role("button", name="Apply").click()
    expect(problems).to_contain_text("MDQ_READER_BAD_INPUT")
    expect(problems).to_contain_text("not a decimal number")
    expect(page.locator("#mdqr-view")).to_have_attribute("data-view", "rendered")  # R11.2
    expect(panel).to_be_visible()

    panel.get_by_label("discount").fill("5")
    panel.get_by_label("discount").press("Enter")
    expect(page.locator("#mdqr-problems")).to_be_hidden()
    doc = page.locator("#mdqr-document")
    expect(doc).to_contain_text("Prepared by Victor for Ada Lovelace (r and d)")
    expect(doc.locator("td", has_text="-351.5 EUR")).to_have_count(1)
    table = panel.get_by_role("table", name="Variables")
    expect(table.locator("tr", has_text="site.roof_area")).to_contain_text("80 m2")
    expect(table.locator("tr", has=page.locator("th", has_text=re.compile(r"^discount$")))).to_contain_text("5")

    # the values survive a reload of the page (this tab only)
    page.reload()
    expect(page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    expect(page.locator("#mdqr-data").get_by_label("discount")).to_have_value("5")
    expect(page.locator("#mdqr-document")).to_contain_text("Ada Lovelace")
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_declared_values_show_where_they_come_from(serve, open_page, tmp_path):
    from playwright.sync_api import expect

    (tmp_path / "d.mdq").write_text("---\nvariables:\n  n:\n    type: number\n    unit: EUR\n---\nn is {{n}}\n")
    w = open_page(serve(tmp_path, "d.mdq"))
    panel = w.page.locator("#mdqr-data")
    panel.get_by_label("n").fill("12.50")
    panel.get_by_role("button", name="Apply").click()
    expect(w.page.locator("#mdqr-document")).to_contain_text("n is 12.5 EUR")
    declared = panel.get_by_role("table", name="Declared values")
    expect(declared.locator("tr", has_text="n")).to_contain_text("12.5 EUR")
    expect(declared).to_contain_text("input")


@pytest.mark.browser
@pytest.mark.security
def test_hostile_variable_values_stay_text(serve, open_page, tmp_path):
    from playwright.sync_api import expect

    (tmp_path / "d.mdq").write_text(
        '---\ntitle: "<img src=x onerror=alert(1)>"\nvariables:\n  "<b>k</b>": "<script>alert(2)</script>"\n'
        "  who:\n    type: string\n---\nhello\n")
    w = open_page(serve(tmp_path, "d.mdq"))
    panel = w.page.locator("#mdqr-data")
    panel.get_by_label("who").fill('"><svg onload=alert(3)>')
    panel.get_by_role("button", name="Apply").click()
    expect(w.page.locator("#mdqr-document")).to_contain_text("hello")
    expect(panel).to_contain_text("<img src=x onerror=alert(1)>")
    expect(panel).to_contain_text("<script>alert(2)</script>")
    expect(panel.locator("img, script, svg, b")).to_have_count(0)
    assert w.dialogs == [] and w.foreign == []

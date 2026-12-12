"""R4.4: the valuation-time picker chooses which exchange-rate observation a currency conversion uses."""
import re
from decimal import Decimal
from pathlib import Path

import pytest

from mdq_reader.api.app import STATIC_DIR

SAMPLES = Path(__file__).parents[1] / "samples"
TAXED = Decimal("8080.985")  # the solar quote's total in EUR with a 5 % discount


def converted(rate: str, currency: str = "USD") -> str:
    """The exact product as mdq prints it (canonical: no trailing zeros), computed here with exact decimals."""
    return f"{format((TAXED * Decimal(rate)).normalize(), 'f')} {currency}"


def test_picker_never_reads_the_clock():
    js = re.sub(r"//[^\n]*|/\*.*?\*/", "", (STATIC_DIR / "data.js").read_text(), flags=re.DOTALL)
    main = (STATIC_DIR / "main.js").read_text()
    assert "Date(" not in js and "Date.now" not in js
    assert "new Date(" not in re.sub(r"`Rendered \$\{new Date\(\)\.toLocaleTimeString\(\)\}`", "", main)


def usd_row(page):
    return page.locator("#mdqr-data tr", has=page.locator("th", has_text=re.compile(r"^in_usd$")))


@pytest.fixture
def solar(serve, open_page):
    w = open_page(serve(SAMPLES / "08-calc", "solar.mdq"))
    panel = w.page.locator("#mdqr-data")
    panel.get_by_label("client").fill("Ada")
    panel.get_by_label("discount").fill("5")
    panel.get_by_role("button", name="Apply").click()
    from playwright.sync_api import expect
    expect(w.page.locator("#mdqr-document")).to_contain_text("Prepared by Victor for Ada")  # the panel was rebuilt
    return w


@pytest.mark.browser
def test_default_is_the_latest_observation(solar):
    from playwright.sync_api import expect

    page = solar.page
    picker = page.get_by_label("Valuation time")
    expect(picker).to_have_value("")
    expect(picker.locator("option")).to_have_text([
        "Latest observation (2026-12-11T16:00:00+01:00)", "2026-12-11T16:00:00+01:00", "2026-12-04T16:00:00+01:00",
        "2026-11-27T16:00:00+01:00"])
    expect(page.locator(".mdqr-valuation")).to_contain_text(
        "Converting at 2026-12-11T16:00:00+01:00 (latest observation).")
    expect(page.locator(".mdqr-valuation")).to_contain_text("5 exchange-rate observations in .mdq-reader/rates.json")
    expect(usd_row(page)).to_contain_text(converted("1.0912"))


@pytest.mark.browser
def test_picking_an_earlier_time_uses_that_rate_everywhere(solar):
    from playwright.sync_api import expect

    page = solar.page
    page.get_by_label("Valuation time").select_option("2026-11-27T16:00:00+01:00")
    expected = converted("1.0561")  # exact decimal product, as mdq computes it
    expect(usd_row(page)).to_contain_text(expected)
    expect(usd_row(page).locator(".fx")).to_contain_text("ecb-2026-11-27")
    expect(page.locator("#mdqr-document td", has_text=expected)).to_have_count(1)
    gbp = page.locator("#mdqr-data tr", has=page.locator("th", has_text=re.compile(r"^in_gbp$")))
    expect(gbp).to_contain_text(converted("0.8342", "GBP"))

    # a time between observations takes the latest one at or before it
    page.get_by_label("Other time").fill("2026-12-10T00:00:00Z")
    page.get_by_role("button", name="Use").click()
    expect(usd_row(page)).to_contain_text(converted("1.0839"))
    expect(page.get_by_label("Valuation time")).to_have_value("2026-12-10T00:00:00Z")

    # the choice holds when the tab is reloaded
    page.reload()
    expect(page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    expect(usd_row(page)).to_contain_text(converted("1.0839"))

    # back to the latest
    page.get_by_label("Valuation time").select_option("")
    expect(usd_row(page)).to_contain_text(converted("1.0912"))
    assert solar.errors == [] and solar.foreign == []


@pytest.mark.browser
def test_before_any_observation_is_unresolved_not_guessed(solar):
    from playwright.sync_api import expect

    page = solar.page
    page.get_by_label("Other time").fill("2026-11-01T00:00:00Z")
    page.get_by_role("button", name="Use").click()
    problems = page.locator("#mdqr-problem-list")
    expect(problems).to_contain_text("MDQ_SOURCE_UNRESOLVED")
    expect(problems).to_contain_text("no exchange-rate observation for EUR to USD at or before 2026-11-01T00:00:00Z")
    expect(page.locator("#mdqr-document")).to_contain_text("Nothing to show")
    # the picker is still there to fix it
    expect(page.get_by_label("Valuation time")).to_have_value("2026-11-01T00:00:00Z")


@pytest.mark.browser
def test_malformed_time_is_reported_and_the_latest_used(solar):
    from playwright.sync_api import expect

    page = solar.page
    page.get_by_label("Other time").fill("yesterday")
    page.get_by_role("button", name="Use").click()
    expect(page.locator("#mdqr-problem-list")).to_contain_text("MDQ_READER_BAD_VALUATION")
    expect(usd_row(page)).to_contain_text(converted("1.0912"))


@pytest.mark.browser
def test_without_rates_the_picker_says_why(serve, open_page, tmp_path):
    from playwright.sync_api import expect

    (tmp_path / "d.md").write_text("```calc\nx = 100 EUR to USD\n```\nv {{calc.x}}\n")
    w = open_page(serve(tmp_path, "d.md"))
    expect(w.page.locator(".mdqr-valuation")).to_contain_text("No exchange rates")
    expect(w.page.locator("#mdqr-problem-list")).to_contain_text("valuation time")


@pytest.mark.browser
def test_no_picker_without_currency(serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(SAMPLES / "01-trip-budget", "trip.mdq"))
    expect(w.page.locator("#mdqr-data")).to_be_visible()
    expect(w.page.locator(".mdqr-valuation")).to_have_count(0)

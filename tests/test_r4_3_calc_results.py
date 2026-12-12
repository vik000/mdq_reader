"""R4.3: calc results with their units, unit names from mdq's catalogue, its version, and FX provenance."""
import re
from pathlib import Path

import mdq  # tests may cross-check against the library directly; the reader's code goes through the adapter
import pytest

from mdq_reader.host.mdq_adapter import compile_file
from mdq_reader.host.rates import choose_valuation, load_rates

SAMPLES = Path(__file__).parents[1] / "samples"
SOLAR_INPUTS = {"client": "Ada", "discount": "5"}


def solar():
    rates = load_rates(SAMPLES / "08-calc")
    valuation, _ = choose_valuation(rates, None)
    return compile_file(SAMPLES / "08-calc", "solar.mdq", inputs=SOLAR_INPUTS, observations=rates.observations,
                        valuation=valuation.value)


@pytest.mark.parametrize("outcome", [lambda: compile_file(SAMPLES / "01-trip-budget", "trip.mdq"), solar])
def test_every_unit_is_named_from_the_catalogue(outcome):
    out = outcome()
    assert out.ok, out.diagnostics
    cat = mdq.unit_catalogue()
    units = [r for b in out.data.calc for r in b.results if r.unit]
    assert units
    for r in units:
        assert r.unit_name == cat.get(r.unit).name
        assert r.display == f"{r.value} {r.unit}"
    assert out.data.unit_catalogue == cat.version == mdq.version_info()["unit_catalogue"]


def test_solar_results_and_provenance():
    out = solar()
    results = {r.name: r for b in out.data.calc for r in b.results}
    assert (results["daily_kwh"].value, results["daily_kwh"].unit_name) == ("32.508", "kilowatt hour")
    assert results["run"].value == "3.106855961186669848087170922"  # 28 significant digits, exact text
    assert results["taxed"].display == "8080.985 EUR"
    (o,) = results["in_usd"].observations
    assert (o.id, o.rate, o.provider, o.market) == ("ecb-2026-12-11", "1.0912", "ECB", "reference")
    assert results["in_usd"].value == "8817.970832"  # 8080.985 * 1.0912 exactly
    assert results["taxed"].observations == ()


# --- browser -----------------------------------------------------------------------------------------------


@pytest.mark.browser
def test_calculations_section(serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(SAMPLES / "01-trip-budget", "trip.mdq"))
    page = w.page
    panel = page.locator("#mdqr-data")
    budget = panel.get_by_role("table", name="Calc block at trip.mdq line 21")
    expect(budget.locator("tr")).to_have_count(7)
    expect(budget.locator("tr", has_text="per_person")).to_contain_text("660 EUR")
    walking = panel.get_by_role("table", name="Calc block at trip.mdq line 43")
    row = walking.locator("tr", has=page.locator("th", has_text=re.compile(r"^walk_km$")))
    expect(row).to_contain_text("10.460736 km")
    expect(row).to_contain_text("kilometre")
    expect(row.locator("abbr.unit")).to_have_attribute("title", "kilometre (MDQ unit catalogue 0.1.0-draft)")
    expect(panel.locator(".mdqr-catalogue")).to_have_text("Units: MDQ unit catalogue 0.1.0-draft")

    # the block's location opens the source at its fence
    panel.get_by_role("button", name="trip.mdq:43").click()
    expect(page.locator("#mdqr-source")).to_be_visible()
    expect(page.locator("#mdqr-source-text .line.hit")).to_have_text("```calc")
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_currency_conversion_shows_its_rate(serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(SAMPLES / "08-calc", "solar.mdq"))
    panel = w.page.locator("#mdqr-data")
    panel.get_by_label("client").fill("Ada")
    panel.get_by_label("discount").fill("5")
    panel.get_by_role("button", name="Apply").click()
    row = panel.locator("tr", has=w.page.locator("th", has_text=re.compile(r"^in_usd$")))
    expect(row).to_contain_text("8817.970832 USD")
    expect(row.locator(".fx")).to_have_text(
        "rate 1.0912 EUR→USD · ECB reference · observed 2026-12-11T16:00:00+01:00 · ecb-2026-12-11")
    expect(row.locator("abbr.unit")).to_have_attribute("title", "USD (ISO 4217 currency)")
    monthly = panel.locator("tr", has=w.page.locator("th", has_text=re.compile(r"^monthly$")))
    expect(monthly).to_contain_text("67.34154166666666666666666667 EUR")  # every digit mdq computed
    assert w.errors == [] and w.foreign == []

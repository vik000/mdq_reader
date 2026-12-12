"""R4.8: opening a document that waits for the user's inputs asks for them, instead of an error and an empty page."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import Guard
from mdq_reader.host.mdq_adapter import compile_file

SAMPLES = Path(__file__).parents[1] / "samples"
TOKEN = "n" * 43


def render(root: Path, entry: str, **body) -> dict:
    c = TestClient(create_app(root, entry, Guard(8765, TOKEN)), base_url="http://127.0.0.1:8765",
                   headers={"X-MDQ-Token": TOKEN})
    return c.post("/api/render", json=body).json()


def test_needs_every_missing_input_not_just_the_first():
    out = compile_file(SAMPLES / "08-calc", "solar.mdq")
    assert out.needs_inputs == ("client", "discount")  # mdq names only 'client'; the reader knows both
    assert compile_file(SAMPLES / "08-calc", "solar.mdq", inputs={"client": "Ada"}).needs_inputs == ("discount",)


def test_nothing_needed_when_filled_or_failing_for_another_reason(tmp_path):
    out = compile_file(SAMPLES / "08-calc", "solar.mdq", inputs={"client": "Ada", "discount": "5"})
    assert out.needs_inputs == ()  # (it fails here for want of exchange rates, which is not an input)
    assert compile_file(SAMPLES / "08-calc", "solar.mdq", inputs={"discount": "x"}).needs_inputs == ()  # bad input
    assert compile_file(SAMPLES / "01-trip-budget", "trip.mdq").needs_inputs == ()
    (tmp_path / "d.mdq").write_text("---\nvariables:\n  q:\n    type: string\n---\n{{nope}}\n")
    # the missing input is reported first by mdq; a later real error then shows once it is filled
    assert compile_file(tmp_path, "d.mdq").needs_inputs == ("q",)
    assert compile_file(tmp_path, "d.mdq", inputs={"q": "x"}).diagnostics[0].code == "MDQ_UNDEFINED_VARIABLE"


def test_api_says_what_is_needed():
    a = render(SAMPLES / "08-calc", "solar.mdq")
    assert a["needs_inputs"] == ["client", "discount"] and a["html"] == ""
    assert render(SAMPLES / "08-calc", "solar.mdq", inputs={"client": "A", "discount": "1"})["needs_inputs"] == []


@pytest.mark.browser
def test_first_open_asks_for_the_inputs(serve, open_page):
    from playwright.sync_api import expect

    w = open_page(serve(SAMPLES / "08-calc", "solar.mdq"))
    page = w.page
    card = page.locator("#mdqr-document .mdqr-needs-inputs")
    expect(card).to_contain_text("This document needs a few values from you")
    expect(card).to_contain_text("Fill in client and discount under Inputs on the right, then press Apply.")
    expect(page.locator("#mdqr-problems")).to_be_hidden()  # not an error
    panel = page.locator("#mdqr-data")
    expect(panel.locator("input.missing")).to_have_count(2)
    expect(panel.get_by_label("client")).to_be_focused()
    expect(page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))

    page.keyboard.type("Ada")  # focus is already in the first field
    panel.get_by_label("discount").fill("5")
    panel.get_by_label("discount").press("Enter")
    expect(page.locator("#mdqr-document")).to_contain_text("Prepared by Victor for Ada")
    expect(panel.locator("input.missing")).to_have_count(0)
    assert w.errors == [] and w.foreign == []

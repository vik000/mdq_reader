"""R1.6, the R1 gate: the page works in a real Chromium and a real WebKit (Safari's engine).

Needs the Playwright browsers once:  uv run playwright install chromium webkit
A browser that isn't installed is skipped with that hint (Chromium falls back to an installed Google Chrome).
"""
import re
import shutil
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
import uvicorn

from mdq_reader.api.app import create_app
from mdq_reader.api.security import Guard, new_token
from mdq_reader.cli import bind_loopback
from r7_helpers import SidecarServed, gate_sidecar

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect

SAMPLES = Path(__file__).parents[1] / "samples"
pytestmark = pytest.mark.browser


# --- fixtures --------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def playwright() -> Iterator[object]:
    with playwright_api.sync_playwright() as p:
        yield p


@pytest.fixture(scope="module", params=["chromium", "webkit"])
def browser(request, playwright):
    kind = getattr(playwright, request.param)
    try:
        b = kind.launch()
    except playwright_api.Error as e:
        if request.param == "chromium" and shutil.which("google-chrome"):
            b = kind.launch(channel="chrome")
        else:
            pytest.skip(f"{request.param} not installed ({str(e).splitlines()[0]}); "
                        "run: uv run playwright install chromium webkit")
    yield b
    b.close()


class Served:
    def __init__(self, root: Path, entry: str):
        self.sock = bind_loopback()
        self.port = self.sock.getsockname()[1]
        self.token = new_token()
        self.base = f"http://127.0.0.1:{self.port}"
        self.url = f"{self.base}/#t={self.token}"
        app = create_app(root, entry, Guard(self.port, self.token))
        self.server = uvicorn.Server(uvicorn.Config(app, log_level="warning", server_header=False))
        self.thread = threading.Thread(target=self.server.run, kwargs={"sockets": [self.sock]}, daemon=True)
        self.thread.start()
        for _ in range(200):
            if self.server.started:
                return
            time.sleep(0.02)
        raise RuntimeError("server did not start")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)


@pytest.fixture
def serve():
    started: list[Served] = []

    def start(root: Path, entry: str) -> Served:
        # R7.5: MDQ_READER_GATE_SIDECAR runs these gates against the frozen desktop backend (tests/r7_helpers.py).
        exe = gate_sidecar()
        s = SidecarServed(exe, root, entry) if exe else Served(root, entry)
        started.append(s)
        return s

    yield start
    for s in started:
        s.stop()


class Watched:
    """A page plus everything it did: console errors, dialogs, requests to other hosts."""

    def __init__(self, page, port: int):
        self.page = page
        self.errors: list[str] = []
        self.dialogs: list[str] = []
        self.foreign: list[str] = []
        page.on("console", lambda m: self.errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("dialog", lambda d: (self.dialogs.append(d.message), d.dismiss()))
        page.on("request", lambda r: None if r.url.startswith(f"http://127.0.0.1:{port}/") else self.foreign.append(r.url))


@pytest.fixture
def open_page(browser):
    contexts = []

    def go(served: Served, url: str | None = None) -> Watched:
        ctx = browser.new_context()
        contexts.append(ctx)
        w = Watched(ctx.new_page(), served.port)
        w.page.goto(url or served.url)
        # The page's CSP forbids eval, so wait with locators (not wait_for_function, which evaluates a string).
        expect(w.page.locator("#mdqr-status")).to_have_text(re.compile(r"^(Rendered|Failed)"))
        return w

    yield go
    for c in contexts:
        c.close()


# --- the gate --------------------------------------------------------------------------------------------


def test_gfm_document_renders(serve, open_page):
    w = open_page(serve(SAMPLES / "01-trip-budget", "trip.mdq"))
    p = w.page
    assert p.inner_text("#mdqr-document h1") == "Lisbon team trip"
    assert p.inner_text("#mdqr-path") == "trip.mdq"
    assert p.locator("#mdqr-document table td", has_text="3960 EUR").count() == 1
    assert p.eval_on_selector("#mdqr-document table tr:nth-child(1) td:nth-child(2)",
                              "e => getComputedStyle(e).textAlign") == "right"  # alignment survives the CSP
    boxes = p.locator("#mdqr-document input[type=checkbox]")
    assert boxes.count() == 4 and all(boxes.nth(i).is_disabled() for i in range(4))
    assert p.locator("#mdqr-document s", has_text="Porto").count() == 1
    assert p.is_hidden("#mdqr-problems")
    assert w.errors == [] and w.foreign == []


def test_token_leaves_the_address_bar_and_survives_a_refresh(serve, open_page):
    s = serve(SAMPLES / "01-trip-budget", "trip.mdq")
    w = open_page(s)
    assert w.page.url == s.base + "/"
    w.page.reload()
    expect(w.page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))
    assert w.page.inner_text("#mdqr-document h1") == "Lisbon team trip"


def test_multi_file_project_with_image_and_toc(serve, open_page):
    w = open_page(serve(SAMPLES / "02-team-handbook", "handbook/handbook.mdq"))
    p = w.page
    assert p.inner_text("#mdqr-document h1") == "Team handbook"
    # The image loads after the status says "Rendered": wait for it (fixed in R2.1, it was flaky).
    expect(p.locator("#mdqr-document img")).to_have_js_property("naturalWidth", 120)
    p.click("#mdqr-document a[href='#the-one-rule']")
    expect(p).to_have_url(re.compile(r"#the-one-rule$"))
    assert p.locator("#the-one-rule").is_visible()
    assert w.errors == [] and w.foreign == []


def test_document_with_an_error_shows_problems_instead_of_crashing(serve, open_page):
    w = open_page(serve(SAMPLES / "05-problems", "bad-calc.mdq"))
    p = w.page
    assert p.is_visible("#mdqr-problems")
    assert p.inner_text("#mdqr-problem-count") == "(1)"
    item = p.inner_text("#mdqr-problem-list li")
    assert "MDQ_CALC_ERROR" in item and "bad-calc.mdq:6:15" in item
    assert "Nothing to show" in p.inner_text("#mdqr-document")
    assert w.errors == []


@pytest.mark.security
def test_hostile_html_is_neutralised(serve, open_page):
    w = open_page(serve(SAMPLES / "05-problems", "hostile.md"))
    p = w.page
    p.click("#mdqr-document div", position={"x": 5, "y": 5})  # the onclick="alert()" div
    p.wait_for_timeout(300)
    assert w.dialogs == []
    assert w.foreign == []  # no tracker pixel, iframe or form target was requested
    assert p.locator("#mdqr-document script, #mdqr-document iframe, #mdqr-document form, #mdqr-document svg").count() == 0
    assert "nothing above ran" in p.inner_text("#mdqr-document")
    # The only error allowed is the 404 for <img src="x">, which points at a file that doesn't exist.
    assert all("404" in e for e in w.errors), w.errors


def test_reload_picks_up_edits_and_keeps_the_scroll_position(serve, open_page, tmp_path):
    doc = tmp_path / "live.md"
    doc.write_text("# Before\n\n" + "filler\n\n" * 200 + "end\n")
    w = open_page(serve(tmp_path, "live.md"))
    p = w.page
    p.evaluate("window.scrollTo(0, 800)")
    doc.write_text("# After\n\n" + "filler\n\n" * 200 + "end\n")
    p.keyboard.press("r")
    expect(p.locator("#mdqr-document h1")).to_have_text("After")
    assert p.evaluate("window.scrollY") >= 700
    doc.write_text("# Broken\n\n{{variables.nope}}\n")
    p.click("#mdqr-reload")
    p.wait_for_selector("#mdqr-problems:not([hidden])")
    assert "MDQ_UNDEFINED_VARIABLE" in p.inner_text("#mdqr-problem-list")


@pytest.mark.security
def test_without_the_token_the_page_says_so(serve, open_page):
    s = serve(SAMPLES / "01-trip-budget", "trip.mdq")
    w = open_page(s, url=s.base + "/")
    assert "MDQ_READER_BAD_TOKEN" in w.page.inner_text("#mdqr-problem-list")
    assert w.page.inner_text("#mdqr-document") == ""

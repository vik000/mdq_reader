"""R2.6, the R2 gate: navigate a project.

- A multi-file project has no broken links: every document reachable from its index compiles and every link,
  anchor and image in it leads somewhere (checked by `check_project`, and by clicking through in real browsers).
- Import cycles and missing targets show diagnostics, and clicking one opens the source at that line.

The browser tests reuse R1.6's fixtures (via conftest.py) and run in Chromium and WebKit:  uv run playwright install chromium webkit
"""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import TOKEN_HEADER, Guard
from mdq_reader.check import check_project
from mdq_reader.host.project import list_documents

SAMPLES = Path(__file__).parents[1] / "samples"
WIKI = SAMPLES / "06-wiki"
PROBLEMS = SAMPLES / "05-problems"
PORT = 8765
TOKEN = "test-token-0123456789"


def render(root: Path, path: str) -> dict:
    client = TestClient(create_app(root, None, Guard(PORT, TOKEN)), base_url=f"http://127.0.0.1:{PORT}",
                        headers={TOKEN_HEADER: TOKEN})
    return client.post("/api/render", json={"path": path}).json()


# --- gate, part 1: a multi-file project has no broken links -----------------------------------------------------


@pytest.mark.parametrize(("root", "entry"), [(WIKI, None), (SAMPLES / "02-team-handbook", "handbook/handbook.mdq")])
def test_multi_file_projects_have_no_broken_links(root, entry):
    results = check_project(root, entry)
    assert {path: ds for path, ds in results.items() if ds} == {}


def test_every_wiki_document_is_reachable_from_its_index():
    documents = {e.path for e in list_documents(WIKI).entries if e.kind == "doc"}
    assert set(check_project(WIKI)) == documents


# --- gate, part 2: import cycles and missing targets show diagnostics ---------------------------------------------


@pytest.mark.parametrize(("document", "code", "where"), [
    ("cycle-a.mdq", "MDQ_IMPORT_CYCLE", ("cycle-b.mdq", 3, 1)),
    ("cycle-b.mdq", "MDQ_IMPORT_CYCLE", ("cycle-a.mdq", 5, 1)),
    ("missing-import.mdq", "MDQ_MISSING_IMPORT", ("missing-import.mdq", 3, 1)),
    ("missing-heading.mdq", "MDQ_UNRESOLVED_REFERENCE", ("missing-heading.mdq", 5, 1)),
    ("missing-link-target.mdq", "MDQ_MISSING_IMPORT", ("missing-link-target.mdq", 3, 48)),
])
def test_cycles_and_missing_targets_show_diagnostics(document, code, where):
    body = render(PROBLEMS, document)
    assert body["html"] == ""
    (d,) = body["diagnostics"]
    assert d["code"] == code and (d["path"], d["line"], d["column"]) == where


def test_cycle_message_names_the_whole_cycle():
    (d,) = render(PROBLEMS, "cycle-a.mdq")["diagnostics"]
    assert d["message"] == "import cycle: cycle-a.mdq -> cycle-b.mdq -> cycle-a.mdq"


def test_broken_plain_links_show_warnings():
    body = render(PROBLEMS, "broken-links.md")
    assert body["html"] and len(body["diagnostics"]) == 5
    assert {d["severity"] for d in body["diagnostics"]} == {"warning"}


# --- in real browsers ---------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect
# R1.6's fixtures (`serve`, `browser`, `open_page`) come through tests/conftest.py.


def doc(p):
    return p.locator("#mdqr-document")


def clean(w) -> bool:
    return w.errors == [] and w.dialogs == [] and w.foreign == []


@pytest.mark.browser
def test_open_a_folder_and_pick_files_from_the_list(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    p = w.page
    expect(p.locator("#mdqr-root")).to_have_text("06-wiki")
    files = p.locator("#mdqr-tree .file")
    expect(files).to_have_text(["deploy.md", "setup.md", "api.md", "glossary.md", "index.mdq"])
    expect(p.locator("#mdqr-tree [aria-current=page]")).to_have_text("index.mdq")
    files.filter(has_text="setup.md").click()
    expect(doc(p).locator("h1")).to_have_text("Set up your machine")
    expect(p.locator("#mdqr-path")).to_have_text("guides/setup.md")
    expect(p.locator("#mdqr-tree [aria-current=page]")).to_have_text("setup.md")
    # Its image lives next to it (guides/img/), not next to the index.
    expect(doc(p).locator("img")).to_have_js_property("naturalWidth", 240)
    assert clean(w)


@pytest.mark.browser
def test_links_between_documents_with_back_and_forward(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    p = w.page
    doc(p).get_by_role("link", name="Set up your machine").click()
    expect(doc(p).locator("h1")).to_have_text("Set up your machine")
    doc(p).get_by_role("link", name="deploy guide").click()
    expect(doc(p).locator("h1")).to_have_text("Deploy")
    p.go_back()
    expect(doc(p).locator("h1")).to_have_text("Set up your machine")
    p.go_back()
    expect(doc(p).locator("h1")).to_have_text("Lighthouse wiki")
    p.go_forward()
    expect(doc(p).locator("h1")).to_have_text("Set up your machine")
    doc(p).get_by_role("link", name="wiki home").click()  # a `..` link
    expect(doc(p).locator("h1")).to_have_text("Lighthouse wiki")
    assert clean(w)


@pytest.mark.browser
def test_a_link_to_a_heading_in_another_document_lands_on_it(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    p = w.page
    p.set_viewport_size({"width": 1000, "height": 400})
    doc(p).get_by_role("link", name="Roll back a deploy").click()
    expect(p.locator("#mdqr-path")).to_have_text("guides/deploy.md")
    expect(doc(p).locator("#rolling-back")).to_be_in_viewport()
    # From the imported API table, a link rebased by mdq to the right document and heading.
    p.go_back()
    expect(doc(p).locator("h1")).to_have_text("Lighthouse wiki")
    doc(p).get_by_role("link", name="Deploy", exact=True).click()
    expect(doc(p).locator("#rolling-forward")).to_be_in_viewport()
    assert clean(w)


@pytest.mark.browser
def test_table_of_contents_and_outline_reach_accented_and_duplicate_headings(serve, open_page):
    w = open_page(serve(WIKI, "index.mdq"))
    p = w.page
    p.set_viewport_size({"width": 1000, "height": 400})
    doc(p).get_by_role("link", name="Café — open questions").click()  # mdq's [[toc]], percent-encoded
    expect(p.locator("#café-open-questions")).to_be_in_viewport()
    p.evaluate("window.scrollTo(0, 0)")
    p.click("#mdqr-tab-outline")  # R11.1: the outline is a tab of the right pane
    p.locator("#mdqr-outline a").nth(6).click()  # the second "Notes"
    expect(p.locator("#notes-2")).to_be_in_viewport()
    expect(p).to_have_url(re.compile(r"#notes-2$"))
    assert clean(w)


@pytest.mark.browser
def test_clicking_a_problem_opens_the_source_at_its_line(serve, open_page):
    w = open_page(serve(PROBLEMS, "cycle-a.mdq"))
    p = w.page
    expect(p.locator("#mdqr-problem-list li")).to_contain_text("MDQ_IMPORT_CYCLE")
    p.locator("#mdqr-problem-list button.where").click()
    expect(p.locator("#mdqr-source")).to_be_visible()
    expect(p.locator("#mdqr-source-path")).to_have_text("cycle-b.mdq")
    expect(p.locator("#mdqr-source-text .hit")).to_have_text("![[cycle-a.mdq]]")
    expect(p.locator("#mdqr-source-text .hit mark")).to_have_text("!")
    expect(p.locator("#mdqr-document")).to_be_hidden()
    p.keyboard.press("Escape")
    expect(p.locator("#mdqr-source")).to_be_hidden()
    p.keyboard.press("s")  # the open document's own source
    expect(p.locator("#mdqr-source-path")).to_have_text("cycle-a.mdq")
    assert w.errors == []


@pytest.mark.browser
def test_broken_links_show_as_warnings(serve, open_page):
    w = open_page(serve(PROBLEMS, "broken-links.md"))
    p = w.page
    expect(p.locator("#mdqr-problem-list li.warning")).to_have_count(5)
    expect(p.locator("#mdqr-problem-count")).to_have_text("(5)")
    doc(p).get_by_role("link", name="the hostile sample").click()  # a working link still works
    expect(doc(p).locator("h1")).to_have_text("Hostile HTML")
    assert w.dialogs == [] and w.foreign == []


@pytest.mark.browser
def test_a_folder_without_an_index_asks_for_a_document(serve, browser, tmp_path):
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / "deploy.md").write_text("# Deploy\n")
    s = serve(tmp_path, None)
    ctx = browser.new_context()
    try:
        p = ctx.new_page()
        p.goto(s.url)
        expect(doc(p)).to_have_text("Pick a document from the files list.")
        expect(p.locator("#mdqr-tree summary")).to_have_text("notes")
        p.locator("#mdqr-tree .file", has_text="deploy.md").click()
        expect(doc(p).locator("h1")).to_have_text("Deploy")
    finally:
        ctx.close()


@pytest.mark.browser
def test_source_view_shows_a_file_with_many_lines(serve, open_page, tmp_path):
    (tmp_path / "a.md").write_text("# A\n")
    (tmp_path / "big.csv").write_text("x\n" * 300_000)
    w = open_page(serve(tmp_path, "a.md"))
    p = w.page
    doc(p).evaluate("d => { d.innerHTML = '<a href=\"/source/big.csv\">big</a>'; }")
    doc(p).get_by_role("link", name="big").click()
    expect(p.locator("#mdqr-source-text .line")).to_have_count(300_000, timeout=20_000)
    assert w.errors == []

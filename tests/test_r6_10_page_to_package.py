"""R6.10 A plain page becomes a package when a file is added. Victor (2026-12-18): "If it's an mdq, it doesn't need to
offer anything, you may simply add them and the app should create the minimum files". New Document makes plain text
`.mdq` pages; adding a file to one (Data pane, Package section, "New file…") rewrites it, under the same name, as the
smallest package: `manifest.yaml` (format, version, entrypoint, features: spec/package.md) and the page, bytes
unchanged, as `document.md`, plus the new file. mdq must open it and compile the page with no new problem; a page
that reads files beside it is refused (they would not be inside). The old page stays in Versions."""
import io
import json
import zipfile

import pytest

from mdq_reader.host.package_writer import PAGE_MANIFEST, package_from_page
from r5_helpers import client, serve5  # noqa: F401

PAGE = '---\ntitle: "fartone"\nvariables:\n  smell:\n    type: string\n---\n\n# fartone\n\nsmells like {{smell}} in here\n'


def members(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {i.filename: z.read(i) for i in z.infolist()}


@pytest.fixture
def root(tmp_path):
    (tmp_path / "fartone.mdq").write_text(PAGE)
    (tmp_path / "plain.md").write_text("# Plain\n")
    return tmp_path


def test_the_smallest_package():
    inside = members(package_from_page(PAGE.encode()))
    assert list(inside) == ["manifest.yaml", "document.md"]
    assert inside["document.md"] == PAGE.encode()
    assert inside["manifest.yaml"] == PAGE_MANIFEST
    assert b"format: mdq" in PAGE_MANIFEST and b"entrypoint: document.md" in PAGE_MANIFEST


def test_adding_a_file_makes_the_page_a_package(root):
    c = client(root, None)
    r = c.post("/api/packages/members", json={"path": "fartone.mdq", "name": "notes"})
    assert r.status_code == 201
    body = r.json()
    assert body["path"] == "fartone.mdq/notes.md" and body["converted"] is True
    assert [f["name"] for f in body["package"]["files"]] == ["manifest.yaml", "document.md", "notes.md"]
    inside = members((root / "fartone.mdq").read_bytes())
    assert inside["document.md"] == PAGE.encode() and inside["notes.md"] == b"# notes\n\n"
    # the page opens as the package's first page, with the inputs it asked for before
    page = c.post("/api/render", json={"path": "fartone.mdq", "inputs": {"smell": "roses"}}).json()
    assert page["path"] == "fartone.mdq/document.md" and "smells like roses in here" in page["html"]
    # the tree lists it as a package now
    tree = {e["path"]: e["kind"] for e in c.get("/api/tree").json()["entries"]}
    assert tree["fartone.mdq"] == "package"
    # the page as it was stays in Versions
    index = json.loads((root / ".mdq-reader/versions/fartone.mdq/index.json").read_text())
    assert [e["id"] for e in index["entries"]][:2] == ["original", "v0001"]
    # a second file is added to the package, as any package
    assert c.post("/api/packages/members", json={"path": "fartone.mdq", "name": "data.yaml"}).status_code == 201
    assert "data.yaml" in members((root / "fartone.mdq").read_bytes())


def test_a_page_that_reads_files_beside_it_is_refused(root):
    (root / "refs.json").write_text("[]")
    page = "---\ntitle: t\nbibliography: refs.json\n---\n# T\n"
    (root / "cited.mdq").write_text(page)
    c = client(root, None)
    r = c.post("/api/packages/members", json={"path": "cited.mdq", "name": "x.md"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "MDQ_READER_NOT_SAVED"
    assert "beside it" in r.json()["error"]["message"]
    assert (root / "cited.mdq").read_text() == page


def test_only_plain_mdq_pages(root):
    c = client(root, None)
    assert c.post("/api/packages/members", json={"path": "plain.md", "name": "x.md"}).status_code == 404
    assert c.post("/api/packages/members", json={"path": "nope.mdq", "name": "x.md"}).status_code == 404
    assert c.post("/api/packages/members", json={"path": "../fartone.mdq", "name": "x.md"}).status_code == 404
    bad = c.post("/api/packages/members", json={"path": "fartone.mdq", "name": "manifest.yaml"})
    assert bad.status_code == 400
    taken = c.post("/api/packages/members", json={"path": "fartone.mdq", "name": "document.md"})
    assert taken.status_code == 409
    assert (root / "fartone.mdq").read_text() == PAGE


# --- the page ----------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_new_file_on_a_plain_page(serve5, open_page, tmp_path):  # noqa: F811
    root = tmp_path / "s"
    root.mkdir()
    (root / "index.md").write_text("# Home\n")
    (root / "page.mdq").write_text('---\ntitle: "page"\n---\n\n# page\n\nHello.\n')
    w = open_page(serve5(root, "page.mdq"))
    p = w.page
    p.locator("#mdqr-tab-data").click()
    section = p.locator(".mdqr-data-section", has=p.get_by_role("heading", name="Package"))
    expect(section).to_contain_text("A single page")
    section.get_by_role("button", name="New file…").click()
    box = section.get_by_role("textbox", name="Name of the new file in page.mdq")
    box.fill("more")
    box.press("Enter")
    expect(p.locator("#mdqr-path")).to_have_text("page.mdq/more.md")
    expect(p.locator("#mdqr-document h1")).to_have_text("more")
    section = p.locator(".mdqr-data-section", has=p.get_by_role("heading", name="Package"))
    expect(section.locator(".mdqr-members li")).to_have_count(3)  # manifest.yaml, document.md, more.md
    row = p.locator(".tree li.package", has=p.locator(".row .file", has_text="page.mdq"))
    expect(row.locator(".fold")).to_be_visible()  # the Explorer shows a package now
    section.get_by_role("button", name="document.md").click()
    expect(p.locator("#mdqr-document")).to_contain_text("Hello.")
    assert w.errors == [] and w.foreign == [] and w.dialogs == []


@pytest.mark.browser
def test_a_page_with_a_problem_still_offers_new_file(serve5, open_page, tmp_path):  # noqa: F811
    """Victor's Mac run (2026-12-18): fartone.mdq waited for a value ("undefined variable smell"), so the page had no
    HTML and the Package section was missing. It is shown whatever the page's state."""
    root = tmp_path / "s"
    root.mkdir()
    (root / "fartone.mdq").write_text(PAGE)
    w = open_page(serve5(root, "fartone.mdq"))
    p = w.page
    expect(p.locator("#mdqr-data")).to_contain_text("smell")  # waits for "smell": the page has no HTML yet
    section = p.locator(".mdqr-data-section", has=p.get_by_role("heading", name="Package"))
    section.get_by_role("button", name="New file…").click()
    box = section.get_by_role("textbox", name="Name of the new file in fartone.mdq")
    box.fill("notes")
    box.press("Enter")
    expect(p.locator("#mdqr-path")).to_have_text("fartone.mdq/notes.md")
    assert "notes.md" in members((root / "fartone.mdq").read_bytes())

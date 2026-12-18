"""R6.8 Package files in the Explorer. Victor (2026-12-17): see the files inside a `.mdq` package, click one to view or
edit only that file. A package row in the Explorer folds open (an arrow beside it) to list its files: a document
member opens in the reader, a text member in the source view, others are only listed. The package of the document
shown unfolds by itself. `POST /api/package` gives the list; it never writes."""
import shutil

import pytest

from r5_helpers import SAMPLES, client, serve5  # noqa: F401
from r6_helpers import report


@pytest.fixture
def root(tmp_path):
    (tmp_path / "report.mdq").write_bytes(report())
    (tmp_path / "plain.md").write_text("# Plain\n")
    (tmp_path / "broken.mdq").write_bytes(b"PK\x03\x04 nope")
    return tmp_path


def test_the_package_route_lists_the_files(root):
    c = client(root, None)
    before = (root / "report.mdq").read_bytes()
    for path in ("report.mdq", "report.mdq/sections/costs.md"):
        r = c.post("/api/package", json={"path": path})
        assert r.status_code == 200
        pkg = r.json()["package"]
        assert pkg["path"] == "report.mdq" and pkg["state"] == "open"
        assert "sections/team.md" in [f["name"] for f in pkg["files"]]
    assert (root / "report.mdq").read_bytes() == before  # nothing written


def test_the_package_route_outside_a_package(root):
    c = client(root, None)
    assert c.post("/api/package", json={"path": "plain.md"}).json()["package"] is None
    assert c.post("/api/package", json={"path": "../x.mdq"}).json()["package"] is None
    assert c.post("/api/package", json={"path": "broken.mdq"}).json()["package"]["state"] == "broken"


def test_the_package_route_needs_the_token(root):
    c = client(root, None)
    r = c.post("/api/package", json={"path": "report.mdq"}, headers={"X-MDQ-Token": "wrong"})
    assert r.status_code in (401, 403)


# --- the page ----------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_package_files_in_the_explorer(serve5, open_page, tmp_path):  # noqa: F811
    root = tmp_path / "s"
    shutil.copytree(SAMPLES / "10-packages", root)
    w = open_page(serve5(root, "index.md"))
    p = w.page
    row = p.locator(".tree li.package", has=p.locator(".row .file", has_text="report.mdq"))
    toggle = row.locator(".fold")
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(row.locator(".members")).to_be_hidden()
    toggle.click()
    members = row.locator(".members li.member")
    expect(members).to_have_count(6)
    expect(row.locator(".members")).to_contain_text("sections/team.md")
    # a document member opens in the reader, marked in the list
    row.locator(".members .file", has_text="sections/team.md").click()
    expect(p.locator("#mdqr-path")).to_have_text("report.mdq/sections/team.md")
    expect(p.locator("#mdqr-document h2")).to_have_text("Who was on shift")
    expect(row.locator(".members .file", has_text="sections/team.md")).to_have_attribute("aria-current", "page")
    # a text member opens in the source view
    row.locator(".members .data-file", has_text="data/months.yaml").click()
    expect(p.locator("#mdqr-source-text")).to_contain_text("january: 38900")
    p.keyboard.press("Escape")
    # an image is listed, not opened
    expect(row.locator(".members .other-file", has_text="assets/takings.svg")).to_be_visible()
    # folding again hides the list; the package row still opens the package's first page
    toggle.click()
    expect(row.locator(".members")).to_be_hidden()
    row.locator(".row .file").click()
    expect(p.locator("#mdqr-path")).to_have_text("report.mdq/document.md")
    expect(toggle).to_have_attribute("aria-expanded", "true")  # the package shown unfolds by itself
    expect(row.locator(".members .file", has_text="document.md").first).to_be_visible()
    assert w.errors == [] and w.foreign == [] and w.dialogs == []


@pytest.mark.browser
def test_a_locked_package_says_so(serve5, open_page, tmp_path):  # noqa: F811
    root = tmp_path / "s"
    shutil.copytree(SAMPLES / "10-packages", root)
    w = open_page(serve5(root, "index.md"))
    p = w.page
    row = p.locator(".tree li.package", has=p.locator(".row .file", has_text="secret.mdq.age"))
    row.locator(".fold").click()
    expect(row.locator(".members")).to_contain_text("Locked")
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_member_names_are_text(serve5, open_page, tmp_path):  # noqa: F811
    from r6_helpers import package
    root = tmp_path / "s"
    root.mkdir()
    (root / "index.md").write_text("# Home\n")
    (root / "odd.mdq").write_bytes(package({
        "manifest.yaml": "format: mdq\nversion: \"0.1\"\nentrypoint: document.md\nfeatures: [core, package]\n",
        "document.md": "# Doc\n",
        "<img src=x onerror=alert(1)>.md": "# Hostile name\n",
    }))
    w = open_page(serve5(root, "index.md"))
    p = w.page
    row = p.locator(".tree li.package", has=p.locator(".row .file", has_text="odd.mdq"))
    row.locator(".fold").click()
    expect(row.locator(".members")).to_contain_text("<img src=x onerror=alert(1)>.md")
    expect(row.locator(".members img")).to_have_count(0)
    assert w.errors == [] and w.dialogs == []

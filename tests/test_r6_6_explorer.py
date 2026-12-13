"""R6.6: the package explorer (Victor, after R6 review). A package in the files list expands like a folder and lists
its files: documents open in the reader, text files in the source view, images are listed. The Package section on the
right keeps the manifest only. `POST /api/package` gives a package's files on demand."""
import shutil

import pytest

from r5_helpers import SAMPLES, client, serve5  # noqa: F401
from r6_helpers import report


@pytest.fixture
def root(tmp_path):
    (tmp_path / "report.mdq").write_bytes(report())
    (tmp_path / "broken.mdq").write_bytes(b"PK\x03\x04 nope")
    (tmp_path / "plain.md").write_text("# Plain\n")
    return tmp_path


def package(c, path):
    return c.post("/api/package", json={"path": path}).json()


def test_package_files_on_demand(root):
    c = client(root, None)
    r = package(c, "report.mdq")
    assert r["path"] == "report.mdq"
    assert r["package"]["state"] == "open"
    assert [(f["name"], f["kind"]) for f in r["package"]["files"]] == [
        ("manifest.yaml", "text"), ("document.md", "document"), ("sections/costs.md", "document"),
        ("sections/team.md", "document"), ("assets/chart.png", "image")]
    assert package(c, "report.mdq/sections/team.md")["package"]["member"] == "sections/team.md"


def test_not_a_package(root):
    c = client(root, None)
    assert package(c, "plain.md")["package"] is None
    assert package(c, "nothing.mdq")["package"] is None
    assert package(c, "../report.mdq")["package"] is None


def test_broken_and_locked_list_nothing(root):
    c = client(root, None)
    assert package(c, "broken.mdq")["package"]["files"] == []
    pyrage = pytest.importorskip("pyrage")
    (root / "s.mdq.age").write_bytes(pyrage.passphrase.encrypt(report(), "pw"))
    locked = package(c, "s.mdq.age")["package"]
    assert locked["state"] == "locked" and locked["files"] == []


# --- the page ----------------------------------------------------------------------------------------------------

playwright_api = pytest.importorskip("playwright.sync_api")
expect = playwright_api.expect


@pytest.mark.browser
def test_package_explorer(serve5, open_page, tmp_path):  # noqa: F811
    root = tmp_path / "s"
    shutil.copytree(SAMPLES / "10-packages", root)
    shutil.copy(SAMPLES.parent / "tests" / "fixtures" / "r6" / "hostile" / "traversal.mdq", root / "hostile.mdq")
    w = open_page(serve5(root, "index.md"))
    p = w.page
    report = p.locator(".tree > li.package", has_text="report.mdq")
    members = report.locator(".members")
    expect(members).to_be_hidden()  # closed until opened
    report.locator(".toggle").click()
    expect(report.locator(".toggle")).to_have_attribute("aria-expanded", "true")
    expect(members.locator("li")).to_have_count(6)
    expect(members.locator("li.entrypoint")).to_have_text("document.md")
    expect(members.locator("span.file")).to_have_text("assets/takings.svg")  # an image: listed only
    # a document opens in the reader and is marked, with its package
    members.get_by_role("button", name="sections/costs.md").click()
    expect(p.locator("#mdqr-path")).to_have_text("report.mdq/sections/costs.md")
    expect(members.get_by_role("button", name="sections/costs.md")).to_have_attribute("aria-current", "page")
    expect(report.locator("> .file")).to_have_attribute("aria-current", "page")
    # a text file opens in the source view
    members.get_by_role("button", name="manifest.yaml").click()
    expect(p.locator("#mdqr-source-text")).to_contain_text("format: mdq")
    p.keyboard.press("Escape")
    # the right pane keeps the manifest, not the file list
    expect(p.locator(".mdqr-manifest")).to_be_visible()
    expect(p.locator(".data-panel .file")).to_have_count(0)
    # Reload keeps it open; collapsing hides it
    p.keyboard.press("r")
    expect(members.locator("li")).to_have_count(6)
    report.locator(".toggle").click()
    expect(members).to_be_hidden()
    # opening a package's document from a link expands it by itself
    p.locator(".tree > li.doc", has_text="index.md").locator("> .file").click()
    p.locator("#mdqr-document a", has_text="A section inside it").click()
    expect(members).to_be_visible()
    # locked and broken packages say so
    secret = p.locator(".tree > li.package", has_text="secret.mdq.age")
    secret.locator(".toggle").click()
    expect(secret.locator(".members")).to_contain_text("encrypted: open it to unlock")
    hostile = p.locator(".tree > li.package", has_text="hostile.mdq")
    hostile.locator(".toggle").click()
    expect(hostile.locator(".members")).to_contain_text("cannot be opened")
    assert w.errors == [] and w.foreign == [] and w.dialogs == []

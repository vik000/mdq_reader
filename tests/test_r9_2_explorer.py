"""R9.2 Explorer: every file and folder of the project at any depth (GET /api/tree?all=true), with icons; documents
open, data files open as text, images and other files are listed; folded folders are remembered per project; the
current document's folders open; "Collapse folders"."""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from mdq_reader.api.app import create_app
from mdq_reader.api.security import Guard
from mdq_reader.host import project
from mdq_reader.host.project import list_documents, list_files

REPO = Path(__file__).resolve().parents[1]
WIKI = REPO / "samples" / "06-wiki"
TOKEN = "t" * 43


def kinds(tree) -> dict[str, str]:
    return {e.path: e.kind for e in tree.entries}


@pytest.fixture
def vault(tmp_path) -> Path:
    """A project with depth, mixed files, an empty folder, hidden things and a link out."""
    root = tmp_path / "vault"
    deep = root / "a" / "b" / "c" / "d" / "e"
    deep.mkdir(parents=True)
    (deep / "deep.md").write_text("# Deep\n")
    (root / "index.mdq").write_text("# Home\n")
    (root / "data.csv").write_text("a,b\n1,2\n")
    (root / "meta.yaml").write_text("x: 1\n")
    (root / "photo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (root / "notes.docx").write_bytes(b"PK\x03\x04")
    (root / "empty").mkdir()
    (root / ".git").mkdir()
    (root / ".git" / "config").write_text("x")
    (root / ".hidden.md").write_text("# no")
    (root / "node_modules").mkdir()
    (root / "node_modules" / "x.md").write_text("# no")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("# secret")
    os.symlink(outside, root / "link")
    return root


def test_every_file_and_folder_is_listed(vault):
    found = kinds(list_files(vault))
    assert found == {
        "a": "dir", "a/b": "dir", "a/b/c": "dir", "a/b/c/d": "dir", "a/b/c/d/e": "dir", "a/b/c/d/e/deep.md": "doc",
        "empty": "dir", "data.csv": "data", "index.mdq": "doc", "meta.yaml": "data", "notes.docx": "other",
        "photo.png": "image",
    }
    order = [e.path for e in list_files(vault).entries]
    assert order.index("a") < order.index("a/b/c/d/e/deep.md") < order.index("empty") < order.index("data.csv")


def test_documents_only_listing_is_unchanged(vault):
    assert kinds(list_documents(vault)) == {"a": "dir", "a/b": "dir", "a/b/c": "dir", "a/b/c/d": "dir",
                                           "a/b/c/d/e": "dir", "a/b/c/d/e/deep.md": "doc", "index.mdq": "doc"}


def test_packages_are_recognised(tmp_path):
    root = tmp_path / "p"
    root.mkdir()
    shutil.copy(REPO / "samples" / "10-packages" / "secret.mdq.age", root)
    assert kinds(list_files(root)) == {"secret.mdq.age": "package"}


def test_a_huge_tree_is_cut(monkeypatch, tmp_path):
    for i in range(30):
        (tmp_path / f"d{i:02}").mkdir()
    monkeypatch.setattr(project, "MAX_ENTRIES", 10)
    tree = list_files(tmp_path)
    assert tree.truncated and len(tree.entries) == 10


def test_too_deep_is_not_followed(monkeypatch, tmp_path):
    (tmp_path / "1" / "2" / "3").mkdir(parents=True)
    monkeypatch.setattr(project, "MAX_DEPTH", 2)
    assert set(kinds(list_files(tmp_path))) == {"1", "1/2"}


def client(root: Path, entry: str | None) -> TestClient:
    return TestClient(create_app(root, entry, Guard(8000, TOKEN)), base_url="http://127.0.0.1:8000",
                      headers={"X-MDQ-Token": TOKEN})


def test_api_lists_everything_only_when_asked(vault):
    c = client(vault, "index.mdq")
    everything = c.get("/api/tree", params={"all": "true"}).json()
    assert {"path": "photo.png", "kind": "image"} in everything["entries"]
    documents = c.get("/api/tree").json()
    assert {e["kind"] for e in documents["entries"]} <= {"dir", "doc", "package"}
    assert all("secret" not in e["path"] and not e["path"].startswith((".", "link", "node_modules"))
               for e in everything["entries"])


# --- the page ---------------------------------------------------------------------------------------------


@pytest.fixture
def wiki(tmp_path) -> Path:
    root = tmp_path / "wiki"
    shutil.copytree(WIKI, root)
    (root / "guides" / "deep" / "deeper").mkdir(parents=True)
    (root / "guides" / "deep" / "deeper" / "bottom.md").write_text("# Bottom\n")
    (root / "people.csv").write_text("name,team\nAna,core\n")
    return root


def rendered(page) -> None:
    expect(page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))


@pytest.mark.browser
def test_the_explorer_shows_everything_with_icons(serve, open_page, wiki):
    w = open_page(serve(wiki, "index.mdq"))
    p = w.page
    expect(p.locator("#mdqr-tree li[data-path='guides/deep/deeper/bottom.md'] .file")).to_have_text("bottom.md")
    assert p.locator("#mdqr-tree li[data-path='assets/overview.svg'] .other-file, "
                     "#mdqr-tree li[data-path='assets/overview.svg'] span").count() >= 1
    assert p.locator("#mdqr-tree .icon-dir").count() == p.locator("#mdqr-tree summary").count() >= 4
    assert p.locator("#mdqr-tree li[data-path='index.mdq'] .icon-mdq").count() == 1
    assert p.locator("#mdqr-tree li[data-path='guides/setup.md'] .icon-doc").count() == 1
    assert p.locator("#mdqr-tree li[data-path='assets/overview.svg'] .icon-image").count() == 1
    assert p.locator("#mdqr-tree li[data-path='assets/overview.svg'] button").count() == 0  # listed, not opened
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_a_deep_document_opens(serve, open_page, wiki):
    w = open_page(serve(wiki, "index.mdq"))
    w.page.locator("#mdqr-tree .file", has_text="bottom.md").click()
    expect(w.page.locator("#mdqr-path")).to_have_text("guides/deep/deeper/bottom.md")
    expect(w.page.locator("#mdqr-tree [aria-current=page]")).to_have_text("bottom.md")


@pytest.mark.browser
def test_a_data_file_opens_as_text(serve, open_page, wiki):
    w = open_page(serve(wiki, "index.mdq"))
    w.page.locator("#mdqr-tree .data-file", has_text="people.csv").click()
    expect(w.page.locator("#mdqr-source")).to_be_visible()
    expect(w.page.locator("#mdqr-source-text")).to_contain_text("Ana,core")


@pytest.mark.browser
def test_folded_folders_are_remembered(serve, open_page, wiki):
    w = open_page(serve(wiki, "index.mdq"))
    p = w.page
    p.locator("#mdqr-tree li[data-path='reference'] > details > summary").click()
    expect(p.locator("#mdqr-tree .file", has_text="api.md")).to_be_hidden()
    # The browser fires `toggle` (which saves the folded folders) a moment after the click; wait for the save, or
    # a fast reload can come first (seen on Victor's Mac).
    p.wait_for_function("() => Object.keys(localStorage).some((k) => k.startsWith('mdq-reader-folded:') "
                        "&& localStorage.getItem(k).includes('reference'))")
    p.reload()
    rendered(p)
    expect(p.locator("#mdqr-tree .file", has_text="api.md")).to_be_hidden()
    expect(p.locator("#mdqr-tree .file", has_text="setup.md")).to_be_visible()


@pytest.mark.browser
def test_collapse_folders_then_the_current_document_is_revealed(serve, open_page, wiki):
    w = open_page(serve(wiki, "index.mdq"))
    p = w.page
    p.click("#mdqr-collapse")
    expect(p.locator("#mdqr-tree .file", has_text="setup.md")).to_be_hidden()
    p.evaluate("import('/static/main.js').then(m => m.openDocument('guides/deep/deeper/bottom.md'))")
    expect(p.locator("#mdqr-tree .file", has_text="bottom.md")).to_be_visible()
    expect(p.locator("#mdqr-tree .file", has_text="api.md")).to_be_hidden()  # other folders stay folded


@pytest.mark.browser
@pytest.mark.security
def test_hostile_file_names_are_text(serve, open_page, tmp_path):
    root = tmp_path / "hostile"
    root.mkdir()
    (root / "index.md").write_text("# Home\n")
    (root / "<img src=x onerror=alert(1)>.png").write_bytes(b"x")
    w = open_page(serve(root, "index.md"))
    expect(w.page.locator("#mdqr-tree li", has_text="<img src=x")).to_have_count(1)
    assert w.page.locator("#mdqr-tree img").count() == 0 and w.dialogs == []


def test_explorer_code_builds_no_html_from_strings():
    text = (REPO / "src" / "mdq_reader" / "static" / "explorer.js").read_text()
    assert "innerHTML" not in text and "__TAURI" not in text
    main = (REPO / "src" / "mdq_reader" / "static" / "main.js").read_text()
    tree_code = main.split("function fileEntry", 1)[1].split("async function loadTree", 1)[0]
    assert "innerHTML" not in tree_code

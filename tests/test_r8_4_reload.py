"""R8.4 Reload: View > Reload (Cmd+R) reloads a document window like a browser's Reload. The page keeps its token
(so it still reaches the API), comes back on the document being read (`/?doc=...`, the launch document keeps
`/`), and re-reads the files from disk."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import expect

from test_r7_3_shell import TAURI

REPO = Path(__file__).resolve().parents[1]
WIKI = REPO / "samples" / "06-wiki"


@pytest.fixture
def wiki(tmp_path) -> Path:
    root = tmp_path / "wiki"
    shutil.copytree(WIKI, root)
    return root


def rendered(page) -> None:
    expect(page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))


@pytest.mark.browser
def test_reload_stays_on_the_document_and_keeps_the_token(serve, open_page, wiki):
    s = serve(wiki, "index.mdq")
    w = open_page(s)
    assert w.page.url == s.base + "/"  # the launch document keeps the bare address
    w.page.evaluate("import('/static/main.js').then(m => m.openDocument('guides/setup.md'))")
    expect(w.page.locator("#mdqr-path")).to_have_text("guides/setup.md")
    assert w.page.url == s.base + "/?doc=guides%2Fsetup.md"
    w.page.reload()
    rendered(w.page)
    assert w.page.inner_text("#mdqr-path") == "guides/setup.md"
    assert w.page.inner_text("#mdqr-document h1") == "Set up your machine"
    assert "TOKEN" not in w.page.inner_text("body")  # no "bad token" problem: the API still answers
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_reload_rereads_the_files(serve, open_page, wiki):
    s = serve(wiki, "index.mdq")
    w = open_page(s)
    w.page.evaluate("import('/static/main.js').then(m => m.openDocument('guides/deploy.md'))")
    expect(w.page.locator("#mdqr-document h1")).to_have_text("Deploy")
    page = wiki / "guides" / "deploy.md"
    page.write_text(page.read_text().replace("# Deploy", "# Deploy, edited elsewhere"))
    w.page.reload()
    rendered(w.page)
    assert w.page.inner_text("#mdqr-document h1") == "Deploy, edited elsewhere"


@pytest.mark.browser
def test_back_to_the_launch_document_drops_the_query(serve, open_page, wiki):
    s = serve(wiki, "index.mdq")
    w = open_page(s)
    w.page.evaluate("import('/static/main.js').then(m => m.openDocument('guides/setup.md'))")
    expect(w.page.locator("#mdqr-path")).to_have_text("guides/setup.md")
    w.page.go_back()
    expect(w.page.locator("#mdqr-path")).to_have_text("index.mdq")
    w.page.evaluate("import('/static/main.js').then(m => m.openDocument('index.mdq'))")
    expect(w.page.locator("#mdqr-path")).to_have_text("index.mdq")
    assert w.page.url == s.base + "/"


@pytest.mark.browser
def test_a_document_named_in_the_address_opens_first(serve, open_page, wiki):
    s = serve(wiki, "index.mdq")
    w = open_page(s, f"{s.base}/?doc=guides%2Fdeploy.md#t={s.token}")
    assert w.page.inner_text("#mdqr-path") == "guides/deploy.md"
    assert w.page.url == s.base + "/?doc=guides%2Fdeploy.md"  # token gone, document kept


@pytest.mark.browser
@pytest.mark.security
def test_the_address_cannot_open_a_file_outside_the_root(serve, open_page, wiki, tmp_path):
    (tmp_path / "secret.md").write_text("# secret")
    s = serve(wiki, "index.mdq")
    w = open_page(s, f"{s.base}/?doc=..%2Fsecret.md#t={s.token}")
    expect(w.page.locator("#mdqr-problems")).to_contain_text("MDQ_SECURITY_DENIED")  # the server refused it
    assert "secret" not in w.page.inner_text("#mdqr-document")


def test_view_menu_has_reload():
    lib = (TAURI / "src" / "lib.rs").read_text()
    assert '"reload", "Reload", true, Some("CmdOrCtrl+R")' in lib
    assert '"reload" => reload_front_window(app)' in lib
    body = lib.split("fn reload_front_window", 1)[1].split("\n}\n", 1)[0]
    assert 'starts_with("doc-")' in body and "window.reload()" in body  # document windows only, a real reload


def test_the_page_still_has_no_desktop_code():
    for f in (REPO / "src" / "mdq_reader" / "static").glob("*.js"):
        assert "__TAURI" not in f.read_text(), f.name

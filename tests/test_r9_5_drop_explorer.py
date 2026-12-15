"""R9.5 Drop on the Explorer: files and folders dropped on the Explorer are COPIED into the folder under the
pointer (POST /api/files, POST /api/folders). Nothing is ever overwritten: a taken name becomes "name 2". Everything
stays under the root: no hidden or linked folders, no packages, no path tricks in names."""
from __future__ import annotations

import asyncio
import os
import re
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from mdq_reader.api.app import create_app
from mdq_reader.api.security import Guard
from mdq_reader.host import files
from mdq_reader.host.files import CopyError, check_name, make_folder, save_file, target_folder, unique_names

REPO = Path(__file__).resolve().parents[1]
TOKEN = "t" * 43


@pytest.fixture
def project(tmp_path) -> Path:
    root = tmp_path / "vault"
    (root / "notes" / "deep").mkdir(parents=True)
    (root / "index.mdq").write_text("# Home\n")
    (root / "notes" / "a.md").write_text("# A\n")
    (root / ".git").mkdir()
    shutil.copy(REPO / "samples" / "10-packages" / "secret.mdq.age", root)
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, root / "link")
    return root


def visible(folder: Path) -> set[str]:
    return {p.name for p in folder.iterdir() if not p.name.startswith(".")}


async def chunks(*parts: bytes):
    for p in parts:
        yield p


def save(root, folder, name, *parts, **kw):
    return asyncio.run(save_file(root, folder, name, chunks(*parts), **kw))


# --- names and folders ------------------------------------------------------------------------------------


def test_numbered_names_keep_the_suffix():
    assert list(unique_names("notes.md"))[:3] == ["notes.md", "notes 2.md", "notes 3.md"]
    assert list(unique_names("secret.mdq.age"))[1] == "secret 2.mdq.age"
    assert list(unique_names("Folder"))[1] == "Folder 2"
    assert list(unique_names("my.report.md"))[1] == "my.report 2.md"
    assert list(unique_names("archive.tar.gz"))[1] == "archive 2.tar.gz"


@pytest.mark.parametrize("name", ["", ".", "..", "a/b", "a\\b", "../x", ".hidden", "a\x00b", "a\nb", " pad",
                                  "x" * 256])
def test_bad_names_are_refused(name):
    with pytest.raises(CopyError) as e:
        check_name(name)
    assert e.value.code == "MDQ_READER_BAD_NAME"


def test_ordinary_names_pass():
    for name in ["notes.md", "Q3 report (final).mdq", "café ☕.md", "a" * 200]:
        assert check_name(name) == name


@pytest.mark.parametrize("folder", ["..", "../outside", "link", "link/x", ".git", "notes/../..", "secret.mdq.age",
                                    "missing", "notes/a.md", "notes\\deep"])
def test_only_real_project_folders_are_targets(project, folder):
    with pytest.raises(CopyError):
        target_folder(project, folder)


def test_good_targets(project):
    assert target_folder(project, "") == project.resolve()
    assert target_folder(project, "notes/deep") == (project / "notes" / "deep").resolve()


# --- copying ----------------------------------------------------------------------------------------------


def test_a_file_is_copied_and_never_overwrites(project):
    first = save(project, "notes", "a.md", b"# New ", b"A\n")
    assert first.path == "notes/a 2.md" and first.renamed
    assert (project / "notes" / "a.md").read_text() == "# A\n"  # the original is untouched
    assert (project / "notes" / "a 2.md").read_text() == "# New A\n"
    second = save(project, "notes", "a.md", b"third")
    assert second.path == "notes/a 3.md"
    fresh = save(project, "", "new.md", b"x")
    assert fresh.path == "new.md" and not fresh.renamed


def test_an_oversized_file_leaves_nothing(project):
    before = sorted(os.listdir(project))
    with pytest.raises(CopyError) as e:
        save(project, "", "big.bin", b"x" * 10, b"y" * 10, max_bytes=15)
    assert e.value.status == 413
    assert sorted(os.listdir(project)) == before  # no partial file, no temp file


def test_a_cut_upload_leaves_nothing(project):
    async def broken():
        yield b"part"
        raise ConnectionError("gone")

    before = sorted(os.listdir(project))
    with pytest.raises(ConnectionError):
        asyncio.run(save_file(project, "", "cut.md", broken()))
    assert sorted(os.listdir(project)) == before


def test_folders_are_created_beside_existing_ones(project):
    assert make_folder(project, "", "notes").path == "notes 2"
    assert make_folder(project, "notes 2", "inner").path == "notes 2/inner"
    assert (project / "notes" / "a.md").exists() and visible(project / "notes 2") == {"inner"}


def test_give_up_after_many_copies(project, monkeypatch):
    monkeypatch.setattr(files, "MAX_TRIES", 3)
    for _ in range(2):
        make_folder(project, "", "x")
    make_folder(project, "", "x")
    with pytest.raises(CopyError) as e:
        make_folder(project, "", "x")
    assert e.value.status == 409


def test_a_copied_file_is_an_ordinary_file(project):
    copied = save(project, "", "plain.md", b"x")
    assert (project / copied.path).stat().st_mode & 0o777 == 0o644


# --- the API ----------------------------------------------------------------------------------------------


def client(root: Path, **headers) -> TestClient:
    return TestClient(create_app(root, "index.mdq", Guard(8000, TOKEN)), base_url="http://127.0.0.1:8000",
                      headers={"X-MDQ-Token": TOKEN, **headers})


def test_api_copies_files_and_folders(project):
    c = client(project)
    r = c.post("/api/files", params={"folder": "notes", "name": "a.md"}, content=b"# Dropped\n")
    assert r.status_code == 201 and r.json() == {"path": "notes/a 2.md", "renamed": True}
    r = c.post("/api/folders", params={"folder": "", "name": "Inbox"})
    assert r.status_code == 201 and r.json() == {"path": "Inbox", "renamed": False}
    r = c.post("/api/files", params={"folder": "Inbox", "name": "photo.png"}, content=b"\x89PNG")
    assert r.json()["path"] == "Inbox/photo.png"
    tree = {e["path"] for e in c.get("/api/tree", params={"all": "true"}).json()["entries"]}
    assert {"notes/a 2.md", "Inbox", "Inbox/photo.png"} <= tree


@pytest.mark.parametrize(("params", "status"), [
    ({"folder": "../outside", "name": "x.md"}, 400),
    ({"folder": "link", "name": "x.md"}, 404),
    ({"folder": "", "name": "../x.md"}, 400),
    ({"folder": "", "name": ".bashrc"}, 400),
    ({"folder": ".git", "name": "config"}, 400),
    ({"folder": "secret.mdq.age", "name": "x.md"}, 404),
    ({"folder": ""}, 422),
])
def test_api_refuses_escapes(project, tmp_path, params, status):
    r = client(project).post("/api/files", params=params, content=b"x")
    assert r.status_code == status and "error" in r.json()
    assert not (tmp_path / "outside" / "x.md").exists() and not (tmp_path / "x.md").exists()


def test_api_refuses_too_big_up_front(project, monkeypatch):
    monkeypatch.setattr("mdq_reader.api.app.MAX_COPY_BYTES", 4)
    r = client(project).post("/api/files", params={"name": "big.bin"}, content=b"12345")
    assert r.status_code == 413 and r.json()["error"]["code"] == "MDQ_READER_TOO_BIG"
    assert not (project / "big.bin").exists()


def test_api_needs_the_token_and_same_origin(project):
    no_token = TestClient(create_app(project, "index.mdq", Guard(8000, TOKEN)), base_url="http://127.0.0.1:8000")
    assert no_token.post("/api/files", params={"name": "x.md"}, content=b"x").status_code == 401
    other = client(project, Origin="https://evil.example")
    assert other.post("/api/folders", params={"name": "x"}).status_code == 403
    assert not (project / "x.md").exists() and not (project / "x").exists()


# --- the page ---------------------------------------------------------------------------------------------

# A drop as the page sees it. Chromium lets a page build a DataTransfer holding File objects; such items have no
# file-system entry, so the page's fallback (plain files) is used. Folders are tested with entry-like objects below.
DROP = """async ([selector, files]) => {
  const dt = new DataTransfer();
  for (const [name, text] of files) dt.items.add(new File([text], name));
  const target = document.querySelector(selector);
  target.dispatchEvent(new DragEvent("dragover", {dataTransfer: dt, bubbles: true, cancelable: true}));
  target.dispatchEvent(new DragEvent("drop", {dataTransfer: dt, bubbles: true, cancelable: true}));
}"""

# Entry-like objects, the shape webkitGetAsEntry gives for a dropped folder (readEntries answers in batches).
FOLDER = """async (spec) => {
  const drop = await import("/static/drop.js");
  function entry(name, value) {
    if (typeof value === "string") {
      return {name, isDirectory: false, file: (ok) => ok(new File([value], name))};
    }
    const children = Object.entries(value).map(([n, v]) => entry(n, v));
    return {name, isDirectory: true, createReader() {
      let given = false;
      return {readEntries(ok) { const out = given ? [] : children; given = true; ok(out); }};
    }};
  }
  const roots = Object.entries(spec.drop).map(([n, v]) => ({entry: entry(n, v)}));
  const found = await drop.collect(roots);
  const result = await drop.copyItems(found.items, spec.folder);
  return {result, hidden: found.hidden, line: drop.summary(result, spec.folder || "top", found)};
}"""


def rendered(page) -> None:
    expect(page.locator("#mdqr-status")).to_have_text(re.compile(r"^Rendered"))


@pytest.mark.browser
def test_dropping_files_on_a_folder_copies_them_there(serve, open_page, project):
    w = open_page(serve(project, "index.mdq"))
    rendered(w.page)
    w.page.evaluate(DROP, ["#mdqr-tree li[data-path='notes'] summary", [["a.md", "# Mine\n"], ["b.md", "# B\n"]]])
    expect(w.page.locator("#mdqr-drop-note")).to_have_text(
        "Copied 2 files into notes. 1 renamed because the name was taken.")
    expect(w.page.locator("#mdqr-tree li[data-path='notes/a 2.md']")).to_have_count(1)
    expect(w.page.locator("#mdqr-tree li[data-path='notes/b.md']")).to_have_count(1)
    assert (project / "notes" / "a.md").read_text() == "# A\n"
    assert (project / "notes" / "a 2.md").read_text() == "# Mine\n"
    assert w.errors == [] and w.foreign == []


@pytest.mark.browser
def test_dropping_on_a_file_or_empty_space_uses_its_folder(serve, open_page, project):
    w = open_page(serve(project, "index.mdq"))
    rendered(w.page)
    # the tree loads apart from the document: wait for the file to drop on (R11.4, seen once under load)
    expect(w.page.locator("#mdqr-tree li[data-path='notes/a.md'] button")).to_have_count(1)
    w.page.evaluate(DROP, ["#mdqr-tree li[data-path='notes/a.md'] button", [["beside.md", "x"]]])
    expect(w.page.locator("#mdqr-tree li[data-path='notes/beside.md']")).to_have_count(1)
    w.page.evaluate(DROP, ["#mdqr-files .pane-head", [["top.md", "x"], [".DS_Store", "x"]]])
    expect(w.page.locator("#mdqr-drop-note")).to_have_text("Copied 1 file into vault. 1 hidden item skipped.")
    assert (project / "top.md").exists() and not (project / ".DS_Store").exists()


@pytest.mark.browser
def test_a_dropped_folder_is_recreated_with_its_contents(serve, open_page, project):
    w = open_page(serve(project, "index.mdq"))
    rendered(w.page)
    spec = {"folder": "", "drop": {"notes": {"a.md": "# Dropped A\n", "sub": {"deep.md": "# Deep\n"},
                                             ".DS_Store": "junk"}}}
    out = w.page.evaluate(FOLDER, spec)
    assert out["result"]["copied"] == 2 and out["result"]["failed"] == [] and out["hidden"] == 1
    assert out["result"]["first"] == "notes 2"
    assert (project / "notes 2" / "a.md").read_text() == "# Dropped A\n"
    assert (project / "notes 2" / "sub" / "deep.md").read_text() == "# Deep\n"
    assert (project / "notes" / "a.md").read_text() == "# A\n"  # the existing folder is untouched
    assert out["line"] == "Copied 2 files into top. 1 renamed because the name was taken. 1 hidden item skipped."


@pytest.mark.browser
def test_a_refused_item_is_reported_and_the_rest_copied(serve, open_page, project):
    w = open_page(serve(project, "index.mdq"))
    rendered(w.page)
    out = w.page.evaluate(FOLDER, {"folder": "", "drop": {"ok.md": "x", "bad\\name.md": "x"}})
    assert out["result"]["copied"] == 1 and len(out["result"]["failed"]) == 1
    assert "1 not copied (bad\\name.md: not a plain file name" in out["line"]
    assert (project / "ok.md").exists()


@pytest.mark.browser
def test_text_dragged_inside_the_page_is_not_a_drop(serve, open_page, project):
    w = open_page(serve(project, "index.mdq"))
    rendered(w.page)
    prevented = w.page.evaluate("""() => {
      const dt = new DataTransfer();
      dt.setData("text/plain", "hello");
      const e = new DragEvent("drop", {dataTransfer: dt, bubbles: true, cancelable: true});
      document.querySelector("#mdqr-files").dispatchEvent(e);
      return e.defaultPrevented;
    }""")
    assert prevented is False
    expect(w.page.locator("#mdqr-drop-note")).to_be_hidden()


# --- static checks ----------------------------------------------------------------------------------------


def test_only_api_js_calls_fetch():
    static = REPO / "src" / "mdq_reader" / "static"
    assert "fetch(" not in (static / "drop.js").read_text()
    assert "innerHTML" not in (static / "drop.js").read_text()


def test_document_windows_give_drops_to_the_page():
    lib = (REPO / "desktop" / "src-tauri" / "src" / "lib.rs").read_text()
    document = lib[lib.index("fn show_document"):lib.index("\nfn ", lib.index("fn show_document"))]
    assert ".disable_drag_drop_handler()" in document
    show_start = lib[lib.index("fn show_start"):]
    show_start = show_start[:show_start.index("\n}\n")]
    assert "disable_drag_drop_handler" not in show_start

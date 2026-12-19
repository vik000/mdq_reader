"""R20.7 Move to Trash (the tree's menu, or Cmd+Backspace on a row) and Reveal in Finder (desktop app). Trash never
deletes for good: if the system has no Trash for the file, nothing changes. Versions stay in .mdq-reader, so a file
put back from the Trash keeps its history. Reveal asks the app, which checks the path is inside the window's
project (desktop/src-tauri: `inside_project`)."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from mdq_reader.host.files import CopyError
from mdq_reader.host.manage import trash
from r5_helpers import client

REPO = Path(__file__).resolve().parents[1]
LIB = REPO / "desktop" / "src-tauri" / "src" / "lib.rs"


@pytest.fixture
def project(tmp_path):
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes/a.md").write_text("# A\n")
    (tmp_path / "index.md").write_text("# Home\n")
    return tmp_path


def test_trash_moves_through_the_system_trash(project):
    sent: list[str] = []

    def fake(path: str) -> None:  # stands for send2trash: the file leaves the folder
        sent.append(path)
        Path(path).rename(project.parent / f"trashed-{Path(path).name}")

    moved = trash(project, "notes/a.md", to_trash=fake)
    assert moved.path == "notes/a.md" and moved.kind == "file"
    assert sent == [str((project / "notes/a.md").resolve())] and not (project / "notes/a.md").exists()


def test_when_the_trash_fails_nothing_changes(project):
    def refuses(path: str) -> None:
        raise PermissionError("no trash on this disk")

    with pytest.raises(CopyError) as e:
        trash(project, "notes", to_trash=refuses)
    assert e.value.code == "MDQ_READER_NOT_TRASHED" and (project / "notes/a.md").exists()


@pytest.mark.parametrize("path", [".mdq-reader", "../x", "/etc", "missing.md", "notes/a.md/x", ""])
def test_only_files_of_the_project(project, path):
    (project / ".mdq-reader").mkdir(exist_ok=True)
    with pytest.raises(CopyError):
        trash(project, path, to_trash=lambda p: pytest.fail("must not be called"))


def test_the_api_uses_the_real_trash_and_keeps_versions(project, tmp_path_factory, monkeypatch):
    home = tmp_path_factory.mktemp("home")  # send2trash's freedesktop Trash lives under $XDG_DATA_HOME
    monkeypatch.setenv("XDG_DATA_HOME", str(home))
    c = client(project, "index.md")
    c.put("/api/file", params={"path": "notes/a.md", "base": hashlib.sha256(b"# A\n").hexdigest()}, content=b"# A2\n")
    r = c.post("/api/files/trash", json={"path": "notes/a.md"})
    if r.status_code == 500:
        pytest.skip(f"no usable Trash here: {r.json()['error']['message']}")
    assert r.status_code == 200 and r.json()["path"] == "notes/a.md"
    assert not (project / "notes/a.md").exists()
    assert any(p.name == "a.md" for p in project.parent.rglob("a.md")) or any(home.rglob("a.md"))
    assert (project / ".mdq-reader/versions/notes/a.md/index.json").exists()  # the history stays


def test_the_app_checks_reveal_and_open_paths():
    rust = LIB.read_text(encoding="utf-8")
    assert '"/_desktop/reveal" | "/_desktop/open-file"' in rust
    body = rust[rust.index("fn inside_project"):rust.index("const SAFE_TO_OPEN")]
    for rule in ('*p == ".."', "p.starts_with('.')", "canonicalize()", "file.starts_with(&root)"):
        assert rule in body
    safe = re.search(r"const SAFE_TO_OPEN: &\[&str\] = &\[(.*?)\];", rust, re.DOTALL).group(1)
    for risky in ("app", "command", "sh", "exe", "html", "jar", "py", "scpt", "terminal", "pkg", "dmg"):
        assert f'"{risky}"' not in safe


# --- in a real browser --------------------------------------------------------------------------------------

@pytest.mark.browser
def test_trash_from_the_menu_opens_another_document(serve, open_page, project, tmp_path_factory, monkeypatch):
    from playwright.sync_api import expect
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path_factory.mktemp("home")))
    w = open_page(serve(project, "notes/a.md"))
    p = w.page
    expect(p.locator("#mdqr-document h1")).to_have_text("A")
    p.locator("#mdqr-tree li[data-path='notes/a.md'] .file").click(button="right")
    menu = p.get_by_role("menu", name="notes/a.md")
    expect(menu.get_by_role("menuitem", name="Reveal in Finder")).to_have_count(0)  # a browser: no Finder
    menu.get_by_role("menuitem", name="Move to Trash").click()
    note = p.locator("#mdqr-new-note")
    expect(note).not_to_have_text("")
    if "Not moved" in note.inner_text():
        pytest.skip(note.inner_text())
    expect(note).to_have_text("Moved notes/a.md to the Trash.")
    expect(p.locator("#mdqr-tree li[data-path='notes/a.md']")).to_have_count(0)
    expect(p.locator("#mdqr-document h1")).to_have_text("Home")  # another document is shown
    assert w.errors == []

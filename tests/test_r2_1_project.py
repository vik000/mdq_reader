"""R2.1: open a folder. The project's documents are listed (GET /api/tree), the folder's index document opens
first, and a folder without one opens with nothing selected."""
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from mdq_reader.api.app import create_app
from mdq_reader.api.security import TOKEN_HEADER, Guard
from mdq_reader.cli import _locate_folder
from mdq_reader.host import project
from mdq_reader.host.project import Tree, TreeEntry, default_entry, is_document, list_documents

SAMPLES = Path(__file__).parents[1] / "samples"
WIKI = SAMPLES / "06-wiki"
PORT = 8765
TOKEN = "test-token-0123456789"


def client_for(root: Path, entry: str | None) -> TestClient:
    return TestClient(create_app(root, entry, Guard(PORT, TOKEN)), base_url=f"http://127.0.0.1:{PORT}",
                      headers={TOKEN_HEADER: TOKEN})


def paths(tree: Tree) -> list[str]:
    return [e.path + ("/" if e.kind == "dir" else "") for e in tree.entries]


# --- listing ------------------------------------------------------------------------------------------------


def test_wiki_sample_is_listed_depth_first_folders_first():
    assert paths(list_documents(WIKI)) == [
        "guides/", "guides/deploy.md", "guides/setup.md",
        "reference/", "reference/api.md", "reference/glossary.md",
        "index.mdq",
    ]


def test_folders_without_documents_hidden_entries_and_other_files_are_left_out(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "logo.svg").write_text("<svg/>")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "notes.md").write_text("x")
    (tmp_path / ".mdq.yaml").write_text("a: 1")
    (tmp_path / ".draft.md").write_text("x")
    (tmp_path / "node_modules" / "pkg").mkdir(parents=True)
    (tmp_path / "node_modules" / "pkg" / "README.md").write_text("x")
    (tmp_path / "data.yaml").write_text("a: 1")
    (tmp_path / "Notes.MD").write_text("x")
    (tmp_path / "a.mdq").write_text("x")
    assert paths(list_documents(tmp_path)) == ["a.mdq", "Notes.MD"]


@pytest.mark.skipif(not hasattr(os, "symlink"), reason="no symlinks")
def test_symbolic_links_are_never_followed(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("x")
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.md").write_text("x")
    try:
        (root / "linked").symlink_to(outside, target_is_directory=True)
        (root / "link.md").symlink_to(outside / "secret.md")
    except OSError:
        pytest.skip("cannot create symlinks here")
    assert paths(list_documents(root)) == ["a.md"]


def test_a_huge_folder_is_listed_in_part(tmp_path, monkeypatch):
    monkeypatch.setattr(project, "MAX_ENTRIES", 3)
    for k in range(5):
        (tmp_path / f"{k}.md").write_text("x")
    tree = list_documents(tmp_path)
    assert tree.truncated and [e.path for e in tree.entries] == ["0.md", "1.md", "2.md"]


def test_deep_nesting_stops_at_the_depth_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(project, "MAX_DEPTH", 2)
    deep = tmp_path / "a" / "b" / "c"
    deep.mkdir(parents=True)
    (deep / "x.md").write_text("x")
    (tmp_path / "a" / "b" / "y.md").write_text("x")
    assert paths(list_documents(tmp_path)) == ["a/", "a/b/", "a/b/y.md"]


def test_root_must_be_a_folder(tmp_path):
    with pytest.raises(ValueError):
        list_documents(tmp_path / "missing")


@pytest.mark.parametrize(("name", "expected"), [("a.md", True), ("a.MDQ", True), ("a.markdown", False),
                                                ("a.md.txt", False), ("md", False)])
def test_is_document(name, expected):
    assert is_document(name) is expected


# --- the document that opens first --------------------------------------------------------------------------


def test_default_entry_order(tmp_path):
    assert default_entry(tmp_path) is None
    (tmp_path / "README.md").write_text("x")
    assert default_entry(tmp_path) == "README.md"
    (tmp_path / "index.md").write_text("x")
    assert default_entry(tmp_path) == "index.md"
    (tmp_path / "index.mdq").write_text("x")
    assert default_entry(tmp_path) == "index.mdq"


def test_default_entry_in_a_subfolder(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "index.md").write_text("x")
    assert default_entry(tmp_path, "docs") == "docs/index.md"
    assert default_entry(WIKI) == "index.mdq"


def test_locate_folder_for_serve(tmp_path):
    assert _locate_folder(WIKI, None) == (WIKI.resolve(), "index.mdq")
    assert _locate_folder(WIKI / "guides", WIKI) == (WIKI.resolve(), None)
    assert _locate_folder(tmp_path, None) == (tmp_path.resolve(), None)
    assert _locate_folder(WIKI, WIKI / "guides") is None  # the folder must be inside --root


def test_serve_accepts_a_folder(monkeypatch):
    from mdq_reader import cli

    seen = {}

    def fake_create_app(root, entry, guard, **options):  # R5.1: serve also passes the user policy
        seen.update(root=root, entry=entry)
        raise SystemExit(0)

    monkeypatch.setattr("mdq_reader.api.app.create_app", fake_create_app)
    with pytest.raises(SystemExit):
        cli.main(["serve", str(WIKI)])
    assert seen == {"root": WIKI.resolve(), "entry": "index.mdq"}


# --- API ----------------------------------------------------------------------------------------------------


def test_api_tree():
    r = client_for(WIKI, "index.mdq").get("/api/tree")
    assert r.status_code == 200
    body = r.json()
    assert body["root"] == "06-wiki" and body["truncated"] is False
    assert {"path": "guides/setup.md", "kind": "doc"} in body["entries"]
    assert {"path": "guides", "kind": "dir"} in body["entries"]


def test_api_tree_needs_the_token():
    c = TestClient(create_app(WIKI, "index.mdq", Guard(PORT, TOKEN)), base_url=f"http://127.0.0.1:{PORT}")
    assert c.get("/api/tree").status_code == 401


def test_a_folder_without_index_renders_nothing_until_a_document_is_picked(tmp_path):
    (tmp_path / "a.md").write_text("# A\n")
    c = client_for(tmp_path, None)
    assert c.post("/api/render", json={}).json() == {"path": None, "html": "", "diagnostics": [], "mode": "rich",
                                                     "rich_profile": False}
    assert c.get("/api/health").json()["entry"] is None
    r = c.post("/api/render", json={"path": "a.md"}).json()
    assert r["path"] == "a.md" and "<h1" in r["html"]


def test_every_wiki_document_renders_without_problems():
    c = client_for(WIKI, "index.mdq")
    for entry in list_documents(WIKI).entries:
        if entry.kind == "doc":
            r = c.post("/api/render", json={"path": entry.path}).json()
            assert r["diagnostics"] == [], entry.path
            assert r["html"], entry.path


def test_tree_entry_is_plain_data():
    assert TreeEntry("a.md", "doc") == TreeEntry("a.md", "doc")

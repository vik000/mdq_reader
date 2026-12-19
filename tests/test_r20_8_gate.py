"""R20.8 Gate for the Explorer and project files epic. Through the API, every R20 write (new page, folder, package,
rename, duplicate, move, trash): nothing is written or deleted outside the project's root, nothing existing is
overwritten, links out of the root are never followed, and a renamed or moved file keeps its versions."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from r5_helpers import client

HOSTILE = ["../x.md", "/etc/passwd", "a/../../x.md", ".mdq-reader/versions", "link/inside.md", "notes\\a.md",
           "notes/a.md\x00", "", ".hidden.md"]


def snapshot(folder: Path) -> dict[str, bytes | None]:
    out: dict[str, bytes | None] = {}
    for dirpath, dirnames, filenames in os.walk(folder):
        for name in dirnames + filenames:
            p = Path(dirpath) / name
            out[str(p.relative_to(folder))] = None if p.is_dir() or p.is_symlink() else p.read_bytes()
    return out


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "project"
    outside = tmp_path / "outside"
    for d in (root / "notes", root / "other", outside):
        d.mkdir(parents=True)
    (root / "index.md").write_text("# Home\n")
    (root / "notes/a.md").write_text("# A\n")
    (root / "other/a.md").write_text("# Other A\n")
    (root / ".hidden.md").write_text("# Hidden\n")
    (outside / "inside.md").write_text("# Outside\n")
    try:
        (root / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("no symbolic links here")
    return root, outside


def calls(path: str) -> list[tuple[str, dict]]:
    return [
        ("/api/files/rename", {"path": path, "name": "renamed.md"}),
        ("/api/files/rename", {"path": "notes/a.md", "name": path}),
        ("/api/files/duplicate", {"path": path}),
        ("/api/files/move", {"path": path, "folder": "other"}),
        ("/api/files/move", {"path": "index.md", "folder": path}),
        ("/api/files/move-check", {"path": path, "folder": "other"}),
        ("/api/files/trash", {"path": path}),
    ]


@pytest.mark.security
@pytest.mark.parametrize("path", HOSTILE)
def test_hostile_paths_change_nothing(world, path, monkeypatch):
    root, outside = world
    monkeypatch.setattr("send2trash.send2trash", lambda p: pytest.fail(f"trash asked for {p}"), raising=False)
    c = client(root, "index.md")
    before, before_out = snapshot(root), snapshot(outside)
    for url, body in calls(path):
        r = c.post(url, json=body)
        if url == "/api/files/move" and body["folder"] == "":
            continue  # folder \"\" is the top: index.md is already there (nothing moves)
        assert r.status_code in (400, 403, 404, 409, 422), (url, body, r.status_code, r.text)
    for folder in ([path] if path else []) + ["../up"]:  # "" is the top: a valid folder
        assert c.post("/api/folders", params={"folder": folder, "name": "x", "exact": "true"}).status_code >= 400
        assert c.post("/api/documents", params={"folder": folder, "name": "x"}).status_code >= 400
    assert snapshot(root) == before and snapshot(outside) == before_out


@pytest.mark.security
def test_nothing_existing_is_overwritten(world):
    root, _ = world
    c = client(root, "index.md")
    before = snapshot(root)
    assert c.post("/api/files/rename", json={"path": "notes/a.md", "name": "../index.md"}).status_code >= 400
    assert c.post("/api/files/move", json={"path": "notes/a.md", "folder": "other"}).status_code == 409
    assert c.post("/api/files/move", json={"path": "other", "folder": "other"}).status_code >= 400  # into itself
    assert c.post("/api/folders", params={"folder": "", "name": "notes", "exact": "true"}).status_code == 409
    (root / "notes/b.md").write_text("# B\n")
    before = snapshot(root)
    assert c.post("/api/files/rename", json={"path": "notes/a.md", "name": "b.md"}).status_code == 409
    assert snapshot(root) == before
    # a new page with a taken name gets a new name; the old page is untouched
    r = c.post("/api/documents", params={"folder": "notes", "name": "a"})
    assert r.status_code in (200, 201) and r.json()["path"] != "notes/a.md"
    assert (root / "notes/a.md").read_text() == "# A\n"


def test_renamed_and_moved_files_keep_their_versions(world):
    root, _ = world
    c = client(root, "index.md")
    c.put("/api/file", params={"path": "notes/a.md", "base": hashlib.sha256(b"# A\n").hexdigest()},
          content=b"# A2\n")
    assert c.post("/api/files/rename", json={"path": "notes/a.md", "name": "c.md"}).status_code in (200, 201)
    assert c.post("/api/files/move", json={"path": "notes/c.md", "folder": "other"}).status_code in (200, 201)
    assert (root / "other/c.md").read_text() == "# A2\n"
    versions = c.get("/api/versions", params={"path": "other/c.md"})
    assert versions.status_code == 200 and len(versions.json()["versions"]) >= 2
    assert not (root / ".mdq-reader/versions/notes/a.md").exists()


def test_duplicate_never_copies_links_out(world):
    root, outside = world
    (root / "notes/out").symlink_to(outside, target_is_directory=True)
    r = client(root, "index.md").post("/api/files/duplicate", json={"path": "notes"})
    assert r.status_code in (200, 201)
    copy = root / r.json()["path"]
    assert (copy / "a.md").exists() and not (copy / "out").exists()


def test_moved_reader_data_keeps_every_number_as_written(tmp_path):
    from mdq_reader.host.manage import rename
    (tmp_path / "a.md").write_text("# A\n")
    snap = tmp_path / ".mdq-reader/snapshots/a.md.json"
    snap.parent.mkdir(parents=True)
    snap.write_text('{"document": "a.md", "values": {"rate": 0.1000000000000000055511151231257827, "n": 1e400}}')
    rename(tmp_path, "a.md", "b.md")
    moved = (tmp_path / ".mdq-reader/snapshots/b.md.json").read_text()
    assert moved == '{"document": "b.md", "values": {"rate": 0.1000000000000000055511151231257827, "n": 1e400}}'

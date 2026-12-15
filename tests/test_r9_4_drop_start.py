"""R9.4 Drop on the start window: files and folders dropped on it open, one window each, at most 10 at once;
paths that are gone are reported. The shell's choice runs through `mdq-reader-app --drop-check PATH...`."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from test_r7_3_shell import TAURI, find_app

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"

pytestmark = pytest.mark.desktop


@pytest.fixture(autouse=True)
def own_app_folder(monkeypatch, tmp_path):
    """The app under test never touches the user's real settings, recent list or reopened windows, even if it is
    an old build that ignores a check flag and starts for real (R9.9: seen on Victor's Mac)."""
    monkeypatch.setenv("MDQ_READER_HOME", str(tmp_path / "app-home"))


@pytest.fixture(scope="module")
def app() -> Path:
    exe = find_app()
    if exe is None:
        pytest.skip("desktop app not built (cd desktop/src-tauri && cargo build)")
    return exe


def drop(app: Path, *paths: Path | str) -> dict:
    done = subprocess.run([str(app), "--drop-check", *map(str, paths)], capture_output=True, text=True, timeout=30,
                          check=True)
    return json.loads(done.stdout)


def test_files_and_folders_open_in_order(app):
    wiki, doc, package = SAMPLES / "06-wiki", SAMPLES / "13-loose-documents" / "links.md", \
        SAMPLES / "10-packages" / "secret.mdq.age"
    assert drop(app, wiki, doc, package) == {"open": [str(wiki), str(doc), str(package)], "skipped": []}


def test_gone_paths_are_skipped(app, tmp_path):
    out = drop(app, tmp_path / "gone.md", SAMPLES / "06-wiki")
    assert out == {"open": [str(SAMPLES / "06-wiki")], "skipped": [str(tmp_path / "gone.md")]}


def test_at_most_ten_at_once(app, tmp_path):
    files = []
    for i in range(13):
        f = tmp_path / f"d{i:02}.md"
        f.write_text("# x\n")
        files.append(str(f))
    out = drop(app, *files)
    assert out["open"] == files[:10] and out["skipped"] == files[10:]


def test_only_the_start_window_reacts_to_native_drops():
    lib = (TAURI / "src" / "lib.rs").read_text()
    assert "WindowEvent::DragDrop(drop) if window.label() == START" in lib
    assert "dropped_on_start(window.app_handle(), paths)" in lib
    show_start = lib.split("fn show_start", 1)[1].split("\n}\n", 1)[0]
    assert "disable_drag_drop_handler" not in show_start  # the start window keeps the native drop handler


def test_the_start_page_invites_drops():
    html = (REPO / "desktop" / "ui" / "index.html").read_text()
    css = (REPO / "desktop" / "ui" / "start.css").read_text()
    assert "drop files and folders here" in html and "body.dropping" in css

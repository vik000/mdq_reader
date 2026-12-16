"""R14.13: the app is called MDQ Studio everywhere the user sees a name, and keeps its internal ids and folders."""
from __future__ import annotations

import json
import re
from pathlib import Path

from mdq_reader.host import userdir

REPO = Path(__file__).resolve().parent.parent
TAURI = REPO / "desktop" / "src-tauri"
STATIC = REPO / "src" / "mdq_reader" / "static"
NAME = "MDQ Studio"

# Files whose text the user sees (window titles, menus, dialogs, pages). None may say the old name.
USER_FACING = [
    TAURI / "tauri.conf.json",
    TAURI / "src" / "lib.rs",
    REPO / "desktop" / "ui" / "index.html",
    STATIC / "index.html",
    STATIC / "main.js",
]


def conf() -> dict:
    return json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))


def test_product_name_is_mdq_studio():
    """productName names the .app bundle, the DMG and the Mac menu bar."""
    assert conf()["productName"] == NAME


def test_identifier_and_binary_are_kept():
    """The identifier names the settings folder; changing it would leave settings and Recent files behind."""
    c = conf()
    assert c["identifier"] == "dev.mdq.reader" == userdir.APP_ID
    assert c["mainBinaryName"] == "mdq-reader-app"


def test_project_data_folder_is_kept():
    from mdq_reader.host import snapshots, versions

    assert versions.VERSIONS_DIR.startswith(".mdq-reader/")
    assert snapshots.SNAPSHOT_DIR.startswith(".mdq-reader/")


def test_no_user_facing_old_name():
    for path in USER_FACING:
        text = path.read_text(encoding="utf-8")
        if path.name == "lib.rs":
            text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("//"))
        assert "MDQ Reader" not in text, path
        assert not re.search(r"[\"'`>·] ?mdq-reader[\"'`<]", text) or path.name == "main.js", path


def test_page_and_window_titles():
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert f"<title>{NAME}</title>" in page
    assert f'<span class="app">{NAME}</span>' in page
    assert f"<h1>{NAME}</h1>" in (REPO / "desktop" / "ui" / "index.html").read_text(encoding="utf-8")
    main = (STATIC / "main.js").read_text(encoding="utf-8")
    assert f"`${{result.path}} · {NAME}`" in main


def test_mac_menu_and_dialogs():
    rust = (TAURI / "src" / "lib.rs").read_text(encoding="utf-8")
    assert f'Some("About {NAME}")' in rust
    assert f'.title(format!("{{title}} · {NAME}"))' in rust
    assert rust.count(f'.title("{NAME}")') >= 3  # start window, document fallback, error dialog


def test_moved_note_uses_new_name(tmp_path):
    legacy, target = tmp_path / "old", tmp_path / "new"
    legacy.mkdir()
    target.mkdir()
    (legacy / "settings.json").write_text("{}", encoding="utf-8")
    userdir.migrate(legacy, target)
    assert (legacy / userdir.MOVED_NOTE).read_text(encoding="utf-8").startswith(f"{NAME} no longer uses this folder")

"""R12.9 (Victor): Cmd+N brings up the start window again (open a file or folder, recent files, drop files) and
it has New project…, the same as File > New Project…. One start window at most: an open one comes to the front."""
from pathlib import Path

DESKTOP = Path(__file__).resolve().parents[1] / "desktop"
LIB = (DESKTOP / "src-tauri" / "src" / "lib.rs").read_text()


def test_cmd_n_is_new_window_and_shows_the_start_window():
    assert 'MenuItem::with_id(app, "new-window", "New Window", true, Some("CmdOrCtrl+N"))' in LIB
    assert '"new-window" => show_start(app),' in LIB
    file_menu = LIB[LIB.index('"File",'):LIB.index("let edit =")]
    assert file_menu.index("&new_window") < file_menu.index("&new_project_item")
    # Cmd+Shift+N stays New Project…
    assert 'Some("CmdOrCtrl+Shift+N")' in LIB


def test_show_start_never_makes_a_second_start_window():
    show = LIB[LIB.index("fn show_start"):]
    show = show[: show.index("\n}\n")]
    assert show.index("get_webview_window(START)") < show.index("set_focus") < show.index("WebviewWindowBuilder")


def test_the_start_window_has_new_project():
    html = (DESKTOP / "ui" / "index.html").read_text()
    js = (DESKTOP / "ui" / "start.js").read_text()
    assert 'id="new-project"' in html
    assert 'invoke("start_new_project")' in js
    command = LIB[LIB.index("fn start_new_project"):]
    assert command[: command.index("\n}\n")].count("new_project(&app, None)") == 1

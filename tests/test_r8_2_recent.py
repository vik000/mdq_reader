"""R8.2 Recent files: `recent.json` in the app's folder (10 entries, newest first, paths only), File > Open Recent
and the start window's list. The shell's list logic runs through `mdq-reader-app --recent-check` (no window)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_r7_3_shell import TAURI, find_app, wait_for

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"
UI = REPO / "desktop" / "ui"

pytestmark = pytest.mark.desktop


@pytest.fixture(scope="module")
def app() -> Path:
    exe = find_app()
    if exe is None:
        pytest.skip("desktop app not built (cd desktop/src-tauri && cargo build)")
    return exe


@pytest.fixture
def home(tmp_path) -> Path:
    return tmp_path / "home"


def recent(app: Path, home: Path, *args: str | Path, ok: bool = True) -> dict:
    env = {**os.environ, "MDQ_READER_HOME": str(home)}
    done = subprocess.run([str(app), "--recent-check", *map(str, args)], capture_output=True, text=True, env=env,
                          timeout=30, check=False)
    out = json.loads(done.stdout.strip().splitlines()[-1]) if done.stdout.strip() else {}
    if ok:
        assert done.returncode == 0 and out.get("ok"), (done.returncode, done.stdout, done.stderr)
    return out


def paths(out: dict) -> list[str]:
    return [e["path"] for e in out["entries"]]


def make_files(tmp_path: Path, n: int) -> list[Path]:
    files = []
    for i in range(n):
        f = tmp_path / "docs" / f"doc{i:02}.md"
        f.parent.mkdir(exist_ok=True)
        f.write_text(f"# {i}\n")
        files.append(f)
    return files


def test_empty_at_first(app, home):
    assert recent(app, home, "list")["entries"] == []
    assert not (home / "recent.json").exists()  # nothing written until something is opened


def test_add_puts_newest_first_and_moves_a_reopened_path_to_the_top(app, home, tmp_path):
    a, b, c = make_files(tmp_path, 3)
    recent(app, home, "add", a)
    recent(app, home, "add", b)
    recent(app, home, "add", c)
    assert paths(recent(app, home, "list")) == [str(c), str(b), str(a)]
    assert paths(recent(app, home, "add", a)) == [str(a), str(c), str(b)]  # no duplicate


def test_kinds_and_names(app, home):
    out = recent(app, home, "add", SAMPLES / "06-wiki", SAMPLES / "06-wiki" / "index.mdq",
                 SAMPLES / "10-packages" / "secret.mdq.age")
    by_name = {e["name"]: e for e in out["entries"]}
    assert by_name["06-wiki"]["kind"] == "folder"
    assert by_name["index.mdq"]["kind"] == "file"
    assert by_name["secret.mdq.age"]["kind"] == "package"
    assert by_name["index.mdq"]["folder"].endswith("samples/06-wiki")


def test_paths_are_stored_absolute_and_real(app, home, tmp_path):
    (doc,) = make_files(tmp_path, 1)
    link = tmp_path / "link.md"
    link.symlink_to(doc)
    assert paths(recent(app, home, "add", link)) == [str(doc.resolve())]


def test_capped_at_ten(app, home, tmp_path):
    files = make_files(tmp_path, 12)
    out = recent(app, home, "add", *files)
    assert len(out["entries"]) == 10
    assert paths(out)[0] == str(files[-1]) and str(files[0]) not in paths(out) and str(files[1]) not in paths(out)


def test_a_missing_path_is_kept_and_marked_until_removed(app, home, tmp_path):
    a, b = make_files(tmp_path, 2)
    recent(app, home, "add", a, b)
    a.unlink()
    out = recent(app, home, "list")
    assert [(e["name"], e["missing"]) for e in out["entries"]] == [("doc01.md", False), ("doc00.md", True)]
    assert paths(recent(app, home, "remove", a)) == [str(b)]


def test_prune_drops_missing_paths(app, home, tmp_path):
    a, b, c = make_files(tmp_path, 3)
    recent(app, home, "add", a, b, c)
    a.unlink()
    c.unlink()
    assert paths(recent(app, home, "prune")) == [str(b)]


def test_clear(app, home, tmp_path):
    recent(app, home, "add", *make_files(tmp_path, 3))
    assert recent(app, home, "clear")["entries"] == []
    assert json.loads((home / "recent.json").read_text()) == {"version": 1, "entries": []}


def test_a_path_that_does_not_exist_cannot_be_added(app, home, tmp_path):
    out = recent(app, home, "add", tmp_path / "nope.md", ok=False)
    assert out["ok"] is False and "cannot remember" in out["error"]


def test_the_file_is_paths_only(app, home):
    """D4: an encrypted package is remembered by its path; no key, passphrase or content is ever written."""
    recent(app, home, "add", SAMPLES / "10-packages" / "secret.mdq.age")
    stored = json.loads((home / "recent.json").read_text())
    assert stored["version"] == 1
    assert set(stored["entries"][0]) == {"path", "kind", "opened"}
    text = (home / "recent.json").read_text()
    assert "harbour" not in text and "AGE-SECRET-KEY" not in text
    if os.name == "posix":
        assert (home / "recent.json").stat().st_mode & 0o777 == 0o600


def test_a_crash_while_writing_leaves_the_previous_list(app, home, tmp_path):
    a, b = make_files(tmp_path, 2)
    recent(app, home, "add", a)
    before = (home / "recent.json").read_text()
    out = recent(app, home, "add", b, "--crash-before-rename", ok=False)
    assert out == {}  # the process stopped half-way, before printing anything
    assert (home / "recent.json").read_text() == before
    assert json.loads(before)["entries"][0]["path"] == str(a)
    # The next run reads the old list and writes normally (the stray temporary file is ignored).
    assert paths(recent(app, home, "add", b)) == [str(b), str(a)]


@pytest.mark.parametrize("content", [
    "",
    "{not json",
    '{"version": 1, "entries": [{"path": "/x", "kind": "file"',  # cut off half-way
    '{"version": 99, "entries": [{"path": "/x", "kind": "file", "opened": 1}]}',
    '[1, 2, 3]',
    '{"version": 1, "entries": "oops"}',
    '{"version": 1, "entries": [{"path": "/x", "kind": "secret", "opened": 1}]}',
])
def test_a_damaged_file_reads_as_an_empty_list(app, home, content):
    home.mkdir(parents=True)
    (home / "recent.json").write_text(content)
    assert recent(app, home, "list")["entries"] == []


def test_odd_entries_are_dropped_when_read(app, home, tmp_path):
    (doc,) = make_files(tmp_path, 1)
    home.mkdir(parents=True)
    entry = {"path": str(doc), "kind": "file", "opened": 1}
    many = [{"path": f"/tmp/many-{i}.md", "kind": "file", "opened": 1} for i in range(20)]
    (home / "recent.json").write_text(json.dumps({"version": 1, "entries": [
        {"path": "relative/doc.md", "kind": "file", "opened": 1}, entry, entry, *many]}))
    out = recent(app, home, "list")
    assert paths(out)[0] == str(doc) and len(out["entries"]) == 10 and paths(out).count(str(doc)) == 1


def test_a_huge_file_is_ignored(app, home):
    home.mkdir(parents=True)
    (home / "recent.json").write_text('{"version": 1, "entries": []}' + " " * (2 * 1024 * 1024))
    assert recent(app, home, "list")["entries"] == []


# The app itself: opening something puts it in the list.

needs_display = pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("xvfb-run")),
                                   reason="window tests need Linux with xvfb-run")


@needs_display
def test_opening_a_folder_in_the_app_remembers_it(app, home, tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("MDQ_READER_SIDECAR",)}
    env.update(MDQ_READER_HOME=str(home), MDQ_READER_DEV_PYTHON=sys.executable)
    wiki = SAMPLES / "06-wiki"
    proc = subprocess.Popen(["dbus-run-session", "--", "xvfb-run", "-a", str(app), str(wiki)], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        def remembered() -> bool:
            try:
                return json.loads((home / "recent.json").read_text())["entries"][0]["path"] == str(wiki.resolve())
            except (OSError, ValueError, KeyError, IndexError):
                return False

        assert wait_for(remembered, 60), "the opened folder was not added to recent.json"
    finally:
        os.killpg(proc.pid, 9)
        proc.wait(10)


# Menu and permissions (static checks of the shell's source).

def test_file_menu_has_open_recent_with_clear_menu():
    lib = (TAURI / "src" / "lib.rs").read_text()
    for needle in ('Submenu::with_id(app, "open-recent", "Open Recent", true)', '"recent-clear", "Clear Menu"',
                   "!view.missing", 'id if id.starts_with("recent-") => on_recent_menu(app, id)'):
        assert needle in lib, needle


def test_only_the_start_window_gets_the_recent_commands():
    start = json.loads((TAURI / "capabilities" / "start.json").read_text())
    assert start["windows"] == ["start"]
    assert {"allow-recent-list", "allow-open-recent", "allow-forget-recent"} <= set(start["permissions"])
    assert '"recent_list", "open_recent", "forget_recent"' in (TAURI / "build.rs").read_text()


def test_open_recent_only_opens_paths_in_the_list():
    lib = (TAURI / "src" / "lib.rs").read_text()
    body = lib.split("fn open_recent_path", 1)[1].split("\n}\n", 1)[0]
    assert ".find(path)" in body and "Some(entry) if !entry.missing() => open_path" in body


# The start window's list, in a real browser with the app's commands stubbed.

STUB = """
window.__calls = [];
window.__entries = %s;
window.__TAURI__ = { core: { invoke: async (cmd, args) => {
  window.__calls.push([cmd, args || null]);
  if (cmd === "recent_list") return window.__entries;
  if (cmd === "forget_recent") window.__entries = window.__entries.filter(e => e.path !== args.path);
  return null;
} } };
"""


@pytest.mark.browser
def test_the_start_window_lists_recent_entries(browser):
    entries = [
        {"path": "/u/v/report.mdq", "name": "report.mdq", "folder": "~/v", "kind": "package", "missing": False},
        {"path": "/u/v/gone.md", "name": "gone.md", "folder": "~/v", "kind": "file", "missing": True},
        {"path": "/u/v/<img src=x onerror=alert(1)>", "name": "<img src=x onerror=alert(1)>", "folder": "~/v",
         "kind": "file", "missing": False},
    ]
    ctx = browser.new_context()
    try:
        page = ctx.new_page()
        page.add_init_script(STUB % json.dumps(entries))
        page.goto((UI / "index.html").as_uri())
        page.wait_for_selector("#recent:not([hidden]) li")
        rows = page.locator("#recent-list li")
        assert rows.count() == 3
        assert page.locator("#recent-list img").count() == 0  # names are text, never HTML
        assert "<img src=x" in rows.nth(2).inner_text()
        gone = rows.nth(1)
        assert gone.get_attribute("class") == "missing"
        assert gone.locator("button.entry").is_disabled() and "not found" in gone.inner_text()
        rows.nth(0).locator("button.entry").click()
        gone.locator("button.remove").click()
        page.wait_for_function("document.querySelectorAll('#recent-list li').length === 2")
        calls = page.evaluate("window.__calls")
        assert ["open_recent", {"path": "/u/v/report.mdq"}] in calls
        assert ["forget_recent", {"path": "/u/v/gone.md"}] in calls
    finally:
        ctx.close()


@pytest.mark.browser
def test_the_start_window_hides_an_empty_list(browser):
    ctx = browser.new_context()
    try:
        page = ctx.new_page()
        page.add_init_script(STUB % "[]")
        page.goto((UI / "index.html").as_uri())
        page.wait_for_function("window.__calls.length > 0")
        assert page.locator("#recent").is_hidden()
    finally:
        ctx.close()


def test_start_page_never_uses_inner_html():
    assert "innerHTML" not in (UI / "start.js").read_text()

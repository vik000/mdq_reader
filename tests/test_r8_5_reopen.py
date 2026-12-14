"""R8.5 Reopen windows: `session.json` (each document window's path, document, size and position) is kept up to
date while the app runs, and the windows come back at the next launch. Missing paths are skipped with a notice,
encrypted packages come back locked, and File > Reopen Windows at Launch turns it off.

The session file code runs through `mdq-reader-app --session-check` (no window); the launch itself runs under xvfb
on Linux."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_r7_3_shell import TAURI, find_app

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"
WIKI = SAMPLES / "06-wiki"
SECRET = SAMPLES / "10-packages" / "secret.mdq.age"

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


def check(app: Path, home: Path, *args: str, ok: bool = True) -> dict:
    env = {**os.environ, "MDQ_READER_HOME": str(home)}
    done = subprocess.run([str(app), "--session-check", *args], capture_output=True, text=True, env=env, timeout=30,
                          check=False)
    out = json.loads(done.stdout.strip().splitlines()[-1]) if done.stdout.strip() else {}
    if ok:
        assert done.returncode == 0 and out.get("ok"), (done.stdout, done.stderr)
    return out


def write(app: Path, home: Path, windows: list[dict], *flags: str, ok: bool = True) -> dict:
    return check(app, home, "write", json.dumps(windows), *flags, ok=ok)


def win(path: Path | str, **extra) -> dict:
    return {"path": str(path), "document": None, "width": 1000, "height": 700, "x": 50, "y": 40, **extra}


def test_nothing_to_reopen_at_first(app, home):
    out = check(app, home, "plan")
    assert out["open"] == [] and out["skipped"] == [] and out["reopen"] is True


def test_write_and_read_back(app, home):
    out = write(app, home, [win(WIKI, document="guides/setup.md"), win(SAMPLES / "13-loose-documents")])
    assert [o["window"] for o in out["open"]] == [win(WIKI, document="guides/setup.md"),
                                                 win(SAMPLES / "13-loose-documents")]
    assert out["open"][0]["address"] == "http://127.0.0.1:1/?doc=guides%2Fsetup.md#t=TOKEN"
    assert out["open"][1]["address"] == "http://127.0.0.1:1/#t=TOKEN"  # launch document: bare address
    stored = json.loads((home / "session.json").read_text())
    assert stored["version"] == 1 and len(stored["windows"]) == 2


def test_missing_paths_are_skipped_and_reported(app, home, tmp_path):
    gone = tmp_path / "gone.mdq"
    out = write(app, home, [win(gone), win(WIKI)])
    assert [o["window"]["path"] for o in out["open"]] == [str(WIKI)]
    assert out["skipped"] == [str(gone)]


def test_an_encrypted_package_comes_back_locked(app, home):
    out = write(app, home, [win(SECRET, document="secret.mdq.age/notes.md"), win(WIKI)])
    assert [o["locked"] for o in out["open"]] == [True, False]
    text = (home / "session.json").read_text()
    assert "harbour" not in text and "AGE-SECRET-KEY" not in text  # D4: paths only, never a key
    assert set(json.loads(text)["windows"][0]) == {"path", "document", "width", "height", "x", "y"}


@pytest.mark.parametrize("document", ["../secret.md", "/etc/passwd", "a/../../b.md", "a//b.md", "a\\b.md", "",
                                      "./a.md", "a\nb.md"])
def test_an_odd_document_is_dropped(app, home, document):
    out = write(app, home, [win(WIKI, document=document)])
    assert out["open"][0]["window"]["document"] is None
    assert out["open"][0]["address"] == "http://127.0.0.1:1/#t=TOKEN"


def test_sizes_and_positions_are_kept_sane(app, home):
    out = write(app, home, [win(WIKI, width=10, height=99999999, x=1e12, y=5),
                            win(WIKI, x=None, y=None), win(WIKI, x=-200, y=-30)])
    a, b, c = (o["window"] for o in out["open"])
    assert (a["width"], a["height"]) == (480, 20000) and a["x"] is None and a["y"] is None  # both or neither
    assert b["x"] is None and b["y"] is None
    assert (c["x"], c["y"]) == (-200, -30)  # a second screen to the left is fine; the app checks the screens


def test_relative_paths_are_dropped(app, home):
    out = write(app, home, [win("samples/06-wiki"), win(WIKI)])
    assert [o["window"]["path"] for o in out["open"]] == [str(WIKI)]


def test_at_most_twenty_windows(app, home):
    assert len(write(app, home, [win(WIKI)] * 30)["open"]) == 20


@pytest.mark.parametrize("content", ["", "{", "[]", '{"version": 2, "windows": []}', '{"version": 1, "windows": 3}',
                                     '{"version": 1, "windows": [{"width": 5}]}'])
def test_a_damaged_file_reopens_nothing(app, home, content):
    home.mkdir(parents=True)
    (home / "session.json").write_text(content)
    assert check(app, home, "plan")["open"] == []


def test_a_crash_while_writing_leaves_the_previous_session(app, home):
    write(app, home, [win(WIKI)])
    before = (home / "session.json").read_text()
    assert write(app, home, [win(SECRET)], "--crash-before-rename", ok=False) == {}
    assert (home / "session.json").read_text() == before


def test_the_setting_turns_it_off_and_on(app, home):
    write(app, home, [win(WIKI)])
    off = check(app, home, "reopen", "off")
    assert off["reopen"] is False and off["open"] == []
    assert json.loads((home / "desktop.json").read_text()) == {"version": 1, "reopen_windows": False}
    assert check(app, home, "reopen", "on")["open"] != []


def test_file_menu_has_the_setting():
    lib = (TAURI / "src" / "lib.rs").read_text()
    assert '"reopen-windows", "Reopen Windows at Launch", true, reopen_on' in lib
    assert '"reopen-windows" => toggle_reopen(app)' in lib


# The app itself (Linux, virtual display).

needs_display = pytest.mark.skipif(
    not (sys.platform.startswith("linux") and shutil.which("xvfb-run") and shutil.which("dbus-run-session")
         and shutil.which("xdotool")),
    reason="window tests need Linux with xvfb-run, dbus-run-session and xdotool")


def run_session(app: Path, home: Path, tmp_path: Path, body: str, *args: str) -> str:
    """Start the app (with `args`) in a private display and D-Bus session, run `body` (sh) while it runs, stop it."""
    script = tmp_path / "run.sh"
    script.write_text(f"""#!/bin/sh
"{app}" {' '.join(f'"{a}"' for a in args)} &
APP=$!
{body}
kill $APP
wait $APP 2>/dev/null
""")
    script.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in ("MDQ_READER_SIDECAR", "DBUS_SESSION_BUS_ADDRESS")}
    env.update(MDQ_READER_HOME=str(home), MDQ_READER_DEV_PYTHON=sys.executable)
    done = subprocess.run(["dbus-run-session", "--", "xvfb-run", "-a", str(script)], capture_output=True, text=True,
                          timeout=180, env=env, start_new_session=True, check=False)
    return done.stdout + "\n--- stderr ---\n" + done.stderr[-3000:]


WAIT_TITLE = """
for i in $(seq 1 300); do
  xdotool search --name "{title}" >/dev/null 2>&1 && {{ echo "FOUND {title}"; break; }}
  sleep 0.1
done
"""


@needs_display
def test_windows_come_back_on_their_documents(app, home, tmp_path):
    write(app, home, [win(WIKI, document="guides/setup.md"), win(SAMPLES / "13-loose-documents"),
                      win(tmp_path / "gone")])
    out = run_session(app, home, tmp_path, WAIT_TITLE.format(title="guides/setup.md · mdq-reader")
                      + WAIT_TITLE.format(title="README.md · mdq-reader")
                      + 'echo "SIDECARS $(pgrep -P $APP -f mdq_reader.sidecar | wc -l)"\n')
    assert "FOUND guides/setup.md · mdq-reader" in out, out
    assert "FOUND README.md · mdq-reader" in out, out
    assert "SIDECARS 2" in out, out  # the missing path was skipped (with a notice), not opened


@needs_display
def test_an_opened_window_is_recorded(app, home, tmp_path):
    out = run_session(app, home, tmp_path, WAIT_TITLE.format(title="index.mdq · mdq-reader") + "sleep 1\n", str(WIKI))
    assert "FOUND" in out, out
    windows = json.loads((home / "session.json").read_text())["windows"]
    assert [w["path"] for w in windows] == [str(WIKI.resolve())]
    assert windows[0]["document"] is None and windows[0]["width"] >= 480


@needs_display
def test_with_the_setting_off_the_start_window_opens_instead(app, home, tmp_path):
    write(app, home, [win(WIKI)])
    check(app, home, "reopen", "off")
    out = run_session(app, home, tmp_path, WAIT_TITLE.format(title="^MDQ Reader$")
                      + 'echo "SIDECARS $(pgrep -P $APP -f mdq_reader.sidecar | wc -l)"\n')
    assert "FOUND ^MDQ Reader$" in out and "SIDECARS 0" in out, out


@needs_display
def test_a_path_on_the_command_line_opens_only_that(app, home, tmp_path):
    write(app, home, [win(SAMPLES / "13-loose-documents")])
    out = run_session(app, home, tmp_path, WAIT_TITLE.format(title="index.mdq · mdq-reader")
                      + 'sleep 2; echo "SIDECARS $(pgrep -P $APP -f mdq_reader.sidecar | wc -l)"\n', str(WIKI))
    assert "SIDECARS 1" in out, out

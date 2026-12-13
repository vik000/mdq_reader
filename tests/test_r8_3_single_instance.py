"""R8.3 One app at a time: on Linux and Windows a second launch hands its path to the running app, which opens it in
a new window; the second process exits 0. (macOS does this by itself.)

Linux only here: the app runs under xvfb (a virtual display) and dbus-run-session (the single-instance plugin uses
the session D-Bus on Linux), so each test has its own private "desktop session"."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

from test_r7_3_shell import TAURI, alive, find_app, wait_for

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"

pytestmark = [
    pytest.mark.desktop,
    pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("xvfb-run")
                            and shutil.which("dbus-run-session")),
                       reason="needs Linux with xvfb-run and dbus-run-session"),
]


@pytest.fixture(scope="module")
def app() -> Path:
    exe = find_app()
    if exe is None:
        pytest.skip("desktop app not built (cd desktop/src-tauri && cargo build)")
    return exe


def session(app: Path, tmp_path: Path, script: str) -> subprocess.CompletedProcess:
    """Run `script` (sh) inside one private D-Bus session and one virtual display. `$APP` is the app."""
    run = tmp_path / "session.sh"
    run.write_text("#!/bin/sh\n" + script)
    run.chmod(0o755)
    env = {k: v for k, v in os.environ.items() if k not in ("MDQ_READER_SIDECAR", "DBUS_SESSION_BUS_ADDRESS")}
    env.update(APP=str(app), MDQ_READER_HOME=str(tmp_path / "home"), MDQ_READER_DEV_PYTHON=sys.executable)
    return subprocess.run(["dbus-run-session", "--", "xvfb-run", "-a", str(run)], capture_output=True, text=True,
                          timeout=180, env=env, cwd=tmp_path, start_new_session=True, check=False)


WAIT_FOR_SIDECARS = """
wait_sidecars() {  # wait until the first app has $1 sidecar children
  for i in $(seq 1 300); do
    n=$(pgrep -P "$FIRST" -f mdq_reader.sidecar | wc -l)
    [ "$n" -ge "$1" ] && return 0
    sleep 0.1
  done
  return 1
}
"""


def test_a_second_launch_opens_a_window_in_the_running_app(app, tmp_path):
    done = session(app, tmp_path, WAIT_FOR_SIDECARS + f"""
"$APP" "{SAMPLES / '06-wiki'}" &
FIRST=$!
wait_sidecars 1 || {{ echo "NO FIRST WINDOW"; kill $FIRST; exit 1; }}
start=$(date +%s)
"$APP" "{SAMPLES / '13-loose-documents'}"
echo "SECOND EXIT $? after $(( $(date +%s) - start ))s"
wait_sidecars 2 && echo "TWO WINDOWS"
echo "APPS $(pgrep -c -x mdq-reader-app)"
kill $FIRST
wait $FIRST 2>/dev/null
""")
    out = done.stdout
    assert "SECOND EXIT 0" in out, out + done.stderr[-2000:]
    assert "TWO WINDOWS" in out, out
    assert "APPS 1" in out, out  # the first app is the only one running


def test_a_relative_path_is_resolved_in_the_second_launchs_folder(app, tmp_path):
    work = tmp_path / "work"
    shutil.copytree(SAMPLES / "06-wiki", work / "wiki")
    done = session(app, tmp_path, WAIT_FOR_SIDECARS + f"""
"$APP" "{SAMPLES / '13-loose-documents'}" &
FIRST=$!
wait_sidecars 1 || {{ echo "NO FIRST WINDOW"; kill $FIRST; exit 1; }}
cd "{work}" && "$APP" wiki
wait_sidecars 2 && echo "TWO WINDOWS"
for p in $(pgrep -P "$FIRST" -f mdq_reader.sidecar); do tr '\\0' ' ' < /proc/$p/cmdline; echo; done
kill $FIRST
wait $FIRST 2>/dev/null
""")
    assert "TWO WINDOWS" in done.stdout, done.stdout + done.stderr[-2000:]
    assert str(work / "wiki") in done.stdout  # the second sidecar got the absolute path


def test_a_second_launch_without_a_path_exits_and_leaves_one_app(app, tmp_path):
    done = session(app, tmp_path, f"""
"$APP" "{SAMPLES / '06-wiki'}" &
FIRST=$!
for i in $(seq 1 300); do pgrep -P "$FIRST" -f mdq_reader.sidecar >/dev/null && break; sleep 0.1; done
"$APP"
echo "SECOND EXIT $?"
sleep 1
echo "APPS $(pgrep -c -x mdq-reader-app)"
kill $FIRST
wait $FIRST 2>/dev/null
""")
    assert "SECOND EXIT 0" in done.stdout and "APPS 1" in done.stdout, done.stdout + done.stderr[-2000:]


def test_the_first_launch_is_unaffected(app, tmp_path):
    """No app running: a launch starts normally and keeps running."""
    done = session(app, tmp_path, f"""
"$APP" "{SAMPLES / '06-wiki'}" &
FIRST=$!
for i in $(seq 1 300); do pgrep -P "$FIRST" -f mdq_reader.sidecar >/dev/null && break; sleep 0.1; done
kill -0 $FIRST && echo RUNNING
kill $FIRST
wait $FIRST 2>/dev/null
""")
    assert "RUNNING" in done.stdout, done.stdout + done.stderr[-2000:]


def test_the_plugin_is_registered_first():
    lib = (TAURI / "src" / "lib.rs").read_text()
    builder = lib.split("tauri::Builder::default()", 1)[1]
    assert builder.index("tauri_plugin_single_instance::init") < builder.index(".plugin(tauri_plugin_dialog::init())")
    assert 'tauri-plugin-single-instance = "2"' in (TAURI / "Cargo.toml").read_text()


def test_check_commands_never_wait_for_a_running_app(app, tmp_path):
    """The JSON checks (`--app-dir`, `--classify-link`, ...) run before the plugin: they work while the app runs."""
    start = time.monotonic()
    done = subprocess.run([str(app), "--app-dir"], capture_output=True, text=True, timeout=30, check=True,
                          env={**os.environ, "MDQ_READER_HOME": str(tmp_path)})
    assert str(tmp_path) in done.stdout and time.monotonic() - start < 10
    assert alive(os.getpid())

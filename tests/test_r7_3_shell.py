"""R7.3 Tauri shell: the desktop app starts one sidecar per window and never leaves one running.

These tests run the compiled app (`cargo build` in desktop/src-tauri, or `MDQ_READER_APP=path`) and skip if it is
not built. `--sidecar-check PATH` runs the app's own sidecar code without a window. The window tests need Linux
with `xvfb-run`; on macOS, try the app by hand (see the PR)."""
from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
TAURI = REPO / "desktop" / "src-tauri"
WIKI = REPO / "samples" / "06-wiki"
EXE = "mdq-reader-app" + (".exe" if sys.platform == "win32" else "")

pytestmark = pytest.mark.desktop


def find_app() -> Path | None:
    given = os.environ.get("MDQ_READER_APP")
    if given:
        return Path(given)
    # The most recently built one: a debug build left over from an older epic must not hide a newer release build
    # (`cargo tauri build`), or the tests check old behaviour (seen on Victor's Mac in R9).
    built = [exe for exe in (TAURI / "target" / p / EXE for p in ("debug", "release")) if exe.is_file()]
    exe = max(built, key=lambda exe: exe.stat().st_mtime, default=None)
    # R14.7: an app built before the shell's source last changed (a `git pull` without `cargo tauri build`) runs
    # old code: a check flag it does not know opens a dialog and the test hangs. Say so instead (Victor's Mac, R14).
    sources = [f for f in (TAURI / "src").rglob("*.rs")] + [TAURI / "Cargo.toml", TAURI / "tauri.conf.json"]
    newest = max((f.stat().st_mtime for f in sources if f.is_file()), default=0)
    if exe is not None and exe.stat().st_mtime < newest:
        pytest.fail(f"{exe} is older than the shell's source: rebuild it first (uv run python "
                    "scripts/build_sidecar.py; cd desktop/src-tauri && cargo tauri build)", pytrace=False)
    return exe


@pytest.fixture(scope="module")
def app() -> Path:
    exe = find_app()
    if exe is None:
        pytest.skip("desktop app not built (cd desktop/src-tauri && cargo build)")
    return exe


def env(tmp_path: Path, **extra: str) -> dict[str, str]:
    base = {k: v for k, v in os.environ.items() if k not in ("MDQ_READER_DEV_PYTHON", "MDQ_READER_SIDECAR")}
    return {**base, "MDQ_READER_HOME": str(tmp_path / "home"), **extra}


def check(app: Path, path: Path | str, environ: dict[str, str]) -> tuple[int, dict]:
    done = subprocess.run([str(app), "--sidecar-check", str(path)], capture_output=True, text=True, timeout=120,
                          env=environ, check=False)
    return done.returncode, json.loads(done.stdout.strip().splitlines()[-1])


def test_sidecar_check_with_the_development_python(app, tmp_path):
    code, out = check(app, WIKI, env(tmp_path, MDQ_READER_DEV_PYTHON=sys.executable))
    assert code == 0 and out["ok"], out
    assert out["url"].startswith(f"http://127.0.0.1:{out['port']}/#t=")
    assert out["root"] == str(WIKI.resolve()) and out["entry"] == "index.mdq"
    assert out["exit_code"] == 0  # stopped by closing its stdin, not killed


def test_sidecar_check_reports_a_bad_path(app, tmp_path):
    code, out = check(app, tmp_path / "missing.md", env(tmp_path, MDQ_READER_DEV_PYTHON=sys.executable))
    assert code == 1 and out["ok"] is False
    assert "no such file or folder" in out["error"] and "MDQ_READER_NOT_FOUND" in out["error"]


def test_a_missing_backend_program_is_a_readable_error(app, tmp_path):
    code, out = check(app, WIKI, env(tmp_path, MDQ_READER_SIDECAR=str(tmp_path / "nope")))
    assert code == 1 and "cannot start the reader's backend" in out["error"]


def fake_backend(tmp_path: Path, script: str) -> str:
    """A stand-in for Python: a shell script that ignores `-m mdq_reader.sidecar PATH` and prints `script`."""
    fake = tmp_path / "fake-python"
    fake.write_text("#!/bin/sh\n" + script + "\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    return str(fake)


@pytest.mark.skipif(sys.platform == "win32", reason="shell-script stand-in")
@pytest.mark.parametrize(("script", "message"), [
    ("""echo 'MDQ-READER-READY {"protocol": 2, "url": "http://127.0.0.1:1/", "port": 1, "root": "/", "entry": null, "version": "9"}'; cat >/dev/null""",
     "protocol 2"),
    ("""echo 'MDQ-READER-READY {"protocol": 1, "url": "http://evil.example:1/", "port": 1, "root": "/", "entry": null, "version": "9"}'; cat >/dev/null""",
     "not on 127.0.0.1"),
    ("echo 'hello'; cat >/dev/null", "unexpected output"),
    ("exit 3", "stopped before it was ready"),
    ("""echo 'MDQ-READER-ERROR {"protocol": 1, "code": "MDQ_READER_X", "message": "nope"}'""", "nope (MDQ_READER_X)"),
])
def test_bad_handshakes_are_refused_and_nothing_keeps_running(app, tmp_path, script, message):
    code, out = check(app, WIKI, env(tmp_path, MDQ_READER_DEV_PYTHON=fake_backend(tmp_path, script)))
    assert code == 1 and message in out["error"], out


def children_of(pid: int) -> list[int]:
    found = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True, check=False).stdout.split()
    return [int(p) for p in found]


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A zombie (exited, not yet reaped) counts as gone.
    status = Path(f"/proc/{pid}/status")
    return not (status.exists() and "State:\tZ" in status.read_text())


def wait_for(predicate, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.1)
    return False


needs_display = pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("xvfb-run")),
                                   reason="window tests need Linux with xvfb-run")


def launch_window(app: Path, tmp_path: Path, how_to_stop: signal.Signals) -> None:
    proc = subprocess.Popen(["xvfb-run", "-a", str(app), str(WIKI)], env=env(tmp_path, MDQ_READER_DEV_PYTHON=sys.executable),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        app_pid: list[int] = []

        def app_started() -> bool:
            found = subprocess.run(["pgrep", "-f", "-s", str(proc.pid), f"^{app}"], capture_output=True, text=True,
                                   check=False).stdout.split()
            app_pid[:] = [int(p) for p in found]
            return bool(app_pid)

        assert wait_for(app_started), "the app did not start"
        sidecars: list[int] = []

        def sidecar_started() -> bool:
            sidecars[:] = [c for c in children_of(app_pid[0]) if "mdq_reader.sidecar" in
                           Path(f"/proc/{c}/cmdline").read_bytes().decode(errors="replace")]
            return bool(sidecars)

        assert wait_for(sidecar_started), "the app did not start a sidecar"
        os.kill(app_pid[0], how_to_stop)
        assert wait_for(lambda: not alive(sidecars[0]), 15), "the sidecar outlived the app"
    finally:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(10)


@needs_display
def test_a_crashed_app_leaves_no_server_running(app, tmp_path):
    """SIGKILL: the app gets no chance to clean up; the OS closes the pipe and the sidecar stops by itself."""
    launch_window(app, tmp_path, signal.SIGKILL)


@needs_display
def test_a_terminated_app_leaves_no_server_running(app, tmp_path):
    launch_window(app, tmp_path, signal.SIGTERM)


# Static checks of the shell's configuration: the document windows get no native powers.

def test_only_the_start_window_may_call_the_app():
    caps = sorted((TAURI / "capabilities").glob("*.json"))
    assert [c.name for c in caps] == ["start.json"]
    start = json.loads(caps[0].read_text())
    assert start["windows"] == ["start"]
    # R8.2 added the recent files commands (tests/test_r8_2_recent.py), R10.4 the Appearance (test_r10_4_*),
    # R12.9 New project (test_r12_9_new_window.py).
    assert start["permissions"] == ["allow-open-file", "allow-open-folder", "allow-recent-list", "allow-open-recent",
                                    "allow-forget-recent", "allow-appearance", "allow-start-new-project",
                                    "allow-start-new-document"]  # R13.6
    assert "remote" not in start  # no capability for http://127.0.0.1 pages
    assert ('commands(&["open_file", "open_folder", "recent_list", "open_recent", "forget_recent", "appearance", '
            '"start_new_project", "start_new_document"])') in \
        (TAURI / "build.rs").read_text()


def test_the_page_never_assumes_the_desktop():
    """The reader's page is shared with the browser (and a future web app): no Tauri API in it."""
    static = REPO / "src" / "mdq_reader" / "static"
    for f in static.glob("*.js"):
        text = f.read_text()
        assert "__TAURI" not in text and "@tauri-apps" not in text, f.name


def test_the_bundled_backend_is_an_app_resource():
    conf = json.loads((TAURI / "tauri.conf.json").read_text())
    assert conf["bundle"]["resources"] == {"sidecar/": "sidecar/"}
    assert conf["app"]["windows"] == []  # windows are made in code: the start window or a document
    assert conf["identifier"] == "dev.mdq.reader"

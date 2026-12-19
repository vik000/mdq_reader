"""R7.1 Sidecar: the desktop app's backend, run as a child process and talked to through one stdout line.

Each test starts `python -m mdq_reader.sidecar` for real, the way the desktop shell does."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from mdq_reader.launch import LaunchError, locate
from mdq_reader.sidecar import ERROR, PROTOCOL, READY, self_test

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
WIKI = SAMPLES / "06-wiki"


def start(*args: str | Path, home: Path) -> subprocess.Popen[str]:
    env = {**os.environ, "MDQ_READER_HOME": str(home)}  # never touch the real ~/.mdq-reader
    return subprocess.Popen([sys.executable, "-m", "mdq_reader.sidecar", *map(str, args)], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)


def first_line(proc: subprocess.Popen[str]) -> tuple[str, dict]:
    line = proc.stdout.readline()
    kind, _, payload = line.rstrip("\n").partition(" ")
    return kind, json.loads(payload)


@pytest.fixture
def sidecar(tmp_path):
    procs: list[subprocess.Popen[str]] = []

    def launch(*args: str | Path) -> tuple[subprocess.Popen[str], str, dict]:
        proc = start(*args, home=tmp_path / "home")
        procs.append(proc)
        kind, info = first_line(proc)
        return proc, kind, info

    yield launch
    for proc in procs:
        if proc.poll() is None:
            proc.kill()
        proc.wait(10)


def token_of(info: dict) -> str:
    return info["url"].split("#t=", 1)[1]


def test_ready_line_gives_a_working_locked_down_server(sidecar):
    _proc, kind, info = sidecar(WIKI)
    assert kind == READY
    assert info["protocol"] == PROTOCOL == 1
    assert info["url"] == f"http://127.0.0.1:{info['port']}/#t={token_of(info)}"
    assert info["root"] == str(WIKI.resolve()) and info["entry"] == "index.mdq"
    base = f"http://127.0.0.1:{info['port']}"
    headers = {"X-MDQ-Token": token_of(info)}
    health = httpx.get(f"{base}/api/health", headers=headers)
    assert health.status_code == 200 and health.json()["entry"] == "index.mdq"
    page = httpx.post(f"{base}/api/render", headers=headers, json={})
    assert page.status_code == 200 and "<h1" in page.json()["html"]
    # The lock-down is the same as `serve`: no token, wrong host, foreign origin are refused.
    assert httpx.get(f"{base}/api/health").status_code == 401
    assert httpx.get(f"{base}/api/health", headers={**headers, "Host": "evil.example"}).status_code == 400
    assert httpx.get(f"{base}/api/health", headers={**headers, "Origin": "https://evil.example"}).status_code == 403
    assert httpx.get(f"{base}/").status_code == 200  # the page itself needs no token


def test_each_launch_has_its_own_port_and_token(sidecar):
    _, _, a = sidecar(WIKI)
    _, _, b = sidecar(WIKI)
    assert a["port"] != b["port"] and token_of(a) != token_of(b)
    assert len(token_of(a)) >= 40


def test_closing_stdin_stops_the_sidecar(sidecar):
    """The shell holds stdin open; when it exits or crashes the OS closes the pipe and the server must stop."""
    proc, kind, info = sidecar(WIKI)
    assert kind == READY
    proc.stdin.close()
    assert proc.wait(10) == 0
    with pytest.raises(httpx.ConnectError):
        httpx.get(f"http://127.0.0.1:{info['port']}/", timeout=2)


def test_writing_to_stdin_does_not_stop_it(sidecar):
    proc, _kind, info = sidecar(WIKI)
    proc.stdin.write("anything\n" * 1000)
    proc.stdin.flush()
    time.sleep(0.3)
    assert proc.poll() is None
    assert httpx.get(f"http://127.0.0.1:{info['port']}/").status_code == 200


@pytest.mark.skipif(sys.platform == "win32", reason="no SIGTERM on Windows")
def test_sigterm_stops_it_cleanly(sidecar):
    proc, kind, _ = sidecar(WIKI)
    assert kind == READY
    proc.send_signal(signal.SIGTERM)
    assert proc.wait(10) == 0


def test_stdout_carries_only_the_ready_line(sidecar):
    proc, _, info = sidecar(WIKI)
    headers = {"X-MDQ-Token": token_of(info)}
    base = f"http://127.0.0.1:{info['port']}"
    httpx.post(f"{base}/api/render", headers=headers, json={"path": "missing.md"})
    httpx.get(f"{base}/api/health")  # a refusal
    proc.stdin.close()
    out, err = proc.communicate(timeout=10)
    assert out == ""  # everything after the ready line went to stderr, if anywhere
    assert "stopped" in err


def test_a_file_opens_with_its_project_root(sidecar):
    _, kind, info = sidecar(WIKI / "guides" / "setup.md")
    assert kind == READY
    assert (Path(info["root"]) / info["entry"]) == (WIKI / "guides" / "setup.md").resolve()


def test_a_folder_without_index_has_no_entry(sidecar, tmp_path):
    folder = tmp_path / "empty"
    folder.mkdir()
    _, kind, info = sidecar(folder)
    assert kind == READY and info["entry"] is None and info["root"] == str(folder.resolve())


@pytest.mark.parametrize("args", [["/no/such/file.md"], ["{wiki}/index.mdq", "--root", "{samples}/01-hello"], []])
def test_unopenable_paths_give_one_error_line_and_exit_2(tmp_path, args):
    args = [a.format(wiki=WIKI, samples=SAMPLES) for a in args]
    proc = start(*args, home=tmp_path / "home")
    out, _ = proc.communicate(timeout=30)
    assert proc.returncode == 2
    lines = out.splitlines()
    assert len(lines) == 1
    kind, _, payload = lines[0].partition(" ")
    data = json.loads(payload)
    assert kind == ERROR and data["protocol"] == 1 and data["code"].startswith("MDQ_READER_") and data["message"]


def test_launch_errors_are_readable():
    with pytest.raises(LaunchError, match="no such file or folder"):
        locate(Path("/no/such/file.md"))
    assert locate(WIKI) == (WIKI.resolve(), "index.mdq")


def test_self_test_passes_in_the_development_install():
    report = self_test()
    assert report["ok"], report
    assert set(report["checks"]) == {"mdq", "page", "render", "server", "https", "trash"}  # R20.7: trash
    assert report["frozen"] is False


def test_self_test_command_prints_json(tmp_path):
    proc = start("--self-test", home=tmp_path)
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 0 and json.loads(out)["ok"] is True


def test_the_sidecar_never_loads_the_development_tool(tmp_path):
    """The app must never depend on `cli.py` (CLAUDE.md)."""
    code = ("import sys, mdq_reader.sidecar as s, mdq_reader.api.app; "
            "print('mdq_reader.cli' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "False"

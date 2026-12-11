"""R1.5: `mdq-reader serve --open` (dev launcher) opens the page once the server is ready."""
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from mdq_reader import cli
from mdq_reader.cli import open_when_started

SAMPLES = Path(__file__).parents[1] / "samples"


@pytest.fixture
def opened(monkeypatch):
    urls: list[str] = []
    monkeypatch.setattr("webbrowser.open", urls.append)
    return urls


def test_waits_for_the_server_before_opening(opened):
    server = SimpleNamespace(started=False)
    thread = open_when_started(server, "http://127.0.0.1:1/#t=x")
    time.sleep(0.2)
    assert opened == []  # not yet: the server isn't accepting connections
    server.started = True
    thread.join(timeout=2)
    assert opened == ["http://127.0.0.1:1/#t=x"]


def test_gives_up_quietly(opened):
    open_when_started(SimpleNamespace(started=False), "http://x", timeout=0.2).join(timeout=2)
    assert opened == []


def test_serve_open_end_to_end(opened, monkeypatch, capsys):
    """Run the real `serve --open` in a thread, follow the URL it opens, and stop it."""
    servers = []
    import uvicorn  # _serve imports it lazily; patch the class it builds so the test can stop the server

    class RecordingServer(uvicorn.Server):
        def __init__(self, config):
            super().__init__(config)
            servers.append(self)

    monkeypatch.setattr(uvicorn, "Server", RecordingServer)
    run = threading.Thread(
        target=cli.main, args=(["serve", str(SAMPLES / "01-trip-budget" / "trip.mdq"), "--open"],), daemon=True
    )
    run.start()
    try:
        for _ in range(200):
            if opened:
                break
            time.sleep(0.05)
        assert len(opened) == 1
        url = opened[0]
        assert url.startswith("http://127.0.0.1:") and "/#t=" in url
        base, token = url.split("/#t=")
        page = httpx.get(base + "/")
        assert page.status_code == 200 and "mdq-reader" in page.text
        data = httpx.post(base + "/api/render", json={}, headers={"X-MDQ-Token": token}).json()
        assert "3960 EUR" in data["html"]
        assert f"open: {url}" in capsys.readouterr().err
    finally:
        for s in servers:
            s.should_exit = True
        run.join(timeout=5)
    assert not run.is_alive()


def test_serve_without_open_does_not_open(opened, monkeypatch):
    import uvicorn

    monkeypatch.setattr(uvicorn.Server, "run", lambda self, sockets=None: None)
    assert cli.main(["serve", str(SAMPLES / "01-trip-budget" / "trip.mdq")]) == 0
    time.sleep(0.1)
    assert opened == []


# --- default root and the "leaves the root" hint ---------------------------------------------------------

from mdq_reader.cli import default_root
from mdq_reader.host.mdq_adapter import LEAVES_ROOT_HINT, compile_file


def tree(tmp_path: Path, *files: str) -> Path:
    for f in files:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("# x\n")
    return tmp_path


def test_default_root_is_the_outermost_project_folder(tmp_path):
    t = tree(tmp_path, ".git/HEAD", "proj/.mdq.yaml", "proj/book/.mdq.yaml", "proj/book/ch/a.md")
    assert default_root(t / "proj/book/ch/a.md") == (t / "proj").resolve()


def test_default_root_without_metadata_is_the_file_folder(tmp_path):
    t = tree(tmp_path, ".git/HEAD", "notes/a.md")
    assert default_root(t / "notes/a.md") == (t / "notes").resolve()


def test_default_root_never_climbs_above_the_git_repository(tmp_path):
    t = tree(tmp_path, ".mdq.yaml", "repo/.git/HEAD", "repo/doc/a.md")
    assert default_root(t / "repo/doc/a.md") == (t / "repo/doc").resolve()


def test_default_root_never_climbs_above_home(tmp_path, monkeypatch):
    t = tree(tmp_path, ".mdq.yaml", "home/me/doc/a.md")
    monkeypatch.setattr(Path, "home", lambda: t / "home/me")
    assert default_root(t / "home/me/doc/a.md") == (t / "home/me/doc").resolve()


def test_handbook_renders_without_root(tmp_path, capsys):
    out = tmp_path / "h.html"
    assert cli.main(["render", str(SAMPLES / "02-team-handbook/handbook/handbook.mdq"), "-o", str(out)]) == 0
    assert "Team lead: Ada, 7 people" in out.read_text()


def test_explicit_root_still_wins(tmp_path, capsys):
    root = SAMPLES / "02-team-handbook" / "handbook"
    assert cli.main(["render", str(root / "handbook.mdq"), "--root", str(root), "-o", str(tmp_path / "h.html")]) == 1
    err = capsys.readouterr().err
    assert "MDQ_SECURITY_DENIED" in err and f"hint: {LEAVES_ROOT_HINT}" in err
    assert LEAVES_ROOT_HINT in (tmp_path / "h.html").read_text()


def test_hint_only_for_paths_that_leave_the_root():
    root = SAMPLES / "05-problems"
    (escape,) = compile_file(root, "escape.mdq").diagnostics  # imports ../../../etc/hosts
    assert escape.hint == LEAVES_ROOT_HINT
    assert compile_file(root, "/etc/passwd").diagnostics[0].hint is None  # absolute: no wider root would help
    assert compile_file(root, "bad-calc.mdq").diagnostics[0].hint is None

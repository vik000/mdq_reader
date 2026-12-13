"""R7.4 Desktop behaviour: links leave the app safely, menus, window title, Finder "Open With".

Runs the compiled app (`cargo build` in desktop/src-tauri, or `MDQ_READER_APP=path`); skipped if not built."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_r7_3_shell import TAURI, WIKI, env, find_app

REPO = Path(__file__).resolve().parents[1]
ORIGIN = "http://127.0.0.1:41000/"

pytestmark = pytest.mark.desktop


@pytest.fixture(scope="module")
def app() -> Path:
    exe = find_app()
    if exe is None:
        pytest.skip("desktop app not built (cd desktop/src-tauri && cargo build)")
    return exe


def classify(app: Path, *urls: str, origin: str = ORIGIN) -> dict[str, str]:
    done = subprocess.run([str(app), "--classify-link", origin, *urls], capture_output=True, text=True, timeout=30,
                          check=True)
    return json.loads(done.stdout)


@pytest.mark.parametrize(("url", "action"), [
    # The window's own server: the page's own navigation, /view/, /doc/ images, the token fragment.
    ("http://127.0.0.1:41000/", "stay"),
    ("http://127.0.0.1:41000/static/main.js", "stay"),
    ("http://127.0.0.1:41000/#t=abc", "stay"),
    # A document's web and mail links: the default browser or mail app.
    ("https://example.com/page?q=1#x", "external"),
    ("http://example.com/", "external"),
    ("mailto:someone@example.com", "external"),
    # Never: local servers (another sidecar, another program), files, scripts, odd schemes.
    ("http://127.0.0.1:41001/", "refuse"),
    ("http://localhost:41000/", "refuse"),
    ("https://127.0.0.1/", "refuse"),
    ("http://[::1]:8080/", "refuse"),
    ("http://0.0.0.0:41000/", "refuse"),
    ("http://app.localhost/", "refuse"),
    ("http://LOCALHOST./", "refuse"),
    ("file:///etc/passwd", "refuse"),
    ("javascript:alert(1)", "refuse"),
    ("data:text/html,<script>alert(1)</script>", "refuse"),
    ("ftp://example.com/", "refuse"),
    ("tauri://localhost/", "refuse"),
    ("ipc://localhost/open_file", "refuse"),
    ("not a url", "refuse"),
])
def test_what_a_document_window_does_with_a_link(app, url, action):
    assert classify(app, url) == {url: action}


def test_classify_needs_an_origin(app):
    done = subprocess.run([str(app), "--classify-link"], capture_output=True, text=True, timeout=30, check=False)
    assert done.returncode == 2 and "usage" in done.stdout


def test_only_mdq_files_are_associated_with_the_app():
    """Double-click / Open With for .mdq; the app does not claim every .md file on the machine."""
    conf = json.loads((TAURI / "tauri.conf.json").read_text())
    assoc = conf["bundle"]["fileAssociations"]
    assert [a["ext"] for a in assoc] == [["mdq"]]
    assert assoc[0]["role"] == "Viewer"


def test_menus_offer_open_and_the_edit_commands():
    lib = (TAURI / "src" / "lib.rs").read_text()
    for needle in ('"open-file", "Open File…", true, Some("CmdOrCtrl+O")',
                   '"open-folder", "Open Folder…", true, Some("CmdOrCtrl+Shift+O")',
                   "PredefinedMenuItem::copy", "PredefinedMenuItem::select_all", "PredefinedMenuItem::close_window",
                   "PredefinedMenuItem::quit"):
        assert needle in lib, needle


needs_display = pytest.mark.skipif(
    not (sys.platform.startswith("linux") and shutil.which("xvfb-run") and shutil.which("xdotool")),
    reason="window tests need Linux with xvfb-run and xdotool")


@needs_display
def test_the_window_title_follows_the_page(app, tmp_path):
    script = tmp_path / "run.sh"
    # xdotool must talk to the same virtual display, so it runs inside xvfb-run too.
    script.write_text(f"""#!/bin/sh
"{app}" "{WIKI}" &
for i in $(seq 1 150); do
  t=$(xdotool search --name "index.mdq · mdq-reader" 2>/dev/null | head -1)
  if [ -n "$t" ]; then echo FOUND; break; fi
  sleep 0.2
done
kill $!
wait
""")
    script.chmod(0o755)
    done = subprocess.run(["xvfb-run", "-a", str(script)], capture_output=True, text=True, timeout=90, check=False,
                          env=env(tmp_path, MDQ_READER_DEV_PYTHON=sys.executable), start_new_session=True)
    assert "FOUND" in done.stdout, done.stderr[-2000:]


def test_title_is_the_page_title_and_not_desktop_specific():
    """The page sets its own title; the shell only copies it (no page change for the desktop)."""
    main = (REPO / "src" / "mdq_reader" / "static" / "main.js").read_text()
    assert 'document.title = result.path ? `${result.path} · mdq-reader` : "mdq-reader";' in main

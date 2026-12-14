"""R8.6, the R8 gate (Roadmap 2, "Desktop polish"): "Recent list survives restart and drops missing files; old
settings migrate once; one process on a second launch; dev serve still works".

Each R8 feature has its own tests (tests/test_r8_1_* to test_r8_5_*). This gate runs them together the way the
shipped app works, with the FROZEN backend (R7.2) and no MDQ_READER_HOME, so the shell and the server have to
find the same folder by themselves:

1. the frozen backend copies `~/.mdq-reader` into the app folder once;
2. the R8.4 reload tests pass against the frozen backend;
3. on Linux (virtual display, private D-Bus): open a folder, launch a second time with another path (one app, two
   windows), stop the app, launch again with no path: both windows come back, Recent lists both, and a missing
   entry is greyed rather than dropped.
The Mac run by hand is in the final PR's checklist."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from mdq_reader.host.userdir import APP_ID, MOVED_NOTE
from r7_helpers import GATE_ENV
from test_r7_2_bundle import sidecar_exe  # noqa: F401  (the session fixture that builds the frozen program)
from test_r7_3_shell import find_app

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"

pytestmark = pytest.mark.bundle


def fresh_user(tmp_path: Path) -> dict[str, str]:
    """A user with an old `~/.mdq-reader` from before R8, and no MDQ_READER_HOME."""
    home = tmp_path / "home"
    old = home / ".mdq-reader"
    old.mkdir(parents=True)
    (old / "settings.json").write_text(json.dumps({"version": 1, "network": "on", "trusted_hosts": ["gate.example"]}))
    env = {k: v for k, v in os.environ.items()
           if k not in ("MDQ_READER_HOME", "MDQ_READER_DEV_PYTHON", "MDQ_READER_SIDECAR", "DBUS_SESSION_BUS_ADDRESS")
           and not k.startswith(("PYTHON", "VIRTUAL_ENV"))}
    env.update(HOME=str(home), XDG_CONFIG_HOME=str(tmp_path / "cfg"))
    return env


@pytest.mark.skipif(sys.platform != "linux", reason="places the app folder with XDG_CONFIG_HOME")
def test_the_frozen_backend_migrates_the_old_settings_once(sidecar_exe, tmp_path):  # noqa: F811
    env = fresh_user(tmp_path)
    for _ in range(2):  # the second start finds the note and copies nothing
        proc = subprocess.Popen([str(sidecar_exe), str(SAMPLES / "06-wiki")], stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)
        try:
            assert proc.stdout.readline().startswith("MDQ-READER-READY ")
        finally:
            proc.stdin.close()
            proc.wait(20)
    settings = json.loads((tmp_path / "cfg" / APP_ID / "settings.json").read_text())
    assert settings["trusted_hosts"] == ["gate.example"]
    assert (tmp_path / "home" / ".mdq-reader" / MOVED_NOTE).exists()
    assert (tmp_path / "home" / ".mdq-reader" / "settings.json").exists()  # kept


@pytest.mark.browser
def test_reload_works_on_the_frozen_backend(sidecar_exe):  # noqa: F811
    env = {**os.environ, GATE_ENV: str(sidecar_exe)}
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-m", "browser",
                           "tests/test_r8_4_reload.py"], cwd=REPO, env=env, capture_output=True, text=True,
                          timeout=600, check=False)
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-2000:]
    assert " passed" in done.stdout


needs_display = pytest.mark.skipif(
    not (sys.platform.startswith("linux") and shutil.which("xvfb-run") and shutil.which("dbus-run-session")
         and shutil.which("xdotool")),
    reason="needs Linux with xvfb-run, dbus-run-session and xdotool")


@pytest.mark.desktop
@needs_display
def test_the_app_remembers_and_reopens_with_one_process(sidecar_exe, tmp_path):  # noqa: F811
    app = find_app()
    if app is None:
        pytest.skip("desktop app not built (cd desktop/src-tauri && cargo build)")
    env = fresh_user(tmp_path)
    env["MDQ_READER_SIDECAR"] = str(sidecar_exe)  # what the installed app runs
    loose = tmp_path / "loose"
    shutil.copytree(SAMPLES / "13-loose-documents", loose)
    wiki = SAMPLES / "06-wiki"
    script = tmp_path / "gate.sh"
    script.write_text(f"""#!/bin/sh
wait_title() {{
  for i in $(seq 1 600); do
    xdotool search --name "$1" >/dev/null 2>&1 && {{ echo "FOUND $1"; return 0; }}
    sleep 0.1
  done
  echo "MISSING $1"
}}
"{app}" "{wiki}" &
APP=$!
wait_title "index.mdq · mdq-reader"
"{app}" "{loose}"
echo "SECOND EXIT $?"
wait_title "README.md · mdq-reader"
echo "APPS $(pgrep -c -s 0 -x mdq-reader-app)"
sleep 1
kill $APP
wait $APP 2>/dev/null
echo "--- relaunch"
"{app}" &
APP=$!
wait_title "index.mdq · mdq-reader"
wait_title "README.md · mdq-reader"
echo "APPS $(pgrep -c -s 0 -x mdq-reader-app)"
kill $APP
wait $APP 2>/dev/null
""")
    script.chmod(0o755)
    done = subprocess.run(["dbus-run-session", "--", "xvfb-run", "-a", str(script)], capture_output=True, text=True,
                          timeout=300, env=env, start_new_session=True, check=False)
    out = done.stdout
    first, _, again = out.partition("--- relaunch")
    assert "SECOND EXIT 0" in first and "APPS 1" in first, out + done.stderr[-3000:]
    assert "FOUND README.md" in first and "FOUND index.mdq" in first, out
    assert "FOUND index.mdq" in again and "FOUND README.md" in again and "APPS 1" in again, out + done.stderr[-3000:]

    folder = tmp_path / "cfg" / APP_ID  # the shell and the server found the same folder
    recent = json.loads((folder / "recent.json").read_text())["entries"]
    assert [e["path"] for e in recent] == [str(loose.resolve()), str(wiki.resolve())]
    assert json.loads((folder / "settings.json").read_text())["trusted_hosts"] == ["gate.example"]  # migrated

    # A recent entry whose folder is gone stays, marked missing (greyed with Remove), until removed.
    shutil.rmtree(loose)
    check = subprocess.run([str(app), "--recent-check", "list"], capture_output=True, text=True, env=env, timeout=30,
                           check=True)
    listed = json.loads(check.stdout)["entries"]
    assert [(e["name"], e["missing"]) for e in listed] == [("loose", True), ("06-wiki", False)]


def test_every_r8_feature_has_its_tests_and_decisions():
    tests = sorted(p.name for p in (REPO / "tests").glob("test_r8_*.py"))
    assert tests == ["test_r8_1_settings_dir.py", "test_r8_2_recent.py", "test_r8_3_single_instance.py",
                     "test_r8_4_reload.py", "test_r8_5_reopen.py", "test_r8_6_gate.py"]
    decisions = (REPO / "docs" / "DECISIONS.md").read_text()
    for heading in ("## R8 plan", "## R8.1", "## R8.2", "## R8.3", "## R8.4", "## R8.5", "## R8.6"):
        assert heading in decisions, heading

"""R7.5, the R7 gate: every earlier milestone works through the FROZEN desktop backend, the one the app ships.

- R1-R4: the earlier browser gates (the ones built on the shared `serve` fixture) are re-run in a child pytest
  with `MDQ_READER_GATE_SIDECAR` set, so each test talks to the frozen program (tests/r7_helpers.py).
- R5 and R6 gates build their servers with test doubles (clock, transport), so they cannot run against a frozen
  program; their essentials are checked here through the frozen program's API instead: default deny and no fetch
  on open (R5), packages, encrypted packages and their keys (R6).
- The app itself: the shell starts the bundled backend (R7.3 `--sidecar-check`) when the app is built.

Marked `bundle` (builds the frozen program once, ~15 s) and `browser` for the re-run (~1-2 min)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from r7_helpers import GATE_ENV, SidecarServed
from test_r7_2_bundle import sidecar_exe  # noqa: F401  (the session fixture that builds the frozen program)
from test_r7_3_shell import find_app

REPO = Path(__file__).resolve().parents[1]
SAMPLES = REPO / "samples"

# The earlier browser gates and feature tests that use the shared `serve` fixture.
EARLIER_BROWSER_TESTS = [
    "tests/test_r1_6_browser.py",
    "tests/test_r2_6_gate.py",
    "tests/test_r3_1_pipeline.py",
    "tests/test_r3_3_containers.py",
    "tests/test_r3_5_maths.py",
    "tests/test_r3_6_mermaid.py",
    "tests/test_r3_7_gate.py",
    "tests/test_r4_2_variables_panel.py",
    "tests/test_r4_3_calc_results.py",
    "tests/test_r4_4_valuation.py",
    "tests/test_r4_5_calc_source.py",
    "tests/test_r4_6_gate.py",
    "tests/test_r4_8_needs_inputs.py",
    "tests/test_r4_9_diagram_styles.py",
]

pytestmark = pytest.mark.bundle


@pytest.fixture
def served(sidecar_exe):  # noqa: F811
    started: list[SidecarServed] = []

    def start(root: Path, entry: str | None = None) -> tuple[str, dict[str, str]]:
        s = SidecarServed(sidecar_exe, root, entry)
        started.append(s)
        return s.base, {"X-MDQ-Token": s.token}

    yield start
    for s in started:
        s.stop()


@pytest.mark.browser
def test_earlier_browser_gates_pass_on_the_frozen_backend(sidecar_exe):  # noqa: F811
    env = {**os.environ, GATE_ENV: str(sidecar_exe)}
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-m", "browser", "-p", "no:cacheprovider",
                           *EARLIER_BROWSER_TESTS], cwd=REPO, env=env, capture_output=True, text=True, timeout=1800,
                          check=False)
    summary = done.stdout.strip().splitlines()[-1] if done.stdout.strip() else done.stderr[-2000:]
    passed = int(m.group(1)) if (m := re.search(r"(\d+) passed", summary)) else 0
    if passed == 0 and done.returncode in (0, 5):
        pytest.skip(f"no browser installed: {summary}")
    assert done.returncode == 0 and "failed" not in summary and "error" not in summary, done.stdout[-6000:]
    print(f"\nfrozen backend, earlier browser gates: {summary}")


def test_the_gate_switch_really_uses_the_frozen_program(sidecar_exe):  # noqa: F811
    s = SidecarServed(sidecar_exe, SAMPLES / "06-wiki", "index.mdq")
    try:
        cmdline = Path(f"/proc/{s.proc.pid}/cmdline")
        if cmdline.exists():
            assert str(sidecar_exe) in cmdline.read_bytes().decode()
        health = httpx.get(f"{s.base}/api/health", headers={"X-MDQ-Token": s.token}).json()
        assert health["entry"] == "index.mdq" and health["rich_profile"] is True
    finally:
        s.stop()
    assert s.proc.returncode == 0


# --- R5 essentials through the frozen program ---------------------------------------------------------------

def test_r5_default_deny_and_no_fetch_on_open(served, tmp_path):
    # A copy without .mdq-reader/: a Refresh you ran by hand on the sample leaves a snapshot there (git-ignored),
    # and a snapshot is replayed on open, which is right but not what this test checks.
    (tmp_path / "index.mdq").write_bytes((SAMPLES / "09-sources" / "index.mdq").read_bytes())
    base, h = served(tmp_path)
    settings = httpx.get(f"{base}/api/settings", headers=h).json()
    assert settings["network"] == "off" and settings["trusted_hosts"] == []
    page = httpx.post(f"{base}/api/render", headers=h, json={}).json()
    assert [d["code"] for d in page["diagnostics"]] == ["MDQ_SOURCE_UNRESOLVED"]  # shown offline, not fetched
    refresh = httpx.post(f"{base}/api/refresh", headers=h, json={"path": "index.mdq"}).json()
    assert refresh["refreshed"] is False and refresh["fetched"] == []
    assert refresh["permission"]["state"] == "network_off"


# --- R6 essentials through the frozen program ---------------------------------------------------------------

def test_r6_packages_and_keys(served):
    base, h = served(SAMPLES / "10-packages")
    report = httpx.post(f"{base}/api/render", headers=h, json={"path": "report.mdq"}).json()
    assert report["path"] == "report.mdq/document.md" and report["diagnostics"] == []
    locked = httpx.post(f"{base}/api/render", headers=h, json={"path": "secret.mdq.age"}).json()
    assert locked["html"] == "" and locked["needs_key"]
    wrong = httpx.post(f"{base}/api/unlock", headers=h, json={"path": "secret.mdq.age", "passphrase": "nope"}).json()
    assert wrong["unlocked"] is False and wrong["diagnostics"] and "nope" not in json.dumps(wrong)
    ok = httpx.post(f"{base}/api/unlock", headers=h, json={"path": "secret.mdq.age", "passphrase": "harbour cafe"})
    assert ok.json()["unlocked"] is True
    secret = httpx.post(f"{base}/api/render", headers=h, json={"path": "secret.mdq.age"}).json()
    assert secret["diagnostics"] == [] and "<h1" in secret["html"]
    identity = (SAMPLES / "10-packages" / "sample-identity.txt").read_text()
    keyed = httpx.post(f"{base}/api/unlock", headers=h, json={"path": "keyed.mdq.age", "identity": identity}).json()
    assert keyed["unlocked"] is True


def test_r6_hostile_archive_fails_safely(served, tmp_path):
    hostile = REPO / "tests" / "fixtures" / "r6" / "hostile"
    sample = min(hostile.glob("*.mdq"))
    (tmp_path / sample.name).write_bytes(sample.read_bytes())
    base, h = served(tmp_path)
    page = httpx.post(f"{base}/api/render", headers=h, json={"path": sample.name}).json()
    assert page["html"] == "" and len(page["diagnostics"]) == 1


# --- the app starts the bundled backend ---------------------------------------------------------------------

@pytest.mark.desktop
def test_the_app_starts_its_bundled_backend(tmp_path):
    app = find_app()
    bundled = app.parent / "sidecar" / "mdq-reader-sidecar" if app else None
    if app is None or not (bundled and bundled.is_dir()):
        pytest.skip("app not built with its bundled backend (build_sidecar.py, then cargo build)")
    env = {k: v for k, v in os.environ.items() if k not in ("MDQ_READER_DEV_PYTHON", "MDQ_READER_SIDECAR")}
    env["MDQ_READER_HOME"] = str(tmp_path)
    done = subprocess.run([str(app), "--sidecar-check", str(SAMPLES / "07-rich")], capture_output=True, text=True,
                          timeout=120, env=env, check=False)
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out["ok"] and out["exit_code"] == 0, out

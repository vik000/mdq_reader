"""R7.2 Python bundle: the sidecar frozen by PyInstaller into one self-contained folder.

The bundle is built once per test run into a temporary folder (about 15 s), unless `MDQ_READER_SIDECAR` points at
an already built program (e.g. desktop/src-tauri/sidecar/mdq-reader-sidecar/mdq-reader-sidecar). Skip these with
`-m "not bundle"`."""
from __future__ import annotations

import importlib.util
import itertools
import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_sidecar", REPO / "scripts" / "build_sidecar.py")
build_sidecar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_sidecar)

pytestmark = pytest.mark.bundle


@pytest.fixture(scope="session")
def sidecar_exe(tmp_path_factory) -> Path:
    given = os.environ.get("MDQ_READER_SIDECAR")
    if given:
        return Path(given)
    if importlib.util.find_spec("PyInstaller") is None:
        pytest.skip("PyInstaller not installed (uv sync installs it)")
    return build_sidecar.build(tmp_path_factory.mktemp("sidecar"))


def run(exe: Path, *args: str | Path, home: Path) -> subprocess.Popen[str]:
    # A clean environment: the bundle must not need the development virtualenv or PYTHONPATH.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV", "UV_"))}
    env["MDQ_READER_HOME"] = str(home)
    return subprocess.Popen([str(exe), *map(str, args)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, env=env, cwd=home.parent)


def test_build_arguments_bundle_the_page_and_leave_dev_tools_out():
    args = build_sidecar.pyinstaller_args(Path("/out"), Path("/work"))
    assert args[0].endswith("desktop/sidecar_main.py") or args[0].endswith("desktop\\sidecar_main.py")
    pairs = list(itertools.pairwise(args))
    assert ("--collect-data", "mdq_reader") in pairs and ("--collect-all", "mdq") in pairs
    assert "--onedir" in args and "--onefile" not in args
    for dev in ("pytest", "playwright", "pyrage", "mdq_reader.cli"):
        assert ("--exclude-module", dev) in pairs
    assert build_sidecar.executable(Path("/out")).parent == Path("/out/mdq-reader-sidecar")


def test_the_built_program_passes_its_self_test(sidecar_exe, tmp_path):
    proc = run(sidecar_exe, "--self-test", home=tmp_path / "home")
    out, err = proc.communicate(timeout=120)
    assert proc.returncode == 0, err
    report = json.loads(out)
    assert report["ok"] and report["frozen"] is True, report
    assert all(c["ok"] for c in report["checks"].values())
    # The page comes from inside the bundle, not from this checkout.
    assert str(sidecar_exe.parent) in report["checks"]["page"]["detail"]


def test_the_built_program_serves_a_rich_document(sidecar_exe, tmp_path):
    proc = run(sidecar_exe, REPO / "samples" / "07-rich", home=tmp_path / "home")
    try:
        kind, _, payload = proc.stdout.readline().partition(" ")
        assert kind == "MDQ-READER-READY", proc.stderr.read() if proc.poll() is not None else kind
        info = json.loads(payload)
        base, token = f"http://127.0.0.1:{info['port']}", info["url"].split("#t=")[1]
        body = httpx.post(f"{base}/api/render", headers={"X-MDQ-Token": token}, json={}, timeout=60).json()
        assert body["diagnostics"] == [] and "<h1" in body["html"]
        page = httpx.get(f"{base}/").text
        assert "/static/main.js" in page
        # Vendored assets referenced by the page are really in the bundle.
        vendor = json.loads(httpx.get(f"{base}/static/vendor/VENDOR.json").text)
        assert vendor
        assert httpx.get(f"{base}/static/api.js").status_code == 200
    finally:
        proc.stdin.close()
        assert proc.wait(15) == 0


def test_the_bundle_holds_no_dev_tools(sidecar_exe):
    internal = sidecar_exe.parent / "_internal"
    names = {p.name for p in internal.iterdir()} if internal.is_dir() else set()
    assert names, "unexpected bundle layout"
    assert not {"pytest", "_pytest", "playwright", "pyrage", "PyInstaller"} & names
    assert not (internal / "mdq_reader" / "cli.py").exists()
    assert (internal / "mdq_reader" / "static" / "index.html").is_file()


def test_a_bad_path_still_gives_the_protocol_error(sidecar_exe, tmp_path):
    proc = run(sidecar_exe, tmp_path / "missing.md", home=tmp_path / "home")
    out, _ = proc.communicate(timeout=60)
    assert proc.returncode == 2 and out.startswith("MDQ-READER-ERROR ")


def test_the_development_install_is_not_used(sidecar_exe):
    """The program must start without this checkout's virtualenv: it is the real interpreter inside the bundle."""
    assert sys.prefix not in str(sidecar_exe)

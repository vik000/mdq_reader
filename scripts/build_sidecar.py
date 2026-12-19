"""Build the desktop app's Python backend as a self-contained folder (R7.2).

    uv run python scripts/build_sidecar.py            # -> desktop/src-tauri/sidecar/mdq-reader-sidecar/
    uv run python scripts/build_sidecar.py --check    # build, then run the built program's --self-test

PyInstaller copies a Python interpreter, the reader, mdq's compiled core and every dependency into one folder with
a launcher program in it (`mdq-reader-sidecar`, `.exe` on Windows). Nothing needs to be installed on the user's
machine. "One folder", not "one file": a one-file build unpacks itself to a temporary folder on every launch (slow
start, and antivirus tools dislike it).

It builds for the machine it runs on: build on a Mac for the Mac app. The folder is not committed (.gitignore).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DESKTOP = REPO / "desktop"
OUT = DESKTOP / "src-tauri" / "sidecar"  # bundled into the app as a resource (desktop/src-tauri/tauri.conf.json)
NAME = "mdq-reader-sidecar"


def executable(folder: Path = OUT) -> Path:
    """The built program's path."""
    return folder / NAME / (NAME + (".exe" if sys.platform == "win32" else ""))


def pyinstaller_args(out: Path = OUT, work: Path | None = None) -> list[str]:
    work = work or REPO / "build" / "pyinstaller"
    return [
        str(DESKTOP / "sidecar_main.py"),
        "--name", NAME,
        "--onedir",
        "--noconfirm",
        "--clean",
        "--console",  # stdin/stdout are the protocol; the shell hides the console on Windows itself
        "--distpath", str(out),
        "--workpath", str(work),
        "--specpath", str(work),
        # The page, KaTeX, Mermaid (package data PyInstaller cannot see from imports alone).
        "--collect-data", "mdq_reader",
        # uvicorn picks its event loop and HTTP protocol by name at run time.
        "--collect-submodules", "uvicorn",
        # R20.7: send2trash picks its platform module at run time (macOS: through pyobjc's Foundation).
        "--collect-submodules", "send2trash",
        # mdq: the compiled core plus any data files it ships (unit catalogue, ...).
        "--collect-all", "mdq",
        # Dev-only and test-only packages never go in the app.
        "--exclude-module", "pytest",
        "--exclude-module", "playwright",
        "--exclude-module", "pyrage",
        "--exclude-module", "tkinter",
        "--exclude-module", "mdq_reader.cli",
    ]


def build(out: Path = OUT) -> Path:
    import PyInstaller.__main__  # dev dependency

    if (out / NAME).exists():
        shutil.rmtree(out / NAME)
    PyInstaller.__main__.run(pyinstaller_args(out))
    exe = executable(out)
    if not exe.is_file():
        raise SystemExit(f"build_sidecar: {exe} was not produced")
    return exe


def self_test(exe: Path) -> dict:
    done = subprocess.run([str(exe), "--self-test"], capture_output=True, text=True, timeout=120, check=False)
    try:
        return json.loads(done.stdout)
    except json.JSONDecodeError:
        return {"ok": False, "stdout": done.stdout, "stderr": done.stderr[-4000:]}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--check", action="store_true", help="run the built program's --self-test afterwards")
    args = p.parse_args()
    exe = build()
    size = sum(f.stat().st_size for f in exe.parent.rglob("*") if f.is_file())
    print(f"built {exe} ({size / 1e6:.0f} MB folder)", file=sys.stderr)
    if args.check:
        report = self_test(exe)
        print(json.dumps(report, indent=2))
        return 0 if report.get("ok") and report.get("frozen") else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

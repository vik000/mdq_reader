"""R7.5: run the earlier browser gates against the FROZEN desktop backend instead of an in-process server.

`MDQ_READER_GATE_SIDECAR=/path/to/mdq-reader-sidecar uv run pytest -m browser` makes the shared `serve` fixture
(tests/test_r1_6_browser.py) start that program, exactly as the desktop app does, instead of an in-process server.
`SidecarServed` has the same attributes the tests use: port, token, base, url, stop()."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

GATE_ENV = "MDQ_READER_GATE_SIDECAR"


def gate_sidecar() -> Path | None:
    value = os.environ.get(GATE_ENV)
    return Path(value) if value else None


class SidecarServed:
    def __init__(self, exe: Path, root: Path, entry: str | None):
        self._home = tempfile.TemporaryDirectory(prefix="mdq-reader-home-")  # never the real ~/.mdq-reader
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "VIRTUAL_ENV"))}
        env["MDQ_READER_HOME"] = self._home.name
        target = Path(root) / entry if entry else Path(root)
        self.proc = subprocess.Popen([str(exe), str(target), "--root", str(root)], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, text=True, env=env)
        kind, _, payload = self.proc.stdout.readline().partition(" ")
        if kind != "MDQ-READER-READY":
            self.stop()
            raise RuntimeError(f"the sidecar did not start: {kind} {payload}")
        info = json.loads(payload)
        self.port = info["port"]
        self.token = info["url"].split("#t=", 1)[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.url = info["url"]

    def stop(self) -> None:
        if self.proc.stdin and not self.proc.stdin.closed:
            self.proc.stdin.close()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(10)
        self._home.cleanup()

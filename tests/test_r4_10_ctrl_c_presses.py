"""R4.10 (fix after review): `mdq-reader serve` exits 0 with one "stopped" line however many times Ctrl+C is pressed
and whenever the presses land: during shutdown, or after it. On macOS a third quick press used to kill the
process (exit -2), because uvicorn puts back Python's default handler and re-sends the presses it caught."""
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from mdq_reader import cli

SCRIPT = Path(sys.executable).parent / "mdq-reader"
SAMPLE = Path(__file__).parents[1] / "samples" / "07-rich"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="SIGINT to a child process is POSIX-only")


def serve_and_press(presses: int, gap: float) -> tuple[int, str]:
    p = subprocess.Popen([str(SCRIPT), "serve", str(SAMPLE)], stderr=subprocess.PIPE, text=True)
    try:
        for line in p.stderr:
            if "Ctrl+C to stop" in line:
                break
        time.sleep(0.3)

        def press() -> None:
            for _ in range(presses):
                if p.poll() is not None:
                    return
                p.send_signal(signal.SIGINT)
                time.sleep(gap)

        presser = threading.Thread(target=press)
        presser.start()
        rest = p.stderr.read()
        code = p.wait(timeout=10)
        presser.join(timeout=10)
        return code, rest
    finally:
        p.kill()


@pytest.mark.parametrize(("presses", "gap"), [(3, 0.0), (3, 0.05), (10, 0.01), (20, 0.02)])
def test_many_presses_exit_cleanly(presses, gap):
    for _ in range(3):  # the old failure was a race: try each timing a few times
        code, rest = serve_and_press(presses, gap)
        assert code == 0, rest
        assert "Traceback" not in rest and "Error" not in rest
        assert rest.strip().endswith("mdq-reader: stopped")


def test_in_process_serve_gives_ctrl_c_back(monkeypatch):
    import uvicorn

    monkeypatch.setattr(uvicorn.Server, "run", lambda self, sockets=None: None)
    before = signal.getsignal(signal.SIGINT)
    assert cli.main(["serve", str(SAMPLE)]) == 0
    assert signal.getsignal(signal.SIGINT) is before

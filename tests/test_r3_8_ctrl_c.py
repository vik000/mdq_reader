"""R3.8 (fix after review): Ctrl+C stops `mdq-reader serve` with one line, no traceback, exit 0, even when pressed
more than once."""
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(sys.executable).parent / "mdq-reader"
SAMPLE = Path(__file__).parents[1] / "samples" / "07-rich"

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="SIGINT to a child process is POSIX-only")


@pytest.mark.parametrize("presses", [1, 2, 3])
def test_ctrl_c_stops_serve_cleanly(presses):
    p = subprocess.Popen([str(SCRIPT), "serve", str(SAMPLE)], stderr=subprocess.PIPE, text=True)
    try:
        for line in p.stderr:  # wait until it is serving
            if "Ctrl+C to stop" in line:
                break
        time.sleep(0.5)
        for _ in range(presses):
            p.send_signal(signal.SIGINT)
            time.sleep(0.05)
        rest = p.stderr.read()
        assert p.wait(timeout=10) == 0
    finally:
        p.kill()
    assert "Traceback" not in rest and "Error" not in rest
    assert rest.strip().endswith("mdq-reader: stopped")

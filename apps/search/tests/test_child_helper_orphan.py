"""The test helper's `Child` server does not outlive a test process that is killed (no fixture teardown runs then)."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_a_killed_test_process_does_not_leave_its_server_running(tmp_path):
    code = ("import sys, time\nsys.path.insert(0, sys.argv[1])\nfrom support import Child\n"
            "child = Child(__import__('pathlib').Path(sys.argv[2]) / 'idx')\nchild.wait_ready()\n"
            "print(child.process.pid, flush=True)\ntime.sleep(300)\n")
    holder = subprocess.Popen([sys.executable, "-B", "-c", code, str(HERE), str(tmp_path)], stdout=subprocess.PIPE, text=True)
    server = 0
    try:
        server = int(holder.stdout.readline())
        assert alive(server)
        os.kill(holder.pid, signal.SIGKILL)       # no teardown runs, as when a run is killed
        holder.wait()
        end = time.monotonic() + 20
        while alive(server) and time.monotonic() < end:
            time.sleep(0.2)
        assert not alive(server), "the server outlived the killed test process"
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait()
        if server and alive(server):
            os.kill(server, signal.SIGTERM)

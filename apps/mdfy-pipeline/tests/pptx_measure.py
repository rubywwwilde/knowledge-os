"""Run the PPTX reader in a child process on a deck file and measure its time and peak memory."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIB = 1024 * 1024

CHILD = """
import hashlib, json, resource, sys, time
sys.path[:0] = [{src!r}]
from memory_os.model_roles import ModelRoles
from memory_os.pptx_reader import read_host_pptx
path = {path!r}
data = open(path, "rb").read()
started = time.monotonic()
result = read_host_pptx(path, hashlib.sha256(data).hexdigest(), roles=ModelRoles())
seconds = time.monotonic() - started
# ru_maxrss is in bytes on macOS and in KiB on Linux
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
print(json.dumps({{"reason": result.reason, "seconds": seconds, "peak_bytes": peak,
                   "markdown": result.markdown, "slides": result.slides, "spans": result.spans}}))
"""


def measure(tmp_path, data: bytes, name="deck.pptx") -> dict:
    """Write `data`, read it in a fresh interpreter and return reason, seconds, peak_bytes and the note."""
    path = Path(tmp_path) / name
    path.write_bytes(data)
    script = CHILD.format(src=str(ROOT / "src"), path=str(path))
    done = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, timeout=180)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout.splitlines()[-1])


def within_bounds(found: dict, seconds=5):
    """AC-7's bounds: under `seconds`, under 400 MiB, and above 16 MiB so a wrong unit cannot pass."""
    assert found["seconds"] < seconds, found["seconds"]
    assert 16 * MIB < found["peak_bytes"] < 400 * MIB, found["peak_bytes"]

"""A native text run at the PPTX limits stays within the memory bound of AC-7."""

import subprocess
import sys

import pytest

MEASURE = """
import hashlib, resource, sys
sys.path[:0] = [{src!r}, {scenarios!r}]
import pptx_fixtures as f
from memory_os.pptx_reader import read_host_pptx
from memory_os.model_roles import ModelRoles
data = f.big_text_deck({unit!r}, {characters})
open({path!r}, "wb").write(data)
result = read_host_pptx({path!r}, hashlib.sha256(data).hexdigest(), roles=ModelRoles())
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
print(result.reason, peak * (1 if sys.platform == "darwin" else 1024))  # bytes: KiB on Linux
"""


@pytest.mark.parametrize("unit", ["*_[%", "abcdefgh "])
@pytest.mark.parametrize("characters,reason", [(900_000, "None"), (7_900_000, "pptx_limit")])
def test_a_native_text_run_at_the_limit_stays_within_400_mib(tmp_path, unit, characters, reason):
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    script = MEASURE.format(src=str(root / "src"), scenarios=str(root / "scenarios"), unit=unit,
                            characters=characters, path=str(tmp_path / "big.pptx"))
    done = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, timeout=120)
    outcome, peak = done.stdout.split()
    assert outcome == reason, done.stderr[-500:]
    assert 16 * 1024 * 1024 < int(peak) < 400 * 1024 * 1024


@pytest.mark.parametrize("characters,reason", [(1_999_000, "None"), (2_001_000, "pptx_limit")])
def test_the_native_character_limit_counts_source_characters(tmp_path, characters, reason):
    """Two million native characters of an all-escapable run: the escaping's backslashes do not count."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    script = MEASURE.format(src=str(root / "src"), scenarios=str(root / "scenarios"), unit="*",
                            characters=characters, path=str(tmp_path / "big.pptx"))
    done = subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True, timeout=120)
    outcome, peak = done.stdout.split()
    assert outcome == reason, done.stderr[-500:]
    assert 16 * 1024 * 1024 < int(peak) < 400 * 1024 * 1024

"""The probe of AC-6 against the stub: it sends the child's own check call and reports the verdicts."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from stub import Stub
from support import APP, stub_models
from test_child_jobs import key_file
from test_providers import KEY_NAME

PAIRS = [
    {"id": "f1", "statement": "The pilot was approved on Monday.", "passage": "The pilot was approved on Monday.", "expect": "faithful"},
    {"id": "d1", "statement": "The pilot was approved.", "passage": "Someone proposed the pilot.", "expect": "drifted"},
]


def test_the_probe_sends_the_check_and_reports_verdicts(tmp_path):
    stub = Stub()
    try:
        env = stub_models(tmp_path, stub.url, key_file(tmp_path, stub), KEY_NAME, embed=False, rerank=False, answer=True)
        stub.check_fn = lambda body: {"verdicts": [{"item": "S1", "verdict": "supported" if "approved on Monday" in
                                                    body["messages"][1]["content"] else "overstated", "reason": "other",
                                                    "absence": False, "support": [1]}]}
        pairs = tmp_path / "pairs.json"
        pairs.write_text(json.dumps(PAIRS))
        done = subprocess.run([sys.executable, "-B", str(APP / "scenarios" / "meaning_check_probe.py"), "--pairs", str(pairs),
                               "--models", env["KOS_MODELS_CONFIG"]], capture_output=True, text=True, timeout=60)
        lines = [json.loads(line) for line in done.stdout.splitlines()]
        assert done.returncode == 0, done.stderr
        assert [(x["id"], x["verdict"]) for x in lines[:2]] == [("f1", "supported"), ("d1", "overstated")] and lines[-1]["pass"] is True
        assert len(stub.of("/chat/completions")) == 2 and "purpose=check" in done.stderr
        stub.check_fn = lambda body: {"verdicts": [{"item": "S1", "verdict": "supported", "reason": "matches", "absence": False, "support": [1]}]}
        bad = subprocess.run([sys.executable, "-B", str(APP / "scenarios" / "meaning_check_probe.py"), "--pairs", str(pairs),
                              "--models", env["KOS_MODELS_CONFIG"]], capture_output=True, text=True, timeout=60)
        assert bad.returncode == 1
        refused = subprocess.run([sys.executable, "-B", str(APP / "scenarios" / "meaning_check_probe.py"), "--pairs",
                                  str(tmp_path / "missing.json"), "--models", env["KOS_MODELS_CONFIG"]], capture_output=True,
                                 text=True, timeout=60)
        assert refused.returncode == 2
    finally:
        stub.close()

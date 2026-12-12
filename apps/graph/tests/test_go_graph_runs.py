"""SPEC-099 AC-14 and SPEC-096 amendment (j), j3 and j4, on the graph side: the runner's latched cause comes before the exit gate, the
first exhaustion signal leaves `quota` false, and a `types apply` on an allowance provider stops with exit 8 and its own reason."""
import json

import pytest

from kos_graph.extraction import model as model_mod
from kos_graph.harness.runner import AttemptState

from test_extraction_cli import last, stand  # noqa: F401  (the stand fixture)
from test_extraction_model import HEAD
from test_openrouter import Stub
from test_provider_wire_j import DECLARED, RULE, refusal


def state_with(*rows):
    state = AttemptState("d" * 64, None, pinned=False)
    for row in rows:
        state.receive_broker(row)
    return state


SIGNAL = {"event": "denied", "reason": "provider_allowance_signal", "status": 429, "permanent": False, "cause": "insufficient_quota"}
LATCH = {"event": "denied", "reason": "provider_allowance", "status": 429, "permanent": True, "cause": "insufficient_quota"}
REFUSED = {"event": "denied", "reason": "provider_refused", "status": 403, "permanent": True, "cause": "forbidden"}


@pytest.mark.parametrize("code", [0, 1])
def test_a_latched_allowance_decides_before_the_exit_gate_for_exit_0_and_exit_1(code):
    result = state_with(LATCH).result(returncode=code, seconds=1.0)
    assert result.reason == "quota_exhausted" and result.allowance is True and result.allowance_cause == "insufficient_quota"


@pytest.mark.parametrize("code", [0, 1])
def test_a_latched_403_decides_before_the_exit_gate_for_exit_0_and_exit_1(code):
    assert state_with(REFUSED).result(returncode=code, seconds=1.0).reason == "harness_provider"


def test_the_first_exhaustion_signal_leaves_quota_false_and_decides_nothing():
    result = state_with(SIGNAL).result(returncode=1, seconds=1.0)
    assert result.quota is False and result.allowance is False and result.reason != "quota_exhausted"


def test_types_apply_on_an_allowance_provider_stops_with_exit_8_and_allowance_exhausted(stand, capsys, monkeypatch, tmp_path):
    from test_types_backfill import apply, preview, prepared
    lake, data, tmp = prepared(stand, capsys)
    config = tmp_path / "go.toml"
    config.write_text(HEAD + DECLARED + '[jobs.extract_graph]\nuse = ["go:deepseek-v4.1-flash"]\n' + RULE)
    config.chmod(0o600)
    monkeypatch.setenv("KOS_MODELS_CONFIG", str(config))
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key-value")
    monkeypatch.setattr(model_mod, "HttpTransport", Stub)
    monkeypatch.setattr(model_mod, "ALLOWANCE_WAIT", 0)
    Stub.posted, Stub.bodies = [], []
    Stub.replies = [refusal(429, "insufficient_quota"), refusal(429, "insufficient_quota")]
    summary, err = apply(lake, data, capsys, preview(lake, data, capsys)["digest"], expected=8)
    assert summary["stopped"] == "allowance_exhausted" and len(Stub.posted) == 2
    line = next(l for l in err.splitlines() if "MODEL_QUOTA_EXHAUSTED" in l)
    assert "reason=allowance_exhausted" in line and "cause=insufficient_quota" in line

"""A missing provider in HARNESS_MODEL_OUTCOME is logged as `-`, not `none`/`None` (same rule as the pipeline's trace)."""
from kos_graph import log
from kos_graph.harness.route import HarnessRoute


def test_a_missing_provider_and_figures_are_dashes(capsys):
    log.event(1, "t", "T")          # makes sure the log module is usable before capture is read
    capsys.readouterr()
    HarnessRoute._emit(None, "run1", "stage", 1, "model_outcome", n=1, status=500, provider=None, tokens_in=None,
                       tokens_out=None, cost=None, allowance=None, charged=0.0)
    line = [l for l in capsys.readouterr().err.splitlines() if "HARNESS_MODEL_OUTCOME" in l]
    assert line and "provider=-" in line[0] and "cost=-" in line[0] and "allowance=-" in line[0]
    assert "provider=none" not in line[0].lower()

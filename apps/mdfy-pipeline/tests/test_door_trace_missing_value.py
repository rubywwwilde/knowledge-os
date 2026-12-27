"""A missing value in a trace line is `-`, never the word `None` (docs/architecture/LOGGING.md, seen as `provider=None` in
HARNESS_MODEL_OUTCOME on the stand). The Door's trace is the one formatter of those lines."""
import logging

from memory_os import door


def test_a_missing_fact_is_logged_as_a_dash(caplog):
    caplog.set_level(logging.INFO)
    door._trace(8, "describe", "HARNESS_MODEL_OUTCOME", "op-test", provider=None, status=200, cost_usd=None)
    line = caplog.messages[-1]
    assert "provider=-" in line and "cost_usd=-" in line and "status=200" in line
    assert "None" not in line


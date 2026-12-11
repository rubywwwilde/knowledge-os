"""SPEC-096 Amendment (d), AC-17, as Amendment (f) left it: only case (iii) stands, a review that fits is a whole review with no `OTHERS.tsv`. (d)'s
slice cases (the plan, the window, the merge, halving, the draft floor, the third pass after a slice) are deleted with the code they tested (f3). The
whole-review cases of (f) are in `test_harness_amendment_f.py`."""

from extraction_support import obj
from harness_support import items
from test_amendment4 import CIDS
from test_extraction_cli import QUOTE
from test_harness_budget import process, stand  # noqa: F401
from test_harness_cut import Steps

from kos_graph.harness import inputs, runner


def company(n, name=None):
    return obj(f"o{n}", "organization", name or f"Company {n}", QUOTE)


def answered(text):
    """A worker that exports `text` (a string, or a function of the spec giving one) after one request."""
    def step(spec):
        rows = [{"n": 1, "bytes": 1000, "status": 200, "provider": "wafer", "tokens_in": 1, "tokens_out": 1, "cost": 0.01, "charged": 0.01}]
        return runner.Result(outcome="answered", answer=(text(spec) if callable(text) else text).encode(), requests=rows, limit=spec.limit)
    return step


def test_iii_a_review_that_fits_whole_is_a_whole_review_without_others_tsv(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    seen = {}

    def second(spec):
        seen.update(spec.files)
        return items(*[company(n) for n in range(1, 61)], changed=True)
    script = Steps(answered(items(*[company(n) for n in range(1, 61)])), answered(second), answered(items(changed=False)))
    process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert "OTHERS.tsv" not in seen and len(seen[inputs.PREVIOUS_FILE].decode().splitlines()) == 62

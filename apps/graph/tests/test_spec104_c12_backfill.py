"""SPEC-104 C12, AC-42 (4), the backfill half (T-151): a backfill of `types apply --route harness` runs through the same route, runner and broker, so a pass
stopped for a second cut ends as a note run's does. The fake runner of `test_harness_cut`; no container, no model, no key."""

from test_extraction_cli import URL, run, stand  # noqa: F401
from test_harness_backfill import models  # noqa: F401
from test_harness_cut import Steps
from test_spec104_c12_runner import note_finished, pass_ends, stop_cut
from test_types_backfill import BY, prepared, preview

from kos_graph.inbox import types_commands


def test_a_backfill_pass_stopped_for_a_second_cut_ends_harness_reply_cut_as_a_note_run_does(stand, capsys, models, monkeypatch):  # noqa: F811
    lake, data, tmp = prepared(stand, capsys)
    digest = preview(lake, data, capsys)["digest"]
    script = Steps(*[stop_cut([], collect="empty")] * 3)
    original = types_commands._harness_route

    def stood_in(*args, **kwargs):
        harness, refusal = original(*args, **kwargs)
        harness.runtime_check = lambda: None
        harness.attempt_runner, harness.clock = script, script.clock
        return harness, refusal
    monkeypatch.setattr(types_commands, "_harness_route", stood_in)
    monkeypatch.delenv("KOS_GRAPH_CHECKING", raising=False)
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key")
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today", "2027-02-01",
                          "--route", "harness", "--spend-cap", "1.0"], lake, capsys)
    assert code == 7 and pass_ends(err)[0][1:4] == ("no_output", "harness_reply_cut", "reply_cut") and "harness_worker_exit" not in err
    assert note_finished(err)[-1] == ("not_done", "harness_reply_cut")

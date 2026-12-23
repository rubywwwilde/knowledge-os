"""SPEC-324, Amendment 1, C2: a scheduled graph run asks its model endpoint, and each note has its own limit.

The note runs are scripted (`process_note` is replaced by a stand-in that writes the same `run_runs` rows through `persist` and the
module's own `_not_done` and `_finish`); everything around them is the real command on a real store and a fake Lake. The model's
endpoint is a stand-in for the one request the module makes to ask it (`extraction/endpoint.py`). No network, no model, no key."""

import json
import uuid

import pytest

from kos_graph.extraction import endpoint as endpoint_mod, persist, prompt as prompt_mod, run as run_mod
from kos_graph.store import Store
from test_extraction_cli import CID, NOTE_ID, last, process
from test_amendment34 import stand  # noqa: F401
from test_schedule import scheduled  # noqa: F401  (the fixture: a local models file and a stand store)

REAL_CHECK = endpoint_mod.check      # the stand answers in place of it (conftest); the last test uses the real one

CID2 = "sha256:" + "b" * 64
CID3 = "sha256:" + "c" * 64
BAD = ["schema_failed", "answer_cut", "part_invalid", "none_kept", "check_failed"]


class Script:
    """Each call of `process_note` for a content takes the next step of that content: `done`, `unchanged` or a not-done reason."""

    def __init__(self, monkeypatch, steps, stored=None):
        self.steps = {cid: list(each) for cid, each in steps.items()}
        self.stored = stored or {}          # a content -> (extractor version, prompt digest) the stand-in stores in place of the real ones
        self.called = []
        monkeypatch.setattr(run_mod, "process_note", self.process_note)

    def process_note(self, params, *, content_id, note, epoch, **_):
        self.called.append(content_id)
        step = self.steps[content_id].pop(0)
        run = str(uuid.uuid4())
        started = params.clock()
        # What a real run stores: the run's extractor version and prompt digest, so that the shortcut's comparison has something to match.
        version, digest = self.stored.get(content_id, (run_mod.route_version(True, run_mod.route_of(params)), prompt_mod.staged_digest()))
        with params.store.tx():
            persist.start_run(params.store, run=run, run_id=params.run_id, trigger=params.trigger, content_id=content_id,
                              note_content_id=NOTE_ID, epoch=epoch, extractor_version=version,
                              prompt_digest=digest, registry_version="r", model="m", injected=False, mode="staged", route="direct")
        if step in ("done", "unchanged"):
            run_mod._finish(params, run, step, None, {}, started)
            return run_mod.Outcome(run, step)
        return run_mod._not_done(params, run, step, started, [])


def serve(p, *contents):
    """The fake Lake holds a file for each content and serves the same invented note under each content ID."""
    original = p.lake.call_raw
    p.lake.files = {f"F{n}": (cid, None) for n, cid in enumerate(contents, 1)}

    def call_raw(tool, args):
        if tool == "read_note" and args["contentId"] in contents:
            args = {**args, "contentId": CID}
        return original(tool, args)
    p.lake.call_raw = call_raw


def rows(p):
    store = Store.open(p.data, write=False)
    try:
        return [(r["source_content_id"], r["trigger"], r["result"], r["reason"]) for r in
                store.q("SELECT * FROM run_runs ORDER BY started_at, rowid")]
    finally:
        store.close()


def manual(p, capsys):
    return process(p.lake, p.data, capsys, "--all", "--passes", "staged")


def test_scheduled_note_runs_store_the_trigger_scheduled(scheduled, monkeypatch):
    p = scheduled
    serve(p, CID)
    Script(monkeypatch, {CID: ["done"]})
    assert p.execute()[0] == 0
    assert rows(p) == [(CID, "scheduled", "done", None)]


@pytest.mark.parametrize("bad", BAD)
def test_a_note_with_three_scheduled_bad_answers_is_skipped_and_a_manual_run_takes_it_again(scheduled, monkeypatch, capsys, bad):
    p = scheduled
    serve(p, CID)
    script = Script(monkeypatch, {CID: [bad, bad, bad, bad]})
    for _ in range(3):
        code, result, _ = p.execute()
        assert code == 7 and result["not_done"] == 1
    code, result, log = p.execute()
    assert code == 0 and (result["notes"], result["skipped"], result["not_done"]) == (1, 1, 0)
    assert script.called == [CID] * 3 and rows(p)[-1] == (CID, "scheduled", "skipped", "attempts_exhausted")
    assert "reason=attempts_exhausted" in log
    # still skipped at the next tick: a skip is not a finish and not a person's run
    assert p.execute()[1]["skipped"] == 1 and script.called == [CID] * 3
    # a person's run takes it again, whatever it ends with, and the schedule counts from there
    assert manual(p, capsys)[0] == 7
    assert script.called == [CID] * 4
    script.steps[CID] = [bad, bad, "done"]
    assert p.execute()[1]["not_done"] == 1 and p.execute()[1]["not_done"] == 1 and p.execute()[1]["done"] == 1
    assert script.called == [CID] * 7


def test_a_note_that_takes_the_endpoint_down_goes_last_and_is_skipped_after_three_failures_beside_a_finished_note(scheduled, monkeypatch):
    p = scheduled
    others = [CID2, CID3, "sha256:" + "d" * 64]
    script = Script(monkeypatch, {CID: ["model_unavailable"] * 4, CID2: ["done", "unchanged", "unchanged", "unchanged"],
                                  CID3: ["done", "unchanged", "unchanged"], others[2]: ["done", "unchanged"]})
    # nothing else finishes in the first run: the note's failure is the endpoint's, and counts for no note
    serve(p, CID)
    assert p.execute()[1]["not_done"] == 1
    # a new note arrives at every tick and finishes; the others are `unchanged`, which finishes nothing
    for known in range(1, 4):
        serve(p, CID, *others[:known])
        code, result, _ = p.execute()
        assert (result["done"], result["not_done"]) == (1, 1)
        assert script.called[-1] == CID and CID not in script.called[-known - 1:-1]       # the failing note goes last
    serve(p, CID, *others)
    code, result, _ = p.execute()
    assert (result["unchanged"], result["skipped"], result["not_done"]) == (3, 1, 0)
    assert rows(p)[-1] == (CID, "scheduled", "skipped", "attempts_exhausted")
    assert script.called.count(CID) == 4


def test_model_unavailable_in_runs_that_finished_nothing_exhausts_no_note(scheduled, monkeypatch):
    p = scheduled
    serve(p, CID)
    script = Script(monkeypatch, {CID: ["model_unavailable"] * 6 + ["done"]})
    for _ in range(6):
        assert p.execute()[1]["not_done"] == 1
    assert p.execute()[1]["done"] == 1
    assert script.called == [CID] * 7


def test_a_bad_answer_does_not_stop_the_run_and_a_note_after_it_is_taken(scheduled, monkeypatch):
    p = scheduled
    serve(p, CID, CID2)
    script = Script(monkeypatch, {CID: ["schema_failed"], CID2: ["done"]})
    code, result, _ = p.execute()
    assert code == 7 and (result["done"], result["not_done"]) == (1, 1) and "stopped" not in result
    assert script.called == [CID, CID2]


def test_an_endpoint_that_does_not_answer_stops_the_run_before_its_first_note(scheduled, monkeypatch):
    p = scheduled
    serve(p, CID, CID2)
    asked = []
    monkeypatch.setattr(endpoint_mod, "check", lambda base_url, **_: asked.append(base_url) or "endpoint_unreachable")
    script = Script(monkeypatch, {CID: ["done"], CID2: ["done"]})
    code, result, log = p.execute()
    assert code == 7 and result["stopped"] == "model_endpoint_unavailable" and result["not_started"] == 2
    assert (result["notes"], result["done"], result["not_done"]) == (0, 0, 0)
    assert asked == ["http://127.0.0.1:9009/v1"] and script.called == [] and p.sent == [] and rows(p) == []
    assert "MODEL_ENDPOINT_CHECKED" in log and "cause=start" in log and "reason=endpoint_unreachable" in log
    # the next tick asks again, and goes on when the endpoint answers
    monkeypatch.setattr(endpoint_mod, "check", lambda base_url, **_: None)
    assert p.execute()[1]["done"] == 2


def test_the_endpoint_is_asked_again_after_a_note_ended_model_unavailable(scheduled, monkeypatch):
    p = scheduled
    serve(p, CID, CID2, CID3)
    answers = iter([None, "endpoint_timeout"])
    asked = []
    monkeypatch.setattr(endpoint_mod, "check", lambda base_url, **_: asked.append(1) or next(answers))
    script = Script(monkeypatch, {CID: ["done"], CID2: ["model_unavailable"], CID3: ["done"]})
    code, result, log = p.execute()
    assert code == 7 and result["stopped"] == "model_endpoint_unavailable" and result["not_started"] == 1
    assert (result["notes"], result["done"], result["not_done"]) == (2, 1, 1)
    assert len(asked) == 2 and script.called == [CID, CID2] and "cause=failure" in log


def test_an_endpoint_that_answers_after_a_note_ended_model_unavailable_goes_on(scheduled, monkeypatch):
    p = scheduled
    serve(p, CID, CID2)
    asked = []
    monkeypatch.setattr(endpoint_mod, "check", lambda base_url, **_: asked.append(1) or None)
    script = Script(monkeypatch, {CID: ["model_unavailable"], CID2: ["done"]})
    code, result, _ = p.execute()
    assert code == 7 and "stopped" not in result and (result["done"], result["not_done"]) == (1, 1)
    assert len(asked) == 2 and script.called == [CID, CID2]


def test_a_manual_run_on_the_direct_route_asks_in_the_same_places(scheduled, monkeypatch, capsys):
    p = scheduled
    serve(p, CID, CID2)
    monkeypatch.setattr(endpoint_mod, "check", lambda base_url, **_: "endpoint_error")
    script = Script(monkeypatch, {CID: ["done"], CID2: ["done"]})
    code, out, log = manual(p, capsys)
    assert code == 7 and '"stopped": "model_endpoint_unavailable"' in out and script.called == [] and rows(p) == []


def test_a_checking_run_makes_no_request_to_the_endpoint(scheduled, monkeypatch, capsys):
    p = scheduled
    asked = []
    monkeypatch.setattr(endpoint_mod, "check", lambda base_url, **_: asked.append(base_url) or "endpoint_unreachable")
    answers = p.config.parent / "empty.json"
    answers.write_text("{}")
    process(p.lake, p.data, capsys, "--content-id", CID, "--answer-file", f"roots:{answers}", "--answer-file", f"links:{answers}")
    assert asked == []


def test_the_check_is_one_get_of_the_model_list_and_its_answers_are_classed():
    import http.client
    import urllib.error

    seen = []

    def opener(url, timeout):
        seen.append((url, timeout))
        raise outcome

    cases = [
        (urllib.error.HTTPError("u", 404, "x", {}, None), None), (urllib.error.HTTPError("u", 401, "x", {}, None), None),
        (urllib.error.HTTPError("u", 302, "x", {}, None), None),
        (urllib.error.HTTPError("u", 500, "x", {}, None), "endpoint_error"), (urllib.error.HTTPError("u", 503, "x", {}, None), "endpoint_error"),
        (TimeoutError(), "endpoint_timeout"), (urllib.error.URLError(TimeoutError()), "endpoint_timeout"),
        (ConnectionRefusedError(), "endpoint_unreachable"), (urllib.error.URLError(ConnectionRefusedError()), "endpoint_unreachable"),
        (http.client.RemoteDisconnected(), "endpoint_unreachable"),
    ]
    for outcome, expected in cases:
        assert REAL_CHECK("http://127.0.0.1:9009/v1/", opener=opener) == expected, outcome
    assert set(seen) == {("http://127.0.0.1:9009/v1/models", 3)}

    class Answer:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self, *_):
            raise AssertionError("the body is ignored")
    assert REAL_CHECK("http://127.0.0.1:9009/v1", opener=lambda url, timeout: Answer()) is None


def test_a_run_stopped_at_the_endpoint_check_counts_only_the_notes_still_to_take(scheduled, monkeypatch):
    """`not_started` names the work waiting: a note already extracted from this very note is not in it (a later run leaves it unchanged)."""
    p = scheduled
    serve(p, CID, CID2)
    script = Script(monkeypatch, {CID: ["done"], CID2: ["done"]})
    assert p.execute()[1]["done"] == 2                      # both extracted
    p.lake.files["F3"] = (CID3, None)                       # a third note arrives: one note is new, two are done
    serve(p, CID, CID2, CID3)
    monkeypatch.setattr(endpoint_mod, "check", lambda base_url, **_: "endpoint_unreachable")
    code, result, _ = p.execute()
    assert code == 7 and result["stopped"] == "model_endpoint_unavailable"
    assert result["not_started"] == 1


CID4 = "sha256:" + "d" * 64


def enriching(p, content):
    """The note of one content is still being written: the Lake says it is not final."""
    inner = p.lake.call_raw

    def call_raw(tool, args):
        result = inner(tool, args)
        if tool == "read_note" and args["contentId"] == content:
            body = json.loads(result["content"][0]["text"])
            body["final"] = False
            return {"content": [{"type": "text", "text": json.dumps(body)}, *result["content"][1:]]}
        return result
    p.lake.call_raw = call_raw


def endpoint_answers(monkeypatch, *answers):
    asked = []

    def check(base_url, **_):
        asked.append(1)
        return answers[min(len(asked), len(answers)) - 1]
    monkeypatch.setattr(endpoint_mod, "check", check)


def test_a_run_stopped_in_the_middle_counts_by_the_notes_it_has_taken_not_by_the_lake_order(scheduled, monkeypatch):
    """The run goes by (late, sort), the plan by the Lake: the count is the plan less the notes the run took."""
    p = scheduled
    serve(p, CID, CID2, CID3)
    Script(monkeypatch, {CID: ["model_unavailable"], CID2: ["done"], CID3: ["done"]})
    assert p.execute()[0] == 7                           # CID ended unavailable: it is `late`, the run goes on to the two others
    serve(p, CID, CID2, CID3, CID4)                      # a new note comes; the run takes CID2, CID3, CID4 and CID last
    endpoint_answers(monkeypatch, None, "endpoint_unreachable")
    Script(monkeypatch, {CID2: ["model_unavailable"]})
    code, result, _ = p.execute()
    assert code == 7 and result["stopped"] == "model_endpoint_unavailable"
    assert result["not_started"] == 2                    # CID (late, not done) and CID4 (new); CID3 is extracted from this very text


def test_the_same_plan_stopped_at_the_start_and_after_the_first_note_gives_counts_that_fit(scheduled, monkeypatch):
    p = scheduled
    serve(p, CID, CID2, CID3)
    endpoint_answers(monkeypatch, "endpoint_unreachable")
    code, at_start, _ = p.execute()
    assert code == 7 and at_start["stopped"] == "model_endpoint_unavailable" and at_start["not_started"] == 3
    endpoint_answers(monkeypatch, None, "endpoint_unreachable")
    Script(monkeypatch, {CID: ["model_unavailable"]})
    code, after_one, _ = p.execute()
    assert code == 7 and after_one["not_started"] == at_start["not_started"] - after_one["notes"] == 2


def test_a_note_still_being_enriched_counts_at_the_start_and_in_the_middle(scheduled, monkeypatch):
    p = scheduled
    serve(p, CID, CID2, CID3)
    enriching(p, CID3)
    endpoint_answers(monkeypatch, "endpoint_unreachable")
    assert p.execute()[1]["not_started"] == 3            # it is waiting for the next run as the others are
    endpoint_answers(monkeypatch, None, "endpoint_unreachable")
    Script(monkeypatch, {CID: ["model_unavailable"]})
    result = p.execute()[1]
    assert result["not_started"] == 2                    # CID2 and the note still being enriched


def test_a_note_with_no_text_and_one_a_schedule_gave_up_on_wait_for_nothing(scheduled, monkeypatch):
    p = scheduled
    serve(p, CID, CID2)
    p.lake.files["F9"] = ("sha256:" + "9" * 64, None)    # the Lake lists it and holds no note for it: `no_note`
    endpoint_answers(monkeypatch, "endpoint_unreachable")
    assert p.execute()[1]["not_started"] == 2


def test_a_note_a_schedule_gave_up_on_is_not_counted_as_waiting_when_the_run_did_not_reach_it(scheduled, monkeypatch):
    """The same test of exhaustion as when a note is taken: three scheduled failures of its own. A note the run never reached has no `skip` yet."""
    p = scheduled
    serve(p, CID)
    Script(monkeypatch, {CID: ["schema_failed"] * 3})
    for _ in range(3):
        assert p.execute()[0] == 7
    serve(p, CID, CID2, CID3)                           # two new notes come; CID is exhausted
    endpoint_answers(monkeypatch, "endpoint_unreachable")
    code, result, _ = p.execute()
    assert code == 7 and result["stopped"] == "model_endpoint_unavailable"
    assert result["not_started"] == 2                   # CID2 and CID3, not CID


# ---- SPEC-324 A1, C2, test 17: one comparison for the count and for `process_note` ----

def _first_check_stops(p, monkeypatch):
    endpoint_answers(monkeypatch, "endpoint_unreachable")
    code, result, _ = p.execute()
    assert code == 7 and result["stopped"] == "model_endpoint_unavailable"
    return result["not_started"]


def test_a_note_extracted_by_an_older_version_or_another_prompt_still_waits_and_one_the_run_would_leave_unchanged_does_not(scheduled, monkeypatch):
    """The same text as its latest finished run is not enough: the extractor version and the prompt digest must match too, as in step 4."""
    p = scheduled
    real = (run_mod.route_version(True, "direct"), prompt_mod.staged_digest())
    serve(p, CID, CID2, CID3)
    Script(monkeypatch, {CID: ["done"], CID2: ["done"], CID3: ["done"]},
           stored={CID: ("0.0.1", real[1]), CID2: (real[0], "f" * 64), CID3: real})     # older version, another digest, all the same
    assert p.execute()[1]["done"] == 3
    # At the first check: the two that would be extracted again are counted, the one that would be `unchanged` is not.
    assert _first_check_stops(p, monkeypatch) == 2
    # In the middle of the run: the first note ends unavailable, the endpoint is asked again and does not answer; of the plan, the note
    # taken is out and the one the run would leave unchanged is out.
    endpoint_answers(monkeypatch, None, "endpoint_unreachable")
    Script(monkeypatch, {CID: ["model_unavailable"]})
    code, result, _ = p.execute()
    assert code == 7 and result["notes"] == 1 and result["not_started"] == 1       # CID2 only: its prompt digest is another one


def test_the_shortcut_and_the_count_agree_on_what_would_be_left_unchanged(scheduled, monkeypatch):
    """`process_note`'s step 4 and the count use `same_as_latest`: a note it matches is `unchanged` in a run and out of `not_started`."""
    p = scheduled
    store = Store.open(p.data, write=True)
    try:
        version, digest = run_mod.settings_of(run_mod.Params(store=store, index=None, registry=None, run_id="r", source=None, setup=None,
                                                           config_refusal=None, passes="staged", trigger="scheduled"))
        with store.tx():
            persist.start_run(store, run="r1", run_id="r", trigger="cli", content_id=CID, note_content_id=NOTE_ID, epoch=1,
                              extractor_version=version, prompt_digest=digest, registry_version="r", model="m", injected=False,
                              mode="staged", route="direct")
            persist.finish_run(store, "r1", "done", None, {})
        assert run_mod.same_as_latest(store, CID, NOTE_ID, version, digest)
        assert not run_mod.same_as_latest(store, CID, NOTE_ID, "0.0.1", digest)
        assert not run_mod.same_as_latest(store, CID, NOTE_ID, version, "f" * 64)
        assert not run_mod.same_as_latest(store, CID, "sha256:" + "0" * 64, version, digest)
    finally:
        store.close()


def test_a_note_that_is_not_final_counts_whatever_an_old_finished_run_of_the_same_text_says(scheduled, monkeypatch, capsys):
    p = scheduled
    serve(p, CID, CID2)
    Script(monkeypatch, {CID: ["done"], CID2: ["done"]})
    assert p.execute()[1]["done"] == 2
    enriching(p, CID2)                                    # CID2 is being enriched again: not final, with an old run of the same text
    assert _first_check_stops(p, monkeypatch) == 1        # CID2 counts; CID is `unchanged`
    # Named by ID (the plan is the IDs given): the same.
    endpoint_answers(monkeypatch, "endpoint_unreachable")
    code, out, _ = process(p.lake, p.data, capsys, "--content-id", CID2, "--passes", "staged")
    assert code == 7 and last(out)["not_started"] == 1


def test_a_run_asked_to_extract_again_leaves_nothing_out(scheduled, monkeypatch, capsys):
    p = scheduled
    serve(p, CID, CID2)
    Script(monkeypatch, {CID: ["done"], CID2: ["done"]})
    assert p.execute()[1]["done"] == 2
    endpoint_answers(monkeypatch, "endpoint_unreachable")
    code, out, _ = process(p.lake, p.data, capsys, "--all", "--again", "--passes", "staged")
    assert code == 7 and last(out)["not_started"] == 2

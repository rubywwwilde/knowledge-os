"""SPEC-069 amendment 28, revision 2 through the entry point (AC-20 (i-e) to (i-g), the checking interface, the misuse order, the
real request on a scripted transport). The note is the one invented text of `test_extraction_cli`. Invented data only."""

import json

import pytest

from kos_graph import fault
from kos_graph.extraction import model as model_mod, prompt as prompt_mod
from kos_graph.store import Store

from extraction_support import answer, obj
from harness_support import events
from test_amendment4 import CIDS, stand3  # noqa: F401  (three contents that hold the one invented note)
from test_egress import rule, use_file
from test_extraction_cli import CID, QUOTE, URL, last, process, run
from test_extraction_model import HEAD, JOB, OPENAI, env
from staged_support import links as staged_links, roots as staged_roots
from extraction_support import link
from test_openrouter import Stub, priced, refusal

@pytest.fixture(autouse=True)
def _fault():
    fault.arm(None)
    yield
    fault.arm(None)


CLIENT = '(the "Client")'
KESTREL = "Kestrel Shelving Ltd"


def write(tmp, name, text):
    path = tmp / name
    path.write_text(text)
    return str(path)


def first_note(stand3, capsys):
    """N1 makes Kestrel Shelving Ltd and Brightwater Ltd by injected answer (the stand's models file serves the checking run)."""
    lake, data, tmp = stand3
    items = answer(obj("o1", "organization", KESTREL, QUOTE), obj("o2", "organization", "Brightwater Ltd", CLIENT))
    code, out, err = process(lake, data, capsys, "--content-id", CIDS[0], "--answer-file", write(tmp, "n1.json", items), "--today", "2027-02-01")
    assert code == 0, err[-800:]
    return lake, data, tmp


def pairs(entries) -> str:
    return json.dumps({"pairs": entries}, ensure_ascii=False)


def refused_pick(label="K-0001", name="Polka Co"):
    """An item whose name has no key of Kestrel and whose quote names none of its forms: the merge guard refuses its pick."""
    return obj("p", "organization", name, CLIENT, match=label)


def draft_of(data, content_id, nth=-1):
    s = Store.open(data, write=False)
    try:
        rows = s.q("SELECT draft_json FROM draft_drafts WHERE source_content_id=? AND status='complete' ORDER BY draft_id", (content_id,))
        return json.loads(rows[nth]["draft_json"])
    finally:
        s.close()


def second_run(stand3, capsys, tmp, *more, items=None, content=1, passes=("--passes", "single")):
    lake, data, _ = stand3
    items = items or [refused_pick()]
    return process(lake, data, capsys, *passes, "--content-id", CIDS[content], "--answer-file", write(tmp, f"n{content}.json", answer(*items)),
                   *more, "--today", "2027-02-01")


def run_rows(data, sql="SELECT * FROM run_runs ORDER BY started_at, rowid"):
    s = Store.open(data, write=False)
    try:
        return s.q(sql)
    finally:
        s.close()


# ---- the second look through the command: injected answers ---------------------------------------------------------------------------


def test_a_second_look_answer_file_restores_the_merge_and_the_counts_reach_the_run_and_the_log(stand3, capsys):
    lake, data, tmp = first_note(stand3, capsys)
    code, out, err = second_run(stand3, capsys, tmp, "--answer-file",
                                "second_look:" + write(tmp, "s.json", pairs([{"id": "P1", "same": True, "quote": QUOTE}])))
    assert code == 0
    draft = draft_of(data, CIDS[1])
    item = next(i for i in draft["items"] if i["id"] == "p")
    assert (item["decision"], item["layer"]) == ("enriched", "second_look") and item["second_look"]["outcome"] == "merged"
    assert draft["second_look_digest"] == prompt_mod.stage_digest("second_look") and draft["extractor_version"] == "2.14"
    assert draft["prompt_digest"] == prompt_mod.digest()                                      # the shortcut's key is not changed
    finished = [l for l in err.splitlines() if "NOTE_RUN_FINISHED" in l][-1]
    assert "merges_unquoted=1 second_look_asked=1 second_look_same=1 second_look_refused=0" in finished
    assert "by_second_look=1" in next(l for l in err.splitlines() if "MATCHES_DECIDED" in l and "merges_unquoted=1" in l)
    assert "ANSWER_INJECTED" in err and "stage=second_look" in err and "MODEL_CALL_SENT" not in err
    row = run_rows(data, "SELECT * FROM run_runs ORDER BY started_at DESC, rowid DESC")[0]
    assert row["injected"] == 1 and row["model"] == "none"
    assert [r["org"] for r in run_rows(data, "SELECT COUNT(*) AS org FROM idx_objects WHERE type_key='organization'")] == [2]


def test_a_second_look_only_answer_file_is_accepted_in_a_single_run_beside_the_bare_path(stand3, capsys):
    lake, data, tmp = first_note(stand3, capsys)
    code, out, err = second_run(stand3, capsys, tmp, "--answer-file", "second_look:" + write(tmp, "s.json", pairs([{"id": "P1", "same": False}])))
    assert code == 0 and "reason=not_same" not in err
    item = next(i for i in draft_of(data, CIDS[1])["items"] if i["id"] == "p")
    assert item["second_look"]["reason"] == "not_same" and item["decision"] == "unsure"


def test_a_staged_run_takes_the_second_look_file_and_keeps_its_digest_beside_the_prompt_digests(stand3, capsys):
    lake, data, tmp = first_note(stand3, capsys)
    r = write(tmp, "r.json", staged_roots(refused_pick()))
    li = write(tmp, "l.json", staged_links(link("l1", "mentioned_in", "p", "C-NOTE", QUOTE)))
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CIDS[1], "--answer-file", f"roots:{r}",
                             "--answer-file", f"links:{li}", "--answer-file",
                             "second_look:" + write(tmp, "s.json", pairs([{"id": "P1", "same": True, "quote": QUOTE}])),
                             "--today", "2027-02-01")
    assert code == 0, err[-600:]
    draft = draft_of(data, CIDS[1])
    assert draft["extractor_version"] == "3.14" and draft["prompt_digests"]["second_look"] == prompt_mod.stage_digest("second_look")
    assert set(draft["prompt_digests"]) == {"roots", "subtypes", "links", "second_look"}
    assert next(i for i in draft["items"] if i["id"] == "p")["layer"] == "second_look"
    stages = json.loads(run_rows(data, "SELECT stages_json FROM run_runs ORDER BY started_at DESC, rowid DESC")[0]["stages_json"])
    assert stages["passes"]["second_look"]["pairs"] == 1 and stages["passes"]["second_look"]["same"] == 1
    assert stages["total"]["requests"] == 0


def test_an_injected_run_without_a_models_file_or_without_the_job_is_refused_like_a_real_one(stand3, capsys, monkeypatch, tmp_path):
    lake, data, tmp = first_note(stand3, capsys)
    before = run_rows(data, "SELECT (SELECT COUNT(*) FROM idx_objects) AS o, (SELECT COUNT(*) FROM draft_drafts) AS d")
    monkeypatch.delenv("KOS_MODELS_CONFIG")
    code, out, err = second_run(stand3, capsys, tmp, "--answer-file", "second_look:" + write(tmp, "s.json", pairs([])))
    assert code == 7 and "MODEL_NOT_CONFIGURED" in err
    assert (run_rows(data)[-1]["result"], run_rows(data)[-1]["reason"]) == ("not_done", "model_not_configured")
    assert "EGRESS_DECIDED" not in err and "SECOND_LOOK_ASKED" not in err and "ANSWER_INJECTED" not in err
    use_file(monkeypatch, tmp_path, HEAD + OPENAI + rule("all"))               # a file that names no `extract_graph` job
    code, out, err = second_run(stand3, capsys, tmp, "--answer-file", "second_look:" + write(tmp, "s.json", pairs([])))
    assert code == 7 and run_rows(data)[-1]["reason"] == "model_not_configured" and "SECOND_LOOK_ASKED" not in err
    assert run_rows(data, "SELECT (SELECT COUNT(*) FROM idx_objects) AS o, (SELECT COUNT(*) FROM draft_drafts) AS d") == before


def test_an_injected_run_on_a_file_whose_layer_is_not_allowed_is_refused_layer_not_allowed(stand3, capsys, monkeypatch, tmp_path):
    lake, data, tmp = first_note(stand3, capsys)
    use_file(monkeypatch, tmp_path, HEAD.replace("synthetic", "customer") + "[providers.local]\nprotocol = \"chat-completions\"\n"
             "locality = \"local\"\nbase_url = \"http://127.0.0.1:11434/v1\"\n[jobs.extract_graph]\nuse = [\"local:m\"]\n")
    code, out, err = second_run(stand3, capsys, tmp, "--answer-file", "second_look:" + write(tmp, "s.json", pairs([])))
    assert code == 7 and (run_rows(data)[-1]["result"], run_rows(data)[-1]["reason"]) == ("not_done", "layer_not_allowed")


def test_quota_at_two_counts_the_second_looks_injected_answer_and_ends_the_run_not_done(stand3, capsys, monkeypatch):
    lake, data, tmp = first_note(stand3, capsys)
    monkeypatch.setenv("KOS_GRAPH_FAULT", "quota_at:2")
    objects = run_rows(data, "SELECT COUNT(*) AS n FROM idx_objects")[0]["n"]
    code, out, err = second_run(stand3, capsys, tmp, "--answer-file", "second_look:" + write(tmp, "s.json", pairs([{"id": "P1", "same": False}])))
    assert code == 8 and last(out)["stopped"] == "quota_exhausted" and err.count("MODEL_QUOTA_EXHAUSTED") == 1
    row = run_rows(data)[-1]
    assert (row["result"], row["reason"]) == ("not_done", "quota_exhausted")
    calls = run_rows(data, "SELECT attempt, stage FROM draft_calls WHERE run=(SELECT run FROM run_runs WHERE reason='quota_exhausted') ORDER BY attempt")
    assert [(c["attempt"], c["stage"]) for c in calls] == [(1, None), (2, "second_look")]
    assert run_rows(data, "SELECT COUNT(*) AS n FROM idx_objects")[0]["n"] == objects
    assert [d for d in run_rows(data, "SELECT source_content_id FROM draft_drafts") if d["source_content_id"] == CIDS[1]] == []


def test_a_run_with_no_second_look_answer_makes_no_request_and_does_not_move_the_quota_counter(stand3, capsys, monkeypatch):
    lake, data, tmp = first_note(stand3, capsys)
    monkeypatch.setenv("KOS_GRAPH_FAULT", "quota_at:2")
    code, out, err = second_run(stand3, capsys, tmp)
    assert code == 0 and "MODEL_QUOTA_EXHAUSTED" not in err and "stage=second_look" not in err
    item = next(i for i in draft_of(data, CIDS[1])["items"] if i["id"] == "p")
    assert item["second_look"]["reason"] == "no_answer" and item["second_look"]["same"] is None and item["second_look"]["pair"] == "P1"
    assert "pairs=1 same=0" in next(l for l in err.splitlines() if "SECOND_LOOK_DECIDED" in l) and "no_answer=1" in err
    assert run_rows(data, "SELECT COUNT(*) AS n FROM draft_stage_blocks WHERE stage='second_look' AND block='pairs'")[0]["n"] == 1


# ---- the misuse order of --live-pass --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("checking, files, expected", [
    (False, [], "checking_off"),                                        # all three apply: the first
    (False, ["second_look:X"], "checking_off"),
    (True, [], "live_pass_without_answers"),
    (True, ["second_look:X"], "live_pass_and_answer"),
    (True, ["second_look:X", "A"], "live_pass_and_answer"),
])
def test_live_pass_misuse_is_given_in_the_stated_order(stand3, capsys, monkeypatch, checking, files, expected):
    lake, data, tmp = stand3
    if not checking:
        monkeypatch.delenv("KOS_GRAPH_CHECKING")
    argv = []
    for name in files:
        argv += ["--answer-file", name if ":" not in name else name]
    before = len(lake.calls)
    code, out, err = process(lake, data, capsys, "--content-id", CIDS[0], "--content-id", CIDS[1], *argv, "--live-pass", "second_look")
    assert code == 2 and last(out)["reason"] == expected and len(lake.calls) == before


def test_live_pass_misuse_precedes_the_answer_file_misuses(stand3, capsys):
    lake, data, tmp = stand3
    code, out, err = process(lake, data, capsys, "--content-id", CIDS[0], "--content-id", CIDS[1], "--answer-file", "second_look:X",
                             "--answer-file", "roots:Y", "--live-pass", "second_look")
    assert code == 2 and last(out)["reason"] == "live_pass_and_answer"            # `answer_files_need_one_content` comes after
    code, out, err = process(lake, data, capsys, "--content-id", CIDS[0], "--content-id", CIDS[1], "--answer-file", "A", "--live-pass", "second_look")
    assert code == 2 and last(out)["reason"] == "answer_files_need_one_content"


# ---- the real request on a scripted transport ------------------------------------------------------------------------------------------


@pytest.fixture
def scripted(monkeypatch, tmp_path):
    monkeypatch.setattr(model_mod, "HttpTransport", Stub)
    monkeypatch.setattr(model_mod.time, "sleep", lambda seconds: None)
    Stub.replies, Stub.posted, Stub.bodies = [], [], []
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key-value")
    return Stub


def real_models(monkeypatch, tmp_path, scope="all"):
    use_file(monkeypatch, tmp_path, HEAD + OPENAI + JOB + rule(scope), "real.toml")


def real_run(lake, data, capsys, *contents, passes=("--passes", "single")):
    return process(lake, data, capsys, *passes, *[x for c in contents for x in ("--content-id", c)], "--today", "2027-02-01")


def test_the_real_second_look_is_one_more_request_with_its_own_system_line_stage_cost_and_pass(stand3, scripted, capsys, monkeypatch, tmp_path):
    lake, data, tmp = first_note(stand3, capsys)
    real_models(monkeypatch, tmp_path)
    scripted.replies = [priced(answer(refused_pick()), cost=0.001),
                        priced(pairs([{"id": "P1", "same": True, "quote": QUOTE}]), cost=0.0005, tokens=(7, 3, 0))]
    code, out, err = real_run(lake, data, capsys, CIDS[1])
    assert code == 0 and len(scripted.posted) == 2 and abs(last(out)["cost_usd"] - 0.0015) < 1e-9
    first, second = (json.loads(b) for b in scripted.bodies)
    assert second["messages"][0]["content"] == prompt_mod.SYSTEM_LINES["second_look"] and first["messages"][0]["content"] == model_mod.SYSTEM_LINE
    assert second["response_format"] == {"type": "json_object"} and "# Pairs" in second["messages"][1]["content"]
    assert second["messages"][1]["content"].count("P1\nfound: organization | Polka Co | aliases: (none)") == 1
    assert QUOTE in second["messages"][1]["content"].split("# The note text")[1]
    sent = [l for l in err.splitlines() if "MODEL_CALL_SENT" in l]
    answered = [l for l in err.splitlines() if "MODEL_CALL_ANSWERED" in l]
    assert len(sent) == 2 and "stage=second_look" in sent[1] and "stage=" not in sent[0] and "stage=second_look" in answered[1]
    row = run_rows(data, "SELECT * FROM run_runs ORDER BY started_at DESC, rowid DESC")[0]
    assert row["calls"] == 2 and row["tokens_in"] == 17 and row["tokens_out"] == 8
    stages = json.loads(row["stages_json"])
    assert stages["passes"]["single"]["requests"] == 1 and stages["passes"]["second_look"]["requests"] == 1
    assert stages["passes"]["second_look"]["cost"] == 0.0005 and stages["total"]["requests"] == 2
    calls = run_rows(data, "SELECT attempt, stage, injected FROM draft_calls ORDER BY rowid DESC LIMIT 2")
    assert sorted((c["attempt"], c["stage"], c["injected"]) for c in calls) == [(1, None, 0), (2, "second_look", 0)]
    assert "SECOND_LOOK_DECIDED" in err and "cost=0.000500" in next(l for l in err.splitlines() if "SECOND_LOOK_DECIDED" in l)


def test_a_403_on_the_second_look_makes_every_pair_call_failed_and_the_note_run_goes_on(stand3, scripted, capsys, monkeypatch, tmp_path):
    lake, data, tmp = first_note(stand3, capsys)
    real_models(monkeypatch, tmp_path)
    scripted.replies = [priced(answer(refused_pick())), refusal(403)]
    code, out, err = real_run(lake, data, capsys, CIDS[1])
    assert code == 0 and last(out)["done"] == 1 and "provider_refused" in err.split("MODEL_CALL_FAILED")[1].split("\n")[0]
    assert "stage=second_look" in next(l for l in err.splitlines() if "MODEL_CALL_FAILED" in l)
    item = next(i for i in draft_of(data, CIDS[1])["items"] if i["id"] == "p")
    assert (item["second_look"]["outcome"], item["second_look"]["reason"], item["decision"]) == ("refused", "call_failed", "unsure")
    assert run_rows(data)[-1]["reason"] is None and "MODEL_PROVIDER_REFUSED_STOP" not in err
    stored = run_rows(data, "SELECT attempt, stage, http_status FROM draft_calls ORDER BY rowid DESC LIMIT 2")
    assert sorted((c["attempt"], c["stage"], c["http_status"]) for c in stored) == [(1, None, 200), (2, "second_look", 403)]


def test_a_timeout_on_every_attempt_of_the_second_look_makes_every_pair_call_failed(stand3, scripted, capsys, monkeypatch, tmp_path):
    lake, data, tmp = first_note(stand3, capsys)
    real_models(monkeypatch, tmp_path)

    class Slow(Stub):
        def post(self, url, headers, body):
            Stub.posted.append(url)
            if len(Stub.posted) == 1:
                return Stub.replies.pop(0)
            raise TimeoutError

    monkeypatch.setattr(model_mod, "HttpTransport", Slow)
    scripted.replies = [priced(answer(refused_pick()))]
    code, out, err = real_run(lake, data, capsys, CIDS[1])
    item = next(i for i in draft_of(data, CIDS[1])["items"] if i["id"] == "p")
    assert code == 0 and item["second_look"]["reason"] == "call_failed" and len(scripted.posted) == 2      # one extraction, one try: a timeout is not retried (amendment 31)
    failed, = events(err, "MODEL_CALL_FAILED")
    assert (failed["reason"], failed["retry"], failed["stage"]) == ("timeout", "no", "second_look")
    # The physical timeout and the logical close describe the same failed call.
    finished, = [row for row in events(err, "PROVIDER_FINISHED") if row["stage"] == "second_look"]
    closed, = [row for row in events(err, "PROVIDER_CLOSED") if row["stage"] == "second_look"]
    for row in (finished, closed):
        assert row["provider_reason"] == row["provider_outcome"] == "timeout"
        assert row["request_id"] == failed["request_id"]
    assert finished["attempt_id"] == failed["attempt_id"]
    assert closed["dispatch_count"] == "1"


def test_a_truncated_second_look_answer_makes_one_request_and_every_pair_answer_invalid(stand3, scripted, capsys, monkeypatch, tmp_path):
    """Amendment 31: `finish_reason` `length` is an invalid whole answer; the second look is not asked again; the row keeps the reason."""
    lake, data, tmp = first_note(stand3, capsys)
    real_models(monkeypatch, tmp_path)
    valid = pairs([{"id": "P1", "same": True, "quote": QUOTE}])
    cut = priced(valid)
    body = json.loads(cut.body)
    body["choices"][0]["finish_reason"] = "length"
    scripted.replies = [priced(answer(refused_pick())), model_mod.Response(200, {}, json.dumps(body).encode())]
    code, out, err = real_run(lake, data, capsys, CIDS[1])
    item = next(i for i in draft_of(data, CIDS[1])["items"] if i["id"] == "p")
    assert code == 0 and len(scripted.posted) == 2 and (item["second_look"]["outcome"], item["second_look"]["reason"]) == ("refused", "answer_invalid")
    assert "finish=length" in err
    rows = run_rows(data, "SELECT stage, rejection FROM draft_calls ORDER BY rowid DESC LIMIT 1")
    assert (rows[0]["stage"], rows[0]["rejection"]) == ("second_look", "answer_truncated")


def test_two_second_look_403s_in_a_row_do_not_stop_the_command_and_both_contents_end_done(stand3, scripted, capsys, monkeypatch, tmp_path):
    """Amendment 26's stop after two refused note runs counts runs that end `provider_refused`; a second look's 403 ends no run."""
    lake, data, tmp = first_note(stand3, capsys)
    real_models(monkeypatch, tmp_path)
    scripted.replies = [priced(answer(refused_pick())), refusal(403), priced(answer(refused_pick("K-0001", "Polka Two"))), refusal(403)]
    code, out, err = real_run(lake, data, capsys, CIDS[1], CIDS[2])
    summary = last(out)
    assert code == 0 and (summary["done"], summary["not_done"], summary["notes"]) == (2, 0, 2) and "stopped" not in summary
    assert "MODEL_PROVIDER_REFUSED_STOP" not in err and err.count("provider_refused") == 2
    assert [r["reason"] for r in run_rows(data)][-2:] == [None, None]


def test_extraction_403s_still_stop_the_command_after_two_runs(stand3, scripted, capsys, monkeypatch, tmp_path):
    lake, data, tmp = first_note(stand3, capsys)
    real_models(monkeypatch, tmp_path)
    scripted.replies = [refusal(403), refusal(403)]
    code, out, err = real_run(lake, data, capsys, CIDS[1], CIDS[2], CIDS[1])
    assert last(out)["stopped"] == "provider_refused" and last(out)["not_started"] == 1 and "MODEL_PROVIDER_REFUSED_STOP" in err


def test_a_live_pass_calls_only_the_second_look_and_names_the_jobs_model_in_the_run(stand3, scripted, capsys, monkeypatch, tmp_path):
    lake, data, tmp = first_note(stand3, capsys)
    real_models(monkeypatch, tmp_path)
    scripted.replies = [priced(pairs([{"id": "P1", "same": True, "quote": QUOTE}]), cost=0.0002)]
    code, out, err = second_run(stand3, capsys, tmp, "--live-pass", "second_look")
    assert code == 0 and len(scripted.posted) == 1
    row = run_rows(data, "SELECT * FROM run_runs ORDER BY started_at DESC, rowid DESC")[0]
    assert (row["injected"], row["model"]) == (1, "gpt-6.1-terra")
    configured = next(l for l in err.splitlines() if "EXTRACTOR_CONFIGURED" in l)
    assert "live_pass=second_look" in configured and "checking=true" in configured
    egress = next(l for l in err.splitlines() if "EGRESS_DECIDED" in l)
    assert "injected=1" in egress and "scope=all" in egress and "provider=openai" in egress
    assert "ANSWER_INJECTED" in err and "MODEL_CALL_SENT" in err and "stage=second_look" in next(l for l in err.splitlines() if "MODEL_CALL_SENT" in l)
    calls = run_rows(data, "SELECT attempt, stage, injected FROM draft_calls ORDER BY rowid DESC LIMIT 2")
    assert sorted((c["attempt"], c["stage"], c["injected"]) for c in calls) == [(1, None, 1), (2, "second_look", 0)]
    assert abs(last(out)["cost_usd"] - 0.0002) < 1e-9
    item = next(i for i in draft_of(data, CIDS[1])["items"] if i["id"] == "p")
    assert item["layer"] == "second_look"


def test_a_live_pass_with_a_key_missing_is_refused_on_every_note_run_as_step_one_is(stand3, capsys, monkeypatch, tmp_path):
    lake, data, tmp = first_note(stand3, capsys)
    real_models(monkeypatch, tmp_path)
    monkeypatch.delenv("INVENTED_KEY_VAR", raising=False)
    code, out, err = second_run(stand3, capsys, tmp, "--live-pass", "second_look")
    assert code == 7 and run_rows(data)[-1]["reason"] == "key_missing" and "SECOND_LOOK_ASKED" not in err

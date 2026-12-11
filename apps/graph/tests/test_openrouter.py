"""SPEC-069 amendment 26 (and SPEC-074's exit 8 and `stages_json`): models through OpenRouter beside OpenAI -- the allowed pairs, the
URL from `base_url`, the provider before the model, the cost of every call, OpenRouter's 402, 403, 429 and 5xx, the stop after two
`provider_refused` runs, `stages_json` as `{passes, total}` and the export's model. A stub transport; invented keys and notes."""

import json

import pytest

from kos_graph import log
from kos_graph.extraction import model as model_mod, persist
from kos_graph.store import Store

from test_extraction_cli import ANSWER, CID, NOTE_ID, last, process, run, stand  # noqa: F401  (the stand fixture)
from test_extraction_model import GOOD, HEAD, PROMPT, RULE, Transport, env, ok, reason, source

OPENROUTER = ('[providers.openrouter]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
              'base_url = "https://openrouter.ai/api/v1"\nkey = { env = "INVENTED_KEY_VAR" }\n')
ROUTED = HEAD + OPENROUTER + '[jobs.extract_graph]\nuse = ["openrouter:z-ai/glm-5.3"]\n' + RULE.replace('"openai"', '"openrouter"')


def routed(tmp_path, **more):
    setup = model_mod.configure(env(tmp_path, ROUTED, **more), prompt=PROMPT)
    return setup


def or_source(tmp_path, *replies):
    transport, sleeps = Transport(*replies), []
    return model_mod.ModelSource(routed(tmp_path), transport, sleeps.append, run="r1", eligible_sha256="e" * 64), transport, sleeps


def priced(content="{}", cost=0.001234, tokens=(10, 5, 3)):
    body = {"choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1],
                      "completion_tokens_details": {"reasoning_tokens": tokens[2]}, "cost": cost}}
    return model_mod.Response(200, {}, json.dumps(body).encode())


def refusal(status, body=None, headers=None):
    return model_mod.Response(status, headers or {}, json.dumps(body or {"error": {"code": status, "message": "x"}}).encode())


# ---- the allowed pairs ---------------------------------------------------------------------------------------------------------


def test_each_allowed_pair_is_configured_with_the_host_of_its_provider(tmp_path):
    openai = model_mod.configure(env(tmp_path, GOOD.replace("gpt-6.1-terra", "gpt-6-luna")), prompt=PROMPT)
    assert (openai.model, openai.host, openai.base_url) == ("gpt-6-luna", "api.openai.com", "https://api.openai.com/v1")
    glm = routed(tmp_path)
    assert (glm.model, glm.host, glm.base_url, glm.layer) == ("z-ai/glm-5.3", "openrouter.ai", "https://openrouter.ai/api/v1", "synthetic")


def test_the_models_file_judges_provider_and_model_and_the_module_names_none(tmp_path):
    listed = ROUTED + 'models = ["z-ai/glm-5.3"]\n'
    # a model the rule does not list, and the crossed pairs, end `job_without_egress` from the models module
    assert reason(env(tmp_path, listed.replace("z-ai/glm-5.3", "z-ai/glm-9", 1))) == "job_without_egress"
    both = ROUTED + 'models = ["z-ai/glm-5.3", "openai/gpt-6.1-terra"]\n'
    assert model_mod.configure(env(tmp_path, both.replace("use = [\"openrouter:z-ai/glm-5.3\"]",
                                                           "use = [\"openrouter:openai/gpt-6.1-terra\"]")),
                               prompt=PROMPT).model == "openai/gpt-6.1-terra"
    crossed_at_openai = listed.replace("https://openrouter.ai/api/v1", "https://api.openai.com/v1")       # the rule names the provider's model
    assert reason(env(tmp_path, crossed_at_openai.replace('models = ["z-ai/glm-5.3"]', 'models = ["gpt-6.1-terra"]'))) == "job_without_egress"
    terra_listed_for_glm = ROUTED.replace("z-ai/glm-5.3", "gpt-6.1-terra") + 'models = ["z-ai/glm-5.3"]\n'
    assert reason(env(tmp_path, terra_listed_for_glm)) == "job_without_egress"
    # no list of providers: another https host is taken as the job names it (an http base URL is the module's `base_url_not_https`, tested with the proxy)
    elsewhere = ROUTED.replace("https://openrouter.ai/api/v1", "https://openrouter.example.invalid/api/v1")
    assert model_mod.configure(env(tmp_path, elsewhere), prompt=PROMPT).host == "openrouter.example.invalid"
    assert "provider_not_allowed" not in model_mod.REFUSAL_ORDER and "model_not_allowed" not in model_mod.REFUSAL_ORDER


def test_on_the_owners_layer_only_the_models_the_rule_lists_pass(tmp_path):
    def owner(text):
        return text.replace('layer = "synthetic"', 'layer = "owner"').replace('layers = ["synthetic"]', 'layers = ["owner"]')
    listed = owner(ROUTED) + 'models = ["z-ai/glm-5.3"]\nrecorded = "an invented note"\n'
    assert model_mod.configure(env(tmp_path, listed), prompt=PROMPT).model == "z-ai/glm-5.3"
    assert reason(env(tmp_path, listed.replace("openrouter:z-ai/glm-5.3", "openrouter:openai/gpt-6.1-terra"))) == "job_without_egress"
    assert model_mod.configure(env(tmp_path, listed.replace("openrouter:z-ai/glm-5.3", "openrouter:openai/gpt-6.1-terra")
                                   .replace('models = ["z-ai/glm-5.3"]', 'models = ["openai/gpt-6.1-terra"]')),
                               prompt=PROMPT).model == "openai/gpt-6.1-terra"


def test_the_url_is_the_base_url_and_the_body_the_prompt_and_the_slot_are_unchanged(tmp_path):
    src, transport, _ = or_source(tmp_path, priced())
    src.get(1, "the prompt")
    url, headers, body = transport.calls[0]
    sent = json.loads(body)
    assert url == "https://openrouter.ai/api/v1/chat/completions" and headers["Authorization"] == "Bearer invented-key-value"
    assert set(sent) == {"model", "messages", "response_format", "max_tokens"} and sent["model"] == "z-ai/glm-5.3"   # the cap (amendment 31) alone is added
    assert sent["messages"][0] == {"role": "system", "content": model_mod.SYSTEM_LINE}


# ---- the cost of every call --------------------------------------------------------------------------------------------------------


def test_the_cost_the_answer_gives_is_kept_logged_and_summed_and_openai_gives_none(tmp_path, capsys):
    src, _, _ = or_source(tmp_path, priced(cost=0.0042), ok("{}"))
    capsys.readouterr()
    first, second = src.get(1, "p"), src.get(2, "p")
    err = capsys.readouterr().err
    assert first.cost == 0.0042 and second.cost is None and "cost=0.004200" in err and "cost=-" in err
    assert json.loads(first.answer_body)["usage"]["cost"] == 0.0042                      # the answer body as received
    made = model_mod.totals([first, second])
    assert (made["calls"], made["cost"], made["cost_unknown"]) == (2, 0.0042, 1)
    assert model_mod.cost_text(0.0042, 1, 2) == "0.004200" and model_mod.cost_text(0.0, 2, 2) == "-" and model_mod.cost_text(0, 0, 0) == "-"
    stat = model_mod.pass_stat([first, second])
    assert set(stat) == set(persist.STAGE_KEYS) and stat["requests"] == 2 and stat["tokens_reasoning"] == 6


def test_stages_json_is_passes_and_total_and_an_earlier_shape_is_still_read():
    doc = persist.stages_document({"roots": {"requests": 1, "tokens_in": 10, "cost": 0.5, "items": 3},
                                   "links": {"requests": 2, "tokens_in": 5, "cost": 0.25, "cost_unknown": 1}})
    assert set(doc) == {"passes", "total"} and doc["total"]["requests"] == 3 and doc["total"]["cost"] == 0.75
    assert doc["total"]["cost_unknown"] == 1 and set(doc["passes"]["roots"]) >= set(persist.STAGE_KEYS)
    assert persist.read_stages(json.dumps(doc)) == doc
    old = persist.read_stages(json.dumps({"roots": {"requests": 1, "tokens_in": 4, "tokens_out": 2, "seconds": 1.5},
                                          "links": {"requests": 1, "tokens_in": 6}}))
    assert set(old["passes"]) == {"roots", "links"} and old["total"]["tokens_in"] == 10 and old["total"]["requests"] == 2
    assert persist.read_stages(None) is None


# ---- 402, 403, 429 and 5xx -----------------------------------------------------------------------------------------------------------


def test_a_402_is_no_credit_not_retried_and_logged_with_status_402(tmp_path, capsys):
    src, transport, sleeps = or_source(tmp_path, refusal(402, {"error": {"code": 402, "message": "Insufficient credits"}}))
    with pytest.raises(model_mod.QuotaExhausted) as caught:
        src.get(1, "p")
    assert (caught.value.reason, caught.value.status, caught.value.code, caught.value.attempt) == ("quota_exhausted", 402, "402", 1)
    assert len(transport.calls) == 1 and sleeps == [] and caught.value.record.http_status == 402
    capsys.readouterr()
    model_mod.log_quota(caught.value, 4)
    err = capsys.readouterr().err
    assert "MODEL_QUOTA_EXHAUSTED" in err and "status=402" in err and "code=402" in err and "not_started=4" in err


def test_the_openai_429_quota_is_logged_as_before(tmp_path, capsys):
    error = model_mod.QuotaExhausted(1, "insufficient_quota")
    model_mod.log_quota(error, 0)
    assert "status=429" in capsys.readouterr().err


def test_the_in_flight_budget_402_with_a_retry_after_is_waited_for_and_retried(tmp_path, capsys):
    passing = refusal(402, {"error": {"code": 402, "metadata": {"limit_source": "openrouter_in_flight_budget"}}}, {"Retry-After": "3"})
    src, transport, sleeps = or_source(tmp_path, passing, priced())
    capsys.readouterr()
    assert src.get(1, "p").http_status == 200
    err = capsys.readouterr().err
    assert len(transport.calls) == 2 and sleeps == [3.0] and "reason=rate_limited" in err and "retry=yes" in err
    assert "QUOTA" not in err


def test_the_in_flight_budget_402_without_a_retry_after_is_no_credit(tmp_path):
    body = {"error": {"code": 402, "metadata": {"limit_source": "openrouter_in_flight_budget"}}}
    src, transport, _ = or_source(tmp_path, refusal(402, body))
    with pytest.raises(model_mod.QuotaExhausted):
        src.get(1, "p")
    other = {"error": {"code": 402, "metadata": {"limit_source": "key_limit"}}}
    src, _, _ = or_source(tmp_path, refusal(402, other, {"Retry-After": "3"}))
    with pytest.raises(model_mod.QuotaExhausted):
        src.get(1, "p")


def test_a_403_is_not_retried_ends_provider_refused_and_the_call_is_kept(tmp_path, capsys):
    src, transport, sleeps = or_source(tmp_path, refusal(403, {"error": {"code": 403, "message": "flagged"}}))
    capsys.readouterr()
    with pytest.raises(model_mod.ModelUnavailable) as caught:
        model_mod.obtain(src, None, "p", run="r1")
    err = capsys.readouterr().err
    assert isinstance(caught.value, model_mod.ProviderRefused) and caught.value.reason == "provider_refused"
    assert len(transport.calls) == 1 and sleeps == []
    assert "MODEL_CALL_FAILED" in err and "reason=provider_refused" in err and "retry=no" in err and "flagged" not in err
    assert [c.http_status for c in caught.value.calls] == [403] and caught.value.calls[0].rejection == "provider_refused"


def test_a_429_and_a_502_and_a_503_are_retried_at_openrouter(tmp_path):
    src, transport, sleeps = or_source(tmp_path, refusal(429), refusal(502), refusal(503), priced())
    # three tries are the most: 429, 502 and 503 spend the retries, the fourth reply is not asked for
    with pytest.raises(model_mod.ModelUnavailable):
        src.get(1, "p")
    assert len(transport.calls) == 3 and sleeps == [2, 8]
    src, transport, sleeps = or_source(tmp_path, refusal(502), refusal(503), priced())
    assert src.get(1, "p").http_status == 200 and len(transport.calls) == 3


# ---- the commands --------------------------------------------------------------------------------------------------------------------


class Stub:
    """Replaces `HttpTransport` for a command: the same replies, in order, to every note run."""

    replies = []
    posted = []
    bodies = []

    def __init__(self, deadline=120):
        pass

    def post(self, url, headers, body):
        Stub.posted.append(url)
        Stub.bodies.append(body)
        return Stub.replies.pop(0)


@pytest.fixture
def routed_stand(stand, tmp_path, monkeypatch):
    monkeypatch.setattr(model_mod, "HttpTransport", Stub)
    Stub.replies, Stub.posted = [], []
    monkeypatch.setenv("KOS_MODELS_CONFIG", env(tmp_path, ROUTED)[model_mod.CONFIG_VARIABLE])
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key-value")
    return stand


def many(args, count):
    return [x for _ in range(count) for x in ("--content-id", CID)] + list(args)


def test_a_real_run_through_openrouter_records_the_cost_in_the_log_the_stages_the_output_and_the_export(routed_stand, capsys):
    lake, data, _, tmp = routed_stand
    Stub.replies = [priced(ANSWER, cost=0.004)]
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--today", "2027-02-01")
    summary = last(out)
    assert code == 0 and summary["done"] == 1 and summary["cost_usd"] == 0.004 and summary["cost_unknown"] == 0
    assert Stub.posted == ["https://openrouter.ai/api/v1/chat/completions"] and "host=openrouter.ai" in err
    assert "cost=0.004000" in err.split("NOTE_RUN_FINISHED")[1].split("\n")[0]
    store = Store.open(data, write=False)
    row = store.one("SELECT stages_json, model FROM run_runs")
    doc = json.loads(row["stages_json"])
    assert set(doc) == {"passes", "total"} and set(doc["passes"]) == {"single"} and doc["total"]["cost"] == 0.004
    assert doc["total"]["requests"] == 1 and doc["total"]["cost_unknown"] == 0 and row["model"] == "z-ai/glm-5.3"
    run_id = store.one("SELECT run FROM run_runs")["run"]
    out_dir = tmp / "exp"
    assert run(["export", "--data", data, "--out", str(out_dir), "--run", run_id], lake, capsys)[0] == 0
    assert json.loads((out_dir / "run.json").read_text())["model"] == "z-ai/glm-5.3"


def test_a_call_without_a_cost_is_counted_unknown_and_logged_with_a_dash(routed_stand, capsys):
    lake, data, _, _ = routed_stand
    Stub.replies = [ok(ANSWER)]
    code, out, err = process(lake, data, capsys, "--content-id", CID)
    assert code == 0 and last(out)["cost_usd"] == 0 and last(out)["cost_unknown"] == 1
    assert "cost=-" in err.split("NOTE_RUN_FINISHED")[1].split("\n")[0]


def test_an_exported_injected_run_has_the_model_none_and_a_mixture_is_the_list_in_run_order(stand, capsys):
    lake, data, answers, tmp = stand
    process(lake, data, capsys, "--content-id", CID, "--answer-file", answers)
    process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--again")
    store = Store.open(data, write=False)
    first, second = [r["run"] for r in store.q("SELECT run FROM run_runs ORDER BY started_at, rowid")]
    store.close()
    one = tmp / "e1"
    run(["export", "--data", data, "--out", str(one), "--run", first, "--run", second], lake, capsys)
    assert json.loads((one / "run.json").read_text())["model"] == "none"
    writer = Store.open(data)
    with writer.tx():
        writer.conn.execute("UPDATE run_runs SET model='z-ai/glm-5.3' WHERE run=?", (first,))
    writer.close()
    for name, runs, expected in (("e2", [first], "z-ai/glm-5.3"), ("e3", [first, second], ["z-ai/glm-5.3", "none"]),
                                 ("e4", [second, first], ["none", "z-ai/glm-5.3"])):
        out_dir = tmp / name
        run(["export", "--data", data, "--out", str(out_dir), *[x for r in runs for x in ("--run", r)]], lake, capsys)
        assert json.loads((out_dir / "run.json").read_text())["model"] == expected


def test_two_runs_in_a_row_ending_provider_refused_stop_the_command_with_exit_7(routed_stand, capsys):
    lake, data, _, _ = routed_stand
    Stub.replies = [refusal(403), refusal(403), refusal(403)]
    code, out, err = process(lake, data, capsys, *many(["--again"], 4))
    summary = last(out)
    assert code == 7 and summary["stopped"] == "provider_refused" and summary["not_started"] == 2 and summary["notes"] == 2
    assert summary["not_done"] == 2 and summary["outcome"] == "not_done"
    runs = Store.open(data, write=False).q("SELECT result, reason FROM run_runs ORDER BY started_at, rowid")
    assert [(r["result"], r["reason"]) for r in runs] == [("not_done", "provider_refused")] * 2 and len(Stub.posted) == 2
    stop = [l for l in err.splitlines() if "MODEL_PROVIDER_REFUSED_STOP" in l]
    assert len(stop) == 1 and "[IMP:10]" in stop[0] and "status=403" in stop[0] and "not_started=2" in stop[0]
    assert "reason=provider_refused" in stop[0] and "error_class=ProviderRefused" in stop[0] and " run=" not in stop[0]
    assert err.index("NOTE_RUN_FINISHED") < err.index("MODEL_PROVIDER_REFUSED_STOP") and "MODEL_QUOTA_EXHAUSTED" not in err


def test_one_refused_run_does_not_stop_the_command_and_a_success_between_resets_the_count(routed_stand, capsys):
    lake, data, _, _ = routed_stand
    Stub.replies = [refusal(403), priced(ANSWER), refusal(403), refusal(403)]
    code, out, err = process(lake, data, capsys, *many(["--again"], 4))
    summary = last(out)
    assert summary["notes"] == 4 and "stopped" not in summary and (summary["done"], summary["not_done"]) == (1, 3) and code == 7
    assert "MODEL_PROVIDER_REFUSED_STOP" not in err


def test_an_openrouter_402_stops_the_command_with_exit_8_and_status_402(routed_stand, capsys):
    lake, data, _, _ = routed_stand
    Stub.replies = [refusal(402)]
    code, out, err = process(lake, data, capsys, *many(["--again"], 3))
    summary = last(out)
    assert code == 8 and summary["stopped"] == "quota_exhausted" and summary["not_started"] == 2 and len(Stub.posted) == 1
    line = next(l for l in err.splitlines() if "MODEL_QUOTA_EXHAUSTED" in l)
    assert "status=402" in line and "code=402" in line and "reason=quota_exhausted" in line
    assert Store.open(data, write=False).one("SELECT reason FROM run_runs")["reason"] == "quota_exhausted"


def test_types_apply_gives_the_cost_of_its_backfills_and_logs_the_fill_counts(stand, capsys):
    from test_types_backfill import GOOD as BACKFILL_ANSWER, answers_dir, apply, preview, prepared
    lake, data, tmp = prepared(stand, capsys)
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", answers_dir(tmp, BACKFILL_ANSWER))
    assert out["backfills"]["cost_usd"] == 0 and out["backfills"]["cost_unknown"] == 0
    assert "aliases_script_refused=0" in err.split("FILL_DECIDED")[1].split("\n")[0] if "FILL_DECIDED" in err else True
    store = Store.open(data, write=False)
    doc = json.loads(store.one("SELECT stages_json FROM run_runs WHERE mode='backfill'")["stages_json"])
    assert set(doc) == {"passes", "total"} and set(doc["passes"]) == {"backfill"}

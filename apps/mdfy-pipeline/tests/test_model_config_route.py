"""The `route_question` job and a local reranker's `transcripts` rule (SPEC-106, Part 4, AC-16). Invented files and keys only."""

import json
from pathlib import Path

import pytest

from memory_os import model_config
from memory_os.model_config import ResolvedKey, answer_job, rerank_job, report, resolve_key, route_question_job
from test_model_config import HEAD, load, reasons, write

FLASH = "deepseek/deepseek-v4.1-flash"
OPENROUTER = ('[providers.openrouter]\nprotocol = ["chat-completions", "embeddings", "rerank"]\nlocality = "cloud"\n'
              'base_url = "https://openrouter.ai/api/v1"\nkey = {{ file = "{key}", var = "OPENROUTER_API_KEY" }}\n'
              'session_header = "x-invented-session"\nsettled_cost = "usage.invented.cost"\n')
ROUTER = f'[jobs.route_question]\nuse = ["openrouter:{FLASH}"]\n'
RULE = ('[[egress]]\nto = "openrouter"\nlayers = ["{layer}"]\nmaterial = ["text", "transcripts", "queries"]\n'
        f'models = ["{FLASH}"]\nsources = "all"\n')
LOCAL_ROUTER = ('[providers.local_router]\nprotocol = "chat-completions"\nlocality = "local"\nbase_url = "http://127.0.0.1:9011/v1"\n'
                '[jobs.route_question]\nuse = ["local_router:invented-model"]\n'
                '[jobs.route_question.request]\nchat_template_kwargs = { enable_thinking = false }\n')
LOCAL_RERANK = ('[providers.local_reranker]\nprotocol = "rerank"\nlocality = "local"\nbase_url = "http://127.0.0.1:9012/v1"\n'
                '[jobs.rerank]\nuse = ["local_reranker:invented-reranker"]\n')
TRANSCRIPTS_RULE = ('[[egress]]\nto = "local_reranker"\nlayers = ["synthetic"]\nmaterial = ["transcripts"]\nsources = "all"\n')
EXAMPLE = Path(__file__).resolve().parents[3] / "docs" / "models.example.toml"


@pytest.fixture
def key(tmp_path):
    path = tmp_path / "or.env"
    path.write_text("OPENROUTER_API_KEY=invented-or\n")
    path.chmod(0o600)
    return path


def cloud(key, *parts, layer="synthetic"):
    return HEAD.replace("synthetic", layer) + OPENROUTER.format(key=key) + "".join(parts)


def environ_for(tmp_path, text):
    return {"KOS_MODELS_CONFIG": write(tmp_path, text)}


def row_of(eff, name="route_question"):
    return next(row for row in report(eff)["jobs"] if row["job"] == name)


def test_a_cloud_router_with_its_rule_is_configured_and_reported_as_sending_only_the_question(tmp_path, key):
    eff = load(tmp_path, cloud(key, ROUTER, RULE.format(layer="synthetic")))
    assert eff.valid, reasons(eff)
    row = row_of(eff)
    assert (row["state"], row["provider"], row["model"], row["protocol"], row["locality"]) == (
        "configured", "openrouter", FLASH, "chat-completions", "cloud")
    assert row["material"] == ["queries"] and row["egress"] == "all" and len(row["rules"]) == 1
    assert "cap_answer" not in row
    words = model_config.render_words(eff, report(eff))
    assert any("route_question sends only the question to openrouter" in line for line in words)
    json.dumps(report(eff))


def test_a_cloud_router_without_a_rule_is_refused(tmp_path, key):
    eff = load(tmp_path, cloud(key, ROUTER))
    assert ("job_without_egress", "jobs.route_question.use", None) in reasons(eff)
    assert route_question_job(environ_for(tmp_path, cloud(key, ROUTER))) == {"refused": "job_without_egress"}


def test_a_rule_that_names_another_model_or_layer_or_lacks_queries_does_not_serve_the_router(tmp_path, key):
    for rule in (RULE.format(layer="synthetic").replace(FLASH, "other/model"),
                 RULE.format(layer="owner") + 'recorded = "a note"\n',
                 RULE.format(layer="synthetic").replace(', "queries"', "")):
        eff = load(tmp_path, cloud(key, ROUTER, rule))
        assert any(r[0] in ("job_without_egress", "search_rule_invalid", "egress_rule_invalid", "customer_layer_cloud")
                   for r in reasons(eff)), rule


def test_a_cloud_router_on_the_customer_layer_is_refused(tmp_path, key):
    text = cloud(key, ROUTER, RULE.format(layer="customer"), layer="customer")
    assert ("customer_layer_cloud", "providers.openrouter", None) in reasons(load(tmp_path, text))
    assert route_question_job(environ_for(tmp_path, text)) == {"refused": "customer_layer_cloud"}


def test_a_local_router_on_the_customer_layer_needs_no_rule_and_is_local(tmp_path):
    text = HEAD.replace("synthetic", "customer") + LOCAL_ROUTER
    eff = load(tmp_path, text)
    assert eff.valid, reasons(eff)
    row = row_of(eff)
    assert (row["locality"], row["egress"], row["material"]) == ("local", "local", ["queries"])
    assert report(eff)["nothing_leaves"] is True
    job = route_question_job(environ_for(tmp_path, text))
    assert job["locality"] == "local" and job["layer"] == "customer" and job["key_env"] is None


def test_the_answer_of_route_question_job_has_the_shape_of_answer_job_without_caps_and_a_key(tmp_path, key):
    environ = environ_for(tmp_path, cloud(key, ROUTER, RULE.format(layer="synthetic")))
    job = route_question_job(environ)
    assert job == {"job": "route_question", "provider": "openrouter", "protocol": "chat-completions",
                   "base_url": "https://openrouter.ai/api/v1", "model": FLASH, "request": None, "locality": "cloud",
                   "origin": "file", "layer": "synthetic", "key_env": None, "session_header": "x-invented-session",
                   "settled_cost": "usage.invented.cost", "drawn_allowance": None}
    assert "capPerAnswer" not in job and "transcripts" not in job and "invented-or" not in json.dumps(job)


def test_the_request_table_of_the_router_is_the_chat_set_and_nothing_else(tmp_path, key):
    good = cloud(key, ROUTER + '[jobs.route_question.request]\nreasoning_effort = "none"\n', RULE.format(layer="synthetic"))
    assert route_question_job(environ_for(tmp_path, good))["request"] == {"reasoning_effort": "none"}
    for body in ('model = "x"\n', 'dimensions = 8\n', 'unknown = 1\n'):
        text = cloud(key, ROUTER + f"[jobs.route_question.request]\n{body}", RULE.format(layer="synthetic"))
        assert "refused" in route_question_job(environ_for(tmp_path, text))
    caps = cloud(key, ROUTER + "spend_cap_per_answer = 0.02\n", RULE.format(layer="synthetic"))
    assert any(r[1] and "spend_cap_per_answer" in r[1] for r in reasons(load(tmp_path, caps))), "no caps of its own"


def test_an_unconfigured_job_and_an_unreadable_file_are_refused_without_an_exception(tmp_path, key):
    assert route_question_job({}) == {"refused": "model_not_configured"}
    assert route_question_job(environ_for(tmp_path, HEAD)) == {"refused": "model_not_configured"}
    assert set(route_question_job({"KOS_MODELS_CONFIG": str(tmp_path / "missing.toml")})) == {"refused"}


def test_the_router_may_use_a_provider_with_a_key_file_and_resolve_key_finds_it_by_its_job(tmp_path, key):
    environ = environ_for(tmp_path, cloud(key, ROUTER, RULE.format(layer="synthetic")))
    job = route_question_job(environ)
    resolved = resolve_key(job, environ)
    assert isinstance(resolved, ResolvedKey)
    assert resolve_key({**job, "model": "other"}, environ) == {"refused": "model_not_configured"}


def test_resolve_key_never_gives_the_router_the_answers_key_by_mistake(tmp_path, key):
    text = cloud(key, ROUTER, f'[jobs.answer]\nuse = ["openrouter:{FLASH}"]\n', RULE.format(layer="synthetic"))
    environ = environ_for(tmp_path, text)
    router, answer = route_question_job(environ), answer_job(environ)
    assert router["job"] == "route_question" and "job" not in answer
    assert isinstance(resolve_key(router, environ), ResolvedKey) and isinstance(resolve_key(answer, environ), ResolvedKey)
    assert "capPerAnswer" in answer


def test_a_router_on_a_key_by_variable_is_refused_like_the_answer(tmp_path):
    text = (HEAD + '[providers.openrouter]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
            'base_url = "https://openrouter.ai/api/v1"\nkey = { env = "INVENTED_KEY" }\n' + ROUTER + RULE.format(layer="synthetic"))
    assert ("key_reference_invalid", "providers.openrouter.key", None) in reasons(load(tmp_path, text))


def test_the_router_stays_independent_of_the_answers_caps(tmp_path, key):
    text = cloud(key, ROUTER, f'[jobs.answer]\nuse = ["openrouter:{FLASH}"]\nspend_cap_per_answer = 0.05\n',
                 RULE.format(layer="synthetic"))
    eff = load(tmp_path, text)
    assert eff.valid, reasons(eff)
    assert row_of(eff, "answer")["cap_answer"] == 0.05


# ---- the local declaration: the existing loopback rules stand, and the child books 0 for `local` -----------------------


def test_a_loopback_provider_declared_cloud_is_not_local_and_a_local_one_off_loopback_is_refused(tmp_path):
    proxy = (HEAD + '[providers.proxy]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "http://127.0.0.1:9002/v1"\n'
             + '[jobs.route_question]\nuse = ["proxy:m"]\n')
    assert ("proxy_without_forwards_to", "providers.proxy", None) in reasons(load(tmp_path, proxy))
    off = (HEAD + '[providers.far]\nprotocol = "chat-completions"\nlocality = "local"\nbase_url = "https://example.com/v1"\n'
           + '[jobs.route_question]\nuse = ["far:m"]\n')
    assert any(r[0] == "local_provider_not_loopback" for r in reasons(load(tmp_path, off)))
    assert route_question_job(environ_for(tmp_path, off)) == {"refused": "local_provider_not_loopback"}


# ---- the local reranker's transcripts rule -----------------------------------------------------------------------------


def test_a_local_rerank_with_a_transcripts_rule_is_configured_may_take_transcripts_and_nothing_leaves(tmp_path):
    text = HEAD + LOCAL_RERANK + TRANSCRIPTS_RULE
    eff = load(tmp_path, text)
    assert eff.valid, reasons(eff)
    assert report(eff)["nothing_leaves"] is True
    assert any("Nothing leaves this Mac" in line for line in model_config.render_words(eff, report(eff)))
    job = rerank_job(environ_for(tmp_path, text))
    assert job["protocol"] == "rerank" and job["locality"] == "local" and job["transcripts"] is True


def test_a_local_rerank_without_the_rule_loads_but_does_not_take_transcripts(tmp_path):
    text = HEAD + LOCAL_RERANK
    assert load(tmp_path, text).valid
    assert rerank_job(environ_for(tmp_path, text))["transcripts"] is False


def test_a_rule_for_another_layer_does_not_open_transcripts_to_a_local_rerank(tmp_path):
    other_layer = HEAD + LOCAL_RERANK + (TRANSCRIPTS_RULE.replace('"synthetic"', '"owner"')
                                         + 'models = ["invented-reranker"]\nrecorded = "a note"\n')
    assert rerank_job(environ_for(tmp_path, other_layer))["transcripts"] is False


def test_a_local_rerank_rule_naming_more_than_transcripts_is_refused(tmp_path):
    text = HEAD + LOCAL_RERANK + TRANSCRIPTS_RULE.replace('["transcripts"]', '["text", "transcripts"]')
    assert any(r[0] == "egress_rule_invalid" for r in reasons(load(tmp_path, text)))


def test_a_cloud_rerank_job_answers_transcripts_true(tmp_path, key):
    text = (cloud(key, '[jobs.rerank]\nuse = ["openrouter:qwen/qwen3-reranker-8b"]\n')
            + '[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text", "transcripts", "queries"]\n'
              'models = ["qwen/qwen3-reranker-8b"]\nsources = "all"\n')
    assert rerank_job(environ_for(tmp_path, text))["transcripts"] is True


def test_a_local_sentence_transformers_reranker_has_no_transcripts_field(tmp_path):
    text = HEAD + ('[providers.r]\nprotocol = "sentence-transformers"\nlocality = "local"\nweights = "/invented/r"\n'
                   '[jobs.rerank]\nuse = ["r"]\n')
    assert "transcripts" not in rerank_job(environ_for(tmp_path, text))


# ---- the example file and `config check --json` ------------------------------------------------------------------------


def test_the_example_file_loads_with_a_router_row(tmp_path, monkeypatch):
    path = tmp_path / "models.toml"
    path.write_text(EXAMPLE.read_text().replace("/Users/USER/secrets/models.env", str(tmp_path / "k.env")))
    path.chmod(0o600)
    (tmp_path / "k.env").write_text("OPENROUTER_API_KEY=invented\n")
    (tmp_path / "k.env").chmod(0o600)
    eff = model_config.load({"KOS_MODELS_CONFIG": str(path)}, keys="skip")
    assert not [e for e in eff.errors if e.reason in ("job_without_egress", "job_unknown")], reasons(eff)
    row = row_of(eff)
    assert row["state"] == "configured" and row["material"] == ["queries"]


def test_config_check_json_reports_the_router_row(tmp_path, key, capsys):
    from memory_os import cli

    path = write(tmp_path, cloud(key, ROUTER, RULE.format(layer="synthetic")))
    code = cli.main(["config", "check", "--config", path, "--json"]) if hasattr(cli, "main") else None
    if code is None:
        pytest.skip("no cli.main")
    data = json.loads(capsys.readouterr().out)
    row = next(r for r in data["jobs"] if r["job"] == "route_question")
    assert row["material"] == ["queries"] and row["provider"] == "openrouter" and row["locality"] == "cloud"

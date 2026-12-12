"""The `extract_graph` job of the models file (SPEC-069, "The `extract_graph` job"): the answer for the graph module,
its refusals, egress, the key by `env`, `file` and refusal, and the pipeline starting as before. Invented files and
keys only."""

import logging

import pytest

from memory_os import model_config
from memory_os.model_config import ResolvedKey, extract_graph_job, resolve_key
from test_model_config import HEAD, LOCAL, OPENAI, RULE, TEXT_JOB, load, reasons, write

GRAPH_JOB = '[jobs.extract_graph]\nuse = ["openai:gpt-6.1-terra"]\n'
TEXT_RULE = '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'


def environ_for(tmp_path, text, **more):
    return {"KOS_MODELS_CONFIG": write(tmp_path, text), **more}


def key_file(tmp_path, mode=0o600):
    path = tmp_path / "graph.env"
    path.write_text("GRAPH_KEY=invented-graph-key\n")
    path.chmod(mode)
    return path


def with_key(text, reference):
    return text.replace('key = { env = "STUB_KEY" }', f"key = {reference}")


# ---- the answer ---------------------------------------------------------------------------------------------------


def test_the_job_answers_with_its_provider_model_and_the_instance_layer(tmp_path):
    environ = environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + TEXT_RULE)
    assert extract_graph_job(environ) == {
        "provider": "openai", "protocol": "chat-completions", "base_url": "https://api.openai.com/v1",
        "model": "gpt-6.1-terra", "request": None, "locality": "cloud", "origin": "file", "layer": "synthetic",
        "key_env": "STUB_KEY", "session_header": None, "settled_cost": "usage.cost", "drawn_allowance": None}


def test_the_request_table_comes_with_the_job(tmp_path):
    text = HEAD + OPENAI + GRAPH_JOB + '[jobs.extract_graph.request]\nreasoning_effort = "low"\n' + TEXT_RULE
    assert extract_graph_job(environ_for(tmp_path, text))["request"] == {"reasoning_effort": "low"}


def test_the_owner_layer_is_answered_not_refused_here(tmp_path):
    # the graph module itself refuses a layer other than synthetic (`layer_not_allowed`); the job reports it
    text = (HEAD.replace("synthetic", "owner") + OPENAI + GRAPH_JOB + '[[egress]]\nto = "openai"\nlayers = ["owner"]\n'
            'material = ["text"]\nsources = "all"\nmodels = ["gpt-6.1-terra"]\nrecorded = "invented"\n')
    assert load(tmp_path, text).valid
    assert extract_graph_job(environ_for(tmp_path, text))["layer"] == "owner"


def test_a_local_provider_serves_the_job_without_egress_rules(tmp_path):
    text = HEAD + LOCAL + '[jobs.extract_graph]\nuse = ["mac_llm:local-model"]\n'
    answer = extract_graph_job(environ_for(tmp_path, text))
    assert answer["locality"] == "local" and answer["model"] == "local-model"


# ---- refusals -----------------------------------------------------------------------------------------------------


def test_no_file_and_no_job_are_model_not_configured(tmp_path):
    assert extract_graph_job({}) == {"refused": "model_not_configured"}
    assert extract_graph_job({"KOS_MODELS_CONFIG": str(tmp_path / "absent.toml")}) == {"refused": "model_not_configured"}
    assert extract_graph_job(environ_for(tmp_path, HEAD + OPENAI + TEXT_JOB + RULE)) == {"refused": "model_not_configured"}
    assert extract_graph_job({"MEMORY_OS_TEXT_MODEL": "m"}) == {"refused": "model_not_configured"}


def test_a_job_with_no_egress_rule_is_refused_at_load_and_by_the_answer(tmp_path):
    text = HEAD + OPENAI + GRAPH_JOB
    assert reasons(load(tmp_path, text)) == [("job_without_egress", "jobs.extract_graph.use", None)]
    assert extract_graph_job(environ_for(tmp_path, text)) == {"refused": "job_without_egress"}


def test_a_rule_for_pages_only_is_no_egress_for_text(tmp_path):
    rule = '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["pages"]\nsources = "all"\n'
    assert extract_graph_job(environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + rule)) == {"refused": "job_without_egress"}


def test_a_rule_for_search_never_widens_the_jobs_egress(tmp_path):
    rule = ('[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text", "transcripts", "queries"]\n'
            'sources = "all"\n')
    assert extract_graph_job(environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + rule)) == {"refused": "job_without_egress"}


def test_a_rule_for_another_layer_or_model_is_no_egress(tmp_path):
    other_layer = ('[[egress]]\nto = "openai"\nlayers = ["owner"]\nmaterial = ["text"]\nsources = "all"\n'
                   'models = ["gpt-6.1-terra"]\nrecorded = "invented"\n')
    assert extract_graph_job(environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + other_layer)) == {
        "refused": "job_without_egress"}
    other_model = TEXT_RULE + 'models = ["gpt-6-luna"]\n'
    assert extract_graph_job(environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + other_model)) == {
        "refused": "job_without_egress"}


def test_a_customer_instance_never_sends_to_a_cloud_model_for_this_job_either(tmp_path):
    text = (HEAD.replace("synthetic", "customer") + OPENAI + GRAPH_JOB +
            '[[egress]]\nto = "openai"\nlayers = ["customer"]\nmaterial = ["text"]\nsources = "all"\n')
    eff = load(tmp_path, text)
    assert ("customer_layer_cloud", "providers.openai", None) in reasons(eff)
    assert extract_graph_job(environ_for(tmp_path, text)) == {"refused": "customer_layer_cloud"}
    # the job alone, on a provider the file's own checks accepted, still meets the second check in the answer
    local = HEAD.replace("synthetic", "customer") + LOCAL + '[jobs.extract_graph]\nuse = ["mac_llm:local-model"]\n'
    assert extract_graph_job(environ_for(tmp_path, local))["layer"] == "customer"


def test_a_customer_cloud_proxy_on_loopback_is_refused_too(tmp_path):
    text = (HEAD.replace("synthetic", "customer") + OPENAI +
            '[providers.proxy]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "http://127.0.0.1:9002/v1"\n'
            'forwards_to = "openai"\n[jobs.extract_graph]\nuse = ["proxy:gpt-6.1-terra"]\n')
    assert extract_graph_job(environ_for(tmp_path, text))["refused"] == "customer_layer_cloud"


def test_the_job_on_an_embeddings_only_provider_is_a_protocol_mismatch(tmp_path):
    text = HEAD + ('[providers.emb]\nprotocol = "embeddings"\nlocality = "cloud"\nbase_url = "https://api.openai.com/v1"\n'
                   'key = { env = "STUB_KEY" }\n[jobs.extract_graph]\nuse = ["emb:m"]\n')
    assert extract_graph_job(environ_for(tmp_path, text)) == {"refused": "job_protocol_mismatch"}


def test_an_invalid_request_parameter_is_a_fault_of_the_file(tmp_path):
    text = HEAD + OPENAI + GRAPH_JOB + '[jobs.extract_graph.request]\nmodel = "x"\n' + TEXT_RULE
    assert extract_graph_job(environ_for(tmp_path, text)) == {"refused": "request_param_reserved"}


def test_the_answer_never_raises(tmp_path, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("invented")
    monkeypatch.setattr(model_config, "load", boom)
    assert extract_graph_job({}) == {"refused": "config_unreadable"}


# ---- the key ------------------------------------------------------------------------------------------------------


def test_the_key_by_env_is_the_one_variable_the_file_names(tmp_path):
    environ = environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + TEXT_RULE, STUB_KEY="invented-env-key")
    job = extract_graph_job(environ)
    key = resolve_key(job, environ)
    assert isinstance(key, ResolvedKey) and key.value() == "invented-env-key" and repr(key) == "<key>"
    assert resolve_key(job, {k: v for k, v in environ.items() if k != "STUB_KEY"}) == {"refused": "key_missing"}


def test_key_env_is_null_for_a_file_key_and_a_tampered_one_gets_no_key(tmp_path):
    path = key_file(tmp_path)
    text = with_key(HEAD + OPENAI + GRAPH_JOB + TEXT_RULE, f'{{ file = "{path}", var = "GRAPH_KEY" }}')
    environ = environ_for(tmp_path, text)
    job = extract_graph_job(environ)
    assert job["key_env"] is None
    environ2 = environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + TEXT_RULE, STUB_KEY="k")
    other = {**extract_graph_job(environ2), "key_env": "OTHER"}
    assert resolve_key(other, environ2) == {"refused": "model_not_configured"}


def test_the_key_by_file(tmp_path):
    path = key_file(tmp_path)
    text = with_key(HEAD + OPENAI + GRAPH_JOB + TEXT_RULE, f'{{ file = "{path}", var = "GRAPH_KEY" }}')
    environ = environ_for(tmp_path, text)
    assert resolve_key(extract_graph_job(environ), environ).value() == "invented-graph-key"
    path.chmod(0o644)
    assert resolve_key(extract_graph_job(environ), environ) == {"refused": "key_file_unsafe"}


def test_a_missing_variable_in_the_key_file_is_key_missing(tmp_path):
    path = key_file(tmp_path)
    text = with_key(HEAD + OPENAI + GRAPH_JOB + TEXT_RULE, f'{{ file = "{path}", var = "OTHER_KEY" }}')
    environ = environ_for(tmp_path, text)
    assert resolve_key(extract_graph_job(environ), environ) == {"refused": "key_missing"}


def test_a_local_provider_has_no_key(tmp_path):
    environ = environ_for(tmp_path, HEAD + LOCAL + '[jobs.extract_graph]\nuse = ["mac_llm:m"]\n')
    assert resolve_key(extract_graph_job(environ), environ) == {"refused": "key_not_referenced"}


def test_a_job_from_before_an_edit_gets_no_key(tmp_path):
    environ = environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + TEXT_RULE, STUB_KEY="k")
    job = extract_graph_job(environ)
    edited = HEAD + OPENAI + '[jobs.extract_graph]\nuse = ["openai:gpt-6-luna"]\n' + TEXT_RULE
    other = {**environ, "KOS_MODELS_CONFIG": write(tmp_path, edited, name="other.toml")}
    assert extract_graph_job(other)["model"] != job["model"]
    assert resolve_key(job, other) == {"refused": "model_not_configured"}
    assert resolve_key({"provider": "openai", "protocol": "chat-completions"}, environ) == {
        "refused": "model_not_configured"}


def test_a_key_of_an_unrelated_job_is_not_resolved_by_this_job(tmp_path):
    environ = environ_for(tmp_path, HEAD + OPENAI + TEXT_JOB + RULE, STUB_KEY="k")
    assert resolve_key({"provider": "openai", "protocol": "chat-completions", "base_url": "https://api.openai.com/v1",
                        "model": "gpt-6.1-terra", "request": None, "locality": "cloud", "layer": "synthetic",
                        "key_env": "STUB_KEY"},
                       environ) == {"refused": "model_not_configured"}


# ---- the pipeline is unchanged by the job --------------------------------------------------------------------------


def test_the_pipeline_neither_runs_the_job_nor_resolves_its_key(tmp_path):
    without = HEAD + OPENAI + TEXT_JOB + RULE
    with_job = without + GRAPH_JOB
    # a provider used only by the graph job: its key is not the pipeline's to resolve
    only_graph = HEAD + OPENAI + GRAPH_JOB + TEXT_RULE
    for text, keyed in ((without, True), (with_job, True), (only_graph, False)):
        eff = model_config.load({"KOS_MODELS_CONFIG": write(tmp_path, text), **({"STUB_KEY": "k"} if keyed else {})},
                                 keys="resolve")
        assert eff.valid, reasons(eff)
    only = model_config.load({"KOS_MODELS_CONFIG": write(tmp_path, only_graph)}, keys="resolve")
    assert only.used_providers(pipeline_only=True) == {} and "openai" in only.used_providers()
    assert model_config.env_names(only) == []
    both = model_config.load({"KOS_MODELS_CONFIG": write(tmp_path, with_job), "STUB_KEY": "k"}, keys="resolve")
    plain = model_config.load({"KOS_MODELS_CONFIG": write(tmp_path, without), "STUB_KEY": "k"}, keys="resolve")
    assert model_config.env_names(both) == model_config.env_names(plain) == ["STUB_KEY"]
    assert both.keys == plain.keys


def test_the_start_log_differs_only_by_the_jobs_own_line(tmp_path, caplog):
    def lines(text):
        caplog.clear()
        eff = model_config.load({"KOS_MODELS_CONFIG": write(tmp_path, text), "STUB_KEY": "k"}, keys="resolve")
        with caplog.at_level(logging.INFO, logger="memory_os.model_config"):
            model_config.log_jobs(eff, "op")
        return [r.getMessage() for r in caplog.records]
    base = lines(HEAD + OPENAI + TEXT_JOB + RULE)
    extra = lines(HEAD + OPENAI + TEXT_JOB + RULE + GRAPH_JOB)
    assert [line for line in extra if line not in base] == [
        line for line in extra if "job=extract_graph " in line and "MODEL_JOB_CONFIGURED" in line]
    assert [line for line in base if line not in extra] == [
        line for line in base if "job=extract_graph " in line and "MODEL_JOB_NOT_CONFIGURED" in line]


def test_the_no_file_mode_reports_nothing_about_the_job(tmp_path, caplog):
    eff = model_config.load({"MEMORY_OS_TEXT_MODEL": "m", "MEMORY_OS_TEXT_ENDPOINT": "https://api.openai.com/v1"},
                            keys="skip")
    with caplog.at_level(logging.INFO, logger="memory_os.model_config"):
        model_config.log_jobs(eff, "op")
    assert "extract_graph" not in caplog.text


def test_config_check_lists_the_job_like_any_other(tmp_path):
    eff = load(tmp_path, HEAD + OPENAI + TEXT_JOB + RULE + GRAPH_JOB + TEXT_RULE, keys="defer")
    rows = {row["job"]: row for row in model_config.report(eff, defer_env_keys=True)["jobs"]}
    assert rows["extract_graph"]["state"] == "configured" and rows["extract_graph"]["protocol"] == "chat-completions"
    assert rows["extract_graph"]["provider"] == "openai" and rows["extract_graph"]["egress"] == "all"
    absent = {row["job"]: row for row in model_config.report(load(tmp_path, HEAD), defer_env_keys=True)["jobs"]}
    assert absent["extract_graph"]["state"] == "not_configured"


def test_the_job_may_not_borrow_another_jobs_provider_settings(tmp_path):
    text = HEAD + OPENAI + TEXT_JOB + RULE + '[jobs.extract_graph]\nsame_as = "harness_generate"\n'
    assert reasons(load(tmp_path, text)) == [("same_as_invalid", "jobs.extract_graph", None)]

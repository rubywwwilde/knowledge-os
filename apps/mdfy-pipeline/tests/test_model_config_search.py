"""The two amendments of SPEC-064: the `rerank` job, and search on the synthetic layer's cloud provider (embeddings and
rerank protocols, `queries`, `resolve_key`). Invented files and keys only."""

import json

import pytest

from memory_os import cli, model_config
from memory_os.model_config import ResolvedKey, embed_job, rerank_job, resolve_key
from test_model_config import DIGEST, EMBEDDER, HEAD, OPENAI, RULE, TEXT_JOB, load, reasons, write

ST_EMBED = EMBEDDER + '[jobs.embed]\nuse = ["embedder_local"]\n'
RERANKER = '[providers.reranker_local]\nprotocol = "sentence-transformers"\nlocality = "local"\nweights = "/Users/USER/r"\n'


def cloud_search(tmp_path, *, layer="synthetic", key=None, rule=None, request="", rerank_request=""):
    secret = tmp_path / "or.env"
    secret.write_text("OPENROUTER_API_KEY=invented-or\n")
    secret.chmod(0o600)
    key = key or f'{{ file = "{secret}", var = "OPENROUTER_API_KEY" }}'
    rule = rule or ('[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text", "transcripts", "queries"]\n'
                    'sources = "all"\n')
    return (HEAD.replace("synthetic", layer) +
            '[providers.openrouter]\nprotocol = ["chat-completions", "embeddings", "rerank"]\nlocality = "cloud"\n'
            f'base_url = "https://openrouter.ai/api/v1"\nkey = {key}\n'
            '[jobs.embed]\nuse = ["openrouter:qwen/qwen3-embedding-8b"]\n[jobs.embed.request]\ndimensions = 1024\n' + request +
            '[jobs.rerank]\nuse = ["openrouter:qwen/qwen3-reranker-8b"]\n' + rerank_request + rule)


def environ_for(tmp_path, text, **more):
    return {"KOS_MODELS_CONFIG": write(tmp_path, text), **more}


# ---- the local rerank job ----------------------------------------------------------------------------------------


def test_a_local_rerank_job_and_its_override(tmp_path):
    text = HEAD + EMBEDDER + RERANKER + '[jobs.embed]\nuse = ["embedder_local"]\n[jobs.rerank]\nuse = ["reranker_local"]\n'
    environ = environ_for(tmp_path, text)
    assert rerank_job(environ) == {"provider": "reranker_local", "protocol": "sentence-transformers",
                                   "weights": "/Users/USER/r", "origin": "file", "locality": "local"}
    assert rerank_job({**environ, "SEARCH_RERANKER_MODEL": "/x"})["origin"] == "env"
    assert embed_job(environ)["provider"] == "embedder_local"
    assert rerank_job({}) == {"refused": "model_not_configured"}
    assert rerank_job({"SEARCH_RERANKER_MODEL": "/x"})["provider"] == "env_rerank"
    assert rerank_job(environ_for(tmp_path, HEAD + EMBEDDER)) == {"refused": "model_not_configured"}


def test_a_rerank_job_on_a_cloud_declared_runtime_is_refused(tmp_path):
    text = HEAD + RERANKER.replace('"local"', '"cloud"') + '[jobs.rerank]\nuse = ["reranker_local"]\n'
    assert reasons(load(tmp_path, text)) == [("job_must_be_local", "jobs.rerank.use[0]", None)]
    assert rerank_job(environ_for(tmp_path, text)) == {"refused": "job_must_be_local"}


# ---- search on the synthetic layer's cloud provider ---------------------------------------------------------------


def test_a_provider_may_declare_several_http_protocols_and_search_gets_the_http_shape(tmp_path):
    environ = environ_for(tmp_path, cloud_search(tmp_path))
    assert load(tmp_path, cloud_search(tmp_path)).valid
    assert embed_job(environ) == {"provider": "openrouter", "protocol": "embeddings",
                                  "base_url": "https://openrouter.ai/api/v1", "model": "qwen/qwen3-embedding-8b",
                                  "request": {"dimensions": 1024}, "locality": "cloud", "origin": "file"}
    assert rerank_job(environ)["request"] is None and rerank_job(environ)["protocol"] == "rerank"


def test_resolve_key_gives_a_key_that_prints_as_a_placeholder(tmp_path):
    environ = environ_for(tmp_path, cloud_search(tmp_path))
    for call in (embed_job, rerank_job):
        key = resolve_key(call(environ), environ)
        assert isinstance(key, ResolvedKey) and key.value() == "invented-or"
        assert repr(key) == "<key>" and str(key) == "<key>" and f"{key}" == "<key>"
        with pytest.raises(AttributeError):
            key.extra = 1
        with pytest.raises(TypeError):
            __import__("pickle").dumps(key)


def test_resolve_key_refusals(tmp_path):
    environ = environ_for(tmp_path, cloud_search(tmp_path))
    job = embed_job(environ)
    local = {"KOS_MODELS_CONFIG": write(tmp_path, HEAD + ST_EMBED, name="local.toml")}
    assert resolve_key(embed_job(local), local) == {"refused": "key_not_referenced"}
    assert resolve_key({**job, "model": "other"}, environ) == {"refused": "model_not_configured"}
    secret = tmp_path / "or.env"
    secret.chmod(0o644)
    assert resolve_key(job, environ) == {"refused": "key_file_unsafe"}
    secret.chmod(0o600)
    secret.write_text("OTHER=1\n")
    assert resolve_key(job, environ) == {"refused": "key_missing"}
    broken = {"KOS_MODELS_CONFIG": write(tmp_path, "version = \n", name="broken.toml")}
    assert resolve_key(job, broken) == {"refused": "config_unparsable"}


def test_resolve_key_through_the_keychain_is_stubbed(tmp_path, monkeypatch):
    monkeypatch.setattr(model_config, "_security", lambda arguments: (0, b"invented-kc\n"))
    text = cloud_search(tmp_path, key='{ keychain = { service = "SVC", account = "ACC" } }')
    environ = environ_for(tmp_path, text)
    assert resolve_key(embed_job(environ), environ).value() == "invented-kc"


def test_an_env_key_for_a_search_provider_is_refused(tmp_path):
    text = cloud_search(tmp_path, key='{ env = "OPENROUTER_API_KEY" }')
    assert reasons(load(tmp_path, text)) == [("key_reference_invalid", "providers.openrouter.key", None)]
    assert embed_job(environ_for(tmp_path, text)) == {"refused": "key_reference_invalid"}


def test_an_https_provider_a_job_uses_needs_a_key(tmp_path):
    text = cloud_search(tmp_path, key="{ file = \"/Users/USER/k\", var = \"K\" }").replace(
        'key = { file = "/Users/USER/k", var = "K" }\n', "")
    assert ("field_missing", "providers.openrouter.key", None) in reasons(load(tmp_path, text))


OWNER_SEARCH_RULE = ('[[egress]]\nto = "openrouter"\nlayers = ["owner"]\nmaterial = ["text", "transcripts", "queries"]\n'
                     'models = ["qwen/qwen3-embedding-8b", "qwen/qwen3-reranker-8b"]\nsources = "all"\n'
                     'recorded = "an invented consent, 2026-12-02"\n')
SYNTHETIC_SEARCH_RULE = ('[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\n'
                         'material = ["text", "transcripts", "queries"]\nsources = "all"\n')


# ---- the owner's layer: refused unless the file declares his consent (third amendment of 2026-12-02) ---------------


def test_the_owner_layer_without_a_search_rule_is_refused(tmp_path):
    text = cloud_search(tmp_path, layer="owner", rule="")
    errors = reasons(load(tmp_path, text))
    assert ("job_layer_not_allowed", "jobs.embed.use[0]", None) in errors
    assert ("job_layer_not_allowed", "jobs.rerank.use[0]", None) in errors
    assert embed_job(environ_for(tmp_path, text)) == {"refused": "job_layer_not_allowed"}
    assert rerank_job(environ_for(tmp_path, text)) == {"refused": "job_layer_not_allowed"}


def test_the_owner_layer_with_a_synthetic_only_search_rule_is_refused(tmp_path):
    text = cloud_search(tmp_path, layer="owner", rule=SYNTHETIC_SEARCH_RULE)
    assert [("job_layer_not_allowed", "jobs.embed.use[0]", None),
            ("job_layer_not_allowed", "jobs.rerank.use[0]", None)] == reasons(load(tmp_path, text))
    assert embed_job(environ_for(tmp_path, text)) == {"refused": "job_layer_not_allowed"}


def test_the_owner_layer_with_a_rule_that_lists_neither_model_is_refused(tmp_path):
    rule = OWNER_SEARCH_RULE.replace('"qwen/qwen3-embedding-8b", "qwen/qwen3-reranker-8b"', '"qwen/another-model"')
    text = cloud_search(tmp_path, layer="owner", rule=rule)
    assert [("job_layer_not_allowed", "jobs.embed.use[0]", None),
            ("job_layer_not_allowed", "jobs.rerank.use[0]", None)] == reasons(load(tmp_path, text))


def test_the_owner_layer_with_a_rule_to_another_provider_is_refused(tmp_path):
    other = ('[providers.other]\nprotocol = ["embeddings", "rerank"]\nlocality = "cloud"\n'
             'base_url = "https://other.invalid/v1"\n')
    text = cloud_search(tmp_path, layer="owner", rule=other + OWNER_SEARCH_RULE.replace('to = "openrouter"', 'to = "other"'))
    errors = [e[0] for e in reasons(load(tmp_path, text))]
    assert errors.count("job_layer_not_allowed") == 2


def test_the_owner_layer_with_his_declared_consent_gets_both_jobs_and_their_key(tmp_path):
    text = cloud_search(tmp_path, layer="owner", rule=OWNER_SEARCH_RULE)
    eff = load(tmp_path, text)
    assert eff.valid and reasons(eff) == []
    environ = environ_for(tmp_path, text)
    embed, rerank = embed_job(environ), rerank_job(environ)
    assert embed["locality"] == "cloud" and embed["model"] == "qwen/qwen3-embedding-8b" and embed["origin"] == "file"
    assert rerank["locality"] == "cloud" and rerank["model"] == "qwen/qwen3-reranker-8b"
    assert resolve_key(embed, environ).value() == "invented-or"
    assert resolve_key(rerank, environ).value() == "invented-or"


def test_the_owner_consent_is_judged_per_job(tmp_path):
    rule = OWNER_SEARCH_RULE.replace(', "qwen/qwen3-reranker-8b"', "")
    text = cloud_search(tmp_path, layer="owner", rule=rule)
    assert reasons(load(tmp_path, text)) == [("job_layer_not_allowed", "jobs.rerank.use[0]", None)]
    environ = environ_for(tmp_path, text)
    # the whole file must be valid for either call (SPEC-064's search call), so both report the one reason
    assert embed_job(environ) == {"refused": "job_layer_not_allowed"}
    assert rerank_job(environ) == {"refused": "job_layer_not_allowed"}
    alone = text.replace('[jobs.rerank]\nuse = ["openrouter:qwen/qwen3-reranker-8b"]\n', "")
    assert load(tmp_path, alone).valid
    assert embed_job(environ_for(tmp_path, alone))["model"] == "qwen/qwen3-embedding-8b"
    assert rerank_job(environ_for(tmp_path, alone)) == {"refused": "model_not_configured"}


def test_the_owner_search_rule_widens_no_chat_job(tmp_path):
    text = cloud_search(tmp_path, layer="owner", rule=OWNER_SEARCH_RULE) + '[jobs.harness_generate]\nuse = ["openrouter:some/chat-model"]\n'
    assert reasons(load(tmp_path, text)) == [("job_without_egress", "jobs.harness_generate.use", None)]
    # with a text rule for the chat job, the transcript still has no consent: a transcript needs a rule naming `transcripts`
    text_rule = ('[[egress]]\nto = "openrouter"\nlayers = ["owner"]\nmaterial = ["text"]\nmodels = ["some/chat-model"]\n'
                 'sources = "all"\nrecorded = "an invented consent"\n')
    eff = load(tmp_path, text + text_rule)
    assert eff.valid
    policy = model_config.Policy(eff)
    assert policy.decide("openrouter", "text", "some/chat-model", DIGEST).allowed
    assert not policy.decide("openrouter", "transcripts", "some/chat-model", DIGEST).allowed
    assert not policy.transcript_consent("openrouter", "some/chat-model", DIGEST)
    assert not policy.transcript_consent("openrouter", "qwen/qwen3-embedding-8b", DIGEST)
    assert not policy.decide("openrouter", "text", "qwen/qwen3-embedding-8b", DIGEST).allowed


def test_the_owner_search_rule_shows_its_consent_in_config_check(tmp_path):
    text = cloud_search(tmp_path, layer="owner", rule=OWNER_SEARCH_RULE)
    leaves = model_config.report(load(tmp_path, text))["leaves"]
    assert [entry["recorded"] for entry in leaves if entry["to"] == "openrouter"] == ["an invented consent, 2026-12-02"]


def test_the_customer_layer_still_refuses_cloud_search(tmp_path):
    customer = cloud_search(tmp_path, layer="customer")
    assert "customer_layer_cloud" in [e.reason for e in load(tmp_path, customer).errors]
    with_consent = cloud_search(tmp_path, layer="customer", rule=OWNER_SEARCH_RULE.replace('"owner"', '"customer"'))
    assert "customer_layer_cloud" in [e.reason for e in load(tmp_path, with_consent).errors]
    assert embed_job(environ_for(tmp_path, with_consent)) == {"refused": "customer_layer_cloud"}


def test_a_local_http_provider_may_serve_search_on_any_layer(tmp_path):
    text = (HEAD.replace("synthetic", "customer") +
            '[providers.mac_search]\nprotocol = ["embeddings", "rerank"]\nlocality = "local"\n'
            'base_url = "http://127.0.0.1:9100/v1"\n[jobs.embed]\nuse = ["mac_search:m-embed"]\n'
            '[jobs.rerank]\nuse = ["mac_search:m-rerank"]\n')
    answer = embed_job(environ_for(tmp_path, text))
    assert answer["locality"] == "local" and answer["protocol"] == "embeddings" and answer["model"] == "m-embed"
    assert resolve_key(answer, environ_for(tmp_path, text)) == {"refused": "key_not_referenced"}


@pytest.mark.parametrize(("material", "sources", "path"), [
    ('["queries"]', '"all"', "egress[0].material"),
    ('["text", "queries"]', '"all"', "egress[0].material"),
    ('["transcripts", "queries"]', '"all"', "egress[0].material"),
    ('["text", "transcripts", "queries"]', '"listed"', "egress[0].sources"),
])
def test_a_search_rule_names_every_material_and_every_source(tmp_path, material, sources, path):
    listed = f'listed = [{{ sha256 = "{DIGEST}" }}]\n' if sources == '"listed"' else ""
    rule = f'[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = {material}\nsources = {sources}\n{listed}'
    text = cloud_search(tmp_path, rule=rule)
    assert ("search_rule_invalid", path, None) in reasons(load(tmp_path, text))
    assert embed_job(environ_for(tmp_path, text))["refused"] in ("search_rule_invalid", "job_without_egress")


def test_the_first_reason_for_a_listed_search_rule_is_search_rule_invalid(tmp_path):
    rule = ('[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text", "transcripts", "queries"]\n'
            f'sources = "listed"\nlisted = [{{ sha256 = "{DIGEST}" }}]\n')
    assert embed_job(environ_for(tmp_path, cloud_search(tmp_path, rule=rule))) == {"refused": "search_rule_invalid"}


def test_a_search_job_needs_a_rule_that_can_match_it(tmp_path):
    rule = ('[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n')
    assert [r for r, _, _ in reasons(load(tmp_path, cloud_search(tmp_path, rule=rule)))] == [
        "job_without_egress", "job_without_egress"]


def test_search_variables_beside_an_http_job_are_a_mismatch(tmp_path):
    text = cloud_search(tmp_path)
    for variable in ("SEARCH_EMBEDDING_MODEL", "SEARCH_RERANKER_MODEL"):
        environ = environ_for(tmp_path, text, **{variable: "/x"})
        assert reasons(load(tmp_path, text, {variable: "/x"})) == [("override_provider_mismatch", None, variable)]
        assert embed_job(environ) == {"refused": "override_provider_mismatch"}
        assert rerank_job(environ) == {"refused": "override_provider_mismatch"}


def test_request_parameters_follow_the_protocol_of_the_job(tmp_path):
    def with_request(job, body):
        return cloud_search(tmp_path, request=body if job == "embed" else "", rerank_request=body if job == "rerank" else "")

    assert reasons(load(tmp_path, with_request("rerank", "[jobs.rerank.request]\ntop_n = 5\n"))) == [
        ("request_param_reserved", "jobs.rerank.request.top_n", None)]
    for body, expected in (
            ("[jobs.rerank.request]\ndimensions = 8\n", [("field_not_for_protocol", "jobs.rerank.request.dimensions", None)]),
            ("[jobs.rerank.request]\nreasoning = { enabled = false }\n",
             [("field_not_for_protocol", "jobs.rerank.request.reasoning", None)]),
            ("[jobs.rerank.request]\ntemperature = 0\n", [("field_not_for_protocol", "jobs.rerank.request.temperature", None)]),
            ("[jobs.rerank.request]\nprovider = { order = [\"x\"] }\n", [])):
        assert reasons(load(tmp_path, with_request("rerank", body))) == expected
    text = cloud_search(tmp_path).replace("dimensions = 1024", "dimensions = 0")
    assert reasons(load(tmp_path, text)) == [("request_param_invalid", "jobs.embed.request.dimensions", None)]
    text = cloud_search(tmp_path).replace("dimensions = 1024", "dimensions = 1024\ninput = [\"x\"]")
    assert reasons(load(tmp_path, text)) == [("request_param_reserved", "jobs.embed.request.input", None)]
    local = HEAD + ST_EMBED + "[jobs.embed.request]\ndimensions = 8\n"
    assert reasons(load(tmp_path, local)) == [("field_not_for_protocol", "jobs.embed.request", None)]


@pytest.mark.parametrize("protocol", ['[]', '["chat-completions", "chat-completions"]', '["whisper-cpp"]',
                                      '["chat-completions", "sentence-transformers"]', '"grpc"'])
def test_a_protocol_list_is_one_to_three_distinct_http_protocols(tmp_path, protocol):
    text = HEAD + f'[providers.p]\nprotocol = {protocol}\nlocality = "cloud"\nbase_url = "https://x.invalid/v1"\n'
    assert ("protocol_unsupported", "providers.p.protocol", None) in reasons(load(tmp_path, text))


def test_a_job_needs_a_provider_that_speaks_its_protocol(tmp_path):
    text = (HEAD + OPENAI + RULE + '[jobs.embed]\nuse = ["openai:text-embedding"]\n')
    assert reasons(load(tmp_path, text)) == [("job_protocol_mismatch", "jobs.embed.use[0]", None)]


# ---- the check, the leaves and the key state of search ---------------------------------------------------------


def test_the_check_shows_search_jobs_and_what_leaves(tmp_path, capsys, monkeypatch):
    path = write(tmp_path, cloud_search(tmp_path))
    assert cli.main(["config", "check", "--config", path, "--json"]) == 0
    answer = json.loads(capsys.readouterr().out)
    rows = {row["job"]: row for row in answer["jobs"]}
    assert (rows["embed"]["protocol"], rows["embed"]["key"], rows["embed"]["key_source"]) == ("embeddings", "found", "file")
    assert rows["embed"]["request"] == {"dimensions": 1024} and rows["rerank"]["protocol"] == "rerank"
    assert answer["leaves"][0]["material"] == ["text", "transcripts", "queries"] and answer["nothing_leaves"] is False
    assert answer["models"] == ["qwen/qwen3-embedding-8b", "qwen/qwen3-reranker-8b"] and answer["env_names"] == []
    assert answer["models_configured"] is False
    assert cli.main(["config", "check", "--config", path]) == 0
    words = capsys.readouterr().out
    assert "protocol embeddings" in words and "queries" in words and "invented-or" not in words
    assert "openrouter.ai" not in words and str(tmp_path) not in words


def test_a_missing_search_key_is_shown_and_is_not_a_reason(tmp_path, capsys):
    text = cloud_search(tmp_path)
    (tmp_path / "or.env").write_text("OTHER=1\n")
    path = write(tmp_path, text)
    assert cli.main(["config", "check", "--config", path, "--json"]) == 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["valid"] is True and {r["job"]: r["key"] for r in answer["jobs"]}["embed"] == "missing"
    assert load(tmp_path, text, keys="resolve").valid   # serve does not look a search key up


def test_an_explicit_config_path_that_names_nothing_is_invalid_not_the_no_file_mode(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("KOS_MODELS_CONFIG", raising=False)
    missing = str(tmp_path / "typo.toml")
    assert cli.main(["config", "check", "--config", missing]) == 2
    words = capsys.readouterr().out
    assert "Nothing leaves" not in words and "config_file_missing" in words
    assert cli.main(["config", "check", "--config", missing, "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["errors"][0]["reason"] == "config_file_missing"
    # The variable keeps the no-file reading: the server always passes `<DATA_DIR>/models.toml`.
    assert model_config.load({"KOS_MODELS_CONFIG": missing}).valid


def test_the_embed_and_rerank_calls_never_raise(tmp_path):
    for hostile in (None, 7, {"KOS_MODELS_CONFIG": "\x00"}, {"KOS_MODELS_CONFIG": str(tmp_path)}):
        assert set(embed_job(hostile)) == {"refused"} and set(rerank_job(hostile)) == {"refused"}
        assert set(resolve_key({}, hostile)) == {"refused"}


def test_a_blank_consent_text_opens_nothing(tmp_path):
    # finding F1 of the DEC-336 acceptance: `recorded` must say where the consent is written
    for blank in ('""', '"   "'):
        rule = OWNER_SEARCH_RULE.replace('"an invented consent, 2026-12-02"', blank)
        text = cloud_search(tmp_path, layer="owner", rule=rule)
        assert ("field_missing", "egress[0].recorded", None) in reasons(load(tmp_path, text))
        assert embed_job(environ_for(tmp_path, text)) == {"refused": "field_missing"}
    chat = HEAD.replace("synthetic", "owner") + OPENAI + TEXT_JOB + (
        '[[egress]]\nto = "openai"\nlayers = ["owner"]\nmaterial = ["text"]\nmodels = ["gpt-6.1-terra"]\n'
        'sources = "all"\nrecorded = " "\n')
    assert ("field_missing", "egress[0].recorded", None) in reasons(load(tmp_path, chat))

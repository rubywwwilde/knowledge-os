"""The answers of the models module as the child reads them (SPEC-063, "Jobs"; SPEC-067). Invented values only."""

from __future__ import annotations

import json

from kos_search.jobs import parse_job as parse_answer


def parse_job(text, protocol):
    """The tests write an answer as JSON text; the child gets it as the object it is."""
    try:
        text = json.loads(text) if isinstance(text, str) else text
    except ValueError:
        pass
    return parse_answer(text, protocol)


CLOUD = {"provider": "openrouter", "protocol": "embeddings", "base_url": "https://openrouter.ai/api/v1",
         "model": "qwen/qwen3-embedding-8b", "request": {}, "locality": "cloud", "origin": "env"}


def test_a_job_description_in_the_shape_is_configured_and_each_defect_is_malformed():
    kind, job = parse_job(json.dumps(CLOUD), "embeddings")
    assert kind == "configured" and job.host == "openrouter.ai" and job.dimensions is None and job.locality == "cloud"
    ok = dict(CLOUD, request={"dimensions": 1024, "provider": {"order": ["x"]}}, extra="ignored")
    assert parse_job(json.dumps(ok), "embeddings")[1].dimensions == 1024
    assert parse_job(json.dumps({"refused": "layer_not_synthetic"}), "embeddings") == ("refused", "layer_not_synthetic")
    assert parse_job(None, "embeddings") == ("not_configured", None) and parse_job("", "rerank")[0] == "malformed_job"
    bad = ["not json", "[]", json.dumps({"provider": "openrouter"}), json.dumps({"refused": 3}),
           json.dumps(dict(CLOUD, request={"top_n": 3})), json.dumps(dict(CLOUD, request={"dimensions": 0})),
           json.dumps(dict(CLOUD, request={"dimensions": 9000})), json.dumps(dict(CLOUD, request={"dimensions": True})),
           json.dumps(dict(CLOUD, request={"provider": "x"})), json.dumps(dict(CLOUD, protocol="rerank")),
           json.dumps(dict(CLOUD, base_url="http://openrouter.ai/api")), json.dumps(dict(CLOUD, base_url="https://u:p@host/x")),
           json.dumps(dict(CLOUD, base_url="https://host/x?a=1")), json.dumps(dict(CLOUD, base_url="https://host/x#f")),
           json.dumps(dict(CLOUD, base_url="http://127.0.0.1/x")), json.dumps(dict(CLOUD, base_url=None)),
           json.dumps({k: v for k, v in CLOUD.items() if k != "origin"}), json.dumps(dict(CLOUD, model="")),
           json.dumps(dict(CLOUD, locality="elsewhere")), json.dumps(dict(CLOUD, request=[])),
           json.dumps(dict(CLOUD, request={"dimensions": 8}, protocol="rerank")), json.dumps({"refused": "Bad-Code"}),
           json.dumps({"refused": "x" * 65}), json.dumps({"refused": ""})]
    for text in bad:
        assert parse_job(text, "embeddings")[0] == "malformed_job", text


def test_a_stub_base_url_on_loopback_with_a_port_is_accepted():
    stub = dict(CLOUD, base_url="http://127.0.0.1:8123/")
    kind, job = parse_job(json.dumps(stub), "embeddings")
    assert kind == "configured" and job.base_url == "http://127.0.0.1:8123"


LOCAL = {"provider": "mac_embed", "protocol": "sentence-transformers", "weights": "/invented/weights", "locality": "local",
         "origin": "file"}


def test_the_three_forms_a_null_request_is_empty_and_the_local_form_carries_its_weights():
    kind, job = parse_job(json.dumps(dict(CLOUD, request=None)), "embeddings")
    assert kind == "configured" and job.dimensions is None and job.routing is None
    kind, job = parse_job(json.dumps({k: v for k, v in CLOUD.items() if k != "request"}), "embeddings")
    assert kind == "malformed_job"                                   # the key itself is required; only its value may be null
    kind, job = parse_job(json.dumps(LOCAL), "embeddings")
    assert kind == "configured" and job.locality == "local" and job.weights == "/invented/weights" and job.provider == "mac_embed"
    assert parse_job(json.dumps(dict(LOCAL, weights="")), "embeddings")[0] == "malformed_job"
    assert parse_job(json.dumps(dict(LOCAL, locality="cloud")), "embeddings")[0] == "malformed_job"
    assert parse_job(json.dumps({k: v for k, v in LOCAL.items() if k != "origin"}), "embeddings")[0] == "malformed_job"
    # a relative weights path is a valid description: the load fails it as model_unreadable
    assert parse_job(json.dumps(dict(LOCAL, weights="relative/dir")), "embeddings")[0] == "configured"


def test_valid_descriptions_this_slice_does_not_run_are_job_not_run():
    assert parse_job(json.dumps(LOCAL), "rerank") == ("job_not_run", "local")                     # a local reranker
    assert parse_job(json.dumps(dict(CLOUD, locality="local", base_url="http://127.0.0.1:9100/v1")), "embeddings") == (
        "job_not_run", "http")
    rerank_http = dict(CLOUD, protocol="rerank", model="m", locality="local", base_url="http://127.0.0.1:9100/v1")
    assert parse_job(json.dumps(rerank_http), "rerank") == ("not_run", "transcripts_not_allowed")      # SPEC-106: the rule names `transcripts`
    kind, local = parse_job(json.dumps(dict(rerank_http, transcripts=True)), "rerank")
    assert kind == "configured" and local.locality == "local" and local.base_url == "http://127.0.0.1:9100/v1"
    assert parse_job(json.dumps(dict(rerank_http, transcripts=True, base_url="https://example.com/v1")), "rerank")[0] == "malformed_job"
    assert parse_job(json.dumps(dict(CLOUD, protocol="embeddings")), "rerank")[0] == "malformed_job"      # protocol of the other job


def test_every_refusal_is_a_refusal_with_its_code():
    for code in ("model_not_configured", "job_layer_not_allowed", "override_provider_mismatch", "config_unreadable"):
        assert parse_job(json.dumps({"refused": code}), "rerank") == ("refused", code)


def test_the_states_a_description_gives_a_job_before_any_call():
    from kos_search.cli import start_state

    assert start_state("not_configured", None) == ("not_configured", None)
    assert start_state("refused", "model_not_configured") == ("not_configured", "model_not_configured")
    assert start_state("refused", "job_layer_not_allowed") == ("failed", "job_layer_not_allowed")
    assert start_state("malformed_job", None) == ("failed", "malformed_job")
    assert start_state("job_not_run", "local") == ("failed", "job_not_run")
    assert start_state("failed", "override_provider_mismatch") == ("failed", "override_provider_mismatch")

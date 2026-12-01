"""The jobs' descriptions and the key rule (SPEC-063, "Jobs"). Invented keys only."""

from __future__ import annotations

import json
import os

import pytest

from kos_search.jobs import describe, parse_job, read_key

CLOUD = {"provider": "openrouter", "protocol": "embeddings", "base_url": "https://openrouter.ai/api/v1",
         "model": "qwen/qwen3-embedding-8b", "request": {}, "locality": "cloud", "origin": "env"}


def key_file(tmp_path, text: str, mode: int = 0o600, name: str = "keys.env"):
    path = tmp_path / name
    path.write_text(text)
    os.chmod(path, mode)
    return str(path)


def test_the_key_is_the_first_line_of_the_named_variable_and_no_other_line(tmp_path):
    path = key_file(tmp_path, "OTHER_KEY=wrong-value\nSEARCH_TEST_KEY=sk-invented-1\nSEARCH_TEST_KEY=sk-invented-2\n")
    key, reason = read_key(path, "SEARCH_TEST_KEY")
    assert reason is None and key.reveal() == "sk-invented-1"
    assert "sk-invented" not in repr(key) and "sk-invented" not in str(key) and "sk-invented" not in f"{key!r} {key}"


def test_quotes_and_a_carriage_return_are_dropped(tmp_path):
    assert read_key(key_file(tmp_path, 'SEARCH_TEST_KEY="sk-invented-q"\r\n'), "SEARCH_TEST_KEY")[0].reveal() == "sk-invented-q"
    assert read_key(key_file(tmp_path, "SEARCH_TEST_KEY=sk-invented-c\r\n", name="b.env"), "SEARCH_TEST_KEY")[0].reveal() == "sk-invented-c"


def test_a_mode_0400_file_passes_and_any_group_or_other_bit_does_not(tmp_path):
    assert read_key(key_file(tmp_path, "K=sk-invented-r\n", 0o400), "K")[1] is None
    for mode in (0o640, 0o604, 0o644, 0o660, 0o666, 0o601):
        assert read_key(key_file(tmp_path, "K=sk-invented-r\n", mode, f"m{mode}.env"), "K") == (None, "key_file_unsafe"), oct(mode)


def test_a_symbolic_link_a_directory_and_a_foreign_owner_are_unsafe_and_a_missing_file_is_missing(tmp_path):
    real = key_file(tmp_path, "K=sk-invented-l\n")
    link = tmp_path / "link.env"
    link.symlink_to(real)
    assert read_key(str(link), "K") == (None, "key_file_unsafe")
    assert read_key(str(tmp_path), "K") == (None, "key_file_unsafe")
    assert read_key(str(tmp_path / "nope.env"), "K") == (None, "key_missing")
    assert read_key(None, "K") == (None, "key_missing")


def test_a_name_that_is_unset_invalid_or_absent_from_the_file_or_an_empty_value_is_missing(tmp_path):
    path = key_file(tmp_path, "OTHER=sk-invented-o\nEMPTY=\nexport EXP=sk-invented-e\nQ=\"\"\n")
    for name in (None, "", "1BAD", "has space", "A" * 65, "NOT_THERE", "EMPTY", "EXP", "Q"):
        assert read_key(path, name) == (None, "key_missing"), name


def test_a_job_description_in_the_shape_is_configured_and_each_defect_is_malformed():
    kind, job = parse_job(json.dumps(CLOUD), "embeddings")
    assert kind == "configured" and job.host == "openrouter.ai" and job.dimensions is None and job.locality == "cloud"
    ok = dict(CLOUD, request={"dimensions": 1024, "provider": {"order": ["x"]}}, extra="ignored")
    assert parse_job(json.dumps(ok), "embeddings")[1].dimensions == 1024
    assert parse_job(json.dumps({"refused": "layer_not_synthetic"}), "embeddings") == ("refused", "layer_not_synthetic")
    assert parse_job(None, "embeddings") == ("not_configured", None) and parse_job("", "rerank") == ("not_configured", None)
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
    assert parse_job(json.dumps(rerank_http), "rerank") == ("job_not_run", "http")
    assert parse_job(json.dumps(dict(CLOUD, protocol="embeddings")), "rerank")[0] == "malformed_job"      # protocol of the other job


def test_every_refusal_is_a_refusal_with_its_code():
    for code in ("model_not_configured", "job_layer_not_allowed", "override_provider_mismatch", "config_unreadable"):
        assert parse_job(json.dumps({"refused": code}), "rerank") == ("refused", code)


KEY_LINES = [
    ("K=sk-invented-a\n", "sk-invented-a"),
    ("K = sk-invented-b\n", "sk-invented-b"),
    ("  K  =  sk-invented-c  \n", "sk-invented-c"),
    ('K="sk-invented-d"\n', "sk-invented-d"),
    ('K = "sk-invented-e"\n', "sk-invented-e"),
    ("K='sk-invented-f'\n", "'sk-invented-f'"),                                  # only double quotes are removed
    ('K="a"b"\n', 'a"b'),                                                       # one pair only, inside the value
    ("K=sk=with=equals\n", "sk=with=equals"),
    ("K=sk-invented-g\nK=sk-later\n", "sk-invented-g"),                          # the first matching line wins
    ("export K=sk-invented-h\nK=sk-invented-i\n", "sk-invented-i"),              # `export K` is another name
    ("KK=x\nK_=y\nK=sk-invented-j\n", "sk-invented-j"),
    ("K=sk-invented-k\r\n", "sk-invented-k"),
]


@pytest.mark.parametrize(("text", "value"), KEY_LINES)
def test_the_key_line_forms(tmp_path, text, value):
    key, reason = read_key(key_file(tmp_path, text), "K")
    assert reason is None and key.reveal() == value


@pytest.mark.parametrize("text", ["K=\n", "K=   \n", 'K=""\n', "K=\nK=sk-invented-later\n", "export K=x\n", "K\n"])
def test_an_empty_value_or_no_such_line_is_key_missing_and_the_first_line_decides(tmp_path, text):
    assert read_key(key_file(tmp_path, text), "K") == (None, "key_missing")


# -- the override and the mapping of refusals to the child's states -------------------------------------------------------


def env(**more):
    return {k: (v if isinstance(v, str) else json.dumps(v)) for k, v in more.items()}


def test_override_alone_or_beside_model_not_configured_stands_for_env_embed():
    for given in (env(SEARCH_EMBEDDING_MODEL="/w"), env(SEARCH_EMBEDDING_MODEL="/w", SEARCH_EMBED_JOB={"refused": "model_not_configured"})):
        (kind, job), rerank = describe(given)
        assert kind == "configured" and (job.provider, job.protocol, job.weights, job.locality) == (
            "env_embed", "sentence-transformers", "/w", "local")
        assert rerank == ("not_configured", None)


def test_override_beside_a_local_job_replaces_its_weights():
    (kind, job), _ = describe(env(SEARCH_EMBEDDING_MODEL="/w", SEARCH_EMBED_JOB=LOCAL))
    assert kind == "configured" and job.weights == "/w" and job.provider == "mac_embed"


def test_override_beside_an_http_job_fails_both_jobs():
    for embed in (CLOUD, dict(CLOUD, locality="local", base_url="http://127.0.0.1:9100/v1")):
        got = describe(env(SEARCH_EMBEDDING_MODEL="/w", SEARCH_EMBED_JOB=embed, SEARCH_RERANK_JOB={"refused": "model_not_configured"}))
        assert got == (("failed", "override_provider_mismatch"),) * 2


def test_override_beside_another_refusal_or_a_malformed_description_is_ignored():
    for text, expected in (({"refused": "job_layer_not_allowed"}, ("refused", "job_layer_not_allowed")),
                           ("not json", ("malformed_job", None)), ({"provider": "x"}, ("malformed_job", None))):
        assert describe(env(SEARCH_EMBEDDING_MODEL="/w", SEARCH_EMBED_JOB=text))[0] == expected


def test_the_states_a_description_gives_a_job_before_any_call():
    from kos_search.cli import start_state

    assert start_state("not_configured", None) == ("not_configured", None)
    assert start_state("refused", "model_not_configured") == ("not_configured", "model_not_configured")
    assert start_state("refused", "job_layer_not_allowed") == ("failed", "job_layer_not_allowed")
    assert start_state("malformed_job", None) == ("failed", "malformed_job")
    assert start_state("job_not_run", "local") == ("failed", "job_not_run")
    assert start_state("failed", "override_provider_mismatch") == ("failed", "override_provider_mismatch")

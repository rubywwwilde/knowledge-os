"""The child's parser against the real `model_config.py` of the pipeline (SPEC-063 "Jobs", SPEC-064 "Search").

`embed_job` and `rerank_job` answer for invented models files and environments; the child must read each answer and reach
the state and reason the specification gives. The module is loaded by path with the standard library only, as the readers
are; it sends nothing, and no real models file or key file is read. Every file here is invented, in a temporary folder.
"""

from __future__ import annotations

import importlib.util
import json
import sys

import pytest

from kos_search.cli import start_state
from kos_search.jobs import describe, parse_job
from support import PIPELINE

PATH = PIPELINE / "src" / "memory_os" / "model_config.py"
HEAD = 'version = 1\n[instance]\nlayer = "synthetic"\n'
LOCAL_EMBED = ('[providers.embedder_local]\nprotocol = "sentence-transformers"\nlocality = "local"\nweights = "/invented/e"\n'
               '[jobs.embed]\nuse = ["embedder_local"]\n')
LOCAL_RERANK = ('[providers.reranker_local]\nprotocol = "sentence-transformers"\nlocality = "local"\nweights = "/invented/r"\n'
                '[jobs.rerank]\nuse = ["reranker_local"]\n')
RULE = ('[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text", "transcripts", "queries"]\nsources = "all"\n')
OWNER_RULE = ('[[egress]]\nto = "openrouter"\nlayers = ["owner"]\nmaterial = ["text", "transcripts", "queries"]\n'
              'models = ["qwen/qwen3-embedding-8b", "qwen/qwen3-reranker-8b"]\nsources = "all"\nrecorded = "a note"\n')


@pytest.fixture(scope="module")
def config():
    spec = importlib.util.spec_from_file_location("kos_search_test_model_config", PATH)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module            # dataclasses look their module up here
    spec.loader.exec_module(module)
    yield module
    sys.modules.pop(spec.name, None)


def openrouter(tmp_path, embed_request="", rerank_request="", layer="synthetic"):
    secret = tmp_path / "or.env"
    secret.write_text("INVENTED_KEY=invented-value\n")
    secret.chmod(0o600)
    return (HEAD.replace("synthetic", layer) +
            '[providers.openrouter]\nprotocol = ["embeddings", "rerank"]\nlocality = "cloud"\n'
            f'base_url = "https://openrouter.ai/api/v1"\nkey = {{ file = "{secret}", var = "INVENTED_KEY" }}\n'
            '[jobs.embed]\nuse = ["openrouter:qwen/qwen3-embedding-8b"]\n' + embed_request +
            '[jobs.rerank]\nuse = ["openrouter:qwen/qwen3-reranker-8b"]\n' + rerank_request +
            (RULE if layer == "synthetic" else OWNER_RULE))


def environ(tmp_path, text, name="models.toml", **more):
    path = tmp_path / name
    path.write_text(text)
    path.chmod(0o600)
    return {"KOS_MODELS_CONFIG": str(path), **more}


def child_state(answer, protocol):
    """What the child makes of one answer: its start state, or `run` with the job's essentials."""
    kind, value = parse_job(json.dumps(answer), protocol)
    if kind == "configured":
        return ("run", value.locality, value.provider, value.protocol, value.model or None, value.weights, value.dimensions,
                value.routing)
    return start_state(kind, value)


CASES = [
    # (name, models file builder, SEARCH_EMBEDDING_MODEL, expected embed, expected rerank)
    ("local embed job", lambda t: HEAD + LOCAL_EMBED, None,
     ("run", "local", "embedder_local", "sentence-transformers", None, "/invented/e", None, None), ("not_configured", "model_not_configured")),
    ("openrouter jobs with dimensions", lambda t: openrouter(t, "[jobs.embed.request]\ndimensions = 1024\n"), None,
     ("run", "cloud", "openrouter", "embeddings", "qwen/qwen3-embedding-8b", None, 1024, None),
     ("run", "cloud", "openrouter", "rerank", "qwen/qwen3-reranker-8b", None, None, None)),
    ("openrouter jobs with a null request", lambda t: openrouter(t), None,
     ("run", "cloud", "openrouter", "embeddings", "qwen/qwen3-embedding-8b", None, None, None),
     ("run", "cloud", "openrouter", "rerank", "qwen/qwen3-reranker-8b", None, None, None)),
    ("openrouter jobs with routing", lambda t: openrouter(
        t, '[jobs.embed.request]\nprovider = { order = ["Nebius", "DeepInfra"], allow_fallbacks = true }\n',
        '[jobs.rerank.request]\nprovider = { order = ["PrimeIntellect", "Fireworks"], allow_fallbacks = true }\n'), None,
     ("run", "cloud", "openrouter", "embeddings", "qwen/qwen3-embedding-8b", None, None,
      {"order": ["Nebius", "DeepInfra"], "allow_fallbacks": True}),
     ("run", "cloud", "openrouter", "rerank", "qwen/qwen3-reranker-8b", None, None,
      {"order": ["PrimeIntellect", "Fireworks"], "allow_fallbacks": True})),
    ("a local rerank job", lambda t: HEAD + LOCAL_EMBED + LOCAL_RERANK, None,
     ("run", "local", "embedder_local", "sentence-transformers", None, "/invented/e", None, None), ("failed", "job_not_run")),
    ("an owner-layer file", lambda t: openrouter(t, layer="owner"), None,
     ("failed", "job_layer_not_allowed"), ("failed", "job_layer_not_allowed")),
    ("a file without embed", lambda t: HEAD + LOCAL_RERANK.replace("reranker_local", "r2"), None,
     ("not_configured", "model_not_configured"), ("failed", "job_not_run")),
    ("an invalid file", lambda t: "version = \n", None, ("failed", "config_unparsable"), ("failed", "config_unparsable")),
    ("the override alone", lambda t: None, "/invented/override",
     ("run", "local", "env_embed", "sentence-transformers", None, "/invented/override", None, None), ("not_configured", "model_not_configured")),
    ("the override beside a file without embed", lambda t: HEAD + LOCAL_RERANK.replace("reranker_local", "r2"), "/invented/override",
     ("run", "local", "env_embed", "sentence-transformers", None, "/invented/override", None, None), ("failed", "job_not_run")),
    ("the override beside a local job", lambda t: HEAD + LOCAL_EMBED, "/invented/override",
     ("run", "local", "embedder_local", "sentence-transformers", None, "/invented/override", None, None), ("not_configured", "model_not_configured")),
    ("the override beside the openrouter jobs", lambda t: openrouter(t), "/invented/override",
     ("failed", "override_provider_mismatch"), ("failed", "override_provider_mismatch")),
    ("the override beside an owner-layer refusal", lambda t: openrouter(t, layer="owner"), "/invented/override",
     ("failed", "job_layer_not_allowed"), ("failed", "job_layer_not_allowed")),
    ("the override beside an invalid file", lambda t: "version = \n", "/invented/override",
     ("failed", "config_unparsable"), ("failed", "config_unparsable")),
]


@pytest.mark.parametrize(("name", "build", "override", "embed", "rerank"), CASES, ids=[c[0] for c in CASES])
def test_the_child_reads_every_answer_of_the_real_configuration(config, tmp_path, name, build, override, embed, rerank):
    text = build(tmp_path)
    env = environ(tmp_path, text) if text is not None else {}
    if override:
        env["SEARCH_EMBEDDING_MODEL"] = override
    assert child_state(config.embed_job(env), "embeddings") == embed
    assert child_state(config.rerank_job(env), "rerank") == rerank


@pytest.mark.parametrize(("name", "build", "override", "embed", "rerank"), CASES, ids=[c[0] for c in CASES])
def test_the_interim_variables_with_the_child_applying_the_override_reach_the_same_states(
        config, tmp_path, name, build, override, embed, rerank):
    """Until search is wired to the configuration the server passes the descriptions the file alone gives, and the child
    applies the override itself; the result must be what `embed_job`/`rerank_job` give with the override in their environment."""
    text = build(tmp_path)
    plain = environ(tmp_path, text) if text is not None else {}
    given = {"SEARCH_EMBED_JOB": json.dumps(config.embed_job(plain)), "SEARCH_RERANK_JOB": json.dumps(config.rerank_job(plain))}
    if override:
        given["SEARCH_EMBEDDING_MODEL"] = override
    (embed_kind, embed_value), (rerank_kind, rerank_value) = describe(given)

    def view(kind, value):
        if kind == "configured":
            return ("run", value.locality, value.provider, value.protocol, value.model or None, value.weights, value.dimensions,
                    value.routing)
        return start_state(kind, value)

    assert view(embed_kind, embed_value) == embed
    assert view(rerank_kind, rerank_value) == rerank


def test_an_answer_with_a_null_request_and_one_with_dimensions_parse_alike_apart_from_dimensions(config, tmp_path):
    null = config.embed_job(environ(tmp_path, openrouter(tmp_path)))
    sized = config.embed_job(environ(tmp_path, openrouter(tmp_path, "[jobs.embed.request]\ndimensions = 1024\n"), name="b.toml"))
    assert null["request"] is None and sized["request"] == {"dimensions": 1024}
    assert parse_job(json.dumps(null), "embeddings")[1].dimensions is None
    assert parse_job(json.dumps(sized), "embeddings")[1].dimensions == 1024

"""The child's parser against the real `model_config.py` of the pipeline (SPEC-063 "Jobs", SPEC-064 "Search").

`embed_job` and `rerank_job` answer for invented models files and environments; the child must read each answer and reach
the state and reason the specification gives. The module is loaded by path with the standard library only, as the readers
are; it sends nothing, and no real models file or key file is read. Every file here is invented, in a temporary folder.
"""

from __future__ import annotations

import json

import pytest

from kos_search.jobs import parse_job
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
    from kos_search.models import load_module

    module = load_module(PATH)
    assert module is not None
    yield module


def openrouter(tmp_path, embed_request="", rerank_request="", layer="synthetic", rule_layer=None):
    secret = tmp_path / "or.env"
    secret.write_text("INVENTED_KEY=invented-value\n")
    secret.chmod(0o600)
    return (HEAD.replace("synthetic", layer) +
            '[providers.openrouter]\nprotocol = ["embeddings", "rerank"]\nlocality = "cloud"\n'
            f'base_url = "https://openrouter.ai/api/v1"\nkey = {{ file = "{secret}", var = "INVENTED_KEY" }}\n'
            '[jobs.embed]\nuse = ["openrouter:qwen/qwen3-embedding-8b"]\n' + embed_request +
            '[jobs.rerank]\nuse = ["openrouter:qwen/qwen3-reranker-8b"]\n' + rerank_request +
            (RULE if (rule_layer or layer) == "synthetic" else OWNER_RULE))


def environ(tmp_path, text, name="models.toml", **more):
    path = tmp_path / name
    path.write_text(text)
    path.chmod(0o600)
    return {"KOS_MODELS_CONFIG": str(path), **more}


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
    # the owner's declared consent (SPEC-064, third amendment of 2026-12-02): an owner-layer file whose search rule names
    # `owner`, both models and `recorded` gets both cloud jobs; one whose rule names only `synthetic` keeps the refusal
    ("an owner-layer file with the owner's consent", lambda t: openrouter(t, layer="owner"), None,
     ("run", "cloud", "openrouter", "embeddings", "qwen/qwen3-embedding-8b", None, None, None),
     ("run", "cloud", "openrouter", "rerank", "qwen/qwen3-reranker-8b", None, None, None)),
    ("an owner-layer file with a synthetic-only rule", lambda t: openrouter(t, layer="owner", rule_layer="synthetic"), None,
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
    ("the override beside an owner-layer refusal", lambda t: openrouter(t, layer="owner", rule_layer="synthetic"), "/invented/override",
     ("failed", "job_layer_not_allowed"), ("failed", "job_layer_not_allowed")),
    ("the override beside an invalid file", lambda t: "version = \n", "/invented/override",
     ("failed", "config_unparsable"), ("failed", "config_unparsable")),
]


def serve_log(tmp_path, env, capsys):
    """The child's own start, as `kos-search serve` runs it: its jobs and its `JOBS_CONFIGURED` line, then the engines' states."""
    from kos_search.cli import configure_jobs
    from kos_search.models import Models
    from kos_search.store import Index

    index = Index(tmp_path / "start").open()
    try:
        vectors, reranker = configure_jobs(index, env, Models(env, module=None))
        return vectors, reranker, capsys.readouterr().err
    finally:
        index.close()


@pytest.mark.parametrize(("name", "build", "override", "embed", "rerank"), CASES, ids=[c[0] for c in CASES])
def test_the_child_start_reaches_the_state_and_reason_of_every_case_from_a_file(
        config, tmp_path, capsys, name, build, override, embed, rerank):
    """Each of the 14 cases through the child's own start (`configure_jobs` with a loaded module), not through the parser alone."""
    text = build(tmp_path)
    env = environ(tmp_path, text) if text is not None else {}
    if override:
        env["SEARCH_EMBEDDING_MODEL"] = override
    vectors, reranker, err = serve_log(tmp_path, env, capsys)
    for engine, expected in ((vectors, embed), (reranker, rerank)):
        assert (engine.state, engine.reason) == (("loading", None) if expected[0] == "run" else expected), name
        if expected[0] == "run":
            assert built(engine) == expected[1:], name
    line = next(line for line in err.splitlines() if "JOBS_CONFIGURED" in line)
    assert "models_config=" in line
    for role, answer, expected in (("embed", config.embed_job(env), embed), ("rerank", config.rerank_job(env), rerank)):
        origin = answer.get("origin") if expected[0] == "run" else None
        assert f"{role}_origin={origin or 'none'} " in line, (name, role)


def built(engine):
    """What the child made of a job: (locality, provider, protocol, model, weights, dimensions, routing)."""
    job = engine.cloud.job if getattr(engine, "cloud", None) else getattr(engine, "job", None) or engine.local_job
    if hasattr(job, "job"):
        job = job.job
    return (job.locality, job.provider, job.protocol, job.model or None, job.weights, job.dimensions, job.routing)


def test_an_answer_with_a_null_request_and_one_with_dimensions_parse_alike_apart_from_dimensions(config, tmp_path):
    null = config.embed_job(environ(tmp_path, openrouter(tmp_path)))
    sized = config.embed_job(environ(tmp_path, openrouter(tmp_path, "[jobs.embed.request]\ndimensions = 1024\n"), name="b.toml"))
    assert null["request"] is None and sized["request"] == {"dimensions": 1024}
    assert parse_job(null, "embeddings")[1].dimensions is None
    assert parse_job(sized, "embeddings")[1].dimensions == 1024


def test_the_answer_job_carries_the_providers_three_keys_into_the_childs_parser(config, tmp_path):
    """SPEC-091 Amendment 2 (B1): the real module's `answer_job` and the child's `parse_answer_job` agree on the three keys."""
    from kos_search.answer import parse_answer_job

    secret = tmp_path / "go.env"
    secret.write_text("GO_KEY=invented-value\n")
    secret.chmod(0o600)
    text = (HEAD + '[providers.go]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "https://go.example.com/openai/v1"\n'
            f'key = {{ file = "{secret}", var = "GO_KEY" }}\nsession_header = "x-opencode-session"\n'
            'settled_cost = "usage.opencode.list_cost"\ndrawn_allowance = "usage.opencode.allowance"\n'
            '[jobs.answer]\nuse = ["go:deepseek-v4.1-flash"]\n'
            '[[egress]]\nto = "go"\nlayers = ["synthetic"]\nmaterial = ["text", "transcripts", "queries"]\n'
            'models = ["deepseek-v4.1-flash"]\nsources = "all"\n')
    answer = config.answer_job(environ(tmp_path, text))
    kind, spec = parse_answer_job(answer)
    assert kind == "configured", answer
    assert (spec.job.session_header, spec.job.settled_cost, spec.job.drawn_allowance) == (
        "x-opencode-session", "usage.opencode.list_cost", "usage.opencode.allowance")


def test_the_example_models_file_pins_the_embed_job_to_one_upstream(config, tmp_path):
    """SPEC-120 Part 1: `docs/models.example.toml`'s `[jobs.embed]` resolves to a pinned request."""
    from support import PIPELINE

    example = (PIPELINE.parent.parent / "docs" / "models.example.toml").read_text()
    secret = tmp_path / "keys.env"
    secret.write_text("INVENTED_KEY=invented-value\n")
    secret.chmod(0o600)
    text = example.replace("USER", "invented")
    path = tmp_path / "example.toml"
    path.write_text(text)
    path.chmod(0o600)
    answer = config.embed_job({"KOS_MODELS_CONFIG": str(path)})
    request = answer.get("request") or {}
    assert request.get("provider") == {"order": ["DeepInfra"], "allow_fallbacks": False}, answer

"""The `route_question` job and a local reranker's `transcripts` rule (SPEC-106, Part 4, AC-16). Invented files and keys only."""

import json
from pathlib import Path

import pytest

from memory_os import model_config
from memory_os.model_config import ResolvedKey, answer_job, rerank_job, report, resolve_key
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


def row_of(eff, name):
    return next(r for r in model_config.report(eff)["jobs"] if r["job"] == name) if hasattr(model_config, "report") else None


def test_a_file_that_still_declares_the_retired_router_loads_and_the_job_is_named_as_retired(tmp_path, key):
    eff = load(tmp_path, cloud(key, ROUTER, RULE.format(layer="synthetic")))
    assert not [r for r in reasons(eff) if r[0] == "job_unknown"]
    assert "route_question" in eff.retired and "route_question" not in model_config.JOBS and not hasattr(model_config, "route_question_job")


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


def test_the_example_file_has_no_router_job(tmp_path):
    assert "route_question" not in EXAMPLE.read_text()

"""Fix round 2 of SPEC-064: the findings of the second reviews, each with a test that fails without its fix."""

import logging
import pickle
import re
from pathlib import Path

import pytest

from memory_os import model_config
from memory_os.model_config import ResolvedKey, embed_job, resolve_key
from memory_os.model_roles import ModelRoles, speech_text_of
from test_model_config import EMBEDDER, HEAD, write
from test_model_config_search import RERANKER, cloud_search, environ_for


def test_a_stale_job_never_gets_the_key_of_a_provider_that_changed_its_address(tmp_path):
    environ = environ_for(tmp_path, cloud_search(tmp_path))
    job = embed_job(environ)
    assert resolve_key(job, environ).value() == "invented-or"
    other = tmp_path / "other.env"
    other.write_text("OTHER=other-host-key\n")
    other.chmod(0o600)
    moved = cloud_search(tmp_path).replace("https://openrouter.ai/api/v1", "https://other.example/v1").replace(
        "OPENROUTER_API_KEY", "OTHER").replace(str(tmp_path / "or.env"), str(other))
    changed = environ_for(tmp_path, moved)
    assert embed_job(changed)["base_url"] == "https://other.example/v1"
    assert resolve_key(job, changed) == {"refused": "model_not_configured"}
    # The same provider with another request is another job too.
    request = cloud_search(tmp_path).replace("dimensions = 1024", "dimensions = 512")
    assert resolve_key(job, environ_for(tmp_path, request)) == {"refused": "model_not_configured"}


def test_a_resolved_key_cannot_be_dumped_by_any_generic_state_reader():
    key = ResolvedKey("invented")
    for dump in (lambda: key.__getstate__(), lambda: pickle.dumps(key), lambda: key.__reduce__()):
        with pytest.raises(TypeError):
            dump()


def test_no_file_start_lines_name_no_search_job(caplog):
    caplog.set_level(logging.INFO)
    eff = model_config.load({})
    model_config.log_jobs(eff, "op", "start")
    lines = " ".join(caplog.messages)
    assert "job=embed" not in lines and "job=rerank" not in lines and "job=read_pages" in lines


def test_the_reranker_variable_cannot_be_a_key_reference(tmp_path):
    from test_model_config import HEAD as head, OPENAI, load, reasons

    text = head + OPENAI.replace("STUB_KEY", "SEARCH_RERANKER_MODEL")
    assert reasons(load(tmp_path, text)) == [("key_reference_invalid", "providers.openai.key", None)]


def test_one_runtime_provider_serving_both_jobs_has_each_variable_change_only_its_job(tmp_path):
    shared = (HEAD + RERANKER.replace("reranker_local", "shared").replace("/Users/USER/r", "/Users/USER/shared")
              + '[jobs.embed]\nuse = ["shared"]\n[jobs.rerank]\nuse = ["shared"]\n')
    environ = environ_for(tmp_path, shared)
    assert embed_job({**environ, "SEARCH_EMBEDDING_MODEL": "/Users/USER/e"})["weights"] == "/Users/USER/e"
    rerank = model_config.rerank_job({**environ, "SEARCH_EMBEDDING_MODEL": "/Users/USER/e"})
    assert rerank["weights"] == "/Users/USER/shared" and rerank["provider"] == "shared"
    other = model_config.embed_job({**environ, "SEARCH_RERANKER_MODEL": "/Users/USER/r2"})
    assert other["weights"] == "/Users/USER/shared"


def test_the_speech_model_comes_from_the_speech_role_not_the_text_model(tmp_path):
    class Stand:
        text = "text-model"

    assert speech_text_of(Stand()) == "text-model"         # a stand-in that only knows the restricted mode
    from test_model_config import OPENAI, TEXT_JOB, RULE
    roles = ModelRoles.from_env({"KOS_MODELS_CONFIG": write(tmp_path, HEAD + OPENAI + TEXT_JOB + RULE), "STUB_KEY": "k"})
    assert speech_text_of(roles) == "gpt-6.1-terra"
    none = ModelRoles.from_env({"KOS_MODELS_CONFIG": write(tmp_path, HEAD)})
    assert speech_text_of(none) is None            # with a file and no speech job, never the text model's name


def test_the_spec_table_and_the_code_name_the_same_reasons():
    spec = next(Path(__file__).resolve().parents[1].glob("docs/specs/SPEC-064-*.md")).read_text()
    table = spec.split("#### Validity: the reasons")[1].split("`config_path` is rendered")[0]
    named = set()
    for line in table.splitlines():
        cells = line.split("|")
        if len(cells) > 4 and cells[1].strip().startswith("`"):   # a row: its reasons are in the first column
            named |= set(re.findall(r"`([a-z_]+)`", cells[1]))
    assert named == set(model_config.REASONS), (sorted(named - set(model_config.REASONS)),
                                                sorted(set(model_config.REASONS) - named))


@pytest.mark.parametrize("name", ["env_embed", "env_rerank", "env_whisper", "legacy_text", "legacy_x"])
def test_the_names_the_variables_make_are_reserved(tmp_path, name):
    from test_model_config import load, reasons

    text = HEAD + f'[providers.{name}]\nprotocol = "whisper-cpp"\nlocality = "local"\nweights = "/Users/USER/w"\n'
    assert reasons(load(tmp_path, text)) == [("provider_name_invalid", "providers.?", None)]


def test_a_search_rule_never_widens_a_chat_jobs_listed_text_egress(tmp_path):
    from memory_os import door_steps

    digest, other = "a" * 64, "b" * 64
    text = cloud_search(tmp_path).replace(
        'protocol = ["chat-completions", "embeddings", "rerank"]\nlocality = "cloud"',
        'protocol = ["chat-completions", "embeddings", "rerank"]\nlocality = "cloud"') + (
        '[jobs.enrich_text]\nuse = ["openrouter:chat-model"]\n'
        f'[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "listed"\nlisted = [{{ sha256 = "{digest}" }}]\n')
    roles = ModelRoles.from_env({"KOS_MODELS_CONFIG": write(tmp_path, text)})
    assert roles.text_allowed(digest, "text") and not roles.text_allowed(other, "text")   # the search rule (all) adds nothing
    result = door_steps.describe({"kind": "text", "sha256": other, "source": "/none", "note": None, "provenance": None,
                                  "legacy_description": 0, "epoch": 0, "convert_model": None}, roles,
                                 lambda *a, **k: None, 10**12)
    assert (result.outcome, result.reason) == ("skipped", "egress_not_allowed")
    # Without any chat rule the chat job is refused at load, though a search rule for the provider exists.
    bare = cloud_search(tmp_path) + '[jobs.enrich_text]\nuse = ["openrouter:chat-model"]\n'
    from test_model_config import load, reasons
    assert ("job_without_egress", "jobs.enrich_text.use", None) in reasons(load(tmp_path, bare))


def test_a_refused_provider_does_not_make_the_rules_naming_it_invalid(tmp_path):
    from test_model_config import OPENAI, RULE, TEXT_JOB, load, reasons

    literal = HEAD + OPENAI.replace('{ env = "STUB_KEY" }', '"sk-invented"') + RULE + TEXT_JOB
    assert reasons(load(tmp_path, literal)) == [("key_literal_refused", "providers.openai.key", None)]
    badurl = HEAD + OPENAI.replace("https://api.openai.com/v1", "http://example.com/v1") + RULE + TEXT_JOB
    assert reasons(load(tmp_path, badurl)) == [("endpoint_invalid", "providers.openai.base_url", None)]
    unknown = HEAD + OPENAI + RULE.replace('to = "openai"', 'to = "ghost"') + TEXT_JOB
    assert ("egress_rule_invalid", "egress[0].to", None) in reasons(load(tmp_path, unknown))   # an unknown one still is


def test_the_check_says_in_words_why_a_job_does_not_run_and_prints_request_parameters_as_words(tmp_path, capsys, monkeypatch):
    import json

    from memory_os import cli
    from test_model_config import OPENAI, RULE, TEXT_JOB

    text = (HEAD + OPENAI + TEXT_JOB + '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'
            '[jobs.enrich_text.request]\nreasoning = { enabled = false }\nprovider = { order = ["x"], allow_fallbacks = false }\n')
    path = write(tmp_path, text)
    monkeypatch.setenv("STUB_KEY", "k")
    assert cli.main(["config", "check", "--config", path]) == 0
    words = capsys.readouterr().out
    assert "summarize_speech: not run — speech_text_not_authorized (no rule names transcripts)" in words
    assert "read_pages: not run — model_not_configured (no model is set)" in words
    assert "direct_summary: off" in words
    assert "request (reasoning: enabled false | provider: order x, allow_fallbacks false)" in words and "{" not in words
    assert cli.main(["config", "check", "--config", path, "--json"]) == 0
    rows = {row["job"]: row for row in json.loads(capsys.readouterr().out)["jobs"]}
    assert rows["summarize_speech"]["reason"] == "speech_text_not_authorized" and rows["enrich_text"]["reason"] is None
    assert rows["direct_summary"]["reason"] == "off" and rows["read_pages"]["reason"] == "model_not_configured"
    del RULE


def test_a_customer_file_reports_a_cloud_provider_refused_for_its_form_and_its_layer_together(tmp_path):
    from test_model_config import OPENAI, load, reasons

    text = HEAD.replace("synthetic", "customer") + OPENAI.replace('{ env = "STUB_KEY" }', '"sk-invented"')
    assert reasons(load(tmp_path, text)) == [("key_literal_refused", "providers.openai.key", None),
                                             ("customer_layer_cloud", "providers.openai", None)]
    odd = HEAD.replace("synthetic", "customer") + OPENAI.replace('"cloud"', '"near"')
    assert "customer_layer_cloud" not in [e.reason for e in load(tmp_path, odd).errors]   # locality unknown, not cloud


def test_request_parameters_in_words_do_not_run_into_the_next_part(tmp_path, capsys, monkeypatch):
    from memory_os import cli
    from test_model_config import OPENAI, TEXT_JOB

    text = (HEAD + OPENAI + TEXT_JOB + '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'
            '[jobs.enrich_text.request]\nreasoning = { enabled = false }\nprovider = { order = ["x"], allow_fallbacks = false }\n')
    monkeypatch.setenv("STUB_KEY", "k")
    assert cli.main(["config", "check", "--config", write(tmp_path, text)]) == 0
    assert ("request (reasoning: enabled false | provider: order x, allow_fallbacks false); egress: all"
            in capsys.readouterr().out)


def test_a_search_prefixed_variable_is_never_a_key_reference(tmp_path):
    from test_model_config import OPENAI, load, reasons

    for name in ("SEARCH_API_KEY", "SEARCH_EMBEDDING_MODEL"):
        text = HEAD + OPENAI.replace("STUB_KEY", name)
        assert reasons(load(tmp_path, text)) == [("key_reference_invalid", "providers.openai.key", None)]

"""Fix round of SPEC-064: each finding of the two reviews, with a test that fails without its fix."""

import hashlib
import json
import os
from unittest import mock

import pytest

from memory_os import cli, door_steps, model_config
from memory_os.converters import docling_dev
from test_model_config import (DIGEST, HEAD, OPENAI, OTHER, RULE, TEXT_JOB, WHISPER, load, reasons, roles_for, write,
                               two_stubs_config)


def test_an_invalid_configuration_never_says_nothing_leaves(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("KOS_MODELS_CONFIG", raising=False)
    for text in ("version = \n", HEAD + OPENAI.replace('{ env = "STUB_KEY" }', '"literal"') + RULE + TEXT_JOB):
        path = write(tmp_path, text)
        assert cli.main(["config", "check", "--config", path]) == 2
        words = capsys.readouterr().out
        assert "Nothing leaves" not in words and "layer None" not in words and "not valid" in words
        assert cli.main(["config", "check", "--config", path, "--json"]) == 2
        assert json.loads(capsys.readouterr().out)["nothing_leaves"] is False


def test_embed_job_ignores_faults_of_other_variables_when_there_is_no_file():
    assert model_config.embed_job({"MEMORY_OS_SPEECH_TEXT_AUTO": "2"}) == {"refused": "model_not_configured"}
    answer = model_config.embed_job({"MEMORY_OS_TEXT_MODEL": "m", "MEMORY_OS_TEXT_ENDPOINT": "https://api.openai.com/v1",
                                     "SEARCH_EMBEDDING_MODEL": "/x"})
    assert answer["provider"] == "env_embed" and answer["origin"] == "env"


def test_a_page_limited_item_leaves_the_docling_route_and_its_description_is_refused(tmp_path, monkeypatch):
    limited = (HEAD + OPENAI + TEXT_JOB + '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\n'
               f'sources = "listed"\nlisted = [{{ sha256 = "{DIGEST}", pages = [1] }}, {{ sha256 = "{OTHER}" }}]\n')
    roles = roles_for(tmp_path, limited, {"STUB_KEY": "k"})
    monkeypatch.setattr(docling_dev, "interpreter", lambda kind, digest: "/python")
    taken = []
    monkeypatch.setattr(door_steps, "_docling_convert", lambda *a, **_: taken.append(a[0]["sha256"]) or door_steps.StepResult("done"))
    trace = lambda *a, **k: None   # noqa: E731
    for digest in (DIGEST, OTHER):
        try:
            door_steps._convert({"kind": "pdf", "sha256": digest, "source": "/none", "epoch": 0}, roles, trace)
        except Exception:
            pass   # the standard reader fails on the invented path: only the route taken matters
    assert taken == [OTHER]


def test_a_docling_base_is_not_described_beside_a_page_limit(tmp_path, monkeypatch):
    limited = (HEAD + OPENAI + TEXT_JOB + '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\n'
               f'sources = "listed"\nlisted = [{{ sha256 = "{DIGEST}", pages = [1] }}]\n')
    roles = roles_for(tmp_path, limited, {"STUB_KEY": "k"})
    monkeypatch.setattr(door_steps, "_is_docling_base", lambda item: True)
    events = []
    result = door_steps.describe({"kind": "pdf", "sha256": DIGEST}, roles, lambda *a, **k: events.append((a, k)), 10**12)
    assert any(a[1] == "MODEL_JOB_NOT_RUN" and k["reason"] == "egress_not_allowed" for a, k in events)
    assert (result.outcome, result.reason) == ("skipped", "egress_not_allowed")   # with a file the rules decide


def test_an_implicit_speech_job_comes_from_the_file(tmp_path):
    eff = load(tmp_path, HEAD + OPENAI + RULE + TEXT_JOB)
    assert eff.jobs["summarize_speech"].origin == "file" and eff.jobs["summarize_speech"].same_as == "enrich_text"


def test_a_trailing_slash_of_a_base_url_is_normalised(tmp_path):
    text = HEAD + OPENAI.replace('/v1"', '/v1/"') + RULE + TEXT_JOB
    eff = load(tmp_path, text, {"MEMORY_OS_TEXT_MODEL": "gpt-6-luna", "MEMORY_OS_TEXT_ENDPOINT": "https://api.openai.com/v1"})
    assert eff.valid and eff.providers["openai"].base_url == "https://api.openai.com/v1"
    assert list(roles_for(tmp_path, text, {"STUB_KEY": "k"}).configured()) == [("text", "openai", True)]


def test_a_gpu_flag_alone_does_not_configure_recognition(tmp_path):
    eff = load(tmp_path, HEAD, {"MEMORY_OS_WHISPER_GPU": "1"})
    assert eff.valid and eff.jobs["recognize_speech"].state == "not_configured" and "env_whisper" not in eff.providers
    both = load(tmp_path, HEAD, {"MEMORY_OS_WHISPER_GPU": "1", "MEMORY_OS_WHISPER_MODEL": "/Users/USER/w.bin"})
    assert both.jobs["recognize_speech"].state == "configured" and both.providers["env_whisper"].gpu is True
    with_job = load(tmp_path, HEAD + WHISPER + '[jobs.recognize_speech]\nuse = ["whisper_local"]\n',
                    {"MEMORY_OS_WHISPER_GPU": "1"})
    assert with_job.providers["whisper_local"].gpu is True


def test_a_file_over_the_size_limit_is_refused_not_cut(tmp_path):
    big = HEAD + "# " + "x" * model_config.MAX_CONFIG_BYTES + "\n"
    assert reasons(load(tmp_path, big)) == [("config_file_too_large", None, None)]


def test_the_direct_job_is_judged_by_its_own_rule_not_by_the_text_jobs_gate(tmp_path):
    other = ('[providers.second]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
             'base_url = "https://second.invalid/v1"\nkey = { env = "STUB_KEY" }\n')
    text = (HEAD + OPENAI + other + TEXT_JOB + '[jobs.direct_summary]\nuse = ["second:gpt-6-luna"]\n'
            f'[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "listed"\n'
            f'listed = [{{ sha256 = "{OTHER}" }}]\n'
            '[[egress]]\nto = "second"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n')
    roles = roles_for(tmp_path, text, {"STUB_KEY": "k"})
    assert not roles.text_allowed(DIGEST, "text") and roles.direct_allowed(DIGEST)
    item = {"kind": "text", "sha256": DIGEST, "source": "/none", "note": None, "provenance": None,
            "legacy_description": 0, "epoch": 0, "convert_model": None}
    events = []
    with mock.patch.object(door_steps, "read_source_text", side_effect=AssertionError("reached the reader")):
        # Not refused at the gate: the first thing that runs is the reader, which this stand-in stops.
        with pytest.raises(AssertionError, match="reached the reader"):
            door_steps.describe(item, roles, lambda *a, **k: events.append(a), 10**12)
    assert not any("DESCRIPTION_SKIPPED" in a for a in events)
    # With no direct job the same item is skipped at the gate.
    plain = roles_for(tmp_path, text.replace('[jobs.direct_summary]\nuse = ["second:gpt-6-luna"]\n', ""), {"STUB_KEY": "k"})
    result = door_steps.describe(item, plain, lambda *a, **k: None, 10**12)
    assert (result.outcome, result.reason) == ("skipped", "egress_not_allowed")


def test_a_key_file_that_turns_unsafe_between_the_check_and_the_read_is_not_read(tmp_path, monkeypatch):
    secret = tmp_path / "keys.env"
    secret.write_text("K=invented\n")
    secret.chmod(0o600)
    reference = {"file": str(secret), "var": "K"}
    assert model_config._key_file_value(reference) == ("found", "invented")
    real_open = os.open

    def open_to_others(path, flags, *rest):
        descriptor = real_open(path, flags, *rest)
        os.fchmod(descriptor, 0o644)
        return descriptor

    monkeypatch.setattr(os, "open", open_to_others)
    assert model_config._key_file_value(reference) == ("unsafe", None)


def test_floats_are_refused_in_request_values(tmp_path):
    text = HEAD + OPENAI + RULE + TEXT_JOB + "[jobs.enrich_text.request]\nchat_template_kwargs = { top = 0.5 }\n"
    assert reasons(load(tmp_path, text)) == [("request_param_invalid", "jobs.enrich_text.request.chat_template_kwargs", None)]
    assert load(tmp_path, text.replace("0.5", "5")).valid


def test_a_refused_text_job_does_not_also_refuse_the_direct_job_for_needing_it(tmp_path):
    text = HEAD + '[jobs.enrich_text]\nuse = ["ghost:m"]\n[jobs.direct_summary]\nuse = ["ghost:m"]\n'
    assert "direct_summary_needs_text_job" not in [e.reason for e in load(tmp_path, text).errors]


def test_reserved_names_are_never_listed_for_serve(tmp_path):
    eff = load(tmp_path, HEAD + OPENAI + RULE + TEXT_JOB, {"STUB_KEY": "k"})
    eff.providers["openai"] = model_config.replace(eff.providers["openai"], key_ref={"env": "MEMORY_OS_DOOR_TOKEN"})
    assert model_config.env_names(eff) == []


def test_a_flag_left_at_zero_is_not_a_legacy_variable_beside_a_file(tmp_path):
    zero = {"MEMORY_OS_RESTRICT_MODEL_ACCESS": "0", "MEMORY_OS_SPEECH_TEXT_AUTO": "0",
            "MEMORY_OS_DIRECT_TERRA_SUMMARY": "0"}
    assert load(tmp_path, HEAD, zero).valid
    assert reasons(load(tmp_path, HEAD, {"MEMORY_OS_SPEECH_TEXT_AUTO": "1"})) == [
        ("legacy_variable_with_file", None, "MEMORY_OS_SPEECH_TEXT_AUTO")]


def test_a_refused_item_has_an_empty_page_limit_not_none(tmp_path):
    roles = roles_for(tmp_path, HEAD + OPENAI + TEXT_JOB + '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\n'
                      f'material = ["text"]\nsources = "listed"\nlisted = [{{ sha256 = "{OTHER}" }}]\n', {"STUB_KEY": "k"})
    assert roles.text_limit(DIGEST) == frozenset() and roles.text_limit(OTHER) is None


def test_the_models_a_rule_lists_filter_requests_at_run_time(tmp_path):
    rule = ('[[egress]]\nto = "openai"\nlayers = ["owner"]\nmaterial = ["text"]\nmodels = ["gpt-6.1-terra"]\n'
            'sources = "all"\nrecorded = "a note"\n')
    decide = model_config.Policy(load(tmp_path, HEAD.replace("synthetic", "owner") + OPENAI + TEXT_JOB + rule)).decide
    assert decide("openai", "text", "gpt-6.1-terra", DIGEST).allowed
    assert not decide("openai", "text", "gpt-6-luna", DIGEST).allowed
    assert not decide("openai", "pages", "gpt-6.1-terra", DIGEST).allowed


def test_the_rules_of_the_upstream_judge_a_forwarding_proxy_at_run_time(tmp_path):
    policy = model_config.Policy(load(tmp_path, two_stubs_config(tmp_path, 9101, 9102)))
    assert policy.decide("stub_a", "pages", "page-model", DIGEST).allowed
    assert not policy.decide("stub_a", "text", "page-model", DIGEST).allowed
    assert policy.decide("stub_b", "text", "text-model", DIGEST).allowed
    assert not policy.decide("stub_b", "pages", "text-model", DIGEST).allowed

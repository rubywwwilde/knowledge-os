"""The models file (SPEC-064): the closed table of reasons, keys by reference, egress and transcript consent at run
time, request parameters, the check command, the direct summary job and the embed job. Invented files and keys only."""

import hashlib
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from memory_os import cli, model_config
from memory_os.door_store import DoorStore
from memory_os.model_roles import ModelConfigRefused, ModelError, ModelRoles
from recording_provider_stub import RecordingProvider

HEAD = 'version = 1\n[instance]\nlayer = "synthetic"\n'
OPENAI = ('[providers.openai]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
          'base_url = "https://api.openai.com/v1"\nkey = { env = "STUB_KEY" }\n')
LOCAL = ('[providers.mac_llm]\nprotocol = "chat-completions"\nlocality = "local"\n'
         'base_url = "http://127.0.0.1:9001/v1"\n')
WHISPER = '[providers.whisper_local]\nprotocol = "whisper-cpp"\nlocality = "local"\nweights = "/Users/USER/w.bin"\n'
EMBEDDER = '[providers.embedder_local]\nprotocol = "sentence-transformers"\nlocality = "local"\nweights = "/Users/USER/e"\n'
RULE = '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text", "pages", "transcripts"]\nsources = "all"\n'
TEXT_JOB = '[jobs.enrich_text]\nuse = ["openai:gpt-6.1-terra"]\n'
DIGEST = "a" * 64
OTHER = "b" * 64


def write(tmp_path, text, mode=0o600, name="models.toml"):
    path = tmp_path / name
    path.write_text(text)
    path.chmod(mode)
    return str(path)


def load(tmp_path, text, env=None, keys="skip", mode=0o600):
    return model_config.load({"KOS_MODELS_CONFIG": write(tmp_path, text, mode), **(env or {})}, keys=keys)


def reasons(eff):
    return [(e.reason, e.config_path, e.variable) for e in eff.errors]


# ---- the closed table of reasons -------------------------------------------------------------------------------

CASES = {
    "unknown_key": ("oops = 1\n" + HEAD, [("unknown_key", "oops", None)]),
    "field_missing_version": ('[instance]\nlayer = "synthetic"\n', [("field_missing", "version", None)]),
    "field_missing_layer": ("version = 1\n", [("field_missing", "instance.layer", None)]),
    "field_type_invalid": ('version = "1"\n[instance]\nlayer = "synthetic"\n', [("field_type_invalid", "version", None)]),
    "config_version_unsupported": ('version = 2\n[instance]\nlayer = "synthetic"\n',
                                   [("config_version_unsupported", "version", None)]),
    "layer_invalid": ('version = 1\n[instance]\nlayer = "mine"\n', [("layer_invalid", "instance.layer", None)]),
    "provider_name_invalid": (HEAD + '[providers.Open-AI]\nprotocol = "chat-completions"\n',
                              [("provider_name_invalid", "providers.?", None)]),
    "protocol_unsupported": (HEAD + '[providers.p]\nprotocol = "grpc"\nlocality = "local"\n',
                             [("protocol_unsupported", "providers.p.protocol", None)]),
    "locality_invalid": (HEAD + '[providers.p]\nprotocol = "whisper-cpp"\nlocality = "near"\nweights = "/a"\n',
                         [("locality_invalid", "providers.p.locality", None)]),
    "field_not_for_protocol": (HEAD + '[providers.p]\nprotocol = "whisper-cpp"\nlocality = "local"\nweights = "/a"\n'
                               'base_url = "http://127.0.0.1:1/v1"\n',
                               [("field_not_for_protocol", "providers.p.base_url", None)]),
    "endpoint_invalid": (HEAD + '[providers.p]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
                         'base_url = "http://example.com/v1"\n', [("endpoint_invalid", "providers.p.base_url", None)]),
    "key_literal_refused": (HEAD + OPENAI.replace('{ env = "STUB_KEY" }', '"sk-invented"'),
                            [("key_literal_refused", "providers.openai.key", None)]),
    "key_reference_invalid_name": (HEAD + OPENAI.replace("STUB_KEY", "MEMORY_OS_TEXT_MODEL"),
                                   [("key_reference_invalid", "providers.openai.key", None)]),
    "key_reference_invalid_shape": (HEAD + OPENAI.replace('{ env = "STUB_KEY" }', '{ env = "A", file = "/x" }'),
                                    [("key_reference_invalid", "providers.openai.key", None)]),
    "job_unknown": (HEAD + "[jobs.summarise]\nuse = []\n", [("job_unknown", "jobs.summarise", None)]),
    "job_not_built": (HEAD + "[jobs.extract_graph]\nuse = []\n", [("job_not_built", "jobs.extract_graph", None)]),
    "use_entry_invalid": (HEAD + OPENAI + '[jobs.enrich_text]\nuse = ["Open AI:m"]\n',
                          [("use_entry_invalid", "jobs.enrich_text.use[0]", None)]),
    "language_invalid": (HEAD + '[jobs.read_pages]\nlanguage = "de"\n', [("language_invalid", "jobs.read_pages.language", None)]),
    "request_param_unknown": (HEAD + OPENAI + RULE + TEXT_JOB + "[jobs.enrich_text.request]\ntemperature = 0\n",
                              [("request_param_unknown", "jobs.enrich_text.request.temperature", None)]),
    "request_param_reserved": (HEAD + OPENAI + RULE + TEXT_JOB + '[jobs.enrich_text.request]\nmodel = "m"\n',
                               [("request_param_reserved", "jobs.enrich_text.request.model", None)]),
    "request_param_invalid": (HEAD + OPENAI + RULE + TEXT_JOB + '[jobs.enrich_text.request]\nreasoning = { effort = "max" }\n',
                              [("request_param_invalid", "jobs.enrich_text.request.reasoning", None)]),
    "egress_rule_invalid_value": (HEAD + OPENAI + '[[egress]]\nto = "openai"\nlayers = ["mine"]\nmaterial = ["text"]\n'
                                  'sources = "all"\n', [("egress_rule_invalid", "egress[0].layers", None)]),
    "local_provider_not_loopback": (HEAD + OPENAI.replace('"cloud"', '"local"').replace(
        'key = { env = "STUB_KEY" }\n', ""), [("local_provider_not_loopback", "providers.openai.base_url", None)]),
    "proxy_without_forwards_to": (HEAD + OPENAI.replace("https://api.openai.com", "http://127.0.0.1:9"),
                                  [("proxy_without_forwards_to", "providers.openai", None)]),
    "forwards_to_invalid": (HEAD + OPENAI.replace("https://api.openai.com", "http://127.0.0.1:9") +
                            'forwards_to = "nowhere"\n', [("forwards_to_invalid", "providers.openai.forwards_to", None)]),
    "key_on_local_provider": (HEAD + LOCAL + 'key = { env = "STUB_KEY" }\n', [("key_on_local_provider", "providers.mac_llm.key", None)]),
    "customer_layer_cloud": (HEAD.replace("synthetic", "customer") + OPENAI, [("customer_layer_cloud", "providers.openai", None)]),
    "customer_layer_rule": (HEAD.replace("synthetic", "owner") + OPENAI + TEXT_JOB +
                            '[[egress]]\nto = "openai"\nlayers = ["owner", "customer"]\nmaterial = ["text"]\n'
                            'models = ["gpt-6.1-terra"]\nsources = "all"\nrecorded = "a note"\n',
                            [("customer_layer_cloud", "egress[0]", None)]),
    "owner_rule_without_models": (HEAD.replace("synthetic", "owner") + OPENAI + TEXT_JOB +
                                  '[[egress]]\nto = "openai"\nlayers = ["owner"]\nmaterial = ["text"]\nsources = "all"\n'
                                  'recorded = "a note"\n', [("field_missing", "egress[0].models", None)]),
    "job_provider_unknown": (HEAD + '[jobs.enrich_text]\nuse = ["ghost:m"]\n', [("job_provider_unknown", "jobs.enrich_text.use[0]", None)]),
    "job_protocol_mismatch": (HEAD + LOCAL + '[jobs.enrich_text]\nuse = ["mac_llm"]\n',
                              [("job_protocol_mismatch", "jobs.enrich_text.use[0]", None)]),
    "job_must_be_local": (HEAD + EMBEDDER.replace('"local"', '"cloud"') + '[jobs.embed]\nuse = ["embedder_local"]\n',
                          [("job_must_be_local", "jobs.embed.use[0]", None)]),
    "fallback_crosses_locality": (HEAD + OPENAI + LOCAL + RULE + '[jobs.enrich_text]\nuse = ["mac_llm:m", "openai:gpt-6.1-terra"]\n',
                                  [("fallback_crosses_locality", "jobs.enrich_text.use", None)]),
    "fallback_not_built": (HEAD + LOCAL + '[providers.second]\nprotocol = "chat-completions"\nlocality = "local"\n'
                           'base_url = "http://127.0.0.1:9101/v1"\n[jobs.enrich_text]\nuse = ["mac_llm:m", "second:m"]\n',
                           [("fallback_not_built", "jobs.enrich_text.use", None)]),
    "same_as_invalid": (HEAD + OPENAI + RULE + TEXT_JOB + '[jobs.read_pages]\nsame_as = "enrich_text"\n',
                        [("same_as_invalid", "jobs.read_pages", None)]),
    "direct_summary_needs_text_job": (HEAD + OPENAI + RULE + '[jobs.direct_summary]\nuse = ["openai:gpt-6-luna"]\n',
                                      [("direct_summary_needs_text_job", "jobs.direct_summary", None)]),
    "egress_rule_to_local_text": (HEAD + LOCAL + '[[egress]]\nto = "mac_llm"\nlayers = ["synthetic"]\nmaterial = ["text"]\n'
                                  'sources = "all"\n', [("egress_rule_invalid", "egress[0].material", None)]),
    "job_without_egress": (HEAD + OPENAI + TEXT_JOB, [("job_without_egress", "jobs.enrich_text.use", None)]),
    "legacy_variable_with_file": (HEAD, [("legacy_variable_with_file", None, "MEMORY_OS_RESTRICT_MODEL_ACCESS")]),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_each_reason_of_the_closed_table(tmp_path, name):
    text, expected = CASES[name]
    env = {"MEMORY_OS_RESTRICT_MODEL_ACCESS": "1"} if name == "legacy_variable_with_file" else {}
    eff = load(tmp_path, text, env)
    assert reasons(eff) == expected
    assert not eff.valid


def test_every_reason_of_the_table_is_exercised_here_or_below():
    covered = {reason for _, expected in CASES.values() for reason, _, _ in expected}
    covered |= {"config_file_unsafe", "config_unreadable", "config_unparsable", "config_file_too_large", "override_invalid",
                "override_provider_unknown", "key_missing", "key_file_unsafe",
                "config_file_missing", "job_layer_not_allowed", "search_rule_invalid", "override_provider_mismatch"}  # in test_model_config_search.py
    assert set(model_config.REASONS) <= covered


def test_the_file_phase_stops_at_its_first_reason(tmp_path):
    unsafe = load(tmp_path, HEAD, mode=0o666)
    assert reasons(unsafe) == [("config_file_unsafe", None, None)]
    link = tmp_path / "link.toml"
    link.symlink_to(write(tmp_path, HEAD))
    assert reasons(model_config.load({"KOS_MODELS_CONFIG": str(link)})) == [("config_file_unsafe", None, None)]
    assert reasons(model_config.load({"KOS_MODELS_CONFIG": str(tmp_path)})) == [("config_file_unsafe", None, None)]
    silent = tmp_path / "silent.toml"
    silent.write_text(HEAD)
    silent.chmod(0)
    if os.geteuid() != 0:
        assert reasons(model_config.load({"KOS_MODELS_CONFIG": str(silent)})) == [("config_unreadable", None, None)]
    bad = load(tmp_path, "version = \n")
    assert [(e.reason, e.line) for e in bad.errors] == [("config_unparsable", 1)]
    binary = tmp_path / "binary.toml"
    binary.write_bytes(b"\xff\xfe")
    binary.chmod(0o600)
    assert reasons(model_config.load({"KOS_MODELS_CONFIG": str(binary)})) == [("config_unparsable", None, None)]


def test_a_missing_file_is_the_no_file_mode(tmp_path):
    eff = model_config.load({"KOS_MODELS_CONFIG": str(tmp_path / "nothing.toml")})
    assert eff.valid and not eff.file_mode and eff.origin == "built_in"


def test_every_reason_of_phases_two_to_four_is_collected_in_order(tmp_path):
    text = (HEAD.replace("synthetic", "mine") + "oops = 1\n" + OPENAI.replace('{ env = "STUB_KEY" }', '"x"'))
    eff = load(tmp_path, text, {"MEMORY_OS_SPEECH_TEXT_AUTO": "1"})
    assert [e.reason for e in eff.errors] == ["unknown_key", "layer_invalid", "key_literal_refused",
                                              "legacy_variable_with_file"]


def test_the_acceptance_sequence_of_the_closed_cases(tmp_path):
    cases = [
        (HEAD + '[providers.p]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "https://x.invalid/v1"\n'
         '[providers.q]\nprotocol = "whisper-cpp"\nweights = "/a"\n', "field_missing"),
    ]
    for text, reason in cases:
        assert load(tmp_path, text).errors[0].reason == reason
    eff = load(tmp_path, HEAD.replace("synthetic", "customer") + LOCAL + OPENAI + TEXT_JOB + RULE)
    assert [e.reason for e in eff.errors] == ["customer_layer_cloud"]
    eff = load(tmp_path, HEAD.replace("synthetic", "customer") + OPENAI)
    assert [e.reason for e in eff.errors] == ["customer_layer_cloud"]


# ---- keys: by environment, by file and by Keychain, never by value --------------------------------------------


def test_the_env_key_is_found_deferred_or_missing(tmp_path):
    text = HEAD + OPENAI + RULE + TEXT_JOB
    assert load(tmp_path, text, {"STUB_KEY": "sk-invented"}, "check").valid
    missing = load(tmp_path, text, {}, "check")
    assert [(e.reason, e.config_path, e.provider, e.job) for e in missing.errors] == [
        ("key_missing", "providers.openai.key", "openai", "enrich_text")]
    deferred = load(tmp_path, text, {}, "defer")
    assert deferred.valid and deferred.key_state["openai"] == ("env", "deferred")
    assert model_config.report(deferred)["env_names"] == ["STUB_KEY"]
    resolved = load(tmp_path, text, {"STUB_KEY": "sk-invented"}, "resolve")
    assert resolved.keys == {"openai": "sk-invented"}


def test_a_key_file_must_be_safe_and_hold_the_variable(tmp_path):
    secret = tmp_path / "keys.env"
    secret.write_text('OTHER=1\nSTUB_KEY="sk-from-file"\nSTUB_KEY=second\nEMPTY=\n')
    secret.chmod(0o600)
    text = HEAD + OPENAI.replace('{ env = "STUB_KEY" }', f'{{ file = "{secret}", var = "STUB_KEY" }}') + RULE + TEXT_JOB
    eff = load(tmp_path, text, keys="resolve")
    assert eff.valid and eff.keys == {"openai": "sk-from-file"} and eff.key_state["openai"][0] == "file"
    secret.chmod(0o644)
    assert [e.reason for e in load(tmp_path, text, keys="check").errors] == ["key_file_unsafe"]
    secret.chmod(0o600)
    for body in ("", "EMPTY=\n", "STUB_KEY=\n"):
        secret.write_text(body)
        assert [e.reason for e in load(tmp_path, text, keys="check").errors] == ["key_missing"]
    secret.unlink()
    assert [e.reason for e in load(tmp_path, text, keys="check").errors] == ["key_missing"]


def test_a_keychain_key_goes_through_the_stubbed_security_call(tmp_path, monkeypatch):
    calls = []

    def fake(arguments):
        calls.append(arguments)
        return (0, b"sk-from-keychain\n") if "-w" in arguments else (0, b"")

    monkeypatch.setattr(model_config, "_security", fake)
    text = HEAD + OPENAI.replace('{ env = "STUB_KEY" }', '{ keychain = { service = "SVC", account = "ACC" } }') + RULE + TEXT_JOB
    check = load(tmp_path, text, keys="check")
    assert check.valid and check.key_state["openai"] == ("keychain", "found") and not check.keys
    assert all("-w" not in arguments for arguments in calls)
    assert load(tmp_path, text, keys="resolve").keys == {"openai": "sk-from-keychain"}
    assert calls[-1][:5] == ["find-generic-password", "-s", "SVC", "-a", "ACC"]
    monkeypatch.setattr(model_config, "_security", lambda arguments: (44, b""))
    assert [e.reason for e in load(tmp_path, text, keys="resolve").errors] == ["key_missing"]


def test_the_security_child_has_a_minimal_environment_and_a_time_limit(monkeypatch):
    seen = {}

    def run(command, **options):
        seen.update(options, command=command)
        return subprocess.CompletedProcess(command, 0, b"x")

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setenv("SECRET_SETTING", "invented")
    assert model_config._security(["find-generic-password"]) == (0, b"x")
    assert seen["command"][0] == "/usr/bin/security" and seen["timeout"] == 5
    assert set(seen["env"]) <= {"PATH", "HOME", "USER"} and seen["env"]["PATH"] == "/usr/bin:/bin"

    def timeout(command, **options):
        raise subprocess.TimeoutExpired(command, 5)

    monkeypatch.setattr(subprocess, "run", timeout)
    assert model_config._security([])[0] != 0


def test_the_check_prints_no_key_path_account_weights_or_address(tmp_path, capsys, monkeypatch):
    secret = tmp_path / "secret-keys.env"
    secret.write_text("PROXY=invented-secret-value\n")
    secret.chmod(0o600)
    weights = tmp_path / "weights-dir"
    weights.mkdir()
    text = (HEAD + OPENAI.replace('{ env = "STUB_KEY" }', f'{{ file = "{secret}", var = "PROXY" }}') +
            WHISPER.replace("/Users/USER/w.bin", str(weights)) + RULE + TEXT_JOB + '[jobs.recognize_speech]\nuse = ["whisper_local"]\n')
    path = write(tmp_path, text)
    monkeypatch.delenv("KOS_MODELS_CONFIG", raising=False)
    for flags in ([], ["--json"]):
        assert cli.main(["config", "check", "--config", path, *flags]) == 0
        out = capsys.readouterr().out
        for forbidden in ("invented-secret-value", "secret-keys", str(weights), "api.openai.com", str(tmp_path)):
            assert forbidden not in out


def test_the_check_says_key_state_in_words_and_json(tmp_path, capsys, monkeypatch):
    path = write(tmp_path, HEAD + OPENAI + RULE + TEXT_JOB + WHISPER + '[jobs.recognize_speech]\nuse = ["whisper_local"]\n')
    monkeypatch.delenv("STUB_KEY", raising=False)
    assert cli.main(["config", "check", "--config", path, "--json"]) == 2
    answer = json.loads(capsys.readouterr().out)
    assert answer["valid"] is False and answer["errors"] == [
        {"reason": "key_missing", "path": "providers.openai.key", "variable": None, "line": None}]
    row = next(r for r in answer["jobs"] if r["job"] == "enrich_text")
    assert (row["key_source"], row["key"], row["egress"]) == ("env", "missing", "all")
    assert next(r for r in answer["jobs"] if r["job"] == "recognize_speech")["weights"] == "missing"
    assert cli.main(["config", "check", "--config", path, "--defer-env-keys"]) == 0
    words = capsys.readouterr().out
    assert "key from env: deferred" in words and "stays here" in words
    monkeypatch.setenv("STUB_KEY", "sk-invented")
    assert cli.main(["config", "check", "--config", path, "--json"]) == 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["valid"] and answer["models"] == ["gpt-6.1-terra"] and answer["models_configured"] is True
    assert answer["env_names"] == ["STUB_KEY"] and answer["nothing_leaves"] is False
    assert answer["leaves"] == [{"to": "openai", "layers": ["synthetic"], "models": None, "sources": "all",
                                 "listed": None, "recorded": None, "material": ["text", "pages", "transcripts"]}]
    assert answer["config_sha256"] == hashlib.sha256(Path(path).read_bytes()).hexdigest()
    assert answer["layer"] == "synthetic" and answer["origin"] == "file"


def test_nothing_leaves_and_consents_for_the_customer_layer(tmp_path, capsys, monkeypatch):
    text = (HEAD.replace("synthetic", "customer") + LOCAL + WHISPER + EMBEDDER +
            '[jobs.enrich_text]\nuse = ["mac_llm:m"]\n[jobs.recognize_speech]\nuse = ["whisper_local"]\n'
            '[jobs.embed]\nuse = ["embedder_local"]\n'
            f'[[egress]]\nto = "mac_llm"\nlayers = ["customer"]\nmaterial = ["transcripts"]\nsources = "listed"\n'
            f'listed = [{{ sha256 = "{DIGEST}" }}]\nrecorded = "a note"\n')
    path = write(tmp_path, text)
    assert cli.main(["config", "check", "--config", path]) == 0
    assert "Nothing leaves this Mac." in capsys.readouterr().out
    assert cli.main(["config", "check", "--config", path, "--json"]) == 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["nothing_leaves"] is True and answer["leaves"] == []
    assert answer["consents"] == [{"to": "mac_llm", "layers": ["customer"], "models": None, "sources": "listed",
                                   "listed": 1, "recorded": "a note"}]
    assert next(r for r in answer["jobs"] if r["job"] == "embed")["weights"] == "missing"
    assert next(r for r in answer["jobs"] if r["job"] == "summarize_speech")["same_as"] == "enrich_text"


def test_the_owner_layer_lists_models_sources_and_where_consent_is_recorded(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("STUB_KEY", "sk-invented")
    rule = ('[[egress]]\nto = "openai"\nlayers = ["owner"]\nmaterial = ["text"]\nmodels = ["gpt-6.1-terra"]\n'
            f'sources = "listed"\nlisted = [{{ sha256 = "{DIGEST}", pages = [1, 3] }}]\nrecorded = "the consent note"\n')
    path = write(tmp_path, HEAD.replace("synthetic", "owner") + OPENAI + TEXT_JOB + rule)
    assert cli.main(["config", "check", "--config", path, "--json"]) == 0
    answer = json.loads(capsys.readouterr().out)
    row = next(r for r in answer["jobs"] if r["job"] == "enrich_text")
    assert (row["egress"], row["listed"]) == ("listed", 1)
    assert answer["leaves"][0]["models"] == ["gpt-6.1-terra"] and answer["leaves"][0]["recorded"] == "the consent note"


# ---- overrides from the environment ----------------------------------------------------------------------------


def test_an_override_is_logged_as_env_and_cannot_widen_what_leaves(tmp_path):
    other = ('[providers.other_cloud]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
             'base_url = "https://example.invalid/v1"\nkey = { env = "STUB_KEY" }\n')
    text = HEAD + OPENAI + other + RULE + TEXT_JOB
    ok = load(tmp_path, text, {"MEMORY_OS_TEXT_MODEL": "gpt-6-luna", "MEMORY_OS_TEXT_ENDPOINT": "https://api.openai.com/v1"})
    assert ok.valid and ok.jobs["enrich_text"].model == "gpt-6-luna" and ok.jobs["enrich_text"].origin == "env"
    assert ok.overrides == ["MEMORY_OS_TEXT_MODEL", "MEMORY_OS_TEXT_ENDPOINT"] and ok.override_jobs == 1
    wide = load(tmp_path, text, {"MEMORY_OS_TEXT_MODEL": "m", "MEMORY_OS_TEXT_ENDPOINT": "https://example.invalid/v1"})
    assert reasons(wide) == [("job_without_egress", "jobs.enrich_text.use", None)]
    unknown = load(tmp_path, text, {"MEMORY_OS_TEXT_MODEL": "m", "MEMORY_OS_TEXT_ENDPOINT": "https://unknown.invalid/v1"})
    assert reasons(unknown) == [("override_provider_unknown", None, "MEMORY_OS_TEXT_ENDPOINT")]
    half = load(tmp_path, text, {"MEMORY_OS_TEXT_MODEL": "m"})
    assert reasons(half) == [("override_invalid", None, "MEMORY_OS_TEXT_ENDPOINT")]
    owner = HEAD.replace("synthetic", "owner") + OPENAI + TEXT_JOB + (
        '[[egress]]\nto = "openai"\nlayers = ["owner"]\nmaterial = ["text"]\nmodels = ["gpt-6.1-terra"]\n'
        'sources = "all"\nrecorded = "a note"\n')
    narrow = load(tmp_path, owner, {"MEMORY_OS_TEXT_MODEL": "gpt-6-luna", "MEMORY_OS_TEXT_ENDPOINT": "https://api.openai.com/v1"})
    assert reasons(narrow) == [("job_without_egress", "jobs.enrich_text.use", None)]
    for variable in ("MEMORY_OS_RESTRICT_MODEL_ACCESS", "MEMORY_OS_SPEECH_TEXT_AUTO"):
        assert reasons(load(tmp_path, text, {variable: "1"})) == [("legacy_variable_with_file", None, variable)]
    assert reasons(load(tmp_path, text, {"MEMORY_OS_VISUAL_LANGUAGE": "de"})) == [
        ("override_invalid", None, "MEMORY_OS_VISUAL_LANGUAGE")]
    assert reasons(load(tmp_path, text, {"MEMORY_OS_WHISPER_GPU": "yes"})) == [
        ("override_invalid", None, "MEMORY_OS_WHISPER_GPU")]


def test_whisper_and_embed_overrides_make_local_providers(tmp_path):
    eff = load(tmp_path, HEAD, {"MEMORY_OS_WHISPER_MODEL": "/Users/USER/w.bin", "MEMORY_OS_WHISPER_GPU": "1",
                                "SEARCH_EMBEDDING_MODEL": "/Users/USER/e"})
    assert eff.valid and eff.providers["env_whisper"].gpu is True and eff.providers["env_embed"].weights == "/Users/USER/e"
    assert eff.jobs["recognize_speech"].origin == "env" and eff.overrides.count("SEARCH_EMBEDDING_MODEL") == 1


# ---- the no-file mode -------------------------------------------------------------------------------------------


def test_the_no_file_mode_describes_today_s_variables():
    env = {"MEMORY_OS_TEXT_MODEL": "gpt-6.1-terra", "MEMORY_OS_TEXT_ENDPOINT": "https://api.openai.com/v1",
           "OPENAI_API_KEY": "sk-invented"}
    eff = model_config.load(env, keys="resolve")
    assert eff.origin == "env" and eff.config_sha256 is None and not eff.errors
    job = eff.jobs["enrich_text"]
    assert (job.provider, job.origin) == ("legacy_text", "env")
    assert eff.providers["legacy_text"].locality == "undeclared"
    assert model_config.egress_summary(eff, job) == ("unrestricted", None)
    assert model_config.env_names(eff) == ["OPENAI_API_KEY"]
    assert eff.jobs["direct_summary"].state == "off"
    mismatch = model_config.load({**env, "MEMORY_OS_TEXT_MODEL": "gpt-6-luna", "MEMORY_OS_DIRECT_TERRA_SUMMARY": "1"})
    assert (mismatch.jobs["direct_summary"].state, mismatch.jobs["direct_summary"].reason) == (
        "not_configured", "legacy_pair_mismatch")
    nothing = model_config.load({})
    assert nothing.origin == "built_in" and not nothing.configured()
    assert model_config.report(nothing)["nothing_leaves"] is True


def test_the_host_check_of_the_no_file_mode_needs_no_key_and_lists_the_name(capsys, monkeypatch):
    for name in ("KOS_MODELS_CONFIG", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("MEMORY_OS_TEXT_MODEL", "gpt-6.1-terra")
    monkeypatch.setenv("MEMORY_OS_TEXT_ENDPOINT", "https://api.openai.com/v1")
    assert cli.main(["config", "check", "--json", "--defer-env-keys"]) == 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["valid"] and answer["env_names"] == ["OPENAI_API_KEY"] and answer["models"] == ["gpt-6.1-terra"]
    assert answer["models_configured"] is True and answer["origin"] == "env" and answer["config_sha256"] is None
    assert cli.main(["config", "check", "--json"]) == 2   # without the deferral the key itself is needed
    assert json.loads(capsys.readouterr().out)["errors"][0]["reason"] == "override_invalid"


def test_no_file_refusals_exit_with_the_model_configuration_status(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("MEMORY_OS_DOOR_TOKEN", "t" * 40)
    monkeypatch.delenv("KOS_MODELS_CONFIG", raising=False)
    monkeypatch.setenv("MEMORY_OS_TEXT_MODEL", "only-half")
    (tmp_path / "instance").mkdir()
    caplog.set_level(logging.INFO)
    assert cli.main(["serve", "--instance", str(tmp_path / "instance")]) == 6
    assert any("MODEL_CONFIG_REFUSED" in m and "override_invalid" in m for m in caplog.messages)
    assert any("START_REFUSED" in m and "invalid_model_config" in m and "status=6" in m for m in caplog.messages)


def test_serve_refuses_with_status_six_for_a_file_reason_and_a_missing_key(tmp_path, monkeypatch, caplog):
    monkeypatch.setenv("MEMORY_OS_DOOR_TOKEN", "t" * 40)
    monkeypatch.delenv("STUB_KEY", raising=False)
    (tmp_path / "instance").mkdir()
    caplog.set_level(logging.INFO)
    for text, reason in ((HEAD.replace("synthetic", "x"), "layer_invalid"), (HEAD + OPENAI + RULE + TEXT_JOB, "key_missing")):
        caplog.clear()
        monkeypatch.setenv("KOS_MODELS_CONFIG", write(tmp_path, text))
        assert cli.main(["serve", "--instance", str(tmp_path / "instance")]) == 6
        assert any("MODEL_CONFIG_REFUSED" in m and f"reason={reason}" in m for m in caplog.messages)
        assert any("START_REFUSED" in m and "status=6" in m for m in caplog.messages)


# ---- the embed job -----------------------------------------------------------------------------------------------


def test_embed_job_answers_and_never_raises(tmp_path, monkeypatch):
    weights = tmp_path / "e"
    weights.mkdir()
    text = HEAD + EMBEDDER.replace("/Users/USER/e", str(weights)) + '[jobs.embed]\nuse = ["embedder_local"]\n'
    path = write(tmp_path, text)
    assert model_config.embed_job({"KOS_MODELS_CONFIG": path}) == {
        "provider": "embedder_local", "protocol": "sentence-transformers", "weights": str(weights), "origin": "file",
        "locality": "local"}
    assert model_config.embed_job({"KOS_MODELS_CONFIG": path, "SEARCH_EMBEDDING_MODEL": "/x"})["origin"] == "env"
    assert model_config.embed_job({}) == {"refused": "model_not_configured"}
    assert model_config.embed_job({"SEARCH_EMBEDDING_MODEL": "/x"})["provider"] == "env_embed"
    for hostile in ({"KOS_MODELS_CONFIG": str(tmp_path)}, {"KOS_MODELS_CONFIG": "\x00"}, {"KOS_MODELS_CONFIG": 7}, None):
        answer = model_config.embed_job(hostile)
        assert set(answer) == {"refused"}


def test_the_embed_probe_runs_isolated_with_the_expected_answers(tmp_path):
    root = Path(__file__).resolve().parents[1]
    done = subprocess.run([sys.executable, "-I", str(root / "scenarios" / "embed_job_probe.py"), str(tmp_path / "work")],
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    lines = [json.loads(line) for line in done.stdout.splitlines()]
    answers = {(line["case"], line["call"]): line["answer"] for line in lines if "call" in line and "answer" in line}
    assert not [line for line in lines if "raised" in line]
    embed = {case: answer for (case, call), answer in answers.items() if call == "embed_job"}
    rerank = {case: answer for (case, call), answer in answers.items() if call == "rerank_job"}
    assert embed["job"]["origin"] == "file" and embed["env_override"]["origin"] == "env"
    assert embed["weights_missing"]["weights"] is True and embed["cloud_rerank"] == {"refused": "job_must_be_local"}
    assert [embed[c] for c in ("no_embed_job", "literal_key", "unknown_key_first", "unsafe_file", "no_file",
                               "no_file_invalid_chat_pair")] == [
        {"refused": "model_not_configured"}, {"refused": "key_literal_refused"}, {"refused": "unknown_key"},
        {"refused": "config_file_unsafe"}, {"refused": "model_not_configured"}, {"refused": "model_not_configured"}]
    assert rerank["local_rerank"]["origin"] == "file" and rerank["local_rerank_env"]["origin"] == "env"
    assert rerank["local_rerank_weights_missing"]["weights"] is True and rerank["job"] == {"refused": "model_not_configured"}
    assert embed["openrouter"]["request"] == {"dimensions": 1024} and rerank["openrouter"]["request"] is None
    assert [embed[c]["refused"] for c in ("openrouter_owner", "openrouter_listed_rule", "openrouter_rule_without_transcripts",
                                          "openrouter_env_override", "openrouter_top_n", "openrouter_env_key")] == [
        "job_layer_not_allowed", "search_rule_invalid", "search_rule_invalid", "override_provider_mismatch",
        "request_param_reserved", "key_reference_invalid"]
    keys = [line for line in lines if str(line.get("call", "")).startswith("resolve_key")]
    assert all(line["answer"] == {"key": "present"} and line["repr"] == line["str"] == "<key>" for line in keys[:2])
    assert keys[-1]["answer"] == {"refused": "unknown_key"}
    assert "invented-key" not in done.stdout
    assert lines[-1]["imports_outside_standard_library"] == [] and lines[-1]["package_modules_loaded"] == []


# ---- the example file --------------------------------------------------------------------------------------------


def test_the_example_holds_no_secret_and_is_valid_apart_from_its_placeholder_keys(tmp_path, capsys, monkeypatch):
    source = Path(__file__).resolve().parents[3] / "docs" / "models.example.toml"
    text = source.read_text()
    path = write(tmp_path, text)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert cli.main(["config", "check", "--config", path, "--json"]) == 2
    answer = json.loads(capsys.readouterr().out)
    assert {error["reason"] for error in answer["errors"]} == {"key_missing"}
    weights = {row["job"]: row["weights"] for row in answer["jobs"] if row["weights"]}
    assert weights == {"recognize_speech": "missing"}   # search runs on the cloud provider; local runtimes are in comments
    # Generic rules: no secret-looking string, no absolute path but the placeholder, no host but public API hosts
    # and loopback.
    assert "sk-" not in text and not re.search(r"\b[A-Za-z0-9_]{32,}\b", text)
    paths = re.findall(r'"(/[^"\s]*)"', text)
    assert paths and all(path.startswith("/Users/USER/") for path in paths)
    assert not re.search(r"/Users/(?!USER/)|/home/", text)
    hosts = {line.split("//")[1].split("/")[0].split(":")[0] for line in text.splitlines()
             if "base_url" in line and "//" in line}
    assert hosts <= {"api.openai.com", "openrouter.ai", "127.0.0.1"}
    for section in ("[instance]", "[providers.", "[jobs.read_pages]", "[jobs.enrich_text.request]", "[[egress]]",
                    "[jobs.direct_summary]", "[jobs.recognize_speech]", "[jobs.embed]", "[jobs.rerank]", "keychain", "forwards_to",
                    'protocol = ["chat-completions", "embeddings", "rerank"]', "queries", "sentence-transformers"):
        assert section in text


# ---- roles: keys per provider, request parameters, egress and consent at run time ------------------------------


def roles_for(tmp_path, text, env=None, keys=None):
    environment = {"KOS_MODELS_CONFIG": write(tmp_path, text), **(env or {})}
    return ModelRoles.from_env(environment)


def two_stubs_config(tmp_path, a, b, *, text_request="", text_on="stub_b"):
    secret = tmp_path / "b.env"
    secret.write_text("KEY_B=invented-b\n")
    secret.chmod(0o600)

    def proxy(name, port, upstream, key):
        return (f'[providers.{name}]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
                f'base_url = "http://127.0.0.1:{port}/v1"\nforwards_to = "{upstream}"\nkey = {key}\n')

    def upstream(name):
        return (f'[providers.{name}]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
                f'base_url = "https://{name}.invalid/v1"\n')

    return (HEAD + proxy("stub_a", a, "upstream_a", '{ env = "KEY_A" }') +
            proxy("stub_b", b, "upstream_b", f'{{ file = "{secret}", var = "KEY_B" }}') +
            upstream("upstream_a") + upstream("upstream_b") +
            '[jobs.read_pages]\nuse = ["stub_a:page-model"]\n'
            f'[jobs.enrich_text]\nuse = ["{text_on}:text-model"]\n{text_request}'
            '[[egress]]\nto = "upstream_a"\nlayers = ["synthetic"]\nmaterial = ["pages"]\nsources = "all"\n'
            '[[egress]]\nto = "upstream_b"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n')


def test_each_key_goes_only_to_its_own_provider_and_request_parameters_to_their_own_job(tmp_path):
    a, b = RecordingProvider().start(), RecordingProvider().start()
    try:
        request = ('[jobs.enrich_text.request]\nreasoning = { enabled = false }\n'
                   'provider = { order = ["x"], allow_fallbacks = false }\n')
        port_a, port_b = a.server.server_port, b.server.server_port
        roles = roles_for(tmp_path, two_stubs_config(tmp_path, port_a, port_b, text_request=request),
                          {"KEY_A": "invented-a"})
        assert roles.page_role.key == "invented-a" and roles.text_role.key == "invented-b"
        for role in (roles.page_role, roles.text_role):
            with pytest.raises(ModelError):
                role.ask("s", "u", {"type": "object"}, 5)
        assert [r["keys"] for r in a.records] == [["messages", "model", "response_format"]]
        assert [r["keys"] for r in b.records] == [["messages", "model", "provider", "reasoning", "response_format"]]
        assert b.records[0]["extra"] == {"provider": '{"allow_fallbacks":false,"order":["x"]}',
                                         "reasoning": '{"enabled":false}'}
        assert a.records[0]["authorization_sha256"] == hashlib.sha256(b"Bearer invented-a").hexdigest()
        assert b.records[0]["authorization_sha256"] == hashlib.sha256(b"Bearer invented-b").hexdigest()
    finally:
        a.stop()
        b.stop()


def test_a_local_provider_sends_no_authorization_header(tmp_path):
    b = RecordingProvider().start()
    try:
        port = b.server.server_port
        text = (HEAD + f'[providers.mac_llm]\nprotocol = "chat-completions"\nlocality = "local"\n'
                f'base_url = "http://127.0.0.1:{port}/v1"\n[jobs.enrich_text]\nuse = ["mac_llm:m"]\n')
        roles = roles_for(tmp_path, text)
        with pytest.raises(ModelError):
            roles.text_role.ask("s", "u", {"type": "object"}, 5)
        assert b.records[0]["authorization_sha256"] == "none"
    finally:
        b.stop()


def test_the_pipeline_keys_of_the_body_cannot_be_replaced_by_request_parameters(tmp_path, monkeypatch):
    seen = []

    def run(command, *, input, **options):
        seen.append(json.loads(input))
        return subprocess.CompletedProcess(command, 0, json.dumps({"content": "{}"}).encode())

    monkeypatch.setattr(subprocess, "run", run)
    from memory_os.model_roles import Role
    role = Role("m", "http://127.0.0.1:1/v1", "", {"reasoning": {"enabled": False}, "model": "evil"})
    role.ask("s", "u", {"type": "object"}, 5)
    payload = seen[0]["payload"]
    assert payload["model"] == "m" and payload["reasoning"] == {"enabled": False}


def test_egress_decisions_for_pages_text_and_transcripts(tmp_path):
    a, b = 1111, 2222
    config = two_stubs_config(tmp_path, a, b)
    config = config.replace('material = ["text"]\nsources = "all"\n', 'material = ["text"]\nsources = "listed"\n'
                            f'listed = [{{ sha256 = "{DIGEST}", pages = [2] }}, {{ sha256 = "{OTHER}" }}]\n')
    config = config.replace('material = ["pages"]\nsources = "all"\n', 'material = ["pages"]\nsources = "listed"\n'
                            f'listed = [{{ sha256 = "{DIGEST}", pages = [1] }}]\n')
    roles = roles_for(tmp_path, config, {"KEY_A": "invented-a"})
    assert roles.page_refusal(DIGEST, 1, "page") is None
    assert roles.page_refusal(DIGEST, 3, "page") == "egress_not_allowed"
    assert roles.page_refusal(OTHER, 1, "page") == "egress_not_allowed"
    assert roles.text_limit(DIGEST) == frozenset({2}) and roles.text_limit(OTHER) is None
    assert roles.text_allowed(DIGEST, "pdf") and not roles.text_allowed(DIGEST, "html")
    assert not roles.text_allowed("c" * 64, "pdf")
    with pytest.raises(ModelError, match="egress_not_allowed"):
        roles.authorized_text_role("c" * 64)
    reader = roles.page_reader(DIGEST)
    with pytest.raises(ModelError, match="egress_not_allowed"):
        reader(3, b"png", "scan")


def test_transcripts_reach_a_model_only_through_a_rule_that_names_them(tmp_path):
    base = HEAD + OPENAI + TEXT_JOB + '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'
    roles = roles_for(tmp_path, base, {"STUB_KEY": "k"})
    assert roles.speech_role is not None
    with pytest.raises(ModelError, match="speech_text_not_authorized"):
        roles.authorized_speech_role(DIGEST)
    effective = roles.effective
    assert effective.jobs["summarize_speech"].state == "not_configured"
    assert effective.jobs["summarize_speech"].reason == "speech_text_not_authorized"
    listed = base + (f'[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["transcripts"]\n'
                     f'sources = "listed"\nlisted = [{{ sha256 = "{DIGEST}" }}]\n')
    roles = roles_for(tmp_path, listed, {"STUB_KEY": "k"})
    role, recipient = roles.authorized_speech_role(DIGEST)
    assert role.name == "gpt-6.1-terra" and recipient["model"] == "gpt-6.1-terra"
    with pytest.raises(ModelError, match="speech_text_not_authorized"):
        roles.authorized_speech_role(OTHER)
    assert roles.effective.jobs["summarize_speech"].same_as == "enrich_text"


def test_a_transcript_rule_to_a_local_provider_may_name_the_customer_layer(tmp_path):
    text = (HEAD.replace("synthetic", "customer") + LOCAL + '[jobs.enrich_text]\nuse = ["mac_llm:m"]\n')
    roles = roles_for(tmp_path, text)
    with pytest.raises(ModelError, match="speech_text_not_authorized"):
        roles.authorized_speech_role(DIGEST)
    consent = text + (f'[[egress]]\nto = "mac_llm"\nlayers = ["customer"]\nmaterial = ["transcripts"]\n'
                      f'sources = "listed"\nlisted = [{{ sha256 = "{DIGEST}" }}]\n')
    roles = roles_for(tmp_path, consent)
    assert roles.authorized_speech_role(DIGEST)[0].name == "m"
    assert roles.page_role is None


def test_from_env_raises_one_refusal_with_every_reason(tmp_path):
    with pytest.raises(ModelConfigRefused) as caught:
        roles_for(tmp_path, HEAD.replace("synthetic", "x") + "oops = 1\n")
    assert str(caught.value) == "invalid_model_config"
    assert [r.reason for r in caught.value.reasons] == ["unknown_key", "layer_invalid"]


# ---- the direct summary as a job ---------------------------------------------------------------------------------


def test_the_direct_summary_follows_its_own_job_and_its_egress(tmp_path):
    base = (HEAD + OPENAI + TEXT_JOB + '[jobs.direct_summary]\nuse = ["openai:gpt-6-luna"]\n' +
            '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "listed"\n'
            f'listed = [{{ sha256 = "{DIGEST}" }}]\n')
    roles = roles_for(tmp_path, base, {"STUB_KEY": "k"})
    assert roles.direct_terra_configured and roles.direct_summary_role.name == "gpt-6-luna"
    assert roles.direct_allowed(DIGEST) and not roles.direct_allowed(OTHER)
    assert roles.authorized_direct_role(DIGEST).name == "gpt-6-luna"
    with pytest.raises(ModelError, match="egress_not_allowed"):
        roles.authorized_direct_role(OTHER)
    off = roles_for(tmp_path, base.replace('use = ["openai:gpt-6-luna"]', "use = []"), {"STUB_KEY": "k"})
    assert not off.direct_terra_configured and off.effective.jobs["direct_summary"].state == "off"


# ---- jobs not run: the ledger, the log and the stored stage ------------------------------------------------------


def test_the_ledger_counts_units_by_reason_and_ignores_pictures_never_due():
    from memory_os import not_run

    not_run.note_not_run("model_not_configured")   # outside a block: nothing happens
    with not_run.collecting() as ledger:
        for reason in ("model_not_configured", "model_not_configured", "egress_not_allowed", "picture_decorative",
                       "model_abstained", "none"):
            not_run.note_not_run(reason)
    assert not_run.entries(ledger) == [
        {"job": "read_pages", "reason": "model_not_configured", "units": 2},
        {"job": "read_pages", "reason": "egress_not_allowed", "units": 1}]


def test_the_store_migrates_from_schema_six_and_keeps_jobs_not_run(tmp_path, caplog):
    instance = tmp_path / "instance"
    instance.mkdir()
    DoorStore(instance).close()
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db:
        db.execute("ALTER TABLE items DROP COLUMN convert_jobs_not_run")
        db.execute("PRAGMA user_version = 6")
        db.commit()
    caplog.set_level(logging.INFO)
    store = DoorStore(instance, "migration-test")
    store.close()
    assert any("MIGRATION_STARTED" in m and "from_version=6" in m for m in caplog.messages)
    assert any("MIGRATION_FINISHED" in m and "to_version=7" in m for m in caplog.messages)
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 7
        assert "convert_jobs_not_run" in {row[1] for row in db.execute("PRAGMA table_info(items)")}


def pdf_with_two_unread_scans():
    from test_pdf_routes import HIDDEN, IMAGE, fixture_pdf, text

    return fixture_pdf([text(HIDDEN, mode=3) + b" " + IMAGE, text(b"Native sentence about a fictional spring."),
                        text(HIDDEN, mode=3) + b" " + IMAGE])


def run_door(tmp_path, roles, content, **hints):
    from test_door import make_source
    from test_door_models import running

    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, content=content)
    with running(instance, roles) as door:
        reply = door.submit(str(source), 20, "jobs-not-run", **hints)
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db:
        db.row_factory = sqlite3.Row
        row = db.execute("SELECT * FROM items WHERE sha256 = ?", (digest,)).fetchone()
    return reply, row, digest


def test_a_pdf_with_unread_scans_says_which_job_did_not_run_in_the_log_the_stage_and_the_store(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    text = HEAD + LOCAL + '[jobs.enrich_text]\nuse = ["mac_llm:m"]\n'
    roles = roles_for(tmp_path, text)
    reply, row, digest = run_door(tmp_path, roles, pdf_with_two_unread_scans())
    assert reply["stages"]["convert"]["jobs_not_run"] == [
        {"job": "read_pages", "reason": "model_not_configured", "units": 2}]
    assert json.loads(row["convert_jobs_not_run"]) == reply["stages"]["convert"]["jobs_not_run"]
    assert any("[MODEL_JOB_NOT_RUN]" in m and "job=read_pages" in m and "reason=model_not_configured" in m
               and f"sha256={digest}" in m and "units=2" in m for m in caplog.messages)
    assert any("[MODEL_CONFIG_LOADED]" in m and "origin=file" in m for m in caplog.messages)
    assert any("[MODEL_JOB_NOT_CONFIGURED]" in m and "job=read_pages" in m for m in caplog.messages)


def test_a_pdf_with_every_page_read_has_no_jobs_not_run(tmp_path):
    from test_door import make_source
    from test_reader import SENTENCE, pdf

    roles = roles_for(tmp_path, HEAD + LOCAL + '[jobs.enrich_text]\nuse = ["mac_llm:m"]\n')
    reply, row, _ = run_door(tmp_path, roles, pdf(SENTENCE))
    assert "jobs_not_run" not in reply["stages"]["convert"] and row["convert_jobs_not_run"] is None
    del make_source


def test_a_page_the_rules_do_not_list_is_counted_egress_not_allowed(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    provider = RecordingProvider().start()
    try:
        port = provider.server.server_port
        content = pdf_with_two_unread_scans()
        digest = hashlib.sha256(content).hexdigest()
        text = (HEAD + f'[providers.stub_a]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
                f'base_url = "http://127.0.0.1:{port}/v1"\nforwards_to = "upstream"\n'
                '[providers.upstream]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "https://up.invalid/v1"\n'
                '[jobs.read_pages]\nuse = ["stub_a:page-model"]\n'
                f'[[egress]]\nto = "upstream"\nlayers = ["synthetic"]\nmaterial = ["pages"]\nsources = "listed"\n'
                f'listed = [{{ sha256 = "{digest}", pages = [1] }}]\n')
        reply, row, _ = run_door(tmp_path, roles_for(tmp_path, text), content)
        entries = {e["reason"]: e["units"] for e in reply["stages"]["convert"]["jobs_not_run"]}
        assert entries["egress_not_allowed"] == 1
        assert len(provider.records) == 1          # only the listed page was ever sent
        assert any("[MODEL_JOB_NOT_RUN]" in m and "reason=egress_not_allowed" in m and "units=1" in m
                   for m in caplog.messages)
    finally:
        provider.stop()


def test_a_description_the_rules_refuse_is_skipped_once_and_logged(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    text = (HEAD + OPENAI + TEXT_JOB + '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\n'
            f'sources = "listed"\nlisted = [{{ sha256 = "{OTHER}" }}]\n')
    roles = roles_for(tmp_path, text, {"STUB_KEY": "k"})
    content = b"# Heading\n\nA fictional paragraph about a spring.\n"
    reply, row, digest = run_door(tmp_path, roles, content, format="text",
                                  expected_sha256=hashlib.sha256(content).hexdigest())
    assert row["describe"] == "skipped" and row["describe_reason"] == "egress_not_allowed"
    assert any("[MODEL_JOB_NOT_RUN]" in m and "job=enrich_text" in m and "reason=egress_not_allowed" in m
               for m in caplog.messages)
    assert not any("SECTION_MODEL_REQUEST" in m for m in caplog.messages)
    assert digest

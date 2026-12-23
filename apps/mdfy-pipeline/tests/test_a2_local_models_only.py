"""SPEC-327 B1: `KOS_LOCAL_MODELS_ONLY=1` refuses every cloud recipient in the one loader, whether a job uses it or not, before any key is
read; local work goes on. Invented files and keys only."""

import os

import pytest

from memory_os import model_config
from test_model_config import HEAD, LOCAL, OPENAI, RULE, WHISPER, write

ON = {"KOS_LOCAL_MODELS_ONLY": "1"}
PROXY = ('[providers.proxy]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "http://127.0.0.1:9/v1"\n'
         'forwards_to = "openai"\n')
LOCAL_KEYED = ('[providers.mac_llm]\nprotocol = ["chat-completions", "messages"]\nlocality = "local"\n'
               'base_url = "http://127.0.0.1:9001/v1"\nkey = { file = "KEYFILE", var = "LOCAL_KEY" }\n')
LOCAL_FILE = (HEAD.replace("synthetic", "owner") + LOCAL_KEYED + '[jobs.read_pages]\nuse = ["mac_llm:m-local"]\n'
              '[jobs.harness_generate]\nuse = ["mac_llm:m-local"]\n[jobs.harness_review]\nuse = ["mac_llm:m-local"]\n'
              '[jobs.extract_graph]\nuse = ["mac_llm:m-local"]\n[jobs.extract_graph_harness]\nuse = ["mac_llm:m-local"]\n'
              '[jobs.answer]\nuse = ["mac_llm:m-local"]\n')


def keyed(tmp_path, text):
    path = tmp_path / "keys.env"
    path.write_text("LOCAL_KEY=" + "k" * 8 + "\n")
    path.chmod(0o600)
    return text.replace("KEYFILE", str(path))


def load(tmp_path, text, env=None, keys="resolve"):
    text = keyed(tmp_path, text)
    return model_config.load({"KOS_MODELS_CONFIG": write(tmp_path, text), **(env or {})}, keys=keys)


def reasons(eff):
    return [(e.reason, e.config_path, e.variable, e.provider) for e in eff.errors]


@pytest.fixture(autouse=True)
def no_ambient(monkeypatch):
    monkeypatch.delenv("KOS_LOCAL_MODELS_ONLY", raising=False)


CLOUD_FILES = {
    "used": HEAD + OPENAI + RULE + '[jobs.harness_generate]\nuse = ["openai:gpt-6.1-terra"]\n',
    "unused": HEAD + OPENAI + LOCAL + '[jobs.harness_generate]\nuse = ["mac_llm:m-local"]\n',
    "behind_a_proxy": HEAD + OPENAI + PROXY + RULE.replace('"synthetic"', '"synthetic"') + '[jobs.harness_generate]\nuse = ["proxy:m-one"]\n',
}


@pytest.mark.parametrize("name", sorted(CLOUD_FILES))
def test_a_cloud_provider_is_refused_whether_used_or_not_and_no_key_is_read(tmp_path, monkeypatch, name):
    monkeypatch.setattr(model_config, "_resolve_keys", lambda *a, **k: pytest.fail("a key was read"))
    eff = load(tmp_path, CLOUD_FILES[name], {**ON, "STUB_KEY": "k" * 8})
    assert eff.errors and ("cloud_forbidden" in [e.reason for e in eff.errors]), reasons(eff)
    assert any(e.reason == "cloud_forbidden" and e.provider in ("openai", "proxy") for e in eff.errors)


def test_without_the_setting_the_same_files_load_as_before(tmp_path):
    for name, text in CLOUD_FILES.items():
        eff = load(tmp_path, text, {"STUB_KEY": "k" * 8})
        assert not any(e.reason == "cloud_forbidden" for e in eff.errors), (name, reasons(eff))


@pytest.mark.parametrize("endpoint", ["https://api.example.com/v1", "http://127.0.0.1:9001/v1"])
def test_a_page_model_given_only_by_variables_is_refused_with_any_address(monkeypatch, endpoint):
    monkeypatch.setattr(model_config, "_resolve_keys_legacy", lambda *a, **k: pytest.fail("a key was read"))
    eff = model_config.load({**ON, "OPENAI_API_KEY": "k" * 8, "MEMORY_OS_PAGE_MODEL": "m", "MEMORY_OS_PAGE_ENDPOINT": endpoint}, keys="resolve")
    assert [e.reason for e in eff.errors] == ["cloud_forbidden"] and eff.errors[0].provider == "legacy_page"


def test_no_file_and_no_page_variables_is_accepted_with_the_setting():
    eff = model_config.load({**ON}, keys="resolve")
    assert eff.errors == [] and eff.local_only is True


@pytest.mark.parametrize("value", ["0", "true", "", "yes", " 1", "11"])
def test_a_value_other_than_1_refuses_the_start(tmp_path, value):
    eff = load(tmp_path, LOCAL_FILE, {"KOS_LOCAL_MODELS_ONLY": value, "LOCAL_KEY": "k" * 8})
    assert [(e.reason, e.variable) for e in eff.errors] == [("override_invalid", "KOS_LOCAL_MODELS_ONLY")]
    assert model_config.load({"KOS_LOCAL_MODELS_ONLY": value}, keys="skip").errors[0].variable == "KOS_LOCAL_MODELS_ONLY"


def test_the_setting_read_only_from_the_process_environment_still_refuses(tmp_path, monkeypatch):
    """The graph hands the loader only the models file's name: the process environment is read as well."""
    monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "1")
    eff = load(tmp_path, CLOUD_FILES["used"], {"STUB_KEY": "k" * 8})
    assert "cloud_forbidden" in [e.reason for e in eff.errors]
    monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "0")
    assert load(tmp_path, LOCAL_FILE, {"LOCAL_KEY": "k" * 8}).errors[0].reason == "override_invalid"


def test_the_mapping_cannot_loosen_what_the_process_environment_forbids(tmp_path, monkeypatch):
    monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "1")
    eff = load(tmp_path, CLOUD_FILES["used"], {"KOS_LOCAL_MODELS_ONLY": "0", "STUB_KEY": "k" * 8})
    assert eff.errors     # refused, whichever of the two says what


def test_a_fully_local_owner_file_with_keys_loads_and_every_job_resolves(tmp_path):
    env = {**ON, "LOCAL_KEY": "k" * 8, "KOS_MODELS_CONFIG": write(tmp_path, keyed(tmp_path, LOCAL_FILE))}
    eff = model_config.load(env, keys="resolve")
    assert eff.errors == [] and eff.local_only is True
    for name in ("harness_generate", "harness_review", "extract_graph_harness"):
        assert "refused" not in model_config.harness_route(env, name), name
    assert model_config.extract_graph_job(env)[0] != "refused" if isinstance(model_config.extract_graph_job(env), tuple) else True
    assert model_config.answer_job(env)


def test_every_present_refusal_comes_first(tmp_path):
    eff = load(tmp_path, CLOUD_FILES["used"] + "[providers.Open-AI]\nprotocol = \"chat-completions\"\n", {**ON, "STUB_KEY": "k" * 8})
    kinds = [e.reason for e in eff.errors]
    assert kinds[0] != "cloud_forbidden" and "cloud_forbidden" in kinds


def test_the_customer_layer_still_refuses_what_it_refused(tmp_path):
    eff = load(tmp_path, HEAD.replace("synthetic", "customer") + OPENAI + '[jobs.harness_generate]\nuse = ["openai:m"]\n',
               {**ON, "STUB_KEY": "k" * 8})
    assert "customer_layer_cloud" in [e.reason for e in eff.errors]


def test_the_report_and_the_words_say_cloud_models_are_forbidden(tmp_path):
    env = {**ON, "LOCAL_KEY": "k" * 8, "KOS_MODELS_CONFIG": write(tmp_path, keyed(tmp_path, LOCAL_FILE))}
    eff = model_config.load(env, keys="defer")
    answer = model_config.report(eff, environ=env)
    assert answer["local_only"] is True
    assert "Cloud models: forbidden on this instance" in model_config.render_words(eff, answer)
    off = model_config.load({"KOS_MODELS_CONFIG": env["KOS_MODELS_CONFIG"], "LOCAL_KEY": "k" * 8}, keys="defer")
    assert model_config.report(off, environ={})["local_only"] is False
    assert "Cloud models: forbidden on this instance" not in model_config.render_words(off, model_config.report(off, environ={}))


def test_the_loaded_line_carries_local_only(tmp_path, caplog):
    import logging
    caplog.set_level(logging.INFO)
    env = {**ON, "LOCAL_KEY": "k" * 8, "KOS_MODELS_CONFIG": write(tmp_path, keyed(tmp_path, LOCAL_FILE))}
    model_config.log_loaded(model_config.load(env, keys="defer"), "op")
    assert "local_only=1" in caplog.text


def test_the_check_names_the_cloud_provider_it_refused_for_the_models_page(tmp_path, monkeypatch, capsys):
    from memory_os import cli

    monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "1")
    path = write(tmp_path, HEAD + OPENAI + LOCAL)
    assert cli.main(["config", "check", "--config", path, "--json"]) == 2
    import json
    errors = json.loads(capsys.readouterr().out)["errors"]
    assert [(e["reason"], e.get("provider")) for e in errors] == [("cloud_forbidden", "openai")]
    monkeypatch.delenv("KOS_LOCAL_MODELS_ONLY")
    path = write(tmp_path, (HEAD + OPENAI + LOCAL).replace("synthetic", "customer"))
    assert cli.main(["config", "check", "--config", path, "--json"]) == 2
    errors = json.loads(capsys.readouterr().out)["errors"]
    assert ("customer_layer_cloud", "openai") in [(e["reason"], e.get("provider")) for e in errors]

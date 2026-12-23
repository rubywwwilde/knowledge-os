"""SPEC-327 B4 D7: the schedule's job accepts a local provider on loopback with no key named, and nothing else without a key.
Invented files only."""

import pytest

from memory_os.model_config import scheduled_graph_job
from test_model_config import HEAD, LOCAL, OPENAI, write

JOB = '[jobs.extract_graph]\nuse = ["mac_llm:qwen4"]\n'
HARNESS = '[jobs.extract_graph_harness]\nuse = ["mac_llm:qwen4"]\n'


def environ(tmp_path, text):
    return {"KOS_MODELS_CONFIG": write(tmp_path, text)}


def keyfile(tmp_path):
    path = tmp_path / "k.env"
    path.write_text("LOCAL_KEY=invented\n")
    path.chmod(0o600)
    return path


def test_a_local_loopback_provider_with_no_key_is_scheduled(tmp_path):
    job = scheduled_graph_job(environ(tmp_path, HEAD + LOCAL + JOB))
    assert "refused" not in job and job["provider"] == "mac_llm" and job["key_env"] is None and job["config_sha256"]


def test_a_local_provider_with_a_key_by_file_is_still_scheduled(tmp_path):
    key = f'key = {{ file = "{keyfile(tmp_path)}", var = "LOCAL_KEY" }}\n'
    assert "refused" not in scheduled_graph_job(environ(tmp_path, HEAD + LOCAL + key + JOB))


def test_a_key_named_by_a_variable_stays_refused(tmp_path):
    named = LOCAL + 'key = { env = "LOCAL_KEY" }\n'
    assert scheduled_graph_job(environ(tmp_path, HEAD + named + JOB)) == {"refused": "scheduled_local_required"}


def test_a_cloud_provider_never_runs_on_the_schedule_with_or_without_a_key(tmp_path):
    rule = '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'
    cloud = HEAD + OPENAI + '[jobs.extract_graph]\nuse = ["openai:gpt-6.1-terra"]\n' + rule
    assert scheduled_graph_job(environ(tmp_path, cloud)) == {"refused": "scheduled_local_required"}


def test_a_proxy_on_loopback_declared_cloud_is_refused(tmp_path):
    proxy = ('[providers.proxy]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "http://127.0.0.1:9002/v1"\n'
             'forwards_to = "openai"\nkey = { env = "STUB_KEY" }\n')
    rule = '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'
    text = HEAD + OPENAI + proxy + '[jobs.extract_graph]\nuse = ["proxy:gpt-6.1-terra"]\n' + rule
    assert scheduled_graph_job(environ(tmp_path, text)) == {"refused": "scheduled_local_required"}


def test_the_app_route_by_the_harness_blocks_the_schedule_as_before(tmp_path):
    spend = HARNESS.rstrip() + "\napp_spend_cap = 0.5\n"
    assert scheduled_graph_job(environ(tmp_path, HEAD + LOCAL + JOB + spend)) == {"refused": "scheduled_local_required"}

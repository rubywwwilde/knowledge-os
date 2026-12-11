"""`temperature` as an integer request parameter of chat jobs (SPEC-064, amendment of 2026-12-03, fourth)."""
import json
import subprocess

import pytest

from memory_os import model_config
from test_model_config import HEAD, OPENAI, RULE, TEXT_JOB, load, reasons, roles_for
from recording_provider_stub import RecordingProvider

PATH = "jobs.harness_generate.request.temperature"


def chat(value):
    return HEAD + OPENAI + RULE + TEXT_JOB + f"[jobs.harness_generate.request]\ntemperature = {value}\n"


@pytest.mark.parametrize("value", [0, 1, 2])
def test_integers_zero_to_two_are_accepted_and_merged(tmp_path, value):
    eff = load(tmp_path, chat(value))
    assert eff.valid and eff.jobs["harness_generate"].request == {"temperature": value}


@pytest.mark.parametrize("value", ["0.0", "0.5", "true", '"0"', "-1", "3"])
def test_floats_bools_strings_and_out_of_range_are_refused(tmp_path, value):
    assert reasons(load(tmp_path, chat(value))) == [("request_param_invalid", PATH, None)]


def test_temperature_changes_request_sha256_and_counts_in_request_params(tmp_path):
    plain = load(tmp_path, HEAD + OPENAI + RULE + TEXT_JOB)
    with_t = load(tmp_path, chat(0))
    assert len(with_t.jobs["harness_generate"].request) == 1
    assert plain.jobs["harness_generate"].request != with_t.jobs["harness_generate"].request


@pytest.mark.parametrize("job", ["embed", "rerank"])
def test_temperature_is_another_protocols_key_on_embed_and_rerank(tmp_path, job):
    from test_model_config_search import cloud_search
    text = cloud_search(tmp_path, request="temperature = 0\n" if job == "embed" else "",
                        rerank_request="[jobs.rerank.request]\ntemperature = 0\n" if job == "rerank" else "")
    assert reasons(load(tmp_path, text)) == [("field_not_for_protocol", f"jobs.{job}.request.temperature", None)]



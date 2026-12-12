"""The graph's copies of what the pipeline declares agree with it (SPEC-096 amendment (j), SPEC-099): the route rule is asked of the
pipeline, the broker's constants and forms are equal across the copies, and the run fingerprint is the earlier broker's."""
import hashlib
import importlib.util
import subprocess
from pathlib import Path

import pytest

from kos_graph.extraction import model as model_mod
from kos_graph.harness import broker, config as harness_config, passes, pins

from test_extraction_model import HEAD, PROMPT, env
from test_provider_wire_j import DECLARED, FLASH, HARNESS_JOB, MESSAGES, RULE, RULE_MESSAGES

PIPELINE_SRC = Path(__file__).resolve().parents[2] / "mdfy-pipeline" / "src" / "memory_os"


def pipeline_module(name):
    spec = importlib.util.spec_from_file_location("agree_" + name, PIPELINE_SRC / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def pipeline_broker():
    return pipeline_module("harness_broker")


@pytest.fixture(scope="module")
def pipeline_config():
    return model_mod.load_module()


def test_the_graph_asks_the_one_shared_route_rule_and_takes_its_answer(tmp_path, pipeline_config):
    text = HEAD + DECLARED + MESSAGES + FLASH + HARNESS_JOB + RULE + RULE_MESSAGES
    environ = env(tmp_path, text)
    setup = harness_config.configure(environ, injected=True)
    assert setup.recipient == pipeline_config.harness_route(dict(environ), harness_config.JOB)
    # a file the shared rule refuses is refused by the graph, with the graph's own reason and no rule of its own
    refused = text.replace('settled_cost = "usage.opencode.list_cost"\nsession_header', 'session_header', 1) \
        .replace('[providers.go_messages]\nprotocol = "messages"\nlocality = "cloud"\nbase_url = "https://go.example.com/anthropic/v1"\n'
                 'key = { env = "INVENTED_KEY_VAR" }\nsession_header = "x-opencode-session"\nsettled_cost = "usage.opencode.list_cost"\n',
                 '[providers.go_messages]\nprotocol = "messages"\nlocality = "cloud"\nbase_url = "https://go.example.com/anthropic/v1"\n'
                 'key = { env = "INVENTED_KEY_VAR" }\nsession_header = "x-opencode-session"\n')
    environ = env(tmp_path, refused)
    assert pipeline_config.harness_route(dict(environ), harness_config.JOB) == {"refused": "route_refused"}
    with pytest.raises(model_mod.ConfigRefused) as caught:
        harness_config.configure(environ, injected=True)
    assert caught.value.reason == "harness_route_refused"


def test_the_graphs_models_file_table_is_the_pipelines_pinned_request_for_its_job(pipeline_config):
    assert {"provider": pins.FILE_PROVIDER} == pipeline_config.HARNESS_PINNED_REQUEST["extract_graph_harness"]


def test_the_exhaustion_codes_agree_across_both_brokers_and_the_direct_client(pipeline_broker):
    assert set(pipeline_broker.ALLOWANCE_CAUSES) == set(broker.ALLOWANCE_CAUSES) == set(model_mod.QUOTA_CODES)


def test_the_user_agent_the_forms_and_the_openrouter_recipient_are_equal_across_the_copies(pipeline_broker):
    transport = pipeline_module("model_transport")
    assert {broker.USER_AGENT, pins.USER_AGENT, model_mod.USER_AGENT, pipeline_broker.USER_AGENT, transport.USER_AGENT} == {"knowledge-os/1.0"}
    for name in ("CAUSE_FORM", "PROVIDER_FORM", "MODEL_FORM", "HOST_FORM", "PATH_FORM", "SESSION_HEADER_FORM"):
        assert getattr(broker, name).pattern == getattr(pipeline_broker, name).pattern, name
    assert broker.SESSION_HEADER_FORM.pattern == transport.SESSION_HEADER_FORM.pattern
    assert broker.OPENROUTER_RECIPIENT == pins.OPENROUTER_RECIPIENT == pipeline_broker.OPENROUTER_RECIPIENT
    assert (broker.ALLOWANCE_RETRY_SECONDS, broker.SHORT_RETRY_AFTER) == (pipeline_broker.ALLOWANCE_RETRY_SECONDS, pipeline_broker.SHORT_RETRY_AFTER)


def earlier_broker_bytes():
    root = Path(__file__).resolve().parents[3]
    done = subprocess.run(["git", "-C", str(root), "show", "d95d090:apps/graph/src/kos_graph/harness/broker.py"],
                          capture_output=True)
    if done.returncode != 0:
        pytest.skip("the earlier revision is not in this clone")
    return done.stdout


def test_the_accepted_broker_digest_is_the_hash_of_the_earlier_revisions_file():
    assert pins.ACCEPTED_BROKER_SHA256 == hashlib.sha256(earlier_broker_bytes()).hexdigest()


def test_an_edit_of_the_broker_leaves_the_run_fingerprint_and_a_changed_constant_changes_it(tmp_path, monkeypatch):
    before = passes.passes_digest()
    edited = tmp_path / "broker.py"
    edited.write_bytes(pins.BROKER_PATH.read_bytes() + b"\n# an edit of the broker\n")
    monkeypatch.setattr(pins, "BROKER_PATH", edited)
    assert pins.broker_sha256() != pins.ACCEPTED_BROKER_SHA256 and passes.passes_digest() == before
    monkeypatch.setattr(pins, "ACCEPTED_BROKER_SHA256", "0" * 64)
    assert passes.passes_digest() != before


def declared_text():
    return HEAD + DECLARED + MESSAGES + FLASH + HARNESS_JOB + RULE + RULE_MESSAGES


def test_the_graph_loads_the_models_file_once_for_the_job_the_recipient_and_the_second_look(tmp_path):
    module = model_mod.load_module()
    loads = []
    original = module.load
    module.load = lambda *a, **k: (loads.append(1), original(*a, **k))[1]
    try:
        harness_config.configure(env(tmp_path, declared_text()), injected=True, module=module)
    finally:
        module.load = original
    assert loads == [1]


@pytest.mark.parametrize("field, value", [("host", "other.example.com"), ("path", "/elsewhere/v1/messages")])
def test_a_recipient_that_is_not_where_the_jobs_base_url_is_refuses_the_route(tmp_path, monkeypatch, field, value):
    module = model_mod.load_module()
    real = module.graph_harness_route

    def disagreeing(environ, name="extract_graph_harness"):
        answer = real(environ, name)
        return {**answer, "recipient": {**answer["recipient"], field: value}}

    monkeypatch.setattr(module, "graph_harness_route", disagreeing)
    with pytest.raises(model_mod.ConfigRefused) as caught:
        harness_config.configure(env(tmp_path, declared_text()), injected=True, module=module)
    assert caught.value.reason == "harness_route_refused"

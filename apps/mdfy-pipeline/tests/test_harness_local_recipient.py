"""SPEC-064 seventh amendment: the Harness jobs take a model on this Mac's loopback like a cloud one, by address, key and model."""

import importlib.util
import os
import stat
import time
from types import SimpleNamespace
from pathlib import Path

import pytest

from memory_os import harness_broker, model_config

GRAPH_BROKER = Path(__file__).resolve().parents[2] / "graph/src/kos_graph/harness/broker.py"


def _models(tmp_path, base_url, locality="local", extra=""):
    path = tmp_path / "models.toml"
    path.write_text(f"""version = 1

[instance]
layer = "synthetic"

[providers.mac_model]
protocol = ["chat-completions", "messages"]
locality = "{locality}"
base_url = "{base_url}"
{extra}

[jobs.harness_generate]
use = ["mac_model:local-flash-model"]

[jobs.harness_review]
use = ["mac_model:local-flash-model"]

[jobs.extract_graph]
use = ["mac_model:local-flash-model"]

[jobs.extract_graph_harness]
use = ["mac_model:local-flash-model"]
""")
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    return {"KOS_MODELS_CONFIG": str(path)}


@pytest.mark.parametrize("name", ["harness_generate", "harness_review", "extract_graph_harness"])
def test_local_provider_on_loopback_is_a_free_recipient(tmp_path, name):
    answer = model_config.harness_route(_models(tmp_path, "http://127.0.0.1:9001/v1"), name)
    assert answer == {"provider": "mac_model", "scheme": "http", "host": "127.0.0.1", "port": 9001, "path": "/v1/messages",
                      "model": "local-flash-model", "upstream_pin": False, "session_header": None, "settled_cost": ["cost"],
                      "drawn_allowance": None, "free": True}


def test_local_provider_default_port(tmp_path):
    answer = model_config.harness_route(_models(tmp_path, "http://127.0.0.1/v1"), "harness_generate")
    assert answer["port"] == 80 and answer["free"] is True


def test_cloud_routes_say_they_are_not_free(tmp_path):
    from test_model_config_go_acceptance import JOBS3, env_of, go_file
    env = env_of(tmp_path, go_file(tmp_path))
    for name in JOBS3:
        answer = model_config.harness_route(env, name)
        assert "refused" not in answer and answer["free"] is False, answer


def test_local_provider_with_a_request_table_is_refused(tmp_path):
    env = _models(tmp_path, "http://127.0.0.1:9001/v1")
    text = Path(env["KOS_MODELS_CONFIG"]).read_text() + '\n[jobs.harness_generate.request]\ntemperature = 0\n'
    Path(env["KOS_MODELS_CONFIG"]).write_text(text)
    assert model_config.harness_route(env, "harness_generate") == {"refused": "route_refused"}


def _recipient(**changes):
    value = {"provider": "mac_model", "scheme": "http", "host": "127.0.0.1", "port": 9001, "path": "/v1/messages",
             "model": "local-flash-model", "upstream_pin": False, "session_header": None, "settled_cost": ["cost"],
             "drawn_allowance": None, "free": True}
    value.update(changes)
    return value


def _graph_broker():
    spec = importlib.util.spec_from_file_location("graph_harness_broker_for_test", GRAPH_BROKER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("broker", ["pipeline", "graph"])
def test_brokers_take_a_free_recipient_only_on_loopback(broker):
    module = harness_broker if broker == "pipeline" else _graph_broker()
    assert module._recipient(_recipient())["free"] is True
    assert module._recipient(_recipient(free=False, host="127.0.0.1"))["free"] is False
    with pytest.raises(RuntimeError):
        module._recipient(_recipient(scheme="https", host="api.example.com", port=443))
    with pytest.raises(RuntimeError):
        module._recipient(_recipient(upstream_pin=True))
    with pytest.raises(RuntimeError):
        module._recipient(_recipient(free="yes"))
    old = _recipient()
    del old["free"]
    assert module._recipient(old)["free"] is False      # a control line from before the amendment is a priced route


def test_pipeline_budget_reserves_and_settles_a_free_recipient_at_zero():
    budget = harness_broker.Budget(0.01, 5, free=True)
    request, upper, ceiling, basis = budget.reserve(4_000_000, 32_000)
    assert (upper, ceiling, basis) == (0., 0., "free")
    assert budget.settle(upper, None, ceiling, basis) is False
    assert budget.charged == 0. and budget.settled == 0.


def test_graph_budget_reserves_a_free_recipient_at_zero():
    module = _graph_broker()
    budget = module.Budget(0.01, 5, 0.01, free=True)
    budget.reserve(4_000_000, 32_000)
    assert budget.charged == 0.


@pytest.mark.parametrize("change", ["https", "chat_only", "not_loopback", "forwards"])
def test_local_routes_that_cannot_work_are_refused(tmp_path, change):
    base, extra, protocol = "http://127.0.0.1:9001/v1", "", '["chat-completions", "messages"]'
    if change == "https":
        base = "https://127.0.0.1:9001/v1"
    elif change == "not_loopback":
        base = "http://192.168.1.20:9001/v1"
    env = _models(tmp_path, base)
    path = Path(env["KOS_MODELS_CONFIG"])
    text = path.read_text()
    if change == "chat_only":
        text = text.replace(protocol, '"chat-completions"')
    elif change == "forwards":
        text = text.replace('locality = "local"', 'locality = "local"\nforwards_to = "elsewhere"')
    path.write_text(text)
    assert "refused" in model_config.harness_route(env, "harness_generate")


def _authorized(tmp_path, key_line=""):
    from memory_os import harness_enrich
    from memory_os.model_roles import ModelRoles
    env = _models(tmp_path, "http://127.0.0.1:9001/v1", extra=key_line)
    return harness_enrich, ModelRoles.from_env(env), env


def test_authorize_admits_a_keyless_local_recipient_with_a_placeholder_bearer(tmp_path):
    harness_enrich, roles, env = _authorized(tmp_path)
    keys = harness_enrich.authorize(roles, "synthetic", "0" * 64)
    assert tuple(keys) == (harness_enrich.LOCAL_WITHOUT_KEY,) * 2
    assert keys.recipient == model_config.harness_route(env, "harness_generate") and keys.recipient["free"] is True


def test_authorize_sends_a_local_providers_own_key(tmp_path):
    key = tmp_path / "local.env"
    key.write_text("LOCAL_MODEL_KEY=invented-local-key\n")
    key.chmod(0o600)
    harness_enrich, roles, _ = _authorized(tmp_path, f'key = {{ file = "{key}", var = "LOCAL_MODEL_KEY" }}')
    assert tuple(harness_enrich.authorize(roles, "synthetic", "0" * 64)) == ("invented-local-key",) * 2


def test_authorize_still_asks_transcript_consent_on_a_local_recipient(tmp_path):
    harness_enrich, roles, _ = _authorized(tmp_path)
    with pytest.raises(harness_enrich.HarnessFailure) as refused:
        harness_enrich.authorize(roles, "synthetic", "0" * 64, material="transcripts")
    assert refused.value.detail == "source_refused"


@pytest.mark.parametrize("broker", ["pipeline", "graph"])
def test_brokers_reach_a_free_recipient_by_dockers_host_name(broker, monkeypatch):
    module = harness_broker if broker == "pipeline" else _graph_broker()
    opened = []

    class Connection:
        def __init__(self, host, port, timeout):
            opened.append((host, port))

        def connect(self):
            pass

        def request(self, *args):
            pass

        def getresponse(self):
            return None

    monkeypatch.setattr(module.http.client, "HTTPConnection", Connection)
    deadline = time.monotonic() + 30
    for recipient in (_recipient(), _recipient(free=False)):
        if broker == "graph":
            module._request(SimpleNamespace(key="k", raw=b"{}", deadline=deadline, session=None,
                                            recipient=recipient, budget=module.Budget(1, 2, free=recipient["free"])))
        else:
            module._request("k", b"{}", deadline, recipient)
    assert opened == [("host.docker.internal", 9001), ("127.0.0.1", 9001)]

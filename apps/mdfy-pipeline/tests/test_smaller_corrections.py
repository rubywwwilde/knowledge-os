"""The smaller corrections of SPEC-021, G: each ends in a stated outcome, not an exception.

A line or paragraph separator in a quote is the source's own text; a fact without an owner is counted; a PDF that
changes before publication fails its description; a request the transport cannot send is not a model answer;
the service says where the key goes."""

import json
import subprocess
import sys

import pytest

from memory_os import model_transport
from memory_os.door import Door
from memory_os.model_roles import ModelRoles
from memory_os.section_evidence import text_fault


LS, PS = " ", " "


def test_text_fault_accepts_separators_only_in_a_quote():
    assert text_fault(f"a{LS}b{PS}c", 20, quote=True) is None
    assert text_fault(f"a{LS}b", 20) == "control"
    assert text_fault(f"a{PS}b", 20) == "control"
    assert text_fault("a\u0007b", 20, quote=True) == "control"
    assert text_fault("a\x00b", 20, quote=True) == "control"


def test_a_describe_only_restart_of_an_item_removed_meanwhile_is_dropped_base_unavailable(tmp_path, caplog):
    caplog.set_level("INFO")
    instance = tmp_path / "instance"
    instance.mkdir()
    service = Door(instance)
    service.start()
    try:
        entry = door_restart(service, "00000000-0000-7000-8000-000000000000")
        with service.changed:
            service.restarts[entry.item_id] = entry
            service.queue.append(entry)
            service.changed.notify_all()
        deadline = 50
        while service.queue and deadline:
            service.stopping.wait(0.1)
            deadline -= 1
        assert not service.queue and entry.item_id not in service.restarts and not service.aborted
    finally:
        service.close()
    assert "[DROPPED]" in caplog.text and "reason=base_unavailable" in caplog.text


def door_restart(service, item_id):
    from memory_os.door import Restart
    return Restart(item_id, 0, "restart-operation", step="describe")


# --- the transport -----------------------------------------------------------------------------

def run_transport(stdin):
    child = subprocess.run([sys.executable, "-I", "-S", model_transport.__file__], input=stdin.encode(),
                           capture_output=True, env={}, check=False, timeout=20)
    assert child.returncode == 0
    return json.loads(child.stdout)


@pytest.mark.parametrize("stdin", [
    "not json",
    json.dumps([1, 2]),
    json.dumps({"endpoint": "ftp://example.test/v1", "key": "", "timeout": 5, "payload": {"model": "m"}}),
    json.dumps({"endpoint": "http://", "key": "", "timeout": 5, "payload": {"model": "m"}}),
    json.dumps({"endpoint": "http://127.0.0.1:1/v1", "key": "", "payload": {"model": "m"}}),
    json.dumps({"endpoint": "http://127.0.0.1:1/v1", "key": "", "timeout": 5, "payload": {}}),
    json.dumps({"endpoint": "https://example.test/v1", "key": 5, "timeout": 5, "payload": {"model": "m"}}),
])
def test_a_request_the_transport_cannot_send_is_not_a_model_answer(stdin):
    assert run_transport(stdin) == {"error": "model_request_invalid"}


def test_a_refused_connection_is_still_an_unreachable_model_not_an_invalid_request():
    reply = run_transport(json.dumps({"endpoint": "http://127.0.0.1:1/v1", "key": "", "timeout": 5,
                                      "payload": {"model": "m", "messages": []}}))
    assert reply["error"] == "model_unreachable"


# --- where the key goes ------------------------------------------------------------------------

@pytest.mark.parametrize("endpoint, recipient, key_sent", [
    ("https://api.openai.com/v1", "openai", True),
    ("http://127.0.0.1:9/v1", "loopback", False),
    ("https://models.example.test/v1", "other", True),
])
def test_each_configured_role_says_where_its_requests_go(tmp_path, caplog, endpoint, recipient, key_sent):
    caplog.set_level("INFO")
    secret = "sk-fictional-secret-key"
    roles = ModelRoles.from_env({"OPENAI_API_KEY": secret, "MEMORY_OS_PAGE_MODEL": "fictional.page",
                                 "MEMORY_OS_PAGE_ENDPOINT": endpoint, "MEMORY_OS_RESTRICT_MODEL_ACCESS": "0"})
    assert list(roles.configured()) == [("page", recipient, key_sent)]
    instance = tmp_path / "instance"
    instance.mkdir()
    service = Door(instance, roles=roles)
    service.start()
    service.close()
    configured = [r.getMessage() for r in caplog.records if "[MODEL_ROLE_CONFIGURED]" in r.getMessage()]
    assert len(configured) == 1
    assert f"role=page recipient={recipient} key_sent={key_sent}" in configured[0]
    assert secret not in caplog.text and "example.test" not in configured[0] and "127.0.0.1" not in configured[0]


def test_no_role_no_event(tmp_path, caplog):
    caplog.set_level("INFO")
    instance = tmp_path / "instance"
    instance.mkdir()
    service = Door(instance)
    service.start()
    service.close()
    assert "MODEL_ROLE_CONFIGURED" not in caplog.text

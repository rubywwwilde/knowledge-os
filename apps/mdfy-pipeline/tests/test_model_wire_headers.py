"""The pipeline's chat transport names its client and carries one session per unit (SPEC-064, sixth amendment; AC-16, AC-17).
A recording stub on loopback hashes every header; nothing leaves this machine."""

import hashlib
import json

import pytest

from memory_os import model_transport
from memory_os.model_roles import ModelError, ModelRoles, Role
from recording_provider_stub import RecordingProvider

SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}
UUID4 = "123e4567-e89b-42d3-a456-426614174000"


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def provider():
    stub = RecordingProvider().start()
    yield stub
    stub.stop()


def header(provider, name):
    """The SHA-256 the stub recorded for a request header's value, or None."""
    return dict(map(tuple, provider.records[-1]["headers"])).get(name) if isinstance(provider.records[-1]["headers"], list) \
        else provider.records[-1]["headers"].get(name)


def ask(role, session=None):
    with pytest.raises(ModelError):          # the stub answers 503; only what it was sent matters
        role.ask("system", "user", SCHEMA, 20, session=session)


def test_every_request_names_the_client(provider):
    ask(Role("m", provider.base_url, "invented-key"))
    assert header(provider, "user-agent") == sha("knowledge-os/1.0")


def test_the_declared_session_header_carries_the_units_session(provider):
    ask(Role("m", provider.base_url, "invented-key", None, "p", "x-opencode-session"), UUID4)
    assert header(provider, "x-opencode-session") == sha(UUID4)


def test_no_header_is_sent_when_none_is_declared(provider):
    ask(Role("m", provider.base_url, "invented-key"), UUID4)
    assert header(provider, "x-opencode-session") is None


def test_the_session_form_is_checked_by_the_child():
    base = {"endpoint": "http://127.0.0.1:1", "key": "k", "payload": {}, "timeout": 5}
    assert model_transport.session_valid({**base, "session_header": "x-s", "session": UUID4})
    for bad in ({"session_header": "x-s"}, {"session": UUID4}, {"session_header": "X-S", "session": UUID4},
                {"session_header": "x-s", "session": "not-a-uuid"}, {"session_header": "x-s", "session": UUID4.upper()}):
        assert not model_transport.session_valid({**base, **bad})


def test_one_page_reader_keeps_one_session_and_another_reader_a_new_one(provider):
    roles = ModelRoles(page_role=Role("m", provider.base_url, "invented-key", None, "p", "x-opencode-session"))
    seen = []
    for _ in range(2):
        reader = roles.page_reader("a" * 64)
        for ordinal in (1, 2):
            with pytest.raises(ModelError, match="^model_unavailable$"):      # the stub answers 5xx (SPEC-327 B2: an outage); only the headers matter
                reader(ordinal, b"\x89PNG", "scan")
            seen.append(header(provider, "x-opencode-session"))
    assert None not in seen and seen[0] == seen[1] and seen[2] == seen[3] and seen[0] != seen[2]


@pytest.mark.parametrize("declared", [True, False])
def test_ac17_exactly_one_user_agent_on_the_raw_headers_and_no_session_in_the_body(provider, declared):
    role = Role("m", provider.base_url, "invented-key", None, "p", "x-opencode-session" if declared else None)
    ask(role, UUID4)
    record = provider.records[-1]
    names = [name for name, _ in record["headers"]]
    assert names.count("user-agent") == 1 and dict(map(tuple, record["headers"]))["user-agent"] == sha("knowledge-os/1.0")
    assert names.count("x-opencode-session") == (1 if declared else 0)
    assert not any(name.startswith("x-") for name in names if not declared)
    assert "session_id" not in record["keys"]


def test_the_page_reader_sends_the_jobs_request_parameters_and_no_max_tokens(provider, tmp_path):
    """SPEC-064 AC-18, last bullet: `read_pages` with `request = { reasoning_effort = "low" }` reaches the wire as that
    parameter alone; the raw body the stub recorded has no `max_tokens`."""
    from test_model_config import HEAD, roles_for
    text = (HEAD + f'[providers.stub]\nprotocol = "chat-completions"\nlocality = "local"\nbase_url = "{provider.base_url}"\n'
            '[jobs.read_pages]\nuse = ["stub:page-model"]\nrequest = { reasoning_effort = "low" }\n')
    read = roles_for(tmp_path, text).page_reader("a" * 64)
    with pytest.raises(ModelError):          # the stub answers 503; only the request body matters
        read(1, b"png", "scan")
    record = provider.records[-1]
    assert record["extra"] == {"reasoning_effort": '"low"'}, record
    assert "max_tokens" not in record["keys"] and "max_completion_tokens" not in record["keys"]
    assert record["model"] == "page-model"

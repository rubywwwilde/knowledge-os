"""Fictional timed wire, source-grounded guide and speech transfer authorization."""

import hashlib
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import monotonic

import pytest

from memory_os.model_roles import ModelError, ModelRoles, Role
from memory_os.notes import split_note
from memory_os.speech.guide import describe
from memory_os.speech.timeline import APPENDIX, SpeechWireError, build_base, read_base
from memory_os.text_fragments import FRAGMENT_SCHEMA
from test_model_roles import endpoint
from test_text_route import discovered, synthesized


DIGEST = "b" * 64
META = {"media_kind": "audio", "container": "ogg", "audio_stream": 1, "duration_ms": 620_000}
ROLE = Role("speech-fixture", "http://127.0.0.1:8167/fixture", "")


def _hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _item(segments):
    wire = build_base(DIGEST, 123, META, segments)
    header, _ = split_note(wire)
    provenance = {"epoch": 4, "note_sha256": _hash(wire),
                  "timeline_sha256": header["timeline_sha256"], "transcript_sha256": header["transcript_sha256"]}
    return {"sha256": DIGEST, "epoch": 4, "note": json.dumps({
        "sha256": _hash(wire), "header": header, "markdown": wire,
    }), "provenance": json.dumps(provenance)}, wire


def _roles(**overrides):
    return ModelRoles.from_env({
        "MEMORY_OS_TEXT_MODEL": ROLE.name, "MEMORY_OS_TEXT_ENDPOINT": ROLE.endpoint,
        "MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256": DIGEST,
        "MEMORY_OS_SPEECH_TEXT_ENDPOINT": ROLE.endpoint + "/",
        "MEMORY_OS_SPEECH_TEXT_MODEL": ROLE.name,
        **overrides,
    })


def _describe(item, roles, check_source=lambda: None):
    return describe(item, roles, check_source, lambda *args, **kwargs: None, monotonic() + 20)


def test_base_recovers_multibyte_rows_and_canonical_ranges():
    utterance = "Café\n\t [go](#dest) <!--x--> · &#46;"
    _, wire = _item([(2100, 2700, utterance), (610_000, 612_000, "Go.")])
    header, visible, segments = read_base(wire, expected_digest=DIGEST)
    transcript = "Café [go](#dest) <!--x--> · &#46;\nGo."
    end = len(transcript.split("\n")[0].encode())
    assert [s.text for s in segments] == transcript.split("\n")
    assert header["transcript_sha256"] == _hash(transcript)
    assert ("- [0:10:00.000](#speech-s2)\n" in visible
            and "[0:10:10.000](#speech-s2)" in visible and "<!--x-->" not in wire)
    assert header["timeline_sha256"] == _hash(
        f"s1 2100 2700 0 {end}\ns2 610000 612000 {end + 1} {end + 4}\n620000 1\n"
    )
    for original, replacement in [
        ("s1 2100 2700 0 ", "s1 2100 2700 1 "),
        ("0:00:02.100", "0:00:02.101"), ('id="speech-s2"', 'id="speech-s9"'),
        (header["transcript_sha256"], "1" * 64), (APPENDIX, APPENDIX + "\n"),
    ]:
        with pytest.raises(ValueError):
            read_base(wire.replace(original, replacement, 1))


def test_base_rejects_noncanonical_geometry_and_controls():
    with pytest.raises(SpeechWireError, match="media_timeline_invalid"):
        _item([(1, 2, "first"), (1, 5, "overlap")])
    with pytest.raises(SpeechWireError, match="media_recognition_failed"):
        _item([(1, 2, "invalid\x00text")])
    with pytest.raises(SpeechWireError, match="no_speech"):
        _item([])


@pytest.mark.parametrize(("settings", "state", "reason"), [
    ({"MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256": ""}, "skipped", "speech_text_not_authorized"),
    ({"MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256": "a" * 64}, "skipped", "speech_text_not_authorized"),
    ({"MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256": "a" * 64 + ",INVALID"}, "failed", "speech_authorization_invalid"),
    ({"MEMORY_OS_SPEECH_TEXT_MODEL": ""}, "failed", "speech_authorization_invalid"),
    ({"MEMORY_OS_SPEECH_TEXT_ENDPOINT": ROLE.endpoint + "/other"}, "failed", "speech_recipient_mismatch"),
    ({"MEMORY_OS_SPEECH_TEXT_AUTO": "1", "MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256": "",
      "MEMORY_OS_SPEECH_TEXT_ENDPOINT": ROLE.endpoint + "/other"}, "failed", "speech_recipient_mismatch"),
    ({"MEMORY_OS_SPEECH_TEXT_AUTO": "1", "MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256": "",
      "MEMORY_OS_SPEECH_TEXT_MODEL": ""}, "failed", "speech_authorization_invalid"),
])
def test_speech_requires_exact_digest_and_recipient(monkeypatch, settings, state, reason):
    monkeypatch.setattr(Role, "ask", lambda *args, **kwargs: pytest.fail("unexpected model dispatch"))
    item, _ = _item([(10, 30, "Fiction.")])
    assert _describe(item, _roles(**settings)) == (state, reason, None, None)


def test_automatic_speech_rejects_ambiguous_or_invalid_startup_settings():
    with pytest.raises(ModelError, match="invalid_model_config"):
        _roles(MEMORY_OS_SPEECH_TEXT_AUTO="1")
    with pytest.raises(ModelError, match="invalid_model_config"):
        _roles(MEMORY_OS_SPEECH_TEXT_AUTO="true", MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256="")


def test_automatic_speech_keeps_restricted_source_binding():
    model = _roles(MEMORY_OS_SPEECH_TEXT_AUTO="1", MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256="",
                   OPENAI_API_KEY="fixture", MEMORY_OS_TEXT_ENDPOINT="https://api.openai.com/v1",
                   MEMORY_OS_SPEECH_TEXT_ENDPOINT="https://api.openai.com/v1",
                   MEMORY_OS_RESTRICT_MODEL_ACCESS="1", MEMORY_OS_ALLOWED_SHA256=DIGEST,
                   MEMORY_OS_ALLOWED_MODEL=ROLE.name)
    assert model.authorized_speech_role(DIGEST)[0].name == ROLE.name
    with pytest.raises(ModelError, match="speech_authorization_invalid"):
        model.authorized_speech_role("not a digest")
    with pytest.raises(ModelError, match="source_not_authorized"):
        model.authorized_speech_role("c" * 64)


def test_bound_transport_rejects_redirect_and_never_sends_mismatch():
    def redirect(handler):
        handler.send_response(307)
        handler.send_header("Location", "/other")
        handler.end_headers()

    with endpoint(redirect) as (role, server):
        configured = ModelRoles(text_role=role, speech_allowlist=DIGEST, speech_endpoint=role.endpoint,
                                speech_model=role.name)
        item, _ = _item([(10, 30, "Fiction.")])
        with pytest.raises(ModelError, match="speech_recipient_mismatch"):
            role.ask("fixture", "fiction", {}, 2, speech={"endpoint": role.endpoint + "/other", "model": role.name})
        assert server.calls == 0
        assert _describe(item, configured) == ("failed", "speech_redirect_refused", None, None)
        assert server.calls == 1


@pytest.mark.parametrize("automatic", [False, True])
def test_native_pipeline_builds_speech_guide_without_dispatching_generated_framing(automatic):
    item, base = _item([(2100, 2700, "The café maps a route."), (6100, 6800, "The fictional pier stays open.")])
    heard = "The café maps a route.\nThe fictional pier stays open."
    checked = []
    requests = []

    def respond(user, schema):
        requests.append(schema)
        rows = [json.loads(line) for line in user.splitlines()]
        if schema == FRAGMENT_SCHEMA:
            assert "".join(row["text"] for row in rows) == heard
            return discovered("Fictional pier", "The café maps a route and the pier stays open.", heard)
        if "synthesis" in schema["properties"] and "catalog" not in schema["properties"]:
            # The speech final request is the native one with a kind on Brief rows and caps.
            assert schema["properties"]["synthesis"]["properties"]["overview"]["maxItems"] == 2
            answer = synthesized(rows)
            answer["synthesis"]["overview"][0]["kind"] = None
            return answer
        return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}

    outgoing = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            outgoing.append((self.path, request))
            user = request["messages"][1]["content"]
            schema = request["response_format"]["json_schema"]["schema"]
            content = json.dumps(respond(user, schema), ensure_ascii=False)
            chunk = {"choices": [{"index": 0, "delta": {"content": content}, "finish_reason": "stop"}]}
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\ndata: [DONE]\n\n")

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            recipient = f"http://127.0.0.1:{server.server_port}/fixture"
            roles = _roles(MEMORY_OS_TEXT_ENDPOINT=recipient, MEMORY_OS_SPEECH_TEXT_ENDPOINT=recipient,
                           MEMORY_OS_SPEECH_TEXT_AUTO="1" if automatic else "0",
                           MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256="" if automatic else DIGEST)
            state, reason, enriched, model = _describe(item, roles, lambda: checked.append(True))
        finally:
            server.shutdown()
            worker.join()
    assert (state, reason, model) == ("done", "described", ROLE.name)
    assert len(requests) >= 3 and len(checked) == len(requests) + 2
    for path, request in outgoing:
        assert path == "/fixture/chat/completions" and request["model"] == ROLE.name
        user = request["messages"][1]["content"]
        assert all(secret not in user for secret in ("0:00:02.100", "6100", DIGEST, "whisper", "speech-s1"))
    header, body = split_note(enriched)
    original, base_body = split_note(base)
    assert all(header[key] == original[key] for key in original)
    assert header["speech_guide_version"] == 5
    unchanged = base_body.removesuffix("-->\n")
    assert unchanged in body
    assert header["summary_points"][0]["anchors"] == ["speech-s1..speech-s2"]
    assert "[0:00:02\u20130:00:07](#speech-s1) <!--mdfy-speech-t1-->" in body
    assert "\u00a7" not in body.split("<!--mdfy-speech-guide-end-->")[0]
    first_size = len(heard.split("\n")[0].encode())
    second_size = len(heard.split("\n")[1].encode())
    assert f'["span",1,1,0,{first_size}]\n["span",2,2,0,{second_size}]' in body

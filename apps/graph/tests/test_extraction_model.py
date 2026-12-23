"""The model: the refusals of step 1 in their order, the one request, retries, the schema retry, the checking injection
(SPEC-069, steps 1, 8, 9; AC-4, AC-5). Invented models files and keys; no network but a loopback stub for the redirect."""

import hashlib
import http.server
import json
import threading
from types import SimpleNamespace

import pytest

from kos_graph import fault, log
from kos_graph.errors import UsageError
from kos_graph.extraction import draft as draft_mod, model as model_mod, prompt as prompt_mod
from kos_graph.extraction.registry_view import ModelView

from extraction_support import answer, obj, registry_base

PROMPT = "Extract {{REGISTRY_VERSION}}\n{{REGISTRY}}\n{{CANDIDATES}}\n{{SEEDS}}\n{{RECORDED_MEETING}}\n{{NOTE}}"
HEAD = 'version = 1\n[instance]\nlayer = "synthetic"\n'
OPENAI = ('[providers.openai]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
          'base_url = "https://api.openai.com/v1"\nkey = { env = "INVENTED_KEY_VAR" }\n')
JOB = '[jobs.extract_graph]\nuse = ["openai:gpt-6.1-terra"]\n'
RULE = '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'
GOOD = HEAD + OPENAI + JOB + RULE
LISTED = HEAD + OPENAI + JOB + RULE + 'models = ["gpt-6.1-terra"]\n'


@pytest.fixture(autouse=True)
def _log_and_fault():
    log.setup("00000000-0000-7000-8000-000000000002", 4, "process")
    fault.arm(None)
    yield
    fault.arm(None)


def models_file(tmp_path, text, name="models.toml"):
    path = tmp_path / name
    path.write_text(text)
    path.chmod(0o600)
    return str(path)


def env(tmp_path, text, key="invented-key-value", **more):
    found = {model_mod.CONFIG_VARIABLE: models_file(tmp_path, text)}
    if key:
        found["INVENTED_KEY_VAR"] = key
    return {**found, **more}


def reason(environ, prompt=PROMPT):
    with pytest.raises(model_mod.ConfigRefused) as caught:
        model_mod.configure(environ, prompt=prompt)
    return caught.value.reason


# ---- the refusals, in order

def test_each_refusal_comes_before_any_call_and_in_the_order_of_the_spec(tmp_path):
    assert reason({}) == "model_not_configured"
    assert reason(env(tmp_path, HEAD + OPENAI + RULE)) == "model_not_configured"
    assert reason(env(tmp_path, HEAD + OPENAI + JOB)) == "job_without_egress"
    assert reason(env(tmp_path, GOOD, key=None)) == "key_missing"
    # SPEC-069 amendment 26, rev 2: the models file's egress rule judges the model, the module names none
    assert reason(env(tmp_path, LISTED.replace("gpt-6.1-terra", "gpt-9-other", 1))) == "job_without_egress"
    other_host = GOOD.replace("https://api.openai.com/v1", "https://api.example.invalid/v1")
    assert model_mod.configure(env(tmp_path, other_host), prompt=PROMPT).host == "api.example.invalid"     # no list of providers either
    proxy = (HEAD + OPENAI + '[providers.proxy]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
             'base_url = "http://127.0.0.1:9009/v1"\nforwards_to = "openai"\n'
             'key = { env = "INVENTED_KEY_VAR" }\n[jobs.extract_graph]\n'
             'use = ["proxy:gpt-6.1-terra"]\n' + RULE)
    assert reason(env(tmp_path, proxy)) == "base_url_not_https"          # a loopback proxy is refused by the technical guard
    unknown_layer = GOOD.replace('layer = "synthetic"', 'layer = "owner"').replace(
        'layers = ["synthetic"]', 'layers = ["owner"]') + 'models = ["gpt-6.1-terra"]\nrecorded = "an invented note"\n'
    # amendment 24: the owner layer is allowed (DEC-335); a layer the module does not know is still refused
    monkey = model_mod.ALLOWED_LAYERS
    model_mod.ALLOWED_LAYERS = ("synthetic",)
    try:
        assert reason(env(tmp_path, unknown_layer)) == "layer_not_allowed"
    finally:
        model_mod.ALLOWED_LAYERS = monkey
    assert reason(env(tmp_path, GOOD), prompt="") == "prompt_not_filled"


def test_prompt_not_filled_is_reported_only_when_everything_else_holds(tmp_path):
    assert reason(env(tmp_path, GOOD, key=None), prompt="") == "key_missing"
    assert reason(env(tmp_path, LISTED.replace("gpt-6.1-terra", "gpt-9-other", 1)), prompt="") == "job_without_egress"
    assert reason(env(tmp_path, GOOD.replace("synthetic", "owner")), prompt="") != "prompt_not_filled"


def test_the_owner_layer_is_configured_with_its_rule(tmp_path):
    owner = GOOD.replace('layer = "synthetic"', 'layer = "owner"').replace(
        'layers = ["synthetic"]', 'layers = ["owner"]') + 'models = ["gpt-6.1-terra"]\nrecorded = "an invented note"\n'
    environ = env(tmp_path, owner)
    setup = model_mod.configure(environ)
    assert setup.layer == "owner" and setup.model == "gpt-6.1-terra"


def test_the_job_names_the_model_and_the_host_and_the_module_keeps_no_list(tmp_path):
    for name in ("gpt-6.1-terra", "gpt-6-luna"):
        setup = model_mod.configure(env(tmp_path, GOOD.replace("gpt-6.1-terra", name)), prompt=PROMPT)
        assert setup.model == name and setup.host == "api.openai.com" and setup.layer == "synthetic"
        assert setup.base_url == "https://api.openai.com/v1"
    for gone in ("PAIRS", "ALLOWED_MODELS", "OWNER_MODELS", "BASE_URL", "HOST"):
        assert not hasattr(model_mod, gone)


@pytest.mark.parametrize("base", ["http://127.0.0.1:9009/v1", "http://api.example.invalid/v1", "https://api.example.invalid:8443/v1",
                                  "https://user@api.example.invalid/v1", "https://api.example.invalid/v1?x=1",
                                  "https://api.example.invalid/v1#f", "https://api.example.invalid:80/v1"])
def test_a_base_url_that_is_not_https_on_the_default_port_with_no_user_query_or_fragment_is_refused_before_a_call(tmp_path, base):
    assert model_mod.https_host(base) is None
    stubbed = SimpleNamespace(extract_graph_job=lambda environ: {
        "provider": "p", "protocol": "chat-completions", "base_url": base, "model": "m", "request": None, "locality": "cloud",
        "layer": "synthetic", "key_env": "K"}, resolve_key=lambda job, environ: SimpleNamespace(value=lambda: "k"))
    with pytest.raises(model_mod.ConfigRefused) as caught:
        model_mod.configure({}, module=stubbed, prompt=PROMPT)
    assert caught.value.reason == "base_url_not_https"


def test_the_https_host_is_the_base_urls_host_and_a_loopback_proxy_is_refused(tmp_path):
    assert model_mod.https_host("https://api.example.invalid/v1") == "api.example.invalid"
    assert model_mod.https_host("https://api.example.invalid:443/v1") == "api.example.invalid"
    proxy = (HEAD + OPENAI + '[providers.proxy]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
             'base_url = "http://127.0.0.1:9009/v1"\nforwards_to = "openai"\nkey = { env = "INVENTED_KEY_VAR" }\n'
             '[jobs.extract_graph]\nuse = ["proxy:gpt-6.1-terra"]\n' + RULE)
    assert reason(env(tmp_path, proxy)) == "base_url_not_https"


def test_a_key_is_never_printed_or_in_a_repr(tmp_path, capsys):
    setup = model_mod.configure(env(tmp_path, GOOD), prompt=PROMPT)
    model_mod.log_configured(setup)
    model_mod.log_refused("key_missing")
    out = capsys.readouterr().err + repr(setup) + str(setup.key)
    assert "invented-key-value" not in out and "INVENTED_KEY_VAR" not in out and str(tmp_path) not in out


def test_the_module_gets_only_the_file_and_the_one_key_variable(tmp_path):
    seen = []

    class Spy:
        def extract_graph_job(self, environ):
            seen.append(dict(environ))
            return {"refused": "model_not_configured"}

    with pytest.raises(model_mod.ConfigRefused):
        model_mod.configure({model_mod.CONFIG_VARIABLE: "/x", "PATH": "/bin", "HOME": "/h", "OPENAI_API_KEY": "k"}, module=Spy())
    assert seen and all(set(e) <= {model_mod.CONFIG_VARIABLE} for e in seen)
    real = env(tmp_path, GOOD, PATH="/bin", HOME="/h", OPENAI_API_KEY="other")
    model_mod.configure(real, prompt=PROMPT)        # works with only the named variable handed over


def test_an_unloadable_module_is_config_unreadable(tmp_path):
    assert model_mod.load_module(tmp_path / "missing.py") is None
    assert reason_with_module(None) == "config_unreadable"


def reason_with_module(module):
    with pytest.raises(model_mod.ConfigRefused) as caught:
        model_mod.configure({}, module=module) if module else _unloadable()
    return caught.value.reason


def _unloadable():
    original = model_mod.load_module
    model_mod.load_module = lambda path=None: None
    try:
        model_mod.configure({})
    finally:
        model_mod.load_module = original


# ---- checking

def test_answer_files_need_the_checking_switch():
    with pytest.raises(UsageError) as caught:
        model_mod.require_checking(["a.json"], {})
    assert caught.value.reason == "checking_off" and caught.value.exit_code == 2
    model_mod.require_checking(["a.json"], {"KOS_GRAPH_CHECKING": "1"})
    model_mod.require_checking([], {})


# ---- the request and the call

class Transport:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def post(self, url, headers, body):
        self.calls.append((url, headers, body))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def ok(content, tokens=(10, 5, 3)):
    body = {"choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1],
                      "completion_tokens_details": {"reasoning_tokens": tokens[2]}}}
    return model_mod.Response(200, {}, json.dumps(body).encode())


def source(tmp_path, *replies, request=""):
    setup = model_mod.configure(env(tmp_path, GOOD + request), prompt=PROMPT)
    transport = Transport(*replies)
    sleeps = []
    return model_mod.ModelSource(setup, transport, sleeps.append, run="r1", eligible_sha256="e" * 64), transport, sleeps


def test_the_request_is_one_chat_completion_with_the_jobs_request_table_merged(tmp_path):
    src, transport, _ = source(tmp_path, ok("{}"), request='[jobs.extract_graph.request]\nreasoning_effort = "low"\n')
    record = src.get(1, "the prompt")
    url, headers, body = transport.calls[0]
    sent = json.loads(body)
    assert url == "https://api.openai.com/v1/chat/completions"
    assert headers["Authorization"] == "Bearer invented-key-value"
    assert sent["model"] == "gpt-6.1-terra" and sent["messages"] == [{"role": "system", "content": model_mod.SYSTEM_LINE}, {"role": "user", "content": "the prompt"}]
    assert model_mod.SYSTEM_LINE == "You extract objects and links from one note. Reply with JSON only."
    assert sent["reasoning_effort"] == "low" and "temperature" not in sent and "reasoning" not in sent
    assert record.request_sha256 == hashlib.sha256(body).hexdigest() and record.http_status == 200
    assert (record.tokens_in, record.tokens_out, record.tokens_reasoning) == (10, 5, 3)
    assert "invented-key-value" not in (record.request_body or "")


def test_a_429_and_a_5xx_are_tried_twice_more_after_2_and_8_seconds_and_a_timeout_is_not_tried_again(tmp_path):
    busy = model_mod.Response(429, {}, b"")
    src, transport, sleeps = source(tmp_path, busy, model_mod.Response(503, {}, b""), ok("{}"))
    assert src.get(1, "p").http_status == 200 and sleeps == [2, 8] and len(transport.calls) == 3
    src, transport, sleeps = source(tmp_path, TimeoutError(), ok("{}"))          # amendment 31: no retry, no sleep
    with pytest.raises(model_mod.ModelUnavailable) as caught:
        src.get(1, "p")
    assert caught.value.reason == "model_unavailable" and sleeps == [] and len(transport.calls) == 1
    assert caught.value.record.rejection == "timeout" and caught.value.record.answer_body is None
    src, transport, sleeps = source(tmp_path, model_mod.Response(503, {}, b""), model_mod.Response(500, {}, b""),
                                    model_mod.Response(502, {}, b""))
    with pytest.raises(model_mod.ModelUnavailable) as caught:
        src.get(1, "p")
    assert caught.value.reason == "model_unavailable" and sleeps == [2, 8] and len(transport.calls) == 3


def test_a_retry_after_of_at_most_thirty_seconds_is_honoured(tmp_path):
    src, _, sleeps = source(tmp_path, model_mod.Response(429, {"Retry-After": "5"}, b""),
                            model_mod.Response(429, {"retry-after": "120"}, b""), ok("{}"))
    src.get(1, "p")
    assert sleeps == [5, 8]            # 120 s is over the limit: the default delay


def test_other_failures_are_not_retried(tmp_path, capsys):
    for reply in (model_mod.Response(400, {}, b"bad"), model_mod.Response(401, {}, b""), ConnectionError()):
        src, transport, sleeps = source(tmp_path, reply)
        with pytest.raises(model_mod.ModelUnavailable):
            src.get(1, "p")
        assert len(transport.calls) == 1 and sleeps == []
    err = capsys.readouterr().err
    assert "MODEL_CALL_FAILED" in err and "retry=no" in err and "invented-key-value" not in err


def test_the_call_events_hold_digests_counts_and_no_text(tmp_path, capsys):
    src, _, _ = source(tmp_path, ok("secret answer text"))
    src.get(1, "secret prompt text")
    err = capsys.readouterr().err
    assert "MODEL_CALL_SENT" in err and "MODEL_CALL_ANSWERED" in err and "tokens_reasoning=3" in err
    assert "secret" not in err and "invented-key-value" not in err


# ---- the real transport: no proxy, no redirect

def test_the_transport_follows_no_redirect_and_takes_no_proxy(monkeypatch):
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))   # a server reads its request, else its close resets the client
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:1/never")
                self.end_headers()
            else:
                data = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
        monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
        base = f"http://127.0.0.1:{server.server_port}"
        transport = model_mod.HttpTransport(deadline=5)
        assert transport.post(base + "/redirect", {}, b"{}").status == 302
        reply = transport.post(base + "/ok", {}, b"{}")
        assert reply.status == 200 and json.loads(reply.body) == {"ok": True}
    finally:
        server.shutdown()
    with pytest.raises(ConnectionError):
        model_mod.HttpTransport(deadline=2).post("http://127.0.0.1:1/x", {}, b"{}")


# ---- the schema retry

CTX = draft_mod.Context(ModelView(registry_base()), frozenset({"K-0000"}), False)
VALID = answer(obj("a", "person", "Kamila", "Kamila came."))


def test_a_malformed_first_answer_is_retried_once_and_both_are_kept(tmp_path, capsys):
    src = model_mod.InjectedSource(["not json", VALID], run="r1")
    got = model_mod.obtain(src, CTX, "p", run="r1")
    assert got.items and got.failures == [{"attempt": 1, "reason": "not_json"}]
    assert [c.rejection for c in got.calls] == ["not_json", None] and all(c.injected for c in got.calls)
    err = capsys.readouterr().err
    assert "ANSWER_INJECTED" in err and "ANSWER_REJECTED" in err and "reason=not_json" in err


def test_two_malformed_answers_leave_no_items(tmp_path):
    got = model_mod.obtain(model_mod.InjectedSource(["x", '{"items": 5}']), CTX, "p")
    assert got.items is None and [f["reason"] for f in got.failures] == ["not_json", "field_type"]
    only_one = model_mod.obtain(model_mod.InjectedSource(["x"]), CTX, "p")
    assert only_one.items is None and len(only_one.calls) == 2


def test_the_fault_makes_the_first_real_answer_malformed_and_sends_the_same_request_twice(tmp_path, capsys):
    fault.arm("malformed_first")
    try:
        src, transport, _ = source(tmp_path, ok(VALID), ok(VALID))
        got = model_mod.obtain(src, CTX, "the prompt", run="r1")
    finally:
        fault.arm(None)
    assert got.items and got.failures[0]["attempt"] == 1
    assert len(transport.calls) == 2 and transport.calls[0][2] == transport.calls[1][2]
    assert got.calls[0].request_sha256 == got.calls[1].request_sha256
    err = capsys.readouterr().err
    assert "FAULT_FIRED" in err and "fault=malformed_first" in err


def test_the_fault_does_not_touch_an_injected_answer():
    fault.arm("malformed_first")
    try:
        got = model_mod.obtain(model_mod.InjectedSource([VALID]), CTX, "p")
    finally:
        fault.arm(None)
    assert got.items and not got.failures


def test_a_dead_model_ends_the_attempts_with_the_calls_kept(tmp_path):
    src, _, _ = source(tmp_path, ok("garbage"), model_mod.Response(400, {}, b""))
    with pytest.raises(model_mod.ModelUnavailable) as caught:
        model_mod.obtain(src, CTX, "p")
    # amendment 31, reading N-8: the failed request is kept too, with its reason and no answer body
    assert caught.value.calls[1].rejection == "http_status"
    assert len(caught.value.calls) == 2 and caught.value.failures[0]["attempt"] == 1 and caught.value.calls[1].answer_body is None


# ---- the prompt slot

def test_the_filled_slot_renders_with_the_stored_blocks_and_prompt_not_filled_no_longer_fires(tmp_path):
    assert prompt_mod.filled() and prompt_mod.digest() == hashlib.sha256(prompt_mod.PROMPT.encode()).hexdigest()
    blocks = prompt_mod.assemble(registry_text="REG-BLOCK", seeds_text="SEEDS-BLOCK", recorded_meeting_text="MREC-BLOCK",
                                 candidates_text="K-0000 | person | Owner", eligible_text="NOTE-BLOCK")
    text = prompt_mod.render(blocks, "0.1")
    for needle in ("REG-BLOCK", "SEEDS-BLOCK", "MREC-BLOCK", "K-0000 | person | Owner", "NOTE-BLOCK", "registry 0.1"):
        assert needle in text
    assert "{{" not in text and "{{KNOWN}}" not in prompt_mod.PROMPT
    assert "- `value`:" in text and "M-REC" in text and '"match"' in text
    for banned in ("/Users/", "/home/", "OPENAI_API_KEY"):
        assert banned not in prompt_mod.PROMPT
    setup = model_mod.configure(env(tmp_path, GOOD))          # the module's own slot, no prompt given
    assert setup.model == "gpt-6.1-terra"


def test_an_empty_slot_is_still_refused_last():
    assert prompt_mod.filled("") is False and prompt_mod.digest("") == "-"
    blocks = prompt_mod.assemble(registry_text="REG", seeds_text="SEEDS", recorded_meeting_text=None, candidates_text="K",
                                 eligible_text="NOTE")
    assert "recorded_meeting" not in blocks and blocks["eligible_text"]["sha256"] == hashlib.sha256(b"NOTE").hexdigest()
    text = prompt_mod.render(blocks, "0.1", PROMPT)
    assert "Extract 0.1" in text and "REG" in text and "NOTE" in text and "(none)" in text
    assert prompt_mod.digest(PROMPT) == hashlib.sha256(PROMPT.encode()).hexdigest()


def test_the_module_is_called_with_the_file_alone_then_resolve_key_with_the_named_variable(tmp_path):
    calls = []

    class Spy:
        def extract_graph_job(self, environ):
            calls.append(("job", dict(environ)))
            return {"provider": "p", "protocol": "chat-completions", "base_url": "https://api.example.invalid/v1",
                    "model": "m", "request": None, "locality": "cloud", "layer": "synthetic", "key_env": "NAMED"}

        def resolve_key(self, job, environ):
            calls.append(("key", dict(environ)))
            return {"refused": "key_missing"}

    environ = {model_mod.CONFIG_VARIABLE: "/f", "NAMED": "v", "OTHER": "o", "OPENAI_API_KEY": "k"}
    with pytest.raises(model_mod.ConfigRefused):
        model_mod.configure(environ, module=Spy(), prompt=PROMPT)
    assert calls == [("job", {model_mod.CONFIG_VARIABLE: "/f"}), ("key", {model_mod.CONFIG_VARIABLE: "/f", "NAMED": "v"})]


def test_answer_files_need_exactly_one_content_id():
    ok = {"KOS_GRAPH_CHECKING": "1"}
    model_mod.require_checking(["a", "b"], ok, ["sha256:x"])
    for ids in ([], ["a", "b"]):
        with pytest.raises(UsageError) as caught:
            model_mod.require_checking(["a"], ok, ids)
        assert caught.value.reason == "answer_files_need_one_content"
    model_mod.require_checking([], ok, ["a", "b"])


def test_the_owner_layer_takes_the_models_its_rule_lists_and_no_other(tmp_path):
    # amendment 24 with amendment 26, rev 2: the file's rule for the owner's layer lists the models; the module names none
    owner = GOOD.replace('layer = "synthetic"', 'layer = "owner"').replace('layers = ["synthetic"]', 'layers = ["owner"]')
    other = owner.replace("gpt-6.1-terra", "gpt-6-luna") + 'models = ["gpt-6.1-terra"]\nrecorded = "an invented note"\n'
    assert reason(env(tmp_path, other)) == "job_without_egress"
    listed = owner + 'models = ["gpt-6.1-terra"]\nrecorded = "an invented note"\n'
    assert model_mod.configure(env(tmp_path, listed), prompt=PROMPT).model == "gpt-6.1-terra"
    assert model_mod.configure(env(tmp_path, GOOD.replace("gpt-6.1-terra", "gpt-6-luna")), prompt=PROMPT).model == "gpt-6-luna"


# ---- amendment 30: a model server on this Mac that needs a key (AC-22)

def local_models(tmp_path, url, with_key=True):
    keys = tmp_path / "local-stub.env"
    keys.write_text("LOCAL_STUB_KEY=invented-local-key\n")
    keys.chmod(0o600)
    key = f'key = {{ file = "{keys}", var = "LOCAL_STUB_KEY" }}\n' if with_key else ""
    return (HEAD + f'[providers.local_stub]\nprotocol = "chat-completions"\nlocality = "local"\nbase_url = "{url}"\n' + key +
            '[jobs.extract_graph]\nuse = ["local_stub:invented-model"]\n')


@pytest.mark.parametrize("base, host", [("http://127.0.0.1:9009/v1", "127.0.0.1"), ("http://[::1]:9009/v1", "::1"),
                                        ("https://127.0.0.1/v1", "127.0.0.1")])
def test_loopback_host_gives_the_host(base, host):
    assert model_mod.loopback_host(base) == host


@pytest.mark.parametrize("base", ["http://localhost:9009/v1", "http://127.0.0.2:9009/v1", "http://[::ffff:127.0.0.1]:9009/v1",
                                  "http://127.0.0.1:0/v1", "http://user@127.0.0.1:9009/v1", "http://127.0.0.1:9009/v1?x=1",
                                  "http://127.0.0.1:9009/v1#f", "ftp://127.0.0.1/v1", None, 7])
def test_loopback_host_refuses_everything_else(base):
    assert model_mod.loopback_host(base) is None


@pytest.mark.parametrize("url, host", [("http://127.0.0.1:9009/v1", "127.0.0.1"), ("http://[::1]:9009/v1", "::1")])
def test_a_keyed_local_provider_is_configured_with_its_loopback_host_and_key(tmp_path, url, host, capsys):
    setup = model_mod.configure(env(tmp_path, local_models(tmp_path, url), key=None), prompt=PROMPT)
    assert setup.host == host and setup.base_url == url
    assert setup.key.value() == "invented-local-key" and repr(setup.key) == "<key>"
    model_mod.log_configured(setup)
    err = capsys.readouterr().err
    assert "MODEL_CONFIGURED" in err and "locality=local" in err and f"host={host}" in err and "key=found" in err
    for forbidden in ("invented-local-key", "LOCAL_STUB_KEY", "local-stub.env", "9009"):
        assert forbidden not in err


@pytest.mark.parametrize("base, locality, refused", [
    ("http://api.example.invalid/v1", "local", True), ("https://api.example.invalid/v1", "local", True),
    ("http://localhost:9009/v1", "local", True), ("http://127.0.0.1:9009/v1", "cloud", True),
    ("http://127.0.0.1:9009/v1", "local", False), ("https://api.example.invalid/v1", "cloud", False)])
def test_locality_picks_the_host_rule(base, locality, refused):
    stubbed = SimpleNamespace(extract_graph_job=lambda environ: {
        "provider": "p", "protocol": "chat-completions", "base_url": base, "model": "m", "request": None,
        "locality": locality, "layer": "synthetic", "key_env": "K"},
        resolve_key=lambda job, environ: SimpleNamespace(value=lambda: "k"))
    if refused:
        with pytest.raises(model_mod.ConfigRefused) as caught:
            model_mod.configure({}, module=stubbed, prompt=PROMPT)
        assert caught.value.reason == "base_url_not_https"
    else:
        assert model_mod.configure({}, module=stubbed, prompt=PROMPT).host


def test_a_keyless_local_provider_on_loopback_is_configured_without_a_key(tmp_path):
    """SPEC-327 D7: it was `key_not_referenced`; a local server on loopback that takes no key now serves the direct route."""
    setup = model_mod.configure(env(tmp_path, local_models(tmp_path, "http://127.0.0.1:9009/v1", with_key=False), key=None), prompt=PROMPT)
    assert setup.key.value() is None and setup.host == "127.0.0.1"


def test_a_keyless_local_provider_logs_key_none_and_a_keyed_one_key_found(tmp_path, capsys):
    """SPEC-327 AC-5: `key=` follows the setup that decides whether an Authorization header is sent; no key, no name, no file is logged."""
    setup = model_mod.configure(env(tmp_path, local_models(tmp_path, "http://127.0.0.1:9009/v1", with_key=False), key=None), prompt=PROMPT)
    model_mod.log_configured(setup)
    err = capsys.readouterr().err
    assert "MODEL_CONFIGURED" in err and "key=none" in err and "key=found" not in err and "locality=local" in err


def test_the_modules_loopback_equals_the_models_modules():
    loaded = model_mod.load_module()
    assert loaded is not None and model_mod.LOOPBACK == loaded.LOOPBACK


def test_egress_for_a_local_provider_is_scope_all_with_every_digest_true(tmp_path):
    setup = model_mod.configure(env(tmp_path, local_models(tmp_path, "http://127.0.0.1:9009/v1"), key=None), prompt=PROMPT)
    refused, answer_ = model_mod.egress_check(setup, "content:" + "a" * 64, also=("b" * 64, "c" * 64))
    assert refused is None and answer_["allowed"] is True and answer_["scope"] == "all"
    assert answer_["also"] == {"b" * 64: True, "c" * 64: True}


def test_one_authorization_header_per_request_through_the_real_transport_to_a_loopback_stub(tmp_path):
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            seen.append((self.path, self.headers.get_all("Authorization")))
            data = json.dumps({"choices": [{"message": {"content": "{}"}}], "usage": {}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/v1"
        setup = model_mod.configure(env(tmp_path, local_models(tmp_path, url), key=None), prompt=PROMPT)
        model_mod.ModelSource(setup, model_mod.HttpTransport(deadline=5), lambda s: None, run="r1").get(1, "invented prompt")
    finally:
        server.shutdown()
    assert seen == [("/v1/chat/completions", ["Bearer invented-local-key"])]

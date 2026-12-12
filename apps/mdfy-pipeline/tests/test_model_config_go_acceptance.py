"""SPEC-064 sixth amendment, AC-16 (the refused routes, the example block), AC-19 (the owner block), AC-20 (switching), and SPEC-099
AC-11 (Enrich admits the Go route and today's OpenRouter route, nothing in between). Invented files; nothing is sent."""
import hashlib
import json
from pathlib import Path

import pytest

from memory_os import door_steps, harness_enrich, model_config
from memory_os.model_config import HARNESS_PINNED_REQUEST, harness_route
from memory_os.model_roles import ModelRoles
from test_harness_amendment10 import ALL_TEXT, DIGEST, ROUTE_TEXT, Trace, media_item, models_text, spy_run
from test_model_config import HEAD, load, reasons, write

EXAMPLE = Path(__file__).resolve().parents[3] / "docs" / "models.example.toml"
START = "# [providers.opencode_go_chat]"
END = "# ---- egress:"
JOBS3 = ("harness_generate", "harness_review", "extract_graph_harness")


def go_block(tmp_path, layer="owner"):
    """The example's Flash-on-another-provider block, uncommented, with its placeholder key file made and its rules' layer set."""
    text = EXAMPLE.read_text()
    lines = text[text.index(START):text.index(END)].splitlines()
    block = "\n".join(line[2:] if line.startswith("# ") else ("" if line == "#" else line) for line in lines)
    key = tmp_path / "opencode.env"
    key.write_text("OPENCODE_API_KEY=invented-go-key\n")
    key.chmod(0o600)
    return block.replace("/Users/USER/path/to/opencode.env", str(key)).replace('layers = ["owner"]', f'layers = ["{layer}"]')


def go_file(tmp_path, layer="owner"):
    return HEAD.replace("synthetic", layer) + go_block(tmp_path, layer)


def env_of(tmp_path, text, name="models.toml"):
    return {"KOS_MODELS_CONFIG": write(tmp_path, text, name=name), "STUB_KEY": "invented-key"}


# --- the example's Go block loads when uncommented with placeholder keys -------------------------------------------------------

def test_the_example_go_block_loads_when_uncommented_and_routes_the_three_harness_jobs(tmp_path):
    text = go_file(tmp_path)
    eff = load(tmp_path, text, keys="skip")
    assert not eff.errors, reasons(eff)
    for name in JOBS3:
        route = harness_route(env_of(tmp_path, text), name)
        assert route["provider"] == "opencode_go_messages" and route["host"] == "opencode.ai", route
        assert route["path"] == "/inference/go/anthropic/v1/messages" and route["upstream_pin"] is False
    assert harness_route(env_of(tmp_path, text), "read_pages") == {"refused": "route_refused"}


# --- AC-16: the refused routes, the reserved keys -----------------------------------------------------------------------------

def openrouter_file(tmp_path, base="https://openrouter.ai/api/v1", extra="", tables=None, review=True):
    pinned = "provider = { order = [\"Wafer\", \"DeepInfra\"], allow_fallbacks = true }\n"
    lower = "provider = { order = [\"wafer\", \"deepinfra\"], allow_fallbacks = false }\n"
    text = (HEAD + f'[providers.openrouter]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "{base}"\n'
            f'key = {{ env = "STUB_KEY" }}\n{extra}')
    for name in JOBS3:
        table = (tables or {}).get(name, lower if name == "extract_graph_harness" else pinned)
        text += f'[jobs.{name}]\nuse = ["openrouter:deepseek/deepseek-v4.1-flash"]\n'
        if table:
            text += f"[jobs.{name}.request]\n{table}"
    return text + '[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'


def test_ac16_the_pinned_files_are_admitted_with_openrouters_recipient(tmp_path):
    env = env_of(tmp_path, openrouter_file(tmp_path))
    for name in JOBS3:
        route = harness_route(env, name)
        assert (route["host"], route["path"], route["upstream_pin"]) == ("openrouter.ai", "/api/v1/messages", True), route
        assert (route["session_header"], route["settled_cost"], route["drawn_allowance"]) == (None, ["cost"], None)


def test_ac16_eighteen_altered_calls_are_each_route_refused(tmp_path):
    refused = {"refused": "route_refused"}
    go = go_file(tmp_path, "synthetic")
    altered = []
    a_no_cost = go.replace('settled_cost = "usage.opencode.list_cost"\n', "")
    a_model = go.replace("deepseek-v4.1-flash\"]", "deepseek-v4.2\"]")
    a_openrouter = go.replace("https://opencode.ai/inference/go/anthropic/v1", "https://openrouter.ai/api/v1")
    for text in (a_no_cost, a_model, a_openrouter):
        altered += [(text, name) for name in JOBS3]
    altered.append((openrouter_file(tmp_path, tables={"harness_generate": ""}), "harness_generate"))
    altered.append((openrouter_file(tmp_path, tables={"harness_generate": 'provider = { order = ["wafer", "deepinfra"], allow_fallbacks = false }\n'}),
                    "harness_generate"))
    for text in (openrouter_file(tmp_path, base="https://openrouter.example/api/v1"),
                 openrouter_file(tmp_path, extra='session_header = "x-opencode-session"\n')):
        altered += [(text, name) for name in JOBS3]
    altered.append((go, "read_pages"))
    assert len(altered) == 18
    for index, (text, name) in enumerate(altered):
        assert harness_route(env_of(tmp_path, text, f"m{index}.toml"), name) == refused, (index, name)


def test_ac16_thinking_in_a_harness_request_is_reserved(tmp_path):
    go = go_file(tmp_path, "synthetic")
    text = go.replace("# no [jobs.harness_generate.request]", "") + '[jobs.harness_generate.request]\nthinking = { type = "enabled" }\n'
    assert ("request_param_reserved", "jobs.harness_generate.request.thinking", None) in reasons(load(tmp_path, text))


def test_ac16_the_go_key_name_on_a_local_provider_is_refused(tmp_path):
    key = tmp_path / "other.env"
    key.write_text("OPENCODE_API_KEY=invented\n")
    key.chmod(0o600)
    text = HEAD + ('[providers.mac]\nprotocol = "chat-completions"\nlocality = "local"\nbase_url = "http://127.0.0.1:9001/v1"\n'
                   f'key = {{ file = "{key}", var = "OPENCODE_API_KEY" }}\n')
    assert "key_on_local_provider" in [r for r, _, _ in reasons(load(tmp_path, text))]


# --- AC-19: the owner's layer sends to Go only by a rule that names it, the model and the recorded consent ----------------------

def rules_of(text):
    head, *rules = text.split("[[egress]]")
    return head, ["[[egress]]" + rule for rule in rules]


def reasons_of(tmp_path, text):
    return [(r, p) for r, p, _ in reasons(load(tmp_path, text, keys="skip"))]


def test_ac19_the_owner_block_as_written_has_three_leaves_with_the_recorded_text(tmp_path):
    text = go_file(tmp_path)
    eff = load(tmp_path, text, keys="skip")
    assert not eff.errors, reasons(eff)
    leaves = model_config.report(eff, environ={})["leaves"]
    assert [(leaf["to"], sorted(leaf["material"])) for leaf in leaves] == [
        ("opencode_go_messages", ["text", "transcripts"]), ("opencode_go_chat", ["pages", "text", "transcripts"]),
        ("opencode_go_chat", ["queries", "text", "transcripts"])]
    assert all(leaf["recorded"] == "where the owner's consent is written" for leaf in leaves)


def test_ac19_a_missing_rule_a_blank_record_and_a_wrong_model_are_refused(tmp_path):
    head, (first, second, third) = rules_of(go_file(tmp_path))
    without = reasons_of(tmp_path, head + second + third)
    assert {("job_without_egress", f"jobs.{n}.use") for n in JOBS3} <= set(without)
    blank = first.replace("where the owner's consent is written", "")
    assert "field_missing" in [r for r, _ in reasons_of(tmp_path, head + blank + second + third)]
    other = first.replace('models = ["deepseek-v4.1-flash"]', 'models = ["other-model"]')
    assert {("job_without_egress", f"jobs.{n}.use") for n in JOBS3} <= set(reasons_of(tmp_path, head + other + second + third))
    no_answer = reasons_of(tmp_path, head + first + second)
    assert [p for r, p in no_answer if r == "job_without_egress"] == ["jobs.answer.use"]


def test_ac19_without_transcripts_in_the_rule_a_recording_ends_speech_text_not_authorized(tmp_path, monkeypatch):
    head, (first, second, third) = rules_of(go_file(tmp_path))
    text = head + first.replace('material = ["text", "transcripts"]', 'material = ["text"]') + second + third
    roles = ModelRoles.from_env(env_of(tmp_path, text))
    calls = spy_run(monkeypatch)
    trace = Trace()
    result = door_steps._describe_harness(media_item(tmp_path), roles, trace, 10**12, None, "owner")
    assert (result.outcome, result.reason) == ("skipped", "speech_text_not_authorized") and not calls


# --- AC-20: switching the Flash jobs between OpenRouter and Go is a change of the models file only ----------------------------

def starts_of(tmp_path, text, name):
    roles = ModelRoles.from_env(env_of(tmp_path, text, name))
    return harness_enrich.authorize(roles, "synthetic", DIGEST)


def test_ac20_the_recipient_and_the_key_follow_the_file_in_both_directions(tmp_path):
    go = go_file(tmp_path, "synthetic")
    openrouter = models_text(rules=ALL_TEXT)
    seen = []
    for index, text in enumerate((go, openrouter, go)):
        keys = starts_of(tmp_path, text, f"switch{index}.toml")
        seen.append((keys.recipient["host"], keys.recipient["upstream_pin"], tuple(keys)))
    assert seen[0] == ("opencode.ai", False, ("invented-go-key",) * 2)
    assert seen[1] == ("openrouter.ai", True, ("invented-key",) * 2)
    assert seen[2] == seen[0]


# --- SPEC-099 AC-11 at the door, through `authorize` ------------------------------------------------------------------------

def test_ac11_the_go_and_the_openrouter_route_are_admitted_with_the_recipient_of_harness_route(tmp_path):
    go = go_file(tmp_path, "synthetic")
    for name, text, pinned in (("go.toml", go, False), ("or.toml", models_text(rules=ALL_TEXT), True)):
        env = env_of(tmp_path, text, name)
        keys = harness_enrich.authorize(ModelRoles.from_env(env), "synthetic", DIGEST)
        assert keys.recipient == harness_route(env, "harness_generate") and keys.recipient["upstream_pin"] is pinned
    assert harness_enrich.MODEL == "deepseek/deepseek-v4.1-flash"        # the model both notes record, as one constant


@pytest.mark.parametrize("what", ["no_cost", "no_request", "openrouter_example", "lower_table", "review_elsewhere"])
def test_ac11_five_other_files_end_route_refused_and_nothing_is_sent(tmp_path, what):
    go = go_file(tmp_path, "synthetic")
    if what == "no_cost":
        text = go.replace('settled_cost = "usage.opencode.list_cost"\n', "")
    elif what == "no_request":
        text = models_text(rules=ALL_TEXT).replace(ROUTE_TEXT.format(job="harness_generate"), "", 1)
    elif what == "openrouter_example":
        text = models_text(rules=ALL_TEXT, base_url="https://openrouter.example/api/v1")
    elif what == "lower_table":
        text = models_text(rules=ALL_TEXT).replace('order = ["Wafer", "DeepInfra"], allow_fallbacks = true',
                                                   'order = ["wafer", "deepinfra"], allow_fallbacks = false', 1)
    else:
        text = go.replace('[jobs.harness_review]\nuse = ["opencode_go_messages:deepseek-v4.1-flash"]',
                          '[jobs.harness_review]\nuse = ["opencode_go_chat:deepseek-v4.1-flash"]')
    roles = ModelRoles.from_env(env_of(tmp_path, text))
    with pytest.raises(harness_enrich.HarnessFailure) as refusal:
        harness_enrich.authorize(roles, "synthetic", DIGEST)
    assert (refusal.value.reason, refusal.value.detail) == ("egress_not_allowed", "route_refused"), what

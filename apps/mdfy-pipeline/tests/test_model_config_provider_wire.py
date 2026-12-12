"""What a provider declares about its wire (SPEC-064, sixth amendment of 2026-12-12; AC-16, AC-19, AC-20): `session_header`,
`settled_cost`, `drawn_allowance`, the `messages` protocol and `harness_route`. Invented files only; nothing is sent."""

import pytest

from memory_os import model_config
from memory_os.model_config import HARNESS_PINNED_REQUEST, answer_job, extract_graph_job, harness_route
from test_model_config import HEAD, load, reasons, write

OWNER = HEAD.replace("synthetic", "owner")
WIRE = ('session_header = "x-opencode-session"\nsettled_cost = "usage.opencode.list_cost"\n'
        'drawn_allowance = "usage.opencode.allowance"\n')
GO_MESSAGES = ('[providers.go_messages]\nprotocol = "messages"\nlocality = "cloud"\n'
               'base_url = "https://go.example.com/anthropic/v1"\nkey = { env = "STUB_KEY" }\n' + WIRE)
GO_CHAT = ('[providers.go_chat]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
           'base_url = "https://go.example.com/openai/v1"\nkey = { env = "STUB_KEY" }\n' + WIRE)
OPENROUTER = ('[providers.openrouter]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
              'base_url = "https://openrouter.ai/api/v1"\nkey = { env = "STUB_KEY" }\n')
HARNESS_JOBS = ('[jobs.harness_generate]\nuse = ["go_messages:deepseek-v4.1-flash"]\n'
                '[jobs.harness_review]\nuse = ["go_messages:deepseek-v4.1-flash"]\n'
                '[jobs.extract_graph_harness]\nuse = ["go_messages:deepseek-v4.1-flash"]\n')
RULES = ('[[egress]]\nto = "go_messages"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'
         '[[egress]]\nto = "go_chat"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'
         '[[egress]]\nto = "go_chat"\nlayers = ["synthetic"]\nmaterial = ["text", "transcripts", "queries"]\nmodels = ["deepseek-v4.1-flash"]\nsources = "all"\n')
FILE = HEAD + GO_MESSAGES + GO_CHAT + HARNESS_JOBS + RULES


def environ(tmp_path, text):
    return {"KOS_MODELS_CONFIG": write(tmp_path, text), "STUB_KEY": "invented-key"}


def test_a_provider_declares_its_three_fields_and_the_file_is_valid(tmp_path):
    eff = load(tmp_path, FILE)
    assert not eff.errors, reasons(eff)
    provider = eff.providers["go_messages"]
    assert (provider.session_header, provider.settled_cost, provider.drawn_allowance) == (
        "x-opencode-session", "usage.opencode.list_cost", "usage.opencode.allowance")


@pytest.mark.parametrize("line", [
    'session_header = "X-Session"', 'session_header = "x-' + "a" * 41 + '"', "session_header = 3",
    'settled_cost = "cost"', 'settled_cost = "usage.a.b.c.d"', 'settled_cost = "usage.Cost"',
    "drawn_allowance = 3", 'drawn_allowance = "usage"'])
def test_a_field_out_of_form_is_field_type_invalid(tmp_path, line):
    text = HEAD + GO_CHAT.split("session_header")[0] + line + "\n"
    assert ("field_type_invalid" in [r for r, _, _ in reasons(load(tmp_path, text))])


def test_the_fields_are_not_for_a_local_runtime(tmp_path):
    text = HEAD + ('[providers.w]\nprotocol = "whisper-cpp"\nlocality = "local"\nweights = "/Users/USER/w.bin"\n'
                   'session_header = "x-s"\n')
    assert "field_not_for_protocol" in [r for r, _, _ in reasons(load(tmp_path, text))]


def test_the_declared_route_is_admitted_and_names_the_recipient(tmp_path):
    env = environ(tmp_path, FILE)
    route = harness_route(env, "harness_generate")
    assert route["provider"] == "go_messages" and route["host"] == "go.example.com" and route["port"] == 443
    assert route["path"] == "/anthropic/v1/messages" and route["model"] == "deepseek-v4.1-flash"
    assert route["upstream_pin"] is False and route["session_header"] == "x-opencode-session"
    assert route["settled_cost"] == ["opencode", "list_cost"] and route["drawn_allowance"] == ["opencode", "allowance"]


def test_the_pinned_route_is_openrouters_exact_table(tmp_path):
    jobs = "".join(f'[jobs.{n}]\nuse = ["openrouter:deepseek/deepseek-v4.1-flash"]\n[jobs.{n}.request]\nprovider = '
                   + ("{ order = [\"Wafer\", \"DeepInfra\"], allow_fallbacks = true }\n" if n != "extract_graph_harness"
                      else "{ order = [\"wafer\", \"deepinfra\"], allow_fallbacks = false }\n")
                   for n in ("harness_generate", "harness_review", "extract_graph_harness"))
    rule = '[[egress]]\nto = "openrouter"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'
    env = environ(tmp_path, HEAD + OPENROUTER + jobs + rule)
    for name in ("harness_generate", "harness_review", "extract_graph_harness"):
        route = harness_route(env, name)
        assert route["upstream_pin"] is True and route["host"] == "openrouter.ai", (name, route)
    assert HARNESS_PINNED_REQUEST["harness_generate"] == HARNESS_PINNED_REQUEST["harness_review"]


@pytest.mark.parametrize("change", [
    ("settled_cost = \"usage.opencode.list_cost\"\n", "settled_cost = \"usage.cost\"\n"),   # the default is not its own figure
    ("https://go.example.com/anthropic/v1", "http://go.example.com/anthropic/v1"),
    ("https://go.example.com/anthropic/v1", "https://openrouter.ai/api/v1"),               # OpenRouter's host with fields: neither branch
    ('use = ["go_messages:deepseek-v4.1-flash"]\n[jobs.harness_review]', 'use = ["go_messages:other-model"]\n[jobs.harness_review]')])
def test_a_route_that_is_neither_branch_is_refused(tmp_path, change):
    text = FILE.replace(*change)
    assert harness_route(environ(tmp_path, text), "harness_generate") == {"refused": "route_refused"}


def test_a_declared_route_with_a_request_table_is_refused(tmp_path):
    text = FILE + '[jobs.harness_generate.request]\nreasoning_effort = "low"\n'
    assert harness_route(environ(tmp_path, text), "harness_generate") == {"refused": "route_refused"}


def test_an_unknown_job_name_is_refused(tmp_path):
    assert harness_route(environ(tmp_path, FILE), "read_pages") == {"refused": "route_refused"}


def test_a_messages_provider_serves_only_the_three_harness_jobs(tmp_path):
    text = FILE + '[jobs.read_pages]\nuse = ["go_messages:deepseek-v4.1-flash"]\n'
    assert "job_protocol_mismatch" in [r for r, _, _ in reasons(load(tmp_path, text))]


def test_the_graph_and_answer_jobs_carry_the_three_keys(tmp_path):
    text = FILE + ('[jobs.extract_graph]\nuse = ["go_chat:deepseek-v4.1-flash"]\n'
                   '[jobs.answer]\nuse = ["go_chat:deepseek-v4.1-flash"]\nspend_cap_per_answer = 0.02\nspend_cap_per_day = 1.0\n')
    keys = tmp_path / "go.env"
    keys.write_text("GO_KEY=invented\n")
    keys.chmod(0o600)
    text = text.replace('base_url = "https://go.example.com/openai/v1"\nkey = { env = "STUB_KEY" }',
                        f'base_url = "https://go.example.com/openai/v1"\nkey = {{ file = "{keys}", var = "GO_KEY" }}')
    env = environ(tmp_path, text)
    assert not model_config.load(env, keys="skip").errors, reasons(model_config.load(env, keys="skip"))
    for answer in (extract_graph_job(env), answer_job(env)):
        assert answer["session_header"] == "x-opencode-session" and answer["settled_cost"] == "usage.opencode.list_cost"
        assert answer["drawn_allowance"] == "usage.opencode.allowance", answer
    assert extract_graph_job(env)["protocol"] == "chat-completions"


def test_ac16_b_the_four_bad_fields_and_the_local_one_give_exactly_these_reasons_at_these_paths(tmp_path):
    def http(name, line):
        return (f'[providers.{name}]\nprotocol = "chat-completions"\nlocality = "cloud"\n'
                f'base_url = "https://{name}.example.com/v1"\nkey = {{ env = "STUB_KEY" }}\n{line}\n')
    text = (HEAD + http("p_session", 'session_header = "X-Session"') + http("p_cost", 'settled_cost = "cost"')
            + http("p_deep", 'settled_cost = "usage.a.b.c.d"') + http("p_allowance", "drawn_allowance = 3")
            + '[providers.w]\nprotocol = "whisper-cpp"\nlocality = "local"\nweights = "/Users/USER/w.bin"\nsession_header = "x-s"\n')
    found = sorted((reason, path) for reason, path, _ in reasons(load(tmp_path, text)))
    assert found == [("field_not_for_protocol", "providers.w.session_header"),
                     ("field_type_invalid", "providers.p_allowance.drawn_allowance"),
                     ("field_type_invalid", "providers.p_cost.settled_cost"),
                     ("field_type_invalid", "providers.p_deep.settled_cost"),
                     ("field_type_invalid", "providers.p_session.session_header")]

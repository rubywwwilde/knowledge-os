"""SPEC-092, AC-1: the check reports each job's material, the egress rules that could match it and the describe routes;
`door_steps.describe` takes the Harness branch exactly when `routes` says `harness`. Invented files and keys only."""

import itertools
import json
from types import SimpleNamespace

import pytest

from memory_os import door_steps, model_config
from test_model_config import HEAD, OPENAI, LOCAL, RULE, WHISPER, write

DIGEST = "c" * 64
TEXT_ALL = '[[egress]]\nto = "openai"\nlayers = ["synthetic", "owner"]\nmaterial = ["text"]\nsources = "all"\nmodels = ["m-one"]\nrecorded = "2026-12-01"\n'
TEXT_LISTED = (f'[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text", "pages"]\nsources = "listed"\n'
               f'listed = [{{ sha256 = "{DIGEST}" }}]\n')
TRANSCRIPTS = '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["transcripts"]\nsources = "all"\n'
JOBS = ('[jobs.harness_generate]\nuse = ["openai:m-one"]\n[jobs.read_pages]\nuse = ["openai:m-two"]\n'
        '[jobs.recognize_speech]\nuse = ["whisper_local"]\n')
HARNESS = '[jobs.harness_generate]\nuse = ["openai:m-one"]\n[jobs.harness_review]\nuse = ["openai:m-one"]\n'


def checked(tmp_path, text, environ=None):
    environ = {"KOS_MODELS_CONFIG": write(tmp_path, text), **(environ or {})}
    eff = model_config.load(environ, keys="defer")
    assert eff.valid, [e.reason for e in eff.errors]
    return eff, model_config.report(eff, environ=environ)


def row(answer, name):
    return next(each for each in answer["jobs"] if each["job"] == name)


def test_a_job_on_a_forwarding_proxy_takes_the_rules_of_the_provider_it_forwards_to(tmp_path):
    proxy = ('[providers.proxy]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "http://127.0.0.1:9/v1"\n'
             'forwards_to = "openai"\n')
    text = HEAD + OPENAI + proxy + '[jobs.harness_generate]\nuse = ["proxy:m-one"]\n' + TEXT_ALL
    _, answer = checked(tmp_path, text)
    assert row(answer, "harness_generate")["rules"] == [0]
    assert row(answer, "harness_generate")["egress"] == "all"


def test_an_off_job_and_a_local_job_have_no_rules(tmp_path):
    text = HEAD + OPENAI + LOCAL + '[jobs.harness_generate]\nuse = ["mac_llm:m-local"]\n[jobs.read_pages]\nuse = []\n' + TEXT_ALL
    _, answer = checked(tmp_path, text)
    assert row(answer, "harness_generate")["rules"] == [] and row(answer, "harness_generate")["egress"] == "local"
    assert row(answer, "read_pages")["rules"] == []


def matrix():
    for profile, layer, harness, generate in itertools.product((None, "synthetic", "owner", ""), ("synthetic", "owner"),
                                                                (True, False), (True, False)):
        yield profile, layer, harness, generate


def file_for(layer, harness, generate):
    rule = ('[[egress]]\nto = "openai"\nlayers = ["%s"]\nmaterial = ["text", "transcripts"]\nsources = "all"\n'
            'models = ["m-one"]\nrecorded = "2026-12-01"\n' % layer)
    text = HEAD.replace("synthetic", layer) + OPENAI + rule
    text += HARNESS if harness else ""
    text += '[jobs.harness_generate]\nuse = ["openai:m-one"]\n' if generate and not harness else ""
    return text


def test_material_lists_what_each_job_sends_and_recognize_speech_sends_nothing(tmp_path):
    _, answer = checked(tmp_path, HEAD + OPENAI + WHISPER + JOBS + RULE)
    assert row(answer, "harness_generate")["material"] == ["text"]
    assert row(answer, "read_pages")["material"] == ["pages"]
    assert row(answer, "recognize_speech")["material"] == []
    assert row(answer, "embed")["material"] == ["text", "transcripts", "queries"]
    assert row(answer, "extract_graph")["material"] == ["text"]
    assert {"enrich_text", "summarize_speech", "direct_summary"}.isdisjoint(each["job"] for each in answer["jobs"])


def test_rules_are_the_positions_in_leaves_of_the_rules_that_could_match(tmp_path):
    _, answer = checked(tmp_path, HEAD + OPENAI + WHISPER + JOBS + TEXT_ALL + TEXT_LISTED + TRANSCRIPTS)
    assert [leaf["sources"] for leaf in answer["leaves"]] == ["all", "listed", "all"]
    # text, model m-one: the `all` rule (it names m-one); the listed rule has no `models`, so it matches too
    assert row(answer, "harness_generate")["rules"] == [0, 1]
    assert row(answer, "harness_generate")["egress"] == "all"
    # pages, model m-two: the first rule names m-one only, the listed rule carries pages
    assert row(answer, "read_pages")["rules"] == [1]
    assert row(answer, "read_pages")["egress"] == "listed"
    # local, not configured and the recogniser: no rule; the transcripts rule (position 2) belongs to no job's material
    assert row(answer, "recognize_speech")["rules"] == []
    assert row(answer, "embed")["rules"] == []
    assert row(answer, "extract_graph")["rules"] == []
    assert not any(2 in each["rules"] for each in answer["jobs"])


@pytest.mark.parametrize("profile, layer, harness, generate", list(matrix()))
def test_routes_over_the_matrix_and_describe_takes_the_harness_exactly_when_they_say_so(
        tmp_path, monkeypatch, profile, layer, harness, generate):
    environ = {} if profile is None else {"MEMORY_OS_DSH_PROFILE": profile}
    eff, answer = checked(tmp_path, file_for(layer, harness, generate), environ)
    expected_text = "harness" if profile is not None else "none"
    expected_media = "harness" if profile is not None and (layer == "synthetic" or (layer == "owner" and profile == "owner")) else "none"
    assert answer["routes"] == {"text": expected_text, "media": expected_media}
    assert model_config.describe_routes(eff, environ) == answer["routes"]

    # `describe`, both kinds, with the Harness stubbed; a route `none` skips with a stated reason and sends nothing
    monkeypatch.delenv("MEMORY_OS_DSH_PROFILE", raising=False)
    if profile is not None:
        monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", profile)
    monkeypatch.setattr(door_steps, "_describe_harness", lambda *a, **k: "HARNESS")
    roles = SimpleNamespace(effective=eff)
    for kind, item in (("text", {"kind": "text", "sha256": DIGEST}),
                       ("media", {"kind": "media", "source": "/invented", "sha256": DIGEST})):
        result = door_steps.describe(item, roles, lambda *a, **k: None, 1e12)
        if answer["routes"][kind] == "harness":
            assert result == "HARNESS"
        else:
            assert (result.outcome, result.reason) == ("skipped", "model_not_configured")


def test_the_profile_set_with_the_harness_jobs_not_configured_still_ends_in_the_harness_branch(tmp_path, monkeypatch):
    eff, answer = checked(tmp_path, file_for("synthetic", False, True), {"MEMORY_OS_DSH_PROFILE": "synthetic"})
    assert answer["routes"]["text"] == "harness"      # not decided by the jobs' state: `harness_generate` is configured, `harness_review` is not
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    seen = []
    monkeypatch.setattr(door_steps, "_describe_harness", lambda *a, **k: seen.append(a[0]["kind"]) or "HARNESS")
    roles = SimpleNamespace(effective=eff)
    assert door_steps.describe({"kind": "text"}, roles, lambda *a, **k: None, 1e12) == "HARNESS"
    assert seen == ["text"]


def test_no_effective_configuration_means_no_harness_media_and_no_routes_but_the_profile_text(tmp_path):
    assert model_config.harness_media_allowed(None) is False
    assert model_config.describe_routes(None, {}) == {"text": "none", "media": "none"}
    assert model_config.describe_routes(None, {"MEMORY_OS_DSH_PROFILE": ""}) == {"text": "harness", "media": "none"}


def test_the_check_keeps_every_field_it_had_and_adds_routes_material_and_rules(tmp_path):
    _, answer = checked(tmp_path, HEAD + OPENAI + WHISPER + JOBS + RULE)
    assert list(answer)[:3] == ["version", "valid", "origin"]
    old = {"job", "state", "provider", "model", "protocol", "locality", "key_source", "key", "weights", "request",
           "request_sha256", "egress", "listed", "same_as", "origin", "reason"}
    for each in answer["jobs"]:
        assert old <= set(each) and {"material", "rules"} <= set(each)
    assert json.loads(json.dumps(answer)) == answer

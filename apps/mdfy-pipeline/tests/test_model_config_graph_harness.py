"""The `extract_graph_harness` job of the models file (SPEC-089): its own job beside `extract_graph`, answered by the same
functions with a name, judged by the same egress rules, and starting the pipeline as before. Invented files and keys only."""

from memory_os import model_config
from memory_os.model_config import ResolvedKey, extract_graph_allows, extract_graph_job, resolve_key
from test_model_config import HEAD, OPENAI, load, reasons, write

HARNESS_JOB = '[jobs.extract_graph_harness]\nuse = ["openai:gpt-6.1-terra"]\n'
GRAPH_JOB = '[jobs.extract_graph]\nuse = ["openai:gpt-6.1-terra"]\n'
TEXT_RULE = '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'


def environ_for(tmp_path, text, **more):
    return {"KOS_MODELS_CONFIG": write(tmp_path, text), **more}


def test_the_job_is_known_and_answered_by_name(tmp_path):
    environ = environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + HARNESS_JOB + TEXT_RULE)
    assert "extract_graph_harness" in model_config.JOBS and "extract_graph_harness" in model_config.GRAPH_JOBS
    answer = extract_graph_job(environ, "extract_graph_harness")
    assert answer["model"] == "gpt-6.1-terra" and answer["layer"] == "synthetic" and answer["key_env"] == "STUB_KEY"
    assert extract_graph_job(environ) == extract_graph_job(environ, "extract_graph")


def test_without_the_job_the_name_is_not_configured_and_the_direct_job_is_unchanged(tmp_path):
    environ = environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + TEXT_RULE)
    assert "refused" in extract_graph_job(environ, "extract_graph_harness")
    assert "refused" not in extract_graph_job(environ)


def test_the_key_of_the_job_is_resolved_from_its_own_variable(tmp_path):
    environ = environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + HARNESS_JOB + TEXT_RULE, STUB_KEY="invented-key")
    job = extract_graph_job(environ, "extract_graph_harness")
    key = resolve_key(job, environ)
    assert isinstance(key, ResolvedKey) and key.value() == "invented-key" and repr(key) == "<key>"


def test_a_job_on_a_cloud_provider_needs_an_egress_rule_like_the_direct_one(tmp_path):
    text = HEAD + OPENAI + GRAPH_JOB + HARNESS_JOB
    assert ("job_without_egress", "jobs.extract_graph_harness.use", None) in reasons(load(tmp_path, text))
    assert extract_graph_job(environ_for(tmp_path, text), "extract_graph_harness") == {"refused": "job_without_egress"}


def test_the_egress_question_is_asked_for_the_named_job(tmp_path):
    environ = environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + HARNESS_JOB + TEXT_RULE)
    job = extract_graph_job(environ, "extract_graph_harness")
    answer = extract_graph_allows(job, "a" * 64, environ, "text", {}, "extract_graph_harness")
    assert answer.get("allowed") is True


# ---- `app_spend_cap`: the Update graph button's route and cap (SPEC-089 Amendment 1, AC-10) ----------------------

import json

import pytest

from memory_os.cli import main

OWNER_HEAD = HEAD.replace("synthetic", "owner")
OWNER_RULE = ('[[egress]]\nto = "openai"\nlayers = ["owner"]\nmaterial = ["text"]\nsources = "all"\n'
              'models = ["gpt-6.1-terra"]\nrecorded = "invented"\n')


def capped(value, use='use = ["openai:gpt-6.1-terra"]\n'):
    return f"[jobs.extract_graph_harness]\n{use}app_spend_cap = {value}\n"


def harness_row(tmp_path, text):
    eff = load(tmp_path, text)
    return eff, {row["job"]: row for row in model_config.report(eff)["jobs"]}["extract_graph_harness"]


def test_the_row_carries_the_cap_only_when_the_file_gives_it(tmp_path):
    base = HEAD + OPENAI + GRAPH_JOB
    _, none = harness_row(tmp_path, base + HARNESS_JOB + TEXT_RULE)
    assert none["app_spend_cap"] is None and none["state"] == "configured"
    eff, given = harness_row(tmp_path, base + capped("0.08") + TEXT_RULE)
    assert eff.valid and given["app_spend_cap"] == 0.08 and given["state"] == "configured"
    eff, off = harness_row(tmp_path, base + capped("0.08", "use = []\n") + TEXT_RULE)
    assert eff.valid and off["app_spend_cap"] == 0.08 and off["state"] == "off"
    eff, whole = harness_row(tmp_path, base + capped("1") + TEXT_RULE)
    assert eff.valid and whole["app_spend_cap"] == 1 and isinstance(whole["app_spend_cap"], int)
    _, undeclared = harness_row(tmp_path, base + TEXT_RULE)
    assert undeclared["app_spend_cap"] is None and undeclared["state"] == "not_configured"


def test_only_the_harness_row_has_the_key(tmp_path):
    eff = load(tmp_path, HEAD + OPENAI + GRAPH_JOB + capped("0.08") + TEXT_RULE)
    rows = {row["job"]: row for row in model_config.report(eff)["jobs"]}
    assert [name for name, row in rows.items() if "app_spend_cap" in row] == ["extract_graph_harness"]


@pytest.mark.parametrize("value", ["0", "1.5", '"0.1"', "true", "nan", "inf", "-0.5", "-inf", "1.0000001"])
def test_a_bad_cap_is_field_type_invalid_at_its_path(tmp_path, value):
    eff = load(tmp_path, HEAD + OPENAI + GRAPH_JOB + capped(value) + TEXT_RULE)
    assert not eff.valid
    assert [e for e in reasons(eff) if e[0] != "unknown_key"] == [
        ("field_type_invalid", "jobs.extract_graph_harness.app_spend_cap", None)]


def test_the_check_exits_2_on_a_bad_cap_and_0_on_a_good_one(tmp_path, capsys):
    bad = write(tmp_path, HEAD + OPENAI + GRAPH_JOB + capped("1.5") + TEXT_RULE)
    assert main(["config", "check", "--config", bad, "--json", "--defer-env-keys"]) == 2
    good = write(tmp_path, HEAD + OPENAI + GRAPH_JOB + capped("0.08") + TEXT_RULE, name="good.toml")
    capsys.readouterr()
    assert main(["config", "check", "--config", good, "--json", "--defer-env-keys"]) == 0
    answer = json.loads(capsys.readouterr().out)
    row = {r["job"]: r for r in answer["jobs"]}["extract_graph_harness"]
    assert answer["layer"] == "synthetic" and row["app_spend_cap"] == 0.08


def test_the_key_on_the_direct_job_is_unknown(tmp_path):
    text = HEAD + OPENAI + '[jobs.extract_graph]\nuse = ["openai:gpt-6.1-terra"]\napp_spend_cap = 0.08\n' + TEXT_RULE
    assert ("unknown_key", "jobs.extract_graph.app_spend_cap", None) in reasons(load(tmp_path, text))


def test_the_reasons_table_is_the_same_and_the_answers_do_not_change_with_the_key(tmp_path):
    assert "spend_cap_invalid" not in model_config.REASONS
    without = environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + HARNESS_JOB + TEXT_RULE, STUB_KEY="invented-key")
    with_cap = environ_for(tmp_path, HEAD + OPENAI + GRAPH_JOB + capped("0.08") + TEXT_RULE, STUB_KEY="invented-key")
    for name in ("extract_graph", "extract_graph_harness"):
        a, b = extract_graph_job(without, name), extract_graph_job(with_cap, name)
        assert a == b and "app_spend_cap" not in b
        assert extract_graph_allows(a, "a" * 64, without, "text", {}, name) == extract_graph_allows(
            b, "a" * 64, with_cap, "text", {}, name)
        assert resolve_key(a, without).value() == resolve_key(b, with_cap).value() == "invented-key"


def test_an_owner_layer_file_without_the_cap_keeps_a_null_and_with_it_the_layer_is_reported(tmp_path):
    base = OWNER_HEAD + OPENAI + GRAPH_JOB + HARNESS_JOB + OWNER_RULE
    eff, row = harness_row(tmp_path, base)
    assert eff.valid and row["app_spend_cap"] is None
    eff = load(tmp_path, OWNER_HEAD + OPENAI + GRAPH_JOB + capped("0.08") + OWNER_RULE)
    report = model_config.report(eff)
    row = {r["job"]: r for r in report["jobs"]}["extract_graph_harness"]
    assert eff.valid and report["layer"] == "owner" and row["app_spend_cap"] == 0.08

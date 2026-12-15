"""SPEC-114, S3 and AC-11 (the models-file half): `harness_generate` takes `mcp_enrich_again` (a boolean, off unless given) and
`mcp_spend_per_day` (USD 0.50 to 10, 2.00 when the switch is on, given only with it), and `config check --json` carries both in
that job's row whatever the job's state. Invented files and keys only."""

import json

import pytest

from memory_os import model_config
from memory_os.cli import main
from test_model_config import HEAD, OPENAI, load, reasons, write

TEXT_RULE = '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "all"\n'
USE = 'use = ["openai:gpt-6.1-terra"]\n'


def job(keys="", use=USE):
    return f"[jobs.harness_generate]\n{use}{keys}"


def row_of(tmp_path, text):
    eff = load(tmp_path, HEAD + OPENAI + text + TEXT_RULE)
    return eff, {r["job"]: r for r in model_config.report(eff)["jobs"]}["harness_generate"]


def test_without_the_keys_the_row_says_off_with_no_limit(tmp_path):
    eff, row = row_of(tmp_path, job())
    assert eff.valid and row["mcp_enrich_again"] is False and row["mcp_spend_per_day"] is None
    _, undeclared = row_of(tmp_path, "")
    assert undeclared["state"] == "not_configured" and undeclared["mcp_enrich_again"] is False
    assert undeclared["mcp_spend_per_day"] is None


def test_the_switch_alone_gives_the_default_limit_and_a_limit_is_carried_as_given(tmp_path):
    eff, row = row_of(tmp_path, job("mcp_enrich_again = true\n"))
    assert eff.valid and row["mcp_enrich_again"] is True and row["mcp_spend_per_day"] == 2.0
    _, row = row_of(tmp_path, job("mcp_enrich_again = true\nmcp_spend_per_day = 1.5\n"))
    assert row["mcp_spend_per_day"] == 1.5
    _, whole = row_of(tmp_path, job("mcp_enrich_again = true\nmcp_spend_per_day = 10\n"))
    assert whole["mcp_spend_per_day"] == 10 and isinstance(whole["mcp_spend_per_day"], int)
    _, low = row_of(tmp_path, job("mcp_enrich_again = true\nmcp_spend_per_day = 0.5\n"))
    assert low["mcp_spend_per_day"] == 0.5
    _, explicit_off = row_of(tmp_path, job("mcp_enrich_again = false\n"))
    assert explicit_off["mcp_enrich_again"] is False and explicit_off["mcp_spend_per_day"] is None


def test_the_two_keys_travel_whatever_the_state_of_the_job(tmp_path):
    for use, state in (("use = []\n", "off"), ("", "not_configured")):
        eff, row = row_of(tmp_path, job("mcp_enrich_again = true\nmcp_spend_per_day = 3\n", use))
        assert eff.valid and row["state"] == state
        assert row["mcp_enrich_again"] is True and row["mcp_spend_per_day"] == 3


def test_only_the_generate_row_has_the_keys(tmp_path):
    eff = load(tmp_path, HEAD + OPENAI + job("mcp_enrich_again = true\n") + TEXT_RULE)
    rows = {r["job"]: r for r in model_config.report(eff)["jobs"]}
    assert [name for name, r in rows.items() if "mcp_enrich_again" in r] == ["harness_generate"]
    assert [name for name, r in rows.items() if "mcp_spend_per_day" in r] == ["harness_generate"]


@pytest.mark.parametrize("keys", [
    "mcp_enrich_again = true\nmcp_spend_per_day = 0.4\n", "mcp_enrich_again = true\nmcp_spend_per_day = 11\n",
    "mcp_enrich_again = true\nmcp_spend_per_day = true\n", 'mcp_enrich_again = true\nmcp_spend_per_day = "2"\n',
    "mcp_enrich_again = true\nmcp_spend_per_day = nan\n", "mcp_enrich_again = true\nmcp_spend_per_day = inf\n",
    "mcp_spend_per_day = 2\n", "mcp_enrich_again = false\nmcp_spend_per_day = 2\n"])
def test_a_bad_limit_or_a_limit_without_the_switch_is_field_type_invalid(tmp_path, keys):
    eff = load(tmp_path, HEAD + OPENAI + job(keys) + TEXT_RULE)
    assert not eff.valid
    assert [e for e in reasons(eff) if e[0] != "unknown_key"] == [
        ("field_type_invalid", "jobs.harness_generate.mcp_spend_per_day", None)]


@pytest.mark.parametrize("value", ['"yes"', "1", "0"])
def test_a_switch_that_is_not_a_boolean_is_field_type_invalid(tmp_path, value):
    eff = load(tmp_path, HEAD + OPENAI + job(f"mcp_enrich_again = {value}\n") + TEXT_RULE)
    assert not eff.valid
    assert ("field_type_invalid", "jobs.harness_generate.mcp_enrich_again", None) in reasons(eff)


def test_the_keys_are_unknown_on_any_other_job(tmp_path):
    text = HEAD + OPENAI + '[jobs.harness_review]\nuse = ["openai:gpt-6.1-terra"]\nmcp_enrich_again = true\n' + TEXT_RULE
    assert ("unknown_key", "jobs.harness_review.mcp_enrich_again", None) in reasons(load(tmp_path, text))


def test_config_check_json_carries_both_keys_and_exits_2_on_a_bad_one(tmp_path, capsys):
    good = write(tmp_path, HEAD + OPENAI + job("mcp_enrich_again = true\nmcp_spend_per_day = 1.5\n") + TEXT_RULE)
    assert main(["config", "check", "--config", good, "--json", "--defer-env-keys"]) == 0
    row = {r["job"]: r for r in json.loads(capsys.readouterr().out)["jobs"]}["harness_generate"]
    assert (row["mcp_enrich_again"], row["mcp_spend_per_day"]) == (True, 1.5)
    bad = write(tmp_path, HEAD + OPENAI + job("mcp_enrich_again = true\nmcp_spend_per_day = 11\n") + TEXT_RULE, name="bad.toml")
    assert main(["config", "check", "--config", bad, "--json", "--defer-env-keys"]) == 2
    capsys.readouterr()
    plain = write(tmp_path, HEAD + OPENAI + job() + TEXT_RULE, name="plain.toml")
    assert main(["config", "check", "--config", plain, "--json", "--defer-env-keys"]) == 0
    row = {r["job"]: r for r in json.loads(capsys.readouterr().out)["jobs"]}["harness_generate"]
    assert (row["mcp_enrich_again"], row["mcp_spend_per_day"]) == (False, None)


def test_the_answers_of_the_job_do_not_change_with_the_keys(tmp_path):
    a = load(tmp_path, HEAD + OPENAI + job() + TEXT_RULE)
    b = load(tmp_path, HEAD + OPENAI + job("mcp_enrich_again = true\n") + TEXT_RULE)
    ja, jb = a.jobs["harness_generate"], b.jobs["harness_generate"]
    assert (ja.state, ja.provider, ja.model, ja.request) == (jb.state, jb.provider, jb.model, jb.request)

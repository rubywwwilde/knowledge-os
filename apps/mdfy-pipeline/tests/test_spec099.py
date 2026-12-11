"""SPEC-099: the Harness passes route is the only Enrich. AC-2 (no profile), AC-3 (media not admitted), AC-4 (the route
variable selects nothing) and AC-5 (an old models file and the retired variables)."""
import json
import logging

import pytest

from memory_os import door, door_steps, harness_enrich, harness_worker, model_config
from memory_os.door import Door
from memory_os.model_roles import ModelRoles
from test_docling_default import isolated_route  # noqa: F401
from test_harness_amendment10 import Trace, harness_roles, stub_page_job  # noqa: F401
from test_harness_amendment10_kinds import ALL_KINDS, BUILDERS, DRAFTS, profile as _profile  # noqa: F401
from test_harness_amendment10_kinds import publish
from test_model_config import HEAD, OPENAI, RULE, load, write

SHA = "a" * 64
ROUTE = harness_enrich.ROUTE_VARIABLE


@pytest.fixture(autouse=True)
def no_container(monkeypatch):
    """Nothing here may start a container or send a request: a call of the model is a failure of the test."""
    def fail(*args, **kwargs):
        raise AssertionError("a model call was made")
    monkeypatch.setattr(harness_enrich, "generate", fail)


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_without_the_profile_every_kind_is_skipped_and_nothing_is_sent(tmp_path, monkeypatch, harness_roles, kind):
    row, _ = BUILDERS[kind](tmp_path, monkeypatch)
    monkeypatch.delenv("MEMORY_OS_DSH_PROFILE", raising=False)
    started = []
    monkeypatch.setattr(harness_worker, "sandbox_checked", lambda *a, **k: started.append(1))
    trace = Trace()
    result = door_steps.describe(row, harness_roles, trace, 10**12, None, str(tmp_path / "instance"))
    assert (result.outcome, result.reason) == ("skipped", "model_not_configured")
    [published] = trace.of("HARNESS_NOT_PUBLISHED")
    assert (published["reason"], published["harness_reason"]) == ("model_not_configured", "profile_missing")
    assert trace.of("MODEL_JOB_NOT_RUN") == [{"job": "harness_generate", "reason": "model_not_configured", "units": 1}]
    assert started == []          # no container check, so no container


def test_a_recording_the_profile_does_not_admit_is_skipped_and_again_is_refused(tmp_path, monkeypatch):
    from test_harness_amendment11 import owner_models, roles_from
    owner = roles_from(tmp_path, owner_models())
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")   # a profile that is not the models file's layer admits no recording
    assert model_config.describe_routes(owner.effective, {"MEMORY_OS_DSH_PROFILE": "synthetic"}) == {"text": "harness", "media": "none"}
    row, _ = BUILDERS["media"](tmp_path, monkeypatch)
    trace = Trace()
    result = door_steps.describe(row, owner, trace, 10**12, None, str(tmp_path / "instance"))
    assert (result.outcome, result.reason) == ("skipped", "model_not_configured")
    assert trace.of("HARNESS_NOT_PUBLISHED")[0]["harness_reason"] == "media_not_allowed"
    instance = tmp_path / "again"
    instance.mkdir()
    service = Door(instance, roles=owner)
    assert service._media_describe_refusal(SHA) == (409, "model_not_configured")


def test_the_route_variable_selects_nothing_and_every_describe_runs_the_passes_route(tmp_path, monkeypatch, harness_roles, stub_page_job):
    """AC-4: absent, `passes`, `checked`, empty and any other value run `harness_passes.run` with the 1,800 s deadline and
    publish the same note bytes."""
    from memory_os import harness_passes
    real = harness_passes.run
    calls = []

    def spy(plan, raw, view, keys, trace, deadline, *rest, **named):
        calls.append({"deadline": deadline, "raw": bytes(raw)})
        return real(plan, raw, view, keys, trace, deadline, *rest, **named)

    monkeypatch.setattr(harness_passes, "run", spy)
    notes = {}
    for value in (None, "passes", "checked", "", "anything"):
        if value is None:
            monkeypatch.delenv(ROUTE, raising=False)
        else:
            monkeypatch.setenv(ROUTE, value)
        folder = tmp_path / f"run{len(calls)}"
        folder.mkdir()
        row, body, result, trace = publish("text", folder, monkeypatch, harness_roles)
        assert (result.outcome, result.reason) == ("done", "described"), trace.events[-3:]
        [selected] = trace.of("HARNESS_ROUTE_SELECTED")
        assert selected["mode"] == "passes"
        assert selected["reason"] == ("-" if value is None else "route_variable_ignored")
        # `describe` was given 10**12: the passes route's budget replaces the door's 1,200 s with 1,800 s
        assert result.deadline == 10**12 - door_steps.DESCRIBE_SECONDS + harness_enrich.PASSES_SECONDS
        assert calls[-1]["deadline"] == result.deadline and harness_enrich.PASSES_SECONDS == 1800
        notes[value] = result.note["markdown"].encode()
    assert len(calls) == 5 and len({c["raw"] for c in calls}) == 1
    assert len(set(notes.values())) == 1, "the note bytes differ between values of the route variable"


OLD_FILE = (HEAD + OPENAI + RULE + '[jobs.enrich_text]\nuse = ["openai:gpt-6.1-terra"]\n[jobs.summarize_speech]\nsame_as = "enrich_text"\n'
            '[jobs.direct_summary]\nuse = ["openai:gpt-6-luna"]\n[jobs.harness_generate]\nuse = ["openai:gpt-6.1-terra"]\n')


def test_an_old_models_file_stays_valid_with_its_retired_jobs_named_and_ignored(tmp_path):
    eff = load(tmp_path, OLD_FILE)
    assert eff.valid and sorted(eff.retired) == ["direct_summary", "enrich_text", "summarize_speech"]
    assert not {"enrich_text", "summarize_speech", "direct_summary"} & set(eff.jobs)
    assert eff.jobs["harness_generate"].state == "configured"


def test_config_check_names_the_retired_jobs_and_variables(tmp_path, capsys, monkeypatch):
    from memory_os import cli
    monkeypatch.setenv("STUB_KEY", "k")
    monkeypatch.setenv("MEMORY_OS_TEXT_MODEL", "gpt-6.1-terra")
    path = write(tmp_path, OLD_FILE)
    assert cli.main(["config", "check", "--config", path]) == 0
    words = capsys.readouterr().out
    for name in ("enrich_text", "summarize_speech", "direct_summary"):
        assert f"{name}: retired and ignored" in words
    assert "MEMORY_OS_TEXT_MODEL has no effect" in words


def test_the_retired_text_variables_are_ignored_without_a_file_and_never_refuse_the_start():
    env = {"MEMORY_OS_TEXT_MODEL": "m", "MEMORY_OS_TEXT_ENDPOINT": "https://example.invalid/v1"}
    assert ModelRoles.from_env(env) == ModelRoles()
    assert sorted(v for _, v in model_config.retired_variables(env, file_mode=False)) == sorted(env)


# --- the rest of AC-2, AC-3 and AC-5: the app's status, the refused `again`, the start's lines, the check's exit ----------

def test_the_status_says_no_text_model_until_a_profile_is_set_and_no_container_is_started(tmp_path, monkeypatch, caplog):
    path = write(tmp_path, OLD_FILE)       # a file that also declares the retired jobs
    roles = ModelRoles.from_env({"KOS_MODELS_CONFIG": path, "STUB_KEY": "k"})
    instance = tmp_path / "instance"
    instance.mkdir()
    for profile, expected in ((None, False), ("synthetic", True)):
        monkeypatch.delenv("MEMORY_OS_DSH_PROFILE", raising=False)
        if profile:
            monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", profile)
        caplog.clear()
        service = Door(instance, roles=roles)
        with caplog.at_level(logging.INFO, logger=door.logger.name):
            service.start()
            try:
                assert service.status("status")["models"]["text"] is expected
            finally:
                service.close()
        opened = [r.getMessage() for r in caplog.records if "[STORE_OPENED]" in r.getMessage()]
        assert len(opened) == 1 and f"text_configured={expected}" in opened[0]


def test_an_again_for_a_recording_the_profile_does_not_approve_is_refused_and_traced(tmp_path, monkeypatch, caplog):
    from test_door import authorized, seed, settle, text_only
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "owner")
    monkeypatch.setattr(door.door_steps, "describe", lambda *a, **k: door_steps.StepResult("skipped", "model_not_configured"))
    instance, digest, _ = seed(tmp_path)
    service = Door(instance, roles=authorized(tmp_path))
    service.start()
    try:
        settle(service, digest)
        service.roles = text_only(tmp_path)       # the owner profile, and no rule that names `transcripts`
        with caplog.at_level(logging.INFO, logger=door.logger.name), pytest.raises(door.DoorError) as refusal:
            service.again(digest, 0, "again", step="describe")
        assert (refusal.value.status, refusal.value.code) == (409, "speech_text_not_authorized")
    finally:
        service.close()
    lines = [r.getMessage() for r in caplog.records if "[again][REFUSED]" in r.getMessage()]
    assert len(lines) == 1 and "reason=speech_text_not_authorized" in lines[0] and "step=describe" in lines[0]


def test_the_start_names_each_retired_job_and_variable_and_the_json_has_no_row_for_them(tmp_path, monkeypatch, caplog, capsys):
    from memory_os import cli
    path = write(tmp_path, OLD_FILE)
    environment = {"KOS_MODELS_CONFIG": path, "STUB_KEY": "k", "MEMORY_OS_TEXT_MODEL": "gpt-6.1-terra"}
    roles = ModelRoles.from_env(environment)
    instance = tmp_path / "instance"
    instance.mkdir()
    service = Door(instance, roles=roles)
    with caplog.at_level(logging.INFO):
        service.start()
        service.close()
    lines = [r.getMessage() for r in caplog.records if "[MODEL_JOB_NOT_CONFIGURED]" in r.getMessage() and "job_retired" in r.getMessage()]
    for name in ("enrich_text", "summarize_speech", "direct_summary"):
        assert any(f"job={name} " in line and "reason=job_retired" in line and "variable=" not in line for line in lines), name
    assert any("variable=MEMORY_OS_TEXT_MODEL" in line and "origin=env" in line and "reason=job_retired" in line for line in lines)
    for name, value in (("STUB_KEY", "k"), ("MEMORY_OS_TEXT_MODEL", "gpt-6.1-terra")):
        monkeypatch.setenv(name, value)
    assert cli.main(["config", "check", "--config", path, "--json"]) == 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["valid"] and not {"enrich_text", "summarize_speech", "direct_summary"} & {row["job"] for row in answer["jobs"]}
    # the same variable with a file that declares none of the retired jobs, and with no file at all: named, never a failure
    clean = write(tmp_path, HEAD + OPENAI + RULE + '[jobs.harness_generate]\nuse = ["openai:gpt-6.1-terra"]\n', name="clean.toml")
    assert cli.main(["config", "check", "--config", clean]) == 0
    assert "MEMORY_OS_TEXT_MODEL has no effect" in capsys.readouterr().out


def test_a_direct_summary_variable_beside_a_file_is_still_refused_and_the_text_variable_alone_passes_without_one(tmp_path, monkeypatch, capsys):
    from memory_os import cli
    eff = load(tmp_path, OLD_FILE, {"MEMORY_OS_DIRECT_TERRA_SUMMARY": "1"})
    assert [(e.reason, e.variable) for e in eff.errors] == [("legacy_variable_with_file", "MEMORY_OS_DIRECT_TERRA_SUMMARY")]
    monkeypatch.delenv("KOS_MODELS_CONFIG", raising=False)
    monkeypatch.setenv("MEMORY_OS_TEXT_MODEL", "gpt-6.1-terra")
    monkeypatch.setenv("MEMORY_OS_TEXT_ENDPOINT", "https://api.openai.com/v1")
    assert cli.main(["config", "check"]) == 0
    assert "MEMORY_OS_TEXT_MODEL has no effect" in capsys.readouterr().out

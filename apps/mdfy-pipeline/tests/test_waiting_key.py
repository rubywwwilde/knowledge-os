"""A model's key that is not there, or whose file others can read, stops the jobs of its provider and nothing else: the service starts,
notes are read, files are converted, and what needs the key waits for it and goes on by itself. Invented files, keys and models; every
endpoint is a loopback stub; the description's container is a double."""

import hashlib
import json
import os
import signal
import subprocess
from dataclasses import replace
from pathlib import Path
from time import sleep
from urllib.parse import urlsplit

import pytest

from memory_os import cli, dependencies, door_steps, harness_enrich, model_config
from memory_os.converters import docling_comparison
from memory_os.door import DoorError
from memory_os.door_store import DoorStore
from memory_os.model_roles import ModelRoles
from service_env import clean_environment
from test_a2_later_reading import (OPERATION, consistent, convert_stub, described, groups, made_cloud, page, rows_of,  # noqa: F401
                                   stand, wait_for)
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures
from test_door_http import TOKEN, call, command
from test_model_config import HEAD, LOCAL, OPENAI, RULE, TEXT_JOB, load, write

VALUE = "invented-key-value"
VAR = "LOCAL_LLM_KEY"


def keyed(stand, providers=("mac_llm",), var=VAR):
    """The models file names a key file for these providers. Nobody has put it there yet."""
    place = stand.root / "keys" / "models.env"
    place.parent.mkdir(exist_ok=True)
    path = Path(stand.env["KOS_MODELS_CONFIG"])
    text = path.read_text()
    for name in providers:
        assert f"[providers.{name}]\n" in text
        text = text.replace(f"[providers.{name}]\n", f'[providers.{name}]\nkey = {{ file = "{place}", var = "{var}" }}\n')
    path.write_text(text)
    return place


def put(place, mode=0o600, var=VAR, value=VALUE):
    """Whole and with its mode at once, as a person's `mv` does it: a file seen half written is only looked at again."""
    draft = place.with_suffix(".draft")
    draft.write_text(f"{var}={value}\n")
    draft.chmod(mode)
    os.replace(draft, place)


def text_described(monkeypatch, stand):
    """`described`, for a text file, which has no receipt of a conversion."""
    described(monkeypatch, stand)
    runs = []

    def describe(item, *args, **kwargs):
        runs.append(item["epoch"])
        return door_steps.StepResult("done", "described", door_steps._note(json.loads(item["note"])["markdown"] + "\nDescribed.\n"), model="m-local")

    monkeypatch.setattr(door_steps, "describe", describe)
    return runs


def states(eff):
    return [(row["provider"], row["reason"]) for row in model_config.waiting_keys(eff)]


# ---- the models file ------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("mode, reason", [(None, "key_missing"), (0o644, "key_file_unsafe")])
def test_a_key_that_is_not_there_or_not_safe_does_not_refuse_the_file(tmp_path, mode, reason):
    place = tmp_path / "keys.env"
    if mode is not None:
        put(place, mode, "STUB_KEY")
    text = HEAD + OPENAI.replace('{ env = "STUB_KEY" }', f'{{ file = "{place}", var = "STUB_KEY" }}') + RULE + TEXT_JOB
    for keys in ("check", "resolve"):
        eff = load(tmp_path, text, keys=keys)
        assert eff.valid and states(eff) == [("openai", reason)]
        assert eff.keys == {}                    # a file that others can read is never used
    row, = model_config.waiting_keys(eff)
    assert row == {"provider": "openai", "reason": reason, "jobs": ["harness_generate"],
                   "place": {"source": "file", "path": str(place), "name": "STUB_KEY"}}


def test_every_other_fault_still_refuses_the_whole_file_whether_or_not_a_key_waits(tmp_path):
    keyless = OPENAI.replace('{ env = "STUB_KEY" }', f'{{ file = "{tmp_path / "none.env"}", var = "STUB_KEY" }}')
    for text, expected in (
            (HEAD + keyless + RULE + TEXT_JOB + "= broken", "config_unparsable"),
            (HEAD + keyless + RULE + TEXT_JOB.replace("openai:", "nobody:"), "job_provider_unknown"),
            (HEAD + keyless + TEXT_JOB, "job_without_egress"),
            (HEAD.replace("synthetic", "customer") + keyless + TEXT_JOB, "customer_layer_cloud"),
            (HEAD + OPENAI.replace('{ env = "STUB_KEY" }', '"sk-invented"') + RULE + TEXT_JOB, "key_literal_refused"),
            (HEAD + OPENAI.replace('{ env = "STUB_KEY" }', '{ file = "keys.env", var = "STUB_KEY" }') + RULE + TEXT_JOB, "key_reference_invalid"),
            (HEAD + LOCAL + f'key = {{ file = "{tmp_path / "none.env"}", var = "OPENAI_API_KEY" }}\n'
             + '[jobs.harness_generate]\nuse = ["mac_llm:m"]\n', "key_on_local_provider")):
        eff = load(tmp_path, text, keys="resolve")
        assert expected in [error.reason for error in eff.errors], expected
    eff = load(tmp_path, HEAD + keyless + RULE + TEXT_JOB, {"KOS_LOCAL_MODELS_ONLY": "1"}, "resolve")
    assert [error.reason for error in eff.errors] == ["cloud_forbidden"]


def test_the_check_says_where_the_key_is_missing_and_which_jobs_wait(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("KOS_MODELS_CONFIG", raising=False)
    place = tmp_path / "keys.env"
    path = write(tmp_path, HEAD + OPENAI.replace('{ env = "STUB_KEY" }', f'{{ file = "{place}", var = "STUB_KEY" }}') + RULE + TEXT_JOB
                 + '[jobs.harness_review]\nuse = ["openai:gpt-6.1-terra"]\n[jobs.read_pages]\nuse = ["openai:m-page"]\n'
                 '[jobs.extract_graph]\nuse = ["openai:m-graph"]\n')
    assert cli.main(["config", "check", "--config", path]) == 0
    words = capsys.readouterr().out
    # A graph run starts at a press or at its own interval, and a described file is not read again by itself: they are not promised.
    waits = "jobs: read_pages, extract_graph, harness_generate, harness_review. "
    goes_on = ("They go on by themselves once the key is there, but not the graph: start it again yourself. "
               "Files already described keep their unread pictures until Retry now.")
    assert f"WAITING for a key, openai: file {place}, name STUB_KEY (key_missing); {waits}{goes_on}" in words
    assert "ERROR" not in words
    os.symlink(tmp_path / "elsewhere.env", place)
    assert cli.main(["config", "check", "--config", path]) == 0
    assert (f"(key_file_unsafe); {waits}The key's file is not used: it must be an ordinary file, not a link, that belongs to you and that only "
            f"you can read (chmod 600). {goes_on}") in capsys.readouterr().out
    place.unlink()
    assert cli.main(["config", "check", "--config", path, "--json"]) == 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["valid"] is True and answer["errors"] == [] and [row["provider"] for row in answer["waiting_keys"]] == ["openai"]


# ---- the service ----------------------------------------------------------------------------------------------------------------


def test_files_are_converted_and_a_description_waits_for_its_key_and_then_runs_once(stand, monkeypatch, caplog):  # noqa: F811
    caplog.set_level("INFO")
    runs = text_described(monkeypatch, stand)
    place = keyed(stand, ("mac_text",))
    path, digest = stand.source("a.md", "# Invented\n\nInvented text.\n")
    with stand.door() as service:
        service.submit(path, 0, "submit", format="text", expected_sha256=digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        assert "Invented text." in json.loads(stand.row(digest)["note"])["markdown"]
        wait_for(lambda: groups(service, "key_missing"))
        assert [(g["stage"], g["state"], g["count"]) for g in groups(service, "key_missing")] == [("describe", "held", 1)]
        assert runs == [] and stand.query("SELECT COUNT(*) FROM attempts WHERE step = 'describe'")[0][0] == 0
        seen = json.loads((stand.instance / "dependencies.json").read_text())
        assert (seen["model_endpoint_harness_generate"]["state"], seen["model_endpoint_harness_generate"]["check"]) == ("down", "key_missing")
        put(place, 0o644)
        wait_for(lambda: groups(service, "key_file_unsafe"))
        assert runs == [] and service.roles.effective.keys == {}
        put(place)
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert groups(service) == [] and service.waiting_keys("keys") == {"keys": []}
    with stand.door():
        assert stand.row(digest)["describe"] == "done"
    assert len(runs) == 1
    assert str(place) not in caplog.text and VAR not in caplog.text and VALUE not in caplog.text


@pytest.mark.parametrize("where", ["local", "cloud"])
def test_a_picture_is_not_sent_without_the_key_and_is_read_once_when_it_is_there(stand, where):  # noqa: F811
    provider = "mac_llm"
    if where == "cloud":
        made_cloud(stand)
        provider = "cloud_pages"
    place = keyed(stand, (provider,), var="PAGES_KEY")
    path, digest = stand.source()
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        assert stand.lost(digest) == {"key_missing": 5} and stand.page.asked == 0
        wait_for(lambda: rows_of(service, digest).get("unread_pages") == "due")
        put(place, var="PAGES_KEY")
        wait_for(lambda: stand.read_whole(digest))
        assert stand.page.asked == 5 and stand.outcomes() == ["published"]
        consistent(stand, digest)


def test_a_cloud_page_model_reads_by_itself_only_what_its_key_left_and_only_once(stand):  # noqa: F811
    """What costs money is not asked again by itself: pictures that the cloud model itself did not answer wait for a person."""
    made_cloud(stand)
    place = keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    path, digest = stand.source()
    stand.page.status = 503
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        put(place, var="PAGES_KEY")
        wait_for(lambda: stand.outcomes() == ["no_gain"])
        asked = stand.page.asked
        wait_for(lambda: rows_of(service, digest).get("unread_pages") == "person")
        assert asked >= 5
    with stand.door() as service:                    # nor after a restart
        other, second = stand.source("b.docx", "another")
        stand.submit(service, other, second)
        wait_for(lambda: stand.row(second)["convert"] == "done")
        assert stand.lost(second) == {"model_unavailable": 5}
        wait_for(lambda: rows_of(service, second).get("unread_pages") == "person")
        assert stand.outcomes() == ["no_gain"]


def test_a_key_that_came_while_the_service_was_stopped_lets_the_pictures_be_read(stand):  # noqa: F811
    made_cloud(stand)
    place = keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    path, digest = stand.source()
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
    put(place, var="PAGES_KEY")
    with stand.door():
        wait_for(lambda: stand.read_whole(digest))
    assert stand.page.asked == 5


def test_a_person_who_asks_for_a_description_is_told_that_the_key_is_missing(stand, monkeypatch):  # noqa: F811
    runs = text_described(monkeypatch, stand)
    path, digest = stand.source("a.md", "# Invented\n\nInvented text.\n")
    with stand.door() as service:
        service.submit(path, 0, "submit", format="text", expected_sha256=digest)
        wait_for(lambda: stand.row(digest).get("describe") == "done")
    monkeypatch.setattr(DoorStore, "base_available", lambda self, item: True)      # the double keeps no base note
    before = stand.row(digest)
    keyed(stand, ("mac_text",))
    with stand.door() as service:
        with pytest.raises(DoorError) as refused:
            service.again(digest, 0, OPERATION, step="describe")
        assert refused.value.code == "key_missing"
    assert stand.row(digest) == before and len(runs) == 1        # the enriched note stands


def test_the_waiting_keys_are_one_answer_with_every_job_of_the_provider_and_the_place(stand, monkeypatch, tmp_path):  # noqa: F811
    described(monkeypatch, stand)
    models = Path(stand.env["KOS_MODELS_CONFIG"])
    models.write_text(models.read_text() + '[jobs.extract_graph]\nuse = ["mac_llm:m-graph"]\n[providers.graph_only]\nprotocol = "chat-completions"\n'
                      'locality = "local"\nbase_url = "http://127.0.0.1:9/v1"\n[jobs.answer]\nuse = ["graph_only:m-answer"]\n')
    place = keyed(stand, ("mac_llm", "graph_only"))
    with stand.door() as service:
        at = {"source": "file", "path": str(place), "name": VAR}
        wait_for(lambda: len(service.waiting_keys("keys")["keys"]) == 2)
        assert service.waiting_keys("keys") == {"keys": [
            {"provider": "mac_llm", "reason": "key_missing", "jobs": ["read_pages", "extract_graph"], "place": at},
            {"provider": "graph_only", "reason": "key_missing", "jobs": ["answer"], "place": at}]}
        put(place)
        wait_for(lambda: service.waiting_keys("keys") == {"keys": []})
        assert set(service.roles.effective.keys) == {"mac_llm"}      # the key of another module's job is looked for, never read here


def test_the_real_service_starts_without_the_key_and_says_where_it_waits_for_it(tmp_path):
    place, instance, source = tmp_path / "keys.env", tmp_path / "instance", tmp_path / "a.md"
    source.write_text("# Invented\n\nInvented text.\n")
    instance.mkdir()
    path = write(tmp_path, HEAD + LOCAL + f'key = {{ file = "{place}", var = "{VAR}" }}\n[jobs.read_pages]\nuse = ["mac_llm:m"]\n')
    log = (tmp_path / "log").open("w")
    process = subprocess.Popen(command(instance), stdout=subprocess.PIPE, stderr=log, text=True,
                               env=clean_environment(MEMORY_OS_DOOR_TOKEN=TOKEN, KOS_MODELS_CONFIG=path))
    try:
        line = process.stdout.readline()
        assert line, (tmp_path / "log").read_text()
        port = urlsplit(json.loads(line)["url"]).port
        status, answer = call(port, "GET", "/v1/keys")
        assert status == 200 and [(row["provider"], row["place"]["path"]) for row in answer["keys"]] == [("mac_llm", str(place))]
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        body = json.dumps({"path": str(source), "wait_seconds": 0, "format": "text", "expected_sha256": digest})
        assert call(port, "POST", "/v1/notes", body=body, Content_Type="application/json")[0] == 200
        read = lambda: call(port, "GET", f"/v1/notes/{digest}")[1]   # noqa: E731
        wait_for(lambda: read()["stages"]["convert"]["state"] == "done")
        assert "Invented text." in read()["note"]["markdown"]
        for route in ("/v1/health", "/v1/status"):
            assert str(place) not in json.dumps(call(port, "GET", route)[1])
        said = (tmp_path / "log").read_text()
        assert "[MODEL_KEY_WAITING]" in said and "provider=mac_llm" in said and str(place) not in said and VAR not in said
    finally:
        process.send_signal(signal.SIGTERM)
        process.wait(timeout=30)
        log.close()
    assert process.returncode == 0


def test_the_register_checks_a_cloud_recipient_only_for_its_key(tmp_path, monkeypatch):
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    text = (HEAD + OPENAI + RULE + TEXT_JOB + '[jobs.harness_review]\nuse = ["openai:gpt-6.1-terra"]\n')
    asked = []
    roles = ModelRoles.from_env({"KOS_MODELS_CONFIG": write(tmp_path, text)})
    rows = {row.name: row for row in dependencies.register(roles, opener=lambda *a, **k: asked.append(a))}
    assert rows["model_endpoint_harness_generate"].check(None) == dependencies.Verdict("down", "key_missing")
    roles.effective.keys["openai"], roles.effective.key_state["openai"] = VALUE, ("env", "found")
    assert rows["model_endpoint_harness_generate"].check(None) == dependencies.UP and asked == []
    with_key = ModelRoles.from_env({"KOS_MODELS_CONFIG": write(tmp_path, text), "STUB_KEY": VALUE})
    assert not [row for row in dependencies.register(with_key) if row.name.startswith("model_endpoint_harness") and row.active()]


# ---- a key that comes under a models file that was edited, one the provider refuses, and one that may not be read ----------------


def edited(stand):
    """The owner withdraws the rule and gives the pages back to the model on this Mac; returns the file, its text before and after."""
    models = Path(stand.env["KOS_MODELS_CONFIG"])
    before = models.read_text()
    after = before.replace(RULE, "").replace('use = ["cloud_pages:m-page"]', 'use = ["mac_llm:m-page"]')
    models.write_text(after)
    return models, before, after


def why(service):
    return [(row["provider"], row["reason"]) for row in service.waiting_keys("keys")["keys"]]


def test_a_key_is_not_taken_when_the_models_file_was_edited_while_it_was_waited_for(stand, caplog):  # noqa: F811
    caplog.set_level("INFO")                    # the suite checks the reason in the log against the shared vocabulary
    made_cloud(stand)
    place = keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    path, digest = stand.source()
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        models, _, after = edited(stand)
        sleep(0.3)
        row, = service.waiting_keys("keys")["keys"]      # there is still no key, and the place where it is expected is still said
        assert (row["reason"], row["place"]) == ("key_missing", {"source": "file", "path": str(place), "name": "PAGES_KEY"})
        put(place, var="PAGES_KEY")             # for something else: the pages may not go there any more
        sleep(0.6)                              # several rechecks
        assert stand.page.asked == 0 and service.roles.effective.keys == {} and stand.lost(digest) == {"key_missing": 5}
        assert why(service) == [("cloud_pages", "models_file_changed")]
        models.unlink()                         # nor when the file cannot be read
        sleep(0.3)
        assert stand.page.asked == 0 and why(service) == [("cloud_pages", "models_file_changed")]
        models.write_text(after)
        models.chmod(0o600)
    with stand.door() as service:               # the next start goes by the new file: the model on this Mac reads them
        assert service.roles.page_role.provider == "mac_llm"
        wait_for(lambda: stand.read_whole(digest))
    assert stand.page.asked == 5


def test_a_models_file_put_back_as_it_was_lets_the_key_be_taken(stand):  # noqa: F811
    made_cloud(stand)
    place = keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    path, digest = stand.source()
    with stand.door() as service:
        stand.submit(service, path, digest)
        models, before, _ = edited(stand)
        put(place, var="PAGES_KEY")
        wait_for(lambda: why(service) == [("cloud_pages", "models_file_changed")])
        models.write_text(before)
        wait_for(lambda: stand.read_whole(digest))
        assert stand.page.asked == 5 and why(service) == []


def test_a_refused_key_stays_refused_after_an_edit_of_the_models_file_until_another_one_comes(stand):  # noqa: F811
    made_cloud(stand)
    place = keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    path, digest = stand.source()
    stand.page.status = 401
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        put(place, var="PAGES_KEY")
        wait_for(lambda: why(service) == [("cloud_pages", "key_refused")])
        models = Path(stand.env["KOS_MODELS_CONFIG"])
        models.write_text(models.read_text() + "# a remark\n")
        sleep(0.6)                              # several rechecks
        assert why(service) == [("cloud_pages", "key_refused")]      # a new start alone would not help
        put(place, var="PAGES_KEY", value="invented-corrected-value")
        wait_for(lambda: why(service) == [("cloud_pages", "models_file_changed")])
        assert stand.page.asked == 1 and service.roles.effective.keys == {}      # and the new one is not taken before the next start


@pytest.mark.parametrize("refused", [True, False], ids=["refused", "missing"])
def test_the_old_place_of_a_key_is_not_named_after_the_models_file_names_another_one(stand, refused):  # noqa: F811
    made_cloud(stand)
    place = keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    path, digest = stand.source()
    stand.page.status = 401 if refused else 200
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        if refused:
            put(place, var="PAGES_KEY")
        wait_for(lambda: why(service) == [("cloud_pages", "key_refused" if refused else "key_missing")])
        models, other = Path(stand.env["KOS_MODELS_CONFIG"]), place.with_name("second.env")
        before = models.read_text()
        assert str(place) in before
        models.write_text(before.replace(str(place), str(other)))
        # To put a key into the old place helps nobody now. A new start does, also before the key is there: it names the new place.
        assert why(service) == [("cloud_pages", "models_file_changed")]
        put(other, var="PAGES_KEY", value="invented-corrected-value")
        sleep(0.3)
        assert why(service) == [("cloud_pages", "models_file_changed")] and service.roles.effective.keys == {}
        models.write_text(before)               # and back again: what it said first is true once more
        assert why(service) == [("cloud_pages", "key_refused" if refused else "key_missing")]


def test_a_keychain_entry_that_may_not_be_read_is_asked_for_once(stand, monkeypatch, caplog):  # noqa: F811
    caplog.set_level("INFO")
    made_cloud(stand)
    path = Path(stand.env["KOS_MODELS_CONFIG"])
    path.write_text(path.read_text().replace("[providers.cloud_pages]\n", "[providers.cloud_pages]\n"
                                             'key = { keychain = { service = "invented-service", account = "invented-account" } }\n'))
    asked, answers = [], {"-w": (128, b""), "": (0, b"entry")}

    def security(arguments):
        asked.append("-w" if "-w" in arguments else "")
        return answers[asked[-1]]

    monkeypatch.setattr(model_config, "_security", security)
    with stand.door() as service:
        sleep(0.6)                              # ten rechecks
        assert asked.count("-w") == 1 and why(service) == [("cloud_pages", "key_unreadable")]
        assert model_config.waiting_key(service.roles.effective, "cloud_pages") == "key_missing"
    answers["-w"], asked[:] = (44, b""), []     # an entry that is not there puts no question on the screen: it is looked for again
    answers[""] = (44, b"")
    with stand.door() as service:
        wait_for(lambda: asked.count("") >= 2)
        assert why(service) == [("cloud_pages", "key_missing")]
        answers.update({"-w": (0, VALUE.encode()), "": (0, b"entry")})
        wait_for(lambda: why(service) == [])


@pytest.mark.parametrize("pictures", [1, 5])
def test_a_key_that_the_provider_refuses_is_waited_for_anew_and_costs_no_reading(stand, monkeypatch, pictures):  # noqa: F811
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(pictures))
    made_cloud(stand)
    place = keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    path, digest = stand.source()
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        stand.page.status = 401
        put(place, var="PAGES_KEY")
        wait_for(lambda: why(service) == [("cloud_pages", "key_refused")])
        sleep(0.5)
        assert stand.page.asked == 1 and why(service) == [("cloud_pages", "key_refused")]      # the same key is not sent again
        stand.page.status = 200
        put(place, var="PAGES_KEY", value="invented-corrected-value")
        wait_for(lambda: stand.read_whole(digest))
        assert stand.page.asked == 1 + pictures and why(service) == []
        consistent(stand, digest)


def test_a_key_that_the_provider_of_the_text_jobs_refuses_ends_one_file_and_holds_the_others(stand, monkeypatch):  # noqa: F811
    describe, sent = door_steps.describe, []
    text_described(monkeypatch, stand)
    # The real step with a double for the Harness's run: its note is not one of the Harness, so the result does not say so.
    monkeypatch.setattr(door_steps, "describe", lambda *args, **kwargs: replace(describe(*args, **kwargs), route=door_steps.StepResult.route))
    monkeypatch.setattr(harness_enrich, "preflight", lambda *args: None)

    def run(body, spans, header, keys, *args, **kwargs):
        sent.append(keys[0])
        if keys[0] == VALUE:
            raise harness_enrich.HarnessFailure("model_key_refused", "harness_key_refused")
        return json.loads(stand.row(header["sha256"])["note"])["markdown"] + "\nDescribed.\n"

    monkeypatch.setattr(harness_enrich, "run", run)
    monkeypatch.setattr(DoorStore, "base_available", lambda self, item: True)
    place = keyed(stand, ("mac_text",))
    put(place)
    first, second = stand.source("a.md", "# Invented\n\nOne.\n"), stand.source("b.md", "# Invented\n\nTwo.\n")
    with stand.door() as service:
        service.submit(first[0], 0, "submit", format="text", expected_sha256=first[1])
        wait_for(lambda: stand.row(first[1]).get("describe") == "failed")
        service.submit(second[0], 0, "submit", format="text", expected_sha256=second[1])
        wait_for(lambda: sorted((g["stage"], g["state"]) for g in groups(service, "model_key_refused")) == [("describe", "failed"), ("describe", "held")])
        sleep(0.3)
        assert sent == [VALUE] and why(service) == [("mac_text", "key_refused")]        # the same key is not sent again
        put(place, value="invented-corrected-value")
        wait_for(lambda: stand.row(second[1]).get("describe") == "done")
        service.again(first[1], 0, OPERATION, step="describe")
        wait_for(lambda: stand.row(first[1]).get("describe") == "done")
        assert sent == [VALUE, *["invented-corrected-value"] * 2] and groups(service, "model_key_refused") == []

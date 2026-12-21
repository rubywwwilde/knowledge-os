"""T-144, SPEC-113 parts 2 and 3: the door takes the file's names, keeps them in the commit's transaction in schema 10, and the
describe unit hands them to Enrich, only where the item's text may go. AC-2, AC-3, AC-5 and AC-9 (the door's half).

Offline: invented files, a stand-in for `harness_enrich.run` in place of the two models. No container, no model, no network."""

import hashlib
import json
import logging
import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest

from memory_os import door, harness_enrich, model_config
from memory_os.door import DoorError, DoorHooks
from memory_os.door_store import DoorStore, SCHEMA_VERSION
from test_door import Hold, make_source, running
from test_harness_amendment10 import ALL_TEXT, egress
from test_spec114_describe_again import (  # noqa: F401  (the fixtures are the module's: the profile, the stand-in for `run`)
    harness, isolated_route, profile, row, seed_text, serving, settle, store_item,
)

A, B, C = "invest/qadam/dataroom-metrics.csv", "invest/qadam/funnel.csv", "Поток 1–3.csv"
TEXT = b"Fictional line of a fictional note.\n"


def logged(caplog, block):
    return [r.getMessage() for r in caplog.records if f"[{block}]" in r.getMessage()]


def kept(service_or_store, ref):
    store = getattr(service_or_store, "store", service_or_store)
    return store.names(store.item(ref)["item_id"])


# --- the store: the list is written in the commit's transaction ------------------------------------------------------------------

def test_receive_writes_the_list_with_the_commit_and_a_later_commit_replaces_keeps_or_empties_it(tmp_path):
    with closing(DoorStore(tmp_path)) as store:
        outcome, item_id, _, _ = store.receive("/x/a", "a" * 64, "text", (A, B))
        assert outcome == "accepted" and store.names(item_id) == (A, B)
        assert store.receive("/x/a", "a" * 64, "text", (C,))[0] == "seen_again" and store.names(item_id) == (C,)
        store.receive("/x/a", "a" * 64, "text")                    # no key: the list stays
        store.receive("/x/a", "a" * 64, "text", None)
        assert store.names(item_id) == (C,)
        store.receive("/x/a", "a" * 64, "text", ())                 # [] empties it
        assert store.names(item_id) == ()
        assert store.db.execute("SELECT COUNT(*) FROM item_names").fetchone()[0] == 0
        store.receive("/x/a", "a" * 64, "text", (B, A))
        assert store.names(item_id) == (B, A)                       # the order given is the order kept


def test_a_commit_that_fails_writes_no_list(tmp_path):
    with closing(DoorStore(tmp_path)) as store:
        store.db.execute("DROP TABLE item_names")
        store.db.commit()
        with pytest.raises(sqlite3.OperationalError):
            store.receive("/x/a", "a" * 64, "text", (A,))
        assert store.item("a" * 64) is None and store.head() == 0     # the item and its event went with it


def test_restart_and_a_describe_only_reopening_write_the_list_in_their_own_transaction(tmp_path, harness):
    instance, digest, _, item_id = seed_text(tmp_path, harness)
    with closing(DoorStore(instance)) as store:
        store.restart(item_id, (A,))
        assert store.names(item_id) == (A,)
        store.restart(item_id)
        assert store.names(item_id) == (A,)
        store.restart(item_id, ())
        assert store.names(item_id) == ()
    # a describe-only reopening needs an item whose description ended without a note; its list is written with it
    harness.script = ["fail"] * 3  # SPEC-324: a reversible failure is started three times before it is given up
    instance, digest, _, item_id = seed_text(tmp_path / "b", harness)
    with serving(instance, tmp_path / "b") as service:
        settle(service, digest)
    with closing(DoorStore(instance)) as store:
        assert store.reopen_for_description(item_id, (B, A)) is not None
        assert store.names(item_id) == (B, A)


# --- the migration from schema 9 --------------------------------------------------------------------------------------------------

def test_schema_9_becomes_10_with_items_already_stored_and_an_empty_table(tmp_path, harness, caplog):
    instance, digest, _, _ = seed_text(tmp_path, harness)
    other = tmp_path / "second.txt"
    other.write_bytes(b"Another fictional line.\n")
    store_item(instance, "text", other, hashlib.sha256(other.read_bytes()).hexdigest(), {"markdown": "x", "sha256": "0" * 64,
               "header": {}}, {"epoch": 0, "note_sha256": "0" * 64})
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db:
        db.row_factory = sqlite3.Row
        db.execute("DROP TABLE item_names")
        db.execute("PRAGMA user_version = 9")
        db.commit()
        before = [dict(r) for r in db.execute("SELECT * FROM items ORDER BY receipt")]
        events = db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    assert len(before) == 2
    caplog.set_level(logging.INFO)
    with closing(DoorStore(instance, "migration-test")) as store:
        assert store.migrated and store.names(before[0]["item_id"]) == ()
        store.receive(before[0]["source"], before[0]["sha256"], "text", (A,))
        assert store.names(before[0]["item_id"]) == (A,)
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db:
        db.row_factory = sqlite3.Row
        assert db.execute("PRAGMA user_version").fetchone()[0] == 10 == SCHEMA_VERSION
        assert [{k: v for k, v in r.items() if k not in ("receipt", "stage_at")} for r in map(dict, db.execute(
            "SELECT * FROM items ORDER BY receipt"))] == [{k: v for k, v in r.items() if k not in ("receipt", "stage_at")}
                                                          for r in before]
        assert db.execute("SELECT COUNT(*) FROM events").fetchone()[0] == events + 1     # the one submission just made
    started, = [m for m in caplog.messages if "[MIGRATION_STARTED]" in m and "operation=migration-test" in m]
    finished, = [m for m in caplog.messages if "[MIGRATION_FINISHED]" in m and "operation=migration-test" in m]
    assert "from_version=9" in started and "to_version=10" in finished and "items=2" in finished


def test_migrate_brings_a_schema_9_instance_to_10_and_serve_refuses_a_newer_store(tmp_path, harness, caplog):
    from memory_os import cli

    instance, _, _, _ = seed_text(tmp_path, harness)
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
        db.execute("DROP TABLE item_names")
        db.execute("PRAGMA user_version = 9")
    assert cli.main(["migrate", "--instance", str(instance)]) == 0
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 10
        assert db.execute("SELECT COUNT(*) FROM sqlite_master WHERE name = 'item_names'").fetchone()[0] == 1
        db.execute("PRAGMA user_version = 11")
    with pytest.raises(ValueError, match="unsupported schema version"):
        DoorStore(instance)


# --- the door: joins, replays, refusals, the log, a restart --------------------------------------------------------------------

def test_a_submission_joined_before_its_take_gets_the_last_list_and_one_without_the_key_changes_none(tmp_path, caplog):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, content=TEXT)
    hold = Hold()
    with running(instance, DoorHooks(pre_take=hold)) as service, caplog.at_level(logging.INFO, logger=door.logger.name):
        service.submit(str(source), 0, "first", names=(A,))
        assert hold.entered.wait(5)
        service.submit(str(source), 0, "second", names=(B, C))
        service.submit(str(source), 0, "third")
        assert len(service.queue) == 1
        hold.released.set()
        assert service.get(digest, 10, "final")["final"] is True
        assert kept(service, digest) == (B, C)
    (receipt,) = logged(caplog, "RECEIPT_COMMITTED")
    assert "outcome=accepted" in receipt and " names=2" in receipt
    assert not any(name in "\n".join(caplog.messages) for name in ("dataroom", "funnel", "qadam"))


def test_a_replay_with_the_ticket_replaces_the_pending_list_and_a_late_one_changes_nothing(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, content=TEXT)
    hold, ticket = Hold(), str(uuid4())
    with running(instance, DoorHooks(pre_take=hold)) as service:
        service.submit(str(source), 0, "first", expected_sha256=digest, submission_id=ticket, names=(A,))
        assert hold.entered.wait(5)
        service.submit(str(source), 0, "replay", expected_sha256=digest, submission_id=ticket, names=(B,))
        service.submit(str(source), 0, "replay-bare", expected_sha256=digest, submission_id=ticket)
        hold.released.set()
        service.get(digest, 10, "final", submission_id=ticket)
        assert kept(service, digest) == (B,)
        service.submit(str(source), 0, "late", expected_sha256=digest, submission_id=ticket, names=(C,))
        assert kept(service, digest) == (B,)       # the entry is committed: a replay of it writes nothing


def test_a_second_submission_of_a_known_content_replaces_the_list_and_starts_no_work(tmp_path, caplog):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, content=TEXT)
    with running(instance) as service, caplog.at_level(logging.INFO, logger=door.logger.name):
        service.submit(str(source), 0, "first", names=(A, B))
        service.get(digest, 10, "final")
        head = service.store.head()
        service.submit(str(source), 10, "second", names=(B,))
        service.get(digest, 10, "settled")
        assert kept(service, digest) == (B,)
        events = [e["change"] for e in service.changes(head, 100, None, "feed")["items"]]
        assert events == ["submitted_again"]        # no step starts: the note is not described again for a rename
    assert [("outcome=seen_again" in m, " names=1" in m) for m in logged(caplog, "RECEIPT_COMMITTED")][-1] == (True, True)


def test_a_refused_or_dropped_entry_writes_nothing(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, content=TEXT)
    hold = Hold()
    with running(instance, DoorHooks(pre_take=hold)) as service:
        service.submit(str(source), 0, "submit", names=(A,))
        assert hold.entered.wait(5)
        source.write_bytes(b"Different fictional bytes.\n")        # the take hashes the file again and refuses
        hold.released.set()
        with pytest.raises(DoorError, match="changed_since_submitted"):
            service.get(digest, 5, "refused")
        assert not service.store.has_item(digest)
        assert service.store.db.execute("SELECT COUNT(*) FROM item_names").fetchone()[0] == 0


def test_the_list_survives_a_restart_of_the_door(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, content=TEXT)
    with running(instance) as service:
        service.submit(str(source), 0, "submit", names=(C, A))
        service.get(digest, 10, "final")
    with running(instance) as service:
        assert kept(service, digest) == (C, A)


def test_again_carries_the_list_and_a_joining_again_replaces_it(tmp_path, harness, caplog):
    instance, digest, _, item_id = seed_text(tmp_path, harness)
    hold = Hold()
    with serving(instance, tmp_path, DoorHooks(pre_take=hold)) as service, caplog.at_level(logging.INFO, logger=door.logger.name):
        hold.released.set()
        settle(service, digest)
        hold.released.clear()
        hold.entered.clear()
        service.again(digest, 0, "first", names=(A,))
        assert hold.entered.wait(5)
        service.again(digest, 0, "second", names=(B,))
        service.again(digest, 0, "third")                           # no key: the pending list stays
        assert len(service.queue) == 1
        hold.released.set()
        settle(service, digest)
        assert service.store.names(item_id) == (B,)
    (restart,) = logged(caplog, "RESTART_COMMITTED")
    assert " names=1" in restart


def test_a_describe_only_again_carries_the_list_and_the_description_gets_it(tmp_path, harness, caplog):
    harness.script = ["fail"] * 12          # a failed description keeps the base, so each request can run again
    instance, digest, _, item_id = seed_text(tmp_path, harness)
    with serving(instance, tmp_path) as service, caplog.at_level(logging.INFO, logger=door.logger.name):
        settle(service, digest)
        assert "names" not in harness.calls[0]["options"]               # AC-3: no names, no key
        service.again(digest, 0, "again", step="describe", names=(A, B))
        settle(service, digest)
        assert harness.calls[3]["options"]["names"] == (A, B)   # each run makes three starts (SPEC-324)
        service.again(digest, 0, "again2", step="describe")             # no key: the kept list is read again
        settle(service, digest)
        assert harness.calls[6]["options"]["names"] == (A, B)
        service.again(digest, 0, "again3", step="describe", names=())   # [] empties it: no names go
        settle(service, digest)
        assert "names" not in harness.calls[9]["options"]
    assert [" names=2" in m for m in logged(caplog, "RESTART_COMMITTED")] == [True, True, False]


def test_a_full_again_after_a_list_is_kept_hands_it_to_the_new_description(tmp_path, harness, monkeypatch):
    instance, digest, _, item_id = seed_text(tmp_path, harness)
    with closing(DoorStore(instance)) as store:
        store.receive(row(instance, digest)["source"], digest, "text", (C,))
    with serving(instance, tmp_path) as service:
        settle(service, digest)
        assert harness.calls[0]["options"]["names"] == (C,)


def test_a_list_written_while_a_description_runs_changes_none_of_its_passes(tmp_path, harness):
    instance, digest, _, item_id = seed_text(tmp_path, harness)
    with closing(DoorStore(instance)) as store:
        store.receive(row(instance, digest)["source"], digest, "text", (A,))
    seen = []

    def during(body, spans, header, keys, trace, deadline, cancelled, current, **options):
        seen.append(options.get("names"))
        with service.changed:
            service.store.receive(row(instance, digest)["source"], digest, "text", (B, C))
        seen.append(options.get("names"))
        return harness_enrich.Described(harness.bases[header["sha256"]] + "\nA fictional description.\n", "described")

    import memory_os.harness_enrich as enrich
    monkeypatched = pytest.MonkeyPatch()
    try:
        with serving(instance, tmp_path) as service:
            monkeypatched.setattr(enrich, "run", during)
            settle(service, digest)
            assert seen == [(A,), (A,)] and service.store.names(item_id) == (B, C)
    finally:
        monkeypatched.undo()


def test_no_route_returns_a_name(tmp_path, harness):
    instance, digest, _, item_id = seed_text(tmp_path, harness)
    with closing(DoorStore(instance)) as store:
        store.receive(row(instance, digest)["source"], digest, "text", (A, B))
    with serving(instance, tmp_path) as service:
        reply = settle(service, digest)
        answers = [reply, service.get(digest, 0, "read", include_fragment_metadata=True), service.items(0, 200, "items"),
                   service.lookup([digest], "lookup"), service.queue_view(200, "queue"), service.status("status"),
                   service.log(digest, 0, 200, "log"), service.changes(0, 200, None, "changes"),
                   service.again(digest, 0, "again", names=(C,))]
        text = json.dumps(answers, ensure_ascii=False)
        assert not any(word in text for word in ("dataroom", "funnel", "Поток", "qadam"))


# --- AC-5 · a name goes where the text goes, and only there -----------------------------------------------------------------------

def described_with(tmp_path, harness, rules, names=(A, B)):
    instance, digest, _, _ = seed_text(tmp_path, harness)
    with closing(DoorStore(instance)) as store:
        store.receive(row(instance, digest)["source"], digest, "text", names)
    with serving(instance, tmp_path, rules=rules) as service:
        reply = settle(service, digest)
    return reply


def test_an_item_whose_text_may_go_sends_its_names_with_it(tmp_path, harness):
    reply = described_with(tmp_path, harness, ALL_TEXT)
    assert reply["stages"]["describe"]["state"] == "done"
    assert [call["options"]["names"] for call in harness.calls] == [(A, B)]


def test_a_rule_that_does_not_match_the_item_sends_nothing_and_no_name(tmp_path, harness):
    reply = described_with(tmp_path, harness, egress(["text"], "listed", ["e" * 64]))
    assert reply["stages"]["describe"]["reason"] == "egress_not_allowed" and harness.calls == []


def test_a_listed_rule_that_names_the_item_sends_its_names(tmp_path, harness):
    instance, digest, _, _ = seed_text(tmp_path, harness)
    with closing(DoorStore(instance)) as store:
        store.receive(row(instance, digest)["source"], digest, "text", (A,))
    with serving(instance, tmp_path, rules=egress(["text"], "listed", [digest])) as service:
        settle(service, digest)
    assert [call["options"]["names"] for call in harness.calls] == [(A,)]


def test_without_a_harness_profile_nothing_is_sent(tmp_path, harness, monkeypatch):
    monkeypatch.delenv("MEMORY_OS_DSH_PROFILE")
    reply = described_with(tmp_path, harness, ALL_TEXT)
    assert reply["stages"]["describe"]["reason"] == "model_not_configured" and harness.calls == []


def test_config_check_says_the_files_names_go_with_the_text_in_words_and_json(tmp_path):
    from test_harness_amendment10 import models_text, roles_of
    eff = roles_of(tmp_path, models_text(rules=ALL_TEXT)).effective
    answer = model_config.report(eff)
    rows = {r["job"]: r for r in answer["jobs"]}
    for job in model_config.HARNESS_JOBS:
        assert rows[job]["names_with"] == "text" and rows[job]["material"] == ["text"]
    assert all("names_with" not in r for name, r in rows.items() if name not in model_config.HARNESS_JOBS)
    words = "\n".join(model_config.render_words(eff, answer))
    assert words.count("the file's names go with the text") == 2
    assert "harness_generate: " in words


# --- the HTTP routes hand the list to the door -----------------------------------------------------------------------------------

def test_both_routes_hand_the_list_to_the_door_and_it_is_kept_after_the_service_stops(tmp_path):
    from test_door_http import call, running as serving_http

    instance = tmp_path / "instance"
    instance.mkdir()
    source = tmp_path / "blob"
    source.write_bytes(b"fictional notes independent of their suffix")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    json_type = {"Content_Type": "application/json"}
    with serving_http(instance) as (port, _):
        status, _ = call(port, "POST", "/v1/notes", body=json.dumps({"path": str(source), "wait_seconds": 5, "names": [A, B]}),
                         **json_type)
        assert status == 200
        status, again = call(port, "POST", f"/v1/notes/{digest}/again", body=json.dumps({"wait_seconds": 5, "names": [C]}),
                             **json_type)
        assert status == 200 and again["again"]["outcome"] == "restarted"
        status, answer = call(port, "GET", f"/v1/notes/{digest}")
        assert status == 200 and not any(word in json.dumps(answer, ensure_ascii=False) for word in ("dataroom", "funnel", "Поток"))
    with closing(DoorStore(instance)) as store:
        assert store.names(store.item(digest)["item_id"]) == (C,)


# --- AC-5, the other cases: the customer layer and a recording ---------------------------------------------------------------------

def test_the_customer_layer_sends_no_names_and_no_text_even_when_a_rule_would_match(tmp_path, monkeypatch):
    from memory_os.model_roles import ModelConfigRefused
    from test_harness_amendment10 import Trace, media_item, models_text, roles_of, spy_run

    # A cloud rule on the customer layer is refused when the file loads, so no job exists to send anything ...
    rules = ALL_TEXT.replace('layers = ["synthetic"]', 'layers = ["customer"]')
    with pytest.raises(ModelConfigRefused):
        roles_of(tmp_path, models_text(rules=rules, layer="customer"))
    # ... and a profile that is not the file's layer is refused by `authorize` before any key is made, so no names go.
    calls = spy_run(monkeypatch)
    synthetic = roles_of(tmp_path, models_text(rules=ALL_TEXT))
    for material in ("text", "transcripts"):
        with pytest.raises(harness_enrich.HarnessFailure) as refusal:
            harness_enrich.authorize(synthetic, "customer", "a" * 64, material)
        assert refusal.value.detail == "profile_refused"
    result = door_steps_describe(media_item(tmp_path), synthetic, Trace(), "customer", (A,))
    assert result.outcome == "skipped" and not calls


def door_steps_describe(item, roles, trace, profile, names):
    from memory_os import door_steps
    return door_steps._describe_harness(item, roles, trace, 10**12, None, profile, names=names)


def test_a_recording_sends_its_names_only_when_its_transcript_may_go(tmp_path, monkeypatch):
    from test_harness_amendment10 import Trace, egress as rule, media_item, models_text, roles_of, spy_run

    digest = hashlib.sha256(b"invented audio bytes").hexdigest()
    (tmp_path / "given").mkdir()
    (tmp_path / "refused").mkdir()
    given = roles_of(tmp_path / "given", models_text(rules=ALL_TEXT + rule(["transcripts"])))
    keys = harness_enrich.authorize(given, "synthetic", digest, "transcripts")       # the transcript may go ...
    assert harness_enrich.names_that_go(keys, (A, B)) == (A, B)                       # ... and its names go with it
    refused = roles_of(tmp_path / "refused", models_text(rules=ALL_TEXT))            # a text rule alone: no transcript consent
    calls = spy_run(monkeypatch)
    result = door_steps_describe(media_item(tmp_path), refused, Trace(), "synthetic", (A, B))
    assert (result.outcome, result.reason) == ("skipped", "speech_text_not_authorized") and not calls
    with pytest.raises(harness_enrich.HarnessFailure):
        harness_enrich.authorize(refused, "synthetic", digest, "transcripts")


def test_names_that_go_is_the_one_gate(tmp_path):
    from test_harness_amendment10 import models_text, roles_of

    roles = roles_of(tmp_path, models_text(rules=ALL_TEXT))
    keys = harness_enrich.authorize(roles, "synthetic", "a" * 64, "text")
    assert harness_enrich.names_that_go(keys, (A,)) == (A,) and harness_enrich.names_that_go(keys, ()) == ()
    assert harness_enrich.names_that_go(harness_enrich.Keys(("k1", "k2")), (A,)) == ()      # keys `authorize` did not make
    assert harness_enrich.names_that_go(None, (A,)) == ()

"""SPEC-324 (A5) and SPEC-327 (A2) in one worker: files held on Docling, descriptions that wait for their pictures, later readings and the
recovery of an earlier release's descriptions meet in one turn. The stand is the later reading's (`test_a2_later_reading.py`)."""

import dataclasses
from contextlib import closing
from time import sleep

from memory_os import dependencies, door_steps, later_reading
from memory_os.converters import docling_comparison
from memory_os.door_store import DoorStore
from test_a2_later_reading import (  # noqa: F401 - fixtures
    DOWN, consistent, container, convert_stub, described, frozen, groups, page, partly_read, rows_of, stand, wait_for)
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures


def docling(monkeypatch, state):
    """`state[0]` is what Docling's check answers; while it is down, a conversion fails as the real one does."""
    register, convert = dependencies.register, door_steps.convert

    def rows(roles, **options):
        row = dataclasses.replace(dependencies.docling_row(), check=lambda trace: state[0], active=lambda: True)
        return [row] + [entry for entry in register(roles, **options) if entry.name != dependencies.DOCLING]

    def step(item, *args, **kwargs):
        if state[0] is not dependencies.UP:
            return door_steps.StepResult("failed", "docling_unavailable")
        return convert(item, *args, **kwargs)

    monkeypatch.setattr(dependencies, "register", rows)
    monkeypatch.setattr(door_steps, "convert", step)


AWAY = dependencies.Verdict("down", "docling_unavailable")


def test_a_file_held_on_docling_and_one_that_waits_for_its_pictures_both_survive_a_restart_and_each_goes_on_with_its_own(stand, monkeypatch, caplog):
    caplog.set_level("INFO")
    runs, state = described(monkeypatch, stand), [dependencies.UP]
    docling(monkeypatch, state)
    with stand.door() as service:
        waiting = partly_read(stand, service)
        state[0] = AWAY
        path, held = stand.source("b.docx", "another fictional file")
        stand.submit(service, path, held)
        wait_for(lambda: stand.events("dependency_held"))
        before = frozen(stand, waiting)
    with stand.door() as service:
        sleep(0.4)
        starts = len([1 for _, change, fields in stand.events("step_started") if fields.get("step") == "convert"])
        assert [(g["stage"], g["count"]) for g in groups(service, "docling_unavailable")] == [("convert", 1)]
        assert [(g["stage"], g["count"]) for g in groups(service, "pages_waiting")] == [("describe", 1)]
        assert starts == 2 and runs == [] and frozen(stand, waiting) == before       # nothing was started for either
        state[0] = dependencies.UP
        wait_for(lambda: stand.row(held)["convert"] == "done")                       # Docling is back, the page model is not
        assert runs == [] and rows_of(service, waiting)["unread_pages"] == "first"
        stand.page.up()
        wait_for(lambda: all(stand.row(digest)["describe"] == "done" for digest in (waiting, held)))
        assert sorted(runs) == sorted(stand.row(digest)["epoch"] for digest in (waiting, held))
        consistent(stand, waiting), consistent(stand, held)
    assert sum("[HOLD_RESTORED]" in record.getMessage() for record in caplog.records) == 1


def earlier_release(stand, monkeypatch, files):
    """`files` files whose description an earlier release ended `image_missing` while Docker was away; the last has unread pictures.
    Returns them and the state of the container's check, which is still down."""
    state, digests = [DOWN], []
    container(monkeypatch, state)
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script={n: "read" for n in range(1, 6)}))
    with stand.door() as service:
        for number in range(1, files):
            path, digest = stand.source(f"{number}.docx", f"fictional {number}")
            stand.submit(service, path, digest)
            wait_for(lambda: stand.row(digest)["convert"] == "done")
            digests.append(digest)
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub())
        digests.append(partly_read(stand, service))
    with closing(DoorStore(stand.instance)) as store:
        for digest in digests:
            store.finish_description(store.item(digest), "u2", "skipped", "model_not_configured", None, None, 1, check="image_missing")
        store.db.execute("UPDATE events SET fields = json_remove(fields, '$.daemon') WHERE change = 'description_skipped'")
        store.db.commit()
    return digests, state


def test_the_recovery_in_one_pass_leaves_out_a_file_whose_pictures_come_first_and_takes_it_after_them(stand, monkeypatch):
    runs = described(monkeypatch, stand)
    (*others, first), state = earlier_release(stand, monkeypatch, 4)
    state[0] = dependencies.UP
    with stand.door() as service:
        wait_for(lambda: all(stand.row(digest)["describe"] == "done" for digest in others))
        sleep(0.2)
        assert stand.row(first)["describe"] == "skipped" and len(runs) == 3 and not service._recover_ids
        stand.page.up()
        wait_for(lambda: stand.row(first)["describe"] == "done")
        sleep(0.2)
        assert len(runs) == 4 and stand.read_whole(first)       # each described once, the first with its pictures


def test_a_description_a_person_started_during_the_recovery_is_not_opened_a_second_time(stand, monkeypatch):
    runs = described(monkeypatch, stand)
    (pressed, other, _), state = earlier_release(stand, monkeypatch, 3)
    with stand.door() as service:
        wait_for(lambda: service._dep[dependencies.CONTAINER].down)
        with service.changed:                      # the list is taken, and before its turn comes the person's start has been and gone
            items = [stand.row(digest)["item_id"] for digest in (pressed, other)]
            service.store.reopen_for_description(items[0])
            service._recovered = True
            service._recover_ids.extend(items)
        state[0] = dependencies.UP
        wait_for(lambda: all(stand.row(digest)["describe"] == "done" for digest in (pressed, other)))
        sleep(0.2)
        restarts = [fields for _, change, fields in stand.events() if change == "restarted"]
        assert len(restarts) == 2 and len(runs) == 2


def test_a_stop_during_a_later_reading_gives_the_start_back_also_when_the_host_went_first(stand, monkeypatch):
    """The pipe closes first and the order comes during the drain: the reading that is under way does not count, and nothing is lost."""
    runs = described(monkeypatch, stand)
    entered = []
    with stand.door() as service:
        digest = partly_read(stand, service)
        before, real = frozen(stand, digest), convert_stub()

        def slow(*args, **kwargs):
            entered.append(1)
            wait_for(lambda: service.stopping.is_set())
            sleep(0.3)
            return real(*args, **kwargs)

        monkeypatch.setattr(docling_comparison, "prepare_office", slow)
        stand.page.up()
        wait_for(lambda: entered)
        service.stop()                 # the host is gone
        service.request_stop()         # and the order comes while the reading drains
    assert stand.outcomes() == ["stopped"] and stand.row(digest) == before[0] and runs == []
    with closing(DoorStore(stand.instance)) as store:
        assert store.unread[stand.row(digest)["item_id"]].starts == 0
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub())
    with stand.door() as service:
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert stand.read_whole(digest) and runs == [stand.row(digest)["epoch"]]
        consistent(stand, digest)


def test_every_decision_of_a_turn_reads_the_turns_own_clock(stand, monkeypatch):
    """A retry time that passes between two decisions of one turn is neither skipped nor slept through, with a waiting description beside it."""
    described(monkeypatch, stand)
    seen = []
    with stand.door() as service:
        partly_read(stand, service)
        for name in ("_checks_due", "_not_due_now", "_next_wake"):
            real = getattr(service, name)
            monkeypatch.setattr(service, name, lambda *args, real=real, name=name: (seen.append((name, args)), real(*args))[1])
        turns, real_now = [], later_reading.now
        monkeypatch.setattr(later_reading, "now", lambda: (turns.append(real_now()), turns[-1])[1])
        with service.changed:
            service.changed.notify_all()
        wait_for(lambda: {name for name, _ in seen} == {"_checks_due", "_not_due_now", "_next_wake"})
    clocks = {"_checks_due": 2, "_not_due_now": 0, "_next_wake": 2}
    steady = {turn.steady for turn in turns}
    assert all(args[clocks[name]] in steady for name, args in seen)

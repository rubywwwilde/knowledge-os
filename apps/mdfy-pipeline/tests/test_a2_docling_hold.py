"""SPEC-327 B2.4 and test 5h: a later reading needs Docling as it needs the page model. While either is away no reading starts, and a start that
one of them ended is given back once, by the same rule and the same checks as every other unit of the worker (SPEC-324, Amendment 1, C1).

Each case runs on the protected profile, where the conversion then fails, and on an ordinary install, where the earlier reader takes over.
What Docling's launch and its check answer is a double; the route, its memory of a failed launch and the register are the real ones."""

import json
import threading
from contextlib import closing
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from memory_os import dependencies, door_steps, later_reading
from memory_os.converters import docling_comparison, docling_route
from memory_os.converters.docling_comparison import ComparisonError
from memory_os.door_store import DoorStore
from test_a2_later_reading import (  # noqa: F401 - fixtures
    consistent, convert_stub, described, frozen, groups, page, partly_read, rows_of, stand, wait_for)
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures

DOCLING = dependencies.DOCLING
INSTALLS = ["protected", "ordinary", "ordinary, the earlier reader fails too"]


@pytest.fixture(params=INSTALLS)
def world(request, stand, monkeypatch, runtime):  # noqa: F811
    """`away`: Docling cannot be launched and its check says so. `fail`: so many launches fail though the check passes. `asked`: its checks."""
    runs = described(monkeypatch, stand)
    made = SimpleNamespace(away=False, fail=0, asked=0, launches=0, runs=runs, install=request.param)
    real, recheck, earlier = convert_stub(), docling_route.recheck, door_steps._earlier_convert

    def launch(*args, **kwargs):
        made.launches += 1
        if made.away or made.fail:
            made.fail = max(0, made.fail - 1)
            raise ComparisonError("worker", "comparison_runtime_unavailable")
        return real(*args, **kwargs)

    def check():
        made.asked += 1
        outcome = recheck()
        return ("unavailable", "interpreter_missing") if made.away else outcome

    monkeypatch.setattr(docling_comparison, "prepare_office", launch)
    monkeypatch.setattr(docling_route, "recheck", check)
    if request.param != "protected":
        # the description of this stand needs no profile; the earlier reader's result is a double
        monkeypatch.delenv("MEMORY_OS_DSH_PROFILE")
        monkeypatch.setattr(dependencies, "register", with_description(dependencies.register))
        took_over = (door_steps.StepResult("done", note=door_steps._note("---\nkind: docx\n---\n\n# Earlier\n\nwords\n"), route="docx",
                                           provenance={"reader": "docx"}) if request.param == "ordinary" else
                     door_steps.StepResult("failed", "unexpected", route="docx"))
        monkeypatch.setattr(door_steps, "_earlier_convert", lambda item, roles, trace: took_over)
    else:
        monkeypatch.setattr(door_steps, "_earlier_convert", earlier)
    made.stand = stand
    return made


def with_description(register):
    return lambda roles, **options: [row for row in register(roles, environ={"MEMORY_OS_DSH_PROFILE": "synthetic"}, **options)]


def waiting(world, count=3):
    """`count` files in one service whose pictures met a closed page model."""
    return lambda service: [partly_read(world.stand, service, f"{n}.docx", f"fictional {n}") for n in range(count)]


def begun(world):
    return len(world.stand.events("pages_reading_started"))


def given_back(world):
    return [fields.get("given_back", False) for _, _, fields in world.stand.events("pages_reading_ended")]


def counted(service, digest, stand):  # noqa: F811
    return service.store.unread[stand.row(digest)["item_id"]].starts


def all_described(world, digests):
    wait_for(lambda: all(world.stand.row(digest)["describe"] == "done" for digest in digests))
    sleep(0.2)
    assert sorted(world.runs) == sorted(world.stand.row(digest)["epoch"] for digest in digests)      # each once
    for digest in digests:
        assert world.stand.read_whole(digest)
        consistent(world.stand, digest)


def test_one_failed_launch_costs_one_file_one_reading_and_no_other_any(world):
    with world.stand.door() as service:
        digests = waiting(world)(service)
        world.fail = 1
        world.stand.page.up()
        all_described(world, digests)
        assert begun(world) == 4 and given_back(world) == [False] * 4           # the check passes, so that start counts
        assert sorted(world.stand.outcomes()) == sorted(["other_reader" if world.install == "ordinary" else "failed"] + ["published"] * 3)
        assert not service._dep[DOCLING].down


def test_docling_that_is_away_starts_no_reading_and_is_asked_once_an_interval(world, monkeypatch):
    with world.stand.door() as service:
        digests = waiting(world)(service)
        before = [frozen(world.stand, digest) for digest in digests]
        world.away, launches = True, world.launches
        docling_route.mark_unavailable()                    # a conversion of another file has just failed
        monkeypatch.setenv("KWIZ_DEPENDENCY_RECHECK_MS", "300")
        world.asked = 0
        world.stand.page.up()
        sleep(1.0)
        assert begun(world) == 0 and world.launches == launches and 2 <= world.asked <= 5
        assert [frozen(world.stand, digest) for digest in digests] == before and world.runs == []
        assert service._dep[DOCLING].down and json.loads((world.stand.instance / "dependencies.json").read_text())[DOCLING]["state"] == "down"
        world.away = False
        all_described(world, digests)
        assert begun(world) == 3 and given_back(world) == [False] * 3


def test_a_launch_that_failed_since_docling_was_last_asked_is_asked_about_before_a_reading(world):
    """The page model and Docling were both found up a moment ago; then a new file's launch failed, and the route remembers it."""
    with world.stand.door() as service:
        (digest,) = waiting(world, 1)(service)
        with service.changed:
            reading, turn = service._reading, later_reading.now()
            reading._seen = {row.name: ("up", turn.steady) for row in reading.needs}
            assert [entry.sha256 for entry in reading.ready(turn)] == [digest] and reading.checks([], turn) == []
            docling_route.mark_unavailable()
            assert reading.ready(turn) == [] and [row.name for row in reading.checks([], turn)] == [DOCLING] and reading.wake(turn) == 0
            docling_route.recheck()
            assert [entry.sha256 for entry in reading.ready(turn)] == [digest]
            reading._seen = {}


def test_docling_already_down_through_a_held_file_starts_no_reading(world):
    if world.install != "protected":
        pytest.skip("on an ordinary install the earlier reader converts, and no file is held")
    with world.stand.door() as service:
        digests = waiting(world)(service)
        world.away = True
        path, held = world.stand.source("held.docx", "a held file")
        world.stand.submit(service, path, held)
        wait_for(lambda: world.stand.events("dependency_held"))
        world.stand.page.up()
        sleep(0.5)
        assert begun(world) == 0 and world.runs == []
        world.away = False
        all_described(world, [*digests, held])
        assert begun(world) == 3


def test_a_start_that_docling_ended_is_given_back_once_and_the_second_outage_counts(world):
    with world.stand.door() as service:
        (digest,) = waiting(world, 1)(service)
        before = frozen(world.stand, digest)
        real = docling_comparison.prepare_office

        def goes_away(*args, **kwargs):
            world.away = True
            return real(*args, **kwargs)

        docling_comparison.prepare_office = goes_away
        for number, back in ((1, True), (2, False)):
            world.stand.page.up()
            world.away = False
            wait_for(lambda: len(given_back(world)) == number)
            wait_for(lambda: service._dep[DOCLING].down)
            assert given_back(world)[-1] is back and counted(service, digest, world.stand) == number - 1
            assert frozen(world.stand, digest) == before and world.runs == []
        docling_comparison.prepare_office = real
        world.away = False
        all_described(world, [digest])
        assert begun(world) == 3


def test_a_restart_during_the_outage_asks_docling_first_and_keeps_what_was_given_back(world, monkeypatch):
    with world.stand.door() as service:
        (digest,) = waiting(world, 1)(service)
        real = docling_comparison.prepare_office
        monkeypatch.setattr(docling_comparison, "prepare_office", lambda *a, **k: (setattr(world, "away", True), real(*a, **k))[1])
        world.stand.page.up()
        wait_for(lambda: given_back(world) == [True])
    monkeypatch.setattr(docling_comparison, "prepare_office", real)
    world.asked, launches = 0, world.launches
    with world.stand.door() as service:
        wait_for(lambda: world.asked >= 2)
        assert begun(world) == 1 and world.launches == launches and world.runs == []
        entry = service.store.unread[world.stand.row(digest)["item_id"]]
        assert (entry.starts, entry.last, entry.returned) == (0, None, True)
        world.away = False
        all_described(world, [digest])
        assert begun(world) == 2


def test_a_file_that_takes_docling_down_each_time_ends_after_three_counted_readings(world):
    with world.stand.door() as service:
        (digest,) = waiting(world, 1)(service)
    real, launches = docling_comparison.prepare_office, []

    def takes_it_down(*args, **kwargs):
        launches.append(1)
        world.away = True
        return real(*args, **kwargs)

    docling_comparison.prepare_office = takes_it_down
    try:
        world.stand.page.up()
        for number in range(1, 5):
            world.away = False
            with world.stand.door() as service:
                wait_for(lambda: len(given_back(world)) == number)
                if number == 4:         # no reading is left: the description starts at once, and this service ends it
                    wait_for(lambda: world.stand.row(digest)["describe"] == "done")
        world.away = False
        with world.stand.door() as service:
            sleep(0.2)
            assert len(launches) == 4 and given_back(world) == [True, False, False, False] and world.runs == [0]
            assert [(g["stage"], g["count"]) for g in groups(service)] == [("convert", 1)]
            assert rows_of(service, digest)["unread_pages"] == "person"
    finally:
        docling_comparison.prepare_office = real


def test_docling_away_for_longer_than_the_wait_lets_the_description_go_and_then_a_person_reads(world, monkeypatch):
    monkeypatch.setenv("KWIZ_PICTURES_WAIT_MS", "1500")
    with world.stand.door() as service:
        start = monotonic()
        (digest,) = waiting(world, 1)(service)
        world.away = True
        docling_route.mark_unavailable()
        world.stand.page.up()
        sleep(0.8)
        assert world.runs == [] and rows_of(service, digest)["unread_pages"] == "first"
    with world.stand.door() as service:
        wait_for(lambda: world.stand.row(digest)["describe"] == "done")
        assert 1.3 < monotonic() - start < 4 and world.runs == [0] and begun(world) == 0
        assert rows_of(service, digest)["unread_pages"] == "person" and [g["count"] for g in groups(service)] == [1]
        world.away = False
        sleep(0.4)
        assert begun(world) == 0 and world.runs == [0]                 # a described file is never read again by itself


def test_docling_and_the_app_away_over_a_weekend_one_reading_goes_before_the_description(world, monkeypatch):
    with world.stand.door() as service:
        (digest,) = waiting(world, 1)(service)
    monkeypatch.setenv("KWIZ_PICTURES_WAIT_MS", "1")
    world.stand.page.up()
    with world.stand.door() as service:
        all_described(world, [digest])
        assert begun(world) == 1


def test_docling_away_together_with_the_descriptions_model_is_asked_before_the_description_goes_on(world, monkeypatch):
    state = [dependencies.UP]
    monkeypatch.setattr(dependencies, "_container_check", lambda trace: state[0])
    with world.stand.door() as service:
        (digest,) = waiting(world, 1)(service)
        wait_for(lambda: service._dep[dependencies.CONTAINER].checked)      # the worker's own first check has ended
        state[0] = dependencies.Verdict("down", "docker_unavailable")
        with service.changed:
            service._apply_checks([(next(row for row in service._rows if row.name == dependencies.CONTAINER), state[0], "recheck")])
        world.away = True
        docling_route.mark_unavailable()
        world.stand.page.up()
        wait_for(lambda: service._dep[DOCLING].down)
        monkeypatch.setenv("KWIZ_PICTURES_WAIT_MS", "300")
        sleep(0.5)
        assert world.runs == []
        world.away = False
        with service.changed:
            service._dep[DOCLING].next = monotonic() + 600             # nothing but the container's return asks it again
        state[0] = dependencies.UP
        all_described(world, [digest])
        assert begun(world) == 1


@pytest.mark.parametrize("brings", ["nothing", "two pictures"])
def test_the_page_model_that_goes_away_inside_a_reading_gives_the_start_back_whatever_it_brought(world, brings):
    with world.stand.door() as service:
        (digest,) = waiting(world, 1)(service)
        server, first = world.stand.page, 1 if brings == "nothing" else 3
        server.on_ask = lambda number: (setattr(server, "status", 503), threading.Thread(target=server.down).start()) if number == first else None
        server.up()
        wait_for(lambda: len(given_back(world)) == 1)
        assert given_back(world) == [True] and world.stand.outcomes() == ["no_gain" if brings == "nothing" else "published"]
        entry = service.store.unread[world.stand.row(digest)["item_id"]]
        assert (entry.starts, entry.last, entry.returned) == (0, None, True) and world.runs == []
        with service.changed:            # a published note and the removal of the files before it are one step of the worker
            consistent(world.stand, digest)
        wait_for(lambda: server.server is None)
        server.on_ask, server.status = lambda number: None, 200
        server.up()
        all_described(world, [digest])


def test_a_persons_start_opens_the_one_given_back_start_again(world):
    with world.stand.door() as service:
        (digest,) = waiting(world, 1)(service)
    with closing(DoorStore(world.stand.instance)) as store:
        item = store.item(digest)
        later_reading.end(store, item["item_id"], later_reading.begin(store, item, "u"), "failed", 5, given_back=True)
        assert (store.unread[item["item_id"]].starts, store.unread[item["item_id"]].returned) == (0, True)
        with store.db:
            store._event(item["item_id"], "restarted", later_reading._now(), epoch=item["epoch"])       # a published reading
        store._refresh_skipped(item["item_id"])
        assert store.unread[item["item_id"]].returned
        with store.db:
            store._event(item["item_id"], "restarted", later_reading._now())                            # a person's whole start
        store._refresh_skipped(item["item_id"])
        assert not store.unread[item["item_id"]].returned


def test_docling_taken_out_of_the_configuration_leaves_no_automatic_reading(world, monkeypatch):
    with world.stand.door() as service:
        (digest,) = waiting(world, 1)(service)
        assert rows_of(service, digest)["unread_pages"] == "first"
    monkeypatch.delenv("MEMORY_OS_DOCLING_PYTHON")
    world.stand.page.up()
    with world.stand.door() as service:
        wait_for(lambda: world.stand.row(digest)["describe"] == "done")
        assert world.runs == [0] and begun(world) == 0 and rows_of(service, digest)["unread_pages"] == "person"

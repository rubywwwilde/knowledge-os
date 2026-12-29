"""First graph setup in a library with manual types and links."""

import json
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import Counter
from contextlib import closing
from datetime import datetime

import pytest

from fakelake import Crash, FakeLake
from helpers import batch, person, role_claim
from kos_graph import guard
from kos_graph.errors import LakeRefused, LakeUnreachable
from kos_graph.extraction.commands import install_term_handler, restore_handlers, saved_handlers
from kos_graph.harness.route import HarnessRoute
from kos_graph.lake import HttpTransport, LakeClient
from kos_graph.session import property_values
from kos_graph.store import Store
from test_cli import URL, run, write_claims
from test_extraction_cli import ANSWER, CID, NoteLake, process
from test_fault_process import SRC, serve
from test_registry import HEAD, TYPE

FLAG = "--separate-user-types"


def mark(data, *options, url=URL):
    return ["lake", "mark-test", "--url", url, "--data", str(data), *options]


def separate(data, url=URL):
    return mark(data, "--with-files", FLAG, url=url)


def ensure(data, *more, url=URL):
    return ["schema", "ensure", "--url", url, "--data", str(data), "--test-lake", *more]


def refused(args, lake, capsys, reason, status=4):
    before = lake.events
    code, out, err = run(args, lake, capsys)
    result = json.loads(out)
    assert code == status and result["reason"] == reason and lake.events == before
    assert f"reason={reason}" in err and "[LAKE_WRITE]" not in err and "MODEL_CALL_SENT" not in err
    return result.get("message")


def mappings(data):
    with closing(Store.open(data, write=False)) as store:
        assert store.meta("separate_user_types") == store.marker and store.marker
        return store.registry_ids(store.marker)


def test_setup_and_both_repeats_report_the_durable_choice(tmp_path, capsys):
    lake, data = FakeLake(), tmp_path / "graph"
    lake.t_create_type("Books")
    message = refused(mark(data, "--with-files"), lake, capsys, "own_types")
    assert FLAG in message and "recover" in message and "backup" in message
    for args, how in [(separate(data), "new"), (mark(data, "--with-files"), "already"), (separate(data), "already")]:
        code, out, err = run(args, lake, capsys)
        result = json.loads(out)
        assert code == 0 and result["mark"] == how and result["mode"] == "separate_user_types"
        assert "[TEST_LAKE_MARKED]" in err and "mode=separate_user_types" in err
        assert "Books" not in err and lake.events == 3
        with closing(Store.open(data, write=False)) as store:
            assert result["marker"] == store.marker == store.meta("separate_user_types")


def test_ordinary_binding_keeps_a_user_type_named_like_the_new_marker(tmp_path, capsys):
    lake, data = FakeLake(), tmp_path / "graph"
    ordinary = mark(data, "--with-files")
    assert run(ordinary, lake, capsys)[0] == 0
    manual = lake.t_create_type(guard.SEPARATE_MARKER_TYPE)["id"]
    original = lake.t_create_object("Ledger", manual)
    before = lake.events
    code, out, _ = run(ordinary, lake, capsys)
    assert code == 0 and json.loads(out)["mark"] == "already" and "mode" not in json.loads(out)
    assert run(["lake", "check", "--url", URL, "--data", str(data), "--test-lake"], lake, capsys)[0] == 0
    assert lake.events == before and lake.t_list_objects(manual)["objects"] == [original]
    refused(mark(tmp_path / "replacement", "--with-files"), lake, capsys, "marker_ambiguous")


def test_manual_relations_and_inherited_fields_survive_projection_and_a_later_extension(tmp_path, capsys):
    lake, data = FakeLake(), tmp_path / "graph"
    manual = lake.t_create_type("Person")["id"]
    lake.t_create_type("pEOpLe")
    books = lake.t_create_type("Books")["id"]
    first = lake.t_create_object("Ann Alpha", manual)["id"]
    second = lake.t_create_object("A book", books)["id"]
    link = lake.t_create_property(books, "Assigned to", "objects", manual)
    lake.t_add_value(second, link["property"]["propertyId"], {"objectId": first})
    role = lake.t_create_property("system:thing", "Role", "texts")["property"]["propertyId"]
    lake.t_add_value(first, role, {"text": "Original", "formatId": "system:plaintext"})
    for label in ("Aliases", "Assigned to", "Subject"):
        lake.t_create_property("system:thing", label, "objects")
    before = {oid: lake.t_get_object(oid) for oid in (manual, books, first, second)}
    fields = {tid: lake.t_get_properties(tid) for tid in (manual, books)}
    existing = set(lake.objs)
    assert run(separate(data), lake, capsys)[0] == 0
    claims = write_claims(tmp_path, [batch(objects=[person(aliases=["Ann"])], claims=[role_claim("p1", "CEO", "Ann is CEO.")])])
    args = ["enter", "--url", URL, "--data", str(data), "--test-lake", "--claims", claims, "--today", "2026-11-09"]
    assert run(args, lake, capsys)[0] == 0
    ids = mappings(data)
    assert all(row["mapped"] == "created" and not existing.intersection((row["lake_id"], row["partner_id"])) for row in ids.values())
    graph_person = ids["object_type", "person"]["lake_id"]
    managed, = lake.find("Ann Alpha", graph_person)
    view = lake.t_get_object(managed["id"])
    assert managed["id"] != first and not property_values(view, role)
    assert property_values(view, ids["value_class", "role"]["lake_id"])[0]["object"]["text"] == "CEO"
    user_member = lake.t_create_object("waiting", ids["object_type", "state_vocabulary"]["lake_id"])["id"]
    weight = lake.t_create_property(graph_person, "Weight", "texts")["property"]["propertyId"]
    extension = tmp_path / "new.toml"
    extension.write_text(HEAD + TYPE.format(key="books", name="Books", parent="thing") + '''
[[value_class]]
key = "weight"
name = "Weight"
subject_types = ["person"]
value_kind = "numbers"
single_valued = true
since = "0.2"
[[member]]
key = "state.waiting"
type = "state_vocabulary"
name = "waiting"
since = "0.2"
''')
    assert run(ensure(data, "--registry", str(extension)), lake, capsys)[0] == 0
    extended = mappings(data)
    assert extended["object_type", "books"]["lake_id"] != books
    assert extended["value_class", "weight"]["lake_id"] != weight
    assert extended["member", "state.waiting"]["lake_id"] != user_member
    assert all(extended[key] == value for key, value in ids.items())
    events = lake.events
    assert run(ensure(data), lake, capsys)[0] == 0 and events == lake.events and mappings(data) == extended
    assert before == {oid: lake.t_get_object(oid) for oid in before}
    assert fields == {tid: lake.t_get_properties(tid) for tid in fields}


def test_extraction_does_not_take_an_identically_named_manual_organization(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data = NoteLake(), str(tmp_path / "graph")
    manual = lake.t_create_type("Organization")["id"]
    original = lake.t_create_object("Kestrel Shelving Ltd", manual)["id"]
    before = lake.t_get_object(original)
    assert run(["owner", "--data", data, "--name", "Invented Owner"], lake, capsys)[0] == 0
    assert run(separate(data), lake, capsys)[0] == 0
    answer = tmp_path / "answer.json"
    answer.write_text(ANSWER)
    for attempt in range(2):
        prior = lake.events
        code, _, _ = process(lake, data, capsys, "--content-id", CID, "--answer-file", str(answer))
        assert code == 0 and (not attempt or lake.events == prior)
        managed = mappings(data)["object_type", "organization"]["lake_id"]
        assert len(lake.find("Kestrel Shelving Ltd", managed)) == 1 and managed != manual
        assert lake.t_get_object(original) == before


@pytest.mark.parametrize("options", [(FLAG,), ("--new-empty-lake", FLAG), ("--with-files", "--new-empty-lake", FLAG)])
def test_invalid_options_never_open_the_store(tmp_path, capsys, options):
    lake, data = FakeLake(), tmp_path / "graph"
    assert run(mark(data, *options), lake, capsys)[0] == 2
    assert not data.exists() and not lake.calls


def test_workspace_address_and_server_folder_guards_still_apply(tmp_path, capsys):
    lake, data = FakeLake(), tmp_path / "graph"
    refused(separate(data, "http://127.0.0.1:1/w/other/mcp"), lake, capsys, "other_workspace")
    refused(separate(data, "http://192.0.2.1/mcp"), lake, capsys, "not_loopback")
    assert not lake.calls
    lake.graph_set_up = False
    refused(separate(data), lake, capsys, "other_folder")


@pytest.mark.parametrize("case", ["ordinary", "missing", "doubled", "mismatch", "other", "partial", "prior", "assertion"])
def test_unproven_or_different_binding_refuses(tmp_path, capsys, case):
    lake, data = FakeLake(), tmp_path / "graph"
    reason = "store_already_bound"
    if case == "ordinary":
        assert run(mark(data, "--with-files"), lake, capsys)[0] == 0
        reason = "separation_not_enabled"
    elif case in ("missing", "doubled", "mismatch"):
        assert run(separate(data), lake, capsys)[0] == 0
        tid = lake.find(guard.SEPARATE_MARKER_TYPE)[0]["id"]
        if case == "missing":
            lake.t_trash(tid)
        elif case == "doubled":
            lake.t_create_type(guard.MARKER_TYPE)
        else:
            lake.t_rename(lake.t_list_objects(tid)["objects"][0]["id"], "other")
    elif case in ("other", "partial"):
        if case == "other":
            assert run(separate(tmp_path / "elsewhere"), lake, capsys)[0] == 0
        else:
            lake.t_create_type(guard.MARKER_TYPE)
        reason = "other_graph"
    elif case == "prior":
        with closing(Store.open(data)) as store:
            store.put_registry_id("prior", "object_type", "person", "unknown", None, "0.1", "created")
        reason = "setup_incomplete"
    else:
        lake.t_create_type("Assertion")
        reason = "assertion_conflict"
    with closing(Store.open(data)) as store:
        binding = store.marker, store.meta("separate_user_types")
        snapshot = list(store.conn.iterdump())
    assert refused(separate(data), lake, capsys, reason)
    with closing(Store.open(data, write=False)) as store:
        assert binding == (store.marker, store.meta("separate_user_types"))
        if case == "ordinary":
            assert list(store.conn.iterdump()) == snapshot


@pytest.mark.parametrize("replace_type", [True, False])
def test_recreated_marker_with_matching_names_is_not_the_bound_pair(tmp_path, capsys, replace_type):
    lake, data = FakeLake(), tmp_path / "graph"
    assert run(separate(data), lake, capsys)[0] == 0
    tid = lake.find(guard.SEPARATE_MARKER_TYPE)[0]["id"]
    obj, = lake.t_list_objects(tid)["objects"]
    lake.t_trash(obj["id"])
    if replace_type:
        lake.t_trash(tid)
        tid = lake.t_create_type(guard.SEPARATE_MARKER_TYPE)["id"]
    lake.t_create_object(obj["name"], tid)
    assert "restore" in refused(separate(data), lake, capsys, "store_already_bound")
    refused(ensure(data), lake, capsys, "marker_mismatch")


@pytest.mark.parametrize("stage", ["marker_type", "marker_object", "create_type", "create_property", "create_object"])
def test_a_lost_reply_cannot_be_recovered_by_name_even_in_an_empty_library(tmp_path, capsys, stage):
    lake, data = FakeLake(), tmp_path / "graph"
    if stage.startswith("marker"):
        lake.crash_after_event = 1 if stage == "marker_type" else 2
        args = separate(data)
    else:
        assert run(separate(data), lake, capsys)[0] == 0
        create = getattr(lake, "t_" + stage)

        def crash(**kwargs):
            create(**kwargs)
            raise Crash()

        setattr(lake, "t_" + stage, crash)
        args = ensure(data)
    with pytest.raises(Crash):
        run(args, lake, capsys)
    for retry in (separate(data), mark(data, "--with-files"), mark(data, "--new-empty-lake")):
        assert "restore" in refused(retry, lake, capsys, "setup_incomplete")
    assert "restore" in refused(ensure(data), lake, capsys, "setup_incomplete")
    refused(mark(tmp_path / "replacement", "--with-files"), lake, capsys, "other_graph")


@pytest.mark.parametrize("kind", ["person", "assertion"])
def test_lost_object_creation_reply_never_causes_adoption_by_name(tmp_path, capsys, kind):
    lake, data = FakeLake(), tmp_path / "graph"
    assert run(separate(data), lake, capsys)[0] == 0
    assert run(ensure(data), lake, capsys)[0] == 0
    claims = write_claims(tmp_path, [batch(objects=[person()], claims=[role_claim("p1", "CEO", "Ann is CEO.")])])
    args = ["enter", "--url", URL, "--data", str(data), "--test-lake", "--claims", claims]
    type_id = mappings(data)["object_type", kind]["lake_id"]
    create = lake.t_create_object

    def lose_reply(**kwargs):
        made = create(**kwargs)
        if kwargs["typeId"] == type_id:
            raise Crash()
        return made

    lake.t_create_object = lose_reply
    with pytest.raises(Crash):
        run(args, lake, capsys)
    created, = lake.t_list_objects(type_id)["objects"]
    create(created["name"], type_id)
    assert "restore" in refused(args, lake, capsys, "setup_incomplete")


@pytest.mark.parametrize("column", ["lake_id", "partner_id"])
def test_lost_mapped_definitions_cannot_be_replaced_by_namesakes(tmp_path, capsys, column):
    lake, data = FakeLake(), tmp_path / "graph"
    assert run(separate(data), lake, capsys)[0] == 0
    assert run(ensure(data), lake, capsys)[0] == 0
    ids = mappings(data)
    lake.t_trash(ids["link_class", "assigned_to"][column])
    lake.t_create_property(ids["object_type", "task"]["lake_id"], "Assigned to", "objects")
    extension = tmp_path / "new.toml"
    extension.write_text(HEAD + TYPE.format(key="books", name="Books", parent="thing"))
    refused(ensure(data, "--registry", str(extension)), lake, capsys, "registry_id_missing", 5)
    assert mappings(data) == ids


# ---- a write that was stopped: only what may have happened stops the graph

STOPPED = {"marker_type": "create_type", "marker_object": "create_object", "schema": "create_property", "enter": "create_object"}


class Held(FakeLake):
    """Keeps the next call of the tool `hold` in flight until it is let go, and then carries it out or never does."""

    def __init__(self, carried_out):
        super().__init__()
        self.carried_out, self.hold, self.held, self.let_go = carried_out, None, threading.Event(), threading.Event()

    def call(self, tool, args):
        if tool == self.hold:
            self.hold = None
            self.held.set()
            self.let_go.wait(20)
            if not self.carried_out:
                raise LakeRefused("never carried out", tool=tool)
        return super().call(tool, args)


class DatedLake(FakeLake):
    """IDs as the app makes them: UUIDv7, which hold the millisecond of the creation, here `ago` seconds back (less than 0: later)."""
    ago = 0

    def _id(self, prefix="o"):
        self.n += 1
        return str(uuid.UUID(int=int((time.time() - self.ago) * 1000) << 80 | 7 << 76 | 2 << 62 | self.n))


@pytest.fixture
def waits(monkeypatch):
    """The waits asked for, none of them real: the clock moves on by each. `waits.during` runs inside a wait."""
    class Waits(list):
        during = staticmethod(lambda: None)
    waits = Waits()

    def sleep(seconds):
        waits.append(seconds)
        waits.during()
    monkeypatch.setattr(guard, "_sleep", sleep, raising=False)
    monkeypatch.setattr(guard, "_clock", lambda: time.time() + sum(waits), raising=False)
    return waits


def commands(tmp_path, data, url=URL):
    claims = write_claims(tmp_path, [batch(objects=[person()], claims=[role_claim("p1", "CEO", "Ann is CEO.")])])
    return {"marker": separate(data, url), "schema": ensure(data, url=url),
            "enter": ["enter", "--url", url, "--data", str(data), "--test-lake", "--claims", claims, "--today", "2026-11-09"]}


def up_to(stage, steps, lake, capsys):
    """Run what comes before the command to be stopped; its arguments."""
    for name, args in steps.items():
        if stage.startswith(name):
            return args
        assert run(args, lake, capsys)[0] == 0


def made(lake):
    """Every name in the Lake with how often it stands there, without the trash, the marker's own letters and an assertion's key."""
    return Counter(o["name"].split(":")[0] if o["name"].startswith(guard.MARKER_PREFIX) else o["name"].split(" · ")[-1]
                   for o in lake.objs.values() if not o["trashed"])


def undisturbed(tmp_path, capsys):
    lake = FakeLake()
    for args in commands(tmp_path, tmp_path / "undisturbed").values():
        assert run(args, lake, capsys)[0] == 0
    return made(lake)


def pending(data):
    with closing(Store.open(data, write=False)) as store:
        return store.meta(guard.PENDING)


def fail_once(lake, tool, failure, when=lambda arguments: True):
    """The next call of `tool` (that `when` picks) fails before the Lake does anything."""
    create = getattr(lake, "t_" + tool)

    def failing(**kwargs):
        if not when(kwargs):
            return create(**kwargs)
        delattr(lake, "t_" + tool)
        failure(tool, kwargs)
    setattr(lake, "t_" + tool, failing)


def lose_reply(lake, tool, when=lambda arguments: True):
    """The next call of `tool` is carried out and its reply is lost; the list gets what it made."""
    create, left = getattr(lake, "t_" + tool), []
    fail_once(lake, tool, lambda _, arguments: left.append(create(**arguments)) or timed_out(tool, arguments), when)
    return left


def refuse(tool, arguments):
    raise LakeRefused("The type is in the trash.", tool=tool)


def not_connected(tool, arguments):
    HttpTransport("http://127.0.0.1:9/mcp", "r").call(tool, arguments)       # the transport's own error: nothing listens there


def timed_out(tool, arguments):
    raise LakeUnreachable(deadline=True, tool=tool)


def finish(steps, lake, capsys, reference):
    """Every command works again and the Lake ends as if nothing had been stopped."""
    for args in steps.values():
        code, out, err = run(args, lake, capsys)
        assert code == 0, (out, err[-600:])
    assert made(lake) == reference


@pytest.mark.parametrize("failure", [refuse, not_connected])
@pytest.mark.parametrize("stage", STOPPED)
def test_a_create_that_certainly_wrote_nothing_does_not_lock_the_graph(tmp_path, capsys, waits, stage, failure):
    lake, data = FakeLake(), tmp_path / "graph"
    steps = commands(tmp_path, data)
    args = up_to(stage, steps, lake, capsys)
    fail_once(lake, STOPPED[stage], failure)
    code, out, _ = run(args, lake, capsys)
    assert code == 5 and json.loads(out)["reason"] == ("refused" if failure is refuse else "unreachable")
    finish(steps, lake, capsys, undisturbed(tmp_path, capsys))
    assert not waits and not pending(data)


def end_in_flight(tmp_path, capsys, stage, number, carried_out):
    """A real command that gets the signal `number` while its create is in flight. Returns the Lake, the store's folder and the commands."""
    lake, data = Held(carried_out), tmp_path / "graph"
    server = serve(lake)
    try:
        steps = commands(tmp_path, data, f"http://127.0.0.1:{server.server_address[1]}/mcp")
        args = up_to(stage, steps, lake, capsys)
        lake.hold = STOPPED[stage]
        command = subprocess.Popen([sys.executable, "-B", "-m", "kos_graph", *args], env={"PYTHONPATH": str(SRC)},
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        assert lake.held.wait(20)
        command.send_signal(number)
        time.sleep(0.3)                        # the signal is there well before the Lake answers
        lake.let_go.set()
        assert command.wait(20) == -number
    finally:
        lake.let_go.set()
        server.shutdown()
        server.server_close()
    return lake, data, steps


@pytest.fixture
def interruptible():
    """Ctrl-C and a closed window as at a terminal, for this process and the ones it starts: in the background a shell can have them ignored."""
    before = {number: signal.signal(number, handler) for number, handler in ((signal.SIGINT, signal.default_int_handler),
                                                                              (signal.SIGHUP, signal.SIG_DFL))}
    yield
    for number, handler in before.items():
        signal.signal(number, handler)


@pytest.mark.parametrize("stage,number", [*((stage, signal.SIGTERM) for stage in STOPPED), ("enter", signal.SIGINT),
                                          ("enter", signal.SIGHUP)])
def test_a_stop_waits_for_the_create_in_flight_and_the_next_command_goes_on(tmp_path, capsys, waits, interruptible, stage, number):
    lake, data, steps = end_in_flight(tmp_path, capsys, stage, number, carried_out=True)
    finish(steps, lake, capsys, undisturbed(tmp_path, capsys))
    assert not waits and not pending(data)


@pytest.mark.parametrize("stage", STOPPED)
def test_a_command_killed_with_a_create_in_flight_goes_on_when_nothing_was_written(tmp_path, capsys, waits, stage):
    lake, data, steps = end_in_flight(tmp_path, capsys, stage, signal.SIGKILL, carried_out=False)
    finish(steps, lake, capsys, undisturbed(tmp_path, capsys))
    assert len(waits) == 1 and 0 < waits[0] <= 45 and not pending(data)


@pytest.fixture
def harness_route():
    """The Harness route's own handler of the stop signals, installed as `process` installs it; its end of the process is a list."""
    before, route, ended = saved_handlers(), HarnessRoute(setup=None, cap=0.1), []
    route.terminate = ended.append
    route.ended = ended
    hangup = signal.getsignal(signal.SIGHUP)
    install_term_handler(route)
    yield route
    restore_handlers(before)
    signal.signal(signal.SIGHUP, hangup)


@pytest.mark.parametrize("number,ignored", [(signal.SIGTERM, None), (signal.SIGINT, None), (signal.SIGHUP, None),
                                            (signal.SIGTERM, signal.SIGHUP)])
def test_a_held_stop_is_given_to_the_handler_that_was_there_once_the_id_is_recorded(tmp_path, capsys, waits, harness_route, number, ignored):
    lake, data, seen = FakeLake(), tmp_path / "graph", []
    signal.signal(signal.SIGHUP, signal.SIG_IGN if ignored else harness_route.on_signal)       # ignored: under nohup
    args = up_to("enter", commands(tmp_path, data), lake, capsys)
    create = lake.t_create_object
    harness_route.terminate = lambda got: seen.append((got, pending(data), len(lake.find("Ann Alpha"))))

    def stopped(**kwargs):
        lake.t_create_object = create
        signal.raise_signal(ignored or number)
        signal.raise_signal(number)
        assert not seen
        return create(**kwargs)
    lake.t_create_object = stopped
    assert run(args, lake, capsys)[0] == 0           # the stand-in for the end of the process lets the command go on
    assert seen == [(number, None, 1)] and signal.getsignal(number) == harness_route.on_signal
    assert signal.getitimer(signal.ITIMER_REAL) == (0, 0)


def second_stop_inside_the_first(frame, event, _):
    """A trace that sends one more stop when the handler of the first has run one line."""
    if frame.f_code.co_name == "hold":
        if event == "line" and frame.f_lineno > frame.f_code.co_firstlineno + 1:
            sys.settrace(None)
            signal.raise_signal(signal.SIGTERM)
        return second_stop_inside_the_first


@pytest.mark.parametrize("trace", [None, second_stop_inside_the_first])
def test_a_create_that_hangs_holds_a_stop_only_so_long(tmp_path, capsys, waits, harness_route, monkeypatch, trace):
    monkeypatch.setattr(guard, "STOP_HOLD", 0.2, raising=False)
    lake, data = FakeLake(), tmp_path / "graph"
    steps = commands(tmp_path, data)
    args = up_to("enter", steps, lake, capsys)

    def end(number):
        raise Crash()
    harness_route.terminate = end
    fail_once(lake, "create_object", lambda tool, sent: sys.settrace(trace) or signal.raise_signal(signal.SIGTERM) or time.sleep(5))
    started = time.monotonic()
    with pytest.raises(Crash):
        run(args, lake, capsys)
    assert 0.2 <= time.monotonic() - started < 3 and pending(data)
    assert signal.getsignal(signal.SIGTERM) == harness_route.on_signal and signal.getitimer(signal.ITIMER_REAL) == (0, 0)
    finish(steps, lake, capsys, undisturbed(tmp_path, capsys))
    assert len(waits) == 1


def test_an_interrupted_command_is_not_reported_as_done(tmp_path, capsys, waits, interruptible):
    lake, data = FakeLake(), tmp_path / "graph"
    args = up_to("enter", commands(tmp_path, data), lake, capsys)
    fail_once(lake, "create_object", lambda tool, sent: signal.raise_signal(signal.SIGINT) or timed_out(tool, sent))
    with pytest.raises(KeyboardInterrupt):
        run(args, lake, capsys)
    out, err = capsys.readouterr()
    result = json.loads(out)
    assert (result["outcome"], result["reason"]) == ("not_done", "stopped")
    assert "outcome=not_done" in err.split("[RUN_FINISHED]")[1] and "error_class=KeyboardInterrupt" in err
    with closing(Store.open(data, write=False)) as store:
        assert store.one("SELECT outcome FROM asrt_runs WHERE run_id=?", (result["run_id"],))["outcome"] == "not_done"


@pytest.mark.parametrize("step,tool,kind,name", [
    ("marker", "create_type", "type", guard.SEPARATE_MARKER_TYPE), ("marker", "create_object", "object", guard.MARKER_PREFIX),
    ("schema", "create_type", "type", "Person"), ("schema", "create_property", "property", "Aliases"),
    ("enter", "create_object", "object", "Ann Alpha"), ("enter", "create_object", "object", " · ")])
def test_what_a_lost_write_left_is_named_and_once_it_is_in_the_trash_the_same_command_goes_on(tmp_path, capsys, waits, step, tool, kind, name):
    lake, data = FakeLake(), tmp_path / "graph"
    steps = commands(tmp_path, data)
    args = up_to(step, steps, lake, capsys)
    left = lose_reply(lake, tool, lambda sent: name in sent["name"])
    assert json.loads(run(args, lake, capsys)[1])["reason"] == "deadline"
    left = left[0].get("property", left[0])
    left_id = left.get("propertyId") or left["id"]
    for _ in range(2):
        code, out, err = run(args, lake, capsys)
        message = json.loads(out)["message"]
        assert code == 4 and f'the {kind} "{left["name"]}" (ID {left_id}' in message
        assert "trash" in message and "same command again" in message and "backup" not in message
        assert "that write did" not in message and ("neither you, an agent nor anyone else made it" in message) == (step != "marker")
        assert left["name"] not in err and message not in err and f"lake_id={left_id}" in err
    lake.t_trash(left_id)
    finish(steps, lake, capsys, undisturbed(tmp_path, capsys))
    assert len(waits) == 1 and not pending(data)


@pytest.mark.parametrize("half_made", [False, True])
@pytest.mark.parametrize("stage", STOPPED)
def test_the_marking_command_says_what_stands_in_the_way_of_any_command(tmp_path, capsys, waits, stage, half_made):
    lake, data = FakeLake(), tmp_path / "graph"
    steps = commands(tmp_path, data)
    args = up_to(stage, steps, lake, capsys)
    left = fail_once(lake, STOPPED[stage], refuse) if half_made else lose_reply(lake, STOPPED[stage])
    assert run(args, lake, capsys)[0] == 5
    if not half_made:
        left = left[0].get("property", left[0])
        left_id = left.get("propertyId") or left["id"]
        assert left_id in refused(separate(data), lake, capsys, "setup_incomplete")
        lake.t_trash(left_id)
    code, out, _ = run(separate(data), lake, capsys)
    assert code == 0 and json.loads(out)["mark"] == {"marker_type": "new", "marker_object": "resumed"}.get(stage, "already")
    finish(steps, lake, capsys, undisturbed(tmp_path, capsys))


@pytest.mark.parametrize("stage", STOPPED)
def test_a_write_carried_out_late_is_caught_in_the_wait_and_stops_the_graph(tmp_path, capsys, waits, stage):
    lake, data, sent = FakeLake(), tmp_path / "graph", []
    args = up_to(stage, commands(tmp_path, data), lake, capsys)
    create = getattr(lake, "t_" + STOPPED[stage])
    fail_once(lake, STOPPED[stage], lambda tool, arguments: sent.append(arguments) or timed_out(tool, arguments))
    assert json.loads(run(args, lake, capsys)[1])["reason"] == "deadline"
    waits.during = lambda: create(**sent.pop())
    before = lake.events
    code, out, err = run(args, lake, capsys)
    assert code == 4 and "restore" in json.loads(out)["message"] and "[LAKE_WRITE]" not in err
    assert len(waits) == 1 and lake.events == before + 1
    assert "restore" in refused(args, lake, capsys, "setup_incomplete") and len(waits) == 1


@pytest.mark.parametrize("stage", ["schema", "enter"])
def test_a_namesake_a_person_makes_after_the_stop_is_not_taken(tmp_path, capsys, waits, stage):
    lake, data, sent = FakeLake(), tmp_path / "graph", []
    args = up_to(stage, commands(tmp_path, data), lake, capsys)
    fail_once(lake, STOPPED[stage], lambda tool, arguments: sent.append(arguments) or timed_out(tool, arguments))
    assert run(args, lake, capsys)[0] == 5
    getattr(lake, "t_" + STOPPED[stage])(**sent.pop())
    ids = mappings(data)
    assert "restore" in refused(args, lake, capsys, "setup_incomplete") and not waits
    assert mappings(data) == ids and pending(data)


@pytest.mark.parametrize("ago", [60, -60])
@pytest.mark.parametrize("tool,label", [("create_type", "Person"), ("create_property", "Aliases"), ("create_object", "waiting"),
                                        ("create_type", "text")])
def test_a_namesake_of_a_definition_made_at_another_time_is_not_a_lost_write(tmp_path, capsys, waits, tool, label, ago):
    lake, data = DatedLake(), tmp_path / "graph"
    lake.ago = ago
    manual = lake.t_create_type("Person")["id"]
    lake.t_create_property("system:thing", "Aliases", "texts")
    lake.ago = 0
    steps = commands(tmp_path, data)
    extension = tmp_path / "new.toml"
    extension.write_text(HEAD + '[[member]]\nkey = "state.waiting"\ntype = "state_vocabulary"\nname = "waiting"\nsince = "0.2"\n'
                         + TYPE.format(key="words", name="text", parent="thing"))
    args = steps["schema"]
    assert run(steps["marker"], lake, capsys)[0] == 0
    if label == "text":                      # the app's own type, whose ID is a name
        manual, args = "system:text", ensure(data, "--registry", str(extension))
    if tool == "create_object":
        assert run(args, lake, capsys)[0] == 0
        lake.ago = ago
        manual = lake.t_create_object("waiting", mappings(data)["object_type", "state_vocabulary"]["lake_id"])["id"]
        lake.ago = 0
        args = ensure(data, "--registry", str(extension))
    fail_once(lake, tool, timed_out, lambda sent: sent["name"] == label)
    assert run(args, lake, capsys)[0] == 5 and json.loads(pending(data))["name"] == label
    assert run(args, lake, capsys)[0] == 0 and len(waits) == 1
    assert manual not in {row["lake_id"] for row in mappings(data).values()} and len(lake.find(label)) == 2


@pytest.mark.parametrize("label", ["Source", "Subject"])
def test_a_field_that_the_history_type_inherits_is_not_the_lost_write(tmp_path, capsys, waits, label):
    lake, data = DatedLake(), tmp_path / "graph"
    lake.ago = 60
    own = lake.t_create_property("system:thing", label, "texts")["property"]["propertyId"]
    lake.ago = 0
    args = up_to("schema", commands(tmp_path, data), lake, capsys)
    fail_once(lake, "create_property", timed_out,
              lambda sent: sent["name"] == label and lake.objs[sent["id"]]["name"] == "Assertion")
    assert run(args, lake, capsys)[0] == 5 and json.loads(pending(data))["name"] == label
    assert run(args, lake, capsys)[0] == 0 and len(waits) == 1
    assert own not in {row["lake_id"] for row in mappings(data).values()}


@pytest.mark.parametrize("ago,carried_out", [(2, False), (2, True), (0.5, False)])
def test_a_persons_older_object_is_told_from_a_lost_write_by_the_time_in_its_id(tmp_path, capsys, waits, ago, carried_out):
    lake, data = DatedLake(), tmp_path / "graph"
    args = up_to("enter", commands(tmp_path, data), lake, capsys)
    lake.ago = ago
    own = lake.t_create_object("Ann Alpha", mappings(data)["object_type", "person"]["lake_id"])["id"]
    lake.ago = 0
    left = lose_reply(lake, "create_object") if carried_out else fail_once(lake, "create_object", timed_out)
    assert run(args, lake, capsys)[0] == 5
    if ago == 2 and not carried_out:
        assert run(args, lake, capsys)[0] == 0 and len(waits) == 1 and len(lake.find("Ann Alpha")) == 2
        return
    message = refused(args, lake, capsys, "setup_incomplete")      # an object of the same second can be either
    assert (own in message) == (not carried_out) and (not carried_out or left[0]["id"] in message)
    lake.t_rename(left[0]["id"] if carried_out else own, "set aside")
    assert run(args, lake, capsys)[0] == 0


def test_an_object_made_after_the_time_a_lost_write_has_is_left_alone(tmp_path, capsys, waits):
    lake, data = DatedLake(), tmp_path / "graph"
    args = up_to("enter", commands(tmp_path, data), lake, capsys)
    ids = mappings(data)
    fail_once(lake, "create_object", timed_out)
    assert run(args, lake, capsys)[0] == 5
    lake.ago = -46
    own = lake.t_create_object("Ann Alpha", ids["object_type", "person"]["lake_id"])["id"]
    lake.t_add_value(own, ids["value_class", "aliases"]["lake_id"], {"text": "Annie", "formatId": "system:plaintext"})
    lake.ago, values = 0, property_values(lake.t_get_object(own), ids["value_class", "aliases"]["lake_id"])
    code, out, err = run(args, lake, capsys)
    assert code == 0 and len(waits) == 1 and own not in out + err, out
    assert values and property_values(lake.t_get_object(own), ids["value_class", "aliases"]["lake_id"]) == values
    with closing(Store.open(data, write=False)) as store:
        ref = store.one("SELECT lake_id FROM asrt_refs WHERE type_key='person'")["lake_id"]
    assert sorted(o["id"] for o in lake.find("Ann Alpha")) == sorted([own, ref]) and ref != own
    lake.t_trash(own)                                       # the graph's own is whole without it
    lake.events, before = 0, made(lake)
    assert run(args, lake, capsys)[0] == 0 and not lake.events and made(lake) == before


def test_a_lost_write_and_a_persons_object_of_the_same_minute_are_both_named_with_their_times(tmp_path, capsys, waits):
    lake, data = DatedLake(), tmp_path / "graph"
    args = up_to("enter", commands(tmp_path, data), lake, capsys)
    left = lose_reply(lake, "create_object")
    assert run(args, lake, capsys)[0] == 5
    lake.ago = -30
    own = lake.t_create_object("Ann Alpha", mappings(data)["object_type", "person"]["lake_id"])["id"]
    lake.ago = 0

    def said(seconds):
        return datetime.fromtimestamp(seconds).astimezone().isoformat(" ", "seconds")
    message = refused(args, lake, capsys, "setup_incomplete")
    assert f"was cut off at {said(json.loads(pending(data))['at'])}" in message and "One of these may be that write" in message
    for each in (left[0]["id"], own):
        assert f'the object "Ann Alpha" (ID {each}, made {said(uuid.UUID(each).time / 1000)})' in message
    lake.t_trash(left[0]["id"])
    message = refused(args, lake, capsys, "setup_incomplete")
    assert own in message and left[0]["id"] not in message and "This may be that write" in message
    lake.t_rename(own, "set aside")                         # the other way out, for what is somebody's
    assert run(args, lake, capsys)[0] == 0
    lake.t_rename(own, "Ann Alpha")
    assert run(args, lake, capsys)[0] == 0 and made(lake)["Ann Alpha"] == 2


@pytest.mark.parametrize("ago", [-3600, 3600])                # carried out an hour later; the clock set back by an hour
@pytest.mark.parametrize("step,tool,name", [
    ("marker", "create_type", guard.SEPARATE_MARKER_TYPE), ("marker", "create_object", guard.MARKER_PREFIX),
    ("schema", "create_type", "Assertion"), ("schema", "create_property", "Subject")])
def test_a_lost_write_that_would_be_read_for_the_graphs_own_stops_it_whatever_its_time(tmp_path, capsys, waits, step, tool, name, ago):
    lake, data = DatedLake(), tmp_path / "graph"
    steps = commands(tmp_path, data)
    args = up_to(step, steps, lake, capsys)
    lake.ago = ago
    left = lose_reply(lake, tool, lambda sent: sent["name"].startswith(name))
    assert run(args, lake, capsys)[0] == 5
    lake.ago = 0
    left = left[0].get("property", left[0])
    left_id = left.get("propertyId") or left["id"]
    message = refused(args, lake, capsys, "setup_incomplete")
    assert left_id in message and "name it back" not in message and "backup" not in message
    lake.t_trash(left_id)
    finish(steps, lake, capsys, undisturbed(tmp_path, capsys))


@pytest.mark.parametrize("ago", [-1, -60])
def test_the_mark_of_another_graph_is_never_called_what_a_cut_off_marking_left(tmp_path, capsys, waits, ago):
    lake, data, other = DatedLake(), tmp_path / "graph", tmp_path / "other"
    fail_once(lake, "create_type", timed_out)
    assert run(separate(data), lake, capsys)[0] == 5
    lake.ago = ago
    assert run(separate(other), lake, capsys)[0] == 0
    for _ in range(2):
        message = refused(separate(data), lake, capsys, "other_graph")
        assert "original graph store" in message and "trash" not in message
    assert run(ensure(other), lake, capsys)[0] == 0


def test_the_graphs_own_object_of_the_same_name_is_not_a_lost_write(tmp_path, capsys, waits):
    lake, data = FakeLake(), tmp_path / "graph"
    args = up_to("enter", commands(tmp_path, data), lake, capsys)
    write_claims(tmp_path, [batch(objects=[person("p1"), person("p2")])])
    create = lake.t_create_object

    def second_fails(**kwargs):
        return timed_out("create_object", kwargs) if lake.find("Ann Alpha") else create(**kwargs)
    lake.t_create_object = second_fails
    assert run(args, lake, capsys)[0] == 5
    lake.t_create_object = create
    assert run(args, lake, capsys)[0] == 0 and len(waits) == 1 and len(lake.find("Ann Alpha")) == 2


def test_a_half_made_first_mark_is_finished_only_by_the_same_command_and_only_with_its_own_type(tmp_path, capsys, waits):
    lake, data = FakeLake(), tmp_path / "graph"
    fail_once(lake, "create_object", refuse)
    assert run(separate(data), lake, capsys)[0] == 5
    kind, = lake.find(guard.SEPARATE_MARKER_TYPE)
    marker = json.loads(pending(data))["marker"]
    for other in (ensure(data), mark(data, "--with-files"), mark(data, "--new-empty-lake")):
        message = refused(other, lake, capsys, "setup_incomplete")
        assert "--with-files --separate-user-types again" in message and "nothing has to be restored" in message
    lake.t_rename(kind["id"], "renamed")
    lake.t_create_type(guard.SEPARATE_MARKER_TYPE)
    assert kind["id"] in refused(separate(data), lake, capsys, "setup_incomplete")
    lake.t_trash(lake.find(guard.SEPARATE_MARKER_TYPE)[0]["id"])
    lake.t_rename(kind["id"], guard.SEPARATE_MARKER_TYPE)
    stray = lake.t_create_object("something", kind["id"])["id"]
    refused(separate(data), lake, capsys, "marker_ambiguous")
    lake.t_trash(stray)
    result = json.loads(run(separate(data), lake, capsys)[1])
    assert (result["mark"], result["marker"], result["mode"]) == ("resumed", marker, "separate_user_types") and not pending(data)
    with closing(Store.open(data, write=False)) as store:
        assert store.meta(guard.MARK_TYPE_ID) == kind["id"]
    assert not waits and run(ensure(data), lake, capsys)[0] == 0


@pytest.mark.parametrize("stage", ["marker_type", "marker_object", "enter"])
def test_another_lake_does_not_settle_a_lost_write(tmp_path, capsys, waits, stage):
    lake, data = FakeLake(), tmp_path / "graph"
    args = up_to(stage, commands(tmp_path, data), lake, capsys)
    lose_reply(lake, STOPPED[stage])
    assert run(args, lake, capsys)[0] == 5
    left = pending(data)
    elsewhere = [a.replace(URL, "http://127.0.0.1:2/mcp") for a in args]
    message = refused(elsewhere, FakeLake(), capsys, "setup_incomplete")
    assert URL in message and "backup" not in message
    assert ("is another one" in message) == (stage != "marker_type") == ("graph.sqlite*" not in message)
    assert pending(data) == left and not waits
    assert "address" not in refused(args, lake, capsys, "setup_incomplete")


@pytest.mark.parametrize("old,new", [("127.0.0.1", "localhost"), ("127.0.0.1", "[::1]"), ("/mcp", "/w/default/mcp")])
def test_a_first_write_is_settled_under_any_name_of_the_same_address(tmp_path, capsys, waits, old, new):
    lake, data = FakeLake(), tmp_path / "graph"
    fail_once(lake, "create_type", timed_out)
    assert run(separate(data), lake, capsys)[0] == 5
    refused(separate(data, URL.replace("/mcp", "/other/mcp")), lake, capsys, "setup_incomplete")
    assert run(separate(data, URL.replace(old, new)), lake, capsys)[0] == 0 and len(waits) == 1


@pytest.mark.parametrize("carried_out", [False, True])
def test_a_first_write_before_the_apps_address_changed_has_a_way_out(tmp_path, capsys, waits, carried_out):
    lake, data = FakeLake(), tmp_path / "graph"
    owner = ["owner", "--data", str(data), "--name", "Alex Q. Example", "--alias", "Alex"]
    assert run(owner, lake, capsys)[0] == 0
    lose_reply(lake, "create_type") if carried_out else fail_once(lake, "create_type", timed_out)
    assert run(separate(data), lake, capsys)[0] == 5
    moved = separate(data, "http://127.0.0.1:2/mcp")
    if carried_out:                                         # the same library: its leftover is named before the folder is given up
        left, = lake.find(guard.SEPARATE_MARKER_TYPE)
        assert left["id"] in refused(moved, lake, capsys, "setup_incomplete")
        lake.t_trash(left["id"])
    message = refused(moved, lake, capsys, "setup_incomplete")
    assert URL in message and "graph.sqlite* files away" in message and "run owner" in message and not waits
    for file in data.glob("graph.sqlite*"):
        file.rename(tmp_path / file.name)
    assert run(owner, lake, capsys)[0] == 0
    assert json.loads(run(moved, lake, capsys)[1])["mark"] == "new"
    assert run(ensure(data, url="http://127.0.0.1:2/mcp"), lake, capsys)[0] == 0


@pytest.mark.parametrize("change", ["trash", "rename"])
@pytest.mark.parametrize("stage", ["half_made", "marker_object", "enter"])
def test_a_mark_in_the_trash_or_renamed_is_named_and_put_back_the_same_command_goes_on(tmp_path, capsys, waits, stage, change):
    lake, data = FakeLake(), tmp_path / "graph"
    steps = commands(tmp_path, data)
    args = up_to("marker" if stage == "half_made" else stage, steps, lake, capsys)
    fail_once(lake, "create_object", refuse if stage == "half_made" else timed_out)
    assert run(args, lake, capsys)[0] == 5
    mark, = [o for o in lake.objs.values() if o["name"].startswith(guard.MARKER_PREFIX if stage == "enter" else guard.SEPARATE_MARKER_TYPE)]
    name = mark["name"]
    lake.t_trash(mark["id"]) if change == "trash" else lake.t_rename(mark["id"], "my note")
    message = refused(args, lake, capsys, "setup_incomplete")
    assert f'"{name}" (ID {mark["id"]})' in message and "same command again" in message
    assert ("MCP tool restore" in message) == (change == "trash") and ("my note" in message) == (change == "rename")
    assert "address" not in message and "backup" not in message and not waits
    lake.t_restore(mark["id"]) if change == "trash" else lake.t_rename(mark["id"], name)
    finish(steps, lake, capsys, undisturbed(tmp_path, capsys))


def test_an_intent_of_the_older_form_stops_as_before(tmp_path, capsys, waits):
    lake, data = FakeLake(), tmp_path / "graph"
    assert run(separate(data), lake, capsys)[0] == 0
    with closing(Store.open(data)) as store:
        store.set_meta(guard.PENDING, store.marker)
    for args in (separate(data), mark(data, "--with-files"), ensure(data)):
        assert "restore" in refused(args, lake, capsys, "setup_incomplete")
    assert not waits


def test_only_the_holder_of_the_store_settles(tmp_path, capsys, waits):
    lake, data = FakeLake(), tmp_path / "graph"
    args = up_to("enter", commands(tmp_path, data), lake, capsys)
    fail_once(lake, "create_object", timed_out)
    assert run(args, lake, capsys)[0] == 5
    left = pending(data)
    check = ["lake", "check", "--url", URL, "--data", str(data), "--test-lake"]
    assert "wait for it to end" in refused(check, lake, capsys, "setup_incomplete")
    with closing(Store.open(data)):                    # a command that is writing now
        assert run(args, lake, capsys)[0] == 3
    assert pending(data) == left and not waits
    assert run(args, lake, capsys)[0] == 0 and run(check, lake, capsys)[0] == 0


@pytest.mark.parametrize("given,kept", [("Ann Alpha\u00a0", "Ann Alpha"), ("Ann\0Alpha", "Ann"), ("\ufeffAnn \0 Alpha", "Ann ")])
def test_a_name_the_lake_keeps_in_another_form_is_still_the_lost_write(tmp_path, capsys, waits, given, kept):
    lake, data = FakeLake(), tmp_path / "graph"
    args = up_to("enter", commands(tmp_path, data), lake, capsys)
    write_claims(tmp_path, [batch(objects=[person(name=given)])])
    create = lake.t_create_object
    fail_once(lake, "create_object", lambda tool, sent: create(kept, sent["typeId"]) and timed_out(tool, sent))
    assert json.loads(run(args, lake, capsys)[1])["reason"] == "deadline"
    assert f'"{kept}"' in refused(args, lake, capsys, "setup_incomplete")


def test_half_a_surrogate_pair_is_compared_as_the_lake_keeps_it():
    lake = FakeLake()
    kept = lake.t_create_object("Ann \ufffd")
    assert guard._named(LakeClient(URL, "r", transport=lake), "create_object", "Ann \ud83d", "system:thing") == [(kept["id"], "Ann \ufffd")]


def test_an_ordinary_graph_keeps_no_intent_and_still_recovers_by_name(tmp_path, capsys, waits):
    lake, data = FakeLake(), tmp_path / "graph"
    steps = {**commands(tmp_path, data), "marker": mark(data, "--with-files")}
    args = up_to("schema", steps, lake, capsys)
    create = lake.t_create_property
    fail_once(lake, "create_property", lambda tool, sent: create(**sent) and timed_out(tool, sent))
    assert run(args, lake, capsys)[0] == 5 and pending(data) is None
    made_once = lake.event_log[-1][1]["name"]
    assert run(args, lake, capsys)[0] == 0 and len(lake.find(made_once)) == 1 and not waits

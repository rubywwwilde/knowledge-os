"""The test-Lake guard and the marking of a Lake (SPEC-070, "The Lake client and the test-Lake guard")."""

from __future__ import annotations

import json
import os
import re
import signal
import time
import urllib.parse
import uuid
from contextlib import contextmanager
from datetime import datetime

from kos_graph import lake, log
from kos_graph.errors import LakeAddressRefused, LakeError, LakeRefused, TestLakeRefused
from kos_graph.lake import LakeClient, LakeWriter, check_url, make_writer
from kos_graph.store import Store, now_iso

MARKER_TYPE = "kos-graph test lake"
SEPARATE_MARKER_TYPE = "kos-graph separate test lake"
MARKER_TYPES = (MARKER_TYPE, SEPARATE_MARKER_TYPE)
MARKER_PREFIX = "test-lake:"
THING = "system:thing"
SEPARATE = "separate_user_types"
PENDING = "separate_setup_pending"
MARK_TYPE_ID = "separate_marker_type_id"
MARK_OBJECT_ID = "separate_marker_object_id"
STOP_HOLD = 5.0         # seconds a stop waits for a create in flight; the app kills a run 10 s after its SIGTERM, at the soonest (apps/server/src/GraphRun.ts)
CLOCK_SLACK = 1.0       # seconds the clock may have gone back between an intent and its create
_clock, _sleep = time.time, time.sleep       # replaced in tests


# What the person is told, by reason. The marking command adds it to its output line; the other refusals of the guard have none.
WORDS = {
    "lake_not_empty": "There are files or objects in this Lake already. Run the same command with --with-files; nothing has to be deleted.",
    "other_workspace": "The address and the folder belong to different workspaces. Take both from the same one.",
    "other_folder": "The server at this address uses another graph folder, or cannot read this one. Check the port. The folder is GRAPH_DATA_DIR of the app's plist, or <DATA_DIR>/graph when it is not set; once setup has run, roots in <state folder>/generation.json; for another workspace workspaces/<id>/graph.",
    "store_written": "The graph in this folder does not find its mark at this address. Check the address and the folder first: the folder is GRAPH_DATA_DIR of the app's plist, or <DATA_DIR>/graph when it is not set; once setup has run, roots in <state folder>/generation.json; for another workspace workspaces/<id>/graph. "
                     "If both are right, the mark was renamed or is in the trash: give the type and its object back the names in "
                     "mark_type and mark_object of this line (in the web app, click the name on its page; an agent uses the MCP tool rename with id and name); what is in the trash an agent restores with the MCP tool restore (id), the web app has no control for it, "
                     "or make it again under the same name, not both. Leave the folder's files where they are. If the data was reset by "
                     "hand, the reset in docs/deployment.md says what to do.",
    "store_unwritten": "This folder was tied to another address, or its mark was renamed or is in the trash; no graph has run from it. "
                       "Check the address and the folder: the folder is GRAPH_DATA_DIR of the app's plist, or <DATA_DIR>/graph when it is not set; once setup has run, roots in <state folder>/generation.json; for another workspace workspaces/<id>/graph. If the mark was renamed or trashed, give the type and its object "
                       "back the names in mark_type and mark_object of this line (in the web app, click the name on its page; an agent uses the MCP tool rename with id and name); what is in the trash an agent restores with the MCP tool "
                       "restore (id), the web app has no control for it, or make it again under the same name, not both. If it was never at this address, move the "
                       "folder's graph.sqlite* files away and run the four commands again: they hold no graph yet. If the data was reset "
                       "by hand, the reset in docs/deployment.md says what to do.",
    "store_separate": "The separate graph in this folder cannot confirm its mark here. Check the address and active graph folder. "
                      "If both are right, restore the Lake and graph store together from the last verified backup.",
    "other_graph": "A graph mark already exists here. Check the active graph folder (roots in generation.json after setup). "
                   "Use the original graph store or restore the Lake and graph together from the last verified backup.",
    "own_types": "There are {own_types} types here that are not the app's own. If a graph has worked here before, recover its folder and "
                 "mark (possibly renamed or in the trash). Only if this is the first graph here, check the active folder and take a "
                 "verified backup. Then repeat --with-files with --separate-user-types to keep your types and links separate. "
                 "You may see two types with the same name.",
    "separation_not_enabled": "This graph already uses ordinary setup. It cannot be converted in place. "
                              "Keep its existing store and repeat --with-files without --separate-user-types.",
    "assertion_conflict": "The history view needs the name Assertion for the graph alone. Keep your existing type and use another "
                          "workspace for the graph. If a graph ran here before, recover its original store and mark.",
    "setup_incomplete": "The graph cannot confirm ownership of an earlier write. Stop setup and restore the Lake and graph store "
                        "together from the last verified backup before retrying.",
    "marking_unfinished": "The first marking stopped after its first step. Nothing is lost and nothing has to be restored: run lake mark-test "
                          "with --with-files --separate-user-types again, with the same address and folder. It finishes the mark.",
    "write_unsettled": "An earlier graph write is not confirmed yet. If a graph command is running, wait for it to end. If none is, run the "
                       "graph command you need: it looks in the Lake first and goes on when the write did not happen.",
    "write_found": "An earlier graph write was cut off at {at}, and the Lake now has {found}. {which} may be that write. If neither you, an agent "
                   "nor anyone else made it, move it to the trash (an agent uses the MCP tool trash with its ID, and restore brings it back) "
                   "and run the same command again: the graph makes its own. If it is somebody's, or you have only the web app, which has no "
                   "trash, click its name, give it another and run the command again{back}.",
    "mark_found": "The first marking was cut off at {at}, and the Lake now has {found}: a graph's mark, but nothing proves that this folder's "
                  "graph made it. Unless another graph folder is being set up here now, move it to the trash (an agent uses the MCP tool trash "
                  "with its ID, and restore brings it back; the web app has no control for it) and run the same command again: it makes a new one.",
    "write_elsewhere": "An earlier graph write went to {address} and is not confirmed. The Lake at this address is another one. Check the address "
                       "and the active graph folder, and repeat with the right ones.",
    "first_write_elsewhere": "The first write of this graph went to {address} and is not confirmed, and nothing shows that this address is the "
                             "same library. If it is another library, repeat with the right address. If the app's address has changed, move the "
                             "folder's graph.sqlite* files away and run the setup commands again. They hold no graph yet, only what you gave "
                             "run owner and any types you added to the inbox by hand: give those again.",
    "mark_trashed": "An earlier graph write is not confirmed yet, and the graph's mark is in the trash: the {kind} \"{name}\" (ID {id}). Put it back "
                    "(an agent uses the MCP tool restore with this ID; the web app has no control for it) and run the same command again.",
    "mark_renamed": "An earlier graph write is not confirmed yet, and the graph's mark has another name: the {kind} \"{name}\" (ID {id}) is now "
                    "\"{now}\". Give it its name back (in the web app, click the name on its page; an agent uses the MCP tool rename with "
                    "this ID) and run the same command again.",
    "marker_ambiguous": "The graph's mark is there more than once. Nothing was changed; send this line to whoever installed the app.",
}


def _refuse(reason: str, store: Store | None = None, *, words: str | None = None, said: dict | None = None, **fields):
    """Log and raise. `fields` (the number of own types) go to the log and into the words; a reason with words gives `message`, those of
    `words` when the reason has more than one case. `said` goes into the words alone: a name or an address is not for the log."""
    log.event(9, "guard", "TEST_LAKE_REFUSED", reason=reason, **fields)
    key = words or reason
    extra = {}
    if reason == "store_already_bound" and store is not None:
        key = "store_written" if store.one("SELECT 1 FROM asrt_registry_ids LIMIT 1") else "store_unwritten"
        if store.meta(SEPARATE):
            key = "store_separate"
        extra = {"mark_type": SEPARATE_MARKER_TYPE if store.meta(SEPARATE) else MARKER_TYPE,
                 "mark_object": MARKER_PREFIX + (store.marker or "")}
    if key in WORDS:
        raise TestLakeRefused(reason, message=WORDS[key].format(**fields, **(said or {})), **extra)
    raise TestLakeRefused(reason)


def binding_mode(store: Store) -> dict:
    """A lost reply can mean that the Lake already committed. Neither marking path may guess which ID it made."""
    separate = store.meta(SEPARATE)
    ids = store.meta(MARK_TYPE_ID), store.meta(MARK_OBJECT_ID)
    intent = _intent(store)
    if intent:
        _refuse("setup_incomplete", words="write_unsettled" if "tool" in intent else "marking_unfinished")
    if separate is None and any(ids):
        _refuse("setup_incomplete")
    if separate is not None and (not separate or separate != store.marker or not all(ids)):
        _refuse("setup_incomplete")
    return {"mode": SEPARATE} if separate else {}


# ---- the creates of a separate graph
#
# A separate graph never takes a thing for its own by its name, so a create whose reply is lost cannot be recovered afterwards. Before each
# create the store keeps an intent: the tool, the name, the type or parent it goes under, the marker, the address and the time. The returned
# ID and the end of the intent are one transaction. An intent that is left is settled by the next command that holds the store.

def _intent(store: Store) -> dict | None:
    """What an earlier command left: a create whose end is not known, or, without a `tool`, the marker of a first marking that has its type and
    not its object. The older form was the marker alone: it does not say what to look for, so it stops the graph as it always did."""
    left = store.meta(PENDING)
    if not left:
        return None
    try:
        intent = json.loads(left)
    except ValueError:
        intent = None
    if not isinstance(intent, dict) or "marker" not in intent:
        _refuse("setup_incomplete")
    return intent


def _end_intent(store: Store, intent: dict) -> None:
    """No write is in doubt any more. A first marking between its type and its object keeps its marker for the command that finishes it."""
    if store.meta(MARK_TYPE_ID) and not store.marker:
        store.set_meta(PENDING, json.dumps({"marker": intent["marker"], "url": intent["url"]}))
    else:
        store.conn.execute("DELETE FROM meta WHERE key=?", (PENDING,))


@contextmanager
def _stop_held():
    """Hold a stop (SIGTERM, Ctrl-C, a closed terminal) until the body ends, then give it to the handler that was there.

    The app carries a create out within milliseconds even when its caller is gone, so a command that ends in between leaves a thing whose ID
    nobody has. A create that hangs holds the stop for STOP_HOLD seconds only: then the stop ends the command and the intent stays for
    `settle`. A signal the process ignores (SIGHUP under nohup) stays ignored. Off the main thread there are no handlers to set, and nothing is
    held."""
    before, held = {}, []

    def hold(number, frame):
        held.append(number)
        if not signal.getitimer(signal.ITIMER_REAL)[0]:       # not "the first one held": a second stop can come in between these lines
            signal.setitimer(signal.ITIMER_REAL, STOP_HOLD)

    def release(*_):
        while before:
            number, handler = before.popitem()
            if number == signal.SIGALRM:
                signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(number, handler)
        first, held[:] = held[:1], []
        for number in first:
            signal.raise_signal(number)
    try:
        before[signal.SIGALRM] = signal.signal(signal.SIGALRM, release)
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            if signal.getsignal(number) != signal.SIG_IGN:
                before[number] = signal.signal(number, hold)
    except ValueError:
        pass
    try:
        yield
    finally:
        release()


@contextmanager
def creation(store: Store, writer: LakeWriter, tool: str, *args, marker: str | None = None, **meta):
    """The one way the module creates in the Lake: `with creation(...) as made:`, and the body records the returned ID.

    `args` and `meta` are those of the writer's method `tool`. `marker` is given by the first separate marking, whose store has no binding
    yet."""
    if marker is None and not binding_mode(store):
        yield getattr(writer, tool)(*args, **meta)
        return
    under, name = args[:2] if tool == "create_property" else args[1::-1]
    with _stop_held():
        intent = {"tool": tool, "name": name, "under": under, "marker": marker or store.marker, "url": writer.client.url, "at": _clock()}
        store.set_meta(PENDING, json.dumps(intent))
        try:
            made = getattr(writer, tool)(*args, **meta)
        except LakeError as error:
            if lake.changed_nothing(error):
                _end_intent(store, intent)
                log.event(8, "guard", "WRITE_INTENT_ENDED", tool=tool, outcome="not_written", reason=error.reason)
            raise
        with store.tx():
            yield made
            _end_intent(store, intent)


def _kept(name: str) -> str:
    """A name as the Lake keeps it: ended at the first NUL, half of a surrogate pair as U+FFFD, and trimmed by JavaScript's rule, which counts
    U+FEFF as a space."""
    return re.sub(r"^[\s\ufeff]+|[\s\ufeff]+$", "", re.sub("[\ud800-\udfff]", "\ufffd", name.split("\0")[0]))


def _named(client: LakeClient, tool: str, name: str, under: str) -> list[tuple[str, str]]:
    """The ID and the name of what the Lake lists under this name where `tool` creates; a type under any parent."""
    if tool == "create_type":
        found = [(t["id"], t["name"]) for t in client.list_types()]
    elif tool == "create_object":
        found = [(o["id"], o["name"]) for o in client.list_objects(under)]
    else:
        # A create puts its property on `under` itself, so one that comes from the type above it is something else.
        above = client.get_object(under)["object"].get("supertypeId")
        inherited = {p["propertyId"] for p in client.get_properties(above)} if above else set()
        found = [(p["propertyId"], p["name"]) for p in client.get_properties(under) if p["propertyId"] not in inherited]
    return [(found_id, given) for found_id, given in found if _kept(given) == _kept(name)]


def _recorded(store: Store, lake_id: str) -> bool:
    return lake_id in (store.meta(MARK_TYPE_ID), store.meta(MARK_OBJECT_ID)) or store.one("""
        SELECT 1 FROM asrt_registry_ids WHERE ? IN (lake_id, partner_id) UNION ALL SELECT 1 FROM asrt_refs WHERE lake_id=?
        UNION ALL SELECT 1 FROM asrt_assertions WHERE lake_id=? LIMIT 1""", (lake_id,) * 3) is not None


def _made_at(lake_id: str) -> float | None:
    """When the app made this, in seconds. It gives every new thing a UUIDv7, which begins with the millisecond of its making, by the clock this
    command also reads: the two run on one machine. Any other ID does not say."""
    try:
        made = uuid.UUID(lake_id)
    except ValueError:
        return None
    return made.time / 1000 if made.version == 7 else None


def _said_time(at: float) -> str:
    """For the person: local time with its difference from UTC."""
    return datetime.fromtimestamp(at).astimezone().isoformat(" ", "seconds")


def _found_by_name(store: Store, intent: dict) -> bool:
    """Whether a second thing of this name would be read in the place of the graph's own: a mark, and the type Assertion and its fields, which
    the app's history view finds by name (packages/lake/src/queries/assertions.ts, apps/web/src/graphView/model.ts)."""
    if not store.marker or (intent["tool"], intent["name"]) == ("create_type", "Assertion"):
        return True
    assertion = store.registry_ids(store.marker).get(("object_type", "assertion"))
    return intent["tool"] == "create_property" and assertion is not None and intent["under"] == assertion["lake_id"]


def _look(client: LakeClient, store: Store, intent: dict) -> None:
    """Refuse when the Lake has, where the intent would have created, a thing of its name that may be the lost write: not recorded as the
    graph's own, and made neither before the intent nor after the time the write is given (at any time, when it would be read by its name)."""
    kind, by_name = intent["tool"].removeprefix("create_"), _found_by_name(store, intent)
    first, last = intent["at"] - CLOCK_SLACK, intent["at"] + lake.DEADLINE + lake.LATE_WRITE
    found = [(i, name, _made_at(i)) for i, name in _named(client, intent["tool"], intent["name"], intent["under"])
             if not i.startswith("system:") and not _recorded(store, i)]
    found = [each for each in found if by_name or each[2] is None or first <= each[2] <= last]
    if not found:
        return
    if not store.marker and kind == "type" and any(_live(client.list_objects(i)) for i, *_ in found):
        _refuse("other_graph")            # a marking makes the object only after the type's ID is recorded: what it lost is empty

    def said(lake_id: str, name: str, at: float | None) -> str:
        made = f", made {_said_time(at)}" if at else ""
        return f'the {kind} "{name}" (ID {lake_id}{made})' + (f" on the type {intent['under']}" if kind == "property" else "")
    _refuse("setup_incomplete", words="write_found" if store.marker else "mark_found", lake_id=found[0][0], said={
        "at": _said_time(intent["at"]), "found": " and ".join(said(*each) for each in found),
        "which": "This" if len(found) == 1 else "One of these",
        "back": ". It has to keep the new name: the history view finds the graph's own by this one" if by_name else ", and then name it back"})


def _place(url: str) -> tuple:
    """The port and the path. The host is left out: `check_url` lets only names of this machine through. `/w/default/` is the plain path."""
    parts = urllib.parse.urlsplit(url)
    return parts.port or 80, re.sub("^/w/default(?=/)", "", parts.path)


def _confirm_lake(client: LakeClient, store: Store, intent: dict) -> None:
    """Refuse unless this address shows the Lake the intent was for, by the mark's recorded ID. In another Lake the write is missing too, and
    that proves nothing."""
    if store.marker:
        mark = {"kind": "object", "name": MARKER_PREFIX + store.marker, "id": store.meta(MARK_OBJECT_ID)}
    else:
        mark = {"kind": "type", "name": SEPARATE_MARKER_TYPE, "id": store.meta(MARK_TYPE_ID)}
    if not mark["id"]:                    # the first write of all: the Lake has nothing of this store yet, and the store nothing of a graph
        if _place(client.url) == _place(intent["url"]):
            return
        _look(client, store, intent)      # the same library under a changed address shows what the write left
        _refuse("setup_incomplete", words="first_write_elsewhere", said={"address": intent["url"]})
    try:
        found = client.get_object(mark["id"])["object"]
    except LakeRefused:
        found = None
    if found is None:
        _refuse("setup_incomplete", words="write_elsewhere", said={"address": intent["url"]})
    if found.get("trashed"):
        _refuse("setup_incomplete", words="mark_trashed", said=mark)
    if found["name"] != mark["name"]:
        _refuse("setup_incomplete", words="mark_renamed", said={**mark, "now": found["name"]})


def settle(client: LakeClient, store: Store) -> None:
    """Ask the Lake about the create an earlier command left in doubt, before `binding_mode` refuses because of it.

    It did not happen when nothing in its place has its name but what the store has recorded as the graph's own and what was made at another
    time (`_look`). Then the intent ends and the command goes on. Anything else there may be the lost write or somebody's thing: the command
    stops, names it to the person, and takes neither for its own. A request that was cut off can still be carried out late, so "nothing there"
    counts only once the client's deadline and an allowance for the server (`lake.LATE_WRITE`) have passed since the call, by the wall clock;
    the rest of that time is waited out, once.

    Not seen: a lost write that a person has since renamed, moved or put in the trash (the Lake lists what is live, by its present name); one
    made after the clock was set back by more than CLOCK_SLACK since the intent; and one carried out after that time, as when the machine
    slept in between. The graph then makes its own beside it and goes by the ID it records, so it never takes the other for its own or reads
    it: that one stays, empty, under the same name. Where the name alone would put it in the place of the graph's own (`_found_by_name`), its
    time does not matter: it is missed only when it is carried out once the command has gone on.

    Only the holder of the store's lock settles. For a reader the intent may belong to a command that is writing now."""
    intent = _intent(store)
    if not intent or "tool" not in intent or store._lock_fd is None:
        return
    _confirm_lake(client, store, intent)
    limit = lake.DEADLINE + lake.LATE_WRITE
    rest = min(limit, intent["at"] + limit - _clock())
    _look(client, store, intent)
    if rest > 0:
        log.event(8, "guard", "WRITE_INTENT_WAIT", tool=intent["tool"], seconds=rest)
        _sleep(rest)
        _look(client, store, intent)
    _end_intent(store, intent)
    log.event(8, "guard", "WRITE_INTENT_ENDED", tool=intent["tool"], outcome="not_written", reason="not_in_lake")


def _matches(store, mark, obj) -> bool:
    if obj["name"] != MARKER_PREFIX + store.marker:
        return False
    if not store.meta(SEPARATE):
        return mark["name"] == MARKER_TYPE
    return (mark["name"] == SEPARATE_MARKER_TYPE and mark["id"] == store.meta(MARK_TYPE_ID)
            and mark.get("supertypeId") == THING and obj["id"] == store.meta(MARK_OBJECT_ID)
            and obj.get("typeIds") == [mark["id"]])


def _marks(store: Store, types: list[dict]) -> list[dict]:
    # In a bound ordinary library the new reserved label may already belong to a user.
    names = (MARKER_TYPE,) if store.marker and not store.meta(SEPARATE) else MARKER_TYPES
    return [t for t in types if t["name"] in names and not t.get("trashed")]


def _check_address(client: LakeClient) -> None:
    try:
        check_url(client.url)
    except LakeAddressRefused:
        _refuse("not_loopback")


def open_test_lake(client: LakeClient, store: Store, test_lake: bool = False) -> LakeWriter:
    """Pass only for a Lake this store marked: else raise TestLakeRefused with nothing written."""
    if not test_lake:
        _refuse("flag_missing")
    _check_address(client)
    settle(client, store)
    mode = binding_mode(store)
    marker = store.marker
    if not marker:
        _refuse("store_not_bound")
    types = _marks(store, client.list_types())
    if not types:
        _refuse("no_marker")
    if len(types) > 1:
        _refuse("marker_ambiguous")
    objects = [o for o in client.list_objects(types[0]["id"]) if not o.get("trashed")]
    if len(objects) > 1:
        _refuse("marker_ambiguous")
    if not objects or not _matches(store, types[0], objects[0]):
        _refuse("marker_mismatch")
    log.event(9, "guard", "TEST_LAKE_CONFIRMED", marker=marker, **mode)
    return make_writer(client)


def connect_test_lake(url: str, run_id: str, store: Store, test_lake: bool, transport=None):
    """The command's entry to the guard: the flag, then the address (no connection yet), then the Lake."""
    if not test_lake:
        _refuse("flag_missing")
    try:
        client = LakeClient(url, run_id, transport=transport)
    except LakeAddressRefused:
        _refuse("not_loopback")
    try:
        return client, open_test_lake(client, store, test_lake=True)
    except TestLakeRefused as e:
        e.client = client  # the run's output line still counts the calls it made
        raise


def _make_mark(client: LakeClient, store: Store) -> str:
    marker = str(uuid.uuid7())
    writer = make_writer(client)
    made = writer.create_type(MARKER_TYPE, THING, kind="marker")
    writer.create_object(MARKER_PREFIX + marker, made["id"], kind="marker")
    _bind(store, marker, "new")
    return marker


def _make_separate_mark(client: LakeClient, store: Store, unfinished: str | None) -> tuple[str, str]:
    """The mark of a separate graph. `unfinished` is the marker of a marking that has its type, by its recorded ID, and not its object."""
    marker, how = unfinished or str(uuid.uuid7()), "resumed" if unfinished else "new"
    writer = make_writer(client)
    if not unfinished:
        # A replacement store must not mistake even the first write for an ordinary resumable mark.
        with creation(store, writer, "create_type", SEPARATE_MARKER_TYPE, THING, marker=marker, kind="marker") as made:
            store.set_meta(MARK_TYPE_ID, made["id"])
    with creation(store, writer, "create_object", MARKER_PREFIX + marker, store.meta(MARK_TYPE_ID), marker=marker, kind="marker") as made:
        _put_binding(store, marker)
        store.set_meta(SEPARATE, marker)
        store.set_meta(MARK_OBJECT_ID, made["id"])
    log.event(9, "guard", "TEST_LAKE_MARKED", marker=marker, how=how, **binding_mode(store))
    return marker, how


def _put_binding(store: Store, marker: str) -> None:
    store.set_meta("test_lake_marker", marker)
    store.set_meta("test_lake_marked_at", now_iso())


def _bind(store: Store, marker: str, how: str) -> None:
    with store.tx():
        _put_binding(store, marker)
    log.event(9, "guard", "TEST_LAKE_MARKED", marker=marker, how=how, **binding_mode(store))


def mark_test_lake(client: LakeClient, store: Store) -> str:
    """Mark a new, empty Lake: a type and one object named after a new marker, recorded in the store."""
    _check_address(client)
    settle(client, store)
    binding_mode(store)
    if store.marker:
        _refuse("store_already_bound", store)
    if client.list_objects(THING) or any(not t["id"].startswith("system:") for t in client.list_types()):
        _refuse("lake_not_empty")
    return _make_mark(client, store)


def _workspace_of_address(url: str) -> str | None:
    """The workspace an address names (`/w/<id>/`); the default workspace's other address, `/w/default/`, names none."""
    parts = urllib.parse.urlsplit(url).path.split("/")
    return parts[2] if len(parts) > 3 and parts[1] == "w" and parts[2] not in ("", "default") else None


def check_workspace(url: str, folder: str | os.PathLike) -> None:
    """Refuse an address and a graph folder of different workspaces, before the store is made or the Lake is asked."""
    wanted = _workspace_of_address(url)
    # As typed and with symbolic links resolved: a right address passes if either fits, an address without a workspace is refused if either lies in one.
    forms = [os.path.abspath(folder).split(os.sep), os.path.realpath(folder).split(os.sep)]
    inside = [n for n in forms if len(n) >= 4 and n[-1] == "graph" and n[-3] == "workspaces"]
    if wanted is not None:
        if not any(n[-2] == wanted for n in inside):
            _refuse("other_workspace")
    elif any(os.path.isfile(os.sep.join(n[:-3] + ["workspaces.json"])) for n in inside):
        _refuse("other_workspace")


def _graph_not_set_up(client: LakeClient) -> bool:
    """True when the server says its own graph folder has no store. Any other answer, or none, decides nothing."""
    try:
        client.inbox_list()
    except LakeRefused as e:
        try:
            return json.loads(e.message).get("reason") == "graph_not_set_up"
        except (ValueError, AttributeError):
            return False
    except Exception:
        return False
    return False


def _live(items: list[dict]) -> list[dict]:
    return [i for i in items if not i.get("trashed")]


def mark_with_files(client: LakeClient, store: Store, *, separate_user_types=False) -> tuple[str, str]:
    """Mark a Lake in use (`--with-files`): the first case that fits decides. Returns the marker and how it was settled:
    `new`, `resumed`, `adopted` or `already`. Files, folders, texts, objects of `#thing` and properties are not looked at."""
    _check_address(client)
    if _graph_not_set_up(client):
        _refuse("other_folder")
    settle(client, store)
    left = _intent(store)
    # Only the command that began a separate marking finishes one that has its type and not its object.
    unfinished = left["marker"] if separate_user_types and left and "tool" not in left else None
    if unfinished:
        _confirm_lake(client, store, left)
    mode = {} if unfinished else binding_mode(store)
    types = _live(client.list_types())
    marks = _marks(store, types)
    if store.marker:
        objects = _live(client.list_objects(marks[0]["id"])) if len(marks) == 1 else []
        if len(objects) == 1 and _matches(store, marks[0], objects[0]):
            if separate_user_types and not mode:
                _refuse("separation_not_enabled")
            log.event(9, "guard", "TEST_LAKE_MARKED", marker=store.marker, how="already", **mode)
            return store.marker, "already"
        _refuse("store_already_bound", store)
    own = [t for t in types if not t["id"].startswith("system:")]
    if len(marks) > 1:
        _refuse("marker_ambiguous")
    if unfinished:
        if marks[0].get("supertypeId") != THING:
            _refuse("setup_incomplete")
        if _live(client.list_objects(marks[0]["id"])):
            _refuse("marker_ambiguous")
    elif marks and (separate_user_types or marks[0]["name"] == SEPARATE_MARKER_TYPE):
        _refuse("other_graph")
    if separate_user_types:
        # prepare and owner can precede first setup. Neither creates a Lake mapping or an extraction run.
        if store.meta("test_lake_marked_at") or store.one("""
            SELECT 1 FROM asrt_registry_ids UNION ALL SELECT 1 FROM asrt_refs
            UNION ALL SELECT 1 FROM asrt_assertions UNION ALL SELECT 1 FROM asrt_batches
            UNION ALL SELECT 1 FROM idx_objects WHERE owner=0 OR lake_id IS NOT NULL
            UNION ALL SELECT 1 FROM idx_contents UNION ALL SELECT 1 FROM run_runs LIMIT 1"""):
            _refuse("setup_incomplete")
        if any(t["name"] == "Assertion" for t in own):
            _refuse("assertion_conflict")
        return _make_separate_mark(client, store, unfinished)
    if not own:
        return _make_mark(client, store), "new"
    if not marks:
        _refuse("own_types", own_types=len(own))
    objects = _live(client.list_objects(marks[0]["id"]))
    found = None
    if len(objects) == 1:
        name = objects[0]["name"]
        try:
            found = str(uuid.UUID(name[len(MARKER_PREFIX):])) if name.startswith(MARKER_PREFIX) else None
        except ValueError:
            pass
        if found is None or found != name[len(MARKER_PREFIX):]:
            _refuse("marker_ambiguous")
    elif len(objects) > 1:
        _refuse("marker_ambiguous")
    if len(own) > 1:
        _refuse("other_graph")
    if found is None:
        marker = str(uuid.uuid7())
        make_writer(client).create_object(MARKER_PREFIX + marker, marks[0]["id"], kind="marker")
        _bind(store, marker, "resumed")
        return marker, "resumed"
    _bind(store, found, "adopted")
    return found, "adopted"

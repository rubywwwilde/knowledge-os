"""The test-Lake guard and the marking of a Lake (SPEC-070, "The Lake client and the test-Lake guard")."""

from __future__ import annotations

import json
import os
import urllib.parse
import uuid

from kos_graph import log
from kos_graph.errors import LakeAddressRefused, LakeRefused, TestLakeRefused
from kos_graph.lake import LakeClient, LakeWriter, check_url, make_writer
from kos_graph.store import Store, now_iso

MARKER_TYPE = "kos-graph test lake"
MARKER_PREFIX = "test-lake:"
THING = "system:thing"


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
    "other_graph": "The graph's mark is here together with other types: another graph has written here, or types were made by hand after a "
                   "set-up that stopped. If the other graph's folder still exists, use that folder (after store restore or store new-store "
                   "it is roots in generation.json of the state folder, not the one in the plist): nothing needs setting up. If it is "
                   "lost, restore the last copy, or make a new workspace, set up its graph and add the folders there; the files are "
                   "converted and described again, at the models' price.",
    "own_types": "There are {own_types} types here that are not the app's own. If a graph has worked here before, check its folder and "
                 "its mark first (the mark may be renamed or in the trash). Otherwise they were made by hand, and the graph would take "
                 "one of the same name as its own. Nothing was changed. Make a new workspace, set up its graph and add the folders there; "
                 "the files are converted and described again, at the models' price, and this one stays as it is.",
    "marker_ambiguous": "The graph's mark is there more than once. Nothing was changed; send this line to whoever installed the app.",
}


def _refuse(reason: str, store: Store | None = None, **fields):
    """Log and raise. `fields` (the number of own types) go to the log and into the words; a reason with words gives `message`."""
    log.event(9, "guard", "TEST_LAKE_REFUSED", reason=reason, **fields)
    key = reason
    extra = {}
    if reason == "store_already_bound" and store is not None:
        key = "store_written" if store.one("SELECT 1 FROM asrt_registry_ids LIMIT 1") else "store_unwritten"
        extra = {"mark_type": MARKER_TYPE, "mark_object": MARKER_PREFIX + (store.marker or "")}
    if key in WORDS:
        raise TestLakeRefused(reason, message=WORDS[key].format(**fields), **extra)
    raise TestLakeRefused(reason)


def open_test_lake(client: LakeClient, store: Store, test_lake: bool = False) -> LakeWriter:
    """Pass only for a Lake this store marked: else raise TestLakeRefused with nothing written."""
    if not test_lake:
        _refuse("flag_missing")
    try:
        check_url(client.url)
    except LakeAddressRefused:
        _refuse("not_loopback")
    marker = store.marker
    if not marker:
        _refuse("store_not_bound")
    types = [t for t in client.list_types() if t["name"] == MARKER_TYPE and not t.get("trashed")]
    if not types:
        _refuse("no_marker")
    if len(types) > 1:
        _refuse("marker_ambiguous")
    objects = [o for o in client.list_objects(types[0]["id"]) if not o.get("trashed")]
    if len(objects) > 1:
        _refuse("marker_ambiguous")
    if not objects or objects[0]["name"] != MARKER_PREFIX + marker:
        _refuse("marker_mismatch")
    log.event(9, "guard", "TEST_LAKE_CONFIRMED", marker=marker)
    return make_writer(client)


def connect_test_lake(url: str, run_id: str, store: Store, test_lake: bool, transport=None):
    """The command's entry to the guard: the flag, then the address (no connection yet), then the Lake."""
    if not test_lake:
        _refuse("flag_missing")
    try:
        client = LakeClient(url, run_id, transport=transport)
    except LakeAddressRefused:
        _refuse("not_loopback")
    if not store.marker:
        _refuse("store_not_bound")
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


def _bind(store: Store, marker: str, how: str) -> None:
    store.set_meta("test_lake_marker", marker)
    store.set_meta("test_lake_marked_at", now_iso())
    log.event(9, "guard", "TEST_LAKE_MARKED", marker=marker, how=how)


def mark_test_lake(client: LakeClient, store: Store) -> str:
    """Mark a new, empty Lake: a type and one object named after a new marker, recorded in the store."""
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


def mark_with_files(client: LakeClient, store: Store) -> tuple[str, str]:
    """Mark a Lake in use (`--with-files`): the first case that fits decides. Returns the marker and how it was settled:
    `new`, `resumed`, `adopted` or `already`. Files, folders, texts, objects of `#thing` and properties are not looked at."""
    if _graph_not_set_up(client):
        _refuse("other_folder")
    types = _live(client.list_types())
    marks = [t for t in types if t["name"] == MARKER_TYPE]
    if store.marker:
        objects = _live(client.list_objects(marks[0]["id"])) if len(marks) == 1 else []
        if len(objects) == 1 and objects[0]["name"] == MARKER_PREFIX + store.marker:
            log.event(9, "guard", "TEST_LAKE_MARKED", marker=store.marker, how="already")
            return store.marker, "already"
        _refuse("store_already_bound", store)
    own = [t for t in types if not t["id"].startswith("system:")]
    if not own:
        return _make_mark(client, store), "new"
    if not marks:
        _refuse("own_types", own_types=len(own))
    if len(marks) > 1:
        _refuse("marker_ambiguous")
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

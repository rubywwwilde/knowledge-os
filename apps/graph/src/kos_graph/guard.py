"""The test-Lake guard and the marking of a new, empty Lake (SPEC-070, "The Lake client and the test-Lake guard")."""

from __future__ import annotations

import uuid

from kos_graph import log
from kos_graph.errors import LakeAddressRefused, TestLakeRefused
from kos_graph.lake import LakeClient, LakeWriter, check_url, make_writer
from kos_graph.store import Store, now_iso

MARKER_TYPE = "kos-graph test lake"
MARKER_PREFIX = "test-lake:"
THING = "system:thing"


def _refuse(reason: str):
    log.event(9, "guard", "TEST_LAKE_REFUSED", reason=reason)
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


def mark_test_lake(client: LakeClient, store: Store) -> str:
    """Mark a new, empty Lake: a type and one object named after a new marker, recorded in the store."""
    if store.marker:
        _refuse("store_already_bound")
    if client.list_objects(THING) or any(not t["id"].startswith("system:") for t in client.list_types()):
        _refuse("lake_not_empty")
    marker = str(uuid.uuid7())
    writer = make_writer(client)
    made = writer.create_type(MARKER_TYPE, THING, kind="marker")
    writer.create_object(MARKER_PREFIX + marker, made["id"], kind="marker")
    store.set_meta("test_lake_marker", marker)
    store.set_meta("test_lake_marked_at", now_iso())
    log.event(9, "guard", "TEST_LAKE_MARKED", marker=marker)
    return marker

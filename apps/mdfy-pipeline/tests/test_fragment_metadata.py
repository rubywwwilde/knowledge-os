"""Exercise version-bound publication and the optional internal projections."""

from contextlib import closing
from hashlib import sha256
import json
import sqlite3
from threading import Thread
from uuid import uuid7

from harness_note_reader import read_note
import yaml

from memory_os.door import Door
from memory_os.door_http import DoorServer
from memory_os.door_store import DATABASE_NAME, DoorStore
from memory_os.fragment_metadata import prepare_accepted_harness_description
from test_door_http import TOKEN, call


ORIGINAL = "b" * 64
FIRST = "# North\n\nLa source – résultat.\n\n".encode()
SECOND = b"## South\n\nThe second paragraph.\n"
SOURCE = FIRST + SECOND


def published(fragments):
    source = b"".join(fragments)
    envelope = yaml.safe_dump({"sha256": ORIGINAL, "kind": "pdf", "enrich_format_version": 1,
                               "source_sha256": "sha256:" + sha256(source).hexdigest(),
                               "source_bytes": len(source), "doc_type": "document",
                               "summary": "A fictional north and south inventory."})
    raw = (f"---\n{envelope}---\n\n<!--mdfy-v3-0-guide-->\n## Contents\n"
           "<!--mdfy-v3-0-guide-end-->\n").encode()
    for n, fragment in enumerate(fragments, 1):
        raw += f'<!--mdfy-v3-0-open-f{n}--><a id="mdfy-v3-0-f{n}"></a>\n'.encode()
        raw += fragment if fragment.endswith(b"\n") else fragment + b"\n"
        raw += f"<!--mdfy-v3-0-close-f{n}-->\n".encode()
    return {"sha256": sha256(raw).hexdigest(), "markdown": raw.decode(), "header": yaml.safe_load(envelope)}


def item_map(items, source=SOURCE):
    return {"source_sha256": ORIGINAL, "markdown_sha256": sha256(source).hexdigest(), "items": items}




def artifact(note, items=(), *, duration_ms=None, verified_titles=None):
    raw = note["markdown"].encode()
    _, metadata = prepare_accepted_harness_description(
        raw, ORIGINAL, read_note=read_note, item_map=item_map(list(items), read_note(raw)["source"]),
        verified_titles=verified_titles, duration_ms=duration_ms)
    return metadata


def test_builder_intersects_verified_ranges_and_uses_literal_headings():
    note = published([FIRST, SECOND])
    meta = artifact(note, [
        {"start_byte": 0, "end_byte": 7, "location": {"page": 2}},
        {"start_byte": 10, "end_byte": len(FIRST) + 8,
         "location": {"page": 3, "regions": [{"page": 3}, {"page": 4}]}},
        {"start_byte": len(FIRST) + 10, "end_byte": len(SOURCE),
         "location": {"sheet": 1, "sheet_name": "Register", "address": "A2", "end_address": "D5"}},
    ], verified_titles={"mdfy-v3-0-f2": "Verified title", "invented-anchor": "Discarded"})
    assert meta.sha256 == "sha256:" + sha256(meta.json.encode()).hexdigest()
    data = json.loads(meta.json)
    assert data["content_id"] == "sha256:" + ORIGINAL
    assert data["note_content_id"] == "sha256:" + note["sha256"]
    first, second = data["fragments"]
    assert first["heading_path"] == ["North"]
    assert [location["number"] for location in first["locations"]] == [2, 3, 4]
    assert first["locations"][1]["source_range"] == {"start_byte": 10, "end_byte": len(FIRST)}
    assert second["locations"][0]["source_range"] == {"start_byte": len(FIRST), "end_byte": len(FIRST) + 8}
    assert second["heading_path"] == ["North", "South"]
    assert second["title"] == "Verified title"
    assert second["locations"][-1]["from_cell"] == "A2" and second["locations"][-1]["to_cell"] == "D5"




def seed(store, note, *, items=None):
    _, item_id, _, _ = store.receive("/fictional/source.pdf", ORIGINAL, "pdf")
    item = store.item(item_id)
    store.finish(item, str(uuid7()), "done", None, "test", {**note, "sha256": "a" * 64}, 1, describe_due=True)
    item = store.item(item_id)
    unit = str(uuid7())
    store.started(item, unit, "describe")
    store.finish_accepted_harness_description(item, unit, note["markdown"].encode(), "fixture/accepted-harness", 1,
                                              read_note=read_note, item_map=items)
    return item_id


def test_metadata_commits_with_the_note_and_pubseq_survives_reopen(tmp_path):
    note = published([FIRST, SECOND])
    meta = artifact(note)
    with closing(DoorStore(tmp_path)) as store:
        item_id = seed(store, note, items=item_map([]))
        identity = store.publisher_id
        writes = [event for event in store.changes(0, 100, None)["items"] if event["change"] == "note_written"]
        assert len(writes) == 2 and writes[0]["epoch"] == writes[-1]["epoch"]
        assert store.item(item_id)["publication_seq"] == writes[-1]["seq"]
    with closing(DoorStore(tmp_path)) as store:
        assert store.publisher_id == identity
        assert store.fragment_metadata(ORIGINAL, note["sha256"]) == {"version": 1, "sha256": meta.sha256, "json": meta.json}
        assert store.item_rows(0, 1, include_fragment_metadata=True)[0]["fragment_metadata_sha256"] == meta.sha256


def test_internal_http_snapshot_and_feed_keep_default_projection_compatible(tmp_path):
    note = published([FIRST, SECOND])
    meta = artifact(note)
    with closing(DoorStore(tmp_path)) as store:
        item_id = seed(store, note)
    door = Door(tmp_path)
    door.start()
    try:
        with DoorServer(0, TOKEN, door, door.stopping.is_set) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                port = server.server_port
                _, status = call(port, "GET", "/v1/status")
                assert status["capabilities"]["fragment_metadata_versions"] == [1]
                _, initial = call(port, "GET", f"/v1/notes/{ORIGINAL}?include_fragment_metadata=1")
                assert initial["publisher_id"] == status["publisher_id"]
                assert initial["stages"]["describe"]["state"] == "done"
                assert initial["stages"]["describe"]["reason"] == "described"
                assert initial["stages"]["describe"]["model"] == "fixture/accepted-harness"
                assert "fragment_metadata" not in initial["note"]
                before = door.store.head()
                assert door.fill_fragment_metadata(ORIGINAL, 0, meta, "fill") == "accepted"
                assert door.fill_fragment_metadata(ORIGINAL, 0, meta, "retry") == "unchanged"
                alternative = artifact(note, verified_titles={"mdfy-v3-0-f1": "Another verified title"})
                assert door.fill_fragment_metadata(ORIGINAL, 0, alternative, "conflict") == "conflict"
                assert door.fill_fragment_metadata(ORIGINAL, 1, meta, "stale") == "superseded"
                _, legacy = call(port, "GET", f"/v1/changes?after_event={before}")
                assert legacy["items"] == [] and legacy["next_event"] == before + 1
                with door.changed:
                    door.store.receive("/fictional/source.pdf", ORIGINAL, "pdf")
                _, page = call(port, "GET", f"/v1/changes?after_event={before}&limit=1&include_fragment_metadata=1")
                event, = page["items"]
                assert event["change"] == "fragment_metadata_written" and event["fragment_metadata_sha256"] == meta.sha256
                assert event["note_sha256"] == note["sha256"] and page["more_items"]
                _, default = call(port, "GET", f"/v1/changes?after_event={before}&limit=1")
                assert [event["change"] for event in default["items"]] == ["submitted_again"]
                _, next_page = call(port, "GET", f"/v1/changes?after_event={page['next_event']}&include_fragment_metadata=1")
                assert next_page["items"] == default["items"]
                _, per_item = call(port, "GET", f"/v1/notes/{item_id}/log?after_event={before}")
                assert per_item["events"] == default["items"]
                _, legacy_note = call(port, "GET", f"/v1/notes/{ORIGINAL}")
                assert "publication_seq" not in legacy_note and "fragment_metadata" not in legacy_note["note"]
                _, updated = call(port, "GET", f"/v1/notes/{ORIGINAL}?include_fragment_metadata=1")
                assert updated["publication_seq"] == initial["publication_seq"]
                assert updated["note"]["fragment_metadata"]["json"] == meta.json
                _, listed = call(port, "GET", "/v1/items?include_fragment_metadata=1")
                assert listed["rows"][0]["publication_seq"] == initial["publication_seq"]
                assert listed["rows"][0]["fragment_metadata_sha256"] == meta.sha256
            finally:
                server.shutdown()
                thread.join(3)
    finally:
        door.stop()
        door.close()


def test_v7_migration_backfills_publication_sequence_from_matching_event(tmp_path):
    note = published([FIRST, SECOND])
    with closing(DoorStore(tmp_path)) as store:
        item_id = seed(store, note)
        publication = store.item(item_id)["publication_seq"]
    with closing(sqlite3.connect(tmp_path / DATABASE_NAME)) as db, db:
        db.execute("DROP TABLE publication_stream")
        db.execute("DROP TABLE fragment_metadata")
        db.execute("ALTER TABLE items DROP COLUMN publication_seq")
        db.execute("PRAGMA user_version = 7")
    with closing(DoorStore(tmp_path)) as store:
        assert store.migrated and store.item(item_id)["publication_seq"] == publication
        assert store.fragment_metadata(ORIGINAL, note["sha256"]) is None

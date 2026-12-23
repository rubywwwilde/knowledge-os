import json
from hashlib import sha256
from types import SimpleNamespace
from threading import Event

import pytest

from kos_search.server import HttpError, Service
from kos_search.store import Index


def digest(raw):
    return "sha256:" + sha256(raw).hexdigest()


def versioned(content_id, source):
    return (
        f"---\nkind: pdf\nsha256: {content_id}\nenrich_format_version: 1\n"
        f"source_sha256: {digest(source)}\nsource_bytes: {len(source)}\n"
        "doc_type: document\nsummary: A fixture.\n---\n\n"
        "<!--mdfy-v3-0-guide-->\n## Contents\n<!--mdfy-v3-0-guide-end-->\n"
        '<!--mdfy-v3-0-open-f1--><a id="mdfy-v3-0-f1"></a>\n'
        + source.decode() + "<!--mdfy-v3-0-close-f1-->\n"
    )


def metadata(content_id, markdown, source, **attributes):
    data = json.dumps({"content_id": content_id, "note_content_id": digest(markdown.encode()),
                       "source_sha256": digest(source), "fragments": [
                           {"anchor": "mdfy-v3-0-f1", "source_range": {"start_byte": 0, "end_byte": len(source)},
                            **attributes}]}, ensure_ascii=False)
    return {"version": 1, "sha256": digest(data.encode()), "json": data}


def test_order_and_metadata_fill_are_atomic_and_keep_the_unit_identity(tmp_path):
    publisher = "test-publisher"
    index = Index(tmp_path).open(publisher_id=publisher)
    service = Service(index, SimpleNamespace(wake=Event()), "token")
    content_id = digest(b"fictional source")
    source = "# Полка\n\nQuartz vial rests on the shelf.\n".encode()
    markdown = versioned(content_id, source)

    def put(seq, *, text=markdown, **extra):
        body = {"epoch": 4, "markdown": text, "note_content_id": digest(text.encode()), **extra}
        if seq is not None:
            body["publication"] = {"publisher_id": publisher, "seq": seq}
        return service.put_note(content_id, body, "-")

    try:
        assert put(10)["reader"] == "semantic"
        doc_before = index.pending_batch(50)
        generation = index.generation
        original = index.reader().execute("SELECT unit_id, note_start, note_end FROM units").fetchone()
        page = {"kind": "page", "number": 2, "source_range": {"start_byte": 0, "end_byte": len(source)}}
        offer = metadata(content_id, markdown, source, title="Reference shelf", locations=[page])
        assert put(10, fragment_metadata={"version": 1, "sha256": offer["sha256"], "omitted": "too_large"})[
            "metadata"]["reason"] == "metadata_request_too_large"
        indexed, _ = index.list_notes(None, 10)
        assert indexed[0]["fragment_metadata_refusal"]["offered_sha256"] == offer["sha256"]

        assert put(10, fragment_metadata=offer)["metadata"]["outcome"] == "accepted"
        assert tuple(index.reader().execute("SELECT unit_id, note_start, note_end FROM units").fetchone()) == tuple(original)
        assert index.generation > generation
        assert index.store_vectors([(doc, b"\0" * 4) for doc, _ in doc_before], generation=generation) == 0
        indexed, _ = index.list_notes(None, 10)
        assert indexed[0]["fragment_metadata_sha256"] == offer["sha256"]
        assert "fragment_metadata_refusal" not in indexed[0]
        bad_page = metadata(content_id, markdown, source, locations=[{**page, "number": 10**24}])
        invalid = put(10, fragment_metadata=bad_page)["metadata"]
        assert invalid["reason"] == "metadata_location_invalid" and invalid["accepted_sha256"] == offer["sha256"]
        corrupt = put(10, fragment_metadata={**offer, "json": offer["json"] + " "})["metadata"]
        assert corrupt["reason"] == "metadata_digest_mismatch"
        assert put(10, fragment_metadata=offer)["metadata"]["outcome"] == "unchanged"
        assert "fragment_metadata_refusal" not in index.list_notes(None, 10)[0][0]
        conflicting = metadata(content_id, markdown, source, title="Different title")
        assert put(10, fragment_metadata=conflicting)["metadata"]["outcome"] == "conflict"
        assert put(12)["publication_outcome"] == "applied"
        assert put(11, fragment_metadata=conflicting)["publication_outcome"] == "stale"

        other = versioned(content_id, b"A different shelf.\n")
        assert put(None, text=other)["outcome"] == "unchanged"
        with pytest.raises(HttpError, match="publication_conflict"):
            put(12, text=other)
        with pytest.raises(HttpError, match="source_content_mismatch"):
            put(13, text=versioned(digest(b"wrong original"), source))
        assert put(13, text=other)["replaced"] is True
        indexed, _ = index.list_notes(None, 10)
        assert indexed[0]["publication"] == {"publisher_id": publisher, "seq": 13}
        assert "fragment_metadata_sha256" not in indexed[0]
    finally:
        index.close()

    with_changed_publisher = Index(tmp_path).open(publisher_id="another-publisher")
    try:
        assert with_changed_publisher.reason == "publisher_changed"
        assert with_changed_publisher.list_notes(None, 10) == ([], None)
    finally:
        with_changed_publisher.close()


def test_prepare_with_keep_publisher_keeps_an_index_whose_pipeline_id_is_not_known(tmp_path):
    """SPEC-324, C3a: `prepare --keep-publisher` is for an ID that could not be read. Not known is not none: the index is kept."""
    from kos_search.cli import main
    publisher = "00000000-0000-4000-8000-0000000000a1"
    first = Index(tmp_path).open(publisher_id=publisher)
    first.set_meta("probe", "kept")
    first.close()

    def read(key):
        index = Index(tmp_path).open()
        try:
            return index.meta(key)
        finally:
            index.close()

    assert main(["prepare", "--index", str(tmp_path), "--keep-publisher"]) == 0
    assert read("probe") == "kept" and read("publisher_id") == publisher
    assert main(["prepare", "--index", str(tmp_path), "--publisher-id", publisher]) == 0     # the same ID: kept
    assert read("probe") == "kept"
    assert main(["prepare", "--index", str(tmp_path)]) == 0                                  # none: another value than the index's, emptied as before
    assert read("probe") is None
    with pytest.raises(SystemExit):
        main(["prepare", "--index", str(tmp_path), "--keep-publisher", "--publisher-id", publisher])

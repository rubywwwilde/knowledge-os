"""AC-8: the events of the runs match the trace sample, and carry no document text or path."""

import hashlib
import json
from dataclasses import asdict

import pptx_fixtures as fixtures
from memory_os.model_roles import ModelRoles, Role
from pptx_support import convert, functions, sample
from pptx_support import Loopback, answers_by_picture, normalized_table

FORBIDDEN = ("Harbor", "Quay", "Questions welcome", "Gauge shows", "north pier", "Mention the south", "/var/", "/tmp/",
             "deck.pptx", "page-model")


def all_runs(tmp_path):
    runs = []
    main = fixtures.main_deck()
    first = convert(tmp_path, main, roles=ModelRoles())
    runs.append(first)
    saved = json.loads(json.dumps(asdict(first[0])))
    runs.append(convert(tmp_path, main, roles=ModelRoles(), saved=saved))
    saved["provenance"]["readings"] = {"1": "x"}
    runs.append(convert(tmp_path, main, roles=ModelRoles(), saved=saved))
    pictures = fixtures.picture_deck()
    table = normalized_table({fixtures.digits_png(d): f"Gauge shows {d}" for d in fixtures.PICTURE_DIGITS})
    server = Loopback(answers_by_picture(table))
    digest = hashlib.sha256(pictures).hexdigest()
    runs.append(convert(tmp_path, pictures, roles=server.roles()))
    runs.append(convert(tmp_path, pictures, roles=ModelRoles()))
    runs.append(convert(tmp_path, pictures, roles=server.roles(
        allowed_digest=digest, allowed_pages=frozenset({3}), allowed_model="stub-model")))
    server.close()
    refused = ModelRoles(page_role=Role("stub-model", "http://127.0.0.1:1/v1", ""))
    runs.append(convert(tmp_path, pictures, roles=refused))
    many = normalized_table({fixtures.digits_png(f"{1000 + i * 37:04d}"): "r" for i in range(18)})
    server = Loopback(answers_by_picture(many))
    runs.append(convert(tmp_path, fixtures.picture_deck(many=18), roles=server.roles()))
    server.close()
    for build in (fixtures.docx_bytes, fixtures.cut_slide_deck, fixtures.slides_deck, fixtures.doctype_deck,
                  fixtures.outside_target_deck):
        runs.append(convert(tmp_path, build(), roles=ModelRoles()))
    runs.append(convert(tmp_path, main, roles=ModelRoles(), digest="1" * 64))
    runs.append(convert(tmp_path, main, roles=ModelRoles(), digest="bad"))
    return runs


def test_every_event_matches_its_sample_line_and_every_line_is_used(tmp_path):
    table = sample()
    used = set()
    for _, events, _ in all_runs(tmp_path):
        for event in events:
            key = (event.importance, event.block)
            assert key in table, f"no sample line for {key}"
            required, optional = table[key]
            keys = set(event.facts) - {"operation_id", "sha256", "reader"}
            assert required <= keys <= required | optional, (key, keys)
            assert {"operation_id", "sha256", "reader"} <= set(event.facts)
            assert event.function == functions[key]
            used.add(key)
    assert used == set(table)


def test_the_trace_names_one_operation_and_holds_no_document_text(tmp_path):
    for result, events, _ in all_runs(tmp_path):
        assert {e.facts["operation_id"] for e in events} == {result.operation_id}
        assert events[0].block == "STARTED" and events[-1].block == "FINISHED"
        for event in events:
            for needle in FORBIDDEN:
                assert needle not in event.text, (needle, event.text)


def test_a_failed_run_names_its_stage_once_and_the_last_good_boundary(tmp_path):
    result, events, _ = convert(tmp_path, fixtures.cut_slide_deck(), roles=ModelRoles())
    blocks = [e.block for e in events]
    assert blocks.count("FAILED") == 1 and blocks[-1] == "FINISHED"
    assert "PPTX_INSPECTED" in blocks and "NOTE_RENDERED" not in blocks
    failed = events[blocks.index("FAILED")]
    assert failed.facts["stage"] == "read" and failed.facts["error_class"] == "PptxError"

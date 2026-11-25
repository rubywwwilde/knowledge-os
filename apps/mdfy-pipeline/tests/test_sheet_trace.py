"""AC-11: the events of the runs match the trace samples, and carry no cell text, name or path."""

import hashlib
import json

import sheet_fixtures as fixtures
from pptx_support import Loopback, answers_by_picture, normalized_table
from pptx_fixtures import docx_bytes

from memory_os.model_roles import ModelRoles, Role
from sheet_support import convert, failure, functions, sample

FORBIDDEN = ("Мониторинг", "Қазақстан", "example.test", "HIDDENSENTINEL", "VERYSENTINEL", "Merged top", "Gauge shows",
             "Tide gauge", "/var/", "/tmp/", "file.xlsx", "file.csv", "page-model", "Айгүл", "SECRETCOMMENT")


def all_runs(tmp_path):
    runs = []
    main = fixtures.main_workbook()
    first = convert(tmp_path, main, "xlsx", roles=ModelRoles())
    runs.append(first)
    saved = json.loads(json.dumps(first[0].to_json()))
    runs.append(convert(tmp_path, main, "xlsx", roles=ModelRoles(), saved=saved))
    saved["provenance"]["readings"] = {"1": "x"}
    runs.append(convert(tmp_path, main, "xlsx", roles=ModelRoles(), saved=saved))
    pictures = fixtures.picture_workbook()
    table = normalized_table({fixtures.digits_png(d): f"Gauge shows {d}" for d in fixtures.PICTURE_DIGITS})
    server = Loopback(answers_by_picture(table))
    digest = hashlib.sha256(pictures).hexdigest()
    runs.append(convert(tmp_path, pictures, "xlsx", roles=server.roles()))
    runs.append(convert(tmp_path, pictures, "xlsx", roles=ModelRoles()))
    runs.append(convert(tmp_path, pictures, "xlsx", roles=server.roles(
        allowed_digest=digest, allowed_pages=frozenset({3}), allowed_model="stub-model")))
    server.close()
    refused = ModelRoles(page_role=Role("stub-model", "http://127.0.0.1:1/v1", ""))
    runs.append(convert(tmp_path, pictures, "xlsx", roles=refused))
    many = normalized_table({fixtures.digits_png(f"{1000 + i * 37:04d}"): "r" for i in range(18)})
    server = Loopback(answers_by_picture(many))
    runs.append(convert(tmp_path, fixtures.picture_workbook(many=18), "xlsx", roles=server.roles()))
    server.close()
    for build in (docx_bytes, fixtures.cut_sheet_workbook, fixtures.strict_workbook, fixtures.bad_ref_workbook,
                  fixtures.empty_sheet_workbook):
        runs.append(convert(tmp_path, build(), "xlsx", roles=ModelRoles()))
    runs.append(convert(tmp_path, main, "xlsx", roles=ModelRoles(), digest="1" * 64))
    runs.append(convert(tmp_path, main, "xlsx", roles=ModelRoles(), digest="bad"))
    return runs


def csv_runs(tmp_path):
    runs = []
    data = fixtures.csv_variants()["semicolon"]
    first = convert(tmp_path, data, "csv")
    runs.append(first)
    saved = json.loads(json.dumps(first[0].to_json()))
    runs.append(convert(tmp_path, data, "csv", saved=saved))
    saved["markdown"] = saved["markdown"] + "x"
    runs.append(convert(tmp_path, data, "csv", saved=saved))
    for payload in (b"", b'a;b\n"open', fixtures.main_workbook(), "Қала;Сан\n".encode("utf-16-le")):
        runs.append(convert(tmp_path, payload, "csv"))
    runs.append(convert(tmp_path, data, "csv", digest="1" * 64))
    # The two readings differ: one file is read and one is refused, each with its weighing (SPEC-023).
    runs.append(convert(tmp_path, "город;страна\nМосква;Россия\n".encode("cp1251"), "csv"))
    runs.append(convert(tmp_path, b"a;b\n\x98;1\n", "csv"))
    return runs


def check(kind, runs):
    table = sample(kind)
    used = set()
    for result, events, _ in runs:
        for event in events:
            key = (event.importance, event.block)
            assert key in table, f"no sample line for {key}"
            required, optional = table[key]
            keys = set(event.facts) - {"operation_id", "sha256", "reader"}
            assert required <= keys <= required | optional, (key, keys)
            assert {"operation_id", "sha256", "reader"} <= set(event.facts)
            if functions[key] == "read_picture":   # the shared emitter's own lines name it, not the reader
                assert event.function == "read_picture"
            else:
                assert event.function in (f"read_host_{kind}", f"reverify_{kind}")
            used.add(key)
        assert {e.facts["operation_id"] for e in events} == {result.operation_id}
        assert events[0].block == "STARTED" and events[-1].block == "FINISHED"
        for event in events:
            for needle in FORBIDDEN:
                assert needle not in event.text, (needle, event.text)
    assert used == set(table), set(table) - used


def test_every_xlsx_event_matches_its_sample_line_and_every_line_is_used(tmp_path):
    check("xlsx", all_runs(tmp_path))


def test_every_csv_event_matches_its_sample_line_and_every_line_is_used(tmp_path):
    check("csv", csv_runs(tmp_path))


def test_a_failed_run_names_its_stage_once_and_the_last_good_boundary(tmp_path):
    result, events, _ = convert(tmp_path, fixtures.cut_sheet_workbook(), "xlsx", roles=ModelRoles())
    blocks = [e.block for e in events]
    assert blocks.count("FAILED") == 1 and blocks[-1] == "FINISHED"
    assert blocks[blocks.index("FAILED") - 1] == "XLSX_SHARED_STRINGS_READ"  # the last good boundary
    assert "XLSX_SHEET_SCANNED" not in blocks and "NOTE_RENDERED" not in blocks
    failed = failure(events)
    assert failed.facts["stage"] == "read" and failed.facts["error_class"] == "XlsxError"
    assert failed.facts["check"] == "xml"


def test_a_successful_run_can_be_reconstructed_from_its_log(tmp_path):
    result, events, _ = convert(tmp_path, fixtures.main_workbook(), "xlsx", roles=ModelRoles())
    blocks = [e.block for e in events]
    assert blocks[:8] == ["STARTED", "VALIDATED", "ROLES_READY", "SOURCE_OPENED", "SOURCE_READ", "IDENTITY_VERIFIED",
                          "ROUTE_SELECTED", "XLSX_INSPECTED"]
    forms = [(e.facts["sheet"], e.facts["type"], e.facts["state"], e.facts["form"]) for e in events
             if e.block == "XLSX_SHEET_READ"]
    assert forms == [("1", "worksheet", "visible", "full"), ("2", "worksheet", "hidden", "full"),
                     ("3", "worksheet", "veryHidden", "full"), ("4", "chartsheet", "visible", "none"),
                     ("5", "macrosheet", "visible", "none")]
    assert events[-1].facts["outcome"] == "success"
    assert int(next(e for e in events if e.block == "NOTE_RENDERED").facts["characters"]) == len(result.markdown)

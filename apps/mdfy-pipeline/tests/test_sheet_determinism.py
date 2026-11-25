"""AC-4: the same bytes give the same note, and re-derivation binds it to the source."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import sheet_fixtures as fixtures
from sheet_support import convert

SCENARIO = Path(__file__).parent.parent / "scenarios" / "read_host_sheet.py"


def scenario(path, kind, *extra, env=None):
    digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    done = subprocess.run([sys.executable, "-B", str(SCENARIO), str(path), digest, "--kind", kind, *extra],
                          capture_output=True, text=True, env=env)
    return done.returncode, json.loads(done.stdout), done.stderr


def stable(result):
    result = dict(result)
    result.pop("operation_id")
    return result


def test_two_processes_give_byte_identical_notes_and_the_reverification_matches(tmp_path):
    for name, data, kind in (("main.xlsx", fixtures.main_workbook(), "xlsx"),
                             ("semi.csv", fixtures.csv_variants()["utf16le"], "csv")):
        path = tmp_path / name
        path.write_bytes(data)
        first = scenario(path, kind)
        second = scenario(path, kind)
        assert first[0] == second[0] == 0 and stable(first[1]) == stable(second[1])
        saved = tmp_path / f"{name}.json"
        saved.write_text(json.dumps(first[1]))
        again = scenario(path, kind, "--reverify", str(saved))
        assert again[0] == 0 and stable(again[1]) == stable(first[1])
        assert "REVERIFIED" in again[2] and "outcome=match" in again[2]
        spans = first[1]["spans"]
        assert spans[0]["start_byte"] == 0
        assert all(a["end_byte"] == b["start_byte"] for a, b in zip(spans, spans[1:]))
        body = first[1]["markdown"].split("\n---\n\n", 1)[1].encode()
        assert spans[-1]["end_byte"] == len(body)
        for span in spans:
            body[span["start_byte"]:span["end_byte"]].decode("utf-8")  # on UTF-8 boundaries


def test_spans_keep_anchors_separators_disclosures_and_kept_text_out_of_the_eligible_text(tmp_path):
    result, _, _ = convert(tmp_path, fixtures.main_workbook(), "xlsx")
    body = result.markdown.split("\n---\n\n", 1)[1].encode()
    eligible = [body[s["start_byte"]:s["end_byte"]].decode() for s in result.spans if s["eligible"]]
    joined = "\n".join(eligible)
    for forbidden in ("<a id=", "*Macro sheet", "*Chart (sheet 1)", "mdfy-xlsx-"):
        assert forbidden not in joined
    for span_text in eligible:
        assert not span_text.startswith("\n")
    starts = [m.start() for m in __import__("re").finditer(rb"^## Sheet \d+", body, __import__("re").M)]
    for start in starts:
        span = next(s for s in result.spans if s["start_byte"] <= start < s["end_byte"])
        assert span["eligible"] and span["start_byte"] == start


def test_a_changed_cell_or_a_changed_reading_does_not_rederive(tmp_path):
    first, _, _ = convert(tmp_path, fixtures.main_workbook(), "xlsx")
    saved = json.loads(json.dumps(first.to_json()))
    other = fixtures.small_workbook([fixtures.row(1, fixtures.c("A1", 1))])
    changed, _, _ = convert(tmp_path, other, "xlsx", saved=saved)
    assert changed.reason == "xlsx_note_invalid"
    saved["markdown"] = saved["markdown"].replace("Merged top", "Merged tap")
    assert convert(tmp_path, fixtures.main_workbook(), "xlsx", saved=saved)[0].reason == "xlsx_note_invalid"
    assert convert(tmp_path, fixtures.main_workbook(), "xlsx", saved={})[0].reason == "xlsx_note_invalid"


def test_a_changed_legacy_setting_between_conversion_and_description_is_a_note_mismatch(tmp_path, monkeypatch):
    data = fixtures.csv_text(fixtures.RUSSIAN_RECORDS, ";").encode("cp1251")
    first, _, _ = convert(tmp_path, data, "csv")
    assert first.outcome == "done"
    saved = json.loads(json.dumps(first.to_json()))
    monkeypatch.setenv("MEMORY_OS_CSV_LEGACY_ENCODING", "none")
    again, _, _ = convert(tmp_path, data, "csv", saved=saved)
    assert again.reason == "csv_note_invalid" and again.markdown is None
    monkeypatch.delenv("MEMORY_OS_CSV_LEGACY_ENCODING")
    assert convert(tmp_path, data, "csv", saved=saved)[0].markdown == first.markdown

"""SPEC-097 part P (AC-2, AC-3, AC-4, AC-7, AC-13): the format-2 writer behind `MEMORY_OS_HARNESS_NOTE_FORMAT`.

Offline: a scripted `generate` returns a given answer; invented sources; no container, no model."""

import json
import re

import pytest

from memory_os import harness_enrich, harness_passes as hp, harness_validation as hv, harness_worker
from memory_os.converters import granite_route
from memory_os.harness_note_reader import read_note
from harness_support import make_plan
from test_harness_spec095 import KEYS, LINE, Run, claim, text

BASE = text(3, 45)           # three chapters of about 2,300 characters each
TYPES = {"roots": [{"key": "person", "name": "Person", "subtypes": [{"key": "organization", "name": "Organization"}]}]}


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    for name in (harness_enrich.ROUTE_VARIABLE, harness_worker.PROFILE_ENV, harness_enrich.FORMAT_VARIABLE,
                 harness_enrich.TYPES_VARIABLE):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(harness_worker.PILOT_CAP_ENV, "2.00")
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
    path = tmp_path / "types.json"
    path.write_text(json.dumps(TYPES))
    monkeypatch.setenv(harness_enrich.TYPES_VARIABLE, str(path))


def two(monkeypatch):
    monkeypatch.setenv(harness_enrich.FORMAT_VARIABLE, "2")


def quote(chapter, n):
    return LINE.format(n=f"{chapter}{n}").rstrip(".")


def sections(*chapters, long=True):
    rows = []
    for c in chapters:
        row = {"level": 1, "title": f"Chapter {c}", "start": f"# Chapter {c}"}
        if long:
            row["gist"] = claim(f"Chapter {c} is about boats.", quote(c, 1))
            row["keywords"] = [claim("boat", quote(c, 2))]
        rows.append(row)
    return rows


def answer(extra=None, chapters=(1, 2, 3), long=True):
    fields = {"doc_type": claim("meeting_notes", quote(1, 1)), "summary": claim("Boats were inspected.", quote(2, 1)),
              "sections": sections(*chapters, long=long),
              "summary_points": [{"statement": claim("Boat 11 was inspected.", quote(1, 3))}],
              "topics": [{"title": claim("Inspections", quote(1, 4)), "description": claim("All of them.", quote(2, 4)),
                          "keywords": [claim("boat", quote(3, 4))]}],
              "outcomes": [{"kind": claim("action", quote(3, 5)), "statement": claim("Mara inspects.", quote(3, 5)),
                            "actor": claim("Mara", quote(3, 5))}],
              "mentions": [{"name": claim("Mara", quote(1, 6)), "type": "person"},
                           {"name": claim("pilot boat", quote(2, 6)), "type": "vessel"}, {"name": claim("Mara", quote(2, 7))}]}
    fields.update(extra or {})
    return {"fields": fields}


def topic(title, *quotes):
    return {"title": claim(title, *quotes), "description": claim("About it.", *quotes), "keywords": [claim("boat", *quotes)]}


def unchanged():
    return {"fields": {}, "changed": False}


def run_with(monkeypatch, body, first, **kw):
    run = Run(monkeypatch, body, [first, unchanged()], **kw)
    return run, run.run()


def remarks(run):
    return {(f["field"], f["reason"]) for f in run.named("HARNESS_CLAIM_REMARK")}


def test_the_variable_decides_the_format_and_the_route_line_says_so(monkeypatch):
    run, note = run_with(monkeypatch, BASE, answer())
    assert read_note(note.encode())["version"] == 1 and "note_format" not in run.named("HARNESS_ROUTE_SELECTED")[0]
    assert not run.named("NOTE_HEADER_WRITTEN") and not run.named("HARNESS_MENTION_TYPES")
    monkeypatch.setenv(harness_enrich.FORMAT_VARIABLE, "3")
    run, note = run_with(monkeypatch, BASE, {"fields": {"doc_type": claim("document", quote(1, 1)), "summary": claim("S", quote(1, 2))}})
    route = run.named("HARNESS_ROUTE_SELECTED")[0]
    assert (route["note_format"], route["format_reason"]) == (1, "format_invalid") and read_note(note.encode())["version"] == 1
    two(monkeypatch)
    run, note = run_with(monkeypatch, BASE, answer())
    route = run.named("HARNESS_ROUTE_SELECTED")[0]
    assert (route["note_format"], route["format_reason"]) == (2, "-") and read_note(note.encode())["version"] == 2


def test_a_format_2_note_has_the_keys_of_part_2_marks_at_and_navigation(monkeypatch):
    two(monkeypatch)
    run, note = run_with(monkeypatch, BASE, answer())
    read = read_note(note.encode())
    header = read["header"]
    assert header["enrich_format_version"] == 2 and "## Contents" not in note
    assert list(header)[list(header).index("doc_type"):] == ["doc_type", "summary", "section_map", "sections", "summary_points",
                                                             "topics", "outcomes", "mentions", "navigation"]
    assert [s["gist"] for s in header["sections"]] == [f"Chapter {c} is about boats." for c in (1, 2, 3)]
    assert header["sections"][0]["keywords"] == ["boat"]
    assert header["navigation"][1] == "[[#^" + header["sections"][1]["anchor"] + "|Chapter 2]]"
    body = read["source"]
    for item in (*header["summary_points"], *header["topics"], *header["outcomes"], *header["mentions"]):
        assert item["at"] == sorted(item["at"]) and item["anchors"]
        assert all(0 <= a < b <= len(body) for a, b in item["at"])
    point = header["summary_points"][0]
    assert [body[a:b].decode() for a, b in point["at"]] == [quote(1, 3)]
    assert [m["name"] for m in header["mentions"]] == ["Mara", "pilot boat"] and header["mentions"][0]["type"] == "person"
    assert "type" not in header["mentions"][1]                                  # `vessel` is not on the list
    assert ("m2.type", "type_not_registered") in {(f["field"], f["reason"]) for f in run.named("HARNESS_CLAIM_REMARK")} \
        or ("type", "type_not_registered") in remarks(run)
    assert ("mentions", "duplicate_mention") not in remarks(run)
    written = run.named("NOTE_HEADER_WRITTEN")[0]
    assert written["version"] == 2 and written["family"] == "harness" and written["sections"] == 3 and written["gists"] == 3
    assert written["mentions"] == 2 and written["mentions_typed"] == 1 and written["ranges"] == sum(
        len(i["at"]) for g in ("summary_points", "topics", "outcomes", "mentions") for i in header[g])
    assert written["header_bytes"] == len(note[:note.index("\n---\n\n") + 5].encode()) and written["note_bytes"] == len(note.encode())
    types = run.named("HARNESS_MENTION_TYPES")[0]
    assert (types["types"], types["reason"]) == (2, "-")


def test_every_rule_drops_with_a_remark_and_the_note_is_published(monkeypatch):
    two(monkeypatch)
    many = [{"statement": claim(f"Boat {i}.", quote(1, i % 40 + 1))} for i in range(1, 9)]
    fields = {"summary": claim("S" * 300 + ". " + "T" * 200, quote(2, 1)),
              "summary_points": many,                                             # S22: 6 at 6,900 characters
              "topics": [topic("One place", quote(1, 7), quote(1, 9)), topic("Two places", quote(1, 8), quote(2, 8))],
              "mentions": [{"name": claim("Absent name", quote(1, 2))}, {"name": claim("Mara", quote(1, 3))},
                           {"name": claim("Mara", quote(1, 4))}]}
    run, note = run_with(monkeypatch, BASE, answer(fields))
    header = read_note(note.encode())["header"]
    seen = remarks(run)
    assert ("summary", "summary_cut") in seen and ("b7.statement", "over_limit") in seen
    assert len(header["summary_points"]) == 6 and len(header["summary"]) <= 400
    assert [t["title"] for t in header["topics"]] == ["Two places"] and ("t1.title", "single_section") in seen
    assert ("m1.name", "value_not_in_quote") in seen and ("m3.name", "duplicate_mention") in seen
    assert [m["name"] for m in header["mentions"]] == ["Mara"]


def test_outcomes_need_a_class_and_a_gist_needs_a_long_section(monkeypatch):
    two(monkeypatch)
    run, note = run_with(monkeypatch, BASE, answer({"doc_type": claim("article", quote(1, 1))}))
    assert "outcomes" not in read_note(note.encode())["header"] and ("o1.kind", "outcome_class") in remarks(run)
    short = "# Chapter 1\n" + "".join(f"{LINE.format(n=f'1{i}')}\n" for i in range(5)) + "\n# Chapter 2\n" + "".join(
        f"{LINE.format(n=f'2{i}')}\n" for i in range(5))
    run, note = run_with(monkeypatch, short, {"fields": {
        "doc_type": claim("note", quote(1, 1)), "summary": claim("S", quote(1, 2)), "sections": sections(1, 2)}})
    header = read_note(note.encode())["header"]
    assert all("gist" not in s and "keywords" not in s for s in header["sections"])
    assert ("sections.1.gist", "gist_not_needed") in remarks(run)


def test_a_map_that_stops_early_gets_the_headings_map_and_a_remark(monkeypatch):
    two(monkeypatch)
    run, note = run_with(monkeypatch, BASE, answer(chapters=(1, 2)))
    header = read_note(note.encode())["header"]
    assert header["section_map"] == "headings" and len(header["sections"]) == 3
    assert all("gist" not in s for s in header["sections"])
    assert ("sections", "sections_incomplete") in remarks(run)
    checked = run.named("HARNESS_SECTIONS_CHECKED")[0]
    assert checked["incomplete"] == 1 and checked["map"] == "headings"
    previous = json.loads(run.calls[1]["extra"]["REMARKS.json"])
    assert [r for r in previous if r["reason"] == "sections_incomplete"][0]["published"] == "Chapter 3"
    assert [r for r in previous if r["reason"] == "sections_incomplete"][0]["kept"] is False


def test_in_a_pdf_any_heading_after_the_last_section_says_that_the_map_stops_early():
    """The levels of a PDF are only its printed sizes: the map lists both projects, and nothing says who `People` belongs to."""
    body = "# Project Lazurite\n\nPlans.\n\n## Stores\n\nMaria counts.\n\n# Project Sapphire\n\nPlans.\n\n## People\n\nOlga signs.\n"
    label = granite_route.LABEL.format(subject="page 1")
    missed = {}
    for name, kind, source in (("pdf", "pdf", body), ("word", "docx", body), ("read by the local model", "pdf", f"{label}\n\n{body}")):
        raw = source.encode()
        header = {"kind": kind, "sha256": "ab" * 32, "media_type": "application/pdf", "size_bytes": len(raw), "converter": "docling-comparison"}
        plan = hv.prepare(raw, raw, [(0, len(raw))], header, None, size_bound=False, line_starts=False)
        rows = [{"level": 1, "title": title, "start": f"# {title}"} for title in ("Project Lazurite", "Project Sapphire")]
        missed[name] = hp.incomplete_map(plan, hp.place_sections(plan, {"sections": rows}, None))
    assert missed["pdf"][1:3] == ("People", 1) and missed["word"] is None and missed["read by the local model"] is None


def test_the_prompts_follow_the_size_and_the_type_list():
    for chars, points, mentions in ((900, 2, 8), (2_001, 6, 16), (8_001, 12, 32), (30_001, 24, 48)):
        assert (hp.points_limit(chars), hp.mentions_limit(chars)) == (points, mentions)
    assert [hp.points_limit(c) for c in (2_000, 8_000, 30_000)] == [2, 6, 12]
    view = BASE.encode()
    format2 = hp.Format2(view, (("person", "Person"),))
    for prompt in (hp.draft_prompt(view, (), True, None, format2), hp.review_prompt(view, (), True, None, format2)):
        assert "TYPES. person (Person)." in prompt and "At most 6." in prompt and "At most 16." in prompt
        assert "gist" in prompt and "Contents" not in prompt
        assert not re.search(r"\b(?:read|reading|reads|bytes?|offsets?|chunks?|blocks?|windows?)\b", prompt, re.I)
    assert "TYPES. None" in hp.draft_prompt(view, (), True, None, hp.Format2(view))
    media = hp.draft_prompt(view, (), False, None, hp.Format2(view))
    assert "sections" not in media.split("OUTPUT.")[0].lower().replace("sections_", "") or "- sections:" not in media
    assert "- topics:" not in media and '"sections"' not in media
    assert hp.draft_prompt(view, (), True, None) == hp.draft_prompt(view, (), True, None, None)


def test_a_recording_gets_no_sections_and_no_topics(monkeypatch):
    two(monkeypatch)
    run, note = run_with(monkeypatch, BASE, answer({"sections": None, "topics": None}), media=True)
    header = read_note(note.encode())["header"]
    assert "sections" not in header and "topics" not in header and header["enrich_format_version"] == 2
    assert header["mentions"][0]["at"] and header["summary_points"][0]["anchors"]


def test_every_format_2_line_fits_the_vocabulary(monkeypatch):
    from host_vocabulary import check_line, load
    two(monkeypatch)
    data, forms = load()
    run, _ = run_with(monkeypatch, BASE, answer({"doc_type": claim("article", quote(1, 1))}, chapters=(1, 2)))
    names = {name for name, _ in run.events}
    assert {"NOTE_HEADER_WRITTEN", "HARNESS_MENTION_TYPES", "HARNESS_SECTIONS_CHECKED"} <= names
    for name, facts in run.events:
        if name.startswith(("HARNESS_ROUTE", "HARNESS_MENTION", "HARNESS_SECTIONS", "HARNESS_CLAIM", "NOTE_HEADER")):
            line = f"[IMP:8][harness][{name}] " + " ".join(f"{k}={v}" for k, v in facts.items())
            assert check_line(line, data["keys"], forms) == [], line


@pytest.mark.parametrize("version", ["1", "2"])
def test_a_title_only_topic_publishes_on_both_formats(monkeypatch, version):
    monkeypatch.setenv(harness_enrich.FORMAT_VARIABLE, version)
    bare = {"title": claim("Only a title", quote(1, 7), quote(2, 8))}
    run, note = run_with(monkeypatch, BASE, answer({"topics": [bare], "sections": None}))
    assert [t["title"] for t in read_note(note.encode())["header"]["topics"]] == ["Only a title"]
    assert not [f for f in run.named("HARNESS_PASS_ENDED") if f["reason"] == "render_failed"]


SEPARATORS = "  \u0085"


def test_line_separators_in_headings_and_values_publish_and_restore_exactly(monkeypatch):
    two(monkeypatch)
    body = BASE.replace("# Chapter 2", f"# Chapter{SEPARATORS}2")
    odd = f"a{SEPARATORS[:2]}b"                        # the model's own values may not hold a control (U+0085)
    fields = {"sections": None,
              "summary_points": [{"statement": claim(f"Boat{odd}.", quote(1, 3))}],
              "topics": [{**topic(f"Top{odd}", quote(1, 5), quote(2, 5)), "description": claim(f"D{odd}", quote(1, 5))}],
              "outcomes": [{"kind": claim("action", quote(3, 5)), "statement": claim(f"Do{odd}.", quote(3, 5)),
                            "actor": claim("Mara", quote(3, 5)), "due": claim("day 35", quote(3, 5))}]}
    run, note = run_with(monkeypatch, body, answer(fields))
    header = read_note(note.encode())["header"]
    assert [s["title"] for s in header["sections"]][1] == f"Chapter{SEPARATORS}2"
    assert header["summary_points"][0]["statement"] == f"Boat{odd}."
    assert header["topics"][0]["title"] == f"Top{odd}" and header["topics"][0]["description"] == f"D{odd}"
    assert header["outcomes"][0]["statement"] == f"Do{odd}."
    assert not [f for f in run.named("HARNESS_PASS_ENDED") if f["reason"] == "render_failed"]
    assert read_note(note.encode())["source"] == body.encode()


def test_more_than_three_section_keywords_are_all_kept_and_counted(monkeypatch):
    two(monkeypatch)
    rows = sections(1, 2, 3)
    rows[0]["keywords"] = [claim(f"k{i}", quote(1, i + 2)) for i in range(5)]
    run, note = run_with(monkeypatch, BASE, answer({"sections": rows}))
    assert read_note(note.encode())["header"]["sections"][0]["keywords"] == [f"k{i}" for i in range(5)]


def test_header_anchors_count_the_fragments_not_html_anchors_of_the_text(monkeypatch):
    two(monkeypatch)
    body = BASE.replace("# Chapter 2", '# Chapter 2\n\n<a id="intro"></a> <a id="two"></a>')
    run, note = run_with(monkeypatch, body, answer())
    assert run.named("NOTE_HEADER_WRITTEN")[0]["anchors"] == 3


def long_log(months=5, days=3):
    out = ["# Log\n"]
    for m in range(1, months + 1):
        out.append(f"## Month {m}\n")
        for d in range(1, days + 1):
            out.append(f"### Day {m}{d}\n")
            out.extend(f"{LINE.format(n=f'{m}{d}{i}')}\n" for i in range(6))
    return "\n".join(out)


def test_the_long_log_shape_with_a_map_that_stops_early_keeps_title_and_months_only(monkeypatch):
    two(monkeypatch)
    body = long_log()
    rows = [{"level": 1, "title": "Log", "start": "# Log"}] + [
        {"level": 2, "title": f"Month {m}", "start": f"## Month {m}"} for m in (1, 2, 3)]
    fields = {"doc_type": claim("note", LINE.format(n="111")), "summary": claim("S", LINE.format(n="112")), "sections": rows}
    run, note = run_with(monkeypatch, body, {"fields": fields})
    header = read_note(note.encode())["header"]
    assert header["section_map"] == "headings" and [s["title"] for s in header["sections"]] == ["Log"] + [
        f"Month {m}" for m in range(1, 6)]
    checked = run.named("HARNESS_SECTIONS_CHECKED")[0]
    assert checked["incomplete"] == 2 and checked["rows_cut"] == 15 and checked["map"] == "headings"


def test_the_nested_base_counts_places_in_level_2_sections(monkeypatch):
    two(monkeypatch)
    body = "# Part\n\n" + "\n".join(f"{LINE.format(n=f'0{i}')}\n" for i in range(3)) + "\n## Alpha\n\n" + "\n".join(
        f"{LINE.format(n=f'1{i}')}\n" for i in range(5)) + "\n## Beta\n\n" + "\n".join(f"{LINE.format(n=f'2{i}')}\n" for i in range(5))
    rows = [{"level": 1, "title": "Part", "start": "# Part"}, {"level": 2, "title": "Alpha", "start": "## Alpha"},
            {"level": 2, "title": "Beta", "start": "## Beta"}]
    fields = {"doc_type": claim("note", LINE.format(n="00")), "summary": claim("S", LINE.format(n="01")), "sections": rows,
              "topics": [topic("Inside Alpha", LINE.format(n="11"), LINE.format(n="12")),
                         topic("Both", LINE.format(n="13"), LINE.format(n="23"))]}
    run, note = run_with(monkeypatch, body, {"fields": fields})
    assert [t["title"] for t in read_note(note.encode())["header"]["topics"]] == ["Both"]
    assert ("t1.title", "single_section") in remarks(run)


def test_the_headings_cut_drops_the_deepest_level_over_64_and_falls_to_the_size_cut():
    rows = [{"start_byte": 0}] + [{"start_byte": 10 * (i + 1)} for i in range(80)]
    heading = {row["start_byte"]: (1 if i < 30 else 2) for i, row in enumerate(rows[1:])}
    kept, cut = hp.cut_headings(rows, (2, "x", 1, heading))
    assert kept is not None and len(kept) == 31 and cut == 50
    only = {row["start_byte"]: 1 for row in rows[1:]}
    assert hp.cut_headings(rows, (1, "x", 1, only)) == (None, len(rows))


@pytest.mark.parametrize("chars", [900, 2_000, 2_001, 4_000, 8_000, 8_001, 20_000, 30_000, 30_001, 60_000])
def test_the_size_bands_sweep_through_the_run(monkeypatch, chars):
    two(monkeypatch)
    lines = (chars // len(LINE.format(n="000"))) + 1
    body = "# Sweep\n\n" + "\n".join(LINE.format(n=f"{i:03d}") + "\n" for i in range(lines))
    body = body[:chars].rsplit("\n", 1)[0] + "\n"
    points = [{"statement": claim(f"P{i}", LINE.format(n=f"{i:03d}"))} for i in range(30)]
    fields = {"doc_type": claim("note", LINE.format(n="000")), "summary": claim("S", LINE.format(n="001")),
              "summary_points": points}
    run, note = run_with(monkeypatch, body, {"fields": fields})
    size = len(body)
    expected = hp.points_limit(size)
    assert expected == (2 if size <= 2_000 else 6 if size <= 8_000 else 12 if size <= 30_000 else 24)
    assert len(read_note(note.encode())["header"]["summary_points"]) == min(expected, 30)


def test_control_characters_and_an_apostrophe_in_a_source_heading_are_written_as_json_escapes(monkeypatch):
    two(monkeypatch)
    title = "Chapter\x1b\x7f\x80\x00\x0b 2 it's"
    run, note = run_with(monkeypatch, BASE.replace("# Chapter 2", f"# {title}"), answer({"sections": None}))
    header = read_note(note.encode())["header"]
    assert header["sections"][1]["title"] == title
    assert 'title: "Chapter\\u001b\\u007f\\u0080\\u0000\\u000b 2 it\'s"' in note
    assert not [f for f in run.named("HARNESS_PASS_ENDED") if f["reason"] == "render_failed"]


@pytest.mark.parametrize("sections", [None, {}], ids=["format 1", "format 2"])
def test_top_level_scalars_with_line_separators_read_back_unchanged(sections):
    plan = make_plan(BASE)
    odd = f"a{SEPARATORS}b"
    fields = {"doc_type": "document", "title": f"T{odd}", "author": f"A{odd}", "summary": f"S{odd}."}
    note = hv.render_note(plan, fields, "m", sections)
    header = read_note(note.encode())["header"]
    assert (header["title"], header["author"], header["summary"]) == (f"T{odd}", f"A{odd}", f"S{odd}.")
    assert read_note(note.encode())["source"] == BASE.encode()

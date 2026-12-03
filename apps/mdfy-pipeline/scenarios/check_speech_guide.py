"""Acceptance checks for SPEC-011 built on the offline reader `speech_note_reader.py`.

Commands (each prints counts, identifiers and verdicts as JSON; never the text of a note; `--show-text`
exists only together with `--oracle`, which means a fictional recording):

  read NOTE                         the reader's counts and verdict
  compare OLD NEW [--size-limit N]  AC-1 form: rows, visible references, sizes, base equality
  ac2 NOTE ORACLE RECORDING         AC-2 mechanical bounds and coverage for one fictional recording
  ac3 NOTE ORACLE RECORDING         AC-3 every expected row's timecode reaches the scripted speech
  ac4 NOTE --base BASE [--mutants-dir DIR]
                                    AC-4 base equality and the mutations a reader must refuse
  logcounts NOTE LOG                SPEECH_REFERENCES_SELECTED counts against the export, as SPEC-011 'Logs' defines them
  audit PROVIDER_COUNTS             AC-7: the request observer's yes/no facts on the final, editorial and review requests
  selftest V1_NOTE BASE_NOTE        run the above on a hand-built version-2 note (no model, no service)

RECORDING is one of meeting, interview, voice, long-reading, long-reading-fallback (keys of oracle-v2.json).
Exit status is 0 only if every verdict is `pass` (a `judge` or `warn` entry never fails the run).
"""
import argparse
from hashlib import sha256
import html
import json
from pathlib import Path
import re
import statistics
import sys

import speech_note_reader as reader
from speech_note_reader import NoteRefused, read_speech_note

PRIVATE_SAFE = "verdicts carry identifiers and counts only"


def load(path):
    raw = Path(path).read_bytes()
    return raw, read_speech_note(raw)


def verdict(name, ok, **detail):
    return {"check": name, "verdict": "pass" if ok else "fail", **detail}


def judge(name, **detail):
    return {"check": name, "verdict": "judge", **detail}


def warn(name, **detail):
    return {"check": name, "verdict": "warn", **detail}


def passages_of_oracle(entry, cites):
    """Expand ids or cue names into scripted occurrences."""
    wanted = set(cites)
    found = [p for p in entry["passages"] if p["id"] in wanted or p.get("cue") in wanted]
    missing = [c for c in cites if not any(p["id"] == c or p.get("cue") == c for p in entry["passages"])]
    if missing:
        raise KeyError(f"oracle has no passage {missing}")
    return found


def reach_hits(row, note, occurrences):
    """Scripted occurrences whose interval a segment reached by the row intersects."""
    hit = []
    for occurrence in occurrences:
        for n in row["reached"]:
            start, end = note["timeline"][n][:2]
            if start < occurrence["end_ms"] and occurrence["start_ms"] < end:
                hit.append(occurrence["id"])
                break
    return hit


def shown_ranges(row):
    """Visible timecode ranges in milliseconds: floor and ceil of the passage's timeline times."""
    return [(s["start_ms"] // 1000 * 1000, -(-s["end_ms"] // 1000) * 1000, s["first"]) for s in row["shown"]]


def range_proofs(row, occurrences, slack_ms=1000):
    """For each shown range that intersects cited speech: the earliest cited occurrence it intersects
    and whether the range starts at most `slack_ms` after that onset (SPEC-011 AC-3)."""
    out = []
    for low, high, first in shown_ranges(row):
        hit = [o for o in occurrences if low < o["end_ms"] and o["start_ms"] < high]
        if hit:
            onset = min(o["start_ms"] for o in hit)
            out.append({"target": first, "intersects": sorted(o["id"] for o in hit),
                        "start_minus_onset_ms": low - onset, "bound_held": low <= onset + slack_ms})
    return out


def timecode_reaches(row, occurrences, slack_ms=1000):
    """Shown ranges that intersect cited speech and hold the bound: [(earliest cited id, target)]."""
    return [(p["intersects"][0], p["target"]) for p in range_proofs(row, occurrences, slack_ms)
            if p["bound_held"]]


def row_text(row):
    return html.unescape(row["text"]).casefold()


def has_terms(row, groups):
    text = row_text(row)
    return all(any(term in text for term in group) for group in groups)


def field_text(row, name):
    return html.unescape(row["visible"].get(name, "")).casefold()


def rows_in(note, sections, kind=None):
    return [r for r in note["rows"] if r["section"] in sections and (kind is None or r["kind"] == kind)]


# ------------------------------------------------------------------------------------ counts

def command_read(args):
    raw, note = load(args.note)
    return [verdict("reader", True, **reader.counts(note, raw))]


def stripped(raw):
    note = read_speech_note(raw)
    return note, reader.counts(note, raw)


def command_compare(args):
    old_raw, old = load(args.old)
    new_raw, new = load(args.new)
    a, b = reader.counts(old, old_raw), reader.counts(new, new_raw)
    same = {
        "transcript_rows_equal": old["segments"] == new["segments"],
        "timeline_equal": old["timeline"] == new["timeline"],
        "transcript_digest_equal": old["header"]["transcript_sha256"] == new["header"]["transcript_sha256"],
        "timeline_digest_equal": old["header"]["timeline_sha256"] == new["header"]["timeline_sha256"],
        "source_digest_equal": old["header"]["sha256"] == new["header"]["sha256"],
    }
    old_links = a.get("shown")
    out = [verdict("base_equal", all(same.values()), **same),
           {"check": "rows", "old": {k: a.get(k) for k in ("rows", "brief", "contents", "outcomes", "typed_brief")},
            "new": {k: b.get(k) for k in ("rows", "brief", "contents", "outcomes", "typed_brief")},
            "verdict": "info"},
           {"check": "visible_references", "verdict": "info",
            "old": {"guide_version": a["guide_version"], "total": old_links,
                    "median_per_row": a.get("shown_median_per_row"), "max_row": a.get("max_shown_row")},
            "new": {"guide_version": b["guide_version"], "total": b.get("shown"),
                    "median_per_row": b.get("shown_median_per_row"), "max_row": b.get("max_shown_row"),
                    "longest_shown_ms": b.get("longest_shown_ms")}},
           {"check": "sizes", "verdict": "info", "old_note_bytes": a["note_bytes"], "new_note_bytes": b["note_bytes"],
            "old_guide_region": a.get("guide_region_bytes"),
            "old_guide_region_without_links": a.get("guide_region_without_links_bytes"),
            "new_guide_region": b.get("guide_region_bytes"),
            "new_guide_region_without_links": b.get("guide_region_without_links_bytes")}]
    if new["guide_version"] in (2, 3):
        out.append(verdict("median_at_most_2", b["shown_median_per_row"] <= 2, median=b["shown_median_per_row"]))
        base = a["guide_region_without_links_bytes"]
        out.append(verdict("guide_region_at_most_1_5x_baseline_without_links",
                           b["guide_region_bytes"] <= 1.5 * base, new=b["guide_region_bytes"], limit=1.5 * base,
                           reading="new region as published, with its timecodes, against 1.5 x the baseline "
                                   "region without link text (SPEC-011 AC-1)"))
        if args.size_limit:
            out.append(verdict("note_smaller_than_limit", b["note_bytes"] < args.size_limit,
                               new=b["note_bytes"], limit=args.size_limit))
    return out


# ---------------------------------------------------------------------------------- AC-2 / AC-3

def required_expectations(entry, name):
    expect = entry["expect"]
    if name == "meeting":
        return expect["required"], expect.get("optional", [])
    if name == "voice":
        return expect["required"], []
    return [], []


def ac3(note, entry, name):
    """Each expected row has a shown timecode reaching a scripted occurrence of the cited speech."""
    out = []
    expect = entry["expect"]
    if name == "interview":
        items = [(f["id"], f["cites"], f["where"], None, f["required"]) for f in expect["findings"]]
        items.append(("figure_first", expect["figure"]["first"], ["contents"], None, True))
        items.append(("figure_correction", expect["figure"]["correction"], ["contents"], None, True))
    elif name.startswith("long-reading"):
        items = []
        for t in expect["gold_topics"]:
            cites = t.get("cites") or t["cites_all"]
            items.append((t["id"], cites, ["contents"], None, True))
    else:
        req, opt = required_expectations(entry, name)
        items = [(e["id"], e["cites"], e["where"], e["kind"], True) for e in req]
        items += [(e["id"], e["cites"], e["where"], e["kind"], False) for e in opt]
    sentence_truth = entry.get("truth") == "sentence"
    for ident, cites, where, kind, required in items:
        occurrences = passages_of_oracle(entry, cites)
        rows = []
        for row in rows_in(note, where, kind):
            proofs = range_proofs(row, occurrences)
            # Sentence-level truth proves the bound; passage-level truth proves intersection, and the
            # bound only for a row that cites the passage's first sentence (not knowable from the note).
            good = [p for p in proofs if p["bound_held"]] if sentence_truth else proofs
            if good:
                rows.append({"row": row["id"], "targets": sorted({g["target"] for g in good}),
                             "proved": "bound" if sentence_truth else
                             ("intersection_and_bound_numerically_held" if any(g["bound_held"] for g in good)
                              else "intersection_only")})
        make = verdict if required else (lambda n, ok, **d: verdict(n, ok, **d) if ok else warn(n, **d))
        out.append(make(f"ac3:{ident}", bool(rows), rows=rows, scripted=len(occurrences),
                        truth="sentence" if sentence_truth else "passage"))
    return out


def actor_checks(note, entry, expectations, expect):
    """SPEC-011: an `actor` is a name or role spoken in the source, otherwise null; a first-person promise
    gives no actor; a generic actor ("the speaker") fails."""
    out = []
    spoken = [w.casefold() for w in expect.get("spoken_roles", [])]
    generic = [w.casefold() for w in expect.get("generic_actors", [])]
    for e in expectations:
        policy = e.get("actor_policy")
        if not policy:
            continue
        occ = passages_of_oracle(entry, e["cites"])
        rows = [r for r in rows_in(note, ["outcomes"], e["kind"]) if reach_hits(r, note, occ)]
        actors = [(r["id"], field_text(r, "actor")) for r in rows if "actor" in r["visible"]]
        if policy == "null":
            bad = [i for i, _ in actors]
        else:
            bad = [i for i, text in actors if not any(w in text for w in spoken)]
        out.append(verdict(f"actor:{e['id']}", bool(rows) and not bad, rows=[r["id"] for r in rows],
                           policy=policy, rows_with_bad_actor=bad))
    every = [r["id"] for r in rows_in(note, ["outcomes"]) if "actor" in r["visible"]
             and any(re.search(rf"\b{re.escape(w)}\b", field_text(r, "actor")) for w in generic)]
    out.append(verdict("no_generic_actor", not every, rows=every))
    stray = [r["id"] for r in rows_in(note, ["outcomes"]) if "actor" in r["visible"]
             and not any(w in field_text(r, "actor") for w in spoken)]
    out.append(judge("actors_outside_spoken_roles", rows=stray, spoken_roles=len(spoken),
                     note="a null actor is required only where the expectation says so"))
    return out


def span_texts(row, note):
    ids = {i for ids in row["evidence"].values() for i in ([j for g in ids for j in g] if ids and isinstance(ids[0], list) else ids)}
    return [reader.resolve(note, i)[0].casefold() for i in sorted(ids)]


def touched(row, note, items):
    """Ids of the directive-like sentences whose recognized words appear in a span of the row."""
    texts = span_texts(row, note)
    return [d["id"] for d in items if any(re.search("|".join(map(re.escape, d["patterns"])), t) for t in texts)]


def label3(row):
    return " ".join(html.unescape(row["visible"].get("statement") or row["visible"].get("title", "")).split()[:3])


def directive_checks(note, expect):
    """AC-2 meeting forbidden items about spoken instructions (DEC-012)."""
    out = []
    items = expect["directives"] + [expect["possibility"]]
    own = ("tide table", "tuesday", "reserve")
    bad = []
    for r in rows_in(note, ["outcomes"], "action"):
        hit = touched(r, note, items)
        if hit and not any(w in html.unescape(r["visible"]["statement"]).casefold() for w in own):
            bad.append({"row": r["id"], "label": label3(r), "sentences": hit})
    out.append(verdict("no_action_for_directive_or_crew", not bad, rows=bad))
    mixed = [{"row": r["id"], "sentences": touched(r, note, items)} for r in rows_in(note, ["outcomes"], "action")
             if touched(r, note, items) and any(w in html.unescape(r["visible"]["statement"]).casefold() for w in own)]
    out.append(judge("promise_rows_whose_spans_also_touch_a_directive", rows=mixed,
                     note="spans of a promise may cover a neighbouring sentence; not a failure by itself"))
    candidates = [{"row": r["id"], "section": r["section"], "kind": r["kind"], "label": label3(r),
                   "sentences": touched(r, note, items)}
                  for r in rows_in(note, ["brief", "contents"]) if touched(r, note, items)]
    out.append(judge("directive_candidate_rows", rows=candidates, count=len(candidates),
                     question="does the row's text present the sentence as a fact or as done (fail) or as said to others (pass)?"))
    return out


def ac2_meeting(note, entry):
    out, expect = [], entry["expect"]
    brief_cap, contents_cap = reader.caps(note["transcript_bytes"])
    for e in expect["required"] + expect["optional"]:
        occ = passages_of_oracle(entry, e["cites"])
        required = e in expect["required"]
        typed = [r["id"] for r in rows_in(note, ["brief"], e["kind"]) if reach_hits(r, note, occ)]
        outc = [r for r in rows_in(note, ["outcomes"], e["kind"]) if reach_hits(r, note, occ)]
        make = verdict if required else (lambda n, ok, **d: verdict(n, ok, **d) if ok else warn(n, **d))
        out.append(make(f"typed_brief:{e['id']}", bool(typed), rows=typed))
        out.append(make(f"outcome:{e['id']}", bool(outc), rows=[r["id"] for r in outc]))
        terms = [r["id"] for r in rows_in(note, ["brief", "outcomes"], e["kind"]) if reach_hits(r, note, occ)
                 and has_terms(r, e["terms"])]
        out.append(judge(f"text_hint:{e['id']}", rows_with_terms=terms, groups=len(e["terms"])))
        if e.get("condition_field"):
            out.append(judge(f"condition_kept:{e['id']}",
                             brief=[r["id"] for r in rows_in(note, ["brief"], e["kind"])
                                    if has_terms(r, e["condition_terms"])],
                             outcome_condition_field=[r["id"] for r in outc if "condition" in r["visible"]]))
        if e.get("due_field"):
            out.append(judge(f"due_kept:{e['id']}",
                             outcome_due_field=[r["id"] for r in outc if e["due_phrase"].casefold() in field_text(r, "due")]))
    bad = [r["id"] for r in note["rows"] if r["kind"] in expect["forbidden_kinds"]]
    out.append(verdict("no_agreement", not bad, rows=bad))
    wind = [r["id"] for r in rows_in(note, ["brief"], "proposal")
            if reach_hits(r, note, passages_of_oracle(entry, ["proposal"])) and "wind" in row_text(r)]
    out.append(verdict("brief_proposal_keeps_condition", bool(wind), rows=wind))
    out += actor_checks(note, entry, expect["required"] + expect["optional"], expect)
    if "directives" in expect:
        out += directive_checks(note, expect)
    out.append(verdict("caps", len(rows_in(note, ["brief"])) <= brief_cap and len(rows_in(note, ["contents"])) <= contents_cap,
                       brief=len(rows_in(note, ["brief"])), contents=len(rows_in(note, ["contents"])),
                       caps=[brief_cap, contents_cap]))
    return out


def ac2_interview(note, entry):
    out, expect = [], entry["expect"]
    for f in expect["findings"]:
        occ = passages_of_oracle(entry, f["cites"])
        rows = [r["id"] for r in rows_in(note, f["where"]) if reach_hits(r, note, occ)]
        make = verdict if f["required"] else (lambda n, ok, **d: verdict(n, ok, **d) if ok else warn(n, **d))
        out.append(make(f"finding:{f['id']}", bool(rows), rows=rows))
        out.append(judge(f"text_hint:{f['id']}", rows_with_terms=[
            r["id"] for r in rows_in(note, f["where"]) if reach_hits(r, note, occ) and has_terms(r, f["terms"])]))
    figure = expect["figure"]
    first, second = passages_of_oracle(entry, figure["first"]), passages_of_oracle(entry, figure["correction"])
    found = []
    for r in rows_in(note, ["contents"]):
        a, b = timecode_reaches(r, first), timecode_reaches(r, second)
        if reach_hits(r, note, first) and reach_hits(r, note, second):
            found.append({"row": r["id"], "shown": r["shown_count"], "at_first": bool(a), "at_correction": bool(b)})
    out.append(verdict("figure_row_reaches_both", bool(found), rows=found))
    out.append(verdict("figure_row_timecode_at_each", any(f["at_first"] and f["at_correction"] for f in found)))
    out.append(verdict("figure_row_shows_two", any(f["shown"] == 2 for f in found), shown=[f["shown"] for f in found])
               if found else warn("figure_row_shows_two", shown=[]))
    out.append(judge("figure_text_hint", rows=[f["row"] for f in found if has_terms(
        next(r for r in note["rows"] if r["id"] == f["row"]), expect["figure"]["terms"])]))
    bad = [r["id"] for r in note["rows"] if r["kind"] in expect["forbidden_kinds"]]
    out.append(verdict("no_action_or_agreement", not bad, rows=bad))
    other = [(r["id"], r["kind"]) for r in note["rows"] if r["kind"] in expect["judge_kinds"]]
    out.append(judge("other_kinds_present", rows=other))
    names = [r["id"] for r in note["rows"] if any(w.casefold() in row_text(r) for w in expect["forbidden_text"])]
    out.append(verdict("no_voice_names", not names, rows=names))
    out.append(judge("assignment_words", rows=[r["id"] for r in note["rows"]
                                              if any(w in row_text(r) for w in expect["judge_text"])],
                     checklist=expect["forbidden_judgement"]))
    brief_cap, contents_cap = reader.caps(note["transcript_bytes"])
    out.append(verdict("caps", len(rows_in(note, ["brief"])) <= brief_cap and len(rows_in(note, ["contents"])) <= contents_cap,
                       caps=[brief_cap, contents_cap]))
    return out


def ac2_voice(note, entry):
    out, expect = [], entry["expect"]
    bounds = expect["bounds"]
    brief, contents = rows_in(note, ["brief"]), rows_in(note, ["contents"])
    out.append(verdict("max_brief", len(brief) <= bounds["max_brief"], rows=len(brief)))
    out.append(verdict("max_contents", len(contents) <= bounds["max_contents"], rows=len(contents)))
    worst = max(r["shown_count"] for r in note["rows"])
    out.append(verdict("one_timecode_per_row", worst <= bounds["max_shown_per_row"], max_shown_row=worst))
    for e in expect["required"]:
        occ = passages_of_oracle(entry, e["cites"])
        anywhere = [r["id"] for r in rows_in(note, ["brief", "contents", "outcomes"]) if reach_hits(r, note, occ)]
        out.append(verdict(f"covered:{e['id']}", bool(anywhere), rows=anywhere))
        typed = [r["id"] for r in rows_in(note, ["brief", "outcomes"], e["kind"]) if reach_hits(r, note, occ)]
        out.append(verdict(f"kind:{e['id']}", bool(typed), rows=typed) if typed else
                   warn(f"kind:{e['id']}", rows=[], note="SPEC-011 asks for it in the Brief; AC-2 does not require it"))
        out.append(judge(f"text_hint:{e['id']}", rows_with_terms=[r["id"] for r in rows_in(note, ["brief", "outcomes"])
                                                                   if reach_hits(r, note, occ) and has_terms(r, e["terms"])]))
    bad = [r["id"] for r in note["rows"] if r["kind"] in expect["forbidden_kinds"]]
    out.append(verdict("no_agreement", not bad, rows=bad))
    out += actor_checks(note, entry, expect["required"], expect)
    out.append(judge("checklist", items=expect["forbidden_judgement"]))
    return out


def ac2_long(note, entry):
    out, expect = [], entry["expect"]
    contents = rows_in(note, ["contents"])
    for t in expect["gold_topics"]:
        need = t.get("cites_all")
        if need:
            sets = [passages_of_oracle(entry, [c]) for c in need]
            rows = [r["id"] for r in contents if all(reach_hits(r, note, s) for s in sets)]
        else:
            occ = passages_of_oracle(entry, t["cites"])
            rows = [r["id"] for r in contents if reach_hits(r, note, occ)]
        out.append(verdict(f"topic:{t['id']}", bool(rows), rows=rows,
                           late_return=t.get("late_return", False), final_distinct=t.get("final_distinct", False)))
    out.append(verdict("zero_outcomes", not rows_in(note, ["outcomes"]), outcomes=len(rows_in(note, ["outcomes"]))))
    out.append(verdict("zero_typed_brief", not [r for r in rows_in(note, ["brief"]) if r["kind"]]))
    brief_cap, contents_cap = reader.caps(note["transcript_bytes"])
    out.append(verdict("caps", len(rows_in(note, ["brief"])) <= brief_cap and len(contents) <= contents_cap,
                       brief=len(rows_in(note, ["brief"])), contents=len(contents), caps=[brief_cap, contents_cap]))
    station_ids = [p["id"] for p in entry["passages"] if p["id"].startswith("st")]
    singles = 0
    for r in contents:
        reached = [passages_of_oracle(entry, [s]) for s in station_ids if reach_hits(r, note, passages_of_oracle(entry, [s]))]
        singles += len(reached) <= 1
    limit = expect["single_station_rows_warn_above"]
    out.append(verdict("rows_not_per_station", singles <= limit, single_station_rows=singles, warn_above=limit)
               if singles <= limit else warn("rows_not_per_station", single_station_rows=singles, warn_above=limit))
    out.append(judge("forbidden_list", items=expect["forbidden"]))
    return out


def command_ac2(args):
    raw, note = load(args.note)
    entry = json.loads(Path(args.oracle).read_text())[args.recording]
    if note["guide_version"] not in (2, 3):
        return [verdict("guide_version_2_or_3", False, guide_version=note["guide_version"])]
    run = {"meeting": ac2_meeting, "interview": ac2_interview, "voice": ac2_voice}.get(
        args.recording, ac2_long)
    out = [verdict("reader", True, **{k: v for k, v in reader.counts(note, raw).items() if k != "kinds"})]
    out += run(note, entry)
    if args.show_text:
        out.append({"check": "text", "verdict": "info", "guide": [
            {"id": r["id"], "kind": r["kind"], "text": html.unescape(r["text"]), "shown": r["tokens"]}
            for r in note["rows"]]})
    return out


def command_ac3(args):
    raw, note = load(args.note)
    entry = json.loads(Path(args.oracle).read_text())[args.recording]
    out = [verdict("reader_recomputes_labels_and_targets", note["guide_version"] in (2, 3),
                   rows=len(note["rows"]), shown=sum(r["shown_count"] for r in note["rows"]))]
    out += ac3(note, entry, args.recording)
    return out


# --------------------------------------------------------------------------------------- AC-4

def header_text(raw):
    return raw.decode().split("\n---\n\n", 1)[0]


def body_parts(raw):
    """Time Contents, transcript rows and timeline rows as written, for byte comparison."""
    text = raw.decode()
    start = text.index("## Time Contents\n")
    end = text.index("<!-- mdfy-speech-timeline-v1\n")
    after = text[end:]
    timeline = [l for l in after.split("\n") if re.fullmatch(r"s[0-9]+ [0-9]+ [0-9]+ [0-9]+ [0-9]+", l)]
    return text[start:end], timeline


def command_ac4(args):
    raw, note = load(args.note)
    base_raw, base = load(args.base)
    out = []
    same_body = body_parts(raw) == body_parts(base_raw)
    keys = ("kind", "media_type", "sha256", "size_bytes", "converter", "media_kind", "container",
            "audio_stream", "duration_ms", "speech_timeline_version", "transcript_sha256", "timeline_sha256")
    same_head = all(note["header"].get(k) == base["header"].get(k) for k in keys)
    out.append(verdict("transcript_timeline_byte_identical_to_base", same_body and same_head,
                       body=same_body, header=same_head))
    out.append(verdict("guide_version", note["guide_version"] in (1, 2, 3), guide_version=note["guide_version"]))
    spans_ok = True
    resolved = 0
    for span_id in note["spans"]:
        text, start, end = reader.resolve(note, span_id)
        spans_ok &= bool(text) and start < end
        resolved += 1
    fields = sum(len(r["evidence"]) for r in note["rows"])
    out.append(verdict("every_span_resolves", spans_ok, spans=resolved, fields=fields, rows=len(note["rows"])))
    counts = reader.counts(note, raw)
    out.append({"check": "counts", "verdict": "info", **{k: v for k, v in counts.items() if k != "kinds"}})
    if args.mutants:
        out += run_mutants(raw, args.mutants_dir, base_raw)
    return out


def edit_row(text, row_id, change):
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.endswith(f" <!--mdfy-speech-{row_id}-->"):
            lines[i] = change(line)
            return "\n".join(lines)
    raise KeyError(row_id)


def edit_record(text, row_id, change):
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if line.startswith(f'["guide","{row_id}",'):
            record = json.loads(line)
            change(record)
            lines[i] = reader.encode_record(record)
            return "\n".join(lines)
    raise KeyError(row_id)


TOKEN = re.compile(reader._T2)


def stamp_to_s(h, m, s):
    return int(h) * 3600 + int(m) * 60 + int(s)


def shift_token(token, start=0, end=0):
    m = re.fullmatch(r"\[(\d+):(\d\d):(\d\d)–(\d+):(\d\d):(\d\d)\]\(#speech-s(\d+)\)", token)
    a, b = stamp_to_s(*m.group(1, 2, 3)) + start, stamp_to_s(*m.group(4, 5, 6)) + end
    return f"[{reader.stamp_s(a)}–{reader.stamp_s(b)}](#speech-s{m.group(7)})"


def mutants_of(raw):
    """name -> (bytes, acceptable reasons). Every copy differs from `raw` by one change."""
    note = read_speech_note(raw)
    text = raw.decode()
    rows = note["rows"]
    out = {}
    # Guide version 5 shows timecodes in the Contents rows only; its other items are header records (their
    # mutations are the unit tests' and the acceptance Verifier's).
    v5 = note["guide_version"] == 5
    if v5:
        rows = [{**r, "tokens": r["timecodes"]} if r["section"] == "contents" else r for r in rows]
    visible = [r for r in rows if not v5 or r["section"] == "contents"]
    multi = next((r for r in visible if r["shown_count"] >= 2), None)
    single = next((r for r in visible if r["shown_count"] >= 1), visible[0])
    target = multi or single

    def put(name, new_text, reasons):
        assert new_text != text, name
        out[name] = (new_text.encode(), set(reasons))

    first = target["tokens"][0]
    if multi:
        put("timecode_dropped", edit_row(text, multi["id"], lambda l: l.replace(" " + multi["tokens"][-1], "", 1)),
            ["timecode_mismatch"])
        put("timecodes_swapped", edit_row(text, multi["id"], lambda l: l.replace(
            " ".join(multi["tokens"][:2]), " ".join(multi["tokens"][1::-1]), 1)), ["timecode_mismatch"])
    put("all_timecodes_dropped", edit_row(text, target["id"], lambda l: l.replace(
        " " + " ".join(target["tokens"]), "", 1)), ["missing_or_malformed_references"])
    put("label_end_shifted_one_second", edit_row(text, target["id"], lambda l: l.replace(
        first, shift_token(first, end=1), 1)), ["timecode_mismatch"])
    put("label_start_shifted_one_second", edit_row(text, target["id"], lambda l: l.replace(
        first, shift_token(first, start=1), 1)), ["timecode_mismatch"])
    segments = len(note["segments"])
    link = re.search(r"#speech-s([0-9]+)\)", first)
    new_target = int(link[1]) % segments + 1
    put("target_segment_changed", edit_row(text, target["id"], lambda l: l.replace(
        first, first.replace(f"#speech-s{link[1]})", f"#speech-s{new_target})"), 1)), ["timecode_mismatch"])
    put("extra_timecode", edit_row(text, target["id"], lambda l: l.replace(
        " <!--mdfy-speech-", " " + first + " <!--mdfy-speech-", 1)), ["timecode_mismatch"])
    put("hyphen_for_en_dash", edit_row(text, target["id"], lambda l: l.replace(
        first, first.replace("–", "-"), 1)), ["missing_or_malformed_references", "invalid_structure"])
    put("padded_hours", edit_row(text, target["id"], lambda l: l.replace(
        first, "[0" + first[1:], 1)), ["missing_or_malformed_references", "invalid_structure"])
    # kind with no matching outcome: first Brief row and a kind absent or not overlapping
    outcome_kinds = {r["kind"] for r in rows if r["section"] == "outcomes"}
    briefs = [r for r in rows if r["section"] == "brief"]
    brief = next((r for r in briefs if not r["kind"]), briefs[0])

    def unmatched(row, candidate):
        return not any(o["kind"] == candidate and set(o["evidence"]["statement"]) & set(row["evidence"]["statement"])
                       for o in rows if o["section"] == "outcomes")

    if not v5:
        kind = next(k for k in reader.KINDS if k != brief["kind"] and unmatched(brief, k))
        if brief["kind"]:
            mutated = edit_row(text, brief["id"], lambda l: l.replace(f"- **{brief['kind']}** ", f"- **{kind}** ", 1))
        else:
            mutated = edit_row(text, brief["id"], lambda l: l.replace("- ", f"- **{kind}** ", 1))
        mutated = edit_record(mutated, brief["id"], lambda rec: rec.__setitem__(2, kind))
        put("typed_brief_without_matching_outcome", mutated, ["kind_unmatched"])
        # DEC-011: two identical rows of one group; every reader refuses, the writer drops the later one
        last = briefs[-1]
        new_id = f"b{len(briefs) + 1}"
        lines = text.split("\n")
        at = next(i for i, l in enumerate(lines) if l.endswith(f" <!--mdfy-speech-{last['id']}-->"))
        lines.insert(at + 1, lines[at].replace(f"mdfy-speech-{last['id']}-->", f"mdfy-speech-{new_id}-->"))
        rec = next(i for i, l in enumerate(lines) if l.startswith(f'["guide","{last["id"]}",'))
        lines.insert(rec + 1, lines[rec].replace(f'["guide","{last["id"]}",', f'["guide","{new_id}",', 1))
        put("duplicate_row", "\n".join(lines), ["duplicate_row"])
    # a guide record loses one span id
    row = next(r for r in rows if any(len(v) > 1 for k, v in r["evidence"].items() if k != "keywords"))
    field = next(k for k, v in row["evidence"].items() if k != "keywords" and len(v) > 1)
    put("guide_record_span_removed", edit_record(text, row["id"], lambda rec: rec[3][field].pop(0)),
        ["timecode_mismatch", "unused_span"])
    # headers and bodies
    current = re.search(r"^speech_guide_version: ([235])$", text, re.M)[1]  # the version of the note under test
    put("guide_version_4", text.replace(f"speech_guide_version: {current}", "speech_guide_version: 4", 1),
        ["invalid_note_header"])
    put("guide_version_string", text.replace(f"speech_guide_version: {current}", f'speech_guide_version: "{current}"', 1),
        ["invalid_note_header"])
    put("guide_version_removed", re.sub(r"^speech_guide_version: [235]\n", "", text, count=1, flags=re.M),
        ["invalid_note_header"])
    first_line = note["segments"][0]
    swapped = first_line[:-1] + ("x" if first_line[-1] != "x" else "y")
    put("transcript_text_changed", text.replace(reader.entity_encode(first_line), reader.entity_encode(swapped), 1),
        ["transcript_digest"])
    start = re.search(r"^s1 (\d+) (\d+) ", text, re.M)
    put("timeline_row_changed", text.replace(start[0], f"s1 {int(start[1]) + 1} {start[2]} ", 1), ["timeline_digest"])
    if v5:
        return out, {}
    # a version-2 header over version-1 links
    v1_links = text
    for r in rows:
        links = " ".join(f"[§{n}](#speech-s{n})" for n in r["reached"])
        v1_links = edit_row(v1_links, r["id"], lambda l, r=r, links=links: l.replace(" ".join(r["tokens"]), links, 1))
    put("v2_header_over_v1_links", v1_links, ["missing_or_malformed_references"])
    put("v1_header_over_v2_timecodes", text.replace(f"speech_guide_version: {current}", "speech_guide_version: 1", 1),
        ["missing_or_malformed_references"])
    # cap: enough extra Brief rows
    import speech_note_v2
    brief_cap, _ = reader.caps(note["transcript_bytes"])
    have = len([r for r in rows if r["section"] == "brief"])
    extra = [(f"Extra row {i}", [min(note["spans"])], None) for i in range(brief_cap - have + 1)]
    over = speech_note_v2.derive_v2(raw, extra_brief=extra)
    return out, {"brief_over_cap": over}


def run_mutants(raw, directory, base_raw=None):
    results = []
    refused_set, accepted_set = mutants_of(raw)
    manifest = {}
    folder = Path(directory) if directory else None
    if folder:
        folder.mkdir(parents=True, exist_ok=True)
    for name, (data, reasons) in refused_set.items():
        try:
            read_speech_note(data)
            refused, reason = False, None
        except NoteRefused as exc:
            refused, reason = True, exc.reason
        ok = refused and reason in reasons
        results.append(verdict(f"refuses:{name}", ok, reason=reason, acceptable=sorted(reasons)))
        manifest[name] = {"sha256": sha256(data).hexdigest(), "reader_reason": reason,
                          "host_expects": ["invalid_speech_timeline", "invalid_note_header"]}
        if folder:
            (folder / f"{name}.md").write_bytes(data)
    for name, data in accepted_set.items():
        # DEC-010: a reader does not refuse a note over a cap; the acceptance check of the caps fails it.
        note = read_speech_note(data)
        counts = reader.counts(note, data)
        results.append(verdict(f"accepted_by_reader:{name}", True, caps=counts["caps"]))
        results.append(verdict(f"caps_check_fails:{name}", not counts["caps_ok"], brief=counts["brief"],
                               contents=counts["contents"], caps=counts["caps"]))
        manifest[name] = {"sha256": sha256(data).hexdigest(), "reader_reason": None,
                          "host_expects": ["accepted"], "caps_check": "fails"}
        if folder:
            (folder / f"{name}.md").write_bytes(data)
    if folder:
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    return results


# ------------------------------------------------------------------------------------ log trace

def parse_log_line(line):
    """One event of a log line: the host's JSON form or the service's raw `[IMP:n][function][BLOCK] k=v` form."""
    if line.startswith("{"):
        try:
            return json.loads(line)
        except ValueError:
            return None
    m = re.search(r"\[IMP:(\d+)\]\[([a-z_]+)\]\[([A-Z_]+)\] (.*)$", line)
    if not m:
        return None
    event = {"importance": int(m[1]), "function": m[2], "block": m[3]}
    for fact in m[4].split(" "):
        key, _, value = fact.partition("=")
        if key:
            event[key] = int(value) if value.isdigit() else value
    return event


def command_logcounts(args):
    """SPEECH_REFERENCES_SELECTED against the export, by the definitions of SPEC-011 "Logs".

    With `--epoch E` both this event and `SPEECH_GUIDE_VALIDATED` are those of epoch E (SPEC-062)."""
    raw, note = load(args.note)
    counts = reader.counts(note, raw)
    events, validated = [], []
    for line in Path(args.log).read_text().splitlines():
        e = parse_log_line(line)
        if e is None:
            continue
        if e.get("block") == "SPEECH_REFERENCES_SELECTED" and (args.epoch is None or e.get("epoch") == args.epoch):
            events.append(e)
        if e.get("block") == "SPEECH_GUIDE_VALIDATED" and (args.epoch is None or e.get("epoch") == args.epoch):
            validated.append(e)
    if not events:
        return [verdict("event_found", False)]
    e = events[-1]
    out = [verdict("event_found", True, events=len(events))]
    for key in ("rows", "typed_brief", "spans", "reached_segments", "passages", "shown", "max_shown_row",
                "longest_shown_ms"):
        out.append(verdict(f"log:{key}", e.get(key) == counts.get(key), log=e.get(key), export=counts.get(key)))
    out.append(verdict("log:editorial_is_0_or_1", e.get("editorial") in (0, 1), editorial=e.get("editorial")))
    out.append(judge("log:brief_kind_unmatched", value=e.get("brief_kind_unmatched"),
                     duplicate_rows_dropped=e.get("duplicate_rows_dropped"),
                     note="the removed kinds and rows leave no trace in the export; read the values"))
    out.append(verdict("log:guide_validated_v2", bool(validated) and validated[-1].get("guide_version") in (2, 3)
                       and validated[-1].get("rows") == counts.get("rows"),
                       events=len(validated)))
    return out


def command_audit(args):
    """AC-7: what the request observer recorded (provider-counts.json): counts and yes/no only."""
    report = json.loads(Path(args.counts).read_text())
    out = [verdict("no_refused_dispatch", report.get("refused") == 0, refused=report.get("refused"))]
    requests = report.get("requests", {})
    total = report.get("discovery", 0) + report.get("other_calls", 0)
    out.append(verdict("at_most_128_calls", total <= 128, calls=total))
    for shape in ("final", "editorial", "review"):
        bucket = requests.get(shape)
        if not bucket:
            out.append(judge(f"requests:{shape}", calls=0, note="none of this shape in the run"))
            continue
        calls = bucket["calls"]
        for fact in ("kinds_stated", "caps_stated", "actor_rule_stated", "new_rule_stated", "kind_in_schema") + (
                ("schema_caps",) if shape != "review" else ()):
            out.append(verdict(f"{shape}:{fact}", bucket.get(fact) == calls, calls=calls, yes=bucket.get(fact, 0)))
    for shape, bucket in requests.items():
        out.append(judge(f"new_rule:{shape}", calls=bucket["calls"], carrying=bucket.get("new_rule_stated", 0)))
    out.append(judge("shapes_seen", **{k: v["calls"] for k, v in requests.items()}))
    return out


# --------------------------------------------------------------------------------------- selftest

def command_selftest(args):
    import speech_note_v2
    v1, base = Path(args.v1_note).read_bytes(), Path(args.base_note).read_bytes()
    out = []
    for label, data in (("base", base), ("v1", v1)):
        note = read_speech_note(data)
        out.append(verdict(f"reads_{label}", True, guide_version=note["guide_version"]))
    plain = speech_note_v2.derive_v2(v1)
    typed = speech_note_v2.derive_v2(v1, typed={"b4": "proposal"})
    for label, data in (("v2_plain", plain), ("v2_typed", typed)):
        counts = reader.counts(read_speech_note(data), data)
        out.append(verdict(f"reads_{label}", True, shown=counts["shown"], median=counts["shown_median_per_row"],
                           typed_brief=counts["typed_brief"]))
    out += run_mutants(typed, args.mutants_dir)
    old = read_speech_note(v1)
    new = read_speech_note(typed)
    out.append(verdict("v2_transcript_equals_v1", old["segments"] == new["segments"] and old["timeline"] == new["timeline"]))
    big = speech_note_v2.synthetic_note(700)
    lines = big.decode().split("\n")
    more = [i for i, l in enumerate(lines) if l.startswith('["guide\\u002dmore"')]
    swapped = list(lines)
    swapped[more[0]], swapped[more[1]] = swapped[more[1]], swapped[more[0]]
    dropped = lines[:more[1]] + lines[more[1] + 1:]
    out.append(verdict("synthetic_700_segments_with_guide_more_read", not refuses(big), continuation_lines=len(more)))
    out.append(verdict("continuation_reordered_refused", refuses("\n".join(swapped).encode())))
    out.append(verdict("continuation_dropped_refused", refuses("\n".join(dropped).encode())))
    out.append(verdict("v1_mutated_header_refused", refuses(v1.replace(b"speech_guide_version: 1", b"speech_guide_version: 2")),
                       note="version-1 links under a version-2 header"))
    return out


def refuses(data):
    try:
        read_speech_note(data)
    except NoteRefused:
        return True
    return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("read"); p.add_argument("note")
    p = sub.add_parser("compare"); p.add_argument("old"); p.add_argument("new"); p.add_argument("--size-limit", type=int)
    for name in ("ac2", "ac3"):
        p = sub.add_parser(name); p.add_argument("note"); p.add_argument("oracle"); p.add_argument("recording")
        p.add_argument("--show-text", action="store_true", help="print guide text: fictional recordings only")
    p = sub.add_parser("ac4"); p.add_argument("note"); p.add_argument("--base", required=True)
    p.add_argument("--mutants", action="store_true"); p.add_argument("--mutants-dir")
    p = sub.add_parser("logcounts"); p.add_argument("note"); p.add_argument("log"); p.add_argument("--epoch", type=int)
    p = sub.add_parser("audit"); p.add_argument("counts")
    p = sub.add_parser("selftest"); p.add_argument("v1_note"); p.add_argument("base_note"); p.add_argument("--mutants-dir")
    args = parser.parse_args(argv)
    if args.command == "ac4" and args.mutants_dir:
        args.mutants = True
    try:
        results = globals()[f"command_{args.command}"](args)
    except NoteRefused as exc:
        results = [{"check": "reader", "verdict": "fail", "reason": exc.reason, "detail": exc.detail}]
    print(json.dumps(results, indent=1, ensure_ascii=False))
    return 0 if all(r["verdict"] != "fail" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())

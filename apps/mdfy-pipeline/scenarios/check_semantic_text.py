"""Exercise the real watched folder and independently inspect v3 text notes."""

import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

from service_env import clean_environment
import re
import socket
import sqlite3

from markdown_it import MarkdownIt
import yaml

from check_host_pipeline import MODEL_VARIABLES, Host, until
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose
from compact_note_reader import encode, read_note
from semantic_text_fixtures import CASES, LONG, LONG_OPEN, LONG_RETURN, Case


def digest(data):
    return sha256(data).hexdigest()


def verify_v2_note(case, note, model):
    markdown = note["markdown"]
    assert markdown.startswith("---\n")
    yaml_block, marked = markdown[4:].split("\n---\n\n", 1)
    header = yaml.safe_load(yaml_block)
    assert note["header"] == header
    assert header["kind"] == "text" and header["sha256"] == digest(case.raw)
    assert header["size_bytes"] == len(case.raw) and header["enriched_by"] == model
    assert header["evidence_version"] == 1 and header["section_map_version"] == 2
    assert header["summary"] and header["topic"] and header["doc_type"]
    assert "section_toc" not in header
    unmarked = (case.front + case.body).encode()
    eligible_start = len(case.front.encode())
    assert header["unmarked_body_sha256"] == digest(unmarked)
    catalog = header["fragment_map"]
    assert catalog
    cursor = 0
    # Active marker HTML is read from Markdown tokens rather than from the source fixture.
    md = MarkdownIt("commonmark", {"html": True}).enable("table")
    tokens = md.parse(marked)
    html = [token.content for token in tokens if token.type == "html_block"]
    html.extend("".join(child.content for child in token.children)
                for token in tokens if token.type == "inline" and token.children
                and all(child.type == "html_inline" for child in token.children))
    marked_bytes = marked.encode()
    remaining = None
    navigation = None
    counts = {"claims": 0, "evidence": 0, "concepts": 0, "mentions": 0, "time_cues": 0}

    def evidence(row, expected_fragment=None):
        fragment_id = row.get("fragment_id", expected_fragment)
        assert fragment_id and (expected_fragment is None or fragment_id == expected_fragment)
        assert row["source"] == "native" and "page" not in row
        fragment = catalog[fragment_id]
        start, end = row["start_byte"], row["end_byte"]
        assert max(fragment["start_byte"], eligible_start) <= start < end <= fragment["end_byte"]
        assert row["quote"].encode() == unmarked[start:end]
        counts["evidence"] += 1
        return fragment_id

    def links(record, allowed=None):
        rows = record["evidence"]
        assert isinstance(rows, list) and rows
        resolved = {evidence(row) for row in rows}
        assert allowed is None or resolved <= allowed
        return resolved

    for fragment_id, fragment in catalog.items():
        anchor = fragment["anchor"]
        assert anchor == f"#{fragment_id}" and re.fullmatch(r"[a-zA-Z0-9_-]+", fragment_id)
        opening = re.compile(rb'<a id="' + fragment_id.encode()
                             + rb'"></a><!--mdfy:([a-z-]+):' + fragment_id.encode() + rb'-->')
        matching = [content for content in html if opening.search(content.encode())]
        assert len(matching) == 1, fragment_id
        match = opening.search(marked_bytes)
        assert match and len(opening.findall(marked_bytes)) == 1
        if remaining is None:
            assert marked_bytes[:match.start()].endswith(b"\n\n")
            navigation = marked_bytes[:match.start()].decode()
            remaining = match.start() - 2
        assert marked_bytes[remaining:match.start()] == b"\n\n"
        assert marked_bytes[match.end():match.end() + 2] == b"\n\n"
        closing_marker = b"<!--/mdfy:" + match[1] + b":" + fragment_id.encode() + b"-->"
        assert sum(closing_marker in content.encode() for content in html) == 1
        start, end = fragment["start_byte"], fragment["end_byte"]
        assert start == cursor < end
        source_start = match.end() + 2
        source_end = source_start + end - start
        assert marked_bytes[source_start:source_end] == unmarked[start:end]
        suffix = b"\n\n" + closing_marker + b"\n\n"
        assert marked_bytes[source_end:source_end + len(suffix)] == suffix
        remaining = source_end + len(suffix)
        cursor = end
        assert "first_page" not in fragment and "last_page" not in fragment
        assert fragment["eligible_bytes"] == max(0, end - max(start, eligible_start))
        assert fragment["local_bytes"] == end - start - fragment["eligible_bytes"]
        for claim in fragment["claims"]:
            evidence(claim["evidence"], fragment_id)
            counts["claims"] += 1
        for concept in fragment.get("concepts", []):
            assert concept["label"].strip()
            records = concept["evidence"]
            for row in records if isinstance(records, list) else [records]:
                evidence(row, fragment_id)
            counts["concepts"] += 1
        for mention in fragment.get("mentions", []):
            evidence(mention.get("evidence", mention), fragment_id)
            counts["mentions"] += 1
        for cue in fragment.get("time_cues", []):
            for row in cue["evidence"]:
                evidence(row, fragment_id)
                assert cue["literal"] in row["quote"]
            counts["time_cues"] += 1
    assert remaining == len(marked_bytes) and cursor == len(unmarked)
    order = {key: i for i, key in enumerate(catalog)}
    chapter_ids = set()
    first = -1
    assert header["chapters"] and header["synthesis"]["overview"]
    nav_tokens = md.parse(navigation)
    headings = [nav_tokens[pos + 1].content for pos, token in enumerate(nav_tokens) if token.type == "heading_open"]
    assert headings == ["Contents", "Synthesis"] + (["Outcomes"] if header["synthesis"].get("outcomes") else [])
    assert all(re.fullmatch(r"<!--/?mdfy:toc:[a-z0-9-]+-->\n?", token.content)
               for token in nav_tokens if token.type == "html_block")
    contents_end = next(pos for pos, token in enumerate(nav_tokens) if token.type == "ordered_list_close")
    contents_rows = [token for token in nav_tokens[:contents_end] if token.type == "inline" and token.children
                     and token.level >= 3]
    assert len(contents_rows) == len(header["chapters"])
    visible_links = [child.attrGet("href") for token in nav_tokens for child in token.children or []
                     if child.type == "link_open"]
    assert visible_links and all(link in {record["anchor"] for record in catalog.values()} for link in visible_links)
    assert not any(child.type == "image" for token in nav_tokens for child in token.children or [])
    for chapter, row in zip(header["chapters"], contents_rows, strict=True):
        assert chapter["id"] not in chapter_ids and chapter["title"] and chapter["summary"]
        chapter_ids.add(chapter["id"])
        fragments = chapter["fragment_ids"]
        assert fragments == sorted(set(fragments), key=order.__getitem__) and order[fragments[0]] >= first
        first = order[fragments[0]]
        row_links = {child.attrGet("href") for child in row.children if child.type == "link_open"}
        assert row_links == {catalog[key]["anchor"] for key in fragments}
        links(chapter, set(fragments))
        for concept in chapter.get("concepts", []):
            assert concept["label"].strip()
            links(concept, set(fragments))
    synthesis = header["synthesis"]
    outcomes = synthesis.get("outcomes", [])
    synthesis_rows = [token for token in nav_tokens[contents_end:] if token.type == "inline"
                      and token.children and token.level >= 3]
    for row, visible in zip(synthesis["overview"] + outcomes, synthesis_rows, strict=True):
        assert row["statement"].strip()
        visible_text = "".join(token.content for token in visible.children if token.type == "text")
        assert " ".join(row["statement"].split()) in visible_text
        linked = links(row)
        if "kind" in row:
            assert row["modality"].strip() and row["certainty"].strip()
            assert row["kind"] in {"agreement", "proposal", "goal", "action", "open_question"}
            for field in ("attribution", "actor", "due"):
                if field in row:
                    assert row[field]["value"].strip()
                    linked.update(links(row[field]))
        actual = {child.attrGet("href") for child in visible.children if child.type == "link_open"}
        assert actual == {catalog[key]["anchor"] for key in linked}
    credits = header.get("document_credits", {})
    for row in [*credits.get("authors", []), *(credits[k] for k in ("title", "date") if k in credits)]:
        assert "section_id" not in row
        evidence(row["evidence"], row["fragment_id"])
    if case.name == "lecture.md":
        assert credits["title"]["value"] == "Why the tide gauge lags"
        assert credits["date"]["value"] == "17 March 2043"
        assert {row["value"] for row in credits["authors"]} == {"Lina Valen"}
    if case is LONG:
        earlier = unmarked.index(LONG_OPEN.encode())
        later = unmarked.index(LONG_RETURN.encode())
        returning = {key for key, fragment in catalog.items()
                     if any(fragment["start_byte"] <= start < fragment["end_byte"] for start in (earlier, later))}
        assert len(returning) == 2
        assert any(returning <= set(chapter["fragment_ids"]) for chapter in header["chapters"])
    return {"fragments": len(catalog), "chapters": len(chapter_ids), "outcomes": len(outcomes), **counts}, marked


def verify_note(case, note, model):
    if note["header"].get("section_map_version") not in (3, 4, 6):
        return verify_v2_note(case, note, model)
    markdown = note["markdown"]
    recovered = read_note(markdown)
    header = recovered["header"]
    assert header == note["header"]
    assert header["sha256"] == digest(case.raw) and header["size_bytes"] == len(case.raw)
    assert header["enriched_by"] == model
    if header["section_map_version"] == 6:
        # SPEC-073: the header's `summary` key starts by line 20, and no Brief section is generated.
        assert next(n for n, line in enumerate(markdown.splitlines(), 1) if line.startswith("  summary:")) <= 20
        guide = markdown.split("-guide-->", 1)[1].split("-guide-end-->", 1)[0]
        assert "## Brief" not in guide and "## Outcomes" not in guide
    else:
        assert markdown.splitlines().index("## Brief") < 20
    assert recovered["source"] == (case.front + case.body).encode()
    assert recovered["eligible_start"] == len(case.front.encode())
    assert recovered["markdown_sha256"] == note["sha256"]

    topics = [row for row in recovered["guide"] if row["id"].startswith("t")]
    outcomes = [row for row in recovered["guide"] if row["kind"]]
    if case.name in {"sparse.TXT", "lecture.md", "interview.TXT", LONG.name}:
        assert not any(row["kind"] in {"agreement", "goal", "action"} for row in outcomes)
    if case.name in {"sparse.TXT", "lecture.md"}:
        assert not outcomes
    if case.name == "lecture.md":
        credits = {(row["role"], row["value"]) for row in recovered["credits"]}
        assert {("title", "Why the tide gauge lags"), ("date", "17 March 2043"),
                ("author", "Lina Valen")} <= credits

    def chunks_with(phrase):
        raw = recovered["source"]
        selected = set()
        for match in re.finditer(re.escape(phrase.encode()), raw):
            selected.update(fragment["id"] for fragment in recovered["fragments"]
                            if fragment["start"] < match.end() and fragment["end"] > match.start())
        assert selected, phrase
        return selected

    # For repeated occurrences a relevant link to any matching chunk satisfies
    # that passage, but independent anchors for non-adjacent required passages
    # must occur together on a single Contents row.
    for title, phrases in case.topics:
        passage_sets = list(map(chunks_with, phrases))
        assert any(all(set(row["links"]) & ids for ids in passage_sets) for row in topics), title
    for kind, phrase, description in case.outcomes:
        ids = chunks_with(phrase)
        assert any(row["kind"] == kind and set(row["links"]) & ids for row in outcomes), description
    def supports(row, field, fragment_of_phrase):
        target = fragment_of_phrase.casefold()
        return any(target in recovered["spans"][span]["text"].casefold()
                   for span in row["evidence"].get(field, ()))

    def shows_and_supports(row, field, phrase):
        return phrase.casefold() in row["fields"].get(field, "").casefold() and supports(row, field, phrase)

    actions = [row for row in outcomes if row["kind"] == "action"]
    if case.name == "planning.TXT":
        assert any(supports(row, "statement", "inlet flow meter") and shows_and_supports(row, "actor", "Suri")
                   and shows_and_supports(row, "due", "22 August 2043") for row in actions)
        assert any(supports(row, "statement", "overflow alarm") and shows_and_supports(row, "actor", "Ada")
                   and "due" not in row["fields"] for row in actions)
        assert any(supports(row, "statement", "assigned the inspection")
                   and "actor" not in row["fields"] and "due" not in row["fields"] for row in actions)
    if case.name == "target.md":
        assert any(shows_and_supports(row, "statement", "8 May 2044") and row["kind"] == "goal"
                   for row in outcomes)
        assert any(supports(row, "statement", "mark the sampling jars")
                   and shows_and_supports(row, "actor", "Nika") and "due" not in row["fields"] for row in actions)
        assert any(supports(row, "statement", "water samples") or supports(row, "statement", "dispatching the samples")
                   for row in actions if shows_and_supports(row, "actor", "Toma")
                   and shows_and_supports(row, "due", "2 April 2044"))
        assert all("8 May" not in row["fields"].get("due", "") and "00:04:59" not in row["fields"].get("due", "")
                   for row in actions)
        concepts = [value for key, value in recovered["graph"]["nodes"].items() if "/concept/" in key]
        assert len(concepts) >= 2
    if case.name == "sparse.TXT":
        filler = {"Hmm.", "Yes.", "…"}
        for fragment in recovered["fragments"]:
            clips = fragment["annotations"]
            selected = [(row[1], [row[1]]) for row in clips.get("mentions", [])]
            selected.extend((row[0], row[2]) for row in clips.get("concepts", []))
            for _, ids in selected:
                assert not all(recovered["spans"][ref]["text"].strip() in filler for ref in ids)

    summary = {"fragments": len(recovered["fragments"]), "chapters": len(topics), "outcomes": len(outcomes),
               "evidence": len(recovered["spans"]), "references": len(recovered["graph"]["edges"]),
               "bytes": len(markdown.encode()), "lines": markdown.count("\n"),
               "sha256": recovered["markdown_sha256"]}
    for section in ("claims", "cues", "concepts", "mentions"):
        summary[section] = sum(len(row["annotations"].get(section, [])) for row in recovered["fragments"])
    return summary, markdown.split("\n---\n\n", 1)[1]


def verify_host(host, case, result, model):
    source_digest = digest(case.raw)
    item = host.item(source_digest)
    note = item["note"]
    assert item["final"] and item["kind"] == "text" and item["epoch"] == result["epoch"]
    assert host.content(source_digest) == case.raw and host.versions(source_digest)
    assert result["ok"] and note["markdown"] == result["markdown"]
    assert note["sha256"] == result["markdownSha256"] == digest(note["markdown"].encode())
    assert item["stages"]["convert"]["state"] == "done"
    with closing(sqlite3.connect((host.instance / "door.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        stored, = db.execute("SELECT note FROM items WHERE sha256 = ?", (source_digest,)).fetchone()
    assert json.loads(stored) == note
    events = [row for row in host.feed(source_digest) if row.get("epoch") == item["epoch"]]
    writes = [row for row in events if row["change"] == "note_written"]
    assert writes and writes[-1]["note_sha256"] == note["sha256"]
    verify = [row for row in host.traces() if row["block"] == "RESULT_VERIFIED" and row.get("digest") == source_digest]
    assert verify and verify[-1]["epoch"] == item["epoch"]
    related = [row for row in host.traces() if row.get("sha256") == source_digest and row.get("epoch") == item["epoch"]]
    commits = [row for row in related if row["block"] == "RESULT_COMMITTED"]
    assert [row["function"] for row in commits] == ["convert", "describe"]
    assert commits[0]["outcome"] == "done" and commits[0]["note_sha256"] == writes[0]["note_sha256"]
    if item["reason"] != "described":
        assert len(writes) == 1 and set(note["header"]) == {"kind", "media_type", "sha256", "size_bytes", "converter"}
        assert note["markdown"].split("\n---\n\n", 1)[1] == case.front + case.body
        assert commits[1]["outcome"] in {"failed", "skipped"} and commits[1]["reason"] == item["reason"]
        assert commits[0]["note_sha256"] == note["sha256"]
        return {"reason": item["reason"], "note_writes": len(writes)}
    assert item["stages"]["describe"]["model"] == model
    units = {row["step"]: row["unit"] for row in events if row["change"] == "step_finished"
             and row["outcome"] == "done"}
    assert units == {"convert": result["unit"], "describe": result["describeUnit"]} and len(writes) == 2
    assert commits[1]["outcome"] == "done" and commits[1]["unit"] == result["describeUnit"]
    assert commits[1]["note_sha256"] == note["sha256"]
    assert verify[-1]["markdownSha256"] == note["sha256"]
    summary, marked = verify_note(case, note, model)
    assert result["bodySha256"] == digest(marked.encode())
    guide, = [row for row in related if row["block"] == "TEXT_GUIDE_VERIFIED"]
    assert guide["fragments"] == summary["fragments"] and guide["chapters"] == summary["chapters"]
    assert guide["eligible_bytes"] == len(case.body.encode())
    coverage, = [row for row in related if row["block"] == "TEXT_SYNTHESIS_VALIDATED" and row["final_round"] == 1]
    assert (coverage["first"], coverage["last"]) == (1, summary["fragments"])
    return {"reason": item["reason"], "note_writes": len(writes), **summary}



CONTROL_QUOTE = "Niła Serr routed the shutter through the wind brake."
CONTROL_MARKUP = "# Fictional [§1](#mdfy-v3-1-f99) <!-- injected --> <script>x</script>"


def controlled(work, *, oversize=False):
    from check_pdf_recovery import assert_empty, model_env, provider

    case = Case("literal.md", "# Fictional shutter\n\n[10:03:42] Niła Serr: " + CONTROL_QUOTE
                + "\n\nHmm.\n\n"
                + "```text\n<!--mdfy-v3-0-open-f1--><a id=\"mdfy-v3-0-f1\"></a>\n```\n\n"
                + "Unterminated final observation.", (),
                front="---\ninternal: LOCAL_ONLY_LUMEN_38Q\n---\n")
    inbox = work / "inbox"
    inbox.mkdir()
    starts = []

    def discover(request):
        rows = [json.loads(line) for line in request["messages"][-1]["content"].splitlines()]
        assert "".join(row["text"] for row in rows) == case.body
        begins_filler, = [row["candidate"] for row in rows if row["text"].startswith("Hmm.")]
        starts.extend((1, begins_filler))
        records = [{"start": start, "title": "Local record", "summary": "Fictional shutter notes.",
                    "credits": [], "claims": [], "concepts": [], "mentions": [], "time_cues": [],
                    "passages": [], "signals": []} for start in starts]
        records[0]["concepts"] = [{"label": "Wind brake routing", "quote": CONTROL_QUOTE}]
        records[0]["mentions"] = [{"quote": "Niła Serr:"}]
        records[0]["claims"] = [{"subject": "Niła Serr", "relation": "routed",
                                 "object": "<" * 390 if oversize else "shutter through wind brake",
                                 "attribution": "Niła Serr", "quote": CONTROL_QUOTE}]
        return {"fragments": records}

    def synthesize(request):
        rows = [json.loads(line) for line in request["messages"][-1]["content"].splitlines()]
        assert len(rows) == len(starts) == 2
        fragment = rows[0]["fragment_id"]
        ref, = [key for key, value in rows[0]["quotes"].items() if value == CONTROL_QUOTE]
        return {"doc_type": "report", "topic": "Fictional shutter", "summary": "Shutter routing.",
                "tags": [], "people": [], "organizations": [], "places": [],
                "chapters": [{"title": CONTROL_MARKUP, "summary": CONTROL_MARKUP + "\n# injected",
                              "fragment_ids": [fragment], "evidence": [ref],
                              "concepts": [{"label": CONTROL_MARKUP, "evidence": [ref]}]}],
                "synthesis": {"overview": [{"statement": CONTROL_MARKUP, "evidence": [ref]}],
                              "outcomes": [{"kind": "proposal", "statement": CONTROL_MARKUP,
                                            "modality": CONTROL_MARKUP, "certainty": CONTROL_MARKUP,
                                            "evidence": [ref], "attribution": None, "actor": None, "due": None}]}}

    def review(request):
        rows = [json.loads(line) for line in request["messages"][-1]["content"].splitlines()]
        assert "".join(row["text"] for row in rows[:-1]) == case.body
        props = request["response_format"]["json_schema"]["schema"]["properties"]
        return {key: None if key == "catalog" else [] for key in props}

    source_digest = digest(case.raw)
    def typed(request):
        # The type request (SPEC-071): the type the controlled note carries, and no meeting claim.
        return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "report"}

    with provider([discover, typed, synthesize, review]) as (port, requests):
        env = model_env(port, ("text",))
        with patch.dict(os.environ, env, clear=True), Host(work, "host").run() as host:
            host.ready()
            host.watch(inbox)
            (inbox / case.name).write_bytes(case.raw)
            result = host.result(source_digest, success=True)
            summary = verify_host(host, case, result, "test-text")
            if oversize:
                assert summary == {"reason": "section_map_limit", "note_writes": 1}
                assert [requests.get(timeout=2)[0] for _ in range(4)] == ["/text"] * 4
                assert_empty(requests)
                return summary
            assert summary["reason"] == "described"
            assert summary["claims"] == summary["concepts"] == summary["mentions"] == 1
            parsed = read_note(result["markdown"])
            entry, filler = parsed["fragments"]
            assert entry["anchor"] == "mdfy-v3-1-f1"
            assert not ({"concepts", "mentions", "cues"} & filler["annotations"].keys())
            nodes = parsed["graph"]["nodes"]
            key = parsed["markdown_sha256"]
            assert nodes[f"{key}/claim/1/1"] == dict(subject="Niła Serr", relation="routed",
                                                     object="shutter through wind brake", attribution="Niła Serr")
            cue_records = [values for name, values in nodes.items() if name.startswith(f"{key}/cue/1/")]
            assert {tuple(sorted(value.items())) for value in cue_records} == {
                tuple(sorted(dict(kind="time", value="10:03:42").items())),
                tuple(sorted(dict(kind="speaker", value="Niła Serr").items())),
            }
            assert parsed["guide"][0]["fields"]["statement"] == CONTROL_MARKUP
            assert CONTROL_MARKUP not in result["markdown"]
            (work / "literal.note.md").write_text(result["markdown"])
        assert [requests.get(timeout=2)[0] for _ in range(4)] == ["/text"] * 4
        assert_empty(requests)
    return summary



def turns(work):
    from itertools import repeat

    from check_pdf_recovery import model_env, provider

    identical = "The reserve valve remains closed."
    flow = "".join(f"Fictional journal row {i:04} gives a comparable interval and a distinct measurement.\n"
                   for i in range(820))
    case = Case("long-turn.md", f"[00:07:10]\nLéia: {identical}\n{flow}\n"
                f"[00:09:10] Kira: {identical} The lock stays until surface inspection.\n\n"
                "[Speaker unrecorded]: The final witness left no name.", ())
    inbox = work / "inbox"
    inbox.mkdir()

    def reply(request):
        rows = [json.loads(line) for line in request["messages"][-1]["content"].splitlines()]
        props = request["response_format"]["json_schema"]["schema"]["properties"]
        if "meeting_record" in props:  # the type request (SPEC-071)
            return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "note"}
        if "fragments" in props:
            splits = [1, *(row["candidate"] for row in rows[1:] if row["text"].startswith("[00:09:10]"))]
            return {"fragments": [{"start": number, "title": "Valve log", "summary": "Valve station observations.",
                                    "credits": [], "claims": [], "concepts": [], "mentions": [],
                                    "time_cues": [], "signals": [],
                                    "passages": [{"candidate": number,
                                                  "quote": next(line.strip() for line in rows[number - 1]["text"].splitlines()
                                                                if line.strip().startswith(("Léia:", "Fictional journal row",
                                                                                          "[00:09:10]")))}]}
                                  for number in splits]}
        if "overview" in props:
            return {key: None if key == "catalog" else [] for key in props}
        first = rows[0]
        ref = next(iter(first["quotes"]))
        return {"doc_type": "note", "topic": "Reserve valve log", "summary": "Valve observations from a fictional station.",
                "tags": [], "people": [], "organizations": [], "places": [],
                "chapters": [{"title": "Reserve valve", "summary": "Conditions around the station valve.",
                              "fragment_ids": [first["fragment_id"]], "evidence": [ref], "concepts": []}],
                "synthesis": {"overview": [{"statement": "The valve remains closed.",
                                            "evidence": [ref]}], "outcomes": []}}

    with provider(repeat(reply)) as (port, _), patch.dict(os.environ, model_env(port, ("text",)), clear=True):
        with Host(work, "host").run() as host:
            host.ready()
            host.watch(inbox)
            (inbox / case.name).write_bytes(case.raw)
            result = host.result(digest(case.raw), success=True)
            summary = verify_host(host, case, result, "test-text")
            assert summary["reason"] == "described", summary
            parsed = read_note(result["markdown"])
            occurrences = {"Léia": [], "Kira": []}
            for fragment in parsed["fragments"]:
                for _, kind, ids in fragment["annotations"].get("cues", ()):
                    if kind == "speaker":
                        literal = parsed["spans"][ids[0]]["text"]
                        assert literal in occurrences
                        occurrences[literal].append((fragment["id"], ids[0]))
            assert len(occurrences["Léia"]) >= 2 and len({ref for _, ref in occurrences["Léia"]}) == 1
            assert len(occurrences["Kira"]) == 1
            assert occurrences["Kira"][0][0] > occurrences["Léia"][-1][0]
            assert not parsed["source"].endswith(b"\n")
            (work / "long-turn.note.md").write_text(result["markdown"])
            return {**summary, "continued_speaker_chunks": len(occurrences["Léia"])}


def offline(work):
    """Exercise the standalone reader with an independently authored wire fixture."""
    prefix = "mdfy-v3-1-"
    front = "---\ninternal: LOCAL_ONLY_LUMEN_38Q\n---\n"
    first = (front + "# Irrigation record\n\n[01:10:06] Irène: I will mail it by May 8. "
             "I will mail it by May 8.\n\n```text\n<!--mdfy-v3-0-close-f1-->\n```\n")
    second = "A separate block records the filter test without a deadline."
    raw = (first + second).encode()
    a = first.encode()
    author, deadline, clock, assertion = [a.index(value.encode()) for value in
                                          ("Irène", "May 8", "01:10:06", "I will mail it by May 8")]
    phrase = b"I will mail it by May 8"
    index = [
        ["fragment", 1, 0, len(a), {"spans": [[1, clock, clock + 8], [2, author, author + 6],
                                            [3, assertion, assertion + len(phrase)], [4, deadline, deadline + 5]],
                                   "cues": [[1, "time", [1]], [2, "speaker", [2]]],
                                   "claims": [[1, "Irène", "will mail", "it", [3], ["Irène", [2]]]],
                                   "concepts": [[1, "Mail dispatch", [3]]], "mentions": [[1, 2]]}],
        ["fragment", 2, len(a), len(raw), {"spans": [[5, 0, len(second.encode())]]}],
        ["guide", "b1", None, {"statement": [3, 5]}],
        ["guide", "t1", None, {"title": [3], "description": [3, 5], "keywords": [[3], [5]]}],
        ["guide", "o1", "action", {"statement": [3], "actor": [2], "due": [4]}],
    ]
    guide = [
        "## Brief", "", "- Dispatch and filter timing [§1](@f1) [§2](@f2) <!--@b1-->", "",
        "## Contents", "", "- Dispatch · Postal dispatch and filter test · foo&#44; bar&#59; baz; second [§1](@f1) [§2](@f2) <!--@t1-->", "",
        "## Outcomes", "", "- **action** Irène will mail it · Actor=Irène · Due=May 8 [§1](@f1) <!--@o1-->", "",
    ]

    def make_note(chunks, records, lines):
        source = "".join(chunks).encode()
        text = ["---", "kind: text", "section_map_version: 3", "evidence_version: 2",
                f"unmarked_body_sha256: {digest(source)}", "---", "", "<!--@guide-->", "",
                *lines, "<!--@guide-end-->"]
        for n, chunk in enumerate(chunks, 1):
            text += [f'<!--@open-f{n}--><a id="@f{n}"></a>', chunk, "", f"<!--@close-f{n}-->"]
        text += ["<!--@index", *(encode(row) for row in records), "@index-end-->", ""]
        # Substitute placeholders only in generated framing.
        return "\n".join(line.replace("(@", f"(#{prefix}").replace("@", prefix) for line in text)

    note = make_note([first, second], index, guide)
    version = read_note(note)
    assert version["source"] == raw and [f["source"] for f in version["fragments"]] == [a, second.encode()]
    assert version["eligible_start"] == len(front.encode())
    assert version["spans"][3]["text"] == phrase.decode()
    assert version["guide"][1]["fields"]["keywords"] == ["foo, bar; baz", "second"]
    assert version["guide"][-1]["evidence"] == {"statement": [3], "actor": [2], "due": [4]}
    base = version["markdown_sha256"]
    graph = version["graph"]
    assert graph["nodes"][f"{base}/claim/1/1"] == dict(subject="Irène", relation="will mail", object="it",
                                                         attribution="Irène")
    assert graph["nodes"][f"{base}/concept/1/1"] == {"label": "Mail dispatch"}
    assert graph["nodes"][f"{base}/mention/1/1"] == {"value": "Irène"}
    assert graph["nodes"][f"{base}/cue/1/1"] == {"kind": "time", "value": "01:10:06"}
    assert graph["nodes"][f"{base}/cue/1/2"] == {"kind": "speaker", "value": "Irène"}
    for key, role, ref in (("claim/1/1", "attribution", 2), ("claim/1/1", "evidence", 3),
                           ("concept/1/1", "evidence", 3), ("mention/1/1", "evidence", 2),
                           ("guide/o1", "actor", 2), ("guide/o1", "due", 4)):
        assert (f"{base}/{key}", role, f"{base}/span/{ref}") in graph["edges"]

    mutations = (
        (digest(raw), "0" * 64),
        ('"due":[4]', '"due":[44]'),
        ('"due":[4]', '"due":[4,4]'),
        ('"due":[4]', '"due":[]'),
        ('"actor":[2],"due":[4]', '"actor":[2]'),
        ('"spans":[[1,', '"spans":[[2,'),
        (f'--><a id="{prefix}f1"', f'--><a id="{prefix}no-anchor"'),
        (f"[§2](#{prefix}f2)", f"[§2](#{prefix}f1)"),
        ("Irène will mail it · Actor", "Irène will mail it <!--active--> · Actor"),
        (f"<!--{prefix}b1-->", f"<!--{prefix}o1-->"),
    )
    for old, new in mutations:
        assert old in note
        try:
            read_note(note.replace(old, new, 1))
        except ValueError:
            pass
        else:
            raise AssertionError("malformed wire accepted")
    altered = read_note(note.replace('[1,"time",[1]]', '[1,"speaker",[1]]'))
    alt = altered["markdown_sha256"]
    assert altered["graph"]["nodes"][f"{alt}/cue/1/1"] != graph["nodes"][f"{base}/cue/1/1"]

    # Use independently assembled maximal index records and show complete
    # guide bindings after recovery across multiple guide continuation lines.
    body = "Prefix mdfy-v3-0- is reserved here. " + "word " * 1400
    refs = list(range(1, 1401))
    records = []
    start = body.index("word")
    record = ["fragment", 1, 0, len(body), {"spans": []}]
    for i in refs:
        row = [i, start + 5 * (i - 1), start + 5 * (i - 1) + 4]
        record[-1]["spans"].append(row)
        if len(encode(record).encode()) > 2048:
            record[-1]["spans"].pop()
            records.append(record)
            record = ["more", 1, {"spans": [row]}]
    records.append(record)
    records.append(["guide", "b1", None, {}])
    binding = ["guide-more", "b1", "statement", None, []]
    for i in refs:
        binding[-1].append(i)
        if len(encode(binding).encode()) > 2048:
            binding[-1].pop()
            records.append(binding)
            binding = ["guide-more", "b1", "statement", None, [i]]
    records.extend((binding, ["guide", "t1", None, {"title": [1], "description": [1]}]))
    long_note = make_note([body], records, [
        "## Brief", "", "- Full reference list [§1](@f1) <!--@b1-->", "",
        "## Contents", "", "- Record · Source range [§1](@f1) <!--@t1-->", "",
    ])
    continued = read_note(long_note)
    assert continued["source"] == body.encode()
    assert continued["guide"][0]["evidence"] == {"statement": refs}
    assert len(continued["spans"]) == len(refs)

    (work / "source-linked.note.md").write_text(note)
    (work / "continued-guide.note.md").write_text(long_note)
    return {"mutations_rejected": len(mutations), "cue_comparison_failures": 1,
            "resolved_refs": len(refs), "graph_edges": len(graph["edges"])}


def restricted(work):
    from check_pdf_recovery import assert_empty, model_env, provider
    from check_text_acceptance import restricted as digest_and_pdf

    digest_and_pdf(work / "digest-and-format")
    common = {
        "MEMORY_OS_DOOR_TOKEN": "fictional-test-" + "o" * 32,
        "MEMORY_OS_RESTRICT_MODEL_ACCESS": "1",
        "MEMORY_OS_ALLOWED_SHA256": digest(b"fictional restricted sample"),
        "MEMORY_OS_ALLOWED_MODEL": "gpt-6.1-terra",
        "OPENAI_API_KEY": "fictional-never-transmitted",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    with provider([]) as (port, requests):
        for label, model, endpoint in (
            ("wrong-model", "fictional-wrong-model", "https://api.openai.com/v1"),
            ("wrong-recipient", "gpt-6.1-terra", f"http://127.0.0.1:{port}/wrong"),
        ):
            instance = work / label
            instance.mkdir()
            env = clean_environment(**common, MEMORY_OS_TEXT_MODEL=model, MEMORY_OS_TEXT_ENDPOINT=endpoint)
            child = subprocess.run([sys.executable, "-B", "-m", "memory_os.cli", "serve",
                                    "--instance", str(instance)], env=env, capture_output=True, timeout=10)
            assert child.returncode != 0 and not child.stdout
            assert b"invalid_model_config" in child.stderr and b"SECTION_MODEL_REQUEST" not in child.stderr
            assert common["OPENAI_API_KEY"].encode() not in child.stderr
        assert_empty(requests)
    return {"wrong_digest": 1, "wrong_model": 1, "wrong_recipient": 1, "pdf_under_text_scope": 1,
            "provider_calls": 0}




def fallback(work):
    from check_pdf_recovery import assert_empty, model_env, provider

    case = Case("fallback.TXT", "A fictional observatory keeps the damper shut during sleet.\n", ())
    source_digest = digest(case.raw)
    evidence = {}
    notes = {}
    with provider([{"bad_shape": "fictional"}]) as (port, requests):
        for label, roles, reason in (
            ("without-role", (), "model_not_configured"),
            ("malformed", ("text",), "section_map_invalid"),
        ):
            inbox = work / ("inbox-" + label)
            inbox.mkdir()
            env = model_env(port, roles)
            with patch.dict(os.environ, env, clear=True), Host(work, label).run() as host:
                host.ready()
                host.watch(inbox)
                (inbox / case.name).write_bytes(case.raw)
                result = host.result(source_digest, success=True)
                summary = verify_host(host, case, result, "test-text")
                assert summary["reason"] == reason
                notes[label] = host.item(source_digest)["note"]
                evidence[label] = summary
        assert requests.get(timeout=2)[0] == "/text"
        assert_empty(requests)
    assert notes["without-role"] == notes["malformed"]
    return evidence


def historical(work, databases):
    from itertools import repeat

    from check_pdf_recovery import model_env, provider

    def records(path):
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
            items = connection.execute(
                "SELECT sha256, source, kind, epoch, note, describe_reason FROM items "
                "WHERE note IS NOT NULL ORDER BY sha256"
            ).fetchall()
            events = connection.execute("SELECT seq, at, item_id, change, fields FROM events ORDER BY seq").fetchall()
            return items, events

    def response(request):
        rows = [json.loads(line) for line in request["messages"][-1]["content"].splitlines()]
        props = request["response_format"]["json_schema"]["schema"]["properties"]
        if "meeting_record" in props:  # the type request (SPEC-071)
            return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "note"}
        if "fragments" in props:
            whole = "".join(row["text"] for row in rows)
            # Distinguish a native range using long enough surrounding context.
            quotes = (line for line in whole.splitlines() if line.startswith("Fictional station ") and len(line) <= 200)
            quote = next(quotes)
            return {"fragments": [{"start": 1, "title": "Retained observations",
                                   "summary": "An earlier source remains recoverable.",
                                   "credits": [], "claims": [], "concepts": [], "mentions": [],
                                   "time_cues": [], "passages": [{"quote": quote}], "signals": []}]}
        if "overview" in props:
            return {key: None if key == "catalog" else [] for key in props}
        if "quotes" not in rows[0]:
            chapter = next(chapter for row in rows for chapter in row["chapters"])
            summary = next(summary for row in rows for summary in row["overview"])
            return {"doc_type": "note", "topic": "Retained observations",
                    "summary": "A controlled replay verifies the earlier source.",
                    "tags": [], "people": [], "organizations": [], "places": [],
                    "chapters": [{"title": "Earlier source", "summary": "Material was preserved.",
                                  "candidates": [chapter["id"]], "concepts": [], "grounded_concepts": []}],
                    "synthesis": {"overview": [{"statement": "The earlier source is recoverable.",
                                                "candidates": [summary["id"]]}], "outcomes": []}}
        first = next(row for row in rows if row["quotes"])
        ref = next(iter(first["quotes"]))
        fragment = ref.rsplit(":", 1)[0]
        guide = {"chapters": [{"title": "Earlier source", "summary": "Earlier material was preserved.",
                               "fragment_ids": [fragment], "evidence": [ref], "concepts": []}],
                 "synthesis": {"overview": [{"statement": "The earlier source is recoverable.",
                                             "evidence": [ref]}], "outcomes": []}}
        if "doc_type" in props:
            guide.update(doc_type="note", topic="Retained observations",
                         summary="A controlled replay checks that a prior source remains readable.",
                         tags=[], people=[], organizations=[], places=[])
        return guide

    results = {}
    labels = ("v1_text", "v1_pdf", "failed_text", "v2_text")
    with provider(repeat(response)) as (port, requests):
        for label, database in zip(labels, databases):
            host = Host(work, label)
            instance = host.instance
            instance.mkdir()
            copied = instance / "door.sqlite3"
            with (closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as original,
                  closing(sqlite3.connect(copied)) as target):
                original.backup(target)
            before = records(copied)
            count = reprocessed = 0
            roles = ("text",) if label == "v1_text" else ()
            with patch.dict(os.environ, model_env(port, roles), clear=True), host.run():
                host.ready()
                for ref, path, kind, epoch, serialized, reason in before[0]:
                    note = json.loads(serialized)
                    version = note["header"].get("section_map_version")
                    matches = ((kind == "text" and version == 1) if label == "v1_text" else
                               (kind == "text" and version == 2) if label == "v2_text" else
                               (kind == "pdf" and version == 1) if label == "v1_pdf" else
                               (kind == "text" and version is None and isinstance(reason, str)
                                and reason.startswith("model_")))
                    if not matches:
                        continue
                    if version == 1:
                        assert "section_toc" in note["header"] and "fragment_map" not in note["header"]
                    if version == 2:
                        assert "fragment_map" in note["header"] and "section_toc" not in note["header"]
                    raw = Path(path).read_bytes()
                    assert digest(raw) == ref
                    (host.blobs / ref).write_bytes(raw)
                    item = host.item(ref)
                    assert item["final"] and (item["epoch"], item["kind"], item["reason"]) == (epoch, kind, reason)
                    assert item["note"] == note and digest(note["markdown"].encode()) == note["sha256"]
                    feed = host.feed(ref)
                    writes = [row for row in feed if row["change"] == "note_written"]
                    assert writes and writes[-1]["note_sha256"] == note["sha256"]
                    recovered = until(host.issue("recover", ref), "historical note read through host", seconds=60)
                    assert recovered["ok"] and recovered["markdown"] == note["markdown"]
                    assert recovered["epoch"] == epoch and recovered["markdownSha256"] == note["sha256"]
                    assert records(copied) == before
                    count += 1
                    if label != "v1_text":
                        continue
                    result = until(host.issue("again", ref), "explicit historical reprocess", seconds=70)
                    new = host.item(ref)
                    assert result["ok"] and new["reason"] == "described", new["reason"]
                    assert new["epoch"] > epoch and new["epoch"] == result["epoch"]
                    assert new["item_id"] == item["item_id"]
                    assert new["note"]["markdown"] == result["markdown"]
                    parsed = read_note(result["markdown"])
                    assert parsed["source"] == raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").encode()
                    assert parsed["markdown_sha256"] == result["markdownSha256"]
                    after = host.feed(ref)
                    assert after[:len(feed)] == feed
                    assert [row["change"] for row in after[len(feed):]].count("started_again") == 1
                    assert [row["change"] for row in after[len(feed):]].count("note_written") == 2
                    assert json.loads(records(copied)[0][0][4]) == new["note"]
                    reprocessed += 1
            assert count > 0
            assert reprocessed == (label == "v1_text")
            if not reprocessed:
                assert records(copied) == before
            results[label] = count
        results["explicit_v3_reprocesses"] = 1
        results["controlled_requests"] = requests.qsize()
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="new scratch directory")
    parser.add_argument("--only", action="append", choices=[case.name for case in CASES])
    parser.add_argument("--mode", choices=("live", "controlled", "oversize", "turns", "offline", "restricted", "historical", "fallback"), default="live")
    parser.add_argument("--qa-group-records", type=int, choices=range(2, 9),
                        help="force a small synthesis fan-in to observe actual intermediate model calls")
    parser.add_argument("--reuse-discovery", type=Path,
                        help="reuse retained fictional discovery replies only when audited payload digests match")
    parser.add_argument("--reuse-intermediate", type=Path,
                        help="reuse retained fictional intermediate replies by exact audited payload digest")
    parser.add_argument("--capture-replies", action="store_true",
                        help="keep real model responses to the built-in fictional sources for local diagnosis")
    parser.add_argument("--history-data", type=Path, nargs="+", metavar="SYNTHETIC_DB",
                        help="existing synthetic SQLite databases in v1 text, v1 PDF, failed text, v2 text order")
    args = parser.parse_args()
    assert __debug__, "this verifier requires Python assertions"
    os.umask(0o077)
    work = args.work.resolve()
    work.mkdir()
    if args.mode == "historical":
        if args.history_data is None or len(args.history_data) not in (3, 4):
            parser.error("--history-data supplies the existing fictional databases in documented order")
        print(json.dumps(historical(work, args.history_data)))
        return
    if args.mode != "live":
        operation = {"controlled": controlled, "oversize": lambda path: controlled(path, oversize=True),
                     "turns": turns, "offline": offline, "restricted": restricted, "fallback": fallback}[args.mode]
        if args.mode == "offline":
            with (patch.object(socket, "socket", side_effect=AssertionError("offline network access")),
                  patch.object(sqlite3, "connect", side_effect=AssertionError("offline database access"))):
                print(json.dumps(operation(work)))
        else:
            print(json.dumps(operation(work)))
        return
    bootstrap = work / "audit-bootstrap"
    bootstrap.mkdir()
    (bootstrap / "sitecustomize.py").write_text("from semantic_text_audit import install\ninstall()\n")
    audit = work / "audit.json"
    os.environ.update(PYTHONPATH=os.pathsep.join([str(bootstrap), str(Path(__file__).resolve().parent)]),
                      MDFY_SEMANTIC_RECEIPT=str(audit))
    if args.qa_group_records:
        os.environ["MDFY_SEMANTIC_GROUP_RECORDS"] = str(args.qa_group_records)
    if args.reuse_discovery:
        os.environ["MDFY_SEMANTIC_REUSE_DISCOVERY"] = str(args.reuse_discovery.resolve())
    if args.reuse_intermediate:
        os.environ["MDFY_SEMANTIC_REUSE_INTERMEDIATE"] = str(args.reuse_intermediate.resolve())
    if args.capture_replies:
        replies = work / "fictional-replies"
        replies.mkdir()
        os.environ["MDFY_SEMANTIC_REPLIES"] = str(replies)
    model = os.environ["MEMORY_OS_TEXT_MODEL"]
    assert model == "gpt-6.1-terra" and os.environ["MEMORY_OS_TEXT_ENDPOINT"] == "https://api.openai.com/v1"
    assert not os.environ.get("MEMORY_OS_PAGE_MODEL")
    summary = {}
    with Host(work, "host").run() as host:
        host.ready()
        for case in CASES:
            if args.only and case.name not in args.only:
                continue
            inbox = work / Path(case.name).stem
            inbox.mkdir()
            host.watch(inbox)
            (inbox / case.name).write_bytes(case.raw)
            result = until(lambda: next((row["result"] for row in host.events()
                                         if row.get("result", {}).get("digest") == digest(case.raw)), None),
                           "watched result", seconds=650)
            item = host.item(digest(case.raw))
            (work / (case.name + ".note.md")).write_text(item["note"]["markdown"])
            try:
                summary[case.name] = verify_host(host, case, result, model)
            except (AssertionError, KeyError, ValueError):
                import traceback
                (work / (case.name + ".failure")).write_text(traceback.format_exc())
                summary[case.name] = {"reason": "independent_check_failed",
                                      "host_reason": result.get("reason"), "door_reason": item["reason"]}
            print(json.dumps({case.name: summary[case.name]}), flush=True)
    (work / "result.json").write_text(json.dumps(summary, indent=2))
    assert all(row["reason"] == "described" for row in summary.values()), summary
    audited = json.loads(audit.read_text())
    assert all(audited[name]["covered_source_bytes"] == len(next(c.body for c in CASES if c.name == name).encode())
               and audited[name]["final"] == 1 for name in summary)
    for name, row in summary.items():
        assert audited[name]["final_fragments"] == row["fragments"]
        assert audited[name]["source_review_covered_bytes"] == audited[name]["covered_source_bytes"]
        assert audited[name]["source_review_real_dispatches"] >= 1
    if LONG.name in summary:
        from bisect import bisect_right

        windows = audited[LONG.name]["sent_windows"]
        source = LONG.body.encode()
        earlier = bisect_right(windows, source.index(LONG_OPEN.encode()))
        later = bisect_right(windows, source.index(LONG_RETURN.encode()))
        assert earlier < later
        if args.qa_group_records:
            assert audited[LONG.name]["intermediate"] >= 2 and audited[LONG.name]["editorial"] == 1
    print(json.dumps({"egress": audited}, sort_keys=True))


if __name__ == "__main__":
    main()

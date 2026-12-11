"""Construct version-2 speech notes by hand-rule from a version-1 note, and mutate them.

The construction applies SPEC-011 to an existing note: the visible text of every guide row is kept,
its source links become the derived timecodes, the header says version 2, and chosen Brief rows
may take a kind. Transcript, timeline and spans stay byte for byte. It uses the reader's selection
routine, so the reader and this tool do not check each other; the by-hand expectations that do are
in `T-012-readable-timed-speech-guide.md` and in the removed self-test of `check_speech_guide.py`.
Fictional notes only.
"""
import argparse
from pathlib import Path
import re
import sys

import speech_note_reader as reader


def build_rows(note, typed, extra_brief):
    rows = []
    for row in note["rows"]:
        text = row["text"]
        kind = row["kind"]
        if row["id"] in typed:
            assert row["section"] == "brief" and kind is None
            kind = typed[row["id"]]
            text = f"**{kind}** {text}"
        rows.append({**row, "text": text, "kind": kind})
    for position, (text, ids, kind) in enumerate(extra_brief):
        brief = [r for r in rows if r["section"] == "brief"]
        new = {"id": f"b{len(brief) + 1}", "section": "brief", "kind": kind,
               "text": f"**{kind}** {text}" if kind else text, "evidence": {"statement": ids}}
        rows.insert(rows.index(brief[-1]) + 1, new)
    return rows


def derive_v2(raw, typed=None, extra_brief=(), guide_version=2):
    """Version-1 (or version-2) note bytes -> version-2 bytes. `typed` maps Brief ids to kinds;
    `extra_brief` is a list of (encoded_text, span_ids, kind_or_None) appended to the Brief."""
    note = reader.read_speech_note(raw)
    assert note["guide_version"] in (1, 2)
    spans, timeline = note["spans"], note["timeline"]
    rows = build_rows(note, typed or {}, extra_brief)
    text = raw.decode()
    head, rest = text.split("\n---\n\n", 1)
    head = re.sub(r"^speech_guide_version: \d+$", f"speech_guide_version: {guide_version}", head, flags=re.M)
    marker = reader.GUIDE_CLOSE + "\n\n"
    tail = rest[rest.index(marker) + len(marker):]
    lines, current = [reader.GUIDE_OPEN, ""], None
    for row in rows:
        if row["section"] != current:
            if current is not None:
                lines.append("")
            current = row["section"]
            lines += [f"## {current.capitalize()}", ""]
        shown = reader.render_timecodes(*_select(row, spans, timeline), timeline)
        lines.append(f"- {row['text']} {' '.join(shown)} <!--mdfy-speech-{row['id']}-->")
    lines += ["", reader.GUIDE_CLOSE, ""]
    cut = tail.index('["guide",') if '["guide",' in tail else tail.rindex("-->\n")
    appendix = tail[:cut] + "".join(
        reader.encode_record(["guide", r["id"], r["kind"], r["evidence"]]) + "\n" for r in rows
    ) + "-->\n"
    assert all(len(l.encode()) <= reader.LINE_LIMIT for l in appendix.split("\n"))
    return (head + "\n---\n\n" + "\n".join(lines) + "\n" + appendix).encode()


def _select(row, spans, timeline):
    _reached, passages, chosen, _ = reader.select_passages(row, spans, timeline)
    return passages, chosen


def synthetic_note(segments=700):
    """A version-2 note over `segments` invented one-sentence segments whose Contents row cites every
    one of them, so that its guide record needs `guide-more` continuations. Tests the reader's
    continuation and packing rules and its speed; the sentences are generic."""
    import hashlib
    words = ["alpha", "bravo", "cedar", "delta", "ember", "fjord", "grove", "harbor"]
    texts = [f"Segment {n} mentions {words[n % 8]} and {words[(n * 3) % 8]}." for n in range(1, segments + 1)]
    rows, starts, byte = [], [], 0
    for n, text in enumerate(texts, 1):
        start = (n - 1) * 3000
        encoded = reader.entity_encode(text)
        starts.append((start, start + 2000, byte, byte + len(text.encode())))
        byte += len(text.encode()) + 1
        rows.append(f'- <a id="speech-s{n}"></a>[{reader.stamp_ms(start)}](#speech-s{n}) {encoded}')
    duration = segments * 3000
    transcript = "\n".join(texts).encode()
    lines = [f"s{n} {a} {b} {c} {d}" for n, (a, b, c, d) in enumerate(starts, 1)]
    timeline_digest = hashlib.sha256(("".join(l + "\n" for l in lines) + f"{duration} 0\n").encode()).hexdigest()
    buckets, seen = [], set()
    for n, (a, *_rest) in enumerate(starts, 1):
        if a // 300000 not in seen:
            seen.add(a // 300000)
            buckets.append(f"- [{reader.stamp_ms(a // 300000 * 300000)}](#speech-s{n})")
    spans = [["span", n, n, 0, len(texts[n - 1].encode())] for n in range(1, segments + 1)]
    every = list(range(1, segments + 1))
    guide = [["guide", "b1", None, {"statement": [1]}], ["guide", "t1", None, {"title": [1], "description": every}]]
    records = []
    for record in guide:
        line = reader.encode_record(record)
        if len(line.encode()) <= reader.LINE_LIMIT:
            records.append(line)
            continue
        records.append(reader.encode_record(record[:3] + [{}]))
        for field, ids in record[3].items():
            while ids:
                k = max(k for k in range(1, len(ids) + 1)
                        if len(reader.encode_record(["guide-more", record[1], field, None, ids[:k]]).encode()) <= reader.LINE_LIMIT)
                records.append(reader.encode_record(["guide-more", record[1], field, None, ids[:k]]))
                ids = ids[k:]
    note = {"spans": {i: {"segment": i} for i in every}}
    row = {"section": "contents", "evidence": {"title": [1], "description": every}}
    timeline = [None] + [(a, b) for a, b, *_ in starts]
    _reached, passages, chosen, _ = reader.select_passages(row, note["spans"], timeline)
    brief = {"section": "brief", "evidence": {"statement": [1]}}
    _r, bpassages, bchosen, _ = reader.select_passages(brief, note["spans"], timeline)
    header = "\n".join(["---", "kind: media", "media_type: audio/wav", "sha256: " + "a" * 64, "size_bytes: 1",
                        "converter: whisper", "media_kind: audio", "container: wav", "audio_stream: 0",
                        f"duration_ms: {duration}", "speech_timeline_version: 1",
                        "transcript_sha256: " + hashlib.sha256(transcript).hexdigest(),
                        "timeline_sha256: " + timeline_digest, "speech_guide_version: 2", "enriched_by: test-model", "---", ""])
    guide_text = "\n".join([
        reader.GUIDE_OPEN, "", "## Brief", "",
        f"- Brief&#46; {' '.join(reader.render_timecodes(bpassages, bchosen, timeline))} <!--mdfy-speech-b1-->", "",
        "## Contents", "",
        f"- Title · Everything&#46; {' '.join(reader.render_timecodes(passages, chosen, timeline))} <!--mdfy-speech-t1-->",
        "", reader.GUIDE_CLOSE, ""])
    body = "\n".join([guide_text, "## Time Contents", "", *buckets, "", "## Transcript", "", *rows, "",
                      reader.APPENDIX_OPEN, *lines, *(reader.encode_record(r) for r in spans), *records, "-->", ""])
    return (header + "\n" + body).encode()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("v1_note", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--type", action="append", default=[], metavar="BRIEF_ID=KIND")
    args = parser.parse_args(argv)
    typed = dict(item.split("=") for item in args.type)
    out = derive_v2(args.v1_note.read_bytes(), typed)
    reader.read_speech_note(out)
    args.output.write_bytes(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

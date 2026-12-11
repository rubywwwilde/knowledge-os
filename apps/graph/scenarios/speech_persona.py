"""Two invented recordings of the persona Dauren Alzhanov, as speech notes and as audio (SPEC-069 amendment 34, AC-27).

    python speech_persona.py notes DIR    writes five speech notes (guide version 5, built directly from the scripts below)
    python speech_persona.py audio DIR    renders the two scripts to call.wav and voice.wav (macOS `say`, the Russian voice, and ffmpeg)

The call: Dauren Alzhanov, Ilyas Galiyev (known from the persona's text notes) and Timur Kasenov (new) on the Qadam AI round, with
one agreement and two tasks. The voice message: Dauren Alzhanov to Aliya Nurlanova (known), with the review of stream 5's homework, a
task and his promise. Russian, as the persona's material is; no real voice, person or fact.

`notes` writes `call.md` (typed `meeting_notes`), `call-as-note.md` (the same transcript typed `note`, another invented source
digest), `voice.md` (`note`), `call-base.md` (no guide: a base note) and `long.md` (a transcript over 48,000 characters). Each is
built with the pipeline's speech reader's own helpers and read back by it (`check_items` included); no note it refuses is written.
The reader and the fixture tools of the pipeline are loaded by path and copied nowhere. `audio` writes beside each recording a JSON
of its lines, their times and the recording's SHA-256, with the expectations of AC-27 (ii).

Invented data only. After writing, search the output for real names and addresses with the machine's own list of forbidden
strings, kept outside the repository.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

import yaml

PIPELINE_SCENARIOS = Path(__file__).resolve().parents[2] / "mdfy-pipeline" / "scenarios"
VOICE, RATE_WPM = "Milena", 170
CALL_DATE = "14 января 2027 года"
MOVED_TO = "21 января 2027 года"

# ---- the scripts: (text, literal fields), the header items, written by hand --------------------------------------------------------

CALL = [
    "Созвон по раунду Qadam AI, 14 января 2027 года.",
    "Меня зовут Даурен Альжанов, я ведущий созвона.",
    "Со мной Ильяс Галиев, он готовит вопросы инвесторов.",
    "И Тимур Касенов, он отвечает за финансовую модель.",
    "Главный вопрос сегодня, дата демо для инвесторов.",
    "Мы договорились перенести демо для инвесторов на 21 января 2027 года.",
    "Тимур пришлёт обновлённую финансовую модель до пятницы.",
    "Ильяс подготовит вопросы инвесторов до среды.",
    "Спасибо всем, на сегодня всё.",
]
VOICE_LINES = [
    "Алия Нурланова, это Даурен Альжанов, привет.",
    "Разбор домашних заданий пятого потока будет в четверг.",
    "Алия, составь список работ для разбора до среды.",
    "Я пришлю записи двух последних занятий.",
]
FILLER = ("Это строка длинной записи для проверки предела размера, в ней нет ни одного нового имени, ни даты, ни задачи, "
          "только ровная речь о ходе работы над курсом, о порядке занятий и о том, как слушатели сдают свои работы.")

# A field is (value, [(segment number, literal in the segment or None for the whole segment)]).


def whole(n):
    return (n, None)


CALL_ITEMS = {
    "summary_points": [{"statement": ("Созвон по раунду Qadam AI: демо для инвесторов переносится, у двоих участников есть задачи", [whole(6), whole(7), whole(8)])}],
    "topics": [{"title": ("Раунд Qadam AI", [(1, "раунду Qadam AI")]),
                "description": ("Перенос демо для инвесторов и задачи после созвона", [whole(6), whole(7), whole(8)])}],
    "facts": [
        {"kind": "identity", "title": ("Созвон по раунду Qadam AI", [(1, "Созвон по раунду Qadam AI")])},
        {"kind": "identity", "date": (CALL_DATE, [(1, CALL_DATE)])},
        {"kind": "identity", "party": ("Даурен Альжанов", [(2, "Даурен Альжанов")]), "role": ("ведущий созвона", [(2, "ведущий созвона")])},
        {"kind": "identity", "party": ("Ильяс Галиев", [(3, "Ильяс Галиев")]),
         "role": ("готовит вопросы инвесторов", [(3, "готовит вопросы инвесторов")])},
        {"kind": "identity", "party": ("Тимур Касенов", [(4, "Тимур Касенов")]),
         "role": ("отвечает за финансовую модель", [(4, "отвечает за финансовую модель")])},
        {"kind": "event", "topic": "t1", "statement": ("Демо для инвесторов переносится на " + MOVED_TO, [whole(6)]),
         "date": (MOVED_TO, [(6, MOVED_TO)])},
    ],
    "outcomes": [
        {"kind": "agreement", "statement": ("Демо для инвесторов переносится на " + MOVED_TO, [whole(6)])},
        {"kind": "action", "statement": ("Тимур Касенов присылает обновлённую финансовую модель", [whole(7)]),
         "actor": ("Тимур", [(7, "Тимур")]), "due": ("до пятницы", [(7, "до пятницы")])},
        {"kind": "action", "statement": ("Ильяс Галиев готовит вопросы инвесторов", [whole(8)]),
         "actor": ("Ильяс", [(8, "Ильяс")]), "due": ("до среды", [(8, "до среды")])},
    ],
}
VOICE_ITEMS = {
    "summary_points": [{"statement": ("Голосовое сообщение о разборе домашних заданий пятого потока", [whole(2), whole(3)])}],
    "topics": [{"title": ("Разбор домашних заданий", [(2, "Разбор домашних заданий")]),
                "description": ("Разбор в четверг, список работ и записи занятий", [whole(2), whole(3), whole(4)])}],
    "facts": [
        {"kind": "identity", "party": ("Даурен Альжанов", [(1, "Даурен Альжанов")])},
        {"kind": "identity", "party": ("Алия Нурланова", [(1, "Алия Нурланова")])},
        {"kind": "event", "topic": "t1", "statement": ("Разбор домашних заданий пятого потока будет в четверг", [whole(2)]),
         "date": ("в четверг", [(2, "в четверг")])},
    ],
    "outcomes": [
        {"kind": "action", "statement": ("Алия составляет список работ для разбора", [whole(3)]),
         "actor": ("Алия", [(3, "Алия")]), "due": ("до среды", [(3, "до среды")])},
        {"kind": "action", "statement": ("Даурен присылает записи двух последних занятий", [whole(4)])},
    ],
}
CALL_CATALOG = {"topic": "Раунд Qadam AI", "summary": "Созвон по раунду Qadam AI: демо для инвесторов переносится на 21 января.",
                "tags": ["qadam ai", "инвесторы", "демо"], "people": ["Даурен Альжанов", "Ильяс Галиев", "Тимур Касенов"],
                "organizations": ["Qadam AI"], "places": []}
VOICE_CATALOG = {"topic": "Разбор домашних заданий", "summary": "Голосовое сообщение Алие Нурлановой о разборе домашних заданий.",
                 "tags": ["курс", "домашние задания"], "people": ["Даурен Альжанов", "Алия Нурланова"], "organizations": [], "places": []}


def timings(texts, step_ms=7000, length_ms=6000):
    return [(i * step_ms, i * step_ms + length_ms, text) for i, text in enumerate(texts)]


def load_by_path(name: str, filename: str):
    """A pipeline tool loaded by its path (its folder on `sys.path` while it loads, as the graph's `note.load_reader` does)."""
    spec = importlib.util.spec_from_file_location(f"kos_persona_{name}", PIPELINE_SCENARIOS / filename)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(PIPELINE_SCENARIOS))
    try:
        spec.loader.exec_module(module)
    finally:
        try:
            sys.path.remove(str(PIPELINE_SCENARIOS))
        except ValueError:
            pass
    return module


# ---- a note of guide version 5, from a script -------------------------------------------------------------------------------------

SECTION = {"summary_points": "brief", "topics": "contents", "facts": "fact", "outcomes": "outcomes"}
LETTER = {"summary_points": "b", "topics": "t", "facts": "k", "outcomes": "o"}


def build_note(segments, *, items=None, catalog=None, doc_type="note", source_label="invented recording", enriched_by="invented-model",
               reader=None) -> bytes:
    """The note's bytes: `segments` are `(start_ms, end_ms, text)`; `items` the header items by section (None: a base note, no guide)."""
    reader = reader or load_by_path("reader", "speech_note_reader.py")
    texts = [text for _, _, text in segments]
    data = [text.encode() for text in texts]
    transcript = b"\n".join(data)
    timeline, byte = [None], 0
    for (start, end, _), raw in zip(segments, data):
        timeline.append((start, end, byte, byte + len(raw)))
        byte += len(raw) + 1
    duration_ms = segments[-1][1] + 1000
    timeline_lines = [f"s{n} {a} {b} {c} {d}" for n, (a, b, c, d) in enumerate(timeline[1:], 1)]
    timeline_sha = hashlib.sha256(("".join(r + "\n" for r in timeline_lines) + f"{duration_ms} 1\n").encode()).hexdigest()
    header = {"kind": "media", "media_type": "audio/ogg", "sha256": hashlib.sha256(source_label.encode()).hexdigest(),
              "size_bytes": 1000 + len(transcript), "converter": "whisper", "media_kind": "audio", "container": "ogg", "audio_stream": 1,
              "duration_ms": duration_ms, "speech_timeline_version": 1,
              "transcript_sha256": hashlib.sha256(transcript).hexdigest(), "timeline_sha256": timeline_sha}
    guide_lines, records = None, []
    if items is not None:
        header["speech_guide_version"] = 5
        header.update(doc_type=doc_type, **(catalog or {}))
        header["enriched_by"] = enriched_by
        sections, records, guide_lines = _items(reader, items, data, timeline)
        header.update(sections)
    head = yaml.safe_dump(header, sort_keys=False, allow_unicode=True, width=10 ** 9)
    buckets = {}
    for n in range(1, len(timeline)):
        buckets.setdefault(timeline[n][0] // 300000, n)
    body = []
    if guide_lines is not None:
        body += ["<!--mdfy-speech-guide-->", "", *guide_lines, "<!--mdfy-speech-guide-end-->", ""]
    body += ["## Time Contents", "", *[f"- [{reader.stamp_ms(bucket * 300000)}](#speech-s{n})" for bucket, n in sorted(buckets.items())],
             "", "## Transcript", ""]
    for n, (start, _, text) in enumerate(segments, 1):
        body.append(f'- <a id="speech-s{n}"></a>[{reader.stamp_ms(start)}](#speech-s{n}) {reader.entity_encode(text)}')
    body += ["", "<!-- mdfy-speech-timeline-v1", *timeline_lines, *[reader.encode_record(r) for r in records], "-->", ""]
    note = ("---\n" + head + "---\n\n" + "\n".join(body)).encode()
    reader.read_speech_note(note)                 # a note the pipeline's reader refuses is never written
    return note


def _items(reader, items, data, timeline):
    """(header sections, appendix records, guide region lines) of the items, with spans, evidence, anchors and dates derived."""
    wanted = set()
    for section in items.values():
        for item in section:
            for name, field in item.items():
                if name in ("kind", "topic"):
                    continue
                for n, literal in field[1]:
                    wanted.add(_span(data, n, literal))
    spans = {i: {"id": i, "segment": n, "start": a, "end": b} for i, (n, a, b) in enumerate(sorted(wanted), 1)}
    ids = {(s["segment"], s["start"], s["end"]): i for i, s in spans.items()}

    def evidence(item):
        return {name: sorted({ids[_span(data, n, lit)] for n, lit in field[1]}) for name, field in item.items()
                if name not in ("kind", "topic")}

    def visible(item):
        return {name: field[0] for name, field in item.items() if name not in ("kind", "topic")}

    ordered = {}
    for name in reader.ITEM_ORDER:
        rows = list(items.get(name, []))
        if name == "facts":
            def key(item):
                ev, vis = evidence(item), visible(item)
                low = min(i for group in ev.values() for i in group)
                encoded = reader.encode_record([item["kind"], vis, ev])
                if item["kind"] == "identity":
                    group = next(g for g in reader.IDENTITY_FIELDS if g in vis)
                    return (0, reader.IDENTITY_FIELDS.index(group), low, encoded)
                return (1, int(item["topic"][1:]), low, encoded)
            rows.sort(key=key)
        ordered[name] = rows
    built, rows_for_dates = {}, []
    guide_rows, topic_rows = [], []
    for name, rows in ordered.items():
        out = []
        for number, item in enumerate(rows, 1):
            ident = f"{LETTER[name]}{number}"
            vis, ev = visible(item), evidence(item)
            row = {"evidence": ev, "section": SECTION[name]}
            reached, passages, chosen, _ = reader.select_passages(row, spans, timeline)
            anchors = [f"speech-s{p['first']}..speech-s{p['last']}" for p in passages]
            entry = {"id": ident}
            if "kind" in item:
                entry["kind"] = item["kind"]
            if "topic" in item:
                entry["topic"] = item["topic"]
            entry.update(vis)
            entry["anchors"] = anchors
            entry = {k: entry[k] for k in reader.ITEM_ORDER[name] if k in entry}      # the reader's key order
            out.append(entry)
            guide_rows.append(["guide", ident, item.get("kind"), ev])
            if name == "topics":
                topic_rows.append(f"- {reader.entity_encode(vis['title'])} "
                                  + " ".join(reader.render_timecodes(passages, chosen, timeline)) + f" <!--mdfy-speech-{ident}-->")
            if name in ("facts", "outcomes"):
                rows_for_dates.append(entry)
        built[name] = out
    found = {}
    for entry in rows_for_dates:
        for field in reader.DATE_FIELDS:
            if field in entry:
                carriers = found.setdefault(" ".join(entry[field].split()), [])
                if entry not in carriers:
                    carriers.append(entry)
    dates = [{"id": f"d{n}", "date": literal, "items": [i["id"] for i in carriers],
              "anchors": sorted({a for i in carriers for a in i["anchors"]}, key=lambda a: tuple(int(x) for x in re.findall(r"[0-9]+", a)))}
             for n, (literal, carriers) in enumerate(found.items(), 1)]
    sections = {name: rows for name, rows in built.items() if rows}
    if dates:
        sections["dates"] = dates
    records = [["span", i, s["segment"], s["start"], s["end"]] for i, s in spans.items()] + guide_rows
    return sections, records, ["## Contents", "", *topic_rows, ""]


def _span(data, n, literal):
    raw = data[n - 1]
    if literal is None:
        return (n, 0, len(raw))
    at = raw.find(literal.encode())
    assert at >= 0 and raw.find(literal.encode(), at + 1) < 0, (n, literal)
    return (n, at, at + len(literal.encode()))


def make_notes() -> dict:
    """The five notes of AC-27 (i), by file name."""
    reader = load_by_path("reader", "speech_note_reader.py")
    call, voice = timings(CALL), timings(VOICE_LINES)
    long_segments = timings(CALL + [FILLER] * 260)
    return {
        "call.md": build_note(call, items=CALL_ITEMS, catalog=CALL_CATALOG, doc_type="meeting_notes", source_label="invented recording: call", reader=reader),
        "call-as-note.md": build_note(call, items=CALL_ITEMS, catalog=CALL_CATALOG, doc_type="note",
                                      source_label="invented recording: call, described as a note", reader=reader),
        "voice.md": build_note(voice, items=VOICE_ITEMS, catalog=VOICE_CATALOG, doc_type="note", source_label="invented recording: voice message", reader=reader),
        "call-base.md": build_note(call, items=None, source_label="invented recording: call, not yet described", reader=reader),
        "long.md": build_note(long_segments, items=CALL_ITEMS, catalog=CALL_CATALOG, doc_type="meeting_notes",
                              source_label="invented recording: a long call", reader=reader),
    }


# ---- audio ------------------------------------------------------------------------------------------------------------------------

EXPECTATIONS = {
    "call": {"doc_type_wanted": "meeting_notes", "people": ["Даурен Альжанов", "Ильяс Галиев", "Тимур Касенов"], "organizations": ["Qadam AI"],
             "date": CALL_DATE, "agreement": "демо для инвесторов переносится на " + MOVED_TO,
             "tasks": [{"actor": "Тимур Касенов", "task": "прислать обновлённую финансовую модель", "due": "до пятницы"},
                       {"actor": "Ильяс Галиев", "task": "подготовить вопросы инвесторов", "due": "до среды"}],
             "meeting": "one Meeting with a `records` link when the note is typed meeting_notes",
             "persons": {"Даурен Альжанов": "the owner, enriched, no new Person", "Ильяс Галиев": "enriched into the Person of the text notes",
                         "Тимур Касенов": "new"}},
    "voice": {"doc_type_wanted": "note", "people": ["Даурен Альжанов", "Алия Нурланова"], "meeting": "none",
              "tasks": [{"actor": "Алия Нурланова", "task": "составить список работ для разбора", "due": "до среды"}],
              "promise": "Даурен присылает записи двух последних занятий",
              "persons": {"Алия Нурланова": "enriched into the Person of the text notes, or unsure with a possibly_same_as pair, never a plain new Person"}},
    "note": "A name that recognition garbled is judged in the form the transcript holds; each garbled form is reported.",
}


def render_audio(folder: Path) -> dict:
    fixtures = load_by_path("fixtures_v2", "speech_fixtures_v2.py")
    folder.mkdir(parents=True, exist_ok=True)
    made = {}
    with tempfile.TemporaryDirectory() as scratch:
        for key, lines in (("call", CALL), ("voice", VOICE_LINES)):
            clips = []
            for n, text in enumerate(lines, 1):
                wav = fixtures.speak(Path(scratch), f"{key}-{n}", text, VOICE, RATE_WPM)
                clips.append((1.0 if n > 1 else 0.0, {"line": n, "text": text}, wav))
            target = folder / f"{key}.wav"
            truth, total_ms = fixtures.assemble(target, clips, 0.5, 0.5)
            description = {"recording": f"{key}.wav", "sha256": fixtures.sha(target), "duration_ms": total_ms, "voice": VOICE,
                           "lines": truth, "expectations": EXPECTATIONS[key], "note": EXPECTATIONS["note"]}
            (folder / f"{key}.json").write_text(json.dumps(description, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            made[key] = description
    return made


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", choices=("notes", "audio"))
    parser.add_argument("folder", type=Path)
    args = parser.parse_args(argv)
    if args.mode == "notes":
        args.folder.mkdir(parents=True, exist_ok=True)
        for name, note in make_notes().items():
            (args.folder / name).write_bytes(note)
            print(f"{name}: {len(note)} bytes")
    else:
        if not shutil.which("say") or not shutil.which("ffmpeg"):
            print("`say` and `ffmpeg` are needed", file=sys.stderr)
            return 2
        for key, description in render_audio(args.folder).items():
            print(f"{key}.wav: {description['duration_ms']} ms, sha256 {description['sha256']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Notes of the earlier versions, written from a note of the new version, for tests that need a kept note of an
earlier version (the writers of those versions are gone; the readers still read them)."""

from memory_os.compact_wire import literal
from memory_os.speech import timecodes
from memory_os.speech.guide_wire import read_note
from memory_os.speech.timeline import APPENDIX, build_enriched

CATALOG = ("doc_type", "topic", "summary", "tags", "people", "organizations", "places", "enriched_by",
           "summary_method")


def as_version_3(markdown):
    """The same guide in the form of speech guide version 3: Brief, Contents and Outcomes rows in the visible
    guide, with their timecodes. Only for a note with no fact rows (the order of its index records is the same)."""
    note = read_note(markdown)
    assert note.version == 5 and not any(row.row_id[0] == "k" for row in note.rows)
    header = note.header
    names = list(header)
    base = {key: header[key] for key in names[:names.index("speech_guide_version")]}
    catalog = {key: header[key] for key in CATALOG if key in header}
    ordinal_of = {identifier: span[0] for identifier, span in note.spans.items()}
    timeline = [(segment.start_ms, segment.end_ms) for segment in note.segments]
    guide = ["<!--mdfy-speech-guide-->\n\n"]
    for heading, letter in (("Brief", "b"), ("Contents", "t"), ("Outcomes", "o")):
        rows = [row for row in note.rows if row.row_id[0] == letter]
        if not rows:
            continue
        guide.append(f"## {heading}\n\n")
        for row in rows:
            _, links = timecodes.derive(row.bindings, ordinal_of, timeline, outcome=letter in "ok")
            if letter == "t":
                parts = [literal(row.values["title"]), literal(row.values["description"])]
                if "keywords" in row.values:
                    parts.append("; ".join(map(literal, row.values["keywords"])))
            else:
                parts = [(f"**{row.kind}** " if row.kind else "") + literal(row.values["statement"])]
                parts.extend(f"{name.title()}={literal(value)}" for name, value in row.values.items()
                             if name != "statement")
            guide.append(f"- {' · '.join(parts)} {links} <!--mdfy-speech-{row.row_id}-->\n")
        guide.append("\n")
    guide.append("<!--mdfy-speech-guide-end-->\n\n")
    index = markdown.split(APPENDIX)[1][:-4].split("\n")[:-1][len(note.segments):]
    return build_enriched(base, note.visible, note.segments, catalog, "".join(guide),
                          [line.encode("utf-8") for line in index], 3)

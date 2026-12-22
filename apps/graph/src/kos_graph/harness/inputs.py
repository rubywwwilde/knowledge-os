"""The input files of one Harness pass (SPEC-096 part 2): the note's whole eligible text, its facts, the Enrich header as a draft, the
registry, the candidates, the whole object index the note may see, and for a review the previous answer and the host's remarks.

Code cuts nothing of the note: there is no length limit here. The bounds are those of part 2's table; past the hard ones the note run ends
`not_done` `harness_input_limit` before any request.
"""

from __future__ import annotations

import dataclasses
import json
from dataclasses import dataclass, field
from hashlib import sha256

from kos_graph import log
from kos_graph.extraction import stage_blocks
from kos_graph.harness import pins
from kos_graph.inbox import read as inbox_read

SOURCE_FILE = "note/SOURCE.md"
FACTS_FILE = "note/FACTS.json"
HEADER_FILE = "note/HEADER_DRAFT.json"
REGISTRY_FILE = "REGISTRY.md"
CANDIDATES_FILE = "CANDIDATES.md"
KNOWN_FILE = "KNOWN.tsv"
PREVIOUS_FILE = "PREVIOUS.json"
REMARKS_FILE = "REMARKS.json"
KNOWN_HEADER = "label\ttype\tname\taliases\n"
C_NOTE_LINE = "C-NOTE | content | this note"


class InputLimit(Exception):
    """A file of the pass passes its hard bound: the note run ends `not_done` `harness_input_limit` before any request (a review's own
    file ends that review `no_output` with the same reason)."""

    def __init__(self, reason: str = "harness_input_limit", where: str = ""):
        super().__init__(reason)
        self.reason, self.where = reason, where


def bundle_digest(files: dict) -> str:
    """The digest the worker's export attests: the SHA-256 of the lines `<name> <sha256 of the content>`, sorted, joined by line feeds."""
    lines = sorted(f"{name} {sha256(content).hexdigest()}" for name, content in files.items())
    return sha256("\n".join(lines).encode()).hexdigest()


def dump(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=1, default=str) + "\n").encode("utf-8")


# ---- character ranges of SOURCE.md ---------------------------------------------------------------------------------------------


def chars_of_bytes(read, low: int, high: int) -> list:
    """The `[start, end]` character ranges of the eligible text that the half-open source byte range `[low, high)` covers, one for each run
    it touches; a range outside the runs gives none."""
    found = []
    for segment in read.eligible.segments:
        data = segment.text.encode("utf-8")
        left, right = max(low, segment.byte_lo), min(high, segment.byte_lo + len(data))
        if left >= right:
            continue
        before = data[:left - segment.byte_lo].decode("utf-8", "ignore")
        inside = data[left - segment.byte_lo:right - segment.byte_lo].decode("utf-8", "ignore")
        if inside:
            found.append([segment.char_start + len(before), segment.char_start + len(before) + len(inside)])
    return found


def merged(ranges: list) -> list:
    """The ranges in order, overlapping or touching ones joined."""
    out = []
    for start, end in sorted((list(r) for r in ranges)):
        if out and start <= out[-1][1]:
            out[-1][1] = max(out[-1][1], end)
        else:
            out.append([start, end])
    return out


def fragment_ranges(read) -> list:
    """`[(anchor, [start, end])]` of every fragment with an anchor that lies in an eligible run, in note order; a fragment outside the runs is left out."""
    found = []
    for fragment in read.fragments:
        anchor, low, high = fragment.get("anchor"), fragment.get("start"), fragment.get("end")
        if not isinstance(anchor, str) or not isinstance(low, int) or not isinstance(high, int):
            continue
        spans = chars_of_bytes(read, low, high)
        if spans:
            found.append((anchor, [spans[0][0], spans[-1][1]]))
    return found


# ---- the header as a draft -----------------------------------------------------------------------------------------------------

CORE_FIELDS = ("doc_type", "title", "author", "date", "summary")
GROUPS = (("summary_points", "summary_point", ("statement",)), ("topics", "topic", ("title", "description", "keywords")),
          ("outcomes", "outcome", ("kind", "statement", "actor", "due")), ("mentions", "mention", ("name", "type")))


def _anchor_ranges(read, anchors) -> list:
    by_anchor = {}
    for fragment in read.fragments:
        if isinstance(fragment.get("anchor"), str):
            by_anchor[fragment["anchor"]] = fragment
    ranges = []
    for anchor in anchors if isinstance(anchors, list) else []:
        fragment = by_anchor.get(anchor)
        if fragment is not None and isinstance(fragment.get("start"), int) and isinstance(fragment.get("end"), int):
            ranges += chars_of_bytes(read, fragment["start"], fragment["end"])
    return merged(ranges)


def _format_one_rows(read) -> list:
    header, rows = read.header, []
    for name in CORE_FIELDS:
        if name in header and header[name] not in (None, ""):
            rows.append({"id": name, "kind": name, "fields": {name: header[name]}, "ranges": []})
    for key, kind, names in GROUPS:
        group = header.get(key)
        for number, entry in enumerate(group if isinstance(group, list) else [], 1):
            if not isinstance(entry, dict):
                continue
            rows.append({"id": str(entry.get("id") or f"{kind}{number}"), "kind": kind,
                         "fields": {n: entry[n] for n in names if n in entry}, "ranges": _anchor_ranges(read, entry.get("anchors"))})
    sections = header.get("sections")
    fragments = {f["anchor"]: f for f in read.fragments if isinstance(f.get("anchor"), str)}
    starts = [fragments.get(s.get("anchor"), {}).get("start") if isinstance(s, dict) else None for s in sections or []]
    for number, entry in enumerate(sections if isinstance(sections, list) else [], 1):
        if not isinstance(entry, dict):
            continue
        low = starts[number - 1]
        later = next((s for s in starts[number:] if isinstance(s, int)), len(read.source))
        ranges = chars_of_bytes(read, low, later) if isinstance(low, int) else []
        rows.append({"id": str(entry.get("id") or f"s{number}"), "kind": "section",
                     "fields": {n: entry[n] for n in ("level", "title") if n in entry}, "ranges": merged(ranges)})
    return rows


def _quote_ranges(read, at) -> list:
    """The character ranges of the quotes a format-2 row's `at` names (SPEC-097 part 9), as narrow as the quotes are."""
    ranges = []
    for pair in at if isinstance(at, list) else []:
        if isinstance(pair, list) and len(pair) == 2 and all(type(n) is int for n in pair):
            ranges += chars_of_bytes(read, pair[0], pair[1])
    return merged(ranges)


def _format_two_rows(read) -> list:
    """The rows of a format-2 header: the core, then each point, topic, outcome and mention with the ranges of its quotes (`at`), then the
    sections as format 1 gives them, with a gist and keywords where the header holds them."""
    header, rows = read.header, []
    for name in CORE_FIELDS:
        if name in header and header[name] not in (None, ""):
            rows.append({"id": name, "kind": name, "fields": {name: header[name]}, "ranges": []})
    for key, kind, names in GROUPS:
        group = header.get(key)
        for number, entry in enumerate(group if isinstance(group, list) else [], 1):
            if not isinstance(entry, dict):
                continue
            rows.append({"id": str(entry.get("id") or f"{kind}{number}"), "kind": kind,
                         "fields": {n: entry[n] for n in names if n in entry}, "ranges": _quote_ranges(read, entry.get("at"))})
    rows += [row for row in _format_one_rows(read) if row["kind"] == "section"]
    for row in rows:
        if row["kind"] == "section":
            entry = next((s for s in header.get("sections") or [] if isinstance(s, dict) and s.get("id") == row["id"]), {})
            row["fields"].update({n: entry[n] for n in ("gist", "keywords") if n in entry})
    return rows


def _compact_rows(read, note: bytes, reader) -> list:
    """The guide rows of a compact (earlier Enrich) note: the id, kind and visible fields, and the ranges of all the row's evidence spans;
    then `people` and `organizations`. The reader is asked again for the guide and the spans, which `NoteRead` does not keep."""
    from kos_graph.extraction import note as note_mod
    data = (reader or note_mod.load_reader()).read_note(note)
    fragments = {f["id"]: f for f in data.get("fragments", [])}
    spans = data.get("spans", {})
    rows = []
    for entry in data.get("guide", []):
        ranges = []
        for ids in (entry.get("evidence") or {}).values():
            for ident in ids:
                span = spans.get(ident)
                fragment = fragments.get(span["fragment"]) if span else None
                if fragment is not None:
                    ranges += chars_of_bytes(read, fragment["start"] + span["start"], fragment["start"] + span["end"])
        kind = entry.get("kind") or {"b": "summary_point", "t": "topic", "o": "outcome"}.get(str(entry["id"])[:1])
        rows.append({"id": str(entry["id"]), "kind": kind, "fields": entry.get("fields") or {}, "ranges": merged(ranges)})
    for key in ("people", "organizations"):
        names = [str(n) for n in data.get("header", {}).get(key) or []]
        if names:
            rows.append({"id": key, "kind": key, "fields": {"names": names}, "ranges": []})
    return rows


def header_draft(read, note: bytes, reader, recorded: dict | None, run: str | None = None) -> tuple:
    """`(draft, from)`: `{"from", "rows", "recorded_meeting"}` with every row of the header in its order, and `from` itself."""
    if read.header.get("enrich_format_version") == 1:
        origin, rows = "format_1", _format_one_rows(read)
    elif read.header.get("enrich_format_version") == 2:
        origin, rows = "format_2", _format_two_rows(read)
    else:
        origin = "compact"
        why = None
        try:
            rows = _compact_rows(read, note, reader)
        except Exception:                                  # a header this reader cannot give rows for: none (the reason is a fixed code)
            rows, why = [], "compact_reader_failed"
        if not rows:
            origin = "none"
            log.event(7, "harness", "HARNESS_HEADER_NONE", run=run or "-", reason=why or "compact_no_rows")
    meeting = None
    if recorded is not None:
        meeting = {"label": "M-REC", "date": recorded.get("date"),
                   "parties": [{"name": name, "role": role} for name, role in recorded.get("parties", [])]}
    return {"from": origin, "rows": rows, "recorded_meeting": meeting}, origin


def header_file(draft: dict) -> tuple:
    """`(bytes, rows kept, rows cut)`: the file within its bound, the rows kept in header order and the rest counted."""
    rows = draft["rows"]
    kept = len(rows)
    while True:
        data = dump({**draft, "rows": rows[:kept]})
        if len(data) <= pins.HEADER_MAX_BYTES or kept == 0:
            return data, kept, len(rows) - kept
        kept = max(0, min(kept - 1, int(kept * pins.HEADER_MAX_BYTES / len(data))))


# ---- the label map and the index file -----------------------------------------------------------------------------------------------


@dataclass
class LabelMap:
    """One map per note run, the same in every pass: the base labels (the candidates, or a backfill's block), then every other object the
    note may see in creation order, numbered on from one past the highest base label."""
    labels: dict = field(default_factory=dict)         # label -> object ID
    shown: dict = field(default_factory=dict)          # label -> the object as the note's allowance shows it
    base: set = field(default_factory=set)             # the labels the run's own block already holds
    order: list = field(default_factory=list)          # the labels of the file's rows: the base first, then the others in creation order

    @property
    def total(self) -> int:
        return len(self.order)


def build_label_map(index, base_labels: dict, base_shown: dict, allowance, skip=()) -> LabelMap:
    """The label map of a note run. `base_labels` and `base_shown` are the run's block's (the candidates; a backfill's block): label to object
    ID, and label to the object as shown. An object whose name came from a source the note's allowance does not allow is left out, and so is
    one of `skip` (a backfill's recorded meeting, which `M-REC` names)."""
    out = LabelMap(labels=dict(base_labels), shown=dict(base_shown), base=set(base_labels), order=[])
    for label, object_id in base_labels.items():          # a base label shows as the block shows it, else as the allowance shows the index's row
        if label in out.shown:
            out.order.append(label)
            continue
        known = index.get(object_id)
        shown = None if known is None else (known if allowance is None else allowance.known(known))
        if shown is not None:
            out.shown[label] = shown
            out.order.append(label)
    taken = set(base_labels.values()) | set(skip)
    number = 1 + max((int(label[2:]) for label in base_labels if label[2:].isdigit()), default=0)
    for known in index.all():
        if known.object_id in taken:
            continue
        shown = known if allowance is None else allowance.known(known)
        if shown is None:
            continue
        label = f"K-{number:04d}"
        number += 1
        out.labels[label], out.shown[label] = known.object_id, shown
        out.order.append(label)
    return out


def _clean(text) -> str:
    return " ".join(str(text).replace("\t", " ").replace("\r", " ").replace("\n", " ").split())


def known_file(label_map: LabelMap, view, may_be: dict | None = None) -> tuple:
    """`(bytes, rows in the file, rows left out)`: one row for each object, `label`, `type`, `name`, `aliases`, tab-separated, with a header
    row. Past 4 MiB the base rows are kept first, then the others newest first by creation until the bound."""
    def row(label):
        known = label_map.shown[label]
        mark = ""
        if may_be:                                  # SPEC-074 Amendment 6, item 5: a fifth field on the row of a narrowed object only
            from kos_graph.inbox.backfill import may_be_mark
            mark = may_be_mark(view.registry, may_be, known).replace(" | ", "\t", 1)
        return f"{label}\t{_clean(stage_blocks.type_label(view, known.type_key))}\t{_clean(known.name)}\t{'; '.join(_clean(a) for a in known.aliases)}{mark}\n"
    base = [row(label) for label in label_map.order if label in label_map.base]
    others = [row(label) for label in label_map.order if label not in label_map.base]
    size = len(KNOWN_HEADER.encode()) + sum(len(r.encode()) for r in base)
    kept = []
    for text in reversed(others):                       # newest first
        if size + len(text.encode()) > pins.KNOWN_MAX_BYTES:
            break
        kept.append(text)
        size += len(text.encode())
    kept.reverse()
    rows = [*base, *kept]
    return (KNOWN_HEADER + "".join(rows)).encode("utf-8"), len(rows), label_map.total - len(rows)


# ---- the registry, the candidates, the facts -----------------------------------------------------------------------------------------


def registry_text(view, store, allowance, records_meeting: bool, candidate_types=()) -> str:
    """`REGISTRY.md`: the pass roots, then each pass root's subtree where subtypes are hidden, the link types and value classes of every type
    shown, then the types proposed earlier and the types not to propose, for the root and link levels. System work is not shown."""
    registry = view.registry
    roots = registry.pass_roots()
    lines = ["# Object types (registry " + view.version + ", first level)", "", stage_blocks.roots_registry(view), ""]
    shown = {t.key for t in roots}
    for root in registry.roots():
        if registry.hidden_subtypes(root.key):
            subtree = registry.staged_subtree(root.key)
            shown.update(subtree)
            lines += [f"# Narrower types under {root.name}", "", stage_blocks.subtree_text(view, root.key), ""]
    shown.update({"content", *(["meeting"] if records_meeting else []), *candidate_types})
    lines += ["# Link types and value classes", "", stage_blocks.link_types_text(view, shown) or "(none)", ""]
    lines += ["# Types proposed earlier", "", "Object types:", inbox_read.pending_block(store, "root", None, allowance), "",
              "Link types:", inbox_read.pending_block(store, "link", None, allowance), ""]
    lines += ["# Do not propose", "", "Object types:", inbox_read.do_not_propose_block(store, "root", None, allowance), "",
              "Link types:", inbox_read.do_not_propose_block(store, "link", None, allowance), ""]
    return "\n".join(lines)


def candidates_text(block_text: str, recorded_text: str | None) -> str:
    lines = ["# Known objects found for this note", "", block_text or "(none)", ""]
    if recorded_text is not None:
        lines += ["# M-REC, the meeting this note records", "", recorded_text, ""]
    lines += ["# C-NOTE, this note as a source", "", C_NOTE_LINE, ""]
    return "\n".join(lines)


def facts_file(read, header_rows: int, header_cut: int, header_from: str, known_rows: int, known_total: int, known_cut: int,
               candidates: int) -> dict:
    text = read.eligible.text
    return {"chars": len(text), "bytes": len(text.encode("utf-8")), "runs": [segment.char_start for segment in read.eligible.segments],
            "fragments": [{"anchor": anchor, "range": span} for anchor, span in fragment_ranges(read)],
            "header_rows": header_rows, "header_cut": header_cut, "header_from": header_from,
            "known_rows": known_rows, "known_total": known_total, "known_cut": known_cut, "candidates": candidates}


# ---- the bundle ----------------------------------------------------------------------------------------------------------------------


@dataclass
class Base:
    """The files every pass of one note run starts from, and the numbers the prompts and the log give."""
    files: dict
    facts: dict
    source_chars: int
    source_bytes: int
    runs: int
    run_starts: list
    header_rows: int
    header_cut: int
    header_from: str
    known_rows: int
    known_total: int
    known_cut: int
    candidates: int


def build_base(read, *, header: dict, registry: str, candidates: str, label_map: LabelMap, view, candidate_count: int,
               may_be: dict | None = None) -> Base:
    """The pass files of part 2 that do not change from pass to pass. Raises `InputLimit` for a file past a hard bound."""
    source = read.eligible.text.encode("utf-8")
    header_bytes, header_kept, header_cut = header_file(header)
    known_bytes, known_rows, known_cut = known_file(label_map, view, may_be)
    facts = facts_file(read, header_kept, header_cut, header["from"], known_rows, label_map.total, known_cut, candidate_count)
    facts_bytes = dump(facts)
    registry_bytes = registry.encode("utf-8")
    if len(facts_bytes) > pins.FACTS_MAX_BYTES:
        raise InputLimit(where=FACTS_FILE)
    if len(registry_bytes) > pins.REGISTRY_MAX_BYTES:
        raise InputLimit(where=REGISTRY_FILE)
    files = {SOURCE_FILE: source, FACTS_FILE: facts_bytes, HEADER_FILE: header_bytes, REGISTRY_FILE: registry_bytes,
             CANDIDATES_FILE: candidates.encode("utf-8"), KNOWN_FILE: known_bytes}
    if sum(len(c) for c in files.values()) > pins.BUNDLE_MAX_BYTES:
        raise InputLimit(where="bundle")
    return Base(files, facts, len(read.eligible.text), len(source), len(read.eligible.segments),
                [segment.char_start for segment in read.eligible.segments], header_kept, header_cut, header["from"], known_rows,
                label_map.total, known_cut, candidate_count)


def compact(item: dict) -> dict:
    """SPEC-326 A3: an item as the model is asked to write it: an optional field that holds its default (`modality` asserted, no `speaker`,
    `aspect`, `doer_text`, `context_quote`, `reading`, `change` or `previous_as_written`) is left out."""
    if not isinstance(item, dict):
        return item
    drop = {k for k in ("aspect", "speaker", "doer_text", "context_quote", "reading", "change", "previous_as_written")
            if k in item and item[k] in (None, "", [], {})}
    if item.get("modality") == "asserted":
        drop.add("modality")
    return {k: v for k, v in item.items() if k not in drop}


def previous_file(items: list) -> bytes:
    """`PREVIOUS.json` (layout `harness-passes-3`): one item on each line, no indentation, in the compact form."""
    if not items:
        return b'{"items": []}\n'
    lines = [json.dumps(compact(item), ensure_ascii=False, default=str) for item in items]
    return ('{"items": [\n' + ",\n".join(lines) + "\n]}\n").encode("utf-8")


def review_files(base: Base, previous: dict, remarks: list) -> dict:
    """The files of a review pass: the base, the whole `PREVIOUS.json` and `REMARKS.json`. Raises `InputLimit` when one of the two is past its
    bound or the bundle is past 24 MiB."""
    previous_bytes, remarks_bytes = previous_file(previous["items"]), dump(remarks)
    if len(previous_bytes) > pins.REVIEW_FILE_MAX_BYTES or len(remarks_bytes) > pins.REVIEW_FILE_MAX_BYTES:
        raise InputLimit(where="review")
    files = {**base.files, PREVIOUS_FILE: previous_bytes, REMARKS_FILE: remarks_bytes}
    if sum(len(c) for c in files.values()) > pins.BUNDLE_MAX_BYTES:
        raise InputLimit(where="bundle")
    return files


def listing(files: dict) -> dict:
    """The names and byte counts of the files: what `HARNESS_PASS_STARTED` logs and a call row keeps."""
    return {name: len(content) for name, content in sorted(files.items())}


def copy_block(block, extra: dict, shown: dict):
    """A candidate block with the index labels a pass named added: its own copy of `labels` and `entries`."""
    labels = {**block.labels, **extra}
    entries = [*block.entries, *((label, shown[label]) for label in extra)]
    return dataclasses.replace(block, labels=labels, entries=entries)

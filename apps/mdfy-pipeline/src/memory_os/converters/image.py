"""Turn a verified picture source into a note: local layer, page-model readings and evidence."""

from dataclasses import dataclass
from time import monotonic

import yaml

from ..language import language_hint
from ..markdown_escape import escape_block
from ..not_run import note_not_run
from ..notes import enrich_note
from ..section_evidence import document_credits
from ..visual_evidence import validate_visual_answer
from ..visual_input import (PictureInfo, PictureRefusal, VisualReading, VisualRefusal, inspect_picture,
                            normalize_picture, open_visual_session, read_visual)
from ..visual_render import callout_rows, render_block
from ..visual_structure import Merge, check_structure, merge_legend, validate_structure_shape

READER = "pillow"
UNIT = "picture"
KINDS = ("transcription", "description")
MODES = {"transcription": "scan", "description": "mixed"}
ENTRY_KEYS = {"transcription", "description", "reason", "structure"}


class ImageConversionError(Exception):
    """An anticipated conversion failure with a stable reason code."""

    def __init__(self, reason: str, error_class: str = "", stage: str = "inspect"):
        super().__init__(reason)
        self.error_class = error_class
        self.stage = stage


@dataclass(frozen=True)
class Assembled:
    markdown: str
    body: str
    spans: list
    reading_ranges: list
    transcription_ranges: list[tuple[int, int, int]]


@dataclass(frozen=True)
class Converted:
    info: PictureInfo
    assembled: Assembled
    markdown: str
    provenance: dict
    pictures: dict
    model: str | None


def _blocks(texts: dict, number: int, multiple: bool):
    entry = texts[number]
    if multiple:
        yield f"## Picture {number}", None
    if entry["transcription"]:
        yield entry["transcription"], "transcription"
    if entry["description"]:
        yield f"### Visual content (picture {number})", None
        yield entry["description"], "description"
    if not entry["transcription"] and not entry["description"]:
        yield f"*Picture {number} not read: {entry['reason']}.*", None


def assemble_body(units, texts: dict) -> tuple[str, list, dict]:
    """Return the body, its spans and the byte range of every accepted reading."""
    parts, spans, ranges = [], [], {}
    offset = 0

    def add(text):
        nonlocal offset
        parts.append(text)
        offset += len(text.encode("utf-8"))

    for index, unit in enumerate(units):
        start = offset
        for position, (text, kind) in enumerate(_blocks(texts, unit.ordinal, len(units) > 1)):
            if position:
                add("\n\n")
            begin = offset
            add(text)
            if kind:
                ranges[(unit.ordinal, kind)] = (begin, offset)
        if index < len(units) - 1:
            add("\n\n")
        spans.append({"start_byte": start, "end_byte": offset, "picture": unit.ordinal, "eligible": False})
    add("\n")
    spans[-1]["end_byte"] = offset
    return "".join(parts), spans, ranges


def render_image_note(info: PictureInfo, sha256: str, size_bytes: int, body: str) -> str:
    """Write the header in the layout the specification measures, then the body."""
    header = {"kind": "image", "media_type": info.media_type, "sha256": sha256, "size_bytes": size_bytes,
              "converter": READER, "picture_format": info.picture_format,
              "pictures": [{"picture": unit.ordinal, "width": unit.width, "height": unit.height}
                           for unit in info.units]}
    if info.frames_ignored:
        header["frames_ignored"] = info.frames_ignored
    if info.captured_at:
        header["captured_at"] = info.captured_at
    return f"---\n{yaml.safe_dump(header, sort_keys=False, allow_unicode=True)}---\n\n{body}"


@dataclass(frozen=True)
class UnitView:
    shown: str | None      # the transcription as the body shows it (legend merged)
    block: str | None      # the description block
    checked: object = None
    merge: Merge | None = None


def unit_view(entry: dict, *, strict: bool = False) -> UnitView:
    """Re-run the check, the rendering and the legend merge for one stored unit."""
    structure, transcription, description = entry["structure"], entry["transcription"], entry["description"]
    if structure is None:
        return UnitView(transcription, description)
    validate_structure_shape(structure)
    checked = check_structure(structure, transcription)
    block = render_block(checked)
    if strict and (block != description or checked.abstained):
        raise ValueError("invalid_structure")
    shown, merge = transcription, None
    if checked.view == "callouts" and transcription:
        merge = merge_legend(transcription, [(row["number"], row["name"]) for row in callout_rows(checked.callouts)])
        shown = merge.text
    return UnitView(shown, block, checked, merge)


def reground(text: str, claims: list, credits: list):
    """Keep the claims and credits that still ground in the (merged) transcription."""
    answer = validate_visual_answer({"text": text, "claims": claims, "credits": credits}, allow_ungrounded=True)
    return answer["claims"], answer["credits"]


def evidence_records(ranges: dict, raw: dict, placed: dict, maps: dict, evidence: dict, *, strict: bool):
    """Place validated claims and credits at their bytes in the unmarked body.

    Grounding runs on the raw reading; the map gives the escaped bytes, and the published quote is exactly the
    escaped body slice of its range.
    """
    claims, credits = [], []
    for (number, kind), (start, _) in sorted(ranges.items()):
        entry = (evidence.get(number) or {}).get(kind)
        if not entry or not (entry["claims"] or entry["credits"]):
            continue
        text, escaped, offsets = raw[number][kind], placed[number][kind], maps[number][kind]
        answer = validate_visual_answer({**entry, "text": text}, mixed=kind == "description",
                                        allow_ungrounded=not strict)
        if strict and (answer["text"] != text or len(answer["claims"]) != len(entry["claims"])
                       or len(answer["credits"]) != len(entry["credits"])):
            raise ValueError("invalid_visual_evidence")
        for target, rows in ((claims, answer["claims"]), (credits, answer["credits"])):
            for record in rows:
                first = text.index(record["quote"])
                last = first + len(record["quote"])
                shown = escaped[offsets[first]:offsets[last]]
                offset = start + len(escaped[:offsets[first]].encode("utf-8"))
                fields = {key: value for key, value in record.items() if key != "quote"}
                target.append({**fields, "evidence": {"quote": shown, "source": "page_model", "picture": number,
                                                      "start_byte": offset,
                                                      "end_byte": offset + len(shown.encode("utf-8"))}})
    return claims, credits


def evidence_fields(claims: list, credits: list) -> dict:
    if not claims and not credits:
        return {}
    by_picture = {}
    for record in claims:
        by_picture.setdefault(record["evidence"]["picture"], []).append(record)
    return {"evidence_version": 1,
            "document_credits": document_credits({None: {"credits": credits}}),
            "picture_evidence": [{"picture": number, "claims": rows} for number, rows in by_picture.items()]}


def build_note(info: PictureInfo, sha256: str, size_bytes: int, texts: dict, evidence: dict, *,
               strict: bool) -> Assembled:
    shown, raw, maps = {}, {}, {}
    for number, entry in texts.items():
        view = unit_view(entry, strict=strict)
        text, text_map = escape_block(view.shown, with_map=True) if view.shown else ("", None)
        if entry["structure"] is None:
            block, block_map = escape_block(view.block, with_map=True) if view.block else ("", None)
        else:
            block, block_map = render_block(view.checked, escape=True), None
        shown[number] = {"transcription": text, "description": block, "reason": entry["reason"]}
        raw[number] = {"transcription": view.shown, "description": view.block}
        maps[number] = {"transcription": text_map, "description": block_map}
    body, spans, ranges = assemble_body(info.units, shown)
    markdown = render_image_note(info, sha256, size_bytes, body)
    fields = evidence_fields(*evidence_records(ranges, raw, shown, maps, evidence, strict=strict))
    if fields:
        markdown = enrich_note(markdown, fields)
    transcriptions = sorted((number, *bounds) for (number, kind), bounds in ranges.items()
                            if kind == "transcription")
    return Assembled(markdown, body, spans, sorted(ranges.values()), transcriptions)


def convert_picture(content: bytes, sha256: str, roles, event, *, describe_mode: str | None = None) -> Converted:
    """Inspect, read the admitted units and render the note. `event(importance, block, **facts)` is the trace."""
    info = inspect_picture(content, None)
    if isinstance(info, PictureRefusal):
        facts = {"stage": "inspect", "reason": info.reason, "error_class": info.error_class}
        if info.limit:
            facts["limit_kind"] = info.limit
        event(9, "PICTURE_REFUSED", **facts, decoder_warnings=info.decoder_warnings,
              decoder_stderr_bytes=info.decoder_stderr_bytes)
        raise ImageConversionError(info.reason, info.error_class)
    event(9, "PICTURE_INSPECTED", format=info.picture_format, units=len(info.units),
          frames_ignored=info.frames_ignored, captured=int(info.captured_at is not None),
          capture_invalid=info.capture_invalid, exif_tags_dropped=info.exif_tags_dropped,
          declared_matches="none" if info.declared_matches is None else int(info.declared_matches),
          decoder_warnings=info.decoder_warnings, decoder_stderr_bytes=info.decoder_stderr_bytes,
          memory_guard=info.memory_guard, duration_ms=info.duration_ms)

    session = open_visual_session(roles, sha256)
    decoded: dict = {}
    spent = {unit.ordinal: 0.0 for unit in info.units}
    results = {unit.ordinal: {} for unit in info.units}   # kind -> VisualReading | reason

    def picture(number):
        if number not in decoded:
            normalized = normalize_picture(content, None, unit=number, session=session)
            if isinstance(normalized, PictureRefusal):
                if normalized.reason != "model_budget":
                    facts = {"picture": number, "stage": "normalize", "reason": normalized.reason,
                             "error_class": normalized.error_class}
                    if normalized.limit:
                        facts["limit_kind"] = normalized.limit
                    event(9, "PICTURE_REFUSED", **facts, decoder_warnings=normalized.decoder_warnings,
                          decoder_stderr_bytes=normalized.decoder_stderr_bytes)
            else:
                event(9, "PICTURE_NORMALIZED", picture=number, width=normalized.width, height=normalized.height,
                      bytes_count=len(normalized.data), steps=normalized.steps, pixel_mode=normalized.mode,
                      decoder_warnings=normalized.decoder_warnings,
                      decoder_stderr_bytes=normalized.decoder_stderr_bytes,
                      memory_guard=normalized.memory_guard, duration_ms=normalized.duration_ms)
            decoded[number] = normalized
        return decoded[number]

    describe_mode = "mixed" if describe_mode == "mixed" else "describe"
    admitted: set = set()     # the units with a reading that passed `admit`

    def attempt(number, kind, language, transcription=None):
        began = monotonic()
        mode = describe_mode if kind == "description" else MODES[kind]
        try:
            refusal = session.admit(UNIT, number, mode, decoded=number in decoded)
            if refusal is not None:
                return refusal.reason
            admitted.add(number)
            known = decoded.get(number)
            if isinstance(known, PictureRefusal):
                return known.reason
            reused = session.reuse(content, number, mode, number, event, language=language,
                                   transcription=transcription if mode == "describe" else None)
            if reused is not None:
                return reused
            normalized = picture(number)
            if isinstance(normalized, PictureRefusal):
                if normalized.reason == "model_budget":
                    session.record("model_budget", number, mode)   # the decode budget, as `admit` would have said
                return normalized.reason
            outcome = read_visual(UNIT, number, normalized, "", session, event, mode=mode, language=language,
                                  transcription=transcription if mode == "describe" else None,
                                  use_transcription=transcription is not None)
            return outcome.reason if isinstance(outcome, VisualRefusal) else outcome
        finally:
            spent[number] += monotonic() - began

    setting = session.roles.visual_language
    for unit in info.units:
        results[unit.ordinal]["transcription"] = attempt(unit.ordinal, "transcription", setting)
    for unit in info.units:
        first = results[unit.ordinal]["transcription"]
        # The transcription is not native text: it only sets the language code of the description.
        hint = None if isinstance(first, str) else language_hint(first.text)
        results[unit.ordinal]["description"] = attempt(
            unit.ordinal, "description", hint or setting, None if isinstance(first, str) else first.text)

    session.summarize(event)
    texts, evidence, readings, provenance_readings = {}, {}, [], {}
    structured = fallbacks = 0
    for unit in info.units:
        number = unit.ordinal
        outcome = results[number]
        described = outcome["description"]
        texts[number] = {kind: None if isinstance(outcome[kind], str) else outcome[kind].text for kind in KINDS}
        texts[number]["reason"] = outcome["transcription"] if isinstance(outcome["transcription"], str) else None
        texts[number]["structure"] = None if isinstance(described, str) else described.structure
        evidence[number] = {kind: {"claims": outcome[kind].claims, "credits": outcome[kind].credits}
                            for kind in KINDS if not isinstance(outcome[kind], str)
                            and (outcome[kind].claims or outcome[kind].credits)}
        if texts[number]["structure"] is not None:
            view = unit_view(texts[number])
            checked, merge = view.checked, view.merge or Merge(texts[number]["transcription"] or "")
            dropped = {"merge_dropped_claims": 0, "merge_dropped_credits": 0}
            first = outcome["transcription"]
            if not isinstance(first, str) and view.shown != first.text:
                claims, credits = reground(view.shown or "", first.claims, first.credits)
                dropped = {"merge_dropped_claims": len(first.claims) - len(claims),
                           "merge_dropped_credits": len(first.credits) - len(credits)}
                evidence[number]["transcription"] = {"claims": claims, "credits": credits}
                if not (claims or credits):
                    del evidence[number]["transcription"]
            if checked.fallback != "none":
                event(9, "PICTURE_STRUCTURE_FALLBACK", picture=number, kind=described.kind, reason=checked.fallback)
            event(9, "PICTURE_STRUCTURE_VALIDATED", picture=number, kind=described.kind,
                  fallback=checked.fallback, **checked.counts, **checked.drops,
                  legend_lines_merged=merge.legend_lines_merged, number_lines_merged=merge.number_lines_merged,
                  legend_rows_unmerged=merge.legend_rows_unmerged, **dropped)
            structured += checked.view in ("diagram", "callouts", "chart")
            fallbacks += checked.fallback != "none"
        status = {kind: "accepted" if not isinstance(outcome[kind], str) else outcome[kind] for kind in KINDS}
        readings.append({"picture": number, **status,
                         "kind": "none" if isinstance(described, str) or not described.kind else described.kind,
                         "fallback": "none" if isinstance(described, str) else described.fallback})
        provenance_readings[str(number)] = dict(texts[number])
        accepted = sum(value == "accepted" for value in status.values())
        if not accepted:
            note_not_run(status["transcription"])
        settled = sum(value in ("accepted", "model_abstained") for value in status.values())
        if number in admitted:
            event(9, "PICTURE_FINISHED", picture=number,
                  outcome="read" if accepted and settled == 2 else "partial" if accepted else "unread",
                  transcription=status["transcription"], description=status["description"],
                  duration_ms=int(spent[number] * 1000))

    note = build_note(info, sha256, len(content), texts, evidence, strict=True)
    import hashlib
    note_sha = hashlib.sha256(note.markdown.encode("utf-8")).hexdigest()
    transcribed = sum(not isinstance(r["transcription"], str) for r in map(results.get, results))
    described = sum(not isinstance(r["description"], str) and bool(r["description"].text)
                    for r in map(results.get, results))
    pictures = {"units": len(info.units), "transcribed": transcribed, "described": described,
                "structured": structured, "fallbacks": fallbacks,
                "unread": sum(all(isinstance(v, str) for v in r.values()) for r in results.values()),
                "requests": session.requests, "readings": readings}
    provenance = {"epoch": 0, "note_sha256": note_sha, "spans": note.spans, "readings": provenance_readings,
                  "visual_evidence": {str(number): value for number, value in evidence.items() if value}}
    model = roles.page if (transcribed or any(not isinstance(r['description'], str) for r in results.values())) and roles is not None else None
    return Converted(info, note, note.markdown, provenance, pictures, model)


def reverify_note(content: bytes, sha256: str, note: str, provenance: dict) -> Assembled:
    """Rebuild the note from fresh headers and the saved readings. Raises ValueError on any difference."""
    import hashlib
    info = inspect_picture(content, None)
    if isinstance(info, PictureRefusal):
        raise ValueError("image_reading_invalid")
    try:
        saved = provenance["readings"]
        texts = {}
        for unit in info.units:
            entry = saved[str(unit.ordinal)]
            if set(entry) != ENTRY_KEYS:
                raise ValueError()
            texts[unit.ordinal] = {key: entry[key] for key in sorted(ENTRY_KEYS)}
            for key in KINDS:
                if texts[unit.ordinal][key] is not None and not isinstance(texts[unit.ordinal][key], str):
                    raise ValueError()
        if set(saved) != {str(unit.ordinal) for unit in info.units}:
            raise ValueError()
        raw = provenance["visual_evidence"]
        evidence = {int(number): value for number, value in raw.items()}
        if any(number not in texts for number in evidence):
            raise ValueError()
        rebuilt = build_note(info, sha256, len(content), texts, evidence, strict=True)
        if (rebuilt.markdown != note or rebuilt.spans != provenance["spans"]
                or provenance["note_sha256"] != hashlib.sha256(note.encode("utf-8")).hexdigest()):
            raise ValueError()
    except (KeyError, TypeError, AttributeError, ValueError):
        raise ValueError("image_reading_invalid") from None
    return rebuilt

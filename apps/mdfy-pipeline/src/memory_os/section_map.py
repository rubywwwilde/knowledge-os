"""Build a source-grounded section map over a converted document body."""

import re
from collections import Counter
from collections.abc import Callable

from .facts import (
    collapse_facts, discovery_counts, fact_bound, ground, number as number_facts, read_lists, shape_fault,
)
from .section_evidence import (
    _find_quote, document_credits, evidence_fault, reference_heading, text_fault, validate_evidence,
)
from .section_render import render_sections, section_prefix
from .section_models import _keyword_options, absorb_discovery, call_counter, run_units
from .section_windows import Rejection, SectionMapError, SectionSource, Window


MAX_SECTIONS = 2_048  # the text schema's per-answer bound and the text route's total (text_fragments.py)
MAX_PDF_SECTIONS = 8_192  # a PDF's total of sections, only a guard (SPEC-072)
Discovery = Callable[..., list[dict]]
_CLAIM_WRAP = re.compile(r" *[\r\n\t\u2028\u2029][ \r\n\t\u2028\u2029]*")


def _single_line_claims(claims):
    """Fold line wrapping in generated prose while preserving literal quotes and field limits."""
    normalized = []
    for row in claims:
        if type(row) is dict:
            row = row.copy()
            for key, limit in (("subject", 160), ("relation", 160), ("object", 400), ("attribution", 240)):
                value = row.get(key)
                if text_fault(value, limit) == "control":
                    row[key] = _CLAIM_WRAP.sub(" ", value).strip(" ")
        normalized.append(row)
    return normalized


def _section_keywords(proposed, pieces, index, tags, reject, omitted):
    """Keep exact one-line copies from this section; recovery may select local literals."""
    kept = []
    controlled = False
    for keyword in proposed:
        if text_fault(keyword, 80) == "control":
            controlled = True
        elif any(keyword in piece for piece in pieces):
            kept.append(keyword)
    if len(kept) == len(proposed):
        return kept
    if not kept and ("attempt" in tags or "part" in tags):
        options = _keyword_options("\n\n".join(pieces), 8)
        kept = [term for term in options if not text_fault(term, 80)
                and any(term in piece for piece in pieces)][:3]
    if not kept:
        check, rule = ("keywords", "control") if controlled else ("keyword_grounding", "grounding")
        reject(check, index, "keywords", rule)
    omitted("keyword_grounding")
    return kept


def _validated_sections(result, source: SectionSource, window: Window, number, trace, references, tags,
                        native_evidence, native_source, scan_pages):
    tags = tags or {}

    def reject(check, index, field, rule):
        raise Rejection(check, index, field, rule)

    if not isinstance(result, list):
        reject("empty", 0, "answer", "type")
    if not result:
        reject("empty", 0, "answer", "count")
    previous = 0
    claims_by_section = []
    for index, entry in enumerate(result):
        if type(entry) is not dict:
            reject("fields", index + 1, "answer", "type")
        if entry.keys() != {"start", "title", "summary", "keywords", "credits", "claims"}:
            reject("fields", index + 1, "answer", "keys")
        start = entry["start"]
        keywords = entry["keywords"]
        if type(start) is not int:
            reject("start", index + 1, "start", "type")
        if not previous < start <= len(window.positions) or (index == 0 and start != 1):
            reject("start", index + 1, "start", "order")
        for field, limit in (("title", 160), ("summary", 400)):
            if rule := text_fault(entry[field], limit):
                reject("metadata", index + 1, field, rule)
        if type(keywords) is not list:
            reject("keywords", index + 1, "keywords", "type")
        if not 1 <= len(keywords) <= 8:
            reject("keywords", index + 1, "keywords", "count")
        for keyword in keywords:
            if (rule := text_fault(keyword, 80)) and rule != "control":
                reject("keywords", index + 1, "keywords", rule)
        if len(set(keywords)) != len(keywords):
            reject("keywords", index + 1, "keywords", "format")
        claims = entry["claims"]
        fault = evidence_fault(entry["credits"], claims)
        if fault == ("claims", "control"):
            claims = _single_line_claims(claims)
            fault = evidence_fault(entry["credits"], claims)
        if fault:
            reject("evidence_fields", index + 1, *fault)
        claims_by_section.append(claims)
        previous = start
    starts = [window.positions[entry["start"] - 1] for entry in result]
    for index, (entry, start, end) in enumerate(zip(result, starts, (*starts[1:], window.end), strict=True), 1):
        pieces = tuple(source.source_parts(start, end))
        def reject_evidence(check):
            if trace:
                trace(9, "SECTION_EVIDENCE_REJECTED", phase="discovery", window=number,
                      record=index, check=check, **tags)

        keywords = _section_keywords(entry["keywords"], pieces, index, tags, reject, reject_evidence)
        credits, claims = validate_evidence(
            source, start, end, entry["credits"], claims_by_section[index - 1], reject_evidence, references,
            native_source=native_source, scan_pages=scan_pages,
        ) if native_evidence else ([], [])
        yield source.byte_at(start), {
            "title": entry["title"], "summary": entry["summary"], "keywords": keywords,
            "credits": credits, "claims": claims,
        }


def _grounded_facts(result, source, window, number, trace, tags, scan_pages):
    """The facts of a discovery answer, grounded; each carries the local ordinal of its section as `owner`."""
    raw = getattr(result, "facts", None)
    if raw is None:
        return []
    collapse_facts(raw)  # only fact statements and values lose their line breaks; section metadata keeps SPEC-005's rule
    if fault := shape_fault(raw, fact_bound(window.end - window.start)):
        raise Rejection("fact_shape", 0, *fault)
    raw = read_lists(raw)
    starts = [source.byte_at(window.positions[entry["start"] - 1]) for entry in result]
    runs = tuple(source.evidence_runs(window.start, window.end))
    record = 0

    def reject(check):
        if trace:
            trace(9, "SECTION_EVIDENCE_REJECTED", phase="discovery", window=number, record=record,
                  check=check, **tags)

    def find(quote):
        match = _find_quote(quote, runs, scan_pages=scan_pages)
        if match is None:
            return None
        evidence = match[1]
        owner = max(i for i, lo in enumerate(starts) if lo <= evidence["start_byte"])
        if owner + 1 < len(starts) and evidence["end_byte"] > starts[owner + 1]:
            return None
        return owner, dict(evidence)

    grounded = []
    for record, row in enumerate(raw, 1):
        grounded.extend(ground([row], find, reject))
    return grounded


def build_section_map(
    body: str, spans: list[dict], discover: Discovery, trace=None, *, recover: bool, paginated: bool = True, models=None,
    native_evidence: bool = True, scan_pages=(), budget=None,
) -> tuple[dict, str]:
    """Return the canonical mapping and marked body, or ({}, body) without eligible text.

    With `recover=True` a rejected answer is asked again and its window split through `models`, the
    request layer behind `discover`. `recover=False` is a deliberate choice: a rejected answer ends
    the map at once, and a unit gets one answer and no retry of either kind (a timeout ends the description
    at once). With `recover=True` the windows run up to six at once, results kept in order (SPEC-072); with
    `recover=False` one at a time.
    """
    if recover and models is None:
        raise ValueError("recovery needs the request layer")
    source = SectionSource(body, spans, paginated=paginated)
    if not source.stream.strip():
        return {}, body
    sections = []
    native_source = None
    if native_evidence and scan_pages:
        native_spans = [dict(span, eligible=False) if span["page"] in scan_pages else span for span in spans]
        native_source = SectionSource(body, native_spans, paginated=paginated)
    references = reference_heading((native_source or source).stream)

    def candidates_of(unit):
        stops = (*unit.positions[1:], unit.end)
        return [
            (candidate, source.stream[start:end])
            for candidate, (start, end) in enumerate(zip(unit.positions, stops, strict=True), 1)
        ]

    def parse(number, unit, result, tags):
        # Validate the whole answer before any of it is kept.
        sections_parsed = list(
            _validated_sections(result, source, unit, number, trace, references, tags,
                                native_evidence, native_source, scan_pages)
        )
        found = _grounded_facts(result, source, unit, number, trace, tags, scan_pages) if native_evidence else []
        return sections_parsed, found

    pending = []
    fact_counts = getattr(models, "fact_counts", None)

    def commit(number, unit, parsed, tags):
        parsed, found = parsed
        # Made here, in order, because it depends on what the earlier windows kept (SPEC-072).
        if len(sections) + len(parsed) > MAX_PDF_SECTIONS:
            raise SectionMapError("section_map_limit")
        pending.extend((len(sections) + fact.pop("owner") + 1, fact) for fact in found)
        sections.extend(parsed)
        if fact_counts is not None:
            fact_counts["discovered"] += len(found)
        if trace:
            trace(9, "SECTION_WINDOW_VALIDATED", phase="discovery", window=number,
                  sections=len(parsed), total_sections=len(sections), facts=len(found), **discovery_counts(found),
                  grounded_credits=sum(len(row["credits"]) for _, row in sections[-len(parsed):]),
                  grounded_claims=sum(len(row["claims"]) for _, row in sections[-len(parsed):]), **tags)

    # Every window is listed before the first request, so a body that cannot be cut fails before any model sees it.
    windows = list(source.windows())
    if budget is not None:
        budget(len(windows))  # the description's budget is set once its windows are counted (SPEC-072)

    def work(item, keep):
        number, window = item

        def prepare(unit, tags):
            if trace:
                trace(8, "SECTION_WINDOW_PREPARED", phase="discovery", window=number,
                      stream_start=unit.start, stream_end=unit.end, characters=unit.end-unit.start,
                      candidates=len(unit.positions), **tags)

        def ask(unit, note, tags):
            if not recover:
                return discover(candidates_of(unit))
            return discover(candidates_of(unit), number=number, note=note, **tags)

        prepare(window, {})
        absorb_discovery(trace, calls, number, window, ask=ask,
                         parse=lambda unit, result, tags: parse(number, unit, result, tags),
                         prepare=prepare, commit=lambda unit, parsed, tags: keep(number, unit, parsed, tags),
                         recover=recover)

    calls = call_counter(models)
    run_units(models if recover else None, enumerate(windows, 1), work, commit)

    positions = [0, *(start for start, _ in sections[1:]), len(source.raw)]
    prefix = section_prefix(body)
    toc = {}
    for number, ((_, metadata), start, end) in enumerate(
        zip(sections, positions[:-1], positions[1:], strict=True), 1
    ):
        identifier = f"{prefix}{number}"
        toc[identifier] = {
            "anchor": f"#{identifier}", **metadata, "start_byte": start, "end_byte": end,
            **source.coverage(start, end),
        }
    ordinals = Counter()
    for ordinal, fact in pending:
        fact["owner"] = f"{prefix}{ordinal}"
    for fact in number_facts([fact for _, fact in pending], ordinals):
        toc[fact["id"].rsplit(".k", 1)[0]].setdefault("facts", []).append(fact)
    marked = render_sections(source.raw, prefix, toc)
    if trace:
        eligible = sum(entry["eligible_bytes"] for entry in toc.values())
        trace(9, "SECTION_BODY_VERIFIED", phase="publication", sections=len(toc),
              body_bytes=len(source.raw), eligible_bytes=eligible, local_bytes=len(source.raw)-eligible,
              **({"first_page": next(iter(toc.values()))["first_page"],
                  "last_page": next(reversed(toc.values()))["last_page"]} if paginated else {}))
    return toc, marked

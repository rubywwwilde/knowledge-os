"""Build a source-grounded section map over a converted document body."""

from collections.abc import Callable

from collections import Counter

from .facts import (
    collapse_facts, discovery_counts, fact_bound, ground, number as number_facts, read_lists, shape_fault,
)
from .section_evidence import (
    _find_quote, document_credits, evidence_fault, reference_heading, text_fault, validate_evidence,
)
from .section_render import render_sections, section_prefix
from .section_models import absorb_discovery
from .section_windows import Rejection, SectionMapError, SectionSource, Window


MAX_SECTIONS = 2_048
Discovery = Callable[..., list[dict]]


def _validated_sections(result, source: SectionSource, window: Window, number, trace, references, tags=None):
    tags = tags or {}

    def reject(check, index, field, rule):
        raise Rejection(check, index, field, rule)

    if not isinstance(result, list):
        reject("empty", 0, "answer", "type")
    if not result:
        reject("empty", 0, "answer", "count")
    previous = 0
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
            if rule := text_fault(keyword, 80):
                reject("keywords", index + 1, "keywords", rule)
        if len(set(keywords)) != len(keywords):
            reject("keywords", index + 1, "keywords", "format")
        if fault := evidence_fault(entry["credits"], entry["claims"]):
            reject("evidence_fields", index + 1, *fault)
        previous = start
    starts = [window.positions[entry["start"] - 1] for entry in result]
    for index, (entry, start, end) in enumerate(zip(result, starts, (*starts[1:], window.end), strict=True), 1):
        pieces = tuple(source.source_parts(start, end))
        if not all(any(keyword in piece for piece in pieces) for keyword in entry["keywords"]):
            reject("keyword_grounding", index, "keywords", "grounding")
        def reject_evidence(check):
            if trace:
                trace(9, "SECTION_EVIDENCE_REJECTED", phase="discovery", window=number,
                      record=index, check=check, **tags)

        credits, claims = validate_evidence(
            source, start, end, entry["credits"], entry["claims"], reject_evidence, references,
        )
        yield source.byte_at(start), {
            "title": entry["title"], "summary": entry["summary"], "keywords": entry["keywords"],
            "credits": credits, "claims": claims,
        }


def _grounded_facts(result, source, window, number, trace, tags):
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
        match = _find_quote(quote, runs)
        if match is None:
            return None
        evidence = match[1]
        owner = max(i for i, lo in enumerate(starts) if lo <= evidence["start_byte"])
        return owner, dict(evidence)

    grounded = []
    for record, row in enumerate(raw, 1):
        grounded.extend(ground([row], find, reject))
    return grounded


def build_section_map(
    body: str, spans: list[dict], discover: Discovery, trace=None, *, recover: bool, paginated: bool = True, models=None,
) -> tuple[dict, str]:
    """Return the canonical mapping and marked body, or ({}, body) without eligible text.

    With `recover=True` a rejected answer is asked again and its window split through `models`, the
    request layer behind `discover`. `recover=False` is a deliberate choice: a rejected answer ends
    the map at once.
    """
    if recover and models is None:
        raise ValueError("recovery needs the request layer")
    source = SectionSource(body, spans, paginated=paginated)
    if not source.stream.strip():
        return {}, body
    sections = []
    references = reference_heading(source.stream)

    def candidates_of(unit):
        stops = (*unit.positions[1:], unit.end)
        return [
            (candidate, source.stream[start:end])
            for candidate, (start, end) in enumerate(zip(unit.positions, stops, strict=True), 1)
        ]

    def parse(number, unit, result, tags):
        if isinstance(result, list) and len(sections) + len(result) > MAX_SECTIONS:
            raise SectionMapError("section_map_limit")
        # Validate the whole answer before any of it is kept.
        sections_parsed = list(_validated_sections(result, source, unit, number, trace, references, tags))
        return sections_parsed, _grounded_facts(result, source, unit, number, trace, tags)

    pending = []
    fact_counts = getattr(models, "fact_counts", None)

    def commit(number, unit, parsed, tags):
        parsed, found = parsed
        pending.extend((len(sections) + fact.pop("owner") + 1, fact) for fact in found)
        sections.extend(parsed)
        if fact_counts is not None:
            fact_counts["discovered"] += len(found)
        if trace:
            trace(9, "SECTION_WINDOW_VALIDATED", phase="discovery", window=number,
                  sections=len(parsed), total_sections=len(sections), facts=len(found), **discovery_counts(found),
                  grounded_credits=sum(len(row["credits"]) for _, row in sections[-len(parsed):]),
                  grounded_claims=sum(len(row["claims"]) for _, row in sections[-len(parsed):]), **tags)

    for number, window in enumerate(source.windows(), 1):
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
        absorb_discovery(trace, lambda: getattr(models, "calls", 0), number, window, ask=ask,
                         parse=lambda unit, result, tags: parse(number, unit, result, tags),
                         prepare=prepare, commit=lambda unit, parsed, tags: commit(number, unit, parsed, tags),
                         recover=recover)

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

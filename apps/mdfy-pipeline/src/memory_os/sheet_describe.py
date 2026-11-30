"""Bind a stored spreadsheet conversion to the native spans safe for the shared guide."""

import os
from dataclasses import dataclass

from . import sheet_reader
from .model_roles import text_limit_of
from .notes import split_note
from .reader import SourceError, _identity, check_source_identity
from .section_windows import SectionMapError, SectionSource


@dataclass(frozen=True)
class SheetDescriptionSource:
    operation_id: str
    reason: str | None
    identity: tuple[int, int, int, int, int] | None = None
    fragment_source: SectionSource | None = None


def _description_spans(body, spans, allowed):
    """Keep numbered table lines independently selectable in both discovery and source review."""
    raw = body.encode("utf-8")
    projected = []
    for span in spans:
        start, end = span["start_byte"], span["end_byte"]
        eligible = span["eligible"] and (allowed is None or span["sheet"] in allowed)
        if eligible and raw.startswith(b"| # | ", start, end):
            at = start
            while (lf := raw.find(b"\n", at, end)) != -1:
                projected.append({"start_byte": at, "end_byte": lf + 1, "eligible": True})
                at = lf + 1
            start = at
        if start < end:
            projected.append({"start_byte": start, "end_byte": end, "eligible": eligible})
    return projected


def withhold_workbook_quantities(fragments, models, trace):
    """Workbook numbers use guide statements that can cite their role and value separately."""
    omitted = 0
    for fragment in fragments.values():
        old = fragment.get("facts", ())
        kept = [fact for fact in old if fact["kind"] != "quantity"]
        if len(kept) != len(old):
            fragment["facts"] = kept
            omitted += len(old) - len(kept)
    if omitted:
        models.fact_counts["dropped"] += omitted
        trace(9, "SHEET_FACTS_WITHHELD", kind="quantity", check="separate_role_evidence", count=omitted)


def reverify_sheet(item, roles, base, provenance):
    """Re-derive the full local note and then project the reverified spans by sheet ordinal."""
    kind, path, digest = item["kind"], item["source"], item["sha256"]
    workbook = kind == "xlsx"
    invalid_reason = f"{kind}_note_invalid"
    spans = provenance["spans"]
    keys = {"start_byte", "end_byte", "eligible"} | ({"sheet"} if workbook else set())
    if type(spans) is not list or any(
        type(span) is not dict or span.keys() != keys or type(span["eligible"]) is not bool
        or any(type(span[key]) is not int for key in keys - {"eligible"}) for span in spans
    ):
        raise ValueError(invalid_reason)

    summary = "sheets" if workbook else "table"
    saved = {"sha256": digest, "markdown": base["markdown"], "model": item["convert_model"],
             summary: base["header"][f"{kind}_census"], "spans": spans,
             "provenance": {**provenance, "epoch": 0}}
    # The standalone reader checks its own descriptor and named file around digest verification.
    # Keep the named identity across that call to extend the fence through description and commit.
    try:
        identity = _identity(os.stat(path, follow_symlinks=False))
    except OSError:
        identity = None  # Let the reader report the open refusal with its operation ID.
    reverify = sheet_reader.reverify_xlsx if workbook else sheet_reader.reverify_csv
    result = reverify(path, digest, saved, roles=roles)
    if result.reason:
        return SheetDescriptionSource(result.operation_id, result.reason)
    try:
        if identity is None:
            raise SourceError("source_changed")
        check_source_identity(path, identity)
    except SourceError as error:
        return SheetDescriptionSource(result.operation_id, str(error))

    _, body = split_note(result.markdown)
    allowed = text_limit_of(roles, digest) if workbook else None
    try:
        source = SectionSource(body, _description_spans(body, result.spans, allowed), paginated=False)
    except SectionMapError:
        return SheetDescriptionSource(result.operation_id, invalid_reason)
    return SheetDescriptionSource(result.operation_id, None, identity, source)

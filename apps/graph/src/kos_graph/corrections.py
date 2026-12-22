"""A stated move of a date within one verified passage (SPEC-326 B5).

The model says whether the note moves a value: the new item has `change: moved`, its `previous_as_written` and its modality. Code
checks only what holds in any language: the modality is `decided`, the digits of the previous value occur in the quote, and the old
value is a claim of the same subject and relation that sits in the same quote. A proposed or planned move never replaces a deadline.
`apply` pairs the claims that are about to be stored (`pair_moves` over the plan rows that pass the one eligibility test below), writes the
old value `starts_and_ends` at the move day and the new one `starts`, and returns the pairs. `enter` hands each side the other's written value
(`moved_to`, `moved_from` in the claim's result), and `evidence.bind` copies it into the evidence, so the evidence says "moved" only when the
stored claims were rewritten. The quote-boundary guard `partial_clause` is restored (`_cut_quotes`): a quote cut at its boundary (inside a dotted date, or short of a
clause end) never makes a move. It reads no word, only punctuation and line ends. The modality `decided` and the digits of the
previous value in the quote do the rest.
"""

import json
import re

from kos_graph import dates, log
from kos_graph.claims import assertion_key
from kos_graph.extraction import quotes
from kos_graph.session import TIME_NAMES

MOVABLE = ("date", "due_date")
_DIGITS = re.compile(r"\d+")


def _runs(text) -> list:
    return sorted(int(run) for run in _DIGITS.findall(text or ""))


def pair_moves(entries) -> list:
    """`[(old index, new index)]` over entries `{i, subject, relation, written, quote, where, change}`. `change` is
    `{previous_as_written, modality}` or None. A pair needs: the new entry's modality `decided`; the digits of its
    `previous_as_written` (at least one run) in its quote; an old entry of the same subject and relation, with another written value
    whose digit runs equal those of the previous value, in the same quote (`where`). Each entry is in at most one pair."""
    pairs, used = [], set()
    for new in entries:
        change = new.get("change")
        if not change or new["relation"] not in MOVABLE or change.get("modality") != "decided" or new["i"] in used:
            continue
        previous = change.get("previous_as_written") or ""
        runs = _runs(previous)
        in_quote = _runs(quotes.plain(new["quote"] or ""))
        if not runs or not all(run in in_quote for run in runs):
            continue
        olds = [old for old in entries
                if old["i"] != new["i"] and old["i"] not in used and old["subject"] == new["subject"]
                and old["relation"] == new["relation"] and old["where"] == new["where"] and old["written"] != new["written"]
                and _runs(old["written"]) == runs and not old.get("change")]
        if len(olds) == 1:
            pairs.append((olds[0]["i"], new["i"]))
            used.update((olds[0]["i"], new["i"]))
    return pairs


def eligible(row) -> bool:
    """A plan row may be one side of a move only if it is a model date value at day precision whose day does not come from a weak
    reference: the move lands on the reference day, so a day taken from the file's modified time (or none) never moves a value, and a
    date without a written mention needs the document's own date."""
    if (row["relation_key"] not in MOVABLE or row["value_kind"] != "date" or row["origin"] != "model"
            or row["time_kind"] != "holds_at" or row["precision"] != "day" or not row["quote"]):
        return False
    if row["reference_rule"] in ("modified_time_weak", "none"):
        return False
    return bool(row.get("mentioned")) or row["reference_rule"] == "document_date"


def _cut_quotes(session) -> set:
    """The byte ranges (`start-end`) of the run's date and value items whose quote is cut at its boundary (`partial_clause`, set by
    `quotes.find` from punctuation and line ends alone, no word read): a move is never read from half a clause or half a date."""
    if not session.run:
        return set()
    draft = session.store.one("SELECT draft_json FROM draft_drafts WHERE run=? AND status='complete'", (session.run,))
    if not draft:
        return set()
    return {f"{start}-{end}" for item in json.loads(draft["draft_json"])["items"]
            if item.get("partial_clause") and item["kind"] in ("date", "value") and item.get("byte_range")
            for start, end in [item["byte_range"]]}


def apply(session, batch, plans):
    """Rewrites the plan rows of each applied pair (old: `starts_and_ends` up to the move day; new: `starts`); returns the applied
    pairs `[(old claim index, new claim index)]`."""
    entries, rows = [], {}
    partial = _cut_quotes(session) if plans else set()
    for ci, row in plans:
        claim = batch.claims[ci]
        if not eligible(row) or row["byte_range"] in partial:
            continue
        rows[ci] = row
        entries.append({"i": ci, "subject": row["subject_id"], "relation": row["relation_key"], "written": claim["value"]["date"],
                        "quote": row["quote"], "where": (row["unit"], row["byte_range"], row["quote"], row["valid_from"]),
                        "change": claim.get("change")})
    applied = []
    for old_i, new_i in pair_moves(entries):
        old, new = rows[old_i], rows[new_i]
        day = new["valid_from"]
        if len({day, old["value"], new["value"]}) != 3:
            continue
        # The old value first became known on the change day. An unbounded "ends" would backdate that knowledge into every
        # earlier history.
        start = dates.parse_iso(day)
        for row, kind, end in ((old, "starts_and_ends", start), (new, "starts", None)):
            row.update(time_kind=kind, valid_to=day if end else None)
            row["key"], row["core"] = assertion_key(row["subject_id"], row["relation_key"], ("date", row["value"]),
                                                     start, end, TIME_NAMES[kind], row["content_id"])
        log.event(7, "corrections", "DATE_MOVED", run=session.run or "-", subject=log.short(old["subject_id"]))
        applied.append((old_i, new_i))
    return applied

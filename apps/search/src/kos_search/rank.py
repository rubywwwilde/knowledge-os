"""Answering a question: three engines over the allowed contents, then the five steps of the fusion (SPEC-063, "The `search` tool").

Filters and `versions` are applied to the set of contents before any engine ranks, so a filtered answer is never emptied by
an engine's cut of 50.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import time

from kos_search import log, trace
from kos_search.embed import VectorEngine
from kos_search.jobs import format_cost
from kos_search.jobs import source_digest
from kos_search.rerank import RERANK_DEPTH, RERANK_MAX_DOCUMENTS, Reranker
from kos_search.store import Index
from kos_search.textproc import COMMON_FLOOR, COMMON_SHARE, ENGINE_DEPTH, exact_terms, levels, query_stems, term_pattern

WEIGHTS = {"words": 1.0, "exact": 1.0, "vector": 2.0}
ENGINES = ("words", "exact", "vector")
VIA_ORDER = ("unit", "brief", "contents", "fact", "outcome", "credit", "section", "note")
TEXT_CHARS = 800
FUSION_MARGIN = 0.02  # half a percent of the maximum fused score


class Malformed(Exception):
    pass


_CONTENT_ID_FORM = re.compile(r"sha256:[0-9a-f]{64}")
_UNIT_ID_FORM = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
UNITS_LINE_ENTRIES = 24      # entries of one QUERY_UNITS line (SPEC-068, Amendment 2)
UNITS_LOGGED = 60            # the first units by `rank` that QUERY_UNITS names


def log_entry(content_id, unit_id) -> str:
    """One `<content ID>:<unit ID>` entry of a log line that never drops the line at the relay (SPEC-068, Amendment 2): a content
    ID that is not `sha256:` and 64 lower-case hex digits is `-`; a unit ID of 1 to 64 of `A-Z a-z 0-9 . _ -` that starts with a
    letter or a digit stands as it is, any other is `~` and the first 16 hex digits of the SHA-256 of its UTF-8 bytes."""
    cid = content_id if isinstance(content_id, str) and _CONTENT_ID_FORM.fullmatch(content_id) else "-"
    uid = unit_id if isinstance(unit_id, str) else ""
    if not _UNIT_ID_FORM.fullmatch(uid):
        uid = "~" + hashlib.sha256(uid.encode("utf-8", "surrogatepass")).hexdigest()[:16]
    return f"{cid}:{uid}"


def check_request(body) -> dict:
    """The request's shape (the server validated it; the child checks it again)."""
    if not isinstance(body, dict) or set(body) - {"query", "limit", "units_per_note", "versions", "filters"}:
        raise Malformed()
    query = body.get("query")
    if not isinstance(query, str) or not (1 <= len(query.strip()) <= 1000):
        raise Malformed()
    limit, per = body.get("limit", 8), body.get("units_per_note", 3)
    for value, low, high in ((limit, 1, 50), (per, 1, 10)):
        if type(value) is not int or not (low <= value <= high):
            raise Malformed()
    versions = body.get("versions", "current")
    if versions not in ("current", "all"):
        raise Malformed()
    raw = body.get("filters", {})
    if not isinstance(raw, dict) or set(raw) - {"kinds", "doc_types", "people", "organizations", "places", "tags",
                                                 "file_ids", "content_ids"}:
        raise Malformed()
    filters: dict[str, list[str]] = {}
    for key, values in raw.items():
        if not isinstance(values, list) or not (1 <= len(values) <= 200) or not all(isinstance(v, str) and 1 <= len(v) <= 200
                                                                                   for v in values):
            raise Malformed()
        filters[key] = values
    from kos_search.textproc import normalize_term
    for key in ("people", "organizations", "places", "tags"):
        if key in filters:
            filters[key] = list(dict.fromkeys(normalize_term(v) for v in filters[key]))
    return {"query": query.strip(), "limit": limit, "units_per_note": per, "versions": versions, "filters": filters}


def _semantic_card_ref(ref: str) -> tuple[str, str] | None:
    entry, _, anchor = ref.partition(".")
    if anchor.startswith("mdfy-v3-"):
        return entry, anchor
    return None


def by_exact(index: Index, query: str, nids: list[int] | None) -> tuple[list[tuple[int, float]], str | None]:
    """Rank documents by the literal terms of the question they hold: the summed weight of the distinct terms found, then how
    often they occur; a term in few documents weighs more than one in many."""
    terms = exact_terms(query)
    if not terms:
        return [], "no_terms"
    candidates, total = index.exact_candidates(list(terms), nids)
    patterns = {term: term_pattern(term) for term in terms}
    found: dict[int, dict[str, int]] = {}
    keys: dict[int, tuple[str, str, str]] = {}
    evidence: dict[int, tuple[str, str] | int] = {}
    for doc, folded, key in candidates:
        counts = {term: count for term, pattern in patterns.items() if (count := len(pattern.findall(folded)))}
        if counts:
            found[doc] = counts
            keys[doc] = key
            content, kind, ref = key
            card = _semantic_card_ref(ref) if kind == "card" else None
            evidence[doc] = (content, card[0]) if card else doc
    limit = max(COMMON_FLOOR, total * COMMON_SHARE)
    spread = {term: sum(term in counts for counts in found.values()) for term in terms}
    if not any(0 < hits <= limit for hits in spread.values()):
        # Recover a literal engine silenced by several links to the same entry.
        spread = {term: len({evidence[doc] for doc, counts in found.items() if term in counts}) for term in terms}
    rarity = {term: terms[term] * math.log(1.0 + total / spread[term]) for term in terms
              if 0 < spread[term] <= limit}
    # Ties are broken by the document's stable key, not its row number, which a rebuild changes (AC-7).
    scored = sorted((-sum(rarity[term] for term in counts if term in rarity), -sum(counts.values()), keys[doc], doc)
                    for doc, counts in found.items() if any(term in rarity for term in counts))
    if not scored:
        return [], "no_terms"
    return [(doc, -weight) for weight, _, _, doc in scored[:ENGINE_DEPTH]], None


def repeated_semantic_cards(ranking: list[tuple[int, float]], rows: dict) -> set[int]:
    """A copied note entry contributes once per engine, through its best direct passage match."""
    passage_places = {}
    links = {}
    for place, (doc, _) in enumerate(ranking):
        row = rows.get(doc)
        if row is None:
            continue
        unit = row["unit_id"]
        content = row["content_id"]
        if row["kind"] == "unit":
            passage_places[(content, unit)] = place
        elif unit is not None and row["via"] in {"brief", "contents", "outcome"}:
            card = _semantic_card_ref(row["ref"])
            if card is not None:
                entry, anchor = card
                if unit == anchor or unit.startswith(anchor + "."):
                    links.setdefault((content, entry), []).append((place, doc, unit))

    repeats = set()
    for (content, _), targets in links.items():
        if len(targets) > 1:
            winner = min(targets, key=lambda target: (passage_places.get((content, target[2]), len(ranking)), target[0]))
            repeats.update(doc for _, doc, _ in targets if doc != winner[1])
    return repeats


def rerank_passage(unit) -> str:
    context = unit["context"]
    if unit["semantic"] is not None:
        context = json.loads(unit["semantic"]).get("rerankContext", context)
    return "\n".join(part for part in (context, unit["lead_in"], unit["text"]) if part)


def search(index: Index, vectors: VectorEngine, body: dict, operation_id: str, reranker: Reranker | None = None) -> dict:
    request = check_request(body)
    started = time.monotonic()
    query = request["query"]
    nids = index.allowed(request["versions"], request["filters"])
    counted_pending = vectors.pending_counts
    db_counts = index.counts(counted_pending)
    allowed_contents = db_counts["notes"] if nids is None else len(nids)
    rankings: dict[str, list[tuple[int, float]]] = {}
    status = {"words": "no_terms", "exact": "no_terms"}
    stems = query_stems(query)
    vector_ms = 0
    if stems:
        status["words"] = "used"
    if nids == [] and exact_terms(query):
        status["exact"] = "used"   # nothing was allowed, so nothing was tried: the question had terms all the same
    if nids is None or nids:
        if stems:
            rankings["words"] = index.by_words(stems, nids, ENGINE_DEPTH)
        ranking, reason = by_exact(index, query, nids)
        if reason is None:
            rankings["exact"] = ranking
            status["exact"] = "used"
    costs: list[float] = []
    embed_ms = embed_requests = 0
    vector_status = vectors.precheck()
    if vector_status is not None and getattr(vectors, "cloud", None) and (nids is None or nids):
        trace.denied(operation_id, "embed", "query", "held")
    if vector_status is None:
        vector_status = "used"
        if nids is None or nids:
            mark = time.monotonic()
            try:
                got = vectors.query_vector(query, operation_id)
                embed_ms, embed_requests, costs = got.embed_ms, got.requests, costs + got.costs
                if got.status:
                    vector_status = got.status
                else:
                    if vectors.pending_counts != counted_pending:      # the call itself brought the job back: count again
                        db_counts = index.counts(vectors.pending_counts)
                    rankings["vector"] = vectors.rank(got.vector, nids, index.stable_keys)
            except Exception as error:
                log.event(10, "search", "QUERY_FAILED", operation_id=operation_id, reason="vector_failed",
                          error_class=type(error).__name__)
                vector_status = "failed"
            vector_ms = int((time.monotonic() - mark) * 1000)
    if vector_status == "used" and db_counts["pending_vectors"] and vectors.state == "ready":
        vector_status = "pending"

    # the documents of every list
    all_docs = sorted({doc for ranking in rankings.values() for doc, _ in ranking})
    info = index.doc_rows(all_docs)
    place: dict[tuple[str, str], int] = {}
    unit_level: dict[str, dict[tuple[str, str], float]] = {engine: {} for engine in rankings}
    fragment_vectors: dict[tuple[str, str], float] = {}
    unit_via: dict[tuple[str, str], set[str]] = {}
    unit_engines: dict[tuple[str, str], set[str]] = {}
    note_level: dict[str, dict[str, float]] = {engine: {} for engine in rankings}
    for engine, ranking in rankings.items():
        scale = levels(ranking)
        repeats = repeated_semantic_cards(ranking, info)
        for rank, (doc, _) in enumerate(ranking, 1):
            row = info.get(doc)
            if row is None or doc in repeats:
                continue
            level = scale[doc]
            if row["unit_id"] is None:   # the note card
                note_level[engine][row["content_id"]] = max(level, note_level[engine].get(row["content_id"], 0.0))
                continue
            key = (row["content_id"], row["unit_id"])
            if engine == "vector" and row["kind"] == "unit" and row["unit_id"].startswith("mdfy-v3-"):
                fragment_vectors[key] = level
            if level >= unit_level[engine].get(key, -1.0):
                unit_level[engine][key] = level                                   # step 2: the best, not the sum
            unit_via.setdefault(key, set()).add(row["via"])
            unit_engines.setdefault(key, set()).add(engine)
            place[key] = min(place.get(key, rank), rank)

    def fused(key: tuple[str, str]) -> float:
        return sum(WEIGHTS[engine] * unit_level[engine].get(key, 0.0) for engine in unit_level)   # step 3

    # step 4: the note card counts for one unit of its note
    for content_id in {cid for levels_ in note_level.values() for cid in levels_}:
        keys = [key for key in unit_via if key[0] == content_id]
        if keys:
            chosen = min(keys, key=lambda key: (-round(fused(key), 9), place.get(key, 10 ** 6), key[1]))
        else:
            first = index.first_unit(content_id)
            if first is None:
                continue
            chosen = (content_id, first)
            place[chosen] = 10 ** 6
        for engine, per_note in note_level.items():
            if content_id in per_note:
                unit_level[engine][chosen] = max(unit_level[engine].get(chosen, 0.0), per_note[content_id])
                unit_engines.setdefault(chosen, set()).add(engine)
        unit_via.setdefault(chosen, set()).add("note")

    scores = {key: fused(key) for key in unit_via}
    by_note: dict[str, list[tuple[str, str]]] = {}
    for key in scores:
        by_note.setdefault(key[0], []).append(key)

    def order(key):
        return (-round(scores[key], 9), place.get(key, 10 ** 6), key[1])

    notes_ranked = sorted(by_note, key=lambda cid: (min(order(k) for k in by_note[cid]), cid))
    # step 5, the fused order: every unit any engine reached (and the unit a note card counts for) whose row and whose note's
    # row the index holds, across the notes by fused score (ties in the order of the notes, then of the units). Nothing here
    # depends on `limit` or `units_per_note`.
    ordered_units = {cid: sorted(by_note[cid], key=order) for cid in notes_ranked}
    rows = index.unit_rows([key for cid in notes_ranked for key in ordered_units[cid]])
    note_rows = index.note_rows(notes_ranked)
    fused_order = sorted((key for cid in notes_ranked if cid in note_rows for key in ordered_units[cid] if key in rows),
                         key=lambda key: -round(scores[key], 9))
    # step 6, each note's capped list: its units up to the per-note cap, with the last-slot rule, exactly as before step 5 was
    # widened. The capped fused order is every note's capped list across the notes by fused score.
    capped = {}
    per_note = request["units_per_note"]
    exact_scores = unit_level.get("exact", {})
    for cid in notes_ranked:
        ordered = ordered_units[cid]
        selected = ordered[:per_note]
        last = selected[-1]
        # Close fused scores with the same literal signal can disagree on the
        # last slot. Let the vector of the fragment itself settle that choice.
        if last in fragment_vectors and last in exact_scores:
            peers = [key for key in ordered[per_note:] if key in fragment_vectors
                     and exact_scores.get(key) == exact_scores[last]
                     and scores[last] - scores[key] <= FUSION_MARGIN]
            if peers:
                selected[-1] = max((last, *peers), key=fragment_vectors.__getitem__)
        capped[cid] = [key for key in selected if key in rows]
    capped_order = sorted((key for cid in notes_ranked if cid in note_rows for key in capped[cid]),
                          key=lambda key: -round(scores[key], 9))

    # steps 7 and 8 (SPEC-068, Amendment 4): the candidates are the first RERANK_DEPTH units of the fused order, whole, and on top
    # the added units: the best unit (first in the fused order) of each note with a unit among the first RERANK_DEPTH of the
    # capped fused order, when it is not among those; at most RERANK_MAX_DOCUMENTS - RERANK_DEPTH, the first in fused order.
    # Listed in fused order, whatever the limit; fewer than 2 need no reranker
    window = fused_order[:RERANK_DEPTH]
    window_set = set(window)
    window_notes = {cid for cid, _ in capped_order[:RERANK_DEPTH]}
    added, noted = [], set()
    for key in fused_order:
        if key[0] in window_notes and key[0] not in noted:
            noted.add(key[0])
            if key not in window_set and len(added) < RERANK_MAX_DOCUMENTS - RERANK_DEPTH:
                added.append(key)
    keep = window_set.union(added)
    candidates = [key for key in fused_order if key in keep]
    reserved_in = len(added)                                               # the documents sent beyond the first RERANK_DEPTH
    reranker_status, relevance = "not_needed", {}
    rerank_ms = rerank_requests = rerank_documents = rerank_notes = rerank_reserved = 0
    rerank_digest = rerank_score_digest = "-"
    # SPEC-327 B5: a passage of a recording goes to the job only when its consent names that recording; the others are left out of the
    # request and keep the place the search gave them. A job with no consent of its own (none, or a cloud one) is not asked.
    consent = getattr(getattr(getattr(reranker, "job", None), "job", None), "consent", None)
    sendable = candidates
    if consent is not None and not consent.everything:
        recordings = index.recording_contents()
        sendable = [key for key in candidates
                    if not (rows[key]["family"] == "speech" or key[0] in recordings) or consent.goes(source_digest(key[0]))]
    left_out = len(candidates) - len(sendable)
    order_key: dict = {}
    if len(sendable) >= 2:
        reranker_status = (reranker or Reranker()).precheck() or "used"
        if reranker_status != "used" and getattr(reranker, "job", None):
            trace.denied(operation_id, "rerank", "query", "held")
        if reranker_status == "used":
            try:
                result = reranker.rerank(request["query"], [rerank_passage(rows[key]) for key in sendable], operation_id)
                rerank_ms, rerank_requests, costs = result.ms, result.requests, costs + result.costs
                if result.requests:       # a request was sent: the call's keys say so, whatever its outcome
                    rerank_documents = len(sendable)
                    rerank_notes = len({cid for cid, _ in sendable})
                    rerank_reserved = reserved_in
                    rerank_digest = hashlib.sha256("".join(f"{cid}:{uid}\n" for cid, uid in sendable).encode()).hexdigest()
                if result.status:
                    reranker_status = result.status
                elif result.scores is None or len(result.scores) != len(sendable):
                    reranker_status = "failed"      # one score per candidate or a bad answer, as the job's own validator holds
                else:
                    relevance = dict(zip(sendable, result.scores))
                    rerank_score_digest = hashlib.sha256("".join(f"{relevance[key]:.6f}\n" for key in sendable).encode()).hexdigest()
                    order_key = {key: -value for key, value in relevance.items()}
                    if left_out:
                        # the scored ones take, by score, the places they held; a unit not sent keeps its own place
                        slots = [place for place, key in enumerate(candidates) if key in relevance]
                        order_key = {key: place for place, key in zip(slots, sorted(relevance, key=lambda key: -relevance[key]))}
                        order_key.update({key: place for place, key in enumerate(candidates) if key not in relevance})
            except Exception as error:
                log.event(10, "search", "QUERY_FAILED", operation_id=operation_id, reason="rerank_failed",
                          error_class=type(error).__name__)
                reranker_status, relevance, rerank_score_digest, order_key = "failed", {}, "-", {}
    # step 9, the units each note keeps (the cap, after the reranker). With `relevance`: the note's candidates by relevance
    # (stable: ties keep the fused order), then the units of its capped list that are not candidates, in that list's order;
    # the first `units_per_note` of these. Without it: the capped list. A note can keep both the unit the last-slot rule left
    # out of its capped list (when it is a candidate) and the unit the rule put in its place.
    if relevance:
        kept_by_note: dict[str, list[tuple[str, str]]] = {}
        for key in sorted(candidates, key=order_key.__getitem__):
            kept_by_note.setdefault(key[0], []).append(key)
        picked = {}
        for cid in notes_ranked:
            if cid in note_rows:
                chosen = kept_by_note.get(cid, []) + [key for key in capped[cid] if key not in order_key]
                picked[cid] = chosen[:per_note]
    else:
        picked = {cid: capped[cid] for cid in notes_ranked if cid in note_rows}
    # step 10, the answer order: the kept candidates by relevance, then every other kept unit in the capped fused order; the
    # notes come in the order of their first unit, the first `limit` are the answer, and `rank` numbers their units 1..N
    kept = {key for keys in picked.values() for key in keys}
    answer_order = ([key for key in sorted(candidates, key=order_key.__getitem__) if key in kept] if relevance else []) + \
                   [key for key in capped_order if key in kept and key not in order_key]
    chosen_notes: list[str] = []
    seen: set[str] = set()
    for cid, _ in answer_order:
        if cid not in seen:
            if len(chosen_notes) == request["limit"]:
                break
            seen.add(cid)
            chosen_notes.append(cid)
    answer_order = [key for key in answer_order if key[0] in seen]
    rank_of = {key: number for number, key in enumerate(answer_order, 1)}
    trace.ranking(operation_id, fused_order, note_rows, candidates if rerank_requests else (), kept, rank_of)
    relevance = {key: value for key, value in relevance.items() if key in rank_of}
    beyond_cap = sum(key not in capped[key[0]] for key in rank_of)       # returned units outside their note's capped list

    out_notes = []
    for cid in chosen_notes:
        info_note = note_rows.get(cid)
        if info_note is None:
            continue
        row = info_note["row"]
        units = []
        for key in sorted(picked[cid], key=rank_of.get):
            units.append(unit_answer(rows[key], scores[key], unit_engines.get(key, set()), unit_via[key], rank_of[key],
                                     relevance.get(key)))
        if not units:
            continue
        out_notes.append({"contentId": cid, "note": {"contentId": row["note_content_id"], "epoch": row["epoch"], "bytes": row["bytes"]},
                          "current": bool(info_note["file_ids"]), "fileIds": info_note["file_ids"], "kind": row["kind"] or "unknown",
                          "docType": row["doc_type"], "topic": row["topic"], "score": max(u["score"] for u in units),
                          "units": units})
    out_notes.sort(key=lambda note: note["units"][0]["rank"])
    unit_count = sum(len(n["units"]) for n in out_notes)
    vectors_upstream = getattr(vectors, "upstream_check", None)       # SPEC-120: a cloud embed job only
    semantic_ids = [unit["unitId"] for note in out_notes for unit in note["units"] if "fragment" in unit]
    semantic_trace = {"semantic_units": ",".join(semantic_ids)} if semantic_ids else {}
    log.event(9, "search", "QUERY_ANSWERED", operation_id=operation_id, query_chars=len(query), query_terms=len(stems),
              allowed_contents=allowed_contents, words=len(rankings.get("words", [])), exact=len(rankings.get("exact", [])),
              vector=len(rankings.get("vector", [])), notes=len(out_notes), units=unit_count,
              elapsed_ms=int((time.monotonic() - started) * 1000), vectors=vector_status, vectors_upstream=vectors_upstream or "-",
              vector_ms=vector_ms,
              embed_ms=embed_ms, embed_requests=embed_requests, reranker=reranker_status, reranked=len(relevance),
              rerank_ms=rerank_ms, rerank_requests=rerank_requests, rerank_documents=rerank_documents,
              rerank_digest=rerank_digest, rerank_score_digest=rerank_score_digest, rerank_notes=rerank_notes, rerank_reserved=rerank_reserved,
              rerank_withheld=left_out,
              beyond_cap=beyond_cap,
              cost=format_cost(costs), **semantic_trace)
    ranked = sorted(((unit["rank"], log_entry(note["contentId"], unit["unitId"])) for note in out_notes for unit in note["units"]))
    entries = [entry for _, entry in ranked[:UNITS_LOGGED]]
    parts = -(-len(entries) // UNITS_LINE_ENTRIES)
    for part in range(parts):
        log.event(9, "search", "QUERY_UNITS", operation_id=operation_id, part=part + 1, parts=parts,
                  result_units=",".join(entries[part * UNITS_LINE_ENTRIES:(part + 1) * UNITS_LINE_ENTRIES]))
    engines = {"words": status["words"], "exact": status["exact"], "vectors": vector_status, "reranker": reranker_status}
    if vectors_upstream:
        engines["vectorsUpstream"] = vectors_upstream
    return {"engines": engines,
            "index": {"notes": db_counts["notes"], "units": db_counts["units"], "pendingVectors": db_counts["pending_vectors"]},
            "notes": out_notes}


def unit_answer(unit, score: float, engines: set[str], via: set[str], rank: int, relevance: float | None = None) -> dict:
    text = unit["text"]
    answer: dict = {"unitId": unit["unit_id"], "family": unit["family"], "anchor": unit["anchor"],
                    "range": {"offset": unit["note_start"], "bytes": unit["note_end"] - unit["note_start"]}}
    if unit["semantic"] is not None:
        fields = json.loads(unit["semantic"])
        fields.pop("rerankContext", None)
        answer.update(fields)
    if unit["page_first"] is not None:
        answer["page"] = {"first": unit["page_first"], "last": unit["page_last"]}
    if unit["start_ms"] is not None:
        answer["time"] = {"startMs": unit["start_ms"], "endMs": unit["end_ms"]}
    if unit["segment_first"] is not None:
        answer["segments"] = {"first": unit["segment_first"], "last": unit["segment_last"]}
    if unit["slide"] is not None:
        answer["slide"] = unit["slide"]
    if unit["sheet"] is not None:
        answer["sheet"] = {"number": unit["sheet"], "name": unit["sheet_name"] or f"Sheet {unit['sheet']}"}
    if unit["columns"] is not None:
        answer["columns"] = unit["columns"]
    if unit["row_first"] is not None:
        answer["rows"] = {"first": unit["row_first"], "last": unit["row_last"]}
    answer.update(context=unit["context"], text=text[:TEXT_CHARS], truncated=len(text) > TEXT_CHARS, score=round(score, 6),
                  rank=rank, matched=[name for name in ENGINES if name in engines],
                  via=[name for name in VIA_ORDER if name in via])
    if relevance is not None:
        answer["relevance"] = relevance
    return answer

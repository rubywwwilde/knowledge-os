"""The rows of one note run: `run_runs`, `draft_blocks`, `draft_calls`, `draft_drafts`, `draft_items` and `run_writes`.

Every run is kept: a new run never changes an earlier run's rows. The caller holds the store's transaction (`store.tx()`).
"""

from __future__ import annotations

import json

from kos_graph.extraction.draft import canonical
from kos_graph.store import now_iso


def start_run(store, *, run, run_id, trigger, content_id, note_content_id, epoch, extractor_version, prompt_digest,
              registry_version, model, injected, mode="single", registry_release=0, from_run=None, route="direct") -> None:
    store.conn.execute(
        "INSERT INTO run_runs (run, run_id, trigger, source_content_id, note_content_id, epoch, extractor_version, "
        "prompt_digest, registry_version, model, started_at, injected, mode, registry_release, from_run, route) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (run, run_id, trigger, content_id, note_content_id, epoch, extractor_version, prompt_digest, registry_version,
         model, now_iso(), int(injected), mode, registry_release, from_run, route))


STAGE_KEYS = ("requests", "tokens_in", "tokens_out", "tokens_reasoning", "seconds", "cost", "cost_unknown")


def stages_document(passes: dict) -> dict:
    """`{"passes": {<pass>: {...}}, "total": {...}}` (SPEC-069 amendment 26): the passes as given, each with every key of `STAGE_KEYS`, and
    the total of those keys over the passes."""
    kept = {name: {**{k: 0 for k in STAGE_KEYS}, **stat} for name, stat in passes.items()}
    total = {k: sum(stat[k] for stat in kept.values()) for k in STAGE_KEYS}
    total["seconds"], total["cost"] = round(total["seconds"], 3), round(total["cost"], 8)
    return {"passes": kept, "total": total}


def read_stages(text: str | None) -> dict | None:
    """The `stages_json` of a run in the shape `{passes, total}`: a row of an earlier round holds the passes as top-level keys
    (a staged run's `roots`, `subtypes:<root>`, `links`), and is read as the passes of the new shape."""
    if not text:
        return None
    document = json.loads(text)
    if isinstance(document, dict) and set(document) == {"passes", "total"}:
        return document
    return stages_document(document)


def finish_run(store, run: str, result: str, reason: str | None, counts: dict | None = None) -> None:
    c = counts or {}
    store.conn.execute(
        "UPDATE run_runs SET finished_at=?, result=?, reason=?, items=?, objects_created=?, objects_enriched=?, claims=?, "
        "possibly_same=?, writes_made=?, writes_skipped=?, calls=?, tokens_in=?, tokens_out=?, tokens_reasoning=?, seconds=?, "
        "stages_json=? WHERE run=?",
        (now_iso(), result, reason, c.get("items"), c.get("created"), c.get("enriched"), c.get("claims"),
         c.get("possibly_same"), c.get("writes_made"), c.get("writes_skipped"), c.get("calls"), c.get("tokens_in"),
         c.get("tokens_out"), c.get("tokens_reasoning"), c.get("seconds"),
         json.dumps(stages_document(c["stages"]), sort_keys=True) if c.get("stages") else None, run))


def set_material(store, run: str, material: str) -> None:
    """SPEC-069 amendment 34: the material (`text`, `transcripts`) the run's note was read as, set once step 3 has read the note.
    SPEC-104 A4: the run has read its source's note, so the source's check row says `read` with this material (a relabel does not read it again)."""
    from kos_graph.extraction import material as material_mod
    store.conn.execute("UPDATE run_runs SET material=? WHERE run=?", (material, run))
    store.conn.execute("INSERT OR REPLACE INTO run_material_checks (source_content_id, outcome, material, checked_at, operation_id) "
                       "SELECT source_content_id, 'read', ?, ?, ? FROM run_runs WHERE run=? AND source_content_id IS NOT NULL",
                       (material, now_iso(), material_mod.operation_id(), run))


def close_stopped(store) -> int:
    """A note run interrupted before its end has no result: it is closed `not_done` `stopped`."""
    cur = store.conn.execute("UPDATE run_runs SET result='not_done', reason='stopped', finished_at=? WHERE result IS NULL",
                             (now_iso(),))
    return cur.rowcount


def put_blocks(store, run: str, blocks: dict) -> None:
    for name, block in blocks.items():
        store.conn.execute("INSERT INTO draft_blocks (run, block, text, sha256) VALUES (?,?,?,?)",
                           (run, name, block["text"], block["sha256"]))


def put_stage_blocks(store, run: str, stage: str, blocks: dict) -> None:
    """The data blocks of one pass that `draft_blocks` does not hold (SPEC-074): `pending`, `do_not_propose`, and a later
    pass's own."""
    for name, block in blocks.items():
        store.conn.execute("INSERT OR REPLACE INTO draft_stage_blocks (run, stage, block, text, sha256) VALUES (?,?,?,?,?)",
                           (run, stage, name, block["text"], block["sha256"]))


def put_calls(store, run: str, calls: list) -> None:
    for c in calls:
        store.conn.execute(
            "INSERT OR REPLACE INTO draft_calls (run, attempt, request_sha256, request_body, answer_body, http_status, "
            "tokens_in, tokens_out, tokens_reasoning, seconds, rejection, injected, stage) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (run, c.attempt, c.request_sha256, c.request_body, c.answer_body if c.answer_body is not None else c.answer_text,
             c.http_status, c.tokens_in, c.tokens_out, c.tokens_reasoning, c.seconds, c.rejection, int(c.injected),
             getattr(c, "stage", None)))


def put_harness_attempt(store, run: str, r) -> None:
    """SPEC-089: one row for a Harness attempt (`r` is a `harness.route.AttemptRecord`): counts, tokens, cost, providers, seconds; no text."""
    store.conn.execute(
        "INSERT OR REPLACE INTO run_harness_attempts (run, stage, attempt, kind, outcome, reason, findings, quotes, quotes_not_found, "
        "requests, delegations, tool_calls, tokens_in, tokens_out, cost, providers, seconds) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (run, r.stage, r.attempt, r.kind, r.outcome, r.reason, r.findings, r.quotes, r.not_found, r.requests, r.delegations,
         json.dumps(r.tool_calls, sort_keys=True), r.tokens_in, r.tokens_out, r.cost, ",".join(r.providers), r.seconds))


def put_draft(store, draft: dict, status: str) -> int:
    src = draft["source"]
    cur = store.conn.execute(
        "INSERT INTO draft_drafts (run, source_content_id, note_content_id, epoch, extractor_version, draft_version, "
        "registry_version, prompt_digest, eligible_sha256, reference_json, status, draft_json, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (draft["run"], src["content_id"], src["note_content_id"], src["epoch"], draft["extractor_version"],
         draft["draft_version"], draft["registry_version"], draft["prompt_digest"], src["eligible_sha256"],
         json.dumps(draft["reference"], ensure_ascii=False, sort_keys=True), status, canonical(draft), now_iso()))
    draft_id = cur.lastrowid
    for item in draft["items"]:
        rng = item.get("byte_range")
        store.conn.execute(
            "INSERT INTO draft_items (draft_id, item_id, kind, type_key, name, quote, quote_found, unit, byte_start, byte_end, "
            "decision, layer, object_id, lake_id, stage, entry) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (draft_id, item.get("key", item["id"]), item["kind"],
             item.get("type") or item.get("class") or item.get("parent"),
             item.get("name"), item.get("quote"), None if "quote_found" not in item else int(bool(item["quote_found"])),
             item.get("unit"), rng[0] if rng else None, rng[1] if rng else None, item.get("decision"), item.get("layer"),
             item.get("object_id"), item.get("lake_id"), item.get("stage"), item.get("entry")))
    return draft_id


def latest_done(store, content_id: str) -> dict | None:
    """The latest `done` full run of a content (a fill or a backfill run is never one: SPEC-074 "The shortcut")."""
    return store.one("SELECT * FROM run_runs WHERE source_content_id=? AND result='done' "
                     "AND COALESCE(mode,'single') IN ('single','staged') ORDER BY started_at DESC, rowid DESC",
                     (content_id,))


def put_writes(store, run: str, batch_digest: str, batch: dict, refs: dict, answers: list, made_by_run: str | None) -> None:
    store.conn.execute(
        "INSERT INTO run_writes (run, batch_digest, batch_json, refs_json, answers_json, made_by_run, at) VALUES (?,?,?,?,?,?,?)",
        (run, batch_digest, json.dumps(batch, ensure_ascii=False, sort_keys=True), json.dumps(refs, sort_keys=True),
         json.dumps(answers, ensure_ascii=False, sort_keys=True), made_by_run, now_iso()))


# SPEC-324, Amendment 1, C2: a scheduled run leaves a note with this many failures of its own since it last finished or a person ran it.
SCHEDULED_NOTE_LIMIT = 3
BAD_ANSWERS = ("schema_failed", "answer_cut", "part_invalid", "none_kept", "check_failed")


def scheduled_failures(store, content_id: str, note_content_id: str | None, extractor_version: str) -> int:
    """The failures of a note in scheduled runs, newest first until a run that finished it or a person's run, for the same note content and
    extractor version: a bad answer, or `model_unavailable` in a run that finished another note (the model worked, so the failure is the
    note's). `model_unavailable` in a run that finished nothing is the endpoint's and counts for no note. A skip counts for nothing."""
    count = 0
    for row in store.q("SELECT run_id, trigger, result, reason FROM run_runs WHERE source_content_id=? AND note_content_id IS ? "
                       "AND extractor_version=? ORDER BY started_at DESC, rowid DESC", (content_id, note_content_id, extractor_version)):
        if row["trigger"] != "scheduled" or row["result"] == "done":
            break
        if row["result"] != "not_done":
            continue
        if row["reason"] in BAD_ANSWERS:
            count += 1
        elif row["reason"] == "model_unavailable" and store.one(
                "SELECT 1 AS found FROM run_runs WHERE run_id=? AND result='done' LIMIT 1", (row["run_id"],)):
            count += 1
    return count


def last_scheduled_unavailable(store, content_id: str) -> bool:
    """Whether the note's last scheduled run ended `model_unavailable`: a scheduled run takes such a note after all others."""
    row = store.one("SELECT result, reason FROM run_runs WHERE source_content_id=? AND trigger='scheduled' "
                    "ORDER BY started_at DESC, rowid DESC LIMIT 1", (content_id,))
    return bool(row) and row["result"] == "not_done" and row["reason"] == "model_unavailable"

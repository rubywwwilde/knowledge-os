"""The migration step `0002_extraction` (version 2) of SPEC-069: the `run_`, `draft_` and `idx_` tables.

SPEC-070's store registers it after `0001_store_and_assertions` (phase B): `MIGRATIONS.append(STEP_0002)`.
The step text holds no `;` inside a literal, as the store's statement splitter needs.
"""

from __future__ import annotations

STEP_0002_SQL = """
CREATE TABLE run_runs (
  run TEXT PRIMARY KEY, run_id TEXT NOT NULL, trigger TEXT NOT NULL, source_content_id TEXT NOT NULL,
  note_content_id TEXT, epoch INTEGER, extractor_version TEXT NOT NULL, prompt_digest TEXT NOT NULL,
  registry_version TEXT NOT NULL, model TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
  result TEXT, reason TEXT, items INTEGER, objects_created INTEGER, objects_enriched INTEGER, claims INTEGER,
  possibly_same INTEGER, writes_made INTEGER, writes_skipped INTEGER, calls INTEGER, tokens_in INTEGER,
  tokens_out INTEGER, tokens_reasoning INTEGER, seconds REAL, injected INTEGER NOT NULL DEFAULT 0);
CREATE INDEX run_runs_content ON run_runs (source_content_id, started_at);
CREATE TABLE run_writes (
  write_id INTEGER PRIMARY KEY AUTOINCREMENT, run TEXT NOT NULL REFERENCES run_runs(run), batch_digest TEXT NOT NULL,
  batch_json TEXT NOT NULL, refs_json TEXT NOT NULL, answers_json TEXT NOT NULL, made_by_run TEXT, at TEXT NOT NULL);
CREATE TABLE draft_drafts (
  draft_id INTEGER PRIMARY KEY AUTOINCREMENT, run TEXT NOT NULL REFERENCES run_runs(run), source_content_id TEXT NOT NULL,
  note_content_id TEXT NOT NULL, epoch INTEGER NOT NULL, extractor_version TEXT NOT NULL, draft_version INTEGER NOT NULL,
  registry_version TEXT NOT NULL, prompt_digest TEXT NOT NULL, eligible_sha256 TEXT NOT NULL, reference_json TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('complete','schema_failed','not_done')), draft_json TEXT NOT NULL,
  created_at TEXT NOT NULL);
CREATE INDEX draft_drafts_keys ON draft_drafts (source_content_id, note_content_id, epoch, extractor_version);
CREATE TABLE draft_items (
  draft_id INTEGER NOT NULL REFERENCES draft_drafts(draft_id), item_id TEXT NOT NULL, kind TEXT NOT NULL, type_key TEXT,
  name TEXT, quote TEXT, quote_found INTEGER, unit TEXT, byte_start INTEGER, byte_end INTEGER, decision TEXT, layer TEXT,
  object_id TEXT, lake_id TEXT, PRIMARY KEY (draft_id, item_id));
CREATE TABLE draft_blocks (
  run TEXT NOT NULL REFERENCES run_runs(run), block TEXT NOT NULL
    CHECK (block IN ('registry','seeds','recorded_meeting','candidates','eligible_text')),
  text TEXT NOT NULL, sha256 TEXT NOT NULL, PRIMARY KEY (run, block));
CREATE TABLE draft_calls (
  run TEXT NOT NULL REFERENCES run_runs(run), attempt INTEGER NOT NULL, request_sha256 TEXT, request_body TEXT,
  answer_body TEXT, http_status INTEGER, tokens_in INTEGER, tokens_out INTEGER, tokens_reasoning INTEGER, seconds REAL,
  rejection TEXT, injected INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (run, attempt));
CREATE TABLE idx_objects (
  object_id TEXT PRIMARY KEY, ref TEXT NOT NULL UNIQUE, type_key TEXT NOT NULL, name TEXT NOT NULL, lake_id TEXT,
  run TEXT, owner INTEGER NOT NULL DEFAULT 0, meeting_date TEXT);
CREATE INDEX idx_objects_type ON idx_objects (type_key);
CREATE TABLE idx_keys (
  object_id TEXT NOT NULL REFERENCES idx_objects(object_id), form_kind TEXT NOT NULL CHECK (form_kind IN ('name','alias')),
  form TEXT NOT NULL, norm_key TEXT NOT NULL, latin_key TEXT NOT NULL, run TEXT);
CREATE INDEX idx_keys_norm ON idx_keys (norm_key);
CREATE INDEX idx_keys_latin ON idx_keys (latin_key);
CREATE INDEX idx_keys_object ON idx_keys (object_id);
CREATE TABLE idx_pairs (
  object_a TEXT NOT NULL REFERENCES idx_objects(object_id), object_b TEXT NOT NULL REFERENCES idx_objects(object_id),
  kind TEXT NOT NULL CHECK (kind IN ('possibly_same','same')), run TEXT NOT NULL, claim_lake_id TEXT,
  PRIMARY KEY (object_a, object_b, kind));
CREATE TABLE idx_contents (
  content_id TEXT PRIMARY KEY, lake_id TEXT, type_key TEXT NOT NULL CHECK (type_key IN ('content','meeting_recording')),
  meeting_object_id TEXT REFERENCES idx_objects(object_id));
CREATE TABLE idx_renderings (
  content_id TEXT NOT NULL, note_content_id TEXT NOT NULL, epoch INTEGER NOT NULL, run TEXT NOT NULL,
  PRIMARY KEY (content_id, note_content_id, epoch))
"""

STEP_0002 = ("0002_extraction", STEP_0002_SQL)

TABLES = ("run_runs", "run_writes", "draft_drafts", "draft_items", "draft_blocks", "draft_calls", "idx_objects",
          "idx_keys", "idx_pairs", "idx_contents", "idx_renderings")

# SPEC-089: the route of a note run (`direct`, `harness`) and the Harness attempts of a run: one row each, no text.
STEP_0006_SQL = """
ALTER TABLE run_runs ADD COLUMN route TEXT NOT NULL DEFAULT 'direct';
CREATE TABLE run_harness_attempts (
  run TEXT NOT NULL REFERENCES run_runs(run), stage TEXT NOT NULL, attempt INTEGER NOT NULL, kind TEXT NOT NULL,
  outcome TEXT NOT NULL, reason TEXT, findings INTEGER NOT NULL, quotes INTEGER NOT NULL, quotes_not_found INTEGER NOT NULL,
  requests INTEGER NOT NULL, delegations INTEGER NOT NULL, tool_calls TEXT NOT NULL, tokens_in INTEGER NOT NULL,
  tokens_out INTEGER NOT NULL, cost REAL NOT NULL, providers TEXT NOT NULL, seconds REAL NOT NULL,
  PRIMARY KEY (run, stage, attempt))
"""

STEP_0006 = ("0006_harness_route", STEP_0006_SQL)

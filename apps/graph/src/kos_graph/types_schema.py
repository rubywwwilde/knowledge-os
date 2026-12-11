"""The migration step `0003_types_and_stages` (version 3) of SPEC-074: releases, the owner's inbox, coverage, the recorded
registry files and the staged passes' blocks, with the columns the runs, calls and items gain.

Appended to `store.MIGRATIONS`; the rows of steps 1 and 2 are not changed. The step text holds no `;` inside a literal, as the
store's statement splitter needs. An empty `mode` reads as `single`, an empty `registry_release` as 0 (`COALESCE` where read).
"""

from __future__ import annotations

STEP_0003_SQL = """
CREATE TABLE reg_releases (
  release INTEGER PRIMARY KEY, version TEXT NOT NULL, files_version TEXT NOT NULL, applied_at TEXT NOT NULL,
  command TEXT, preview_digest TEXT);
CREATE TABLE reg_entries (
  release INTEGER NOT NULL REFERENCES reg_releases(release), ord INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('object_type','link_class','type_alias','widen')), key TEXT NOT NULL,
  entry_json TEXT NOT NULL, decision TEXT NOT NULL, PRIMARY KEY (release, ord));
CREATE TABLE inbox_entries (
  entry_id TEXT PRIMARY KEY, kind TEXT NOT NULL CHECK (kind IN ('object_type','link_type')),
  level TEXT NOT NULL CHECK (level IN ('root','subtype','link')), parent TEXT, name TEXT NOT NULL, normalised TEXT NOT NULL,
  latin_key TEXT NOT NULL, stem_key TEXT NOT NULL, definition TEXT, origin TEXT NOT NULL CHECK (origin IN ('model','owner','pack')),
  suggested_json TEXT, widens TEXT,
  status TEXT NOT NULL CHECK (status IN ('pending','deferred','accepted','merged','rejected','applied')),
  merged_into TEXT, release INTEGER, created_run TEXT, created_at TEXT NOT NULL);
CREATE TABLE inbox_forms (
  entry_id TEXT NOT NULL REFERENCES inbox_entries(entry_id), form TEXT NOT NULL, normalised TEXT NOT NULL,
  latin_key TEXT NOT NULL, stem_key TEXT NOT NULL, run TEXT, PRIMARY KEY (entry_id, normalised));
CREATE INDEX inbox_forms_normalised ON inbox_forms (normalised);
CREATE TABLE inbox_proposals (
  proposal_id INTEGER PRIMARY KEY AUTOINCREMENT, entry_id TEXT, run TEXT NOT NULL, draft_id INTEGER, item_key TEXT NOT NULL,
  content_id TEXT NOT NULL, outcome TEXT NOT NULL CHECK (outcome IN ('new','joined','suppressed','existing_type')),
  resolved_to TEXT);
CREATE TABLE inbox_instances (
  instance_id INTEGER PRIMARY KEY AUTOINCREMENT, entry_id TEXT NOT NULL, run TEXT NOT NULL, draft_id INTEGER,
  item_key TEXT NOT NULL, content_id TEXT NOT NULL, note_content_id TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('object','link')), level TEXT NOT NULL, written INTEGER NOT NULL DEFAULT 0, name TEXT,
  quote TEXT, quote_found INTEGER NOT NULL DEFAULT 0, unit TEXT, byte_start INTEGER, byte_end INTEGER, anchor TEXT);
CREATE INDEX inbox_instances_entry ON inbox_instances (entry_id);
CREATE TABLE inbox_decisions (
  decision_id INTEGER PRIMARY KEY AUTOINCREMENT, entry_id TEXT NOT NULL,
  action TEXT NOT NULL CHECK (action IN ('add','accept','merge','defer','reject','reopen')), decided_by TEXT NOT NULL,
  basis TEXT NOT NULL, fields_json TEXT, decided_at TEXT NOT NULL, run_id TEXT);
CREATE TABLE reg_coverage (
  content_id TEXT NOT NULL, note_content_id TEXT NOT NULL, type_key TEXT NOT NULL,
  how TEXT NOT NULL CHECK (how IN ('draft','backfill')), run TEXT NOT NULL, release INTEGER,
  PRIMARY KEY (content_id, note_content_id, type_key));
CREATE TABLE reg_files (
  file_id TEXT PRIMARY KEY, path TEXT NOT NULL, sha256 TEXT NOT NULL, recorded_at TEXT NOT NULL, run_id TEXT, replaced_at TEXT);
CREATE TABLE draft_stage_blocks (
  run TEXT NOT NULL REFERENCES run_runs(run), stage TEXT NOT NULL, block TEXT NOT NULL, text TEXT NOT NULL, sha256 TEXT NOT NULL,
  PRIMARY KEY (run, stage, block));
ALTER TABLE run_runs ADD COLUMN mode TEXT;
ALTER TABLE run_runs ADD COLUMN registry_release INTEGER;
ALTER TABLE run_runs ADD COLUMN from_run TEXT;
ALTER TABLE run_runs ADD COLUMN stages_json TEXT;
ALTER TABLE draft_calls ADD COLUMN stage TEXT;
ALTER TABLE draft_items ADD COLUMN stage TEXT;
ALTER TABLE draft_items ADD COLUMN entry TEXT
"""

STEP_0003 = ("0003_types_and_stages", STEP_0003_SQL)

TABLES = ("reg_releases", "reg_entries", "inbox_entries", "inbox_forms", "inbox_proposals", "inbox_instances",
          "inbox_decisions", "reg_coverage", "reg_files", "draft_stage_blocks")

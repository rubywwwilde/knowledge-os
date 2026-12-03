---
id: T-089
title: The note header holds everything Enrich knows, and Contents is only the anchor dictionary
status: done
roadmap: R-04
spec: SPEC-073
created: 2026-12-03
updated: 2026-12-03
---

## Goal

A new note format version. The YAML header of an enriched note holds everything Enrich knows about the document: the present fields, `summary` in place of Brief, `facts` of the five kinds of SPEC-020 as records, `outcomes` for speech (kind, statement, actor, due), explicit `dates`; every item names the body anchors that support it. The body keeps the source with its paired anchors; Contents is only the dictionary of topic to anchor pair; Brief and the Outcomes section leave the visible note. Earlier notes stay readable by their own version and move by `again`; counts are capped for long sources. Every reader of notes follows the new version (search cards, the graph's seeds, the MCP, the app's note checks). Source: the product layer's owner decision of 2026-12-03 (the header holds everything Enrich knows; Contents is the anchor dictionary).

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3
- [x] AC-4
- [x] AC-5
- [x] AC-6
- [x] AC-7
- [x] AC-8
- [x] AC-9
- [x] AC-10
- [x] AC-11
- [x] AC-12

## Evidence

Recorded scenario: [T-089](../../scenarios/T-089-the-note-header-holds-everything-enrich-knows.md) (2026-12-03, independent Verifier, real calls to one OpenAI text and page model, local speech recognition, invented data only). Accepted: AC-1, AC-2, AC-3, AC-4, AC-6, AC-7, AC-8, AC-9, AC-10, AC-11, AC-12. Not accepted: AC-5 (two deviations, listed in the scenario: search cuts a compact version-5 note with no refusal named; the web panel drops only the faulty row, or keeps the controls, for row-level faults instead of showing none). Key figures: 36 new notes (17 from the running app) pass an independent check of both YAML parsers, anchors re-derived from spans, literal values and dates with 0 failures; the replay of the base recording gives 0 unknown requests and 51 requests per build, equal per phase, with every header item equal to its base row in values and span bytes (207 items, 9 PDF facts); 161 prompt, schema and limit digests equal; every reader, search's cut and the web panel give equal results on 60 earlier notes; module tests 3151 passed. The evidence files are kept outside the repository, beside the stand. AC-5 re-accepted after the fix of both deviations (same day, independent Verifier, no model calls): search names a refusal for all 27 malformed mutations (compact version 5 now `unknown_section_map_version`) and keeps its reader for the 3 good ones; the web panel gives 0 controls and no error for 43 structural faults of three real version-6 notes (PPTX, XLSX, direct Markdown) and for the 5 notes of the first acceptance, keeps 14, 21 and 8 controls on the good ones, and gives results equal to base on all 60 earlier notes, as search's cut does; the Note panel in a real browser confirmed both.

## Work log

### 2026-12-03 · Orchestrator

Opened from the product session's brief, carrying the owner's decision of 2026-12-03 recorded at the product level (translation of his words there: "I would like as much as possible in the header"; "I would keep Contents, since it is the dictionary of paired anchors"; accepting the proposal: "Yes, record and start"). A separate working copy from `main` at `fbc04d2`. Numbers claimed in the shared notes: T-089, SPEC-073, DEC-074, DEC-075. Overlap watch: the uncommitted work on how the document type is decided and on the per-call model time limit, in another working copy, changes `description.py`, `text_synthesis.py`, `speech/guide.py` and tests that script final answers; the graph module's uncommitted work holds the graph's note seed reader. Commit only on the owner's word, after two reviewers and a browser check.

### 2026-12-03 · Implementer (Python side)

Built the writer and Python reader side of SPEC-073 in the working copy at `fbc04d2`. The search, server and web parts are another Implementer's.

- **Writers.** `notes.py` holds the literal header dumper with the quoting rule (a string the YAML 1.2 core schema reads as a null, boolean, integer or float is single-quoted; PyYAML's own quoting stays) and counts the strings it quotes beyond PyYAML's; the compact header writes each new list key as a flow sequence with one flow mapping per line. New `header_items.py` builds `summary_points`, `topics`, `facts`, `outcomes` and `dates` with ids and anchors (compact fragment anchors, speech passages `speech-sA..speech-sB` from the `timecodes.passages` grouping, PDF section anchors) and logs `NOTE_HEADER_WRITTEN`. `text_guide.publish_text` writes compact `section_map_version: 6` (Contents of topics only, index records in header order); `speech/guide.py` and `speech/timeline.py` write `speech_guide_version: 5` (the base header dumped by the earlier call, byte for byte, then the enriched keys by the literal dumper); `facts.pdf_records`, `section_render.contents_titles` and `door_steps` write PDF `fact_version: 2` (top-level `facts` and `dates`, no facts in `section_toc`, Contents of section rows). The line rule now binds the `summary` key (`TEXT_NOTE_PACKAGED` says `summary_line`).
- **Readers.** `scenarios/compact_note_reader.py` (6), `scenarios/speech_note_reader.py` (5), `scenarios/pdf_note_reader.py` (fact version 2) and `src/memory_os/speech/guide_wire.py` (5, with the range checks rewritten as explicit lists) read the new versions by explicit lists; the earlier versions' rules are untouched.
- **Tests.** Base on the unchanged tree: 3055 passed, 2 skipped, 1 deselected. New: `tests/test_note_header.py` (quoting per writer through a YAML 1.2 stand-in, header counts against the log, anchors in the body, dates, Contents-only guide, source with its own `## Brief`, Time Contents and Transcript byte-equal to the version-3 goldens, caps, request pins, earlier notes read as the base build read them); the mutation lists of `tests/test_header_facts.py` for compact 6, speech 5 and PDF fact version 2; the version-5 speech goldens. Goldens added: `tests/fixtures/text_v6/facts.md`, `speech_v5/*.md`, `pdf_facts_v2/facts.md`; earlier-version notes created at base: `earlier_v4/*.md`, `text_v3` (inside it), `pdf_fact1/*.md`, with `earlier_results.json` (reader digests recorded at base) and `request_pins.json` (digests of every prompt, schema and limit, recorded at base). Existing tests that asserted `## Brief`, `## Outcomes` or the old versions follow the new version.
- **Not done here.** The real-call acceptance (AC-1 to AC-12 on a running app), the replay wiring, search, the host's checks and the web panel, the graph's reader hand-over. The scenario drivers `check_*.py` follow the version lists; `check_speech_guide.py` mutates the visible Contents rows only for version 5 (header-item mutations are in the unit tests).

Deviations: `NOTE_HEADER_WRITTEN.facts` counts every fact record of the header (identity included) and `facts_identity` the identity ones, so the facts of `HEADER_FACTS_PUBLISHED` equal `facts - facts_identity`; the specification's AC-2 line reads `facts`/`facts_identity` against `facts`/`identity_rows` and was taken that way.

### 2026-12-03 · Verifier

Accepted T-089 against SPEC-073 on the uncommitted working copy over `fbc04d2`, with the base checkout as the comparison: the base app and the new app on one store, the replay wiring per build, an own checker and own tamper provider, the MCP, and the Note panel in a real browser; the recorded scenario holds the procedure and the result per criterion. Accepted AC-1 to AC-4 and AC-6 to AC-12 and ticked them; AC-5 is not accepted: (1) search's cut gives no refusal name for a compact note of version 5 (cut by headings with `refusal` none); (2) for a Contents row with a description, a link to a missing fragment, or guide records out of header order in a version-6 note, the web panel drops the faulty row or keeps the controls rather than showing no controls (no error; the version-4 panel behaves the same). Departures: the replay wiring used a models file with a loopback proxy provider (the direct route cannot be pointed at loopback by the variables); the replayed `1e3` speech note was given to `verifyNote` by a script, not a server test; the speech over-cap scripted case is the module's short-transcript test. Not of this change: two Russian long texts timed out in discovery (120-second call limit) on base and build; the long-text criterion was met by an English invented text. No code, test or record other than this entry, the Evidence section, the ticks and the scenario was changed by the Verifier.

### 2026-12-03 · Implementer (AC-5 fixes)

Two defects found in acceptance of AC-5, fixed at the root in the shared dispatch and validation.

- Search (`apps/search/src/kos_search/cut.py`): a note that carries `section_map_version` of a value that is neither
  a compact version (3, 4, 6) nor an earlier marker (1, 2: PDF and office notes, which keep their own path) is now
  cut by headings with the refusal `unknown_section_map_version` and `attempted="compact"`. Compact 5 was falling
  through the dispatch with no refusal. `CUT_VERSION` stays 4. The earlier test that asserted 5 is not attempted
  as compact now asserts the named refusal; a parametrized test covers 0, 5, 7, 99, "6" and [6], and one covers
  markers 1 and 2 on an office note.
- Web Note panel (`apps/web/src/noteContents.ts`): for version 6 any structural fault of the Contents (a row without
  its marker, a repeated or misnumbered row, a row that does not match the row shape or shows a description, a
  missing or wrong binding, links that do not match the cited fragments, a missing fragment) or of the index (guide
  records out of header order, an ambiguous guide record) gives no controls and no error. Version 4 keeps its
  row-by-row behaviour. Rows cut off by the display limit are still dropped one by one, as before.
- Tests: search 196 passed, 4 skipped (was 188 and 4); web vitest 177 passed (was 172): five new tests in
  `noteContents.test.ts` (clean two-topic note gives 2; description row, missing-fragment link and out-of-order guide
  records give 0; version 4 keeps its per-row result). `pnpm check` from the root exits 0.
- Earlier notes: 43 earlier notes (module fixtures other than the new-version goldens, plus the base-written notes)
  cut by the base and by the new `cut.py` are byte-identical (0 differences). On the 8 acceptance notes of AC-5 the
  panel gives 0 controls for the three faulty version-6 notes and for generated-brief and version-5, 4 for ok;
  the version-4 base notes keep their 14.

### 2026-12-03 · Verifier (AC-5 re-acceptance)

Re-accepted AC-5 on the working copy after the Implementer's fix (`apps/search/src/kos_search/cut.py`, `apps/web/src/noteContents.ts` and their tests; no other code file changed since the first acceptance), reading the diff against SPEC-073 and running the first acceptance's mutated notes and an own set of mutations; no model calls. Search: all 30 AC-5 notes cut again; the 27 malformed ones are cut by headings with a refusal named, the compact version-5 note now `unknown_section_map_version` with `attempted` compact, and every other result equal to the first acceptance's; the good v6, v5 and PDF notes keep their reader. Web panel: on 49 notes made from three real version-6 notes of the running app (PPTX, XLSX, direct Markdown) by 15 kinds of fault (a row with a description, a link to a missing fragment, a link not cited or missing, guide records out of order, a missing or repeated guide record, a repeated, misnumbered, indented or unmarked row, a fact row, a generated Brief or Outcomes, version 5), every one of the 43 faulty notes gives 0 controls and no error, and the good ones keep 14 controls in 4 rows (PPTX), 21 in 4 (XLSX) and 8 in 8 (direct), as in AC-11; the first acceptance's 5 faulty notes give 0, its good note 4, its version-4 notes 14 as at base. A description written with an escaped separator (`&#183;`) reads as a title with a middle dot and keeps its controls: the panel checks the row's shape, not the header's title; the version-4 writer separates a description with an unescaped ` · `, which the panel refuses. AC-9 and AC-11 kept: search units and cards and the panel's results on the 60 earlier notes equal base (521 units, 599 cards), and on 30 new notes equal the first acceptance's. Real browser on the stand: a good version-6 XLSX note shows 21 controls and a click focuses the cited sheet row; a version-6 PPTX note whose first Contents row was given a description in the page (the note response edited in the browser, the store untouched) shows the note as plain text with no controls; no console error from the panel. Tests: search 196 passed, 4 skipped; web vitest 177 passed; `pnpm check` exits 0. Evidence beside the stand, in the acceptance folder's `reverify`.

### 2026-12-03 · Orchestrator (close)

The specification had one reading by a Verifier on the strongest model: 23 findings, 6 blocking; the Architect fixed five, and the owner answered the sixth (`summary` stays the model's paragraph and the points go to `summary_points`). A second Implementer built the readers outside the module: search's cut (fact version 2 cards; compact 6 by the compact reader), the host's speech check (versions 1, 2, 3 and 5 by an explicit list; the new header keys optional; version 5 checks the header items and Contents of topic rows), the host's allowlist for the new log event, the web Note panel for version 6, and the MCP schema's wording; tests then: search 188 passed and 4 skipped, server 652, web 172 and 79 end-to-end, lake 131, `pnpm check` clean. The first acceptance accepted eleven criteria and refused AC-5 on two deviations; the fix and the re-acceptance are the two entries above. All twelve criteria are accepted, so the task moves to done. Nothing is committed: the repository's rule wants two reviewers and a check in a real browser on the whole change, and the owner's word. The module's `docs/STATE.md` is kept by another session and does not list this task yet; its check errors are left to that session. The graph module's note reader needs no logic change; a hand-over note sits with the product layer's session notes.

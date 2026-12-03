---
id: T-097
title: A long text's note carries its parts in the header and a Contents tree
status: done
roadmap: R-04
spec: SPEC-076
created: 2026-12-03
updated: 2026-12-03
---

## Goal

The compact note of version 6 (SPEC-073, not yet committed) gains optional keys for a long text, before its first commit and without a new version: a header list `parts` (`id`, `title`, `summary`, `anchors`), an optional `part` on each topic, Contents rendered as a tree (a part row with its topic rows indented under it), the topics cap raised from 512 to 2,048 for topics made by code, and a part record in the note's trailing index. Every reader that follows version 6 accepts them: the module's readers, search's cut, the host's result check, the web Note panel and the MCP schema's wording. A note without parts reads and renders exactly as SPEC-073 built it. Source: the product layer's owner decision of 2026-12-03 on long texts (Contents of a long text is assembled by code from all sections as a tree of parts and topics and grows with the text; the model writes only per-part and overall summaries), and the long-text synthesis specification, built in another working copy, which fills these keys.

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3
- [x] AC-4
- [x] AC-5
- [x] AC-6

## Evidence

Recorded scenario: [T-097](../../scenarios/T-097-a-long-text-note-carries-its-parts-in-the-header-and-a-contents-tree.md) (2026-12-03, independent Verifier, model-free, invented data only). Accepted: AC-1, AC-2, AC-3, AC-4, AC-5, AC-6. Key figures: an independent checker (both YAML parsers, header, Contents tree and part records re-derived) passes the two small goldens, the seeded 600-topic/65-part note in PPTX and text kinds, the Verifier's own 553-topic/58-part text (with fragments between parts, two-fragment topics, separate bindings and a neighbour's span: `part_spans_dropped=1`) and a 2,048-topic note; 2,049 topics fail `section_map_limit`; 28 malformed parts inputs fail `section_map_invalid`, also through the describe step, where the dropped-span count reaches `NOTE_HEADER_WRITTEN` as 1; 39 reader mutations refused, 0 accepted; AC-2 baseline equal (81 notes, 87 publish results, 2 fact cases, 124 cuts; only the run-time source digest line of two EPUB notes differs), request pins and 51 earlier results equal, `CUT_VERSION` 4; search gives one `contents` card per part (65) with the part title in every unit's context; `verifyNote` accepts the long note; the panel gives 600 controls and none for part rows, 0 for 12 tree mutations, and byte-identical results on 94 earlier and version-6 notes; in a real browser clicks in parts 1, 33 and 65 focus the cited slide lines and a malformed note shows no controls, no console entry. Tests: module 3217 passed (2 skipped), search 205 (4 skipped), web 191, server 653, `pnpm check` exit 0. The evidence files are kept outside the repository, beside the stand.

## Work log

### 2026-12-03 · Orchestrator

Opened from the product session's request of 2026-12-03, carrying the owner's revised decision on long texts recorded at the product level (translation of his words there: "Yes, by my scheme"). The field names follow the section "The note" of the long-text synthesis specification, whose open question on the format is decided here. Same working copy as T-089, on top of its uncommitted change. Acceptance needs no model calls: notes are written by the writer from scripted parts and by hand. Numbers claimed in the shared notes: T-097, SPEC-076, DEC-078. The criteria are written by SPEC-076.

SPEC-076 had its one reading (3 blocking, 12 non-blocking findings, all applied by the Architect) and is ready. The long-text session confirmed the fit with its specification (a part request cites 1 to 4 references binding title and summary; it pre-selects facts within the cap of 48). The baseline AC-2 compares against is recorded before the first code edit in the evidence folder `parts/baseline/` beside the stand, outside the repository.

### 2026-12-03 · Implementer

Built SPEC-076 over the uncommitted SPEC-073 change. Changed: `header_items.py` (`parts` in `ITEM_KEYS` after `topics`, `parts()` items, topic `part`, `HeaderFields` carrier, counts gain `part_spans_dropped`), `text_guide.py` (`parts` input, evidence binding, out-of-part span drop, part records after topic records, 2,048 bound `section_map_limit`), `compact_wire.py` (the tree), `compact_index.py` (`summary` appended to `FIELDS`, `FACT_FIELDS` pinned to `[11:20]`), `scenarios/compact_note_reader.py` (parts, topic `part`, tree and record checks, `parts` and `part` in the result), `apps/search/src/kos_search/cut.py` (`p` cards of type `contents`, part title in the unit context; `CUT_VERSION` untouched), `apps/web/src/noteContents.ts` (tree rules, indented topic controls, part rows as text), `apps/server/src/PipelineProcess.ts` and `tests/fixtures/host_vocabulary.json` (`part_spans_dropped`), `docs/mcp-schema.md` wording, `docs/architecture/MAP.md`. New tests and fixtures: `tests/test_parts.py` (AC-1, AC-3, AC-4; 64 cases), `tests/parts_cases.py` (generator, seeded 600/65 note, writes the goldens), goldens `tests/fixtures/text_v6/parts.md` and `tests/fixtures/pptx_v6/parts.md`, `tests/fixtures/parts_refusals.json`, `apps/search/tests/test_cut_parts.py` (AC-5), web cases in `noteContents.test.ts` (AC-6, unit level), `apps/server/src/PipelineResultParts.test.ts` (`verifyNote` on the long text note), one case in `PipelineProcess.test.ts`.

Counts before / after: module pytest 3151 / 3217 passed (2 skipped); search 196 / 205 (4 skipped); web vitest 177 / 191; server vitest 652 / 653 and the new file included in 35 files; `pnpm check` exit 0 before and after. AC-2: baseline in the evidence folder `parts/baseline/` (81 version-6 notes, 87 `publish_text` results, 2 fact-case notes, search units and cards for 124 notes); comparison in `parts/impl/compare_result.txt`: 0 differences in the writer's notes, publish results, fact cases and cuts, except the `sha256:` source line of two EPUB notes whose invented source zip is built at run time (the line differs between any two runs; nothing else differs). `request_pins.json` and `earlier_results.json` tests pass in the full run. Not done: the real-browser check of AC-6 (the Verifier's), the criteria are not ticked.

Deviations and readings: (1) `part_spans_dropped` reaches `NOTE_HEADER_WRITTEN` as an attribute of the dict `publish_text` returns (`HeaderFields`), because `door_steps.py` is not in the may-change list and calls `written_event` with that dict; a plain dict reads as 0. (2) The count is of distinct spans dropped per part (title and summary sharing `evidence` count one span once). (3) The web panel's tree rows past the display limit still count structurally (a row cut off keeps its part's topic count) but get no control; a cut inside the Contents leaves no citations, as before. (4) The text golden carries no `summary_method`, so the panel shows it as plain text, as AC-6 asks; a text-kind parts note with `summary_method` follows the generic tree rules but was not given its own test. (5) The long note for the web, search and server tests is generated by calling `uv run --locked python -B tests/parts_cases.py long OUT [text]` from the TS/search tests (they return/skip without `uv`); the web tests also hand-build a 600-topic, 65-part note in TypeScript. (6) Existing glob `text_v6*/*.md` in `apps/search/tests/test_cut_header.py` now also covers the parts golden; it passes.

### 2026-12-03 · Verifier

Accepted all six criteria, model-free, on the uncommitted change; the scenario record holds the procedure and the results. The Implementer's deviation 1 was probed on the real describe step with the module's scripted answers: the count of dropped part spans reaches the event as the true value (1 with a neighbour's span, 0 without), so it is not a defect against the Log section; it is fragile, since a copy of the returned dict before the event would read 0 silently, and no module test drives the event through the describe step (the module's tests call the event function directly). Observations, not deviations: the count is of distinct spans per part; search names a parts-note refusal `valueerror`, as for other compact refusals; the speech version-5 reader accepts `parts: []` and refuses a non-list, as the specification words it; the server's and search's long-note tests return or skip without `uv` (here they ran). The real-browser check substituted the page's note response with the 600-topic PPTX parts note in the page (the note's bytes served beside the build output for the run and removed after; the stand's store not touched). No code changed; nothing committed.

### 2026-12-03 · Implementer (door test)

Added `tests/test_parts_door.py` (7 cases, test-only, no change to `src/`), made from the Verifier's probe. It drives the real describe step (`door_steps.describe`) with the module's scripted model answers and parts added to the fields synthesis returns, and guards that the count of dropped part spans survives the way to the log: `NOTE_HEADER_WRITTEN parts=2 part_spans_dropped=1` with a neighbour's span and 0 without it, `parts=0 part_spans_dropped=0` without parts (a copy of the dict `publish_text` returns before the event would now fail these), and the four refusals through the same step (`section_map_invalid` for a bad chapter range, evidence outside the part and `parts: null`; `section_map_limit` for 2,049 chapters; no `NOTE_HEADER_WRITTEN` in those). Module pytest with the locked environment: 3225 passed, 2 skipped, 1 deselected (the 7 new cases and one more than the 3217 recorded earlier, a difference not traced to this change).

### 2026-12-03 · Orchestrator (close)

All six criteria are accepted by the independent Verifier without model calls; the door-route test closes the one fragile point it noted (the counter carried on the returned mapping). The module suite's rise of 8 for 7 new tests is the scenario-helpers test, which adds one case per new test file. Counts now: module 3225 passed and 2 skipped, search 205 and 4 skipped, web 191, server 653, `pnpm check` clean. The long-text session confirmed the fit: its part request cites 1 to 4 references binding title and summary, it never leaves a part without a summary, keeps part evidence inside the part, and pre-selects facts within the cap of 48; it builds its own task after this change is committed. Open, non-blocking: controls in the Note panel for long text and DOCX notes (a later task), and the fact cap of 48 for long notes (the owner's word). Nothing is committed: two reviewers, a check in a real browser on the whole change and the owner's word come first. The module's `docs/STATE.md` belongs to another session and does not list this task.

Deviations: `part_spans_dropped` reaches the event on the mapping `publish_text` returns, because the describe step was outside the files this change may touch (guarded now by the door-route test); the dropped spans are counted once per distinct span per part; the browser check showed the 600-topic note by substituting the page's note response, with the store untouched.

---
id: SPEC-111
title: The web app says in the row's words when a picture's text was left out, a picture was not read, or the model key was refused
roadmap: R-04
status: ready
created: 2026-12-14
updated: 2026-12-14
---

Task [T-126](../../tasks/done/T-126-the-web-app-shows-text-left-out-and-a-refused-key.md), with the web part of
[T-125](../../tasks/done/T-125-a-picture-beside-an-html-page-is-read-or-said.md)
([SPEC-110](SPEC-110-a-picture-beside-a-local-html-page-is-named-and-counted.md), B3). Amends
[SPEC-050](SPEC-050-show-processing-and-the-note-in-the-web-app.md) ("The closed list of states and the mapping",
lines 15 to 18, its reason words and the Note panel's line) and the sentence of
[SPEC-064](SPEC-064-one-models-file-per-instance-with-keys-by-reference-and-declared-egress.md) that keeps
`jobs_not_run` out of the server's view ("The server's view ignores the field; the column and MCP keep SPEC-050's
mapping").

## The current state

- The service sends the convert stage's `jobs_not_run: [{ job, reason, units }]` (one entry per reason, in order of
  first occurrence, no bound on their number) on `GET /v1/notes/{sha256}` and on the rows of `/v1/items` and
  `/v1/items/lookup` (`door.py` `_stages`, `_row`). The server decodes them with `Snapshot` and with `ItemRow`, whose
  `stages` is `Snapshot.fields.stages`; an Effect `Struct` drops a key it does not name, so the field never reaches the
  view, the row or MCP.
- `text_incomplete` (SPEC-108, D2) and `picture_beside` (SPEC-110) reach the person nowhere: the row reads "Ready" or
  "Not enriched".
- A description that ended `failed / model_key_refused` (SPEC-109) reads "Not enriched"; the cause is only in the
  tooltip.

## What we build

### W1 · The server carries `jobs_not_run`, and never refuses a row for it

- `Snapshot.stages.convert` (and so `ItemRow`) gains `jobs_not_run` as an optional field of any JSON value. A malformed
  or oversized value never makes a row, a hand-off read, a submit, an observe or `GET /notes` fail.
- The view's convert stage (`PipelineView.ConvertView`, shared by `ServiceView` and the status screen's `ServiceRow`)
  carries `jobsNotRun: [{ job, reason, units }]`: the well-formed entries of the list (`job` and `reason` matching
  `[a-z][a-z0-9_]{0,63}`, `units` an integer from 1 to 1,000,000), the first 16 of them, in the service's order. It is
  absent when the service sent none or none is well-formed. Entries dropped here stay in the service's own answer and
  log (`MODEL_JOB_NOT_RUN`).

### W2 · The row's state carries what was not read

- `Processing` (`ProcessingState.ts`) gains `notRead`, optional, on `ready` and `ready_base` only: the convert stage's
  `jobsNotRun`, absent when that is absent, and absent on every other state.
- The web app's `ProcessingAnswer` decodes `notRead` as a list of `{ job: string, reason: string, units: number }`, no
  stricter than the server's output, so a row never fails to decode because of it.
- MCP's `processing` tool gains `notRead` on each version (`McpPipeline.VersionAnswer`), described as "Pictures or pages
  the conversion did not read, by job and reason; present only on ready and ready_base". `GET /notes`' `processing` and
  MCP `read_note` do not carry it (their state is built from the note read, which has no convert stage); `docs/mcp-schema.md`
  says so.

### W3 · The words

A **loss** is an entry whose reason is `text_incomplete` or `picture_beside`. The label, first match:

| Row | Label | Tone |
|---|---|---|
| `ready_base` with `why = model_key_refused` | Key refused | warn |
| `ready` or `ready_base` with a loss in `notRead` | Partly read | warn |
| any other | as SPEC-050 | as SPEC-050 |

The tooltip is the row's SPEC-050 tooltip, then one sentence per entry of `notRead`: the losses first
(`text_incomplete`, then `picture_beside`), then the other entries in the service's order. For a "Key refused" row the
SPEC-050 tooltip is replaced by: "Enrichment failed (the model provider did not accept the key). Check the key the models
file names for the enrichment jobs. The note without enrichment is shown." The sentences, with N the entry's units:

- `text_incomplete`: "Part of the text of 1 picture or page reading could not be kept." / "Part of the text of N
  picture or page readings could not be kept."
- `picture_beside`: "1 picture was not read: it is a separate file beside the page." / "N pictures were not read: they
  are separate files beside the page."
- any other entry with `job = read_pages`: "1 picture or page was not read (<page words>)." / "N pictures or pages were
  not read (<page words>)." The page words are a table of their own (not the enrichment's reason words):
  `model_not_configured` "no page model is set up", `egress_not_allowed` "the models file does not allow sending it",
  `page_not_authorized` "the source is not approved for the page model", `native_text_repeated` "the model only repeated
  the page's own text", `model_budget` "the page-reading budget was used up", `model_output_limit` "the model's text
  passed its limit", `invalid_page_answer` and `model_answer_invalid` "the model's answer was unusable",
  `model_refused` "the model refused", `model_timeout` "it took too long", `model_unreachable` "the model couldn't be
  reached", `no_ocr` "no text was recognised", `region_geometry_unsupported` "its place on the page could not be
  read"; any other code is shown as the code.
- an entry of another job: "<job>: N not run (<reason>)."

A `ready_base` row that is not a key refusal and has a loss reads "Partly read"; its tooltip still starts with why it is
not enriched. A `ready` row capped by the spend or with a language remark keeps its tooltip's first sentence. The code
`model_key_refused` is only ever a description's reason (`harness_passes.py`), so it cannot reach `not_read`.

### W4 · The Note panel

The line under a shown note (`notePanel.tsx`, `remark`): for `ready` with `notRead`, the W3 sentences only (no
"Converted and enriched."); for `ready` without it, no line, as today; for `ready_base`, the row's tooltip, as today,
which now carries the sentences. Nothing else in the panel changes.

## Acceptance criteria

### AC-1 · The server keeps the field and never refuses a row for it

- **Verified by:** server tests that decode a lookup row and a note with `jobs_not_run` of one entry (`read_pages /
  text_incomplete / 1`), without it, with 20 well-formed entries, and with malformed values (a string, an entry with
  `units` 0, a reason with a capital, an entry missing `job`).
- **Passes when:** the view carries `jobsNotRun` equal to the entry; without the field it is absent; 20 entries give the
  first 16; malformed entries are dropped and a list with none left is absent; every row still decodes, and a hand-off
  lookup of such a row ends as it does without the field. Without W1 the first test fails.

### AC-2 · The state and MCP carry it only when the version is ready

- **Verified by:** `ProcessingState` tests over SPEC-050's lines 15 to 19 with and without `jobsNotRun` (line 19,
  `enriching`, only to show the field absent); an `McpPipeline` test of the `processing` tool.
- **Passes when:** `notRead` is present on `ready` and `ready_base` exactly when the list is present, absent otherwise;
  the MCP version carries the same list.

### AC-3 · The words

- **Verified by:** `processingWords` and Note panel (`noteSource`/`notePanel`) tests.
- **Passes when:** each row of this table gives its label and exactly its tooltip:
  - `ready` + `text_incomplete` 1: "Partly read", "Converted and enriched. Part of the text of 1 picture or page
    reading could not be kept.";
  - `ready` + `text_incomplete` 2 + `model_not_configured` 3: "Partly read", "Converted and enriched. Part of the text
    of 2 picture or page readings could not be kept. 3 pictures or pages were not read (no page model is set up).";
  - `ready` + `picture_beside` 1: "Partly read", "… 1 picture was not read: it is a separate file beside the page.";
  - `ready` + `model_not_configured` 1 only: "Ready", "Converted and enriched. 1 picture or page was not read (no page
    model is set up).";
  - `ready / described_capped` + `text_incomplete` 1: "Partly read", the capped sentence then the loss sentence;
  - `ready_base / model_not_configured` + `text_incomplete` 1: "Partly read", "Enrichment is not set up on this server,
    so it isn't enriched. Part of the text …";
  - `ready_base / model_key_refused`: "Key refused", the key tooltip; with `text_incomplete` too: still "Key refused",
    the key tooltip then the loss sentence;
  - an unknown page reason `x_y` 2: "2 pictures or pages were not read (x_y)."; another job `j` 1: "j: 1 not run (r).";
  - the panel's line for `ready` + `text_incomplete` is the loss sentence alone; for `ready` without `notRead`, none.
  - The existing `processingWords` tests pass unchanged (the key tooltip keeps "Enrichment failed (the model provider
    did not accept the key)").

### AC-4 · Live: the person sees it

- **Verified by:** the stand of this line with a page model (`read_pages`) and the Harness profile, in two phases.
  - Phase 1, the right key: (a) an invented DOCX whose picture prints a line made of a paragraph of the DOCX (at least
    40 characters, in the picture's own block or the next one) followed by more text such as "code 46127"; (b) the
    local HTML page of SPEC-110's AC-4 with its picture beside it. Before the page is judged, the store's convert stage
    of (a) carries `text_incomplete` and the log has `PAGE_TEXT_INCOMPLETE` for its digest; if not (the model put the
    line in its text), the check is repeated with a fresh file, at most three times, and the record says how many.
  - Phase 2: the models file of SPEC-109's AC-3 (a wrong key), the stand restarted, (c) an invented text file.
- **Passes when:** in a real browser the folder page shows "Partly read" on (a) and (b) and "Key refused" on (c), each
  tooltip carries its W3 sentences, and the file page's Note panel shows the sentence under the note of (a).

## Scope of change

May change: `apps/server/src/PipelineResult.ts` (`Snapshot`), `PipelineView.ts`, `PipelineViewLive.ts`,
`ProcessingState.ts`, `McpPipeline.ts`, their tests; `docs/mcp-schema.md`; `apps/web/src/processingWords.ts`,
`notePanel.tsx`, `noteSource.ts` (if the panel needs it), their tests, and the closed label lists of
`apps/web/e2e/processing.spec.ts` and `apps/web/e2e/files.spec.ts`; SPEC-050 and SPEC-064 (an amendment section each);
`docs/install.md` and `docs/deployment.md` only where they say a refused description reads "Not enriched".

Must not change: the service (`apps/mdfy-pipeline/src`, except SPEC-110's change), the routes' shapes other than the new
optional fields, the polling rules, any other label or tooltip.

## Open questions

- [non-blocking] Should other units not read (no page model, egress refused) also change the label? SPEC-064 kept them
  out of the row until a Models panel; this specification adds them to the tooltip only, since a label would mark many
  rows on a server without a page model.

## Reading

Read on 2026-12-14 by a Verifier (Opus): 14 findings (3 blocking: the row refused for a bad list across the hand-off,
the Note panel's line, AC-4's trigger and key; 6 should fix; 5 nits), all applied in this text.

---
id: T-078
title: Enrich PDFs from native text and scanned pages together
status: done
roadmap: R-04
spec: SPEC-060
created: 2026-11-29
updated: 2026-11-29
---

## Goal

Include the verified transcription of a scanned page when the same PDF also
has native pages. Let its terms appear in the summary and Contents.

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3

## Evidence

- Independent Verifier, 2026-11-29. Accepted against the uncommitted
  candidate based on `4c63c0b`.
- AC-1. Submitted a fictional five-page PDF through the Door, stopped
  after Convert and resumed Describe. Captured discovery included the
  approved Unicode scan first, then native text in physical order.
  The mixed-page description, refused scan and excluded scan stayed out.
  Four page requests belonged to conversion, with none during Describe.
  Removing optional page evidence from the saved wire preserved the result.
  Excluding all scan pages produced the native guide. Read each terminal
  note from SQLite and checked it against the Door response. Focused
  regressions also verified native quote uniqueness, page-model claims and
  credits, section boundaries and exact source bytes.
- AC-2. The same resumed hybrid PDF with a denied source made zero text
  requests. A text refusal reached discovery once, made zero synthesis
  requests and emitted `DESCRIPTION_FAILED` for that unit. Both retained
  the exact converted note, including locally held page readings. The
  independent run of 81 focused regressions included window and reduction
  boundaries, source replacement, deadlines and the shared call budget.
- AC-3. Uploaded the original fictional PDF through File → Upload file in
  installed Chrome on the empty instance. The row reached Ready. On the
  requested working app, opened the current version of the existing file
  after its full reprocess and the final restart. It was Ready. Both
  summaries described the provisional Tuesday 10:00 demonstration and
  allowed opening only if the blue frame stays upright for 17 minutes.
  On both, the second visible Contents entry, “Signed checklist”, gave
  the clearance code and that full opening condition. The body kept the
  recognized checklist and `LARK-6729`. Observed the Note panel as literal
  Markdown and resolved both anchors with the offline PDF note reader.
  On both instances the converted body recovered from the export equalled
  the original native page plus saved OCR and conversion spacing, all
  325 bytes. The original downloads matched the specification digest.
- The isolated epoch 0 and working epoch 211 each made one page request
  during Convert, then discovery and synthesis during Describe. The
  linked units recorded `PROVENANCE_VERIFIED`, both text request returns,
  `SECTION_BODY_VERIFIED` with 322 eligible bytes, `SOURCE_CONFIRMED`
  and successful commits. On the working app the Convert unit was
  `01a2283b-5a2b-753d-9974-a116c0392057` and the Describe unit was
  `01a2283b-6c99-7559-af9f-4c4c59561ae1`. Chrome and SQLite agreed
  on the note SHA-256 for each run, respectively
  `30ebdfdcce21bd09d804d551af92a35263673eca61c20c439aea7fd6aab70c1c`
  and `a78dd58e1df3cd6603db4ae8b88b67fffb841587ff64e56fb5d272fccdcd059a`.

## Work log

- 2026-11-29 · Orchestrator. The owner asked to include scanned pages in
  hybrid PDF enrichment and to repeat the same fictional document on the
  working app. The prior note was Ready with 209 eligible native bytes.
  The 17-minute opening requirement and clearance code remained in OCR
  and page evidence, outside the summary and Contents.
- 2026-11-29 · Implementer. Describe replays the saved conversion and
  adds authorized scan transcriptions to native text in page order. Native
  evidence requires a unique eligible match and native provenance. Page
  observations remain available with their original bytes. Controlled
  regressions cover the original wire, restricted replay, ambiguous
  quotes, section boundaries, request partitions, source replacement and
  conversion fallback. The focused evidence suite passed with 194 tests
  and one existing skip. The Door, PDF route, recovery and trace
  vocabulary suite passed with 101 tests. The full Python suite with
  loopback access passed with 2,826 tests, two skips and one deselection.
  Deviations: none.
- 2026-11-29 · Implementer. Resolved both release review findings.
  Excluded scan credits remain in saved conversion provenance and
  cannot suppress either a direct native credit or a native identity
  fact. After legacy authentication, Describe uses the current
  normalized body and page-evidence offsets. Tests demonstrated the
  previous identity and hyphen failures, then verified successful
  publication, a two-byte evidence shift and a failed description
  preserving the exact original note. The focused suite passed with
  271 tests and one skip. One unrelated HTTP test was deselected
  after local socket binding was refused by the sandbox.
  Deviations: none.
- 2026-11-29 · Orchestrator. Published
  [`0bb92c7`](https://github.com/rubywwwilde/knowledge-os/commit/0bb92c76b5a93f497406c94688ad181ba8b74e98)
  on main after two independent re-reviews.
  [CI passed](https://github.com/rubywwwilde/knowledge-os/actions/runs/46309281666).
  The working instance was updated and verified on the published revision.
- 2026-11-29 · Independent Verifier. On the working instance, used Upload file once in
  installed Chrome to add a fresh fictional two-page PDF with a native page and a scan.
  The row advanced through Converting, Enriching and Ready without reloading or
  reprocessing. Ready appeared after 24.9 seconds. The summary and the Signed release
  card Contents entry both said to open the display only if humidity stays below 46
  percent for two consecutive hours. The tentative Friday 14:30 viewing time from the
  native page and the scanned REED-3847 code were retained. The original download
  matched its SHA-256 digest, both export anchors resolved, and the reader recovered
  all 359 body bytes. The same note digest was returned by the host and stored in
  SQLite. The first epoch committed Convert and Describe with 356 eligible bytes, one
  page-model request and two text-model requests.

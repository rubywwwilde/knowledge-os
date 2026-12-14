---
id: SPEC-108
title: A picture reading keeps the lines the model listed and quoted, and says so when text is still missing
roadmap: R-03
status: ready
created: 2026-12-14
updated: 2026-12-14
---

The independent acceptance of revision `edc0298` found that the text of a picture can be lost without a trace: on a
picture with three lines of text, the code on its second line reached the note in 9 of 11 Docling readings and 5 of 9
earlier ones, and the file ended `done` with nothing said (acceptance record `scenarios/acceptance-docling-formats.md` on the acceptance branch, finding 1). Task [T-122](../../tasks/done/T-122-a-picture-reading-keeps-its-text.md).

## The cause, measured

A picture is read by one request of the page job (`read_pages`) whose answer has three fields: `text` (what goes into
the note), `claims` and `credits` (each with a `quote` that must occur in `text`). 24 readings of the two invented
pictures of the acceptance (DeepSeek V4.1 Flash, the stand's `reasoning_effort = "low"`, 6 per picture and mode):

| Mode | `text` holds all three lines | the answer's quotes hold the lost line |
|---|---|---|
| `mixed` (first request for an embedded picture) | 5 of 12 | 12 of 12 |
| `scan` (after a `mixed` abstention, and for scans) | 4 of 12 | 9 of 12 |

In `mixed` mode the model often describes the picture ("three left-aligned lines of dark text") in `text` and puts
the lines only in its claims; in `scan` mode it often writes only the first line in `text`. The code then grounds the
quotes against `text` (`visual_evidence._ground_records`, `allow_ungrounded=True`) and **drops every claim whose quote
is not in `text`, without counting what that quote held**. The only copy of the lost lines that reached the service is
thrown away, and nothing in the note or the item's state says so (the log's `PAGE_EVIDENCE_VALIDATED` counts the dropped
claims, not the text they held).

Three remedies were measured on the same pictures:

| Remedy | Readings | The code reaches the reading |
|---|---|---|
| A changed prompt (each printed line on its own line, a text-only picture transcribed) | 5 `mixed` | no change |
| The quotes completing `text`, with the model's count of printed lines (`text_lines`) to flag a shortfall | 12 | 8 of 12; the count flagged 2 of the 4 losses and 2 complete readings whose lines ran together |
| The answer lists the printed lines (`lines`), and they and the quotes complete `text` | 12 | 12 of 12 |

The model's own `text` held the code in none of the last 12 readings, and its list held all three lines in all of them.

## What we build

### R · The reading keeps the lines its answer lists and quotes

- **R1.** The answer of a page request gains `lines`, a list of strings (the schema asks for at most 200), one line of
  printed text each. A picture request asks for it in one sentence ("List in lines every line of printed text in
  the image, each exactly as printed, in reading order; empty if none.", in `scan`, `mixed` and the diagram retry); a
  PDF page request asks for it empty ("Return lines empty."), since a page's text is the page reading itself.
  `PAGE_SCHEMA` requires it (`Role.ask` sends a strict schema); `validate_visual_shape` accepts an answer with or without
  it, and accepts any list of strings, so a listed line can never make a reading unread (a line break or a tab inside an
  item, a long item or a long list is handled by R2). Stored evidence and earlier answers stay valid. `lines` is never
  stored: the completed text and the grounded claims and credits are. A PDF page's `lines` are ignored.
- **R2.** Before grounding, each listed line (items split at line breaks, tabs made spaces, empty lines dropped, the
  first 200 kept), then each line of a quote of a claim, then of a credit (split the same way), that does not occur in the answer's `text` is
  text of the picture that `text` left out. It is added to the text as its own line after the model's text, in that
  order, once. Comparisons fold NFKC forms, dashes, quotation marks, soft hyphens, case and runs of white space, and
  match whole words ("2" is not in "12"); a line of fewer than three letters or digits is present only as a whole
  line of the text or the native text. A candidate that occurs in the native text the reading is checked against
  (`read_visual`'s `native_text`; on a PDF page, the page's native layer) is not added. Two listed lines are two printed
  lines and merge only when they are the same line; a line of a quote that is inside an added line is not added, and an
  added line inside a later line of a quote (or a quote's line inside a later listed line) is replaced by it, in its
  place. The text comes first: a claim or a credit whose quote an added line repeats no longer grounds once and is
  dropped, counted as any dropped record (`PAGE_EVIDENCE_VALIDATED`). A
  candidate is **left out** (and counted, D2) when adding it would do harm: it holds a native paragraph of 40 or more
  characters (the reading would be refused as `native_text_repeated`), or it has control characters. A listed line past
  the first 200 is left out only when the text, the native text and the added lines lack it; such lines count once each however often
  they repeat, and past 1,000 distinct ones they are counted without comparison (a model that repeats itself). The claims and credits are then grounded against the completed
  text as before, and the existing checks run on it (`native_text_repeated`, `model_output_limit`, the strict
  empty-reading check).
- **R3.** It applies to every picture read through `visual_input.read_visual` (pictures embedded in DOCX, PPTX, XLSX,
  HTML and EPUB, standalone pictures, and the Docling route's pictures, which go through the same function) and to a PDF
  page read by the page model (`pdf_text.extract_text`, quotes only).
- **R4.** Log `PAGE_TEXT_RECOVERED` (importance 9): `picture` (or `page`), `mode`, `lines` (lines added), only when a line
  was added and the reading was accepted.

### D · A loss that remains is said

- **D1.** The completed text stays within the answer's bound (32,000 characters) and within what the conversion's
  bound on model text (256,000 characters) leaves. Lines that do not fit are left out.
- **D2.** When a line is left out (R2 or D1), the reading is **incomplete**;
  once it is accepted:
  - `PAGE_TEXT_INCOMPLETE` (importance 9): `picture` (or `page`), `mode`, `lines` (lines left out);
  - the conversion's ledger counts one unit `text_incomplete` for the job `read_pages`, so the item's convert stage has
    `jobs_not_run: [{job: "read_pages", reason: "text_incomplete", units}]` and the log has
    `MODEL_JOB_NOT_RUN reason=text_incomplete`; the same picture reused in the conversion is counted again. This
    amends SPEC-064's ledger, which counted only units not read: a unit read with text left out is counted too. The
    file still ends `done`.
- **D3.** The note's text is not changed by the mark (no line is added to it): a marker inside the reading's text would
  reach the description's language hint and context and could break the uniqueness of a claim's quote.

## Acceptance criteria

### AC-1 · Listed and quoted lines are recovered

- **Verified by:** unit tests of `read_visual` and of the PDF page route with a page model double that answers
  `text = "Fictional tide gauge"` and either claims quoting the other two lines or `lines` listing all three.
- **Passes when:** the reading's text holds all three lines, each once, and the claims are kept; a candidate that occurs
  in the native text (any case or spacing) is not added; a reading whose lines and quotes are all in `text` is unchanged;
  `lines` is not in the stored evidence. Without R the text holds one line (the tests fail).
- **Trace:** `PAGE_TEXT_RECOVERED lines=2`.

### AC-2 · A line left out is said

- **Verified by:** a unit test whose double answers a text near the bound and two listed lines.
- **Passes when:** the reading keeps the line that fits, `PAGE_TEXT_INCOMPLETE lines=1` is logged, and the conversion's
  `jobs_not_run` holds `text_incomplete`; a reuse of the picture counts it again. An answer without `lines` is completed
  from its quotes only and triggers neither.
- **Trace:** `PAGE_TEXT_INCOMPLETE lines=1`, `MODEL_JOB_NOT_RUN reason=text_incomplete`.

### AC-3 · Live: the acceptance's pictures keep their code

- **Verified by:** the stand of this line, `read_pages` on DeepSeek V4.1 Flash as on the acceptance's stand, two invented
  files with a three-line picture (a DOCX and an HTML page) in three copies each, on the Docling route and on the earlier
  readers.
- **Passes when:** in every note the picture's code is present, or the convert stage carries `text_incomplete` and the
  log `PAGE_TEXT_INCOMPLETE`; the log has `PAGE_TEXT_RECOVERED` where the model's `text` alone lacked the code.
- **Trace:** `PAGE_TEXT_RECOVERED picture=1 lines=…` per reading that needed it.

### AC-4 · Stored readings read back unchanged

- **Verified by:** the module's existing tests of stored PDF and picture evidence: `tests/test_pdf_routes.py`,
  `tests/test_image_reader.py`, `tests/test_image_review.py`, `tests/test_visual_structure.py`.
- **Passes when:** they pass unchanged: evidence stored before the change re-grounds and rebuilds byte for byte.

## Scope of change

- May change: `visual_evidence.py` (schema, shape check, completion helper), `visual_input.py` (`read_visual`),
  `model_roles.py` (the one prompt sentence), `pdf_text.py` (completion), the host vocabulary fixture, tests, SPEC-064
  (amendment), and the records.
- Must keep working: a reading whose lines and quotes are all in its text; the describe mode (`DESCRIBE_SCHEMA`), which
  this spec does not change; stored evidence written before the change.

## Open questions

- [non-blocking] The web app shows no `jobs_not_run` entry today (not this reason, not an unread picture); the
  service's convert stage and the log carry it. Showing it in the Processing column is a separate task.
- [non-blocking] A line the model neither lists nor quotes is still invisible. Measured: none in 12 readings.
- [non-blocking] Listing the lines adds output tokens to each picture request (about the length of the picture's text).

## Reading

Read on 2026-12-14 by a Verifier (Opus) against `3ca40fe`; corrected by 10 findings. The second reading and the line
in the note were dropped (findings 2, 3 and 8: the Docling wrapper, the shared request budget, the marker inside the
text); native text is the text the reading is checked against, compared loosely (1); the keys and reasons are in the host
vocabulary and the relay list (4); the completed text is bounded and what does not fit is said (5); the ledger's meaning is
amended (6); the schema rules (7), containment order (9) and stored read-back (10) are written. After the reading, a
measurement of the count it relied on (12 readings) showed it unreliable; the count was replaced by the listed lines,
measured on 12 more.

After the two pre-commit reviews (Opus and Sonnet) of 2026-12-14: any list of strings is accepted as `lines` and
cleaned in R2 rather than refused; candidates that would unground a claim or repeat a native paragraph are left out and
counted; comparisons fold typographic variants and match whole words; the marks are said only for accepted readings;
the completion is bounded by the conversion's total; a later `describe` sees the completed transcription.

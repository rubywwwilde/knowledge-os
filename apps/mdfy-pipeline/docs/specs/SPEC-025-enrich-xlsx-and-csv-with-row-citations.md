---
id: SPEC-025
title: Read a shipment exception and open its spreadsheet rows in Knowledge OS
roadmap: R-06
status: ready
created: 2026-11-26
updated: 2026-11-26
---

## What we build

A person opens a watched workbook or CSV in Knowledge OS and can answer “Did lot QF-17 meet its release minimum?” from the enriched note. Contents links the measured value and the requirement to their respective source rows. On a description failure the person can still inspect the complete conversion and see why enrichment failed.

At revision `bedca9dc4200605ad5b88a04227ee3523f03b903`, which includes the source-linked PPTX guide, `routes.py` still gives XLSX and CSV `description_not_built`. The sheet reader already supports saved-result re-verification. The shared text guide writes evidence ranges and reversible source fragments. The web Note panel currently turns those ranges into controls for PPTX only. Reuse this path, the existing sheet reader and its numbered tables. A second extraction from the workbook for display would risk differing from the published Markdown.

New conversions of the registered XLSX and CSV kinds follow the shared description rules, including when invoked by existing suffix aliases or on a large input. Eligibility follows the converter's completed output and role settings. There is no filename, row-count or fixture-specific switch. The first **acceptance** covers two small full-table files and the bounded controls below. It does not complete the larger qualification matrix.

## Fictional source and expected answer

Use these data in both the success and failure runs. The two XLSX sheets, in workbook order, have no authored row 2. Their headings explicitly distinguish measurement and minimum so the interpretation can be verified from the workbook alone.

| Workbook location | A | B | C | D |
| --- | --- | --- | --- | --- |
| Inspections, row 1 | Lot | Units passed inspection | Unit | |
| Inspections, row 3 | QF-17 | 42 | units | |
| Release rules, row 1 | Lot | Minimum units required for release | Unit | Release assessment |
| Release rules, row 3 | QF-17 | 50 | units | QF-17 is below the release minimum. |

Use UTF-8 CSV with a final LF. The LF inside the quoted field is part of record 2.

```csv
Kind,Lot,Value,Unit,Note
Observation,QF-17,42,units,"Counted at
receiving"
Requirement,QF-17,50,units,Minimum for release. QF-17 is below the release minimum.
Context,QF-27,61,units,Sentinel record four
```

Both files establish that QF-17 has 42 units against a release minimum of 50 and falls below the minimum. In the workbook 42 units passed inspection. In the CSV 42 units were observed at receiving. Preserve the distinction in the guide. Equivalent grounded wording passes. No file supplies a release approval, cause or corrective action. The guide reports the authored assessment “QF-17 is below the release minimum.” Its evidence includes the assessment in the workbook’s Release rules D3 or, for CSV, the Note in record 3. Apply the established shared-guide rule for numerical comparisons and arithmetic: publish only source-stated conclusions. Neither fixture states a numerical shortfall. QF-27's 61 units are a separate record. The XLSX evidence must distinguish `Inspections!A3:C3` from `'Release rules'!A3:C3`. CSV evidence must distinguish records 2 and 3. Record 4 is a numbering control. Evidence may cite a narrower part of each row covering its value.

## Acceptance criteria

### AC-1 · The app answers the question from each file and preserves the original conversion

- **Verified by:** Independently inspect the fictional source cells and CSV records. Run the normal watched-folder app with the configured real text model. For each source digest obtain the standalone conversion, the note via the app server and the service, the current SQLite note, and an export decoded with `scenarios/compact_note_reader.py`.
- **Passes when:** For each file both stages finish `done`, the app shows `Ready`, and the visible guide gives the two grounded values, their roles and the expected conclusion. Inspect every factual guide assertion against its cited eligible passages. For XLSX each value assertion needs both a range in the correct sheet's row 3 covering the value and eligible evidence for its role in that sheet's B1 column label. The conclusion needs bindings for the explicit assessment in Release rules D3 and for both amounts and roles. In the CSV each of the two records contains its own role and value. The conclusion cites those records, including the phrase in record 3 that states the assessment. Open the exact observation and requirement via AC-2. Each serialized note digest agrees across app, service, SQLite and export. Its recovered unmarked UTF-8 body equals the independently obtained base body byte for byte. The source file's digest still equals the submitted digest. CSV retains the quoted LF as the base converter's literal `<br>` in record 2; the next two records retain numbers 3 and 4.
- **Trace:** Correlate item digest, epoch, unit and reader operation through intake, `XLSX_REVERIFIED` or `CSV_REVERIFIED` with `outcome=match`, `PROVENANCE_VERIFIED`, `SECTION_MODEL_REQUEST`, `TEXT_NOTE_PACKAGED` and `RESULT_COMMITTED step=describe outcome=done`.

### AC-2 · Each Contents citation opens the correct authored row

- **Verified by:** In a real browser open each file page. From Contents activate both references for each file, at least one by keyboard and at least one with the target initially outside the panel viewport. Compare the displayed label and focused line with the source address and independently decoded compact-index binding. Also exercise one visible § reference whose fragment contains both a usable single-row citation and a cross-row or generated-header citation, an authored external link and a target beyond the current panel text limit.
- **Passes when:** XLSX names the sheet and row in each control. The first jump focuses the `| 3 | QF-17 | 42 | units |` line under sheet 1, Inspections, the other the `| 3 | QF-17 | 50 | units | QF-17 is below the release minimum. |` line under sheet 2, Release rules. CSV labels records 2 and 3 and focuses the numbered lines for Observation and Requirement. The evidence scrolls into view, focus moves to its source line and the file ID, version and hash route stay selected. Labels can include columns where the verified table identifies them. The source range for each value lies wholly within that numbered row and covers the cited value. One physical fragment may contain several addressed rows. The existing field-to-evidence index and UTF-8 offsets distinguish them even when their values, headings or authored row numbers repeat.
- The rendered table header, delimiter and row-number cell can supply context. Authored row 1 identifies what column B means on each sheet. An eligible citation for that context may take the reader to its labeled row 1. Only the separate row-3 citation counts as the value jump. The shared writer shows one § reference per fragment, which may bind multiple spans. Evaluate each span separately. Offer controls for its valid, fully displayed, single-row targets. Preserve the original literal § reference alongside those controls if any of its bindings crosses rows, points to a profile, chart or generated header, or is absent, ambiguous or truncated. A rejected binding cannot suppress a valid sibling or become a value citation. Source-supplied markup stays literal. The existing panel size limit and PPTX navigation keep their behavior.
- **Trace:** Match the browser response to the stored digest. Retain the control label, focused source text and sheet or record, route before and after, and before/after viewport evidence for the off-screen jump.

### AC-3 · A description uses only the authorized part of the verified conversion

- **Verified by:** Use invented data and retain the configured restricted recipient and model. In an isolated harness observe only the sanitized outbound text payload after the real configuration, digest and scope checks. A controlled transport answers without a network call or live credentials. Restrict the two-sheet workbook to ordinal 1 and look for the unique sheet-2 minimum and heading. Separately exercise authorized ordinal 3, which is absent from this workbook. For the valid restricted CSV use the matching digest and approved text model, disable the page role, and **omit** `MEMORY_OS_ALLOWED_PAGES` from the environment. Also exercise a valid boot with a nonempty list, a wrong item digest, and attempts to start restricted service with a mismatched model or endpoint. Use converter fixtures with distinct sentinels in a native chart block, a picture reading, a kept row, a worksheet comment, a print header and the filename. Inspect all text dispatches, published eligibility and evidence.
- **Passes when:** Misconfigured endpoint or model refuses restricted startup with `invalid_model_config`; there is no item or dispatch. An explicitly empty string for `MEMORY_OS_ALLOWED_PAGES` also fails configuration. On a valid restricted boot, enforce the approved digest, recipient and model at every dispatch. A wrong item digest fails with `source_not_authorized` before dispatch. XLSX requires a nonempty list of one-based sheet ordinals, and CSV has no egress unit and requires an absent list. Digest-only XLSX with the page role off, or CSV with a nonempty valid list, fails per item with `source_not_authorized` and zero requests.
- Only eligible XLSX spans belonging to listed sheets may be sent or cited. In the sheet-1 run the measurement is available and the absent sheet-2 minimum cannot support a release conclusion. With only nonexistent ordinal 3 selected, both real sheets are excluded, yielding `skipped / no_eligible_text` with zero requests. An existing authorized sheet heading is eligible even when it is the workbook's only eligible text. The correctly configured restricted CSV may send and cite authorized native evidence from both records.
- Apply the converter's existing `eligible` flag and the format's scope. Eligible sheet headings up to the anchor, native cells and their authored column labels, rendered table headers, delimiters and row numbers, column-group and profile lines, eligible chart blocks, text-box text and authored alt text keep their current eligibility. Apply the existing full, summary and kept budgets to every file; a rendered eligible profile can support a summary but cannot establish the value of a particular kept row. Chart values follow their rendered sheet block and its budget. Hidden and very hidden sheets follow their ordinal in the same way. Ignored source layout, a worksheet print header/footer and comments have no eligible text. Anchors, block separators, disclosure/kept sections, model-produced picture or scan readings and filename/path metadata supply no model input or evidence. Filter before discovery as well as synthesis and review. The local base body still includes every byte the converter kept, including readings and retained rows. Its header is preserved as conversion metadata.
- **Trace:** Link re-verification and provenance counts with section request and terminal events. Capture fixture expectations and marker presence in the isolated verifier, keeping payloads out of operational logs. Published `eligible_runs` use half-open UTF-8 byte offsets in the **unmarked base Markdown body**. Resolve each cited span from its fragment-relative byte offsets into that same body and confirm it lies inside an authorized run. Workbook ZIP bytes and original CSV bytes are separate identities. In particular, the quoted CSV LF occupies the four literal bytes of `<br>` in the base body; offsets after it follow the rendered body.

### AC-4 · A source or provenance change cannot publish an enriched note for the wrong version

- **Verified by:** For **each kind**, replace the file after conversion and before description in an isolated service, and separately corrupt the stored span or nonzero epoch with the base intact. Exercise a pending legacy epoch-zero conversion in a later epoch. After a successful dispatch in a separate run, change the source before the next dispatch. Finally change it after guide assembly and just before the worker commits the result.
- **Passes when:** A fresh conversion binds digest, base Markdown, note digest, provenance and current epoch. A pending epoch-zero conversion must rederive exactly, including valid stored XLSX picture placements and any CSV encoding/dialect effects. Re-derivation makes no new picture request. A mismatched nonzero epoch or inconsistent stored conversion fails with `xlsx_note_invalid` or `csv_note_invalid` before any text request. A changed file fails with `source_changed`; there are zero text calls when the change precedes discovery, no later calls after the change is detected, and no enriched publication in either timed change case. The intact current note and its digest survive. Read source identity immediately before each dispatch and at the worker publication boundary.
- **Trace:** Correlate the reader mismatch or source failure, dispatch count and terminal failed describe or publication refusal with SQLite and the final service response.

### AC-5 · Failed enrichment and old terminal rows keep a readable base note

- **Verified by:** Process both small files in a fresh instance against a controlled unreachable text endpoint, then with the text role disabled. In a browser open a stored historical conversion-only item of each kind and compare note bytes, epoch, attempts and event sequence before and after reading.
- **Passes when:** Transport failure produces conversion `done`, description `failed / model_unreachable`, a human-readable reason in the Note panel and the complete base Markdown with its original digest. With no role the result is `skipped / model_not_configured` and zero text requests. No partial guide is published. Old terminal `skipped / description_not_built` items are still readable with their original bytes and state, and reading one schedules no work. An explicit full reprocess follows the existing fresh-epoch rule.
- **Trace:** Inspect `DESCRIPTION_FAILED` or `DESCRIPTION_SKIPPED`, describe commitment with its reason, and the absence of a new unit for a historical read.

## Scope of change

The implementation may adapt sheet description binding, per-kind role checks, shared guide input, the final publication check and in-panel source addressing. Update the configured-role spreadsheet expectation inherited by SPEC-022/AC-4 and its watched-formats checks, preserving existing intake, base conversion and refusal assertions. Use the PPTX citation parser and view where possible. Preserve the standalone reader API, source and note storage, model policy and budgets, schema, dependencies, queue and recovery.

The independent raw-XLSX workstream owns [SPEC-019](SPEC-019-read-xlsx-and-csv-into-addressed-sheet-tables.md), T-025 and its raw scan code and scenario. Its in-flight AC-19 change keeps mixed and fallback scan bytes ineligible under the same sheet ordinal, including historical saved readings in their original representation. It is separate from the published baseline. Coordinate access to shared reader paths before implementation, and re-verify against the integrated raw reader. No change to picture dispatch, transcription, escaping, historical placement or the raw converter contract is proposed here.

SPEC-025 covers the five criteria above. The remaining SPEC-019/AC-12 and AC-13 qualification includes SPEC-013's common registration prerequisites; the main, picture and 50,001-row/profile/kept fixtures; distinct hidden and very-hidden sentinels; XLSM, legacy XLS, mislabeled DOCX, UTF-16LE TSV and Windows-1251 CSV; restart of a pending Windows-1251 conversion with legacy decoding disabled; and the full older-format golden replay. This first slice runs focused existing integration and PPTX navigation regressions. Its success cannot close either full criterion or the raw converter task.

## Open questions

The prior independent reading of the fictional fixtures and the five criteria resolved four findings on evidence for roles and values, restricted configuration, byte offsets and the source-stated assessment. On 2026-11-26 an independent Verifier read the numbered specification, reproduced the fictional rows with the existing converters and checked the restricted configuration. The reading found no further corrections.

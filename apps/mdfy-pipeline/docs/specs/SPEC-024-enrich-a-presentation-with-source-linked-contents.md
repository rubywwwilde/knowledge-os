---
id: SPEC-024
title: Enrich a presentation with source-linked Contents
roadmap: R-06
status: ready
created: 2026-11-26
updated: 2026-11-26
---

## What we build

A person opens a PowerPoint file in Knowledge OS, reads what the slides establish and follows Contents to the passages behind the guide. The existing converter provides the base Markdown, including tables, speaker notes, hidden slides and any picture readings. For a newly converted PPTX with a configured text role, use the shared compact guide and its evidence checks on verified native text. Publish the complete base body under that guide. A skipped or failed description leaves the base note readable with its reason.

Today the PPTX reader already rebuilds a saved conversion from the deck. The watched-format route labels description `description_not_built`. Word uses the shared guide, and the Note panel shows literal text. Reusing those readers and adding narrowly recognized Contents controls avoids a second guide format and a general Markdown renderer. This delivers the PPTX portion of [the office formats roadmap](../archive/ROADMAP.md) under the [converter contract](SPEC-013-one-registration-per-format.md), [PPTX source rules](SPEC-016-read-pptx-slides-from-their-xml.md), [watched intake](SPEC-022-connect-the-new-formats-to-the-watched-folder-directly.md) and [Note panel contract](SPEC-050-show-processing-and-the-note-in-the-web-app.md).

For new PPTX conversions only, this replaces the configured-role skip and zero text requests in SPEC-022/AC-3 and its watched-formats scenario. Keep that scenario's intake, picture and conversion assertions; check the new configured PPTX description or its actual failure reason. The other formats keep their own outcomes. This slice brings the PPTX guide and source-integrity behaviors of SPEC-016/AC-9 and AC-10 forward on the direct route. The common registration refactor, full fixture matrix and cross-format replay remain separate acceptance work. For enriched PPTX only, SPEC-050's literal Note panel gains the in-panel Contents controls below; source text and arbitrary Markdown remain inert.

## Acceptance criteria

### AC-1 · One fictional trial can be understood from the guide and checked against the deck

- **Verified by:** Place a fictional pump trial PPTX in a watched folder. Slide 1 reports Pump A in a native table, with measured flow **42 L/min** and minimum acceptable flow **50 L/min**. Slide 2 gives the cause and instruction only in its speaker notes: the inlet strainer was clogged, clean it and repeat the trial before release. Independently inspect the source slides and notes. Run the actual application with its configured real text model. Compare the base conversion, host note response, stored SQLite note and the guide decoded by the existing offline compact-note reader.
- **Passes when:** Conversion and description both finish `done`; the app shows `Ready`. From the guide alone a reader can tell which pump missed which minimum, its measurement, the recorded cause and the required next action. Every factual guide assertion is supported by eligible source passages and its citations lead to the supporting material. The guide adds no release approval. The offline reader recovers the exact UTF-8 body of the independently obtained base conversion, including its table and speaker notes. The host and SQLite agree on the final note digest and the source digest still matches the original file.
- **Trace:** Correlate the intake, `PPTX_REVERIFIED outcome=match`, `PROVENANCE_VERIFIED`, `SECTION_MODEL_REQUEST`, `TEXT_NOTE_PACKAGED` and `RESULT_COMMITTED step=describe outcome=done` for the item and processing epoch.

### AC-2 · Contents opens the cited source in the Note panel

- **Verified by:** In a real browser open the same file page. Activate one Contents source reference for the measured flow and one for the instruction, using the keyboard for one of them. Start at least one jump with its cited passage outside the visible area. Compare both destinations to the UTF-8 evidence spans decoded independently from the exported note. Also exercise a note in which a single physical fragment covers both slides, literal source links or HTML-like text, and a destination cut off by the panel's display limit.
- **Passes when:** For enriched PPTX, a generated Contents row offers a source control for each distinct evidence span it cites, in source order. Its destination is the source line containing the span's first UTF-8 byte. Obtain the span from the row's existing compact-index bindings and its fragment-relative offsets; the visible § number alone identifies only the containing fragment. Give the controls distinguishable names, for example the slide number and a short excerpt. Thus a row citing both slides can reach the table and the notes separately even when both occupy one fragment. Activating a control focuses its source line and scrolls the evidence into view in the current Note panel. The file, version and hash route stay selected.
- Only a canonical generated Contents row and its unambiguous, valid, fully displayed evidence destination qualify. Keep missing, malformed, ambiguous and truncated references as text. Source markup remains literal. Preserve other note kinds and the current display limit.
- **Trace:** Correlate the browser's note read with the host response digest. Record the activated controls, focused source lines, visible supporting text, an off-screen target's position before and after navigation, and the file route before and after.

### AC-3 · Only verified and authorized slide text can support the guide

- **Verified by:** Exercise the service on a fictional deck with distinct native markers in a hidden slide and in speaker notes, and a distinct accepted picture-reading marker absent from native text. Inspect outbound text-role requests at a controlled test transport. Repeat with restricted slide ordinals, a pending legacy conversion, an inconsistent epoch or stored conversion, and changed source bytes. In a separate controlled run replace the source after the first text dispatch, before another dispatch or publication.
- **Passes when:** Bind new stored conversions to the current item epoch. Re-derive the Markdown, base digest, native spans and picture placements from the source digest and saved conversion before the first text request. Accept a pending legacy epoch-zero conversion even in a later item epoch only after the same exact re-derivation. Any other mismatched epoch fails with `pptx_note_invalid` before dispatch. The standalone reader's saved-result format stays compatible. An explicit full reprocess uses its normal new epoch and binds its new conversion there.
- Speaker notes and hidden slides can supply native evidence. On restricted PPTX requests the existing digest, recipient and model checks apply, and `MEMORY_OS_ALLOWED_PAGES` selects **slide ordinals** for the text role as well as the converter's existing picture policy. A restricted digest without slide authorization cannot authorize a PPTX text request. Only the permitted slides' native material can contribute to discovery, later synthesis or evidence. A nonempty authorized set containing only slides without native material yields `skipped / no_eligible_text` with zero text requests, even if another slide has native material. A generated slide number, placeholder or picture reading alone does not count as native material.
- Picture readings, generated anchors, source paths and unlisted slide material stay out of text requests and guide evidence. The full local body still includes all slides and readings. Published `eligible_runs` and every cited byte range agree with the authorized, independently verified spans.
- Check source identity before every dispatch and again before publication. Changed bytes before discovery fail with `source_changed` and zero text requests. A change after one dispatch fails with `source_changed`, with no further dispatch or enriched publication. An inconsistent stored conversion fails with `pptx_note_invalid` before dispatch. Every refusal leaves the existing note bytes untouched. An intact base remains readable; restoration of deliberately corrupted storage is outside this check.
- **Trace:** `PROVENANCE_VERIFIED` and `SECTION_MODEL_REQUEST` on the allowed path, and the existing reader, skip or failure event with its stable reason on the refused path. Record counts and fixture marker checks without logging model payloads in the product.

### AC-4 · A failed description still shows the complete base note and its reason

- **Verified by:** Process the trial in a fresh instance with the text role configured against a controlled unreachable provider. Open the file in the running app, read its final service response and independently inspect the database. Repeat the service check with the role disabled and with a deck containing only a picture reading and no native text. Open a historical terminal PPTX conversion-only response through the host validation path.
- **Passes when:** On transport failure, conversion is `done`, description is `failed / model_unreachable`, and the panel displays the base note with a human-readable enrichment failure reason. Its complete Markdown and digest equal the base for that conversion, with no partial guide. A missing text role yields `skipped / model_not_configured`; no eligible native text with a configured role yields `skipped / no_eligible_text`, without a text request. Historical `skipped / description_not_built` notes remain readable with their original bytes and status. Reading an old row does not schedule work.
- **Trace:** `DESCRIPTION_FAILED` or `DESCRIPTION_SKIPPED`, and `RESULT_COMMITTED step=describe` with the matching outcome and reason. Cross-check the note digest through the app server and SQLite.

## Scope of change

The implementation may adapt PPTX re-verification, the existing format dispatch, source authorization, compact-guide inputs and tests, and the Note panel's PPTX Contents controls. Preserve the existing conversion Markdown and standalone re-verification interface, host API and stored rows. Keep the current picture processing policy, worker scheduling, recovery and retry behavior. Spreadsheet enrichment, general Markdown rendering, new dependencies and data migrations are outside this slice.

## Open questions

- 2026-11-26 · Independently read and corrected for four findings. The corrected scope identifies the earlier criteria it replaces. Contents navigation uses the existing field-to-evidence bindings and fragment-relative UTF-8 spans. The revised checks cover conversion epochs, empty authorized slides and a source change after dispatch.

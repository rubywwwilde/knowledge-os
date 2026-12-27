---
id: T-017
title: Convert standalone images and scans to Markdown
status: active
roadmap: R-06
spec: SPEC-014
created: 2026-11-23
updated: 2026-11-26
---

> **Where the code is:** the image and scan converter is published in `main` through the direct route. The converter contract (T-015) remains a separate refactor. The acceptance evidence and remaining criteria are recorded below.

## Goal

A standalone picture or scan — a photo of a page, a screenshot, a diagram, a multi-page scan — gives a Markdown note with the text found on it and a description of what it shows, reusing the visual reading built for PDF pages, so that it is described and searched like other notes. Built from [SPEC-014](../../docs/specs/SPEC-014-standalone-pictures-and-scans.md) and [DEC-014](../../docs/decisions/DEC-014-pictures-decoded-locally-and-read-by-the-page-model.md).

## Acceptance criteria

Stage A, now, as new files only:

- [x] AC-1
- [x] AC-2
- [x] AC-3
- [x] AC-4
- [ ] AC-5 (picture kinds on the real page model; accepted with the acceptance of the fixed code)
- [ ] AC-6 (picture kinds on the real page model; accepted with the acceptance of the fixed code)
- [x] AC-7
- [x] AC-8
- [x] AC-9
- [x] AC-12

Amendment after real files (R-1, R-2): AC-6's repetition case changed, so AC-6 is accepted again with the amendment; AC-14's real-model part waits for the shared language task of SPEC-013.

- [ ] AC-13 (picture kinds on the real page model; accepted with the acceptance of the fixed code)
- [ ] AC-14 (picture kinds on the real page model; accepted with the acceptance of the fixed code)

Amendment for picture kinds ([Q-024](../../docs/archive/OWNER.md), [DEC-018](../../docs/decisions/DEC-018-picture-kinds-as-checked-structure-rendered-by-code.md)): AC-5, AC-6 and AC-13 changed with the `describe` request and are accepted again after it is built. The checker, renderer and legend merge can be built now with stub answers; the real-model parts wait for the contract owner's ruling on where the describe request lives.

- [ ] AC-15 (picture kinds on the real page model; accepted with the acceptance of the fixed code)
- [ ] AC-16 (picture kinds on the real page model; accepted with the acceptance of the fixed code)
- [ ] AC-17 (picture kinds on the real page model; accepted with the acceptance of the fixed code)
- [ ] AC-18 (picture kinds on the real page model; accepted with the acceptance of the fixed code)
- [ ] AC-19 (picture kinds on the real page model; accepted with the acceptance of the fixed code)
- [ ] AC-20 (picture kinds on the real page model; accepted with the acceptance of the fixed code)

Amendment: model text is placed inert (one shared escaping, `markdown_escape.py`).

- [x] AC-21
- [x] AC-22 (added 2026-11-24 by the review before integration)
- [x] AC-23 (added 2026-11-24 by the review before integration)
- [x] AC-24 (added 2026-11-24 by the review before integration)
- [x] AC-25 (added 2026-11-24 by the review before integration)
- [x] AC-26 (added 2026-11-24 by the review before integration)
- [x] AC-27 (added 2026-11-24 by the review before integration)
- [x] AC-28 (added 2026-11-24 by the review before integration)
- [x] AC-29 (added 2026-11-24 by the review before integration)

Stage B, after the SPEC-013 slices land:

- [ ] AC-10 (watched folder; met by the direct connection when it lands)
- [ ] AC-11 (watched folder; met by the direct connection when it lands)

## Evidence

Stage A was checked on 2026-11-23 by a Verifier (Opus). The code under test is the code before this change plus the new stage-A files, with only `pyproject.toml` and `uv.lock` modified among the tracked files. The environment was Pillow 13.0.0, pillow-heif 1.8.1 and Python 3.14. The SPEC-014 and DEC-014 copies beside the code under test are byte-identical to this repository's copies (SHA-256 `17570947…` and `29e659af…`). All inputs were made by `scenarios/image_fixtures.py NEW_DIRECTORY [--large]` in scratch. Every run used the real entry point: `.venv/bin/python -B scenarios/read_host_image.py PATH SHA256 [--observe OBS] [--reverify RESULT]`. Its trace on stderr, its JSON on stdout and the observations were read back for each run. The loopback runs used a Chat Completions stub on 127.0.0.1 that counts requests. The repeatable commands, the numbers and the findings are in the recorded scenario `scenarios/T-017-standalone-pictures-and-scans.md`, which arrives with the converter's code (not linked here, because the file is not yet in this repository).

- **AC-1 accepted.**
  - **Run:** 20 runs with no page role: the 17 fixtures the criterion names, plus the planted PNG, TIFF and GIF. Each exited 0.
  - **Notes:** each was compared byte for byte with a note built independently from the specification's header layout (`yaml.safe_dump`, block style) and the expected unit lines: 20 of 20 were equal. Rotated JPEG 3024 × 4032; JPEG and HEIC `captured_at: '2026-05-14T10:22:31+05:00'`; MPO `image/jpeg`, `JPEG`, `frames_ignored: 1`; three-page TIFF 3 pictures, two-image HEIC 2; the animations `frames_ignored: 4`. Every reading was `model_not_configured`, and `requests` was 0.
  - **Trace:** exactly `ROUTE_SELECTED kind=image`, `PICTURE_INSPECTED`, N × `PICTURE_FINISHED outcome=unread transcription=model_not_configured`, `NOTE_RENDERED`, `SOURCE_CONFIRMED`, `FINISHED outcome=success`, with no `PICTURE_NORMALIZED` and no `PAGE_MODEL_*`.
  - **Fixtures:** probed separately with Pillow; format, frames, size, mode, compression and orientation are as named.
- **AC-2 accepted.**
  - **Requests:** six planted fixtures were sent to a stub that scans each raw request and decoded image: 12 requests, 0 planted strings, 0 EXIF dates.
  - **Outputs:** a sweep of all 427 outputs (Markdown, JSON, traces, observations) found 0 planted strings and 0 GPS values. The capture date appeared in no trace or observation, only in the two `captured_at` headers.
  - **Normalized pictures:** 31 units carry only `IHDR`, `IDAT` and `IEND`.
  - **Dropped tags:** the JPEG reports `exif_tags_dropped=9`. A separate enumeration found 12 planted EXIF tags, of which 3 are read.
- **AC-3 accepted.** 17 runs with the stub configured all exited 1 in 0.15–0.30 s, with the reasons the criterion lists:
  - `picture_limit` for the three PNGs and both TIFFs, with `limit` pixels, pixels, edge, units and edge;
  - `picture_malformed` for the `zTXt` chunk;
  - `picture_unsupported` for random, ZIP, MP4, EPS, SVG, the truncated HEIC, and the float and LAB TIFFs;
  - `empty_source`, `source_limit` and `source_changed` for the empty file, the 51 MiB file and the wrong digest.

  The stub counted 0 requests, and there were 0 `PICTURE_NORMALIZED`. Stderr held only trace lines and stdout one JSON line. `decoder_warnings=1` for the 10,000 × 10,000 PNG. Each failure has one `FAILED stage=… reason=… error_class=…` and `FINISHED outcome=failed`.
- **AC-4 accepted.**
  - **Normalization:** `normalize_picture` ran in two separate processes on 31 units, with identical SHA-256 for every output. All outputs were within 4 MiB, 2,048 px and 4,000,000 px. The noise JPEG took 3 steps (1,257 × 943); 29,999 × 1 became 2,048 × 1; 16-bit 0/32,768/65,535 became 0/128/255; transparent pixels became white.
  - **`read_visual`:** a constructed 2,049 px PNG and a JPEG were refused with `visual_image_limit`, with 0 requests.
  - **Scenario with the stub:** the truncated JPEG and the corrupt LZW TIFF exited 0 as local notes unread for `picture_malformed`, with 0 requests and trace-only stderr. libtiff's output was captured as `decoder_stderr_bytes=43`.
- **AC-5 accepted.** Real requests went to `gpt-6.1-terra` at the OpenAI endpoint: two runs of the four fixtures, plus a third run of the scan. In every run:
  - the page-2 transcription contained `7341-KESTREL`;
  - the scene's transcription was `model_abstained`, and its description names a house and a tree;
  - the graphic's description names three red circles;
  - the diagram has a claim with subject `Intake` and object `Archive`;
  - each picture cost at most 2 requests, and `pictures.requests` equalled the observed dispatches (4/2/2/2);
  - each observation carried one PNG within limits and one prompt by digest;
  - every evidence range lies inside an accepted reading and equals its quote.

  In run 1, one description of the scan failed with `model_unreachable` (finding 1). The third run of the scan was clean, with `outcome=read` for both pictures.
- **AC-6 accepted.** All four runs exited 0 with a local note:
  - closed port: `model_unreachable` for both readings, `requests` 2, equal to 2 dispatches with errors;
  - invalid JSON: `model_answer_invalid` for both;
  - repetition: `accepted` and `native_text_repeated`, with no visual block in the body (superseded by the amendment: see "Amendment after real files" below, where AC-6 is accepted again);
  - 17-page TIFF: 16 dispatches, `requests` 16; pages 1–16 transcribed; 18 `PAGE_MODEL_REFUSED reason=model_budget`; 16 `PICTURE_NORMALIZED`.
- **AC-7 accepted.** Restricted mode was run with the real page role.
  - **Allowed digest, pages `1`:** 2 dispatches, both carrying picture 1. Picture 2's two readings were refused with `visual_unit_not_authorized`, and it was never normalized.
  - **Another file's digest:** all 4 readings were refused with `source_not_authorized`, with 0 `PICTURE_NORMALIZED` and 0 dispatches.
- **AC-8 accepted.**
  - **Unchanged results:** `--reverify` on 9 saved results (4 from AC-5, 4 from AC-1 and the 17-page TIFF) gave `verified`. Body and spans were equal to the saved ones, with no eligible span. The reading ranges equalled independently computed reading byte ranges. There were 0 dispatches and 0 `PICTURE_NORMALIZED`.
  - **Changed copies:** 10 copies, each with one character changed in a provenance reading, the note body or the header capture date, all gave `image_reading_invalid` with exit 1.
- **AC-9 accepted.**
  - **Diff:** `git diff --stat` against the code before this change lists only `pyproject.toml` (Pillow and pillow-heif) and `uv.lock`.
  - **Regressions:** `uv run --locked pytest` gave 373 passed. The sources before this change, run alone, gave 274 passed.
  - **PDF:** `scenarios/read_host_pdf.py` on a fictional text PDF and a fictional mixed PDF gave the same Markdown SHA-256 before and after the change.
- **AC-12 accepted.**
  - **10,000 × 7,999 RGBA PNG:** normalized in 831 ms; the child peak was 763 MB (`_report_rss`, two runs).
  - **2,000-page TIFFs, distinct and identical:** inspected in 183 and 186 ms. Each decoded exactly 16 units and made 16 dispatches; the identical-page TIFF reused nothing.
- **Logs.** All 13,186 trace lines carry exactly the keys of `tests/fixtures/trace_samples/image.txt`, and all 19 blocks occur. Using the trace alone, the stages, route, outcome and last good boundary were reconstructed for a successful run (the diagram) and two failed runs (the 20,000 px PNG: `ROUTE_SELECTED` then `PICTURE_REFUSED stage=inspect`; the wrong digest: `SOURCE_READ` then `FAILED stage=identity`). Each agreed with its JSON result. The service process never imports Pillow.
- **Implementer deviations (1)–(10):** all acceptable; none is a defect.
  - (1), (2) and (8) are additive and keep the specified keys and shapes.
  - (3) fills a rule the specification left open, consistently with AC-5.
  - (4) and (6) follow Pillow's and pillow-heif's behaviour, with the specified output.
  - (5) is a reading of "EXIF tags present" that matches AC-2's count.
  - (7) concerns chunk types, not chunk counts.
  - (9) is confirmed in Pillow 13.0.0: GIF `n_frames` seeks with `update_image=False` and loads no frame.
  - (10) is done by this record.
- **Findings** (not defects):
  1. One AC-5 dispatch of 26 failed with `model_unreachable` in the shared transport `model_transport.py`, which T-017 does not change. It was handled as AC-6 requires, and its cause was not investigated (untested hypothesis: the transport child's 0.5 s `SIGALRM` owner check interrupting a blocking call).
  2. `visual_child.py` `TIFF_STRUCTURE` lists `305_000`, apparently meant as 305 (Software). The entry is dead, and the count still matches the specification.
  3. `test_the_only_child_is_the_decoder_even_for_eps` watches `Popen` only in the service process, so it cannot see a program started by the decoder child. AC-3 holds by construction: EPS is not an allowed decoder, and the child's environment is empty.
- **Requests:** 26 real page-model requests in all (AC-5 24, AC-7 2), plus loopback stub requests only.
- **Verdict:** stage A is accepted (AC-1 to AC-9 and AC-12). AC-10 and AC-11 remain for stage B.

### Amendment after real files (R-1, R-2), checked 2026-11-23

A Verifier (Opus) checked the amendment. The code under test is the accepted stage-A code plus the amendment (`converters/image.py`, `visual_input.py`, `image_fixtures.py`, tests, trace sample). The amended SPEC-014 and DEC-014 are byte-identical beside the code and here (SHA-256 `ee922663…` and `2366bd8e…`). Fixtures were regenerated into a new scratch directory. Every run used `scenarios/read_host_image.py` with the trace, JSON and observations read back. The details are in the recorded scenario's section "Amendment after real files".

- **Shared files and the earlier criteria.**
  - **Shared files:** `git diff --name-status` against the code before this change still shows only `pyproject.toml` and `uv.lock` as modified; every other path is new. `pdf_text.py`, `model_roles.py`, `reader.py`, `notes.py`, `provenance.py`, `visual_evidence.py` and `routes.py` have no diff.
  - **Regressions:** `uv run --locked pytest` gave 380 passed.
  - **AC-1:** 20 runs pass the same byte-for-byte check. The 19 notes whose fixture bytes are reproducible are identical to the notes of the first acceptance. The AVIF encoder writes different bytes on each generation, so the animated AVIF note differs only in its digest and size.
- **AC-6 accepted again.** The runs used loopback stubs.
  - **Closed port:** `model_unreachable` for both readings, `requests` 2, equal to 2 dispatches with errors.
  - **Invalid JSON:** `model_answer_invalid` for both.
  - **Word-for-word repetition:** the stub answered the same 76-character paragraph for both readings. Both readings were `accepted`. The body holds the transcription, then `### Visual content (picture 1)`, then the description. `--reverify` gave `verified`.
  - **17-page TIFF:** unchanged, with 16 dispatches, `requests` 16 and 18 `model_budget` refusals.
- **AC-13 accepted.**
  - **Diagram, two real runs:** `diagram_ru.png` (12 boxes, 6 labels of 40 or more characters) went to `gpt-6.1-terra`, with 2 requests per run. Both readings were `accepted` in both runs, and the body holds `### Visual content (picture 1)`. Each description (476 and 571 characters) names all 6 long labels, in arrow order. Each run has 22 grounded claims linking consecutive boxes (1→2, 2→3, …), and every evidence range lies inside an accepted reading.
  - **Threshold cases:** an independent harness ran `read_visual` with a stub page reader and the native text `P` (120 characters, inside three paragraphs). (a) 300 characters quoting `P` once was accepted. (b) `P` plus 40 characters and (c) `P` three times were refused with `native_text_repeated`, with a `PAGE_MODEL_REFUSED` line each.
  - **Text scan, two real runs:** every description of the 2-page scan was `model_abstained`.
- **AC-14 stub part passed; AC-14 is not ticked.** Its real-model part waits for the shared language task.
  - **Which code each request gets:** an independent recorder of the reader's `language` argument was used, with `language_hint` patched to the drafted rule, because `memory_os/language.py` does not exist yet. The results were: no setting and a Russian transcription gave none, then `ru`; the setting `kk` gave `kk`, then `ru`; a refused transcription with the setting `ru` gave `ru`, then `ru`. An invalid setting `RU!` is ignored. Without the stand-in, the description gets no code, which is the specification's interim behaviour.
  - **No code means byte-identical requests:** the request bodies received by a loopback stub for scan, scene, graphic and diagram were captured from the accepted stage-A code and with the amendment. All 10 bodies are byte-identical. With `MEMORY_OS_VISUAL_LANGUAGE=ru`, the old-signature `page_reader` is called without the keyword: the runs succeed, the 10 bodies are still identical, and the trace shows `language=ru`.
- **Logs.** All 626 trace lines of these runs carry exactly the sample's keys, including `PAGE_MODEL_STARTED language=`.
- **Findings** (not defects):
  4. While `page_reader` takes no `language`, the trace's `PAGE_MODEL_STARTED language=ru` records the code that was computed, not one that was sent. Once the shared task lands, the two will mean the same.
  5. `diagram_ru.png` is drawn with the first Cyrillic system font found (Arial, DejaVu Sans or Liberation Sans), so its bytes and digest depend on the machine.
- **Requests:** 12 real page-model requests in this check (AC-13: diagram 2 × 2, scan 2 × 4). None failed with `model_unreachable`, so no rerun was needed. The rest ran on loopback stubs.
- **Verdict:** AC-6 and AC-13 are accepted. The stub part of AC-14 passed, and AC-14 stays open for its real-model part.

### Amendment for picture kinds (Q-024), stub evidence, checked 2026-11-23

A Verifier (Opus) checked the code side of the picture-kinds amendment. The code under test is the accepted stage-A code plus the R-1/R-2 and picture-kinds work (new `visual_structure.py` and `visual_render.py`). SPEC-014 is byte-identical beside the code and here (SHA-256 `8203f195…`), and so are DEC-014 (`2366bd8e…`) and DEC-018. The shared `describe` request does not exist yet; it lands through T-024. So no real-model check of AC-15 to AC-20 was possible, 0 real requests were made, and nothing in this block is ticked.

The evidence comes from my own stub harness, separate from the Implementer's tests. It drives the real converter through `memory_os.image_reader.read_host_image` and `reverify_image` with a stand-in page role. Its reader has the relayed signature `read(ordinal, png, mode, *, language=None, use_transcription=True)` and remembers its own scan answer for each ordinal. The fixtures were freshly generated. 59 checks were run, and 57 passed as first written. The 2 others were my own over-strict expectation of a blank line; see finding 6.

- **AC-18, all stub cases hold, but not ticked.** Two parts remain: the real-model scene, and defect D1 below.
  - **Labels absent:** 2 nodes absent from the transcription fall back to `structure_too_small`. `dropped_nodes=2` and `dropped_edges=2` equal the planted counts. The body shows the prose block, and `PICTURE_STRUCTURE_FALLBACK picture=1 kind=diagram reason=structure_too_small` is in the trace. The describe request carried the reader's own scan text, and `--reverify` gives `verified`.
  - **Other fallbacks:** a one-entry callout list and a chart without values give `structure_too_small`; a failed diagram with empty `prose` gives `model_abstained`; duplicate node ids give `structure_invalid`.
  - **Refusals:** an extra key in the answer, and a control character in a label, give `model_answer_invalid`.
  - **`kind: text`:** with an accepted transcription it is `accepted` with no block and `described` 0. Without one it gives `structure_too_small` and the prose.
  - **Merged claim:** a callout table whose merge removes the line of a claim gives `merge_dropped_claims=1`. The legend appears once, item 3 shows `no`, and `--reverify` gives `verified`.
  - **Reuse:** a second reading with the same picture, transcription and code gives `reused=1` with the same block and no request, while a different transcription is not reused.
  - **64 nodes and 63 edges** with `"`, `#`, `<`, `>` and `` ` `` in every label: 0 drops, every escape present, the validator passes, `--reverify` gives `verified`. Mermaid 11.4.1 parsed it (64 vertices, 63 edges).
  - **Match form:** NFD against NFC, `Коленча-\nтый` (rendered `Коленчатый`), `северо-\nзапад` (rendered `северо-запад`), a soft hyphen, NBSP, `−5` against `-5`, and `12т` with the unit `т` all occur. `и` inside `й`, `5²` and `1,5` against `1.5` do not.
  - **Chart:** with `12т` and `7т` printed only inside the values, the headers read `Выпуск (т)` and both values are kept. An unprinted value is dropped, with `dropped_values=1`.
  - **Legend layouts, merged:** `1 — Вал`, `- 1. Вал`, a Markdown table with its delimiter row, two items on one line, and an item wrapped over two lines.
  - **Legend cases, kept as they are:** a `---` rule separated from the legend by text, `Деталь 7 вал передаёт момент.`, the label `3 Клапан` before the legend line `3. Клапан` (the legend line is merged), the line `12 80`, and a number line of a dropped row.
  - **Broken legend:** with row 5 dropped, only the block 1–4 is merged; `legend_rows_unmerged=2` and `legend_lines_merged=4`.
  - **Number lines:** a line of table numbers is removed (`number_lines_merged=1`). With no legend block nothing is removed, and all 3 rows are counted.
  - **Counts through the converter:** legend 3, number lines 1, unmerged 0 and dropped callouts 1, as planted.
- **AC-15, stub part:**
  - **Diagram:** 8 Cyrillic labels in 2 groups, with `"`, `#`, `<`, `>` and parentheses, and 9 edges (one two-way, one labelled, one self-loop). All 9 edges are kept with their direction, and the validator passes.
  - **Mermaid:** 11.4.1, the Architect's scratch install, parsed the block: 8 vertices, 9 edges, 2 subgraphs. It also parsed the labels `end` and `subgraph` and a `|` inside quoted labels. As negative controls, `[""]`, `|""|` and an unescaped `"` each failed to parse.
  - **Re-derivation:** re-rendering the stored structure twice gives the same bytes, and `--reverify` gives `verified`. A provenance with one label that does not occur gives `image_reading_invalid`.
- **AC-16, stub part:** 14 callouts, 12 drawn, under a bare-number grid. Items 13 and 14 show `no`. Each legend name occurs once outside the summary, no number-only line remains, and `legend_rows_unmerged=0`.
- **AC-17, stub part:** a 5 × 2 chart. The headers read `Цех А (т)` and `Цех Б (т)`. 9 values are kept, and the unprinted `99` is dropped (`dropped_values=1`).
- **AC-20, code side only:** the body sizes need real readings. The test-only option `--describe-mode mixed` that AC-16 and AC-20 name is not yet in `scenarios/read_host_image.py` (finding 7).
- **Without the capability:** with today's `ModelRoles` reader, the second request stays `mixed` for scan, scene, graphic and diagram.
  - The 10 request bodies are byte-identical to those captured from the accepted stage-A code, with and without `MEMORY_OS_VISUAL_LANGUAGE=ru`.
  - The notes are byte-identical to the R-1/R-2 acceptance run.
  - `readings` gains `kind: none` and `fallback: none`, and each provenance entry has exactly 4 keys.
  - The trace now shows `language=none` when the code cannot be sent, which closes finding 4.
- **Shared files:** `git diff --name-status` against the code before this change still shows only `pyproject.toml` and `uv.lock` as modified, and everything else is new.
- **Regressions:** `uv run --locked pytest` gave 427 passed.
- **Logs:**
  - All 512 trace lines of these runs carry exactly the sample's keys (17 `PICTURE_STRUCTURE_VALIDATED`, 7 `PICTURE_STRUCTURE_FALLBACK`).
  - **The absent-labels run, from the trace alone:** route `kind=image`, one normalization, `scan` accepted with 0 claims, `describe` accepted with `kind=diagram`. Then `PICTURE_STRUCTURE_FALLBACK reason=structure_too_small`, and `PICTURE_STRUCTURE_VALIDATED fallback=structure_too_small` with 0 nodes, `dropped_nodes=2` and `dropped_edges=2`. Then `PICTURE_FINISHED outcome=read`, rendering, confirmation and success. This agrees with the result: `fallbacks` 1, `structured` 0, `requests` 2, and the prose under the visual heading.
- **Defect D1 (a stated rule is broken; small):** SPEC-014 says `PICTURE_STRUCTURE_FALLBACK` "comes directly before" `PICTURE_STRUCTURE_VALIDATED`.
  - `read_visual` emits the fallback while the descriptions run, and the converter emits the validation event later, in its summary loop.
  - On a 2-picture TIFF with two fallbacks, the trace reads: FALLBACK 1, the describe request of picture 2, FALLBACK 2, VALIDATED 1, VALIDATED 2. A single picture is unaffected.
  - Expected: each FALLBACK directly before its own VALIDATED (for example, emitted by the converter).
  - To reproduce: the harness's `run()` on `scan.tif` with a structure whose labels do not occur.
- **Findings** (not defects):
  6. When a legend fills whole lines, the result after the merge differs by layout. `1 — Вал` lines leave one blank line between the text before and after the block, while `- 1. Вал` and Markdown-table lines leave none, because the leftover markup lines are removed as filler. Both are merged, as AC-18 asks.
  7. `scenarios/read_host_image.py` has no `--describe-mode mixed` option yet, which AC-16 and AC-20 need for their real runs.
  8. In `merge_legend` and in the match form, a line-end `-` is joined only when a letter comes before it. The specification names only the letter after it.
- **Verdict:**
  - Every stub-checkable case of AC-18 holds, but AC-18 is not ticked, for two reasons. Its first verification item, the AC-5 scene with the real model through `describe`, cannot run until T-024 lands. And defect D1 breaks a stated logging rule.
  - The stub parts of AC-15, AC-16 and AC-17 hold, and AC-20's code side is noted.
  - AC-5, AC-6, AC-13, AC-15 to AC-17, AC-19 and AC-20 wait for the `describe` request.

### Picture kinds, re-check after the fixes, 2026-11-23

A Verifier (Opus) re-checked the same code after the Implementer's fixes. The amended SPEC-014 is byte-identical beside the code and here (SHA-256 `85456bd0…`), and so is DEC-018 (`7c8d2832…`). The fixtures were generated fresh, and my harness was extended. 0 real requests were made.

- **Harness:** 64 of 64 checks pass.
  - **D1 fixed:** on a 2-page TIFF with two fallbacks, the structure events read FALLBACK 1, VALIDATED 1, FALLBACK 2, VALIDATED 2. In the full trace, every `PICTURE_STRUCTURE_FALLBACK` is directly followed by `PICTURE_STRUCTURE_VALIDATED`.
  - **Finding 6 fixed:** all five whole-line layouts (`1 — Вал`, `- 1. Вал`, the Markdown table with its delimiter row, two items on one line, a wrapped item) now give exactly one blank line between the text before and after the legend.
  - **Finding 8 settled:** the specification now states the letter rule, and `12-\n5` neither occurs as `125` nor as `12-5` (it stays `12- 5` in the match form).
  - **Finding 7 fixed:** with a describe-capable reader, `--describe-mode mixed` (through `read_host_image(…, describe_mode="mixed")`) makes the second request `mixed`, with `kind: none` and no structure events. Without the option, the second request is `describe`. The stub body sizes (describe 467 bytes against mixed 302 bytes) only show that the option works, because the stub's mixed answer is a 11-character placeholder. AC-20 needs real readings.
  - All AC-18 stub cases from the previous check still hold.
- **Mermaid 11.4.1:** the re-emitted AC-15 grouped Cyrillic diagram (8 vertices, 9 edges, 2 subgraphs) and the 64-node escape block (64 vertices, 63 edges) both parse.
- **Without the capability:** the second request stays `mixed`. 20 request bodies (scan, scene, graphic and diagram, with and without `MEMORY_OS_VISUAL_LANGUAGE=ru`) are byte-identical to those captured from the accepted stage-A code, and the notes are identical to the R-1/R-2 run.
- **Shared files:** only `pyproject.toml` and `uv.lock` differ from the code before this change.
- **Regressions:** `uv run --locked pytest` gave 434 passed.
- **Logs:** 548 trace lines match the sample's keys.
- **Verdict:**
  - AC-18's stub cases all hold, and D1 and findings 6 to 8 are closed.
  - AC-18 is still not ticked. SPEC-014's acceptance line accepts "AC-15 to AC-20 once the describe request has its home (their stub parts before)", and AC-18's "Verified by" lists the AC-5 scene read by the real model. By that wording the real-model item belongs to AC-18 itself, not to T-024: it is run here once `describe` lands, and AC-18 is ticked then.

### AC-21 · Model text is placed inert, checked 2026-11-23

A Verifier (Opus) checked the code as accepted after the real-file run plus new work (`markdown_escape.py`, the escaping in `converters/image.py` and `visual_render.py`, and tests). SPEC-014 is byte-identical beside the code and here (SHA-256 `8e74547f…`). AC-21 is verified by module tests and the scenario with a stub page role; it has no real-model part, so 0 real requests were made. The fixtures were generated fresh.

- **Own harness:** 57 of 57 checks pass. It drives the real converter through `read_host_image` and `reverify_image` on the 2-page TIFF, with a stand-in reader.
  - **Hostile content:** every transcription holds all the hostile lines of AC-21: a comment opener and closer, `<script>`, `&lt;`, the two fences, `# H`, `#tag`, `> [!note]`, the list and rule lines, links, an image, `[[Wiki]]`, a footnote, `$$x$$`, `%%c%%`, `==hi==`, `^block` and `| a | b |`. It also holds 4-space and tab indents (two of them indenting `# H` and `> [!note]`), `C# and 2^3 and 50% and x^2`, `Ящик 7, вес 50%.` and emphasis, strike, code and backslash.
  - **Three runs:**
    - two scenes, whose prose holds every line and whose summary holds them all on one line;
    - callouts named `Вал | ось`, `Шкив` with a comment opener, and `Клапан ]]`, beside a diagram with the labels ```` ``` ````, `%%{init: {theme: dark}}%%`, `"`, `#quot;` and `<A> #`, in a group `%%x%%`;
    - a chart with a hostile series name, unit and categories, beside a diagram that falls back to hostile prose.
  - **markdown-it** (`commonmark` plus `table`):
    - the headings are only `Picture 1`, `Visual content (picture 1)`, `Picture 2` and `Visual content (picture 2)`, in order;
    - the tables are exactly one with 3 columns and 3 rows for the callouts, and one with 2 columns and 2 rows for the chart;
    - there is exactly one `fence` with info `mermaid`, for the diagram;
    - none of the forbidden token types appears.

    As a negative control, the same text unescaped gives an `html_block`.
  - **Reading ranges:** none holds an unescaped `%%`, `==`, `[[`, tag or block id. As a negative control, the unescaped text shows 9 such marks.
  - **Escaping kept to what is needed:** `C#`, `2^3`, `50%` and `x^2` stay unescaped, and `Ящик 7, вес 50%.` is placed byte for byte.
  - **Decoding** (backslash before ASCII punctuation removed, line-start indentation removed from both sides):
    - every transcription range decodes to the merged transcription;
    - the fallback and scene prose ranges decode to the stored prose;
    - the summary lines of the callout, diagram and chart pictures decode to their stored summaries;
    - every table cell decodes to its checked value, and the chart header cells to `name (unit)`;
    - the Mermaid labels decode through the entities (`#quot;`, `#35;`, `#lt;`, `#gt;`, `#96;`, `#37;`) to the checked labels.
  - **Published quotes:** every quote equals its body slice byte for byte. The quotes include `[[Wiki]]`, `%%c%%`, `#tag`, `^block`, `Вал | ось` and a quote across two indented lines. Each decodes to its grounded quote, apart from the removed indentation.
  - **Re-derivation:** the validator passes, and `--reverify` gives `verified` with the same body in every run.
- **Mermaid 11.4.1** (the Architect's scratch install) parses the escaped fence: 5 vertices, 4 edges, 1 subgraph. As a negative control, a label with a raw `%%{init…}%%` fails to parse.
- **Through the scenario:** `scenarios/read_host_image.py` was run on the 2-page TIFF with a loopback stub answering the hostile lines for `scan` and `mixed` (today's reader).
  - It exited 0 after 4 requests. The headings are only the code-written ones, there are no forbidden tokens, and the 4 reading ranges decode to the hostile text.
  - Stderr holds trace lines only, and all 186 trace lines match the sample.
  - `--reverify` through the scenario gives `verified`.
- **Shared escaping:**
  - `tests/test_markdown_escape.py` (SPEC-016's hostile fixtures and the four Obsidian rules) and `tests/test_image_inert.py` pass: 120 tests.
  - `markdown_escape.py` is byte-identical between the images and DOCX converters' code. The PPTX copy now differs, because of the rewrite in progress there, which is outside this check.
- **Unchanged requests:** without the capability, 20 request bodies (scan, scene, graphic and diagram, with and without `MEMORY_OS_VISUAL_LANGUAGE=ru`) are byte-identical to those captured from the accepted stage-A code. The notes of plain readings are identical to the R-1/R-2 run.
- **Shared files:** only `pyproject.toml` and `uv.lock` differ from the code before this change.
- **Regressions:** `uv run --locked pytest` gave 554 passed.
- **The Implementer's reading on the summary is consistent with the specification.** The rendering rules show the summary only before a Mermaid block or a table, while "fallback and `scene`: the prose". So a scene's summary is stored but never placed, and AC-21's summary-line decoding applies to diagram, callout and chart pictures, which I checked.
- **Findings** (not defects):
  9. AC-21 asks that "the `scene` prose and summary each hold every hostile line", but a scene's summary is never rendered, and a summary is one line by the schema (a line break refuses it). The Architect could name the kinds whose summary is checked, and say that the hostile lines are joined on one line there.
  10. `validate_flowchart` still accepts a raw `%` in a label. The renderer always encodes it, so this is only a weaker guard than the emitted subset.
- **Verdict:** AC-21 is accepted and ticked.

## Work log

- 2026-11-23 · Orchestrator. The owner asked in conversation (translated) to take on finishing the remaining formats while the work on enriching the Markdown we already get goes on. Order from Q-013: images and scans first, then DOCX and PPTX. The converter contract (SPEC-013, T-015) waits for the commit of T-012/T-014, so the format is built now as new files only and registered once the contract slices land. An Architect (Opus) writes the specification. The task moves to `tasks/active/` when the specification is ready.
- 2026-11-23 · Orchestrator. SPEC-014 is `ready`: written by an Architect (Opus), read by a separate Verifier (Opus), corrected by 19 findings, 10 of them blocking (the largest changes: all decoding in a child process with captured stderr, a pre-check before any decode, at most 16 decodes per conversion, reuse decided from raw bytes before decoding, a header writer of its own). The owner chose pillow-heif for HEIC ([Q-020](../../docs/archive/OWNER.md)). The Orchestrator corrected one label in AC-5 that the records check could not read. An Implementer builds stage A as new files only.
- 2026-11-23 · Implementer (Sonnet). Stage A built. New: `visual_input.py`, `visual_child.py`, `converters/image.py` (own header writer, assembly, re-derivation), `image_reader.py`, `scenarios/read_host_image.py` (`--reverify`, `--observe`), `scenarios/image_fixtures.py` (invented pictures, `--large` for AC-12), `tests/{conftest,trace_support,test_visual_input,test_image_reader,test_image_limits}.py`, `tests/fixtures/trace_samples/image.txt`; changed: `pyproject.toml` and `uv.lock` only (Pillow 13.0.0, pillow-heif 1.8.1, lock via `uv lock`). Measured before the change: 274 passed. After: `uv run --locked pytest` 373 passed. The PDF scenario's Markdown hash on a fictional PDF is equal to the one the source before the change gives. Two live smoke runs on invented fixtures with `gpt-6.1-terra` at the OpenAI endpoint (the model named in the earlier PDF mixed-page records): the 2-page scan TIFF (4 requests; code `7341-KESTREL` read, evidence offsets match the body, `--reverify` verified, two tampered copies `image_reading_invalid`) and the scene HEIC (2 requests; description names house, roof and tree; transcription `model_abstained`). One earlier run of the scene had its transcription fail `model_unreachable` (transport error; the rerun was clean), so a Verifier should expect a rare provider error. AC-5, AC-6 (real endpoints), AC-12 timing on the real child are for the Verifier; nothing is ticked.
- 2026-11-23 · Implementer (Sonnet). Deviations from SPEC-014 (all additive or read-as-written; none changes a measured layout): (1) `normalize_picture` takes optional `session=` (counts the 16-decode cap and refuses the 17th with `model_budget` before starting a child) and a private `_report_rss` for the test-only peak-memory option; `VisualSession.reuse(data, unit_number, mode, ordinal, trace)` is the pre-decode reuse lookup; `admit(..., trace=None)` emits `PAGE_MODEL_REFUSED` when a trace is given. (2) `PICTURE_REFUSED` also carries `decoder_warnings` and `decoder_stderr_bytes`, because AC-3 asks for `decoder_warnings` >= 1 on the 10,000 x 10,000 PNG and no other block is emitted for a refused source. (3) `PICTURE_FINISHED outcome`: `read` when each reading is accepted or `model_abstained` and at least one is accepted, `partial` when one is accepted, `unread` otherwise (the spec leaves the rule open; AC-5 expects `read` for a text-free scene). (4) `MPO` is not in Pillow's open-format list (it is opened through the JPEG factory), so the allowed list has 8 names and MPO is recognised from the opened image. (5) `exif_tags_dropped` counts IFD0, Exif, GPS and Interop tags, without the pointer tags; for TIFF it leaves out the structure tags (size, strip, compression and so on), IFD1 is not counted. (6) pillow-heif applies the EXIF orientation itself and resets it to 1, so a HEIC's displayed size comes from the decoder. (7) Normalized PNGs may hold several `IDAT` chunks (Pillow splits them); the test allows `IHDR`, `IDAT`..., `IEND`. (8) Provenance shape: `readings{N:{transcription,description,reason}}` and `visual_evidence{N:{transcription|description:{claims,credits}}}`; failures of the source name `FAILED stage=inspect` (stage `convert` is not used). (9) Not verified: that Pillow's GIF `n_frames` counts frames without decoding their pixels (the spec says frames are never decoded); the 5-frame GIF reports `frames_ignored: 4` as required. (10) The scenario record file is left to the Verifier. Written to these records: only this log.
- 2026-11-23 · Verifier (Opus). Stage A accepted: AC-1 to AC-9 and AC-12 are ticked, with the evidence above, from runs of `scenarios/read_host_image.py` (the code before this change plus the new stage-A files) on freshly generated invented fixtures.
  - **Runs:** 26 real requests to `gpt-6.1-terra` (AC-5, AC-7). The rest ran on loopback stubs or with no role.
  - **Deviations:** none of the ten is a defect.
  - **Findings:** three, none blocking: a rare `model_unreachable` in the shared transport; a dead `305_000` entry in `visual_child.py`; an EPS module test that cannot see grandchildren.
  - **Written:** `scenarios/T-017-standalone-pictures-and-scans.md` beside the converter's code, and the criteria, Evidence and this entry here. No code was changed, and nothing that writes was run in this repository.
  - **Remaining:** stage B (AC-10, AC-11) after the SPEC-013 slices land.
- 2026-11-23 · Orchestrator. Fixed two of the Verifier's non-blocking findings at their cause: (2) `visual_child.TIFF_STRUCTURE` held a stray `305_000`; tag 305 (Software) is not structure but one of the tags SPEC-014 says are never kept, so it is now counted in `exif_tags_dropped` like any other dropped tag (new test: a TIFF carrying only a Software tag counts one more dropped tag than the same TIFF without it); (3) the EPS test watched only the service process, so a new test runs the decoder's own open step in-process with every way of starting a program blocked and checks EPS is refused as `picture_unsupported` with nothing started. `uv run --locked pytest`: 375 passed. Finding (1), a rare `model_unreachable` in the shared `model_transport.py` (1 of 26 real requests), lies outside this task; it was passed to T-021, which reworks the re-send on `model_unreachable` for every kind.
- 2026-11-23 · Orchestrator. Stage A is accepted by the Verifier (Opus); the remaining criteria are the watched-folder stage, which waits for the SPEC-013 slices (built after the speech work and T-021 are committed). Committing it is the owner's word. Models in this task: Architect and Verifiers Opus, Implementer Sonnet.
- 2026-11-23 · Orchestrator. On the owner's word in conversation (translated: "Yes, commit"), stage A is closed; its code is not part of this repository yet. Its specification and decision copies equal the originals here.
- 2026-11-23 · Orchestrator. First real-file run, on a labelled diagram the owner supplied, used under his recorded consent ([Q-023](../../docs/archive/OWNER.md)), with the accepted stage-A code. Without a role: done in 0.5 s, 51 MB. With `gpt-6.1-terra`: 2 requests, 49 s. The transcription was accepted and holds every label of the diagram (checked against the picture by the Orchestrator), with 15 relation claims, all grounded and consistent with the arrows. Finding R-1: the description was refused `native_text_repeated`, because a description of a labelled diagram quotes labels of 40 characters or more that are also in its own transcription; the note therefore has the labels and claims but no description of how the parts connect. Finding R-2 (shared with DOCX and PPTX): the page prompt asks for "the document language" while the model sees only the picture, so a reading can come back in any language (see T-018). Both go to the Architect of SPEC-014.
- 2026-11-23 · Orchestrator. SPEC-014 amended after the real-file run (R-1: a picture's own transcription is no longer native text, and a description is refused as repetition only when native paragraphs of 40+ characters make up at least half of it, every occurrence counted; R-2: a language code computed by code is passed on each page-model call, per SPEC-013's ruling, then under reading). The amendment was read once by a Verifier (Opus), corrected by 3 findings, 1 blocking, and is `ready`. AC-6 is reopened because its repetition case changed; AC-13 and AC-14 are new.
- 2026-11-23 · Implementer (Sonnet). Amendment built on top of the accepted stage-A code. R-1: `visual_input.read_visual` calls `_visual_answer(text, "")` and then its own rule `_mostly_repeated` (paragraphs of the passed native text with 40+ normalized characters; every occurrence counted without overlap through a coverage mask; refused as `native_text_repeated` only at 50% or more, mode `mixed` only, nothing cut). The image converter passes `""` to both readings; the transcription no longer reaches the description as native text. `pdf_text.py` and every shared file are unchanged. AC-6's repetition test now expects both readings `accepted` with both texts in the body. AC-13: `scenarios/image_fixtures.py` writes `diagram_ru.png` (12 boxes, 6 labels of 40+ characters, snake of arrows; needs a Cyrillic TrueType font, found among Arial, DejaVu Sans, Liberation Sans, otherwise the generator stops with a message); module tests cover cases (a) accept, (b) and (c) refuse, the threshold numbers 40%, about 75% and 360/362, and the fixture shape. One real run (2 requests, `gpt-6.1-terra`, key from the process environment) on the diagram: both readings `accepted`, the description names all 6 long labels in arrow order (box 1 to 2, 2 to 3 and so on), the transcription 326 characters. The text-scan description bound is for the Verifier on `scan.tif`: both texts are in the result's `provenance.readings` and `markdown`; in the earlier smoke run the scan descriptions were `model_abstained`. R-2 and AC-14 stub part: `read_visual(…, language=None)` forwards the code as `read(…, language=code)` only when the session's reader takes a `language` parameter or `**kwargs` (checked once with `inspect.signature`), otherwise the call is exactly as before; `PAGE_MODEL_STARTED` carries `language=<code|none>` (always emitted, so required in the sample). The converter gives the transcription the setting `MEMORY_OS_VISUAL_LANGUAGE` (two or three lowercase letters, else ignored) and the description `language_hint(accepted transcription)` or the setting. Stub tests record `(none, ru)`, `(kk, ru)` and `(ru, ru)` for the three cases, and an old-signature reader is called without the keyword. `language_hint` is imported from `memory_os/language.py` inside `try/except ImportError` (returns nothing while the module does not exist); the stub test patches it with the drafted rule. Full suite: 380 passed. What remains when the shared task lands: (1) `model_roles.py` gets `language=` on the reader and `language.py` exists, then the `ImportError` fallback in `converters/image.py` can go and the real `language_hint` is used; the test's patched stand-in should then be replaced by the real function and its final rule (`kk` and `en` handling); (2) AC-14's model part (wordless drawing a–h, S, K, V read with `language="ru"`, two real runs, byte-identical requests with no code) is built only against the real reader, so it is not run yet and no such fixture exists; (3) the sample line for `PAGE_MODEL_STARTED` changes to `language?=` only if that task makes the field optional. Deviation: none new. Written to these records: only this log.
- 2026-11-23 · Verifier (Opus). Amendment checked on the accepted stage-A code plus the amendment (evidence under "Amendment after real files").
  - **Accepted:** AC-6 again (word-for-word repetition now gives two accepted readings), and AC-13 (two real diagram runs keep their description with all 6 long labels in arrow order; the threshold cases accept (a) and refuse (b) and (c); the scan descriptions abstain). Both are ticked.
  - **AC-14:** the stub part passed (codes none/`ru`, `kk`/`ru`, `ru`/`ru` with a drafted-rule stand-in for the missing `language.py`; no code gives byte-identical requests against the accepted stage-A code; the old-signature reader is called without the keyword). AC-14 is not ticked; its real-model part waits for the shared language task.
  - **Rechecked:** shared files unchanged against the code before this change; pytest 380 passed; the AC-1 notes are unchanged.
  - **Requests:** 12 real requests to `gpt-6.1-terra`, none `model_unreachable`.
  - **Findings:** two new, not blocking (4: the trace's `language=` records the computed code while the reader cannot take it; 5: `diagram_ru.png` depends on the machine's Cyrillic font).
  - **Written:** the recorded scenario's new section, and here the ticks, the Evidence block and this entry. No code was changed.
- 2026-11-23 · Orchestrator. Fixed the Verifier's non-blocking finding at its cause: `PAGE_MODEL_STARTED language=` now names the code actually sent, so it is `none` while the page reader cannot take one (test extended; 380 passed). Re-run on the owner-supplied diagram after R-1: both readings accepted, every label present in the transcription, and the description states the connections between the blocks with their arrow labels, consistent with the picture. The updated shared picture input is copied unchanged into the DOCX and PPTX converters, whose trace samples gained the `language` key (DOCX 374 passed, PPTX 341). R-2 waits for T-022 (shared `language_hint`, SPEC-013 AC-8); a re-run of the owner-supplied DOCX still gives readings in a language other than the document's, as expected until then. The changes since stage A of the three formats wait for the owner's word.
- 2026-11-23 · Orchestrator. SPEC-014 amended for picture kinds on the owner's decision Q-024 (DEC-018): a caller-selected `describe` request returns a structure by kind, which code checks against the transcription and renders as a Mermaid flowchart, a callout table, a chart table or prose, with the legend shown once. Written by the Architect (Opus), read by a Verifier (Opus), corrected by 19 findings, 10 blocking; `ready`. AC-5, AC-6 and AC-13 reopened; AC-15…AC-20 added. The describe prompt and schema belong to the shared picture reading; their home and timing are sent to the contract's Orchestrator (T-015) for a ruling.
- 2026-11-23 · Implementer (Sonnet). Picture kinds (Q-024, DEC-018) built on top of the R-1/R-2 work, with stub answers only; no shared file touched (`model_roles.py`, `pdf_text.py`, `notes.py` and the rest unchanged). New: `visual_structure.py` (closed-schema shape check, match form with the two hyphen forms and position maps, occurrence rule with boundaries and the chart unit, `check_structure` with the fixed precedence `model_answer_invalid` > `structure_invalid` > drops > `structure_too_small` > `model_abstained`, drop counts, `merge_legend` for the single legend block and bare-number lines), `visual_render.py` (`render_block`, `render_flowchart` for the `flowchart TD` subset with ids `n1…`, groups as `subgraph gK`, one-pass escape table, callout and chart tables, and `validate_flowchart`, a structural validator of the emitted subset). `visual_input.py`: `read_visual(…, mode="describe", transcription=, use_transcription=True)`, `VisualReading` gains `structure`, `kind`, `fallback`, `drops`, `checked`; the reuse key is (raw SHA-256, unit, mode, language, SHA-256 of the trimmed LF transcription or ""). `converters/image.py`: per unit `unit_view` re-runs check, render and merge (used by both conversion and `reverify`, strictly), the transcription claims and credits are re-grounded after a merge (`merge_dropped_*`), `provenance.readings[N]` has exactly `transcription`, `description`, `reason`, `structure`, `visual_evidence` stores the post-merge set, `pictures` gains `structured`, `fallbacks` and each `readings` entry `kind` and `fallback`; events `PICTURE_STRUCTURE_FALLBACK` and `PICTURE_STRUCTURE_VALIDATED` (emitted by the converter after the merge, because the merge counts exist only there) and `kind` on `PAGE_MODEL_ACCEPTED`; all in the trace sample, and a last test checks that every sample block was emitted. Contract-owner interface as relayed (reader `read(ordinal, png, mode, *, language=None, use_transcription=True)` remembering its own scan text): the capability is the reader having a `use_transcription` parameter (`inspect.signature`, like the language forwarding); only then the converter's second request is `describe`, sent as `read(ordinal, png, "describe", language=, use_transcription=)`; otherwise today's `mixed` is used unchanged and a direct `describe` call refuses `model_describe_unavailable`. `scan` and `mixed` calls are still made with the boolean as today. Tests (stubs with a reader that remembers scan text per ordinal): `tests/test_visual_structure.py`, 45 cases: AC-18 in full (all stub cases listed there: absent labels, one-entry callouts, chart without values, empty-prose abstention, 64 nodes and 63 edges with every escape through the validator, duplicate ids, out-of-schema answer, `kind: text` with and without a transcription, `merge_dropped_claims=1`, reuse in one session, the match-form cases, legend layouts merged, the kept cases, the two-block legend, number lines), and the stub-checkable parts of AC-15 (Mermaid of the drawn edges with escapes, same bytes on re-rendering, `reverify` verified, and a provenance whose labels do not occur fails), AC-16 (each legend name once, bare-number lines gone, `legend_rows_unmerged` 0), AC-17 (table, units in headers, `dropped_values`) and the code side of AC-20 (describe body versus mixed body size is for the Verifier on real runs). Full suite: 425 passed. Not done: no real model run (the describe prompt and schema wait for the contract owner); AC-15 to AC-17 real parts and AC-19 need that; the optional cross-check of the emitted Mermaid with an installed Mermaid 11.4.1 was not run (only my structural validator). Deviations and readings: (1) `validate_structure_shape` is mine in `visual_structure.py` (the shared reader is meant to do the same check; kept as a guard and for `reverify`). (2) `dropped_labels` counts each blanked edge label and each distinct removed group label; `dropped_values` counts each non-empty value dropped, including the values of a dropped category row. (3) A chart unit written only inside values (`12т`) does not occur by the boundary rule and is left out of the headers, as the literal rule says. (4) Removing a legend block that fills whole lines leaves one blank line (the literal blank-run rule), not none. (5) Step 5 of the legend rule is taken literally, as the spec's open question says: a filler-only line is removed anywhere once a block was merged; lines with only whitespace are kept for the blank-run rule. (6) `PICTURE_STRUCTURE_VALIDATED` comes from the converter, not from `read_visual`. (7) `PAGE_EVIDENCE_VALIDATED` is not emitted for `describe` readings (they carry no claims). (8) The scan side of `provenance.visual_evidence` no longer stores entries with empty lists. Written to these records: only this log.
- 2026-11-23 · Implementer (Sonnet). The Architect's clarifications built (only `visual_structure.py` and tests changed). (a) `merge_legend`: bare-number lines are still removed anywhere (they alone count in `number_lines_merged`); a filler-only line is removed only when it is the line where the block stood (when its leftover is filler), or part of the contiguous run of filler-only lines directly above it (allowed when the text before the block on that line holds no token) or below it (when the text after the block holds none). A `---` rule, a lone `*` or a `- ` line elsewhere stays. (b) Chart unit: `occurs(..., waive_left=True)` is used for the unit only, so `12т` and `7т` keep the unit in the headers and their values. New tests: a `---` rule elsewhere kept, filler runs around the block removed, and the `12т` chart (no `выпуск, т` line needed). Full suite: 427 passed. No other change; my readings (2), (4), (6), (7), (8) and the `transcription=` argument stand as confirmed. Written to these records: only this log.
- 2026-11-23 · Verifier (Opus). Picture kinds (Q-024, DEC-018) checked with stubs only, on the accepted stage-A code plus the new work; evidence under "Amendment for picture kinds (Q-024), stub evidence".
  - **Checks:** my own harness drives the real converter with a stand-in reader of the relayed signature: 59 checks, every AC-18 stub case holds, and the stub parts of AC-15, AC-16 and AC-17 hold.
  - **Mermaid 11.4.1:** the Architect's scratch install parses the emitted 64-node block, the Cyrillic grouped diagram and the keyword and pipe labels, and rejects the negative controls.
  - **Without the capability:** behaviour is unchanged, with the second request `mixed` and 10 request bodies byte-identical to those of the accepted stage-A code. No shared file changed, and pytest gave 427 passed. One fallback run was reconstructed from the trace alone.
  - **Nothing ticked.** AC-18 needs its real-model scene through `describe` (T-024). Defect D1 also stands: on a multi-picture source, `PICTURE_STRUCTURE_FALLBACK` is not directly before its `PICTURE_STRUCTURE_VALIDATED`, as SPEC-014 states. The Implementer should fix it.
  - **Findings, not blocking:** 6, the blank line after a merged legend differs by layout; 7, `--describe-mode mixed` is missing from the scenario; 8, the hyphen join requires a letter before the hyphen.
  - **Requests:** 0 real. No code was changed.
  - **Written:** the scenario record's new section, and here the Evidence block and this entry.
- 2026-11-23 · Implementer (Sonnet). Stub-acceptance findings fixed. D1: `read_visual` no longer emits `PICTURE_STRUCTURE_FALLBACK`; the converter emits it per picture directly before that picture's `PICTURE_STRUCTURE_VALIDATED`, so a 2-page source gives FALLBACK 1, VALIDATED 1, FALLBACK 2, VALIDATED 2 (multi-unit test added). Finding 7: `scenarios/read_host_image.py --describe-mode mixed` (test-only) is plumbed through `read_host_image(..., describe_mode=)` and `convert_picture(..., describe_mode=)`; it keeps today's `mixed` second request even when the reader can describe (test added). Finding 6: lines removed as filler (the joined line and the filler runs around the block) now become blank lines before the blank-run rule, so a whole-line legend leaves exactly one blank line between the text before and after it in every layout (`1 — Вал`, `- 1. Вал`, Markdown table with delimiter row, `1) Вал`, items separated by a blank line), and none at the start or end; a test runs the five layouts in the three positions. Finding 8 left as built. Full suite: 434 passed. Written to these records: only this log.
- 2026-11-23 · Verifier (Opus). Re-checked picture kinds after the fixes, with stubs only; evidence under "Picture kinds, re-check after the fixes".
  - **Harness:** 64 of 64 checks pass. D1 is fixed (structure events ordered FALLBACK 1, VALIDATED 1, FALLBACK 2, VALIDATED 2). Five whole-line legend layouts give exactly one blank line. `12-\n5` is not joined. `--describe-mode mixed` keeps the second request `mixed` on a capable reader.
  - **Mermaid 11.4.1** parses the re-emitted blocks.
  - **Without the capability:** 20 request bodies are byte-identical to those of the accepted stage-A code. No shared file changed, and pytest gave 434 passed.
  - **AC-18 not ticked:** by SPEC-014's acceptance line, its real-model scene item is part of AC-18 and runs once `describe` lands (T-024); I do not judge it can be left out.
  - **Requests:** 0 real. No code was changed.
  - **Written:** the scenario record, and here the Evidence block and this entry.
- 2026-11-23 · Orchestrator. On the owner's word in conversation (translated: "Yes, commit"), the accepted fixes since stage A are closed; their code is not part of this repository yet. The shared picture input is byte-identical in the three converters.
- 2026-11-23 · Orchestrator. SPEC-014 amended so that model text (transcriptions, summary, prose, table cells) goes through the shared backslash escaping `markdown_escape.py` (SPEC-016's rule plus four Obsidian rules), escaping last, published evidence quotes equal the escaped body slice; read by a Verifier (Opus), 5 findings, 1 blocking; `ready`; new AC-21. The shared module is built with the PPTX converter and copied identically into the other converters. Module instructions (`AGENTS.md`, evidence quotes) need one sentence that a quote of these formats is escaped text — to add at merge, when these formats reach the watched folder.
- 2026-11-23 · Implementer (Sonnet). "Model text is placed inert" built on top of the code accepted after the real-file run (`markdown_escape.py` and its test untouched). `visual_render.render_block(checked, *, escape=False)`: raw form is the stored `description`; `escape=True` is what the body shows: summary and prose through `escape_block`, every table cell (series names and units included) through `escape_inline` after whitespace flattening, code-written words and Mermaid left alone; Mermaid labels keep their table and now also encode `%` as `#37;` (validator accepts it). `converters/image.py`: `build_note` escapes the merged transcription and the mixed (test-only) description with `escape_block(..., with_map=True)` as the last step; the legend merge, checker and grounding stay on raw text; evidence offsets go through the map and the published `quote` is the escaped body slice (header claims and credits; `provenance.visual_evidence` and `readings` stay raw); `reverify` re-escapes through the same path and reproduces the body. Tests: `tests/test_image_inert.py` (AC-21 with stubs: every hostile line, 4-space and tab indentation, `C#`, `2^3`, `Ящик 7, вес 50%.` byte for byte; markdown-it `commonmark` + `table`: only the code-written headings, one 3-column table with the expected rows, exactly one `mermaid` fence for a diagram and no other forbidden token; no unescaped `%%`, `==`, `[[`, tag or block id in reading ranges outside fences; decoding per range kind with line-start indentation removed; published quotes equal body slices and decode to the grounded quotes; Mermaid labels decode through entities to the checked labels; a hostile chart header cell and prose fallback; `reverify` verified). Full suite: 554 passed. Reading: a `scene` or fallback block shows only its prose (the summary heads tables and flowcharts only, as built), so AC-21's "summary line" is tested on the callout table's summary. Not run: the real-model part, and a Mermaid 11.4.1 parse of the escaped fence. No defect found in `markdown_escape.py`. Written to these records: only this log.
- 2026-11-23 · Verifier (Opus). AC-21 accepted and ticked, on the code accepted after the real-file run plus the escaping work; evidence under "AC-21 · Model text is placed inert".
  - **Own harness:** 57 checks over three hostile runs: transcriptions, scene and fallback prose, summaries, callout names, chart headers and diagram labels, with indents, `C#`, `2^3`, `50%`, `%%`, `==`, `[[`, `#tag`, `^id`, comments, fences and `> [!note]`. markdown-it shows only the code-written structure. Every reading range decodes by kind, published quotes equal their body slices, and `--reverify` gives `verified`.
  - **Mermaid 11.4.1** parses the escaped fence. The CLI scenario with a hostile loopback stub is clean.
  - **Unchanged:** requests are byte-identical to those of the accepted stage-A code (20 bodies), shared files are unchanged, and pytest gave 554 passed.
  - **Summary reading:** the Implementer's reading (the summary heads only tables and flowcharts) matches the rendering rules.
  - **Findings:** two new, not blocking (9: AC-21's scene-summary wording; 10: the validator tolerates a raw `%`).
  - **Requests:** 0 real. No code was changed.
- 2026-11-23 · Orchestrator. On the owner's word in conversation ("Yes, commit and build"), the accepted fixes are closed; their code is not part of this repository yet.
- 2026-11-24 · Orchestrator. Review before integration (Opus, Sonnet) found blocking defects in the shared picture layer and the image route (a carriage return in a model answer lost the note and passed the escaping; quadratic legend merge; the picture input on the old reader interface; incomplete vocabulary). SPEC-014 amended (criteria AC-22 to AC-29), read by a Verifier and ready; the fixes are built (full suite green; SPEC-013 AC-9 rerun on the real page model: pass). Remaining: acceptance of the amended criteria by a Verifier, both reviews again, then the direct connection to the watched folder (owner, Q-035). Where work stopped: the fixed code waits for that acceptance; it is not yet in this repository.
- 2026-11-24 · Orchestrator. End of session: the direct connection to the watched folder is built and accepted; pictures in documents are read in the document's language (accepted); the PPTX and XLSX/CSV review fixes and the older-encodings reader are built and wait for acceptance. Not yet integrated here; it lands after the upload hand-off, rebased, with both reviews. Next step: those acceptances, then the rebase.
- 2026-11-24 · Orchestrator. Verifier (Sonnet) accepted the amended SPEC-014 on the combined code: AC-1, AC-4, AC-6, AC-7, AC-12 and AC-22 to AC-29 met (AC-29 on macOS, watchdog guard); SPEC-013 AC-9 rerun on the real page model: pass, 28 of 28. Pending: AC-21's Mermaid 11.4.1 render and the DOCX-reader half of AC-14.
- 2026-11-25 · The owner asked for Brief and Contents from standalone picture OCR on upload. The service re-derives the base conversion and gives the shared text guide only the transcription ranges. A separate Chrome verification with the configured production model on invented PNGs compared status and note hashes across the page, the host and SQLite. The text image reached Ready with Brief and Contents; the picture without readable text had a visual note and made no text-model request. Regressions cover re-verification failure, multi-line picture evidence and a withheld ordinal in a two-page TIFF.
- 2026-11-26 · Orchestrator. The standalone image and scan route is published in `main`. An invented
  PNG with verified OCR reached Ready with Brief and Contents in the full Chrome run. The final
  duplicate-image check also verified that both names could open the same base note when visual
  description timed out. [Publication and checks](../../docs/archive/STATE.md#published-in-main).

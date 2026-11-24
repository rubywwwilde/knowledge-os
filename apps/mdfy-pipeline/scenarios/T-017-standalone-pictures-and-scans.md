# Standalone pictures and scans, stage A

The [task](../tasks/active/T-017-convert-standalone-images-and-scans.md) implements stage A of [SPEC-014](../docs/specs/SPEC-014-standalone-pictures-and-scans.md): a picture or a multi-page scan read in place through `scenarios/read_host_image.py`, decoded in a child process, read by the page model, re-derived with `--reverify`. Stage B (the watched folder, AC-10 and AC-11) is not covered here. Every input is invented by `scenarios/image_fixtures.py`. Keep the scratch directory outside version control.

Checked on 2026-11-23 by a Verifier (Opus) against the format's working copy: base `e210959` plus uncommitted stage-A files, Pillow 13.0.0, pillow-heif 1.8.1, Python 3.14.

## Replay

From the module directory of the format's working copy, using its locked environment:

```sh
SCRATCH="$(mktemp -d)"
.venv/bin/python -B scenarios/image_fixtures.py "$SCRATCH/fx"
.venv/bin/python -B scenarios/image_fixtures.py "$SCRATCH/fxl" --large        # AC-12 inputs, about 1 GB of memory
read() { .venv/bin/python -B scenarios/read_host_image.py "$1" "$(shasum -a 256 "$1" | cut -d' ' -f1)" "${@:2}"; }

# AC-1, AC-2: no page role
read "$SCRATCH/fx/rotated.jpg" --observe "$SCRATCH/obs.json" > result.json 2> trace.log
# AC-5: the real page model
export MEMORY_OS_PAGE_MODEL=gpt-6.1-terra MEMORY_OS_PAGE_ENDPOINT=https://api.openai.com/v1   # OPENAI_API_KEY from the launcher
read "$SCRATCH/fx/scan.tif" --observe "$SCRATCH/obs.json" > scan.json 2> scan.log
# AC-7: restricted mode, picture 1 only
MEMORY_OS_RESTRICT_MODEL_ACCESS=1 MEMORY_OS_ALLOWED_SHA256="$(shasum -a 256 "$SCRATCH/fx/scan.tif" | cut -d' ' -f1)" \
  MEMORY_OS_ALLOWED_PAGES=1 MEMORY_OS_ALLOWED_MODEL=gpt-6.1-terra read "$SCRATCH/fx/scan.tif" --observe "$SCRATCH/obs.json"
# AC-8: re-derive a saved result
read "$SCRATCH/fx/scan.tif" --reverify scan.json --observe "$SCRATCH/obs.json"
```

The loopback runs (AC-3, AC-4, AC-6, AC-12) set `MEMORY_OS_PAGE_MODEL=stub-page` and `MEMORY_OS_PAGE_ENDPOINT=http://127.0.0.1:PORT/v1` for a small Chat Completions server that appends one line per request to a count file. It answers in one of three ways: a valid reading (`{"text": "Stub transcription number N.", ...}`), a non-JSON content string, or the same 76-character paragraph for both the transcription and the description. One run used a port with no listener. A fourth instance also counted the occurrences of the planted metadata strings in each raw request and in each decoded image.

The digest mismatch case passes another fixture's SHA-256. The AC-9 baseline is `git archive e210959` of the module into scratch, run with `PYTHONPATH` pointing at its `src`.

## What was observed

**AC-1 — local layer.** 20 runs with no page role (the 17 fixtures the criterion lists, plus the planted PNG, TIFF and GIF of AC-2) all exited 0 in 0.38–0.64 s. Each note was compared byte for byte with a note built from the specification's header layout (`yaml.safe_dump`, block style) and the expected unit lines: 20 of 20 were equal. The rotated JPEG reports 3024 × 4032; the JPEG and the HEIC carry `captured_at: '2026-05-14T10:22:31+05:00'`; the MPO reads as `image/jpeg`, `JPEG`, `frames_ignored: 1`; the three-page TIFF has 3 pictures and the two-image HEIC 2; the PNG, WebP, AVIF and GIF animations have `frames_ignored: 4`. Every `readings` entry and body line name `model_not_configured`, and `requests` is 0. The trace is `ROUTE_SELECTED kind=image`, `PICTURE_INSPECTED`, one `PICTURE_FINISHED outcome=unread transcription=model_not_configured` per unit, `NOTE_RENDERED`, `SOURCE_CONFIRMED`, `FINISHED outcome=success`, with no `PICTURE_NORMALIZED` and no `PAGE_MODEL_*`. The fixtures were probed separately with Pillow: format, frame count, size, mode, TIFF compression (Group 4, LZW) and EXIF orientation 6 are as the criterion names them.

**AC-2 — metadata.** The planted strings are present in the fixtures (checked with `strings`). Six planted fixtures were also sent to the scanning stub: 12 requests, 0 planted strings in the raw requests, 0 in the decoded images, and 0 EXIF dates in the images. A sweep of all 427 outputs found no planted string and no GPS value in any Markdown, JSON result, trace or observation, and no capture date in any trace or observation. The date appears only in the `captured_at` headers of the JPEG and HEIC results. 31 normalized units from the fixtures were decoded in two separate processes; every PNG holds only the chunk types `IHDR`, `IDAT` and `IEND`. The JPEG and the HEIC report `exif_tags_dropped=9`. A separate enumeration of the JPEG's EXIF found 12 planted tags (IFD0 4, Exif 4, GPS 4), of which 3 are read. The TIFF reports 3: Artist, ImageDescription and HostComputer.

**AC-3 — hostile sources.** 17 runs with the counting stub configured all exited 1 in 0.15–0.30 s. The reasons were as follows:
- `picture_limit` for the 20,000 × 20,000 PNG (`limit_kind=pixels`, `DecompressionBombError`), the 10,000 × 10,000 PNG (`limit_kind=pixels`, `decoder_warnings=1`), the 30,001 × 1 PNG (`limit_kind=edge`), the 2,001-page TIFF (`limit_kind=units`) and the TIFF whose second page declares 60,000 × 60,000 (`limit_kind=edge`);
- `picture_malformed` for the oversized `zTXt` chunk (`ValueError`);
- `picture_unsupported` for random, ZIP, MP4, EPS, SVG and the truncated HEIC (`UnidentifiedImageError`), and for the float and LAB TIFFs (`UnsupportedMode`);
- `empty_source`, `source_limit` and `source_changed` for the empty file, the 51 MiB file and the wrong digest.

The stub counted 0 requests, and no run emitted `PICTURE_NORMALIZED`. Every stderr line matched the trace format, and stdout held one JSON line. Each failure has one `PICTURE_REFUSED stage=inspect` (for the decoder refusals), one `FAILED` with stage, reason and error class, and `FINISHED outcome=failed`.

**AC-4 — normalization.** `normalize_picture` was run on 31 units in two processes, with identical SHA-256 for every output. Every output is within 4 MiB, 2,048 px on an edge and 4,000,000 px. The 4,032 × 3,024 noise JPEG took 3 size steps and became 1,257 × 943 in 2,959,437 bytes. The 29,999 × 1 PNG became 2,048 × 1, and the 16-bit values 0, 32,768 and 65,535 became 0, 128 and 255. The transparent pixels of the `P` GIF with a transparent colour and of the RGBA PNG became white. `read_visual` refused a constructed 2,049 px PNG, a JPEG labelled `image/jpeg` and a JPEG labelled `image/png` with `visual_image_limit`, with 0 requests. Through the scenario with the counting stub, the truncated JPEG and the corrupt LZW TIFF exited 0 as local notes: `*Picture 1 not read: picture_malformed.*`, 0 requests, stderr trace lines only. libtiff's own output was captured as `decoder_stderr_bytes=43`. Without a role, the same two files give `model_not_configured`, and nothing is decoded.

**AC-5 — the real page model.** Two runs of the four fixtures went to `gpt-6.1-terra` at the OpenAI endpoint, and a third run of the scan followed (see the finding). Results across the runs:
- The page-2 transcription was `Reference code 7341-KESTREL`.
- The scene's transcription was refused with `model_abstained`; its description names a house with a red roof and a tree.
- The graphic's description names three red circles above a blue band.
- The diagram's transcription is the arrow from `Intake` to `Archive`, and its claims include subject `Intake`, object `Archive`.

Each picture cost at most 2 requests, and `pictures.requests` equalled the observed dispatches (4, 2, 2, 2). Every observation went to `api.openai.com` with the named model and carried one `image/png` part within limits and one text part whose digest is a prompt. Every evidence range lies inside an accepted reading, and its bytes equal its quote. 26 requests went to the provider in all (AC-5 and AC-7).

**AC-6 — failures and budgets.** All four runs exited 0 with a local note:
- **Closed port:** both readings `model_unreachable`; the body line names it; `requests` 2, equal to 2 observed dispatches with errors.
- **Non-JSON answer:** both readings `model_answer_invalid`, 2 requests.
- **Repeated paragraph:** transcription `accepted`, description `native_text_repeated`; the body holds only the transcription.
- **17-page TIFF:** 16 dispatches and `requests` 16; pages 1–16 transcription `accepted`; page 17's transcription and all 17 descriptions `model_budget` (18 `PAGE_MODEL_REFUSED reason=model_budget`); 16 `PICTURE_NORMALIZED`.

**AC-7 — restricted mode.** With the scan's digest and pages `1`: 2 dispatches, both carrying picture 1 (1,200 × 800, 18,939 bytes). Picture 2's two readings were refused with `visual_unit_not_authorized`; only picture 1 was normalized. With another file's digest, all 4 readings were refused with `source_not_authorized`, with no `PICTURE_NORMALIZED` and 0 dispatches.

**AC-8 — re-derivation.** `--reverify` was run on 9 saved results: the scan, scene, graphic and diagram from AC-5; the JPEG, HEIC, three-page TIFF and GIF from AC-1; and the 17-page TIFF. Each gave `verified`, with the body and spans equal to the saved ones and no eligible span. The reading ranges equalled the byte ranges of the readings, computed independently (0 to 16 of them). There were 0 dispatches and no `PICTURE_NORMALIZED`. Ten changed copies all gave `image_reading_invalid` with exit 1: one provenance reading character changed, or one body character, in three AC-5 results; and the capture date or a body character, in the JPEG and the HEIC.

**AC-9 — shared files.** `git diff --stat e210959` lists only `pyproject.toml` (Pillow and pillow-heif pinned) and `uv.lock`; everything else is new. `uv run --locked pytest`: 373 passed. The `e210959` sources run 274 tests, all passing. A fictional text PDF and a fictional mixed PDF give the same Markdown SHA-256 from `scenarios/read_host_pdf.py` at `e210959` and in the working copy (`b69e4ff6…` and `79f7faa1…`).

**AC-12 — largest inputs.** With the counting stub configured:
- **10,000 × 7,999 RGBA PNG:** one normalization of 831 ms to 2,048 × 1,638; the child peak was 763 MB, read through `normalize_picture(..., _report_rss=True)` in two runs.
- **2,000-page TIFF of distinct pages:** inspected in 183 ms (`units=2000`); 16 `PICTURE_NORMALIZED`, 16 dispatches.
- **2,000-page TIFF of identical pages:** inspected in 186 ms; 16 `PICTURE_NORMALIZED`, 16 dispatches, `reused=1` never emitted.

**Logs.** All 13,186 trace lines of these runs carry exactly the keys of `tests/fixtures/trace_samples/image.txt`, and all 19 sample blocks occur. From the trace alone:
- **The diagram run:** validation, open, read, identity, route `kind=image`, inspection, one normalization, a `scan` and a `mixed` reading each accepted and validated, `PICTURE_FINISHED outcome=read`, rendering, confirmation and `FINISHED outcome=success`. This matches its JSON result.
- **The 20,000 px PNG:** the last good boundary is `ROUTE_SELECTED`. It is followed by `PICTURE_REFUSED stage=inspect reason=picture_limit limit_kind=pixels`, `FAILED stage=inspect` and `FINISHED outcome=failed`.
- **The wrong digest:** the last good boundary is `SOURCE_READ`, followed by `FAILED stage=identity reason=source_changed`.

The service process never imported Pillow or pillow-heif.

## Findings

1. One AC-5 reading out of 26 real dispatches failed with `model_unreachable`: run 1, the scan's picture 1 description. It was handled as AC-6 requires: a named reason and `outcome=partial`. The Implementer saw one such failure in their smoke runs as well. The cause lies in the shared transport (`model_transport.py`), which stage A does not change. Its cause was not investigated. An untested hypothesis is the transport child's 0.5 s `SIGALRM` owner check interrupting a blocking call. A third run of the scan was clean.
2. `TIFF_STRUCTURE` in `visual_child.py` lists `305_000`, apparently meant as 305 (Software). The entry is dead, and Software is counted as dropped, which is what the specification asks.
3. `test_the_only_child_is_the_decoder_even_for_eps` watches `subprocess.Popen` in the service process only. A program started by the decoder child would not be seen. AC-3's substance holds by construction: EPS is not among the decoders opened, the file is refused as `UnidentifiedImageError`, and the child has an empty environment. The test as written cannot fail for the case it names, though.
4. Deviation 9 of the Implementer is settled by reading Pillow 13.0.0: `GifImageFile.n_frames` seeks with `update_image=False` and loads no frame.

## Verdict

AC-1, AC-2, AC-3, AC-4, AC-5, AC-6, AC-7, AC-8, AC-9 and AC-12 are accepted. AC-10 and AC-11 belong to stage B and were not run.

## Amendment after real files (R-1, R-2), 2026-11-23

This section checks SPEC-014's amendment: a picture's own transcription is no longer native text, and the picture reading gets a language code. The code under test is commit `7468e52` plus the uncommitted amendment. A Verifier (Opus) ran these checks. The fixtures were regenerated into a new scratch directory.

### Replay

```sh
.venv/bin/python -B scenarios/image_fixtures.py "$SCRATCH/fx2"            # now also diagram_ru.png
# AC-13: the real page model, twice each
read "$SCRATCH/fx2/diagram_ru.png" --observe "$SCRATCH/obs.json"
read "$SCRATCH/fx2/scan.tif" --observe "$SCRATCH/obs.json"
# AC-6: the loopback stubs as before; the repetition stub answers the same paragraph for both readings
# AC-14, no code: capture request bodies at the stub for scan, scene, graphic and diagram,
# once with `git archive 7468e52` run through PYTHONPATH, once with the working copy,
# and once with MEMORY_OS_VISUAL_LANGUAGE=ru; then compare the bodies byte for byte
```

The three AC-14 code cases were run through `read_host_image(path, sha256, roles=RECORDER)`. `RECORDER` is a stand-in page role whose reader records its `language` keyword. `converters.image.language_hint` was replaced by a stand-in implementing the drafted rule:
- fewer than 40 letters give no hint;
- 80% or more Cyrillic letters give `kk` when the Kazakh-only letters make at least 2% of them, and `ru` otherwise.

The stand-in was needed because the shared `memory_os/language.py` does not exist yet. The threshold cases call `read_visual` directly, with a stub reader and a 120-character native paragraph `P` placed between two short paragraphs.

### Observed

- **Shared files:** only `pyproject.toml` and `uv.lock` differ from `e210959` among the files tracked there. `pdf_text.py` and the other shared files have no diff.
- **Regressions:** `uv run --locked pytest` gave 380 passed.
- **AC-1:** 20 runs pass the byte-for-byte check again. The 19 notes from byte-identical fixtures are identical to those of the first acceptance; only the AVIF encoder writes different bytes on each generation.
- **AC-6:**
  - The word-for-word repetition stub (a 76-character paragraph for both readings) now gives transcription and description both `accepted`. The body holds the paragraph, `### Visual content (picture 1)` and the paragraph again, and `--reverify` gives `verified`.
  - Closed port: `model_unreachable` for both readings, 2 dispatches.
  - Invalid JSON: `model_answer_invalid` for both.
  - 17-page TIFF: 16 dispatches and 18 `model_budget` refusals, as before.
- **AC-13, diagram:** two real runs on `gpt-6.1-terra`, with 2 requests each.
  - Both readings were `accepted`, and the body holds the visual block.
  - The descriptions (476 and 571 characters) name 6 of 6 long labels in arrow order.
  - Each run has 22 claims grounded in the readings, linking consecutive boxes.
  - Evidence ranges all lie inside accepted readings.
- **AC-13, thresholds:** (a) 300 characters quoting `P` once was accepted; (b) `P` plus 40 characters and (c) `P` three times were refused with `native_text_repeated`.
- **AC-13, text scan:** two real runs; all 4 descriptions were `model_abstained`.
- **AC-14, stub part:**
  - The codes per request were none/`ru`, `kk`/`ru` and `ru`/`ru` for the three cases, and an invalid setting is ignored. Without the stand-in, the description gets no code, as the specification says until the shared task lands.
  - With no code, the 10 request bodies are byte-identical to `7468e52`'s.
  - With the setting `ru`, the old-signature reader is called without the keyword: the runs succeed, the bodies stay identical, and the trace says `language=ru`.
- **Logs:** 626 trace lines carry exactly the sample's keys.
- **Requests:** 12 real requests, none `model_unreachable`.

### Findings

4. While the reader cannot take `language`, `PAGE_MODEL_STARTED language=ru` records the code that was computed, not one that was sent.
5. `diagram_ru.png` is drawn with the first Cyrillic system font found, so its bytes depend on the machine.

### Verdict

AC-6 is accepted again, and AC-13 is accepted. AC-14's stub part passed. AC-14 stays open until its real-model part can run against the shared language task.

## Amendment for picture kinds (Q-024), stub evidence, 2026-11-23

This checks the code side of SPEC-014's section "Amended for picture kinds": the checker, the renderer, the match form and the legend merge. The shared `describe` request is not in `model_roles.py` yet, so every check here uses a stand-in page reader, and 0 real requests were made. A Verifier (Opus) ran it on `7468e52` plus the uncommitted work.

### Replay

The harness lives in scratch, outside the repository. It calls `memory_os.image_reader.read_host_image(path, sha256, roles=STUB)` and `reverify_image` on a fixture picture, attaching a logging handler to `memory_os` to capture the trace. `STUB.page_reader(digest)` returns `read(ordinal, png, mode, *, language=None, use_transcription=True)`:
- for `scan` (`mode is False`), it answers a planted transcription and remembers it for the ordinal;
- for `describe`, it records whether its remembered text would be attached, and answers a planted structure.

The pure functions are called directly: `visual_structure.occurs`, `transcription_forms`, `merge_legend` and `check_structure`, and `visual_render.render_block` and `validate_flowchart`.

Emitted Mermaid blocks are parsed with Mermaid 11.4.1 (jsdom, `mermaid.parse`, `securityLevel: "strict"`), installed outside the repository. For the unchanged-behaviour check, the loopback stub of the earlier sections captures the request bodies for scan, scene, graphic and diagram. These are compared with the capture taken at `7468e52`.

### Observed

- **AC-18 stub cases:** all hold.
  - **Fallbacks:** labels absent (2 nodes and 2 edges dropped, as planted), a one-entry callout list and a chart without values give `structure_too_small`; a failed diagram with empty prose gives `model_abstained`; duplicate ids give `structure_invalid`.
  - **Refusals:** an out-of-schema answer and a control character give `model_answer_invalid`.
  - **`kind: text`:** accepted with no block when a transcription exists, `structure_too_small` without one.
  - **Merge and reuse:** `merge_dropped_claims=1`, and reuse in one session gives `reused=1` with the same block.
  - **64 nodes and 63 edges** with every escape: the validator passes and Mermaid parses them.
  - **Match form:** every case behaves as stated. `и` inside `й` and `5²` do not occur, nor `1,5` against `1.5`.
  - **Chart unit:** for `12т` and `7т`, the unit is in the headers and both values are kept.
  - **Legend:** the five merged layouts are merged; the five kept cases stay verbatim. Of a broken legend, only the 4-row block is merged (`legend_rows_unmerged=2`), and a number line of table numbers is removed.
- **AC-15, stub:** 8 Cyrillic labels in 2 groups and 9 edges (two-way, labelled, self-loop). All edges are kept with their direction. Mermaid parses it with 8 vertices, 9 edges and 2 subgraphs. Re-rendering gives the same bytes, `--reverify` gives `verified`, and a provenance label that does not occur fails with `image_reading_invalid`.
- **AC-16, stub:** 14 legend items, 13 and 14 `no`. Each name occurs once outside the summary, and no number-only line remains.
- **AC-17, stub:** the headers carry `(т)`, 9 values are kept, and an unprinted value is dropped.
- **Mermaid negative controls:** `[""]`, `|""|` and an unescaped quote each fail to parse.
- **Without the capability:**
  - The second request stays `mixed`.
  - The 10 request bodies are byte-identical to `7468e52`'s, with or without `MEMORY_OS_VISUAL_LANGUAGE=ru`.
  - The notes are identical to the R-1/R-2 run.
  - The trace now says `language=none` when the code cannot be sent.
- **Shared files and regressions:** only `pyproject.toml` and `uv.lock` differ from `e210959`. pytest gave 427 passed.
- **Logs:** 512 lines match the sample's keys. One fallback run was reconstructed from the trace alone: route, scan accepted, describe accepted with `kind=diagram`, then FALLBACK `structure_too_small`, then VALIDATED with `dropped_nodes=2` and `dropped_edges=2`, then `PICTURE_FINISHED outcome=read` and success. It matches the result.

### Defect and findings

- **D1:** on a source with several pictures, `PICTURE_STRUCTURE_FALLBACK` is emitted during the description pass and `PICTURE_STRUCTURE_VALIDATED` later, so FALLBACK is not directly before its VALIDATED, as SPEC-014 states. On a 2-page TIFF the trace reads FALLBACK 1, the describe request of picture 2, FALLBACK 2, VALIDATED 1, VALIDATED 2.
- **Finding 6:** whole-line legends leave one blank line in the `1 — Вал` layout and none in the Markdown list and table layouts.
- **Finding 7:** `--describe-mode mixed` is not yet in `scenarios/read_host_image.py`.
- **Finding 8:** the hyphen join requires a letter before the hyphen as well as after it.

### Verdict

Nothing is ticked. AC-18's stub cases all hold, but its real-model scene waits for the shared `describe` request, and D1 needs a fix. The stub parts of AC-15, AC-16 and AC-17 hold. The real-model parts of AC-15 to AC-17, and AC-19 and AC-20, wait for the `describe` request.

## Picture kinds, re-check after the fixes, 2026-11-23

The same stub harness was extended and run on freshly generated fixtures. 0 real requests were made.

- **Results:** 64 of 64 checks pass.
  - On a 2-page TIFF, each `PICTURE_STRUCTURE_FALLBACK` is directly followed by its picture's `PICTURE_STRUCTURE_VALIDATED` (D1 fixed).
  - The five whole-line legend layouts leave exactly one blank line (finding 6).
  - `12-\n5` is neither `125` nor `12-5` (finding 8, now stated in SPEC-014).
  - `--describe-mode mixed` turns the second request of a describe-capable reader into `mixed`, with `kind: none` and no structure events (finding 7).
- **Mermaid 11.4.1** parses the re-emitted grouped Cyrillic diagram and the 64-node escape block.
- **Without the capability:** 20 request bodies are byte-identical to `7468e52`'s, and the notes are identical to the R-1/R-2 run.
- **Shared files:** only `pyproject.toml` and `uv.lock` differ from `e210959`.
- **Regressions:** pytest gave 434 passed.
- **Logs:** 548 trace lines match the sample's keys.

**Verdict:** AC-18's stub cases all hold. AC-18 waits for its real-model scene through `describe`, which SPEC-014 places in AC-18 itself, accepted "once the describe request has its home".

## AC-21 · Model text is placed inert, 2026-11-23

This checks that hostile model text is placed as inert text: the commit `89ff593` plus the uncommitted escaping work (`markdown_escape.py`). It used stub page roles only, with 0 real requests; AC-21 has no real-model part.

### Replay

- **Harness:** kept in scratch, outside the repository. It calls `read_host_image(path, sha256, roles=STUB)` and `reverify_image` on the 2-page TIFF. `STUB`'s reader answers hostile transcriptions (with claims quoting hostile fragments) and structures: scenes, callouts, a diagram, a chart and a prose fallback.
- **Parse:** the body is parsed with `MarkdownIt("commonmark").enable("table")`.
- **Raw check:** the reading ranges are scanned for unescaped `%%`, `==`, `[[`, tags and block ids, outside the Mermaid fence.
- **Decoding:** each range is decoded by removing a backslash before ASCII punctuation, and each Mermaid label through the entities.
- **Scenario:** the CLI was also run on the TIFF with a loopback stub answering the hostile lines for `scan` and `mixed`:
  ```sh
  read "$SCRATCH/fx/scan.tif" --observe "$SCRATCH/obs.json" > hostile.json
  read "$SCRATCH/fx/scan.tif" --reverify hostile.json
  ```

### Observed

- **Harness:** 57 of 57 checks pass.
  - The headings are the code-written ones only. There is one 3-column table per callout picture, one table for the chart, and one `mermaid` fence per diagram.
  - None of the forbidden token types appears. As a negative control, the raw text gives an `html_block`.
  - No unescaped marks are left in the reading ranges (the raw text has 9).
  - `C#`, `2^3`, `50%` and `x^2` stay as written, and `Ящик 7, вес 50%.` is placed byte for byte.
  - Transcription, prose, summary, table cells, chart headers and Mermaid labels each decode to their stored or checked values.
  - Published quotes equal their body slices and decode to the grounded quotes.
  - `--reverify` gives `verified`.
- **Mermaid 11.4.1** parses the escaped fence (5 vertices, 4 edges, 1 subgraph). A raw `%%{init…}%%` label fails to parse.
- **CLI with the hostile stub:** exit 0 after 4 requests, clean structure, ranges decode, 186 trace lines match the sample, and `--reverify` gives `verified`.
- **Other checks:**
  - The escape tests (SPEC-016's fixtures plus the Obsidian rules) and the inert tests pass: 120.
  - Without the capability, 20 request bodies are byte-identical to `7468e52`'s.
  - Only `pyproject.toml` and `uv.lock` differ from `e210959`.
  - pytest gave 554 passed.

### Findings

- **Finding 9:** a scene's summary is never rendered, and a summary is one line. AC-21's summary wording should say where it is checked.
- **Finding 10:** `validate_flowchart` accepts a raw `%`, which the renderer never emits.

### Verdict

AC-21 is accepted.

## Acceptance of the amended criteria and AC-22 to AC-29, 2026-11-24 (independent Verifier)

AC-1, AC-4, AC-6, AC-7, AC-12, AC-14, AC-21 as amended, and AC-22 to AC-29, on the combined code at commit `0d8a6e2`. `SCRATCH` is an empty scratch directory; `STUB` is a loopback Chat Completions server the Verifier wrote (answers per kind from a JSON file, one log line per request); the real page model is `gpt-6.1-terra` at the provider's `https` endpoint, with the key taken from the environment and never printed.

### Replay

```
uv run --locked python scenarios/image_fixtures.py "$SCRATCH/ifx" --large
# no page role:
read_host_image.py "$SCRATCH/ifx/NAME" SHA256
# stub page role (MEMORY_OS_PAGE_MODEL=stub-page, MEMORY_OS_PAGE_ENDPOINT=http://127.0.0.1:PORT/v1):
read_host_image.py "$SCRATCH/ifx/NAME" SHA256 --observe obs.json
read_host_image.py "$SCRATCH/ifx/NAME" SHA256 --reverify result.json
# restricted mode, real model:
MEMORY_OS_RESTRICT_MODEL_ACCESS=1 MEMORY_OS_ALLOWED_SHA256=<digest> MEMORY_OS_ALLOWED_PAGES=1 MEMORY_OS_ALLOWED_MODEL=<model> read_host_image.py "$SCRATCH/ifx/scan.tif" SHA256 --observe obs.json
# SPEC-013 AC-9 driver, real model:
uv run --locked python -B scenarios/check_describe_request.py "$SCRATCH/work" --font <TTF with Cyrillic> --reference-src <src/ of the T-022 revision>
uv run --locked pytest -q
```

### Observed

- **AC-1.** 17 fixtures with no page role, all exit 0. Units: 3 for the 3-page TIFF, 2 for the two-image HEIC, 1 elsewhere; `frames_ignored` 1 for the MPO and 4 for the three animations plus GIF; the rotated JPEG 3024 × 4032; `captured_at` `2026-05-14T10:22:31+05:00` on the JPEG and the HEIC. Every header (units, media type, format, `captured_at`, `frames_ignored`, digest) equals `expectations.json`. Every unit reads `model_not_configured`, `requests` 0, one `PICTURE_READINGS_REFUSED reason=model_not_configured readings=2N units=N first_picture=1`, no `PICTURE_NORMALIZED`, `PICTURE_FINISHED` or `PAGE_MODEL_*`.
- **AC-4.** 21 units normalized in two processes with identical hashes. All PNG, within 4 MiB, 2,048 px and 4,000,000 px; the 4,032 × 3,024 noise JPEG took 3 steps (1,257 × 943, 2,959,437 bytes); 29,999 × 1 became 2,048 × 1; 16-bit values became 0, 128, 255; transparent pixels of the GIF (569) and the RGBA PNG (5,723) became white. A constructed 2,049 px PNG, a JPEG and a JPEG labelled PNG gave `visual_image_limit` with no request. Truncated JPEG and corrupt LZW TIFF: exit 0, unit `picture_malformed`, 0 requests, stderr trace lines only; `decoder_stderr_bytes` 43 for the corrupt TIFF and 0 for the clean fixtures.
- **AC-6.** Closed port: both readings `model_unreachable`, `requests` 2 = 2 observed dispatches with errors, the body line names it. Invalid JSON: all four readings of the two pages `model_answer_invalid`. Repetition stub: both `accepted`, the paragraph occurs twice in the body. 17-page TIFF: 16 dispatches, `requests` 16, 16 `PICTURE_NORMALIZED`, pages 1 to 16 scan `accepted`, page 17 scan and all 17 descriptions `model_budget`, one `PICTURE_READINGS_REFUSED reason=model_budget readings=18 units=17 first_picture=1`, no `PAGE_MODEL_REFUSED reason=model_budget`.
- **AC-7 (real model).** Picture 1 read (2 dispatches), picture 2 `visual_unit_not_authorized` for both readings, one `PICTURE_NORMALIZED`, `PICTURE_READINGS_REFUSED reason=visual_unit_not_authorized readings=2 units=1 first_picture=2`. With another digest: every reading `source_not_authorized`, 0 dispatches, `readings=4 units=2 first_picture=1`.
- **AC-12.** Largest PNG (10,000 × 7,999 RGBA): normalized in 0.83 s, child peak 767 MB. 2,000-page distinct TIFF and 2,000-page identical TIFF: inspection 184 and 189 ms, 16 `PICTURE_NORMALIZED`, 16 dispatches, nothing reused, one `PICTURE_READINGS_REFUSED reason=model_budget readings=3984 units=2000 first_picture=1`, 91 trace lines.
- **AC-14.** Roles built in code, a Russian transcription of more than 120 letters: no setting gives `none` then `ru`; `kk` gives `kk` then `ru`; a refused transcription with `ru` gives `ru` then `ru`; the process environment `en` with no setting gives `none` then `ru`; the unknown code `xx` on a 2-page TIFF refuses all 4 readings `invalid_language` with one `PICTURE_READINGS_REFUSED reason=invalid_language readings=4 units=2 first_picture=1` and no `PAGE_MODEL_*` line. (A transcription shorter than the detector's minimum gives no hint; that is the detector's rule.) Real model, twice, on an invented drawing of the letters a to h, S, K and V, with the instance setting `ru`: both runs `accepted` with `language=ru` on both requests and a Russian description. The DOCX-reader half was not run.
- **AC-21.** Stub answers holding 24 hostile lines (comment opener and closer, tag, fence, heading, quote, list, rule, link, image, wikilink, footnote, formula, comment, highlight, block id, table row, 4-space and tab indentation) in the transcription, prose and summary of a 2-page TIFF: no `html_*`, quote, list, rule, link, image, code or emphasis token; the code-written headings only (4); `--reverify` `verified`. A diagram answer with hostile labels: one `mermaid` fence per picture, every `$` written `#36;` and `%` `#37;`, no raw `$` or `%` in the block, `--reverify` `verified`. Mermaid 11.4.1 parsing and the SVG check were not run.
- **AC-22.** Scan `Intro\r\nline two` with a claim on `line two`, description prose `first\r\nsecond\rthird`: exit 0, both `accepted`, 0 CR bytes in the note, stored prose `first\nsecond\nthird`, the claim published, `--reverify` `verified`; the copy with CR written back gives `image_reading_invalid`; a CR in `summary` gives `model_answer_invalid`. A prose with CR and CR LF before `# H`, an indented `- x`, `> q`, `1. n`, `%%c%%` and a fence gives escaped lines and no heading, quote, list or fence token.
- **AC-23.** All ten stated cases give their outputs; `Plan #` stays heading text; 20,000 random texts over a CR-heavy alphabet parse to paragraphs only.
- **AC-24.** Both transcriptions (`1 Вал\n2 Ось\n  tail note` and `intro note  \n1 Вал\n2 Ось`): exit 0, both readings `accepted`, merged text `tail note` and `intro note`, `legend_lines_merged=2 merge_dropped_claims=0`, `--reverify` `verified`. `merge_legend` on 32,000 characters against 200 rows: 0.031 s, 0.075 s and 0.027 s for the three cases; 0.008 s at 8,000 characters. The block found equals an exhaustive reference written by the Verifier on 3,000 random cases (118 with a block): 0 differences.
- **AC-25.** Two-page TIFF through the stub: `requests` 4 = 4 dispatches, both pictures `accepted`; the trace holds, per request, one `PAGE_MODEL_STARTED` and one `PAGE_MODEL_ACCEPTED`, all with function `read_picture`, `describe` starts with `transcription=attached`. The three literals occur in `src/memory_os` only in `visual_evidence.py` and PDF's own path; `picture.txt` does not exist; `image.txt` has each block once. SPEC-013 AC-9's driver with the real model and the T-022 reference: verdict `pass`, 28 of 28 checks, six PDF fixtures byte-identical.
- **AC-26.** 1,330 trace lines of all runs of this section and of the DOCX section pass `check_vocabulary`; the negative tests are in the suite.
- **AC-27.** (a) `KeyError` on the second provider call: picture 2's scan `unexpected_error`, one `PAGE_MODEL_REFUSED … error_class=KeyError`, no `FAILED`, `requests` 4 and 3 dispatches. (b) `TypeError` in `check_structure` for picture 1's description: that description `unexpected_error` once, its transcription kept, picture 2 read. (c) A child header without `width`: that unit `picture_malformed` with `error_class=ChildFailed`, the conversion succeeds.
- **AC-28.** (a) to (d) as above, with 16 `PICTURE_FINISHED` on the 17-page run and 91 trace lines on the 2,000-page run. (e) A session with 16 decodes spent admits a decoded ordinal and refuses another with `model_budget`, counted once in `PICTURE_READINGS_REFUSED`.
- **AC-29 (macOS).** The child's allocation of 2,048 MB under a 512 MB limit: `picture_limit` `limit_kind=memory` in 0.1 s, the caller alive; without the allocation the fixture normalizes; `memory_guard=watchdog` on `NormalizedPicture`, `PICTURE_INSPECTED` and `PICTURE_NORMALIZED`; the largest PNG normalizes at the default limit. Linux (`rlimit`) was not available.

### Verdict

AC-1, AC-4, AC-6, AC-7, AC-12, AC-22 to AC-28 and AC-29 on macOS are met. AC-14 and AC-21 are met in all parts run; Mermaid 11.4.1 (AC-21) and the DOCX-reader half of AC-14 are pending. `uv run --locked pytest -q`: 2,328 passed, 2 skipped.

### Pending parts of AC-21 and AC-14, run 2026-11-24 (independent Verifier)

- **AC-21, Mermaid 11.4.1 (met).** Mermaid 11.4.1 with jsdom (installed outside the repository, `securityLevel: "strict"`, `getBBox` shimmed) parses the emitted hostile-label block (`flowchart-v2`) and renders it to SVG: 0 elements with a `katex` class; the label texts are `` ``` ``, `%%{init: {theme: dark}}%%` (as text, not as a directive) and `"q" #quot; $$x$$ 50%`, so `$$x$$` is plain text and `50%` is intact. `validate_flowchart` accepts the emitted block and rejects a block with a raw `50%` and one with a raw `$$x$$`.
- **AC-14, the DOCX-reader half (not met).** An invented DOCX of Russian paragraphs (well over 120 letters) with one wordless figure of four boxes and three lines, read with the real page model (two runs, also with the figure between long Russian paragraphs): `PAGE_MODEL_STARTED picture=1 mode=mixed language=none`, and both readings are English. `converters/docx.py` passes no language to `read_visual`, and SPEC-015 states no rule for it, so the criterion's wording ("through the DOCX specification's reader") has no behaviour behind it.

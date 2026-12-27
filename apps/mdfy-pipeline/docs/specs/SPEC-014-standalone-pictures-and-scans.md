---
id: SPEC-014
title: Standalone pictures and scans become notes read by the page model, through one shared picture input
roadmap: R-06
status: ready
created: 2026-11-23
updated: 2026-11-25
---

## What we build

A photo, screenshot or scan (one picture, or a multi-page TIFF) becomes a note: the picture's dimensions and capture date, the page model's transcription of its text, the page model's description of what it shows, and evidence that points into those readings. Without a page role the note holds the local part alone. This is the first format of [Q-013](../archive/OWNER.md) built on the converter contract of [SPEC-013](SPEC-013-one-registration-per-format.md) and [DEC-013](../decisions/DEC-013-a-format-is-a-registration.md). The choices behind it are [DEC-014](../decisions/DEC-014-pictures-decoded-locally-and-read-by-the-page-model.md). HEIC is decoded with pillow-heif by the owner's answer to [Q-020](../archive/OWNER.md); the macOS decoder is the recorded fallback if a conflicting licence is ever named.

The code was read as of 2026-11-23: `model_roles.py` (`Role.ask`, `ModelRoles.from_env`, `page_reader`, `authorized_text_role`), `converters/pdf_text.py` (`_png`, `_visual_answer`, the loop in `extract_text`), `visual_evidence.py`, `provenance.py`, `notes.py`, `reader.py`, `routes.py`, `door_steps.py` (`convert`, `_page_header`, `_verified_body`, `describe`) and `scenarios/section_egress_audit.py` (`install`). Other lines were not checked. Library behaviour was measured on 2026-11-23 with Pillow 13.0.0, pillow-heif 1.8.1 and PyYAML 6.0.3, on invented bytes only; see DEC-014.

**Two stages.** SPEC-013's slices are not built yet, so this format is built now as new files only (stage A), and registered after SPEC-013's slices 2–4, and 5 where the host maintainer agrees (stage B). Stage A is accepted through a direct reader scenario; stage B through the watched folder.

### Accepted pictures

| Decoder format | Suffixes (stage B) | `media_type`, `picture_format` | Units |
|---|---|---|---|
| JPEG | `.jpg`, `.jpeg` | `image/jpeg`, `JPEG` | one |
| MPO (a JPEG with an MPF segment, as many phones and cameras write) | `.jpg`, `.jpeg` | `image/jpeg`, `JPEG` | the first image; the others are counted in `frames_ignored` |
| BMP | `.bmp` | `image/bmp`, `BMP` | one |
| TIFF | `.tif`, `.tiff` | `image/tiff`, `TIFF` | every page, ordinals from 1 |
| HEIF | `.heic`, `.heif` | `image/heic` when the major brand is `heic` or `heix`, else `image/heif`; `HEIF` | every top-level image (an iPhone photo is one; depth maps and thumbnails are not top-level) |
| PNG, APNG | `.png` | `image/png`, `PNG` | the first frame; further frames are counted in `frames_ignored` |
| GIF | `.gif` | `image/gif`, `GIF` | the first frame, as for PNG |
| WebP | `.webp` | `image/webp`, `WEBP` | the first frame, as for PNG |
| AVIF | `.avif` | `image/avif`, `AVIF` | the first frame, as for PNG |

`frames_ignored` is the frame count the file declares, minus one; those frames are never decoded.

Anything else, including SVG, EMF/WMF, PSD, EPS, ICO, JPEG 2000 and camera RAW, is refused with `picture_unsupported`. Decoding is restricted to the formats above, so a decoder plugin that starts an external program (EPS starts Ghostscript) is never reached. The bytes decide the format; a declared media type or suffix only selects the candidate.

The kind is `image` and the unit is `picture`. The format registers **no signature**: HEIC shares the `ftyp` box with MP4 and MOV, WebP shares RIFF with WAV and AVI, and BMP's prefix is two bytes, so a prefix signature would change how today's sources are admitted (SPEC-013 AC-1, AC-2). The host sends the hint `image` for the suffixes above; the module admits the source only if `inspect_picture` accepts the verified bytes. The PDF signature still outranks the hint.

### The shared picture input: `memory_os/visual_input.py`

The DOCX and PPTX specifications use this module for their embedded pictures.

**Entry points.**
- `inspect_picture(data, declared_media_type) -> PictureInfo | PictureRefusal` reads headers and EXIF, never pixels. It returns the decoder format, `media_type`, `picture_format`, the units with width and height as displayed (after EXIF orientation), `frames_ignored`, `captured_at` and `exif_tags_dropped`. It is the format's `inspect` in stage B and its native layer for re-derivation.
- `normalize_picture(data, declared_media_type, *, unit=1) -> NormalizedPicture | PictureRefusal` decodes one unit and returns the bytes to send, their media type, width and height, the source format and the number of size steps.
- `open_visual_session(roles, digest) -> VisualSession` holds one conversion's budget. A session exists even without a page role.
- `VisualSession.admit(unit, ordinal, mode) -> None | VisualRefusal` says, before any decoding, whether a reading can be requested.
- `read_visual(unit, ordinal, picture, native_text, session, trace, *, mode, language=None) -> VisualReading | VisualRefusal` performs one bounded reading (`language`: a code forwarded to each `read(…, language=)` call; see "Amended after real files"). `mode` is `scan` (faithful transcription) or `mixed` (describe only the visual content, excluding `native_text`). These are the two existing prompts. A reading carries the accepted text, its claims and credits, and the counts of dropped records.

Compared with the interface first given to the DOCX and PPTX Architects, `roles` becomes `session`, `mode` is added and `admit` is new. SPEC-013 sets the budgets per conversion, and its shared service takes a mode.

**Arguments.**
- `unit` is the unit name (`picture`).
- `ordinal` is the number checked against `MEMORY_OS_ALLOWED_PAGES`. The caller numbers its pictures from 1 in source order. A picture that is refused, an EMF for instance, still takes its number. Numbers come from the source alone, so they stay the same under `rederive`.
- Reuse is decided before any decoding, by the SHA-256 of the raw encoded bytes passed as `data`, together with `unit` and `mode`. A reading whose key equals an earlier accepted reading of the session reuses that reading after `admit` has passed for the new ordinal, with no decode and no request. This is the case of a DOCX or PPTX picture referenced several times: its part's bytes are equal.
- The units of one standalone file share one `data` and differ in `unit`, so they are never reused, even when two TIFF or HEIC pages are identical.
- Every decode in a session counts against a cap of 16, whether its reading is later sent or not. A 17th normalization is refused with `model_budget` without starting a child.

**`admit` is a pre-check, not the enforcement.** It refuses without decoding in these cases:
- `model_not_configured` when there is no page role;
- `invalid_language` when the roles' language setting is not a known code (amended 2026-11-24, "Language");
- `source_not_authorized` when restricted mode names another digest;
- `visual_unit_not_authorized` when restricted mode does not list the ordinal;
- `model_budget` when the session's own count of requests has reached 16, or 600 s have passed since its first request, or (amended 2026-11-24) its 16 decodes are spent and the caller holds no decoded picture for the ordinal.

It reads only public fields of `ModelRoles`. `page_reader` still enforces every one of these checks on the request itself. If the two ever disagree, the reading is refused, never sent.

**Decoding happens in a child process.** Measured on invented corrupt files: libtiff writes its own text to file descriptor 2 on a corrupt LZW TIFF, and a corrupt AVIF raises `KeyError`. Both would escape a decoder called in the service process. So `inspect_picture` and `normalize_picture` run `memory_os/visual_child.py` with `sys.executable -I` and an empty environment:
- the source bytes go in on stdin;
- the answer is a length-prefixed JSON header followed by the PNG;
- the child's stderr is captured, its byte count logged as `decoder_stderr_bytes`, and its content discarded.

Inside the child, every warning is captured and counted, by category name, in `decoder_warnings`; nothing is printed. The service process never imports Pillow. The limits are 30 s for an inspection and 60 s for a normalization, after which the child is killed. Child start-up with the imports measured 0.06 s. The child also holds a memory limit of its own (amended 2026-11-24, "The child's memory limit").

**Refusals of `inspect_picture` and `normalize_picture`** (stable reasons, checked in this order):

| Cause | Reason |
|---|---|
| no allowed decoder identifies the header (`UnidentifiedImageError`). Measured: empty, random, ZIP, MP4, MOV, EPS and SVG bytes, and a truncated HEIC | `picture_unsupported` |
| a unit in a pixel mode that is refused (table below) | `picture_unsupported` |
| Pillow's `DecompressionBombError` at open (above 178,956,970 px, measured) | `picture_limit` |
| a unit over 80,000,000 px or 30,000 px on an edge, checked from the header after opening and after seeking to each unit; or more than 2,000 units | `picture_limit` |
| the child exceeds its time limit, or raises `MemoryError` | `picture_limit` (trace `limit_kind=time` or `limit_kind=memory`) |
| any other exception while opening, seeking or reading headers. Measured: a PNG text chunk over Pillow's `MAX_TEXT_CHUNK` raises `ValueError` | `picture_malformed` |
| any exception while decoding pixels (measured: a truncated JPEG raises `OSError`, a corrupt AVIF `KeyError`), or the child dies without an answer | `picture_malformed` |
| the encoded output still exceeds 4 MiB after 8 size steps | `visual_image_limit` |

The 80,000,000 px limit admits a 48 MP phone photo and an A3 page at 600 dpi. Pillow's own bomb guard stays at its default. Its warning band, 89,478,485 to 178,956,970 px, lies above our limit, so such a picture is refused with `picture_limit` and its warning is only counted.

EXIF that cannot be parsed refuses nothing: the capture date is omitted and `capture_invalid=1` is logged.

**Pixel modes** (Pillow's names) and how each becomes 8-bit:

| Mode | Output |
|---|---|
| `1`, `L` | `L` |
| `I;16`, `I;16L`, `I;16B`, `I;16N` | `L`, each value v becoming `(v × 255 + 32767) // 65535`, written by our own code because Pillow's conversion clips (measured: 300 → 255) |
| `LA`, `La` | `L`, composited on white |
| `P`, `PA` | RGB, with transparency composited on white |
| `RGB`, `RGBX` | RGB |
| `RGBA`, `RGBa` | RGB, composited on white |
| `CMYK`, `YCbCr` | RGB through Pillow's conversion |
| `I` (32-bit), `F`, `LAB`, `HSV` and any other mode | refused: `picture_unsupported`. Pillow converts some of them wrongly (measured: `LAB` (50, 0, 0) → RGB (0, 84, 251); `F` 0.5 → `L` 0) |

HEIF of more than 8 bits per channel is reduced to 8 bits by pillow-heif's default.

**Normalization of one unit:**
1. Apply the EXIF orientation.
2. Convert the mode as above. Colour profiles are not applied.
3. Scale once, with Lanczos, to at most 2,048 px on an edge and 4,000,000 px. Each scaled edge is `max(1, floor(edge × factor))`, so a 29,999 × 1 picture becomes 2,048 × 1. Scaling only ever shrinks.
4. Encode as PNG with no metadata: no `eXIf`, `tEXt`, `iTXt`, `zTXt` or `iCCP`.
5. While the PNG exceeds 4 MiB, multiply the factor by 0.85 and scale again from the decoded unit (at most 8 steps, with the same at-least-1-px rule).

For a JPEG source the decoder may use its reduced-resolution mode, as long as the result is at least the target size. The same bytes and library versions give the same output (measured across processes).

**Bounded work.** `inspect_picture` decodes no pixels; it counted 2,000 TIFF pages in 0.24 s (measured). Pixels are decoded only for a unit whose reading `admit` has just allowed, and each unit is decoded at most once per conversion. Its PNG is kept until its description request, at most 16 pictures of at most 4 MiB. So a conversion decodes at most 16 units, of at most 80,000,000 px each, starts at most 17 children (one inspection, 16 normalizations), and decodes nothing without a page role or budget. A reused reading decodes nothing. Measured for the largest admitted picture, a 10,000 × 7,999 RGBA PNG: 1.1 s, with a child peak of 1,297 MB.

**Stage A sends PNG only.** `page_reader` labels every picture `data:image/png` (`model_roles.py`), so a JPEG cannot be sent truthfully without copying the reader. Measured cost: an invented 12 MP photo-like picture becomes 2,048 × 1,536 in 2.3–2.6 MB; a worst-case noise picture needs 3 steps and goes out at 1,257 × 943. JPEG output for large photos comes with SPEC-013 slice 4, where the shared service takes a media type. That change alters request bytes, so replay recordings are re-captured; notes are unaffected, because pixels are not part of a note.

**How `read_visual` uses the PDF reading code without editing it** (import only, temporary until slice 4; the reader call itself is amended 2026-11-24, "The reader contract and one emitter"):
- A session calls `roles.page_reader(digest, unit="picture")` once and keeps its `read`. That function already holds the prompts, the 16-call and 600 s budgets, the 90 s call limit, the source and ordinal egress checks, and the `PAGE_SCHEMA` shape check.
- `read_visual` first calls `admit`, then checks the picture's own header (PNG, at most 4 MiB, 2,048 px on an edge and 4,000,000 px). A picture outside that, a JPEG included, is refused with `visual_image_limit` and no request.
- It then calls `read(ordinal, png, mode, language=…, use_transcription=…)` with `mode` the string `scan`, `mixed` or `describe`, through the traced wrapper `visual_evidence.read_picture`. It applies `validate_visual_answer(..., allow_ungrounded=True)` (`visual_evidence.py`) and `_visual_answer(text, "")` (`pdf_text.py`: abstention, control characters, 32,000 characters), then the picture repetition rule of "Amended after real files" against `native_text`, catching `PdfReadError` and `ModelError`.
- The session counts added characters against `MAX_ADDITIONS` (256,000) and refuses with `model_output_limit` above it.
- Reasons pass through unchanged (`model_not_configured`, `model_budget`, `model_timeout`, `model_unreachable`, `model_answer_invalid`, `source_not_authorized`, `invalid_page_answer`, `model_abstained`, `native_text_repeated`). The reader, made with `unit="picture"`, names an unlisted ordinal `visual_unit_not_authorized` itself, so no reason is renamed here.

**`requests`** counts readings handed to the transport. That is every `read` call that did not stop at one of `page_reader`'s checks made before its counter (`invalid_mode`, `invalid_language`, `source_not_authorized`, `page_not_authorized`, `visual_unit_not_authorized`, `model_not_configured`, `model_budget`), whether or not the provider then answered. It equals the dispatches an observer of the transport sees.

Nothing else blocks the import. `_visual_answer` is private, so slice 4 moves it into the shared service, `read_visual` becomes a call to that service, and the adapter code is removed. No prompt is copied. Importing `visual_input.py` loads `pypdfium2`, which is already pinned.

Callers never pass an embedded picture's raw bytes to `read_visual`; they pass the output of `normalize_picture`. A refused embedded picture is the caller's unread unit with the refusal's reason.

Until SPEC-013's `egress_unit` lands, `authorized_text_role` refuses every non-PDF kind while `MEMORY_OS_ALLOWED_PAGES` is set (`model_roles.py`). A restricted DOCX or PPTX run that sends pictures therefore cannot use the text role in stage A.

### Reading a picture source

Each unit gets up to two readings, each with an existing prompt:
- a transcription (`scan`, empty native text);
- a description (`mixed`, with empty native text; the accepted transcription only sets its language hint — see "Amended after real files").

All transcriptions run first, in unit order, then the descriptions, while the budget lasts. Each reading is first put to `admit`. Only an admitted reading decodes its unit, unless the unit is already decoded. A single picture costs two requests. A 17-page TIFF gets 16 transcriptions; page 17's transcription and all 17 descriptions are refused with `model_budget`, which makes 18 readings it cannot afford.

**The conversion fails only when the source does:** reading and verification of the bytes, or `inspect_picture` (`picture_unsupported`, `picture_limit`, `picture_malformed`). Otherwise it succeeds with the local layer. A unit whose normalization is refused (`picture_malformed`, `picture_limit`, `visual_image_limit`) or whose readings are refused is an unread or partly read unit with that reason. The outcome therefore never depends on the roles. A truncated JPEG with no page role is a local note whose unit was not read for `model_not_configured`, because its pixels were never decoded. With a page role, its unit is unread for `picture_malformed`.

Without a page role nothing is decoded and no `PAGE_MODEL_*` event is emitted, as PDF passes no page reader then. One `PICTURE_READINGS_REFUSED reason=model_not_configured` line counts the refused readings and units, and no `PICTURE_FINISHED` is written (amended 2026-11-24, "One line for many refused readings").

### The note

The note is written by `render_image_note` in `converters/image.py`, in both stages; `notes.render_note` (which writes `application/pdf` for every kind but text) is not used. The header is `yaml.safe_dump(header, sort_keys=False, allow_unicode=True)` (block style), framed as `---\n{header}---\n\n{body}`.

The keys come in this order:
1. `kind`, `media_type`, `sha256`, `size_bytes`, `converter` (`pillow`);
2. `picture_format`;
3. `pictures`, one mapping per unit: `picture`, `width`, `height`;
4. `frames_ignored`, only when above 0;
5. `captured_at`, only when present.

Evidence fields are added with `notes.enrich_note`, which dumps the whole header again in the same style: `evidence_version: 1`, `document_credits`, and `picture_evidence: [{picture, claims}]`, built as PDF's `page_evidence`.

Measured output (PyYAML 6.0.3):

```yaml
---
kind: image
media_type: image/heic
sha256: <64 lowercase hex>
size_bytes: 2972147
converter: pillow
picture_format: HEIF
pictures:
- picture: 1
  width: 3024
  height: 4032
captured_at: '2026-05-14T10:22:31+05:00'
---
```

- Each evidence record is `{quote, source: page_model, picture, start_byte, end_byte}` in the unmarked UTF-8 body. The `quote` equals the body slice `[start_byte, end_byte)` exactly, which is the escaped form (see "model text is placed inert").
- `captured_at` comes from EXIF `DateTimeOriginal` with `OffsetTimeOriginal`, or failing that `DateTimeDigitized` with `OffsetTimeDigitized`. It is taken from the first unit. The date must be a valid `YYYY:MM:DD HH:MM:SS` and the offset a valid `±HH:MM`. An invalid date drops the field; an invalid offset drops the offset. Either is logged as `capture_invalid=1`.
- **Not kept**, anywhere (note, logs, requests): every other EXIF tag (GPS, make, model, serials, owner, artist, copyright, comment, description, software), and any XMP, IPTC, JPEG comment, PNG text chunk, TIFF text tag, GIF comment, maker note or colour profile. Only the orientation and the four date tags above are read. The picture sent to a model is re-encoded from pixels and carries none of them. `exif_tags_dropped` counts the EXIF tags present but not read, each tag counted once, those inside the GPS IFD included.

The body, for each unit in order:
- a heading `## Picture N`, only when the source has more than one unit;
- the accepted transcription;
- `### Visual content (picture N)` and the accepted description;
- for a unit with neither reading, the line `*Picture N not read: <reason>.*`, with the transcription's reason.

Line endings are normalized and the body ends with one newline, as for PDF. Every body byte is ineligible for the text role. Spans carry the extra key `picture`, and the model-reading ranges are the byte ranges of the accepted transcriptions and descriptions.

`stages.convert` (and the stage-A result) carries `pictures`:
- `units`, `transcribed`, `described`, `unread` (units with no accepted reading) and `requests`;
- `readings`: one entry per unit, `{picture, transcription, description}`, each value `accepted` or the refusal's reason.

It also carries `model` (the page model) when any reading was accepted.

### Description and binding

The binding is **`rederive`**. The native layer is `inspect_picture` on freshly verified bytes: format, units, dimensions, `frames_ignored`, `captured_at`. The saved readings are re-placed from `provenance`, as PDF re-places its visual answers. Provenance is `{epoch, note_sha256, spans, readings: {"N": {transcription, description, reason}}, visual_evidence}`; the stage-A result has no door, so its `epoch` is 0. `reverify` must reproduce the stored body, spans, header and evidence exactly; otherwise it fails with `image_reading_invalid`. It decodes no pixels and calls no model.

`stored_reading` was rejected. It is for a local reading that cannot be repeated, whereas here the native layer is cheap and deterministic and gives the stronger check (DEC-013 asks a new format to justify it).

**Standalone OCR is eligible for the text role (owner decision, 2026-11-25).** After re-verifying the stored conversion, the shared TXT and Markdown route reads the visible transcription bytes. Only those bytes and records derived from them may reach the text role. Visual descriptions, framing, conversion claims and image metadata stay out of its requests. A restricted instance may use only the picture ordinals allowed for that source digest. The note keeps its image header and converted body, with a Brief and Contents in front. `eligible_runs` locates the permitted OCR ranges in the unmarked body. With no eligible transcription text the description is skipped with `no_eligible_text`. Without a text role conversion can still succeed, and description is skipped with `model_not_configured`. A failed re-verification keeps the converted note and makes no text request. Embedded picture readings in PDF and DOCX follow their own specifications.

### Stage A: entry point

- `memory_os.image_reader.read_host_image(path, sha256, *, roles=None)` reads and verifies the bytes the way `reader.py` does, importing its helpers without editing it. It then converts and returns the result with `operation_id`.
- `reverify_image(path, sha256, note, provenance)` re-derives a result.
- `scenarios/read_host_image.py ABSOLUTE_PATH EXPECTED_SHA256 [--reverify RESULT_JSON] [--observe OBSERVATIONS_JSON]` builds roles with `ModelRoles.from_env()`. It prints JSON on stdout (`operation_id`, `sha256`, `kind`, `reader`, `markdown`, `reason`, `pictures`, `model`, `provenance`) and the trace on stderr, and exits 1 on failure.
- `--observe` installs, in the scenario process only, a wrapper around `subprocess.run` that acts only on calls whose last argument is `model_transport.py`, the same seam as `scenarios/section_egress_audit.py`'s `install`. For each dispatch it reads the envelope from `input` and records:
  - the endpoint host and model;
  - the number of image parts and each image's data-URI media type, byte size, PNG dimensions and chunk types;
  - the text parts' SHA-256 and their equality with the three prompts' digests (`scan`, `mixed` and `describe`), taken by capturing `page_reader`'s request for each mode through a stub role;
  - whether the transport returned content or an error.

  It writes a list to `OBSERVATIONS_JSON`, outside the repository, and holds no document text.
- `scenarios/image_fixtures.py NEW_DIRECTORY` writes the invented pictures and an expectations file. All pixels and metadata are invented.

The trace uses function `read_host_image` and the blocks below. Each block carries `operation_id`, `sha256` and only counts, reasons and identifiers — never a reading, a path or the capture date:

| Event | Keys besides the identifiers |
|---|---|
| `STARTED`, `VALIDATED`, `SOURCE_OPENED`, `SOURCE_READ`, `IDENTITY_VERIFIED`, `SOURCE_CONFIRMED`, `NOTE_RENDERED` | as in `reader.py` |
| `ROUTE_SELECTED` | `kind=image` |
| `PICTURE_INSPECTED` | `format`, `units`, `frames_ignored`, `captured` (0/1), `capture_invalid` (0/1), `exif_tags_dropped`, `declared_matches` (`1`, `0`, or `none` when nothing was declared, as in stage A and for the stage-B hint `image`), `decoder_warnings`, `decoder_stderr_bytes`, `memory_guard` (`rlimit` or `watchdog`), `duration_ms` |
| `PICTURE_NORMALIZED` | `picture`, `width`, `height`, `bytes_count`, `steps`, `pixel_mode`, `decoder_warnings`, `decoder_stderr_bytes`, `memory_guard`, `duration_ms` |
| `PICTURE_REFUSED` | `picture` (absent for the whole source), `stage` (inspect/normalize), `reason`, `error_class`, `limit_kind` (`pixels`, `edge`, `units`, `time` or `memory`, only for `picture_limit`) |
| `PAGE_MODEL_STARTED` | `picture`, `mode` (`scan`, `mixed` or `describe`), `language` (the code sent, or `none`), `transcription` (`attached`, `withheld` or `absent` for `describe`; `none` for `scan` and `mixed`). Written only by `visual_evidence.picture_event` (amended 2026-11-24) |
| `PAGE_MODEL_ACCEPTED` | `picture`, `mode`, `kind` (optional: `describe` only), `characters`, `reused` (0/1) |
| `PAGE_MODEL_REFUSED` | `picture`, `mode`, `reason`, `error_class`, `child_end` and `transport_error` (optional: a refusal from a dispatch). Not written for a refusal of `admit`, which `PICTURE_READINGS_REFUSED` counts |
| `PICTURE_READINGS_REFUSED` | `reason`, `readings`, `units`, `first_picture`: one line per reason `admit` refused with, after the readings (amended 2026-11-24) |
| `PAGE_EVIDENCE_VALIDATED` | `picture`, `claims`, `credits`, `dropped_claims`, `dropped_credits` |
| `PICTURE_FINISHED` | `picture`, `outcome` (read/partial/unread), `transcription`, `description` (`accepted` or a reason), `duration_ms`; only for a unit with at least one reading past `admit` |
| `FAILED` | `stage`, `reason`, `error_class` |
| `FINISHED` | `outcome`, `reason`, `duration_ms` |
| `REVERIFIED` | `outcome`, `reason`, `spans`, `reading_ranges` |

The sample is `tests/fixtures/trace_samples/image.txt`: one line per block, in the format of `tests/fixtures/speech_v2/trace_events.txt`, with an optional key written as `key?=value`. In stage A, a module test of the format runs the fixtures and checks that every emitted event has exactly its sample line's keys, the optional ones aside, and that every line passes the host vocabulary (amended 2026-11-24, "Every key, form and reason is in the host vocabulary"). If SPEC-013 slice 1 fixes another marking, the sample is rewritten to it at registration.

### Amended after real files, 2026-11-23

The first runs on owner-supplied files, used under his recorded consent ([Q-023](../archive/OWNER.md); files and notes outside version control), found two defects in the shared picture input.

**R-1 · A labelled diagram lost its description.** On a real box-and-arrow diagram with many labels:
- the transcription was accepted with every label and 15 claims;
- the description was refused with `native_text_repeated`, because `_visual_answer` refuses a whole answer when any native paragraph of 40 or more characters appears in it;
- the "native text" was the model's own transcription, and a description of how labelled parts connect has to name them.

The rule for the shared picture input is now:
1. **A picture's own transcription is not native text.** `native_text` is only text of the source outside the picture: the document or slide text of a DOCX or PPTX. A standalone picture has none and passes `""` to both readings.
2. **A description is refused for repetition only when it is mostly repetition.** Take the paragraphs of `native_text` (split at blank lines) with at least 40 characters after case-folding and whitespace normalization, as `_visual_answer` does, and the description normalized the same way. Count the characters of every occurrence of those paragraphs in the description, without overlap, so a paragraph repeated three times counts three times. Only if they make up at least half of the normalized description's characters is the reading refused with `native_text_repeated`. A description that quotes a caption or long labels while explaining structure is accepted whole. Nothing is cut out of an answer.
3. The generic checks of `_visual_answer` (abstention, control characters, 32,000 characters) still apply, through `_visual_answer(text, "")`.

PDF mixed pages keep their own rule; `pdf_text.py` is not changed. When SPEC-013 slice 4 moves the repetition check into the shared visual service, the caller declares which of the two rules applies.

**R-2 · Readings in the wrong language.** Pictures of an owner-supplied DOCX whose drawings held only single-letter labels came back in French and English, not in the document's language. The page prompt says "Use the document language", but the request carries only the picture: `native_text` never reached the model.

The shared picture reading now receives a **language code** computed by code, never free text and never a model call. Where the code is computed and how it reaches the request follow the provisional ruling of SPEC-013's Architect (under reading, 2026-11-23):
- A shared, code-only `language_hint(text) -> str | None` in a new `memory_os/language.py` returns a code from a fixed list (drafted: `ru`, `kk`, `en`) or nothing.
- Each `read(ordinal, png, mixed, *, language=None)` call of the reader that `page_reader(digest)` returns, and the shared picture reading, pass the code on. The factory takes no code, so one session keeps one 16-call budget while its transcription and description take different codes. With a code, one fixed sentence is appended to the prompt; without one, the request is byte-identical to today.
- This lands as a small task on `model_roles.py` (T-022), before SPEC-013 slice 1, and fixes PDF's wordless figures too.
- No prompt copy is made in `visual_input.py`.

The function, its list and its rule belong to that task. The architect of this specification handed it this measured proposal for the rule:
- fewer than 40 letters give no hint;
- 80% or more Cyrillic letters give `kk` when the Kazakh-only letters `ә ғ қ ң ө ұ ү һ` make at least 2% of them, and `ru` otherwise;
- anything else gives no hint (mixed scripts, other scripts).

Measured on invented sentences: Russian 100% Cyrillic with no Kazakh-only letters; Kazakh 10.9% Kazakh-only; English 100% Latin; a mixed Russian-English line 47% Cyrillic, so no hint.

On this side:
- `read_visual(…, language=None)` forwards the code unchanged to the session's `read(…, language=)` call and adds `language` (the code or `none`) to `PAGE_MODEL_STARTED`.
- A standalone picture's **transcription** request gets the instance setting `MEMORY_OS_VISUAL_LANGUAGE` when it is set, otherwise no code. The converter reads the setting from `roles.visual_language`, which `ModelRoles.from_env` takes from that variable, never from the process environment (amended 2026-11-24, "Language").
- Its **description** request gets `language_hint(<accepted transcription>)`. When that gives nothing (no accepted transcription, or a mixed one), the description falls back to the setting; that fallback is this specification's reading of the ruling.
- DOCX and PPTX compute their code in their own specifications, from the document's native text.
- Until the shared task lands, `read_visual` accepts `language` and logs it but has nothing to pass it to, and AC-14's model part waits.

### Amended for picture kinds (Q-024), 2026-11-23

The owner decided that each kind of picture gets its own form in the note ([Q-024](../archive/OWNER.md)); the choices are [DEC-018](../decisions/DEC-018-picture-kinds-as-checked-structure-rendered-by-code.md). On his real pictures (outside version control):
- a box-and-arrow diagram got its connections right, but as long prose;
- a labelled illustration with numbered callouts got a transcription that began with a grid of bare numbers, and a description that repeated the whole legend, so the legend appeared twice;
- wordless drawings were well served by prose.

**The `describe` mode.** The shared picture reading gains a third mode, `describe`, **selected by the caller**.
- `scan` and `mixed` requests stay byte-identical, so PDF's goldens, its reference copy and the pinned prompt digests are untouched until the PDF route opts in.
- A standalone picture's second request uses `describe` in place of `mixed`, so a picture still costs at most two requests. DOCX and PPTX choose in their own specifications.

A `describe` request carries, in this order:
1. the fixed describe prompt;
2. the picture;
3. the reader's own last shape-valid `scan` answer for that ordinal, as one text part introduced as data from the same picture, unless the caller withheld it; with no earlier `scan` for the ordinal there is no data part;
4. when a language code is passed, the fixed language sentence, appended to the user prompt.

The code governs only the free-text fields (`summary`, `prose`). Labels, names and values are transcribed as written. Nothing goes to any recipient other than the page model that already receives the picture.

**Interfaces.**
- `read_visual(unit, ordinal, picture, native_text, session, trace, *, mode, language=None, use_transcription=True)` passes `use_transcription` on to the reader's `read(ordinal, png, mode, *, language=None, use_transcription=True)`. The caller cannot supply a transcription; it can only withhold the reader's own.
  - **The reader holds the transcription.** The reader returned by `page_reader(digest)` lives for one conversion. Per ordinal, it remembers its own last shape-valid `scan` answer's text, trimmed and with line breaks normalized to LF. It attaches that text to a `describe` request for the same ordinal. Text from outside the reader therefore never goes out, which keeps the egress rule by construction.
  - **The caller withholds it** with `use_transcription=False` when the converter did not accept that transcription (for example `model_abstained`, `invalid_page_answer` or `model_output_limit`).
  - **Consequence:** `scan` must go through the same reader object before `describe`. The session keeps one reader, and the all-transcriptions-first order already does this.
  - The transcription is never `native_text`, and never enters the repetition check against `native_text`.
- The shared reading's per-request call (its home is the contract owner's; see the dependency below) takes the ordinal, the PNG, the mode, the language code and `use_transcription`.
  - For `scan` and `mixed` it returns today's answer.
  - For `describe` it returns the parsed answer after the shared schema-shape check: the closed schema below, with types, lengths and counts. It refuses with `model_answer_invalid` otherwise.
- For `describe`, `read_visual` runs `check_structure(answer, transcription)` and `render_block(checked)`. `transcription` is the converter's own copy of the accepted transcription, before any legend merge, trimmed and LF-normalized the same way, so the text checked equals the text the model saw. Both functions live in `visual_input.py` and `visual_render.py`. It returns a `VisualReading` whose:
  - `text` is the rendered block: what the body shows under `### Visual content (picture N)`, or `""` for `kind: text`;
  - `structure` is the answer as returned;
  - `kind` is the model's kind;
  - `fallback` is `none`, `structure_invalid` or `structure_too_small`;
  - `drops` holds the counts;
  - claims and credits are empty.

  `characters` in the trace, and the 256,000-character budget, count `text`.
- The reuse key becomes `(SHA-256 of data, unit number, mode, language code, T)`, for every mode. T is the SHA-256 of the reader's own accepted `scan` text for that picture, trimmed and LF-normalized, or `""` when it was withheld or is absent.

**The answer is a closed, strict schema**, never Markdown or Mermaid. Every key is required; absent content is `""` or `[]`.

| Key | Content and limits |
|---|---|
| `kind` | `diagram`, `callouts`, `chart`, `scene` or `text` |
| `summary` | one sentence of what the picture is, ≤ 300 characters |
| `prose` | a free description, ≤ 4,000 characters |
| `nodes` | ≤ 64 of `{id ≤ 32, label ≤ 200, group ≤ 200}` |
| `edges` | ≤ 128 of `{from ≤ 32, to ≤ 32, label ≤ 120, direction}`, with `direction` one of `forward`, `both`, `none` |
| `callouts` | ≤ 200 of `{number ≤ 8, name ≤ 200, drawn: boolean}` |
| `chart` | `{unit ≤ 40, categories: ≤ 64 strings ≤ 120, series: ≤ 8 of {name ≤ 120, values: ≤ 64 strings ≤ 40}}` |

A control character (category `Cc`, `Cs`, `Zl` or `Zp`, apart from line breaks and tabs in `prose`) in any string refuses the whole answer with `model_answer_invalid`, as `_valid_text` does today.

**Match form.** All checks and the legend merge compare text in one match form, built from the source string in this order:
1. Unicode NFC.
2. Remove U+00AD (soft hyphen), U+200B and U+FEFF.
3. Map U+2010–U+2015, U+2212, U+FE58, U+FE63 and U+FF0D to `-`.
4. Whitespace is U+0009–U+000D, U+0085 and the categories `Zs`, `Zl` and `Zp`. A run of it becomes one space, and the result is trimmed.
5. Case-fold, as `_normalize` does.

The transcription has two match forms:
- in one, a `-` at a line end followed by a letter on the next line is joined (`Коленча-\nтый` → `коленчатый`);
- in the other, the line break after such a `-` is removed (`северо-\nзапад` → `северо-запад`).

An item **occurs** when its match form is non-empty and is found in either form of the transcription. The joined form is searched first and the kept-hyphen form only if the joined form has no occurrence; the first occurrence in the first form that has one is the one used. The characters directly before and after the found range must not be a letter (`L*`), a mark (`M*`), a digit (`N*`) or `_`. A chart value may also be directly followed by the checked unit (`12т` with the unit `т`).

**Clarified 2026-11-23:** both hyphen forms also require a letter (`L*`) directly before the line-end `-`. So `Коленча-\nтый` is joined, while `12-\n5` is neither joined into `125` nor turned into `12-5`, and stays as written.

The text **rendered** for an item is its first occurrence, taken from the transcription itself. It keeps the original case and spelling, with steps 1–4 applied but not step 5, and with the hyphen join of the form in which it was found. The table and Mermaid therefore show source text, not the model's spelling. A decimal comma against a model's point (`1,5` against `1.5`) does not occur, and the value is dropped.

**Checks.** A structure is decided in this precedence:
1. **Schema violations** refuse the reading with `model_answer_invalid`. There is no fallback.
2. **`structure_invalid`** falls back to prose. It is decided before any item is dropped, when any of these holds:
   - two nodes share an id;
   - two callouts share a number;
   - a series has a different number of values than there are categories;
   - after the drops, the block rendered from the transcription's spans would exceed 32,000 characters. This one condition is decided after rendering; the others come before any drop.
3. **Item drops:**
   - a node whose label does not occur is dropped, with its edges;
   - a group whose label does not occur is removed, and its nodes stay ungrouped (a blank group is no group and is not a drop);
   - an edge whose `from` or `to` is not a kept node is dropped;
   - an edge label that does not occur is blanked, and the edge is kept;
   - duplicate edges keep the first: the key is `(from, to, direction, label)`, with `from` and `to` ordered for `both` and `none`; `A → B` and `B → A` are two edges, and self-loops are kept;
   - a callout is dropped when its number is not 1–4 digits with an optional letter, or a single capital letter, or does not occur, or when its name does not occur;
   - a chart category that does not occur drops its row and the row's values;
   - a value that does not occur leaves its cell empty, and a row with no value left is dropped;
   - a series name that does not occur is shown as `Series K`, where K counts from 1; a unit that does not occur is left out.
4. **`structure_too_small`** falls back to prose when, after the drops:
   - a diagram has fewer than 2 nodes or no edge;
   - a callout list has fewer than 2 rows;
   - a chart has no value;
   - the kind is `text` but no transcription was accepted.
5. **`model_abstained`** refuses the reading when a fallback finds `prose` empty, or a `scene` has empty `prose`.

`kind: text` with an accepted transcription is accepted and renders nothing: no block and no reading range. Its `readings` entry says `accepted` with `kind` `text`, and it is not counted in `described`. A `scene` renders its prose. An empty `summary` renders nothing before the Mermaid block or the table.

**Rendering** happens in the new shared `memory_os/visual_render.py`. The PPTX specification may render its connectors, which give `A → B` from the XML without a model, through the same flowchart renderer. Under `### Visual content (picture N)`, by kind:
- `diagram`: the summary, then a fenced `mermaid` block in this subset:
  - the header `flowchart TD`;
  - node lines `nK["label"]`, with ids `n1…` in the model's node order after checking;
  - the ungrouped nodes first, then each group as `subgraph gK["label"]` … `end`, groups in order of their first node;
  - the edges in the model's order: `A --> B`, `A <--> B` or `A --- B`, with `|"label"|` only when the label is not blank;
  - labels whitespace-collapsed, and escaped in one pass by a single translation table: `"` → `#quot;`, `#` → `#35;`, `<` → `#lt;`, `>` → `#gt;`, `` ` `` → `#96;`, and, by the later amendments, `%` → `#37;` and `$` → `#36;`;
  - two-space indentation.

  Measured with Mermaid 11.4.1: the subset parses, including Cyrillic, groups, labels, self-loops, `|` inside a quoted label, and the labels `end` and `subgraph`. Empty `|""|` and `[""]` do not parse, which is why blanks are omitted.
- `callouts`: the summary, then a table `| No. | Name | Drawn |`. Numeric numbers come first, by integer value and then letter; single-letter numbers follow, alphabetically. `Drawn` reads `yes` or `no`, and is the model's observation.
- `chart`: the summary, then a table with `Category` and one column per series, headed `name (unit)` when a unit was kept.
- fallback and `scene`: the prose.

In tables, `|` is escaped as `\|` and line breaks become spaces.

**The legend appears once.** When a callout table is rendered, at most **one legend block** of the transcription is replaced by the table. Nothing outside that block is ever removed, except whole bare-number lines.

1. **Row matches.** For each table row, every occurrence is found, in the joined match form, of:
   - the row's number;
   - optional whitespace;
   - an optional separator: `.`, `)`, `:`, `-` or `|`, which covers `—` and `–` after mapping;
   - optional whitespace;
   - the row's name.

   The boundary rule applies at both ends. Each match is mapped back to a span of the original transcription.
2. **Filler** is whitespace, the separators above, `;`, `,`, the Markdown markup `-`, `*`, `+`, `|` and `:`, and Markdown table delimiter rows (`|---|---|`).
3. **The legend block** is a region of the transcription that:
   - starts at a row match and ends at a row match;
   - contains row matches of at least 2 rows, in the table's order (gaps allowed, no row twice, none out of order);
   - holds only those row matches and filler in every other character.

   Among such regions, code takes the one with the most rows, then the shortest, then the earliest. That region is removed; nothing else is.
4. **Rows outside the block** — not found, found only elsewhere, or out of order — keep their text and are counted in `legend_rows_unmerged`. If no block exists, nothing is removed, every row is counted, and the legend appears twice, visibly counted.

   A mention in running prose (`Деталь 7 вал передаёт момент`) or a label on the picture before the legend (`3 Клапан`) therefore always stays as it is.
5. **Bare-number lines.** A line outside the block is removed only when every token on it, apart from whitespace and filler, is the number of a table row. A line such as `12 80`, where only 12 is in the table, stays whole.
6. Runs of blank lines become one blank line, and blank lines at the start and end are trimmed. If nothing remains, no transcription block is rendered. `legend_lines_merged` counts the lines the block touched, and `number_lines_merged` the bare-number lines removed.

What is removed is the table's rows verbatim, plus filler punctuation and markup.

**Clarified 2026-11-23 (after the build, on the Implementer's readings):**
- **Filler-only lines.** A line holding only filler is removed only inside the merged block, or as part of the contiguous run of filler-only lines directly before or after the block, so that no orphan separator, such as a table delimiter row, remains. Anywhere else such a line is source text and stays: a `---` rule elsewhere in the transcription is kept. Bare-number lines keep the rule of step 5.
- **Blank lines.** Removing a block that fills whole lines leaves one blank line between the text before and after it, by the blank-run rule; at the start or end it is trimmed. Confirmed as built.
- **Chart units.** A unit also occurs when it is found directly after a digit, so the left boundary is waived for the unit only. Values may then be followed by it, as stated. A unit printed only inside values (`12т`) is therefore kept in the headers, and its values occur. This corrects the literal reading, under which every such value would be dropped and the chart would fall back.
- **Drop counts.** `dropped_labels` counts each blanked edge label and each distinct removed group label. `dropped_values` counts each non-empty value dropped, the values of a dropped category row included. Confirmed.
- **Checker input.** `read_visual` also takes `transcription=`, the converter's own trimmed, LF-normalized copy, used only by `check_structure` and the reuse key. It is never sent: the request carries only the reader's own `scan` text, which `use_transcription` can withhold. Confirmed; this completes "Interfaces".
- **Where events come from.** `PICTURE_STRUCTURE_VALIDATED` is emitted by the converter that renders the structure, after its merge, because the merge counts exist only there. No `PAGE_EVIDENCE_VALIDATED` is emitted for a `describe` reading, which carries no claims. Confirmed.
- **Stored evidence.** `provenance.visual_evidence` leaves out a reading whose claim and credit lists are both empty; `reverify` treats an absent entry as empty lists. Confirmed.

The provenance keeps the whole transcription. The table holds the merged names and numbers verbatim, so no word of the source is lost.

**Evidence after the merge.** Claims and credits from the transcription request are re-grounded in the rendered (merged) transcription with the existing rules, credits' line rules included. Those that no longer ground are dropped. `visual_evidence` stores the post-merge set, and `reverify` re-runs the merge and checks that set strictly. Removed claims and credits are counted in `merge_dropped_claims` and `merge_dropped_credits`.

**Stored form.**
- Each entry of `provenance.readings` has exactly the keys `transcription`, `description`, `reason` and `structure`.
- For a `describe` reading:
  - `structure` is the answer as returned (after the shape check);
  - `description` is the rendered block, or `""` for `kind: text`, or null when refused.
- For a `mixed` reading (the test-only option), `structure` is null and `description` is its text.
- `reverify` re-runs, against the stored transcription:
  - `check_structure`, which decides the fallback again;
  - `render_block`;
  - the legend merge;
  - the evidence re-grounding.

  It must reproduce the stored `description`, the body bytes and the evidence. So a provenance whose labels do not occur cannot pass.
- `stages.convert.pictures` gains `structured` (units rendered as a diagram, callouts or chart) and `fallbacks`. Each `readings` entry gains `kind` (or `none`) and `fallback`.

**Logs.**
- `PAGE_MODEL_ACCEPTED` gains `kind` on `describe` readings, written `kind?=` in the sample.
- `PICTURE_STRUCTURE_VALIDATED` is emitted once for every shape-valid `describe` answer, every kind, after the checks, the fallback decision and, for a callout table, the merge. The merge counts are 0 when there is no table; `PICTURE_STRUCTURE_FALLBACK`, when there is a fallback, comes directly before it. Its keys are `picture`, `kind`, `fallback`, `nodes`, `edges`, `groups`, `callouts`, `values`, `dropped_nodes`, `dropped_edges`, `dropped_labels`, `dropped_callouts`, `dropped_values`, `legend_lines_merged`, `number_lines_merged`, `legend_rows_unmerged`, `merge_dropped_claims` and `merge_dropped_credits`.
- `PICTURE_STRUCTURE_FALLBACK` carries `picture`, `kind` (the model's) and `reason`.

These keys enter `tests/fixtures/trace_samples/image.txt` under the shared-sample guard, for the host's allowlist.

**Where it lives.** The describe prompt, the schema with its shape check, the opt-in and the per-request call with `use_transcription` (with the reader's per-ordinal memory of its `scan` answer) belong to the shared picture reading: `model_roles.py` today, the shared visual service after SPEC-013 slice 4. They land through the contract owner's task, not in stage A, and their home and timing are open below. The checker, the renderer, the match form and the legend merge are pure code in `visual_input.py` and `visual_render.py`; they are built and module-tested with stub answers before the ruling.

### Amended 2026-11-23: model text is placed inert

A PPTX chart title holding an HTML comment opener (`<!` followed by `--`; written apart in this file, because the records check strips comments too) swallowed the rest of its note. Every reading in an image note is untrusted model text too: a picture can carry text crafted so that its transcription opens a comment, a fence or a heading. This changes built behaviour, so the status is `draft` until a Verifier reads it.

**Where model text enters the body today** (read in the built images converter):
- the transcription (`converters/image.py`, `_blocks`, written as is);
- the description: `scene` and fallback prose, and the summary (`visual_render.render_block`, written as is);
- table cells (`_cell`, which escapes only `|`);
- Mermaid labels (`_label`, Mermaid entities for `"`, `#`, `<`, `>` and `` ` ``).

Headings, the "not read" line (its reason is `[a-z0-9_]`), table header words and `Series K` are written by code and are safe.

**One shared escaping for visible Markdown** (Orchestrator's ruling, 2026-11-23). A new shared module, `memory_os/markdown_escape.py`, holds the escaping that SPEC-016 states for PPTX native text ("Escaping (amended 2026-11-23)"), with the same semantics.
- PPTX moves its functions into it, and the spreadsheet specification uses it.
- `compact_wire`'s entity encoding stays for machine-readable index values only.
- Encoding every punctuation mark as an entity was dropped: it made the raw file the owner edits in Obsidian unreadable (`&#46;` for every period), larger, and different from PPTX.

**`escape_inline(text)`** puts a backslash before each of `` \ ` * _ [ ] < $ ~ | & ``. That closes emphasis, code, links, wikilinks (`[[`), footnotes (`[^`), images (`![`), HTML and comments, autolinks, math, strikethrough, table cells and entities. It adds four Obsidian rules, decided here for **both** uses, native text and model text, because Obsidian is where notes are read:
- a backslash before every `%` in a run of two or more, so no `%%` comment can hide text (`50%` stays as written);
- a backslash before every `=` in a run of two or more, so no `==` highlight forms;
- a backslash before a `#` that starts the text or follows whitespace and is followed by a character other than whitespace or `#`, so no `#tag` forms. A heading `#` at a line start is the block rule's.
- a backslash before a `^` that starts a line or follows whitespace and is followed by a letter, digit or `-`, so no Obsidian block id (`^id`, hidden in Reading view) forms.

PPTX's native-text output changes by these four rules only; the PPTX specification adopts them when it moves its functions. The Orchestrator relays this.

**`escape_block(text)`** is for text that can start a line, applied line by line; a line starts at the text's start and after every LF and every CR, and line ends are kept as they are (amended 2026-11-24, "Line endings"):
- leading spaces and tabs are removed, so no indented code block can arise;
- then `escape_inline`;
- then a backslash before a line-start heading, quote, list, setext or rule marker (`#`, `>`, `-`, `+`, `=`);
- and before the `.` or `)` of a leading number of up to nine digits.

**Where it applies.**
- `escape_block`: transcriptions, `scene` and fallback prose, and the summary.
- `escape_inline`: every table cell, in place of the `|`-only escape.
- Not escaped: code-written headings, the "not read" line, and the code-written header words `Category`, `No.`, `Name`, `Drawn` and `Series K`. Every other header cell (series names and the unit in `name (unit)`) is model text and gets `escape_inline`.

The stored reading (`provenance.readings`) stays unescaped. It is what the checker, the legend merge and evidence grounding work on.

**Mermaid labels** keep their own one-pass escape table, now also encoding `%` as `#37;`, so no `%%` directive or comment can form inside a label (and `$` as `#36;`, amended 2026-11-24, "Mermaid labels"). Measured: Mermaid 11.4.1 parses `#37;`. A label cannot close the fence: every block line starts with indentation, an id or `end`, labels are flattened to one line, and `` ` `` is encoded. `markdown_escape.py` is not applied inside the fence.

**Matching works on unescaped text; the body holds escaped text.** The checker, the legend block (matched in the unescaped transcription and removed before escaping) and evidence grounding all work on the stored, unescaped readings. Escaping is the last step of placing each piece.
- **Position map.** The escaper returns a map from each source character to its output bytes. An added backslash belongs to the character it precedes, and a removed leading space or tab maps to nothing.
- **Ranges and published quotes** (ruling 2026-11-23, as in PPTX). Grounding finds a quote in the unescaped reading. The map then gives `start_byte` (the start of its first character's output) and `end_byte` (the end of its last character's output), and the **published** `quote` is the escaped body slice `[start_byte, end_byte)` exactly. Every format's evidence keeps one rule: a quote equals its byte range in the body.
  - A quote that crosses a line whose leading spaces or tabs were removed simply lacks them, since they are not in the body.
  - `provenance.visual_evidence` keeps the unescaped records internally, for grounding and `reverify`; the published header and maps carry the escaped quotes.
  - Reading ranges likewise cover escaped bytes.
  - `AGENTS.md` ("Read credits and attributed evidence") stays true. It should add that a quote is the escaped text and is decoded as below; that is the Orchestrator's file.
- **Decoding.** A consumer recovers the source text of a range or a quote by removing, left to right, each backslash that precedes an ASCII punctuation character. That is exact, because every source backslash is itself escaped. The one exception is leading whitespace removed at a line start, which does not come back.
- `reverify` re-renders and re-escapes, and must reproduce the body.
- Criteria that look for text in the body (for example AC-5's `7341-KESTREL`, AC-16's names) decode first.

**DOCX and PPTX** place their picture readings through the same shared input, so every converter places model text only through `markdown_escape.py` and the Mermaid escape in `visual_render.py`. PDF's visual answers are not covered by this amendment; the same class of defect there belongs to the PDF route, and the Orchestrator has been told.

### Amended 2026-11-24: two more shared rules

DOCX's move onto this module (SPEC-015, "Escaping") found two gaps in the shared rules, measured with markdown-it on the module's output:
- **A heading's trailing `#` is lost.** CommonMark takes a run of `#` after white space at the end of an ATX heading as its closing sequence and drops it. `# Plan #` gave the heading text `Plan`, so a heading whose source text ends in ` #` lost it.
- **Text could join a generated item.** A converter that writes a generated `[…]` in a line of escaped text (a link, a picture placement, a footnote reference) can have it joined by the author's text next to it:
  - `x![l](https://e.invalid)` parsed as an image;
  - `[Picture 1](http://example.invalid)` parsed as a link;
  - `[Picture 1]: http://example.invalid` parsed as a link reference definition.

  Obsidian also reads `^[…]` as an inline note.

The module belongs to the format work, so the gaps are fixed in it, not left to each converter. `escape_inline`, and therefore `escape_block`, gains two rules:
- **Heading closing run.** A backslash before the first `#` of a run of `#` that starts the text or follows white space, when only spaces or tabs follow the run up to the end of its line. It joins the tag rule as one alternative, `(?<![^\s])#(?=[^\s#]|#*[ \t]*$)`, with `$` at each line end.
  - `Plan #` gives `Plan \#`, `Plan ##` gives `Plan \##`, `Plan # ` gives `Plan \# `, and `C #` gives `C \#`.
  - `a # b`, `C#` and `## y` mid-line are unchanged.
  - As heading text, each keeps its `#`.
- **Neighbours of a stand-in.** U+FFFC OBJECT REPLACEMENT CHARACTER is the stand-in a converter puts where it will write a generated `[…]` (SPEC-015 states how). Each of these gets a backslash:
  - a `!` or `^` directly followed by U+FFFC;
  - a `(` or `:` directly preceded by U+FFFC.

  U+FFFC itself is never escaped. Examples: `x!` U+FFFC gives `x\!` U+FFFC, `x ^` U+FFFC gives `x \^` U+FFFC, U+FFFC `(u)` gives U+FFFC `\(u)`, and U+FFFC `: u` gives U+FFFC `\: u`. `a` U+FFFC `!` is unchanged.

Every added backslash precedes ASCII punctuation, so decoding stays exact, and the offset map is unchanged in form.

**Safe cuts still hold.** The chunked substitution's safe cut (two neighbours that are letters or always-escaped characters) is still safe:
- a `#` run's look-ahead passes only `#`, space and tab, none of which is ever a cut neighbour, so it neither crosses a cut nor reaches the end of a chunk;
- the stand-in look-arounds need U+FFFC beside the escaped character, and U+FFFC is never a cut neighbour.

Measured in scratch: 300 random texts of 200 characters drawn from the existing alphabet plus `!`, `(`, `:` and U+FFFC give the same output with an 8-character chunk as unchunked.

**Test cases added** to `tests/test_markdown_escape.py`, and the same rules added to `tests/markdown_escape_reference.py`:
- the existing `escape_inline("see #tag and a#b, # x, ## y, #")` now expects `"see \\#tag and a#b, # x, ## y, \\#"`;
- `escape_block` of `Plan #`, `Plan ##`, `Plan # `, `C #`, `#`, `a # b` and `C#`, with the outputs above;
- each of `Plan #`, `Plan ##` and `#`, put after `# ` and escaped with `escape_block`, parses to a heading whose text decodes to the input;
- `escape_inline` of `x!` U+FFFC, `x ^` U+FFFC, U+FFFC `(u)`, U+FFFC `: u`, `!` U+FFFC `(`, and `a` U+FFFC `!`, with the outputs above;
- each stand-in case with U+FFFC replaced by `[Picture 1]`, `[^1]` and `[l](https://e.invalid)`, at a line start and after `a `, parses with `MarkdownIt("commonmark", {"inline_definitions": True}).enable("table")` to no `image`, no `definition` and no link other than the replaced link itself;
- all these cases join the map test's list, and the random comparison's alphabet gains `!`, `(`, `:` and U+FFFC.

**What changes for the other formats.** PPTX, XLSX, CSV and image notes change only for these inputs:
- text in which a run of `#` ends a line after white space or at the text's start;
- text that holds U+FFFC beside `!`, `^`, `(` or `:`. None of them uses U+FFFC as a stand-in, so for them it is author or model text, and the change only adds a backslash.

Nothing else changes, byte for byte.

**One file everywhere.** The module is one file. Every format's code that carries it (DOCX, PPTX, the spreadsheets and the pictures) holds the same bytes. Whichever format's code lands first carries this change, and the others take the file unchanged. A note stored before the change whose text holds these inputs no longer re-derives byte for byte and is made again with `again`. DOCX raises its renderer version for this (SPEC-015, `mdfy-docx 2`). Whether PPTX and the spreadsheets raise theirs is for their specifications; the Orchestrator relays it. The image `converter` value `pillow` names no renderer version.

### Amended 2026-11-24 (review before integration)

Two reviewers, on different models, read the built images converter and the shared picture input before integration. Their blocking findings were measured here on that code, with invented inputs, in scratch (nothing written to the repository):
- **A CR in a description loses the whole note.** `_valid_text` lets `prose` hold CR, LF and tab. `read_visual` stores `render_block`'s output with CR turned into LF, but the strict check that runs while the note is built (and at `reverify`) renders the stored structure again, with its CR. Measured: `unit_view(…, strict=True)` raises `invalid_structure`, so the conversion ends in `unexpected_error`.
- **`escape_block` sees a line start only after LF.** CommonMark also ends a line at CR and at CR LF. Measured with markdown-it-py: `escape_block("a\r# H")` returns its input, which parses to a heading; `"a\r  - x"` gives a list and `"x\r> q"` a quote.
- **The legend merge keeps outer white space**, while the shared validation trims it, so a transcription claim fails the strict regrounding. Measured: merging the rows `1 Вал` and `2 Ось` out of `"1 Вал\n2 Ось\n  tail"` gives `"  tail"`, and the validation gives `"tail"`.
- **The legend search is quadratic** in the row matches, on model text. Measured with a 200-row table over `1 a 2 a … 200 a` repeated: 0.03 s at 1,000 characters, 0.7 s at 4,000 and 5.2 s at 8,000. A transcription may hold 32,000 characters, and the merge runs at least twice per unit.
- **The session breaks the reader's contract** (SPEC-013, "The `describe` request"). It makes the reader with `page_reader(digest)`, not `unit="picture"`, and calls `read(ordinal, png, mode == "mixed")` with a boolean. Measured against the contract's own reader, with the provider call replaced inside the process: the transcription was refused with `invalid_mode` and still counted (`requests` 2, dispatches 1). The `describe` request bypassed `visual_evidence.read_describe`. The `PAGE_MODEL_*` lines have two definitions, in `image.txt` and `picture.txt`, with different keys.
- **The host vocabulary is incomplete.**
  - The 16 keys of `PICTURE_STRUCTURE_VALIDATED` beyond `picture` and `kind` are not listed.
  - `declared_matches` has the form `code`, which refuses `0` and `1`.
  - Nine reasons written as `reason=` are listed nowhere: `visual_image_limit`, `invalid_page_answer`, `model_abstained`, `native_text_repeated`, `model_output_limit`, `structure_too_small`, `structure_invalid`, `model_describe_unavailable` and `model_error`.
  - `visual_unit_not_authorized` and `invalid_mode` are listed as result reasons, although no conversion ends with them.
  - Tests that capture events with a function of their own bypass the vocabulary collector.

This amendment also takes these non-blocking findings:
- Mermaid's `$`, and where the flowchart validator runs;
- the decoder child's memory;
- where the language setting is read;
- an unexpected error on one unit;
- one line for many refused readings;
- a test that cannot fail, and dead code.

Each rule below is shared by every format that reads pictures through this module (DOCX, PPTX), unless it names the image converter.

#### Line endings

**At the model boundary.** The reader that `page_reader` returns maps CR LF, then CR, to LF in every string of a `describe` answer, right after the shape check:
- A new `visual_evidence.normalize_describe_answer(answer) -> dict` returns that copy, and `read(…, "describe")` returns it. After the shape check only `prose` can hold a CR, because every other string refuses control characters; the rule names every string so that it does not rest on that.
- `scan` and `mixed` answers are already normalized by `validate_visual_answer` (text and quotes) and do not change.
- The stored `structure` is the normalized answer. `validate_structure_shape` refuses a structure with a CR in any string, so a stored structure holding one fails `reverify` with `image_reading_invalid`.
- `read_visual` stores the description exactly as `render_block` returns it, and no longer rewrites its line ends. The stored description, the strict check while the note is built and `reverify` therefore render the same text by construction.

**In `escape_block`, and in `escape_inline`'s line-end rule.** A line starts at the text's start, after every LF and after every CR. In CR LF, the position between the two holds the LF, which is never escaped or removed, so CR LF starts one line, as CommonMark reads it. Every rule that speaks of a line start or end uses this:
- leading spaces and tabs are removed after a CR as after an LF;
- the block markers `#`, `>`, `-`, `+` and `=`, and the `.` or `)` of a leading number, get a backslash after a CR as after an LF;
- a heading's closing `#` run may end its line at LF, at CR or at the end of the text: its look-ahead becomes `#*[ \t]*(?:$|\r)`;
- the tag and block-id rules already treat CR as white space and do not change.

Line ends are kept: escaping never converts CR or CR LF. The offset map keeps its form:
- a CR maps to itself, like any kept character;
- a backslash added after a CR belongs to the character it precedes;
- a space or tab removed after a CR has zero width.

Decoding stays exact, apart from removed indentation.

In the module's patterns this is `(?:^|(?<=\r))` wherever `^` stood for a line start, and a second look-behind `(?<=\r\d{N})` beside each `(?<=^\d{N})`. The chunked substitution's safe cut still holds: a cut's neighbours are letters or always-escaped characters, never a CR or a digit, so no look-behind reaches across a cut.

`tests/markdown_escape_reference.py` gains the same rule, written its own way in its character loop (the character after a CR or an LF starts a line), not copied from the module's patterns. Its closing-`#` check also ends a line at CR: the rest of the line after a `#` run stops at the first CR or LF.

Measured in scratch, with the module's patterns changed in memory as above:
- the cases below give the stated outputs;
- on 3,000 random texts of 120 characters, over an alphabet holding CR, LF, the block markers, digits and U+FFFC, every output parses to paragraphs only;
- every character maps to itself, or to its backslash and itself;
- 4-character chunks give the same output as unchunked.

**Test cases added** to `tests/test_markdown_escape.py` (Python literals), each also checked against the reference, added to the map test, and with CR added to the random comparison's alphabet:
- `escape_block("a\r# H") == "a\r\\# H"` and `escape_block("a\r\n# H") == "a\r\n\\# H"`;
- `escape_block("a\r  - x") == "a\r\\- x"`, `escape_block("x\r> q") == "x\r\\> q"`, `escape_block("a\r\r1. x") == "a\r\r1\\. x"` and `escape_block("a\r=\r") == "a\r\\=\r"`;
- `escape_block("a\r    code") == "a\rcode"`, the four spaces having zero width in the map;
- `escape_block("Plan #\rx") == "Plan \\#\rx"` and `escape_inline("Plan #\r") == "Plan \\#\r"`;
- `"\r"` and `"\r\n"` are unchanged;
- each output above parses with `MarkdownIt("commonmark").enable("table")` to no heading, list, quote, rule or code block;
- `"# "` followed by `escape_block("Plan #\rx")` parses to a heading whose text decodes to `Plan #`.

**What changes for the other formats.** Native text changes only where a CR is followed by indentation, a block marker or a leading number's `.` or `)`, or ends a closing `#` run. A stored note holding such text no longer re-derives byte for byte and is made again with `again`. Image readings are LF-only, so image notes do not change for this rule.

#### The legend merge

**Outer white space.** `merge_legend` returns its text with outer white space removed (`str.strip()`, the trim the shared validation applies), whether or not a block was removed. `reverify` runs the same function, so convert and reverify see the same text. An inner line keeps its own indentation, which `escape_block` removes when it places the text. An image note stored before this change whose merged transcription began or ended with white space no longer re-derives and is made again with `again`.

**The search is linear in the transcription's length n.** It is not bounded by the square of the number of row matches:
1. One backward sweep gives, for each position of the joined match form, the first position at or after it that is not filler.
2. Each row's pattern is found by one regular-expression scan of the joined form (at most 200 scans), with the boundary rule as before.
3. Matches are taken in order of start. A match can follow only a match of an earlier row whose end is followed by nothing but filler up to this match's start: that is, whose end's first non-filler position is this match's start.
   - Each match, once taken, goes into the bucket of that position. A match looks only at the bucket of its own start.
   - It keeps its row count, its first start and its predecessor, choosing as now the most rows and then the latest first start.
   - The chosen chain is rebuilt once from the predecessors. No chain is copied.
4. The bound. A match is looked at only by the matches that start at one position. Only rows whose number's match form is a prefix of the text there can match from a position: at a digit, at most four digit runs and the letter forms of the longest; at a letter, the one-letter numbers of that letter's case forms. So a small constant c bounds the matches per position, giving at most c·n matches and c²·n comparisons.

The result is the same block as before: the most rows, then the shortest, then the earliest. Two chains with equal row count and first start give the same result, because only the first start, the last end and the row count are used. The rest of the merge (bare-number lines, filler-only lines, blank runs) is one pass over the lines.

Measured in scratch, with a prototype of steps 1–3:
- the same block as the built search on 4,000 random small cases;
- 0.008 s on the 32,000-character version of the case above, which took the built search 5.2 s at 8,000 characters;
- 0.009 s when one row matches 8,000 times.

#### The reader contract and one emitter

**The reader.**
- A session makes its reader once, with `roles.page_reader(digest, unit="picture")`.
- Every request is `read(ordinal, png, mode, language=…, use_transcription=…)`, with `mode` the string `scan`, `mixed` or `describe`, and both keywords passed for every mode.
- The session no longer inspects the reader's signature. The contract's reader always takes both keywords and always offers `describe`. So the refusal `model_describe_unavailable` is removed, and so is the converter's fall-back to `mixed` when `describe` is not offered. `mixed` is used only by the test-only `--describe-mode mixed`.
- `requests` keeps its meaning. `invalid_mode` and `invalid_language` are among the reader's refusals before its counter, so they are not counted.

**One emitter.** Every `PAGE_MODEL_STARTED`, `PAGE_MODEL_ACCEPTED` and `PAGE_MODEL_REFUSED` line about a picture is written by one function, `visual_evidence.picture_event(event, outcome, **facts)`.
- `outcome` is `started`, `accepted` or `refused`. `picture_event` maps it to the block name and its importance (8, 9 and 8), so callers never write a block name. The three literals occur in `visual_evidence.py` only, and in PDF's own path, `converters/pdf_text.py`.
- It writes the function name `read_picture` and the keys of the one definition below, in its order.
- No other picture code writes these blocks. PDF's own page events are not picture events and stay as they are.
- Picture lines always carry `language`, written `none` when no code is sent. This differs from SPEC-013's wording for PDF, whose `PAGE_MODEL_STARTED` stays as it is.

**The traced wrapper.** `visual_evidence.read_picture(read, ordinal, png, event, *, mode, accept=None, language=None, use_transcription=True)` makes one request in any mode. `read_describe(read, ordinal, png, event, *, accept=None, language=None, use_transcription=True)` stays, as `read_picture` with `mode="describe"`, so a `describe` request still goes only through it. Its existing callers, `scenarios/check_describe_request.py` (SPEC-013 AC-9's driver) among them, keep working without passing `accept`.

**What `accept` returns.** `accept(answer)` returns the accepted reading: an object with a `text` string and, for `describe`, a `kind`. `characters` on `PAGE_MODEL_ACCEPTED` is `len(text)`.
- The image converter's `accept` returns its `VisualReading`, whose `text` is the accepted transcription or the rendered block.
- Without `accept`, the answer is accepted unchanged and returned. `characters` is the length of its `prose` for `describe`, and of its `text` for `scan` and `mixed`; `kind` is the answer's own `kind`.

In order, `read_picture`:
1. Writes `PAGE_MODEL_STARTED` with:
   - `picture` and `mode`;
   - `language`: the code sent, which is the argument, or the reader's default when the argument is none; `none` when there is neither;
   - `transcription`: for `describe`, `withheld` when the caller withholds it, `attached` when the reader holds a `scan` text for the ordinal, otherwise `absent`; for `scan` and `mixed`, `none`.
2. Calls `read`. A `ModelError` gives `PAGE_MODEL_REFUSED` and is raised again. The line has its code (a code outside `[a-z][a-z0-9_]{0,63}` is written `model_error`), `error_class`, and `child_end` and `transport_error` when the error carries them.
3. Calls `accept(answer)`: the caller's checks of the answer. For the image converter these are the checks `read_visual` makes today after the call: the evidence check, `_visual_answer`, the repetition rule, `check_structure`, `render_block` and the additions budget.
   - `accept` returns the accepted reading, or raises `ModelError` with the reason. A `PdfReadError` from these checks is raised again as `ModelError` with the same code.
   - A refusal gives `PAGE_MODEL_REFUSED`, as in step 2.
4. Any other exception, from `read` or from `accept`, gives one `PAGE_MODEL_REFUSED reason=unexpected_error`, with the exception's class name cut to 30 characters (the `code` form). It is raised again as `ModelError("unexpected_error")`, from the original. It is written once: `read_visual` turns any `ModelError` into a `VisualRefusal` and writes nothing more.
   - Such a reading is counted in `requests`, because `unexpected_error` is not one of the reader's refusals before its counter. When the exception came before the transport (inside the reader, or a provider call replaced in a test), `requests` exceeds the observed dispatches by the number of such readings. So the equality of `requests` with the observed dispatches (AC-5, AC-6, AC-25) is stated for runs without `unexpected_error`. AC-27 states the difference.
5. Otherwise, writes `PAGE_MODEL_ACCEPTED` and returns the reading. The line has `picture`, `mode`, `kind` for `describe`, `characters` and `reused=0`. `characters` is the accepted text's length (the rendered block, for `describe`).

A reading that makes no request also writes its line through `picture_event`:
- a reuse: outcome `accepted`, with `reused=1` and `kind` for `describe`;
- `visual_image_limit`: outcome `refused`.

`admit`'s refusals write no `PAGE_MODEL_*` line ("One line for many refused readings"). That includes the decode budget:
- `admit(unit, ordinal, mode, *, decoded=False)` also refuses with `model_budget` once the session has spent its 16 decodes and the caller says that it holds no decoded picture for this ordinal.
- `normalize_picture`'s own budget check stays as the enforcement. If it ever refuses, the session records that refusal as `model_budget` in the same tally, and no `PAGE_MODEL_*` line is written.

**One sample definition.** The three blocks are defined once, in `tests/fixtures/trace_samples/image.txt`, with the function name `read_picture`:
- `PAGE_MODEL_STARTED`: `picture`, `mode`, `language`, `transcription`;
- `PAGE_MODEL_ACCEPTED`: `picture`, `mode`, `kind?`, `characters`, `reused`;
- `PAGE_MODEL_REFUSED`: `picture`, `mode`, `reason`, `error_class`, `child_end?`, `transport_error?`.

`tests/fixtures/trace_samples/picture.txt` is removed, and `tests/test_describe_request.py` checks `read_describe`'s lines against those three lines of `image.txt`. The samples of DOCX and PPTX do not repeat these blocks; their checks read them from `image.txt`.

#### One line for many refused readings

- `admit` writes nothing. The session records each refusal it makes: the reason, the ordinal and the mode.
- After its readings, the caller calls `session.summarize(event)` once. It writes one `PICTURE_READINGS_REFUSED` line per reason, in the order of first refusal, with:
  - `reason`;
  - `readings`: the refusals with that reason;
  - `units`: the distinct ordinals with such a refusal;
  - `first_picture`: the smallest of those ordinals.

  With no refusal it writes nothing. The line is written with the caller's function name, and its definition joins `image.txt`.
- The image converter writes `PICTURE_FINISHED` only for a unit with at least one reading that passed `admit`. A unit whose two readings `admit` refused has its outcome in `stages.convert.pictures.readings` and in its body line, and is counted in the summary.
- Examples:
  - no page role, 3 units: `reason=model_not_configured readings=6 units=3 first_picture=1`, and no `PICTURE_FINISHED`;
  - AC-6's 17-page TIFF: `reason=model_budget readings=18 units=17 first_picture=1`, and `PICTURE_FINISHED` for pages 1–16;
  - AC-12's 2,000-page TIFF: `reason=model_budget readings=3984 units=2000 first_picture=1`, in place of about three lines per page.

#### Language

- The converter takes the transcription's code from `session.roles.visual_language`, never from the process environment. The converter's `roles` argument may be none, and the session then holds empty `ModelRoles()`, so the code is none. `ModelRoles.from_env` reads `MEMORY_OS_VISUAL_LANGUAGE` and refuses an unknown value at start-up with `invalid_model_config`, as today.
- A session checks `session.roles.visual_language` once, when it opens. A code outside the reader's list, which only roles built in code can carry, makes `admit` refuse every reading with `invalid_language`. Nothing is decoded or requested, and one `PICTURE_READINGS_REFUSED reason=invalid_language` line is written, not one refusal per request.
- The converter imports `language_hint` from `memory_os.language` directly. The fall-back for a missing module is removed: the module exists, and `model_roles.py` imports it.

#### An unexpected error on one unit

- An unexpected exception while one unit is read, from the reader or from the checks `accept` runs, refuses only that reading. Its reason is `unexpected_error`, written once with its error class (step 4 of the traced wrapper). The other readings and units go on, the note is made, and the unit's line names `unexpected_error`.
- A child answer whose header lacks a key the parent reads is `picture_malformed` with `error_class=ChildFailed`, as an unreadable answer is today, not an exception.
- Placement after acceptance (the merge, regrounding, escaping and assembling the body) is not caught per unit. `reverify` runs the same code, so a placement that fails while the note is built would fail again there. Such a failure stays the conversion's `unexpected_error`.

#### The child's memory limit

- Each decoder child may hold at most 4 GiB. The largest admitted picture peaks at 1,297 MB (measured; see "Bounded work").
- Before importing Pillow, the child sets `RLIMIT_AS`, soft and hard, to the limit. Where the OS accepts it, a failed allocation raises `MemoryError`, which is already `picture_limit` with `limit_kind=memory`. The child reports `memory_guard=rlimit`.
- Where `setrlimit` refuses it, the child starts a daemon thread instead and reports `memory_guard=watchdog`:
  - every 20 ms the thread reads the child's own peak resident size (`ru_maxrss`: bytes on macOS, KiB on Linux);
  - above the limit it ends the process with `os._exit(77)`;
  - the parent maps a child that ended with status 77 and no answer to `picture_limit`, with `limit_kind=memory` and `error_class=MemoryLimit`.
- Measured on macOS (arm64, Python 3.14):
  - `setrlimit` raises `ValueError` for `RLIMIT_AS` and `RLIMIT_DATA`, even with soft = hard = 2 GiB, and a 3,000 MB allocation then succeeds;
  - a thread ticking every 20 ms ran during Pillow's decode of an invented 8,000 × 6,000 PNG and its Lanczos resize, with at most 25 ms between ticks.
- The watchdog bounds a growing decode to the limit plus about one tick of growth. It has two limits:
  - It cannot stop a single allocation that the OS grants at once and that is touched at once.
  - It cannot tick during a long C call that holds the GIL. The measured decode and resize release it, but a decoder that does not keeps the watchdog waiting until the call returns. The time limit of the child (30 s or 60 s) still ends such a call.
- `memory_guard` is in the child's header, on `PictureInfo` and `NormalizedPicture`, and on the `PICTURE_INSPECTED` and `PICTURE_NORMALIZED` lines, which the converter writes.
- `visual_child.py` gains two test-only options, like `--rss`: `--memory-limit-mb=N` lowers the limit, and `--allocate-mb=N` allocates N MB in 64 MB steps, touching every page, before it decodes. The converter never passes them.

#### Mermaid labels

- The label table also encodes `$` as `#36;`, so no math (`$…$`, `$$…$$`) forms inside a label. Mermaid 11.4.1's reading of `#36;` was not measured here; AC-21's SVG render checks it.
- `validate_flowchart` accepts in a label only the entities `#quot;`, `#lt;`, `#gt;`, `#35;`, `#36;`, `#37;` and `#96;`, and characters other than `"`, `#`, `<`, `>`, `` ` ``, `%`, `$` and line breaks. A raw `%` or `$` is rejected.
- `check_structure` runs `validate_flowchart` on every rendered flowchart, beside the 32,000-character rule. A flowchart it rejects falls back to prose with `structure_invalid`. The renderer cannot produce one; the check guards the note against a renderer defect, and `reverify`, which runs `check_structure` again, decides the same.

#### Every key, form and reason is in the host vocabulary

`tests/fixtures/host_vocabulary.json` lists every trace key the picture route writes, with its form, and every reason it writes as `reason=`.

**Forms.** A new form `zero_one_none`, with the pattern `(?:0|1|none)` and the sample `none`. `declared_matches` takes it instead of `code`.

**Keys.**
- New, form `counter`: `nodes`, `edges`, `groups`, `callouts`, `values`, `dropped_nodes`, `dropped_edges`, `dropped_labels`, `dropped_callouts`, `dropped_values`, `legend_lines_merged`, `number_lines_merged`, `legend_rows_unmerged`, `merge_dropped_claims`, `merge_dropped_credits`, `readings` and `first_picture`.
- New, form `code`: `fallback` and `memory_guard`.
- Already listed with the right form, and still used: `picture`, `mode`, `language`, `transcription`, `kind`, `characters`, `reused`, `reason`, `error_class`, `child_end`, `transport_error`, `format`, `units`, `frames_ignored`, `captured`, `capture_invalid`, `exif_tags_dropped`, `decoder_warnings`, `decoder_stderr_bytes`, `duration_ms`, `width`, `height`, `bytes_count`, `steps`, `pixel_mode` (form `pixel_mode`), `stage` (form `stage`), `limit_kind`, `outcome`, `description`, `claims`, `credits`, `dropped_claims`, `dropped_credits`, `spans` and `reading_ranges`.

**Reasons.** `reasons` holds what can be a conversion's result reason; `trace_only_reasons` holds what is written only in the trace or in a unit's reading. A reason is in one list only.
- Already in `reasons`, and kept there:
  - `picture_unsupported`, `picture_limit`, `picture_malformed`, `image_reading_invalid`, `unexpected_error`, `empty_source`, `source_limit`, `source_changed`, `source_missing` and `source_unreadable`;
  - the unit reasons that other routes return: `model_not_configured`, `model_budget`, `model_timeout`, `model_unreachable`, `model_answer_invalid`, `source_not_authorized` and `invalid_language`.
- Moved from `reasons` to `trace_only_reasons`: `visual_unit_not_authorized` and `invalid_mode`.
- Added to `trace_only_reasons`: `visual_image_limit`, `invalid_page_answer`, `model_abstained`, `native_text_repeated`, `model_output_limit`, `structure_too_small`, `structure_invalid` and `model_error`. If the PDF route's change has already listed one of them in `reasons`, it stays there.
- Already trace-only: `invalid_path` and `invalid_digest`.
- No longer written: `model_describe_unavailable`, and `page_not_authorized` on the picture route.

**Error classes** are written as class names cut to 30 characters, the `code` form.

**The checks.**
- `trace_support.check` checks every line both against its sample line and against the vocabulary, on the line without its timestamp: `check_line` from `scenarios/host_vocabulary.py`, with labels allowed for identifiers, and every `reasons_of` value against both lists (or `-`).
- Every test that captures picture events with a function of its own, instead of the logger, turns each event into a line with `trace_support.as_line` and passes it to `trace_support.check`. `as_line` writes the sample's operation identifier and digest, which pass their forms.
- A module test checks each line of `image.txt`, with the `?` of optional keys removed, against the vocabulary in the same way.
- The static scan of `tests/test_host_vocabulary.py` adds `picture_event` and `event` to `TRACE_NAMES`. A call to `picture_event` names an outcome, not a block, so the scan reads its keyword arguments as trace keys without asking for a block literal; a call to `event` is read when it has one, like the other trace names.
- The host's own sets (`PipelineProcess.ts`, `PipelineResult.ts`) and the handling of `key?=value` in `Pipeline.test.ts` belong to the host round; see "Open questions".

#### Tests that cannot fail, and dead code

- A test that asserts `decoder_stderr_bytes >= 0` asserts the measured value instead: 0 for every clean fixture, and at least 1 for the corrupt LZW TIFF, whose decoder writes to file descriptor 2 ("Decoding happens in a child process").
- The session's signature inspection and the `language_hint` fall-back are removed, as above.

#### What else changes

- Mermaid's `$` changes the notes of diagrams whose labels hold it; they are made again with `again`.
- DOCX and PPTX read through `read_visual`, so they get string modes and the one emitter. They also call `admit` without a trace and `summarize` once, and they lose `can_describe`. Their specifications take this; the Orchestrator relays it.
- **Files.** Besides the stage-A files, this amendment changes:
  - `visual_evidence.py`: `normalize_describe_answer`, `read_picture`, `picture_event`, and `read_describe` on top of them;
  - `visual_structure.py`: `validate_structure_shape` refuses a CR in any string (today it passes `multiline=True` to `_valid_text` for `prose`, which lets CR through);
  - `model_roles.py`: the `describe` return, and the `page_reader` docstring that says `scan` and `mixed` log no mode;
  - `scenarios/check_describe_request.py`, SPEC-013 AC-9's driver: it calls `read_describe` without `accept` and keeps working; it changes only where its record names `picture.txt` or the old keys;
  - `docs/architecture/MAP.md`: the rows that cite `picture.txt` and `read_describe` (the `test_describe_request.py` and `visual_evidence.py` rows) name `image.txt`, `read_picture` and `picture_event`;
  - `tests/fixtures/host_vocabulary.json`; `tests/fixtures/trace_samples/image.txt`, with `picture.txt` removed; `tests/trace_support.py`; `tests/test_host_vocabulary.py`; `tests/markdown_escape_reference.py`; and the tests.
- **SPEC-013 AC-9 is run again** with its driver after this change, and passes. SPEC-013 itself needs no amendment.
- Prompts, schemas, budgets and egress rules do not change. `scan`, `mixed` and `describe` request bytes do not change.

### Stage B: registration

After SPEC-013 slices 2–4, the record is:
- `kind` `image`; no `signatures`; `hint` `image`; `inspect` is `inspect_picture` accepting; no `promote`; `lane` `document`;
- `media_type` as detected; `converter` `pillow`, written by `render_image_note`;
- `binding` `rederive` with reason `image_reading_invalid`; `span_keys` `picture`;
- `adapter` `fragments` for eligible standalone transcriptions;
- `describe_always` no; `failure_names_model` no; `egress_unit` `picture`;
- the reasons named in this specification, and the limits above.

The host entry is added in slice 5 if the maintainer agrees, otherwise as SPEC-013's fallback. It declares:
- the suffixes in the table and the hint;
- the header fields above;
- `convert.model`, and the `pictures` summary instead of `convert.pages`;
- the trace keys of the table.

When slice 4 lands, `read_visual` delegates to the shared service, and JPEG output is enabled as described above.

## Acceptance criteria

Stage A: AC-1 to AC-9, AC-12, AC-13, AC-21 to AC-29 and AC-14's stub part; AC-14's model part once the shared language task has landed; AC-15 to AC-20 once the describe request has its home (their stub parts before). Stage B: AC-10 and AC-11. The amendment of 2026-11-24 (review before integration) adds AC-22 to AC-29 and amends the trace of AC-1, AC-6, AC-7 and AC-12, AC-4's stderr count, AC-14's language source and AC-21's Mermaid lines.

### AC-1 · Every accepted format converts locally with its units, orientation and capture date

- **Verified by:** `scenarios/read_host_image.py` with no page role, on each generated fixture:
  - a JPEG with EXIF orientation 6 and a capture date with offset, plus the planted metadata of AC-2;
  - an MPO JPEG of two images;
  - a HEIC with the same EXIF, and a HEIC of two top-level images;
  - PNG, and AVIF and WebP, each also as a 5-frame animation;
  - a 3-page Group 4 TIFF and an LZW TIFF;
  - a 5-frame GIF and a 5-frame APNG;
  - BMP, a CMYK JPEG, a 16-bit gray PNG and an RGBA PNG.
- **Passes when:**
  - Each run exits 0 with `kind: image`, and `media_type` and `picture_format` as in the table (the MPO gives `image/jpeg`, `JPEG`, `frames_ignored: 1`).
  - `pictures` has 3 entries for the 3-page TIFF, 2 for the two-image HEIC, and 1 elsewhere; the animations have `frames_ignored: 4`.
  - The rotated JPEG reports 3024 × 4032.
  - JPEG and HEIC carry `captured_at: '2026-05-14T10:22:31+05:00'`.
  - Each header is byte-equal to the measured layout above.
  - Every unit's body line and `readings` entry name `model_not_configured`, and `pictures.requests` is 0.
- **Trace:**
  - `ROUTE_SELECTED kind=image`, then `PICTURE_INSPECTED`, then one `PICTURE_READINGS_REFUSED reason=model_not_configured readings=2N units=N first_picture=1` for N units, then `NOTE_RENDERED`, `SOURCE_CONFIRMED`, `FINISHED outcome=success` (amended 2026-11-24);
  - no `PICTURE_NORMALIZED`, no `PICTURE_FINISHED` and no `PAGE_MODEL_*`.

### AC-2 · Personal metadata stays out of the note, the log and every request

- **Verified by:** the AC-1 and AC-5 runs with `--observe`, on fixtures planted with invented values:
  - in EXIF: GPS, body serial, make, model, artist, user comment;
  - in a JPEG: a COM segment, an IPTC byline and an XMP `dc:creator`; the same XMP in the WebP and the HEIC;
  - PNG `tEXt` and `iTXt` Author;
  - TIFF Artist, ImageDescription and HostComputer;
  - a GIF comment.

  A module test lists the PNG chunks of `normalize_picture`'s output for every fixture.
- **Passes when:**
  - None of the planted strings appears in any Markdown, JSON, trace or observation.
  - The capture date appears in no trace.
  - Every normalized picture has only `IHDR`, `IDAT` and `IEND` chunks,.
  - The JPEG's `exif_tags_dropped` equals the planted EXIF tag count minus the tags read.
- **Trace:** `PICTURE_INSPECTED exif_tags_dropped=N`.

### AC-3 · Hostile and broken sources are refused with stable reasons, without requests and without stray output

- **Verified by:** the scenario on generated files, with the page role set to a loopback endpoint that counts requests:
  - a 20,000 × 20,000 PNG of about 380 KB, a 10,000 × 10,000 PNG (inside Pillow's warning band) and a 30,001 × 1 PNG;
  - a 2,001-page TIFF, and a 2-page TIFF whose second page header declares 60,000 × 60,000;
  - a PNG with a `zTXt` chunk over `MAX_TEXT_CHUNK`;
  - random bytes, ZIP bytes, an MP4 header, an EPS file, an SVG file and a truncated HEIC;
  - a 32-bit float TIFF and a LAB TIFF;
  - an empty file, a file over 50 MiB, and a digest that does not match.
- **Passes when:**
  - Each run exits 1 with this reason:
    - `picture_limit`: the three large PNGs and both TIFFs;
    - `picture_malformed`: the oversized text chunk;
    - `picture_unsupported`: random, ZIP, MP4, EPS, SVG, the truncated HEIC and both mode TIFFs;
    - and `empty_source`, `source_limit`, `source_changed` respectively.
  - The endpoint counts 0 requests, and there is no `PICTURE_NORMALIZED` event.
  - Each run ends in under 2 s.
  - Stderr holds only trace lines (every line matches the trace format), stdout only the JSON.
  - A module test that fails on any child process other than `visual_child.py` passes for the EPS file.
- **Trace:** `PICTURE_REFUSED stage=inspect reason=… limit_kind=…` where it applies, one `FAILED stage=… reason=…` with `error_class`, `FINISHED outcome=failed`; `decoder_warnings` ≥ 1 for the 10,000 × 10,000 PNG.

### AC-4 · Normalization is bounded and repeatable, and a broken unit is a named unread unit

- **Verified by:** a module test of `normalize_picture`, run in two separate processes, on:
  - the fixtures, and a 4,032 × 3,024 noise picture;
  - a 29,999 × 1 PNG;
  - a 16-bit PNG holding 0, 32,768 and 65,535;
  - a `PA` GIF with a transparent colour.

  Then `read_visual` is given a constructed 2,049 px PNG and a JPEG. Then the scenario, with a page role on a counting loopback stub, runs on a truncated JPEG and a corrupt LZW TIFF.
- **Passes when:**
  - Every output is a PNG of at most 4 MiB, 2,048 px on an edge and 4,000,000 px.
  - The 29,999 × 1 picture becomes 2,048 × 1.
  - The 16-bit values become 0, 128 and 255.
  - Transparent pixels become white.
  - The noise picture takes at least one size step.
  - Both processes give the same SHA-256 for every output.
  - The constructed pictures are refused with `visual_image_limit` and no request.
  - The truncated JPEG and the corrupt TIFF exit 0 as local notes whose unit is unread with `picture_malformed`, with 0 requests and stderr holding only trace lines.
  - `decoder_stderr_bytes` is 0 for every clean fixture's normalization and at least 1 on the corrupt LZW TIFF's refusal (amended 2026-11-24: a test of `>= 0` cannot fail).
- **Trace:** `PICTURE_NORMALIZED steps=N`; `PICTURE_REFUSED stage=normalize reason=picture_malformed`; `PAGE_MODEL_REFUSED reason=visual_image_limit`.

### AC-5 · The page model reads a scan, a scene, a graphic and a diagram

- **Verified by:** the scenario with `--observe`, with `MEMORY_OS_PAGE_MODEL` and `MEMORY_OS_PAGE_ENDPOINT` set to the OpenAI endpoint and a named model, run twice on four invented fixtures:
  - a 2-page TIFF scan whose second page carries the code `7341-KESTREL` only in pixels;
  - a rendered photo-like scene with no text, saved as HEIC: a house with a red roof, a tree and a sun over a gradient sky, with noise;
  - a graphic of three red circles over a blue band, as a PNG;
  - a PNG diagram with boxes `Intake` and `Archive` joined by an arrow from `Intake` to `Archive`.
- **Passes when:** in both runs:
  - The page-2 transcription contains `7341-KESTREL`.
  - The scene's transcription is refused with `model_abstained`, and its description names a house or a tree.
  - The graphic's description names red circles.
  - The diagram has a claim whose subject contains `Intake` and whose object contains `Archive`, or a description matching `Intake.{0,80}(→|->|to|into|towards).{0,40}Archive` (case-insensitive), or, in `describe` mode, a rendered edge from the node labelled `Intake` to the node labelled `Archive`.
  - Each picture costs at most 2 requests. Each observation has one PNG image part within limits, and text parts limited to the prompt (one of the three captured prompt digests) and, for `describe`, when the transcription was accepted, one transcription part whose SHA-256 equals that of the accepted transcription (trimmed and LF-normalized); with the transcription refused, no data part. `pictures.requests` equals the observed dispatches.
  - Every evidence range lies inside an accepted reading.

  A real photograph is not in the fixtures; whether real photos are described is measured on the owner's material only with his consent.
- **Trace:** `PAGE_MODEL_STARTED picture=N mode=scan|describe`, `PAGE_MODEL_ACCEPTED` or `PAGE_MODEL_REFUSED reason=model_abstained`, `PAGE_EVIDENCE_VALIDATED picture=N`, `PICTURE_FINISHED outcome=read`.

### AC-6 · Model failures and budgets leave a local note with named reasons

- **Verified by:** the scenario with `--observe` against loopback endpoints:
  - a closed port;
  - a stub that answers invalid JSON;
  - a stub whose `describe` answer is a `scene` whose prose repeats the transcription's 40-plus-character paragraph word for word;
  - an always-answering stub on a 17-page TIFF whose pages all differ (each carries its own page number in pixels).
- **Passes when:** every run exits 0 with a local note, and the result shows:
  - closed port: both readings `model_unreachable` in `readings`, the body line names it, and `requests` is 2, equal to the 2 observed dispatches with errors;
  - invalid JSON: both readings `model_answer_invalid`;
  - repetition: transcription and description both `accepted` (a standalone picture has no native text, as amended by R-1), and the body holds both;
  - 17-page TIFF: 16 observed dispatches and `requests` 16; pages 1–16 transcription `accepted`; page 17's transcription and all 17 descriptions `model_budget`; 16 `PICTURE_NORMALIZED` events.
- **Trace:** one `PAGE_MODEL_REFUSED reason=…` per reading refused after `admit`; for the 17-page TIFF, one `PICTURE_READINGS_REFUSED reason=model_budget readings=18 units=17 first_picture=1` and no `PAGE_MODEL_REFUSED reason=model_budget` (amended 2026-11-24).

### AC-7 · Restricted mode lets out only the listed pictures of the allowed source

- **Verified by:** the scenario with `--observe`, `MEMORY_OS_RESTRICT_MODEL_ACCESS=1`, the fixture TIFF's digest, `MEMORY_OS_ALLOWED_PAGES=1`, `MEMORY_OS_ALLOWED_MODEL` and the OpenAI page role, on the 2-page TIFF of AC-5. It is run again with another file's digest listed.
- **Passes when:**
  - Picture 2 is refused with `visual_unit_not_authorized` for both readings, is never decoded, and no dispatch carries it; picture 1 is read.
  - With the wrong digest, every reading is refused with `source_not_authorized`, nothing is decoded, and there are 0 dispatches.
- **Trace:** `PICTURE_READINGS_REFUSED reason=visual_unit_not_authorized readings=2 units=1 first_picture=2` (amended 2026-11-24; with the wrong digest, `reason=source_not_authorized readings=4 units=2 first_picture=1`); one `PICTURE_NORMALIZED`, for picture 1 only.

### AC-8 · Re-derivation reproduces the note and detects a change

- **Verified by:** `--reverify` on the AC-5 and AC-1 results; then on copies whose provenance reading, note body or header capture date has one character changed.
- **Passes when:**
  - The unchanged results give `verified`, with identical body and spans, no eligible span, reading ranges covering exactly the reading bytes, and 0 dispatches.
  - Each changed copy gives `image_reading_invalid`.
- **Trace:** `REVERIFIED outcome=verified|failed reason=…`.

### AC-9 · Stage A touches no shared file

- **Verified by:** `git diff --stat` of the format's change against the code before it; the module regressions and `scenarios/read_host_pdf.py` on its fictional PDF there.
- **Passes when:**
  - Only new files and `pyproject.toml` (Pillow and pillow-heif pinned) differ, plus the lockfile regenerated in that copy.
  - All existing regressions pass.
  - The PDF result's Markdown hash is unchanged.
- **Trace:** none beyond the existing ones.

### AC-12 · The largest admitted inputs stay within measured bounds

- **Verified by:** the scenario, with a page role on an always-answering loopback stub, on a 10,000 × 7,999 RGBA PNG and on a 2,000-page Group 4 TIFF of 1,000 × 1,400 pages whose pages all differ (each carries its own page number in pixels), and on a 2,000-page TIFF of identical pages. Peak memory is read from the child's `ru_maxrss`, which a test-only option of `visual_child.py` reports.
- **Passes when:**
  - The PNG normalizes in under 10 s with a child peak under 2 GB.
  - Each TIFF inspects in under 2 s, decodes exactly 16 units, and makes 16 dispatches; the identical-page TIFF reuses nothing.
- **Trace:** `PICTURE_INSPECTED units=2000 duration_ms=…`; 16 `PICTURE_NORMALIZED` events; for the distinct-page TIFF, one `PICTURE_READINGS_REFUSED reason=model_budget readings=3984 units=2000 first_picture=1` (amended 2026-11-24; AC-28 bounds the trace).

### AC-13 · A labelled diagram keeps its description, and only mostly repeated descriptions are refused

- **Verified by:**
  - The scenario with the real page model, run twice, on an invented PNG box-and-arrow diagram in Russian. It has 12 boxes, at least 6 labels of 40 or more characters (for example `Подготовка сводного отчёта для архива Талвика`), and arrows from each box to the next.
  - A module test of `read_visual` with a stub page role and the native text `P`, one paragraph of 120 characters, against three descriptions:
    - (a) 300 characters that quote `P` once;
    - (b) `P` and 40 further characters;
    - (c) `P` three times and nothing else.
  - The scenario on AC-5's 2-page text scan.
- **Passes when:**
  - In both diagram runs the transcription and the description are `accepted`, and the body holds `### Visual content (picture 1)`.
  - In both diagram runs the description names at least 3 of the long labels and has at least one claim or sentence linking two of them in arrow order (the AC-5 pattern, with the two labels, or in `describe` mode an edge between their nodes).
  - The module test accepts (a) and refuses (b) and (c) with `native_text_repeated`.
  - Each description of the text scan is refused with `model_abstained`, or has `kind` `text` (no block), or its rendered block holds fewer than half the characters of that page's transcription.
- **Trace:** `PAGE_MODEL_ACCEPTED picture=1 mode=describe`; for (b) and (c) `PAGE_MODEL_REFUSED reason=native_text_repeated`.

### AC-14 · A wordless drawing in a Cyrillic context is read in that language, and no code changes nothing

- **Verified by:**
  - A module test of `read_visual` and of the image converter with a stub page reader that records the `language` it is given. The setting is carried by the roles (`visual_language`), as amended 2026-11-24:
    - a standalone picture with no setting, whose transcription is Russian;
    - the same with the setting `kk`;
    - a picture whose transcription is refused, with the setting `ru`;
    - the first case again with `MEMORY_OS_VISUAL_LANGUAGE=en` in the process environment and no setting in the roles;
    - a 2-page TIFF with roles built in code carrying the unknown code `xx`.
  - Once the shared task has landed, the real page model, run twice, on an invented PNG drawing that holds only the letters `a`–`h`, `S`, `K` and `V`. It is read through `read_visual` with `language="ru"`, and through the DOCX specification's reader on an invented 3-paragraph Russian DOCX embedding it, when that reader exists.
  - The observer on AC-5's fixtures with no code.
- **Passes when:**
  - The stub records, for transcription and description:
    - no setting, Russian transcription: none, then `ru`;
    - setting `kk`: `kk`, then `ru`;
    - refused transcription, setting `ru`: `ru`, then `ru`;
    - environment `en`, no setting in the roles: none, then `ru` (the environment is not read by the converter).
  - With the code `xx`: no decode and no request; all 4 readings `invalid_language`; one `PICTURE_READINGS_REFUSED reason=invalid_language readings=4 units=2 first_picture=1`, and no `PAGE_MODEL_*` line.
  - In both real runs every accepted reading of the drawing has more Cyrillic than Latin letters, the letters `a`–`h`, `S`, `K`, `V` aside.
  - With no code, each observed `scan` request body is byte-identical to the one captured on the same fixture before this amendment, and no `describe` request carries a language sentence.
- **Trace:** `PAGE_MODEL_STARTED picture=N mode=… language=ru|kk|none`.

### AC-15 · A box-and-arrow diagram becomes a Mermaid flowchart of the drawn edges

- **Verified by:** the scenario with `--observe` and the real page model, twice, on an invented PNG diagram. It has 8 Russian-labelled boxes in 2 labelled groups and 9 arrows: one two-way, one labelled. The labels hold `"`, `#`, `<`, `>` and parentheses. Each run's Mermaid block is parsed with Mermaid 11.4.1, installed outside the repository, and checked by the module's validator of the emitted subset.
- **Passes when:**
  - `kind` is `diagram`.
  - At least 8 of the 9 drawn edges are present with the right direction, and at most 1 edge is not drawn.
  - Every node label occurs in the transcription.
  - The block parses with Mermaid and passes the validator.
  - Rendering the stored structure twice gives the same bytes, and `--reverify` gives `verified`.
- **Trace:** `PAGE_MODEL_ACCEPTED picture=1 mode=describe kind=diagram`, `PICTURE_STRUCTURE_VALIDATED … dropped_edges=N`.

### AC-16 · A callout illustration lists each part once, and marks numbers that are not drawn

- **Verified by:** the scenario, twice, on an invented line drawing with 12 numbered callouts and a printed legend of 14 items, whose items 13 and 14 are not drawn. It is run once more with `scenarios/read_host_image.py --describe-mode mixed`, a test-only option, for the size comparison.
- **Passes when:**
  - `kind` is `callouts`, and the table holds at least 12 of the 14 legend items with names as printed.
  - Items 13 and 14 are `no` under `Drawn`.
  - Each legend name occurs exactly once in the body, counted by the occurrence rule in the body's match form, outside the summary sentence, and not inside an occurrence of a longer legend name. No body line consists only of numbers of table rows, and `legend_rows_unmerged` is 0.
  - The body is smaller than the `mixed` run's body.
- **Trace:** `PICTURE_STRUCTURE_VALIDATED kind=callouts legend_lines_merged=N number_lines_merged=M`.

### AC-17 · A bar chart becomes a table of its printed values

- **Verified by:** the scenario, twice, on an invented bar chart with 5 categories and 2 series, values printed on the bars, and the unit `т`.
- **Passes when:**
  - `kind` is `chart`, and at least 9 of the 10 values are in the right cells.
  - No cell holds a value that is not printed.
  - The unit is in the series headers.
- **Trace:** `PICTURE_STRUCTURE_VALIDATED kind=chart values=N dropped_values=M`.

### AC-18 · A wordless scene and a failed structure become prose, and the fallback is visible

- **Verified by:**
  - The AC-5 scene, with the real model.
  - Module tests with a stub page role answering:
    - a diagram whose labels are absent from the transcription;
    - a callout list of one entry;
    - a chart without values;
    - a diagram that fails the check and has empty `prose` (`model_abstained`);
    - 64 nodes and 63 edges, whose labels hold every escaped character;
    - duplicate node ids (`structure_invalid`);
    - an answer outside the schema (`model_answer_invalid`);
    - `kind: text` with and without an accepted transcription (accepted with no block; `structure_too_small`);
    - a callout table whose merge removes the line of a transcription claim (`merge_dropped_claims=1`);
    - the same picture, transcription and code read twice in one session (`reused=1`, the same block);
    - the match-form cases: NFD against NFC, `Коленча-\nтый`, `северо-\nзапад`, a soft hyphen, NBSP, `−5` against `-5`, `12т` with the unit `т`, `и` inside `й`, `²`, and `12-\n5`, which is not joined;
    - a chart whose unit `т` is printed only inside its values (`12т`, `7т`): the unit is in the headers and both values are kept;
    - legend layouts, merged: `1 — Вал`, `- 1. Вал`, a Markdown table `| 1 | Вал |` with its delimiter row, two items on one line, an item wrapped over two lines;
    - kept as they are: a `---` rule line elsewhere in the transcription, separated from the legend by text; a prose sentence `Деталь 7 вал передаёт момент` outside the legend; a picture label `3 Клапан` before the legend line `3. Клапан` (the legend line is merged); a number line `12 80` where only 12 is a table row; a number line holding a dropped row's number;
    - a legend whose row 5 was dropped from the table, which breaks it into two candidate blocks: only the block with more rows is merged, and the other block's rows are counted in `legend_rows_unmerged`;
    - a number line of table numbers only, which is removed;
- **Passes when:**
  - The scene gives `kind` `scene` and a block of prose only.
  - Each stub case gives the outcome named beside it. The other structures fall back to prose with `structure_too_small`, and the counted drops equal the planted failures.
  - The match-form cases occur or fail as the rules above state: `и` does not occur inside `й`, `²` blocks a boundary, and the others occur.
  - Every merged layout is merged; every kept case stays byte-identical in the rendered transcription; the counts `legend_rows_unmerged`, `legend_lines_merged` and `number_lines_merged` equal the planted values.
  - The 64-node block passes the validator.
- **Trace:** `PICTURE_STRUCTURE_FALLBACK picture=1 kind=diagram reason=structure_too_small`.

### AC-19 · The opt-in leaves every existing request as it was, and the language code reaches only the free text

- **Verified by:**
  - The observer on AC-5's scan transcription, and a stub-role capture of PDF `scan` and `mixed` requests, each compared with captures taken before this amendment.
  - An invented diagram of 5 boxes with short Cyrillic labels, fewer than 40 letters in all, so its transcription gives no hint, with `MEMORY_OS_VISUAL_LANGUAGE=en`.
- **Passes when:**
  - The `scan` and `mixed` request bodies are byte-identical to the earlier captures, and `describe` requests come only from callers that select it.
  - The `describe` request carries the `en` sentence, the summary is in Latin script, and at least 4 of the 5 node labels are kept, in Cyrillic.
- **Trace:** `PAGE_MODEL_STARTED mode=describe language=en`.

### AC-20 · Note size is measured against today's prose

- **Verified by:** the AC-15 to AC-18 pictures and the AC-5 diagram, each run with the describe request and once with the `mixed` description.
- **Passes when:** the scenario record holds both bodies' byte sizes for all five pictures, and the callout picture's describe body is the smaller (AC-16).
- **Trace:** none beyond AC-15 to AC-18.

### AC-21 · Hostile readings stay inert text in the note

- **Verified by:** module tests and the scenario with a stub page role. The stub answers a 2-page TIFF; for each picture, the transcription and the `scene` prose and summary each hold every hostile line below:
  - a comment opener (`<!` then `--`) followed by ` x`, a comment closer (`--` then `>`), `<script>`, `&lt;`, ```` ``` ````, `~~~`, `# H`, `#tag`, `> [!note]`, `- item`, `1. item`, `---`, `===`;
  - `[a](http://e.example)`, `![i](x.png)`, `[[Wiki]]`, `[^1]: n`, `$$x$$`, `%%c%%`, `==hi==`, `^block`, `| a | b |`.

  A callout answer has names holding `|`, a comment opener and `]]`. A diagram answer has labels holding ```` ``` ````, `%%{init: {theme: dark}}%%`, `"`, `#quot;`, `$$x$$` and `50%` (the last two added 2026-11-24). Some hostile lines are indented by 4 spaces and by a tab. Module tests also give `validate_flowchart` blocks whose labels hold a raw `%` and a raw `$`, and run `check_structure` with `render_flowchart` replaced, in the test, by one that writes a raw `%` into a label. The note is parsed with `MarkdownIt("commonmark").enable("table")` (markdown-it-py 4.3.0, already pinned).
- **Passes when:**
  - The body has exactly the expected structure: the code-written headings and nothing else as headings; per callout picture one table with 3 columns and as many rows as callouts; per diagram one `fence` token with info `mermaid`.
  - It has no `html_block`, `html_inline`, `blockquote`, `bullet_list`, `ordered_list`, `hr`, `link`, `image`, `code_block`, `code_inline`, `em`, `strong`, `s` or other `fence` token.
  - Within reading ranges the raw body holds no unescaped `%%`, `==` or `[[`, no unescaped `#` at a line start or after whitespace followed by a non-space, non-`#` character (so `C#` is fine), and no unescaped `^` at a line start or after whitespace followed by a letter, digit or `-`.
  - Bare URLs are outside this claim: markdown-it's `commonmark` preset does not link them, and Obsidian shows them as links by design, hiding no text.
  - The second picture's heading and content are present and parsed after the first's.
  - Ordinary punctuation stays unescaped: a reading `Ящик 7, вес 50%.` is placed byte for byte.
  - Decoding (removing each backslash before ASCII punctuation, left to right), with line-start spaces and tabs removed from the comparison text as well:
    - each transcription range decodes to that picture's transcription after the legend merge;
    - each `scene` or fallback prose range decodes to the stored prose, and the summary line to the stored summary;
    - each table cell decodes to its checked value, whitespace-flattened;
    - each Mermaid label decodes, through Mermaid's entities, to its checked label.
  - Every published evidence quote equals its body slice `[start_byte, end_byte)` byte for byte, and decodes to the grounded unescaped quote, apart from removed indentation.
  - `markdown_escape.py`'s functions give the same output as SPEC-016's escaping on its own fixtures, apart from the four Obsidian rules and the two rules of "Amended 2026-11-24: two more shared rules".
  - The Mermaid block passes the module's validator and parses with Mermaid 11.4.1, and its labels decode to the checked labels.
  - Every `$` of a label is written `#36;` and every `%` `#37;`, and the block holds no raw `$` or `%`.
  - The diagram is also rendered to SVG with Mermaid 11.4.1, from the same install outside the repository. The `$$x$$` label's text node reads `$$x$$` as plain text, and the SVG holds no KaTeX element (no element of class `katex`).
  - The validator rejects both blocks with a raw `%` or `$`, and the replaced renderer's structure falls back to prose with `structure_invalid`.
  - `--reverify` gives `verified`.
- **Trace:** none beyond the existing events; `PICTURE_STRUCTURE_FALLBACK reason=structure_invalid` for the replaced renderer.

### AC-22 · A description with CR line breaks is stored LF-only and keeps its note

- **Verified by:**
  - A module test of the contract's reader with a stub page role, answering `describe` with `prose` `"first\r\nsecond\rthird"`, and with a CR in `summary`.
  - The scenario with a loopback stub page role on a one-picture PNG. The `scan` answer is `"Intro\r\nline two"`, with a claim whose quote is `line two`. The `describe` answer is a `scene` whose `prose` is `"first\r\nsecond\rthird"`.
  - `--reverify` on that result, and on a copy whose stored `structure.prose` has its line breaks written back as CR.
- **Passes when:**
  - The reader returns `prose` `"first\nsecond\nthird"`, and the CR in `summary` is refused with `model_answer_invalid`.
  - The scenario exits 0 with transcription and description `accepted`. The stored structure and the note hold no CR byte, and the claim is published with its escaped quote.
  - `--reverify` gives `verified`; the copy gives `image_reading_invalid`.
  - Before this amendment, the scenario fails with `unexpected_error`.
- **Trace:** `PAGE_MODEL_ACCEPTED picture=1 mode=describe kind=scene`, `FINISHED outcome=success`.

### AC-23 · Escaping treats CR and CR LF as line ends

- **Verified by:** `tests/test_markdown_escape.py`, on the cases of "Line endings" in the amendment of 2026-11-24, against both `markdown_escape.py` and `tests/markdown_escape_reference.py`; the map test; and the random comparison, whose alphabet holds CR.
- **Passes when:**
  - Every case gives its stated output, from the module and from the reference alike.
  - Each output parses with `MarkdownIt("commonmark").enable("table")` to no heading, list, quote, rule or code block, and the closing-run case keeps `Plan #` as heading text.
  - For every case and random text, `escaped[map[a]:map[b]]` is the escaped text of the source range `[a, b)`, and decoding gives the source apart from removed indentation.
  - Chunked and unchunked outputs are equal.
  - Before this amendment, `escape_block("a\r# H")` parses to a heading.
- **Trace:** none (pure code).

### AC-24 · The legend merge trims its text and runs in linear time

- **Verified by:**
  - The scenario with a stub page role on a one-picture PNG, run with two transcriptions: `"1 Вал\n2 Ось\n  tail note"` and `"intro note  \n1 Вал\n2 Ось"`. Each comes with a claim quoting its kept line (`tail note`, `intro note`) and a `callouts` answer with the rows `1 Вал` and `2 Ось`. `--reverify` runs on each result.
  - Module tests of `merge_legend` with a 200-row table (rows `k a`, for k from 1 to 200) on three transcriptions of 32,000 characters:
    - (a) `1 a 2 a … 200 a ` repeated;
    - (b) `1 a ` repeated;
    - (c) `a ` repeated, which has no match.
  - A comparison with a quadratic reference search written in the test (the search as first built), on 4,000 random small cases.
- **Passes when:**
  - Both scenario runs exit 0 with transcription and description `accepted` and the claim kept (`merge_dropped_claims=0`). The merged transcriptions are `tail note` and `intro note`, and `--reverify` gives `verified`. Before this amendment both runs fail with `unexpected_error`.
  - Each of (a), (b) and (c) merges in under 0.25 s. The search as built took 5.2 s on (a) at 8,000 characters.
  - The block found (start, end and rows) equals the reference's on every random case.
- **Trace:** `PICTURE_STRUCTURE_VALIDATED kind=callouts legend_lines_merged=2 merge_dropped_claims=0`.

### AC-25 · Picture readings keep the reader's contract and are traced by one emitter

- **Verified by:**
  - A module test that converts AC-5's 2-page TIFF scan with `ModelRoles` holding a loopback stub page role, through the contract's own `page_reader`, not a replacement. A spy records `page_reader`'s `unit` argument and the `mode` of each `read` call.
  - The same reader in restricted mode (`allowed_pages` holding 1 only), called directly for ordinal 2 with `scan`.
  - A static scan of `src/memory_os`.
  - The module tests of `read_describe` in `tests/test_describe_request.py`, checked against `image.txt`.
- **Passes when:**
  - `page_reader` is called once per conversion, with `unit="picture"`.
  - Every `mode` is a `str`: `scan` for the transcriptions, `describe` for the descriptions.
  - Both pictures have transcription and description `accepted`, and `requests` equals the stub's 4 dispatches. Before this amendment every transcription is refused with `invalid_mode`, and `requests` counts it.
  - The direct call is refused by the reader with `visual_unit_not_authorized`.
  - In `src/memory_os`, the literals `PAGE_MODEL_STARTED`, `PAGE_MODEL_ACCEPTED` and `PAGE_MODEL_REFUSED` occur only in `visual_evidence.py` (in `picture_event`) and in `converters/pdf_text.py`, PDF's own path. Every caller passes an outcome (`started`, `accepted` or `refused`), never a block name. Neither `model_describe_unavailable` nor `inspect.signature` occurs in `visual_input.py`.
  - SPEC-013 AC-9 is run again with its driver, `scenarios/check_describe_request.py`, which calls `read_describe` without `accept`, and passes.
  - Every picture `PAGE_MODEL_*` line has the function name `read_picture`. Each request has exactly one `PAGE_MODEL_STARTED`, followed by one `PAGE_MODEL_ACCEPTED` or `PAGE_MODEL_REFUSED` with the same `picture` and `mode`. Each `describe` start has `transcription=attached`.
  - `picture.txt` does not exist, and `image.txt` defines each of the three blocks once, with the keys of "One sample definition".
- **Trace:** `PAGE_MODEL_STARTED picture=1 mode=scan language=… transcription=none`, then `PAGE_MODEL_STARTED picture=1 mode=describe language=… transcription=attached` and `PAGE_MODEL_ACCEPTED picture=1 mode=describe kind=… characters=… reused=0`.

### AC-26 · Every key, form and reason the picture route writes is in the host vocabulary

- **Verified by:**
  - `tests/test_host_vocabulary.py`, the session collector of `tests/conftest.py`, and `trace_support.check` over every picture test's lines, including those a test captures with a function of its own.
  - A module test of each line of `image.txt`, with `?` removed, against the vocabulary.
  - A negative test: a line with an unlisted key, and a line whose `reason=` is an unlisted code, passed to `trace_support.check`.
  - `PICTURE_INSPECTED` lines with `declared_matches` `0`, `1` and `none`.
- **Passes when:**
  - Every check passes, and the negative test's two lines fail it.
  - The vocabulary holds the form `zero_one_none` and the keys and reasons of "Every key, form and reason is in the host vocabulary". `visual_unit_not_authorized` and `invalid_mode` are only in `trace_only_reasons`, and no reason is in both lists.
  - Before this amendment, the check of `image.txt` fails on the 16 structure keys, and `declared_matches=0` fails its form.
- **Trace:** none beyond the existing events.

### AC-27 · An unexpected error on one unit leaves only that unit's reading unread

- **Verified by:** module tests of the image converter on AC-5's 2-page TIFF with a stub page role, in which:
  - (a) the provider call for picture 2's `scan` raises `KeyError` inside the reader;
  - (b) `check_structure` raises `TypeError` for picture 1's `describe`;
  - (c) a test double of the child answers a normalization with a header that lacks `width`.
- **Passes when:**
  - (a) The conversion succeeds. Picture 1 is read, and picture 2's transcription is `unexpected_error`. There is exactly one `PAGE_MODEL_REFUSED picture=2 mode=scan reason=unexpected_error error_class=KeyError`, and no `FAILED` line. `requests` is 4 and the stub sees 3 dispatches: the refused reading is counted, and its exception came before the transport.
  - (b) Picture 1's description is `unexpected_error`, written once with `error_class=TypeError`; its transcription is kept, and picture 2 is read.
  - (c) That unit is unread with `picture_malformed` and `error_class=ChildFailed`, and the conversion succeeds.
  - Before this amendment, (a) succeeds only because every transcription is refused with `invalid_mode`, so the provider call is never made and no `KeyError` arises; (b) and (c) end the conversion with `unexpected_error`.
- **Trace:** `PAGE_MODEL_REFUSED reason=unexpected_error error_class=KeyError`, `PICTURE_REFUSED stage=normalize reason=picture_malformed error_class=ChildFailed`, `FINISHED outcome=success`.

### AC-28 · Readings refused before any request are logged once per reason

- **Verified by:** the scenario on:
  - (a) AC-1's 3-page TIFF with no page role;
  - (b) AC-6's 17-page TIFF with an always-answering stub;
  - (c) AC-7's restricted run;
  - (d) AC-12's 2,000-page TIFF of distinct pages;
  - (e) a module test of a session that has spent its 16 decodes, then puts to `admit` one ordinal it holds decoded and one it does not.
- **Passes when:**
  - (a) One `PICTURE_READINGS_REFUSED reason=model_not_configured readings=6 units=3 first_picture=1`, with no `PICTURE_FINISHED` and no `PAGE_MODEL_*`.
  - (b) One `reason=model_budget readings=18 units=17 first_picture=1`, 16 `PICTURE_FINISHED`, and no `PAGE_MODEL_REFUSED reason=model_budget`.
  - (c) One `reason=visual_unit_not_authorized readings=2 units=1 first_picture=2`.
  - (d) One `reason=model_budget readings=3984 units=2000 first_picture=1`, and stderr holds at most 120 trace lines.
  - (e) The decoded ordinal is admitted. The other is refused with `model_budget`, starts no child, and is counted in the session's `PICTURE_READINGS_REFUSED reason=model_budget` line; no `PAGE_MODEL_*` line is written for it.
  - In each run, `stages.convert.pictures.readings` still holds one entry per unit with its reasons, and each unread unit's body line names its reason.
- **Trace:** as above.

### AC-29 · A decoder child that grows past its memory limit is stopped and named

- **Verified by:** on macOS, and on Linux where a Linux machine is available (for example in CI):
  - a module test of `normalize_picture` on a small fixture through the child's test-only options: `--memory-limit-mb=512 --allocate-mb=2048`, and `--memory-limit-mb=512` alone;
  - `convert_picture` on a small fixture with a stub page role, at the default limit;
  - AC-12's 10,000 × 7,999 RGBA PNG, normalized at the default limit.
- **Passes when:**
  - With the allocation, the result is `picture_limit` with `limit_kind=memory`, within 10 s, and the calling process is unaffected.
  - Without it, the fixture normalizes.
  - `memory_guard` is `watchdog` on macOS and `rlimit` on Linux: on the `NormalizedPicture` that `normalize_picture` returns, and on the `PICTURE_INSPECTED` and `PICTURE_NORMALIZED` lines that `convert_picture` writes.
  - AC-12's largest PNG normalizes under the default 4 GiB limit on each OS where this criterion runs.
- **Trace:** `PICTURE_REFUSED stage=normalize reason=picture_limit limit_kind=memory`.

### AC-10 · A picture placed in a watched folder becomes the same note through Knowledge OS

- **Verified by:** `scenarios/check_watched_formats.py NEW_DIRECTORY image --run B` places the HEIC, TIFF and PNG in a watched folder with real page and text roles. For the no-role and reprocessing checks, use a separate new directory and run `scenarios/check_watched_formats.py NEW_DIRECTORY image docx pptx xlsx unsupported again --run A`. Each note is read through the service API and the host. The synthetic `tests/test_image_enrich.py` checks the outgoing text requests and exact published ranges, including a TIFF with only one permitted picture ordinal.
- **Passes when:**
  - Each note is final, and the host and service note hashes agree.
  - With no role, the note equals the stage-A note for the same bytes.
  - With roles, verified transcriptions preserved in the note produce a Brief and Contents. Source passages in text requests come only from the permitted transcription ranges. Without such text the description is skipped with `no_eligible_text` and the text endpoint receives 0 requests.
  - `again` on a no-role item reproduces its note hash.
  - The image reader's events follow `tests/fixtures/trace_samples/image.txt`, and the host drops 0 service lines across conversion and description.
- **Trace:** `CANDIDATE_SELECTED kind=image`, `RECEIPT_COMMITTED kind=image`, `READER_RETURNED outcome=done route=image`, `TEXT_NOTE_PACKAGED` or `DESCRIPTION_SKIPPED reason=no_eligible_text` with a configured text role.

### AC-11 · Admission by suffix and inspection keeps today's outcomes

- **Verified by:** watched placements:
  - a `.jpg` holding PDF bytes;
  - a `.png` holding UTF-8 text;
  - a `.heic` holding an MP4;
  - an `.mp4` recording;
  - a `.txt` holding PNG bytes.

  Then SPEC-013 AC-1 and AC-2 on the merged copy.
- **Passes when:**
  - The `.jpg` is converted as PDF.
  - The `.png` and the `.heic` are refused with `picture_unsupported`.
  - The `.mp4` takes the speech route, and the `.txt` keeps the text reason.
  - SPEC-013 AC-1 and AC-2 pass.
- **Trace:** `CANDIDATE_SELECTED kind=…` with the kind above, then the format's refusal event or `READER_RETURNED`.

## Scope of change

**Stage A may add:**
- `src/memory_os/visual_input.py`, `src/memory_os/visual_child.py`, `src/memory_os/visual_render.py`, `src/memory_os/markdown_escape.py` (shared with PPTX and the spreadsheet route; whichever format lands first adds it, the others merge onto it), `src/memory_os/converters/image.py` and `src/memory_os/image_reader.py`;
- `scenarios/read_host_image.py` (with its observer), `scenarios/image_fixtures.py` and the scenario record;
- module tests and `tests/fixtures/trace_samples/image.txt`;
- `Pillow==13.0.0` and `pillow-heif==1.8.1` in `pyproject.toml` (the lockfile is regenerated at merge, never merged by hand).

**Stage B adds:**
- the record line in `routes.py`'s list;
- the MAP rows;
- the host entry and its line;
- `scenarios/check_watched_formats.py`.

**Must not change in stage A:**
- `door*.py`, `routes.py`, `reader.py`, `model_roles.py`, `notes.py`, `provenance.py`, `visual_evidence.py` and `converters/pdf_*.py`;
- `section_*.py`, `text_*.py` and `speech/*`;
- `../server/*` and `MAP.md`;
- prompts, schemas, budgets and egress rules.

**Outside stage A:** the describe prompt, its schema and shape check, the opt-in and the per-request call with `use_transcription` and `language` land in `model_roles.py` through the contract owner's task (see Open questions); stage A builds only against them.

**The amendment of 2026-11-24 (review before integration) may also change** the shared files it names, because shared fixes are made once, in the images format's change:
- `visual_evidence.py` (`normalize_describe_answer`, `read_picture`, `picture_event`, `read_describe`) and `visual_structure.py` (`validate_structure_shape`);
- `model_roles.py` (the `describe` return and one docstring);
- `scenarios/check_describe_request.py` and `docs/architecture/MAP.md`, as "What else changes" names;
- `tests/fixtures/host_vocabulary.json`, `tests/fixtures/trace_samples/image.txt` (and the removal of `picture.txt`), `tests/trace_support.py`, `tests/test_host_vocabulary.py`, `tests/markdown_escape_reference.py` and the tests.

It must not change prompts, schemas, budgets, egress rules or the bytes of any request, nor `../server/*`.

**Must keep working:** the PDF, text and speech routes and their regressions; the existing model roles and environment variables; the restricted-mode rules for PDF.

## Open questions

- [non-blocking] **Dependency on the contract owner, for the describe request.** The `describe` mode's prompt, its schema and the caller's opt-in belong to the shared picture reading. Undecided:
  - whether they land in `model_roles.py` now, or in the shared visual service at slice 4;
  - how their digests are pinned;
  - when they land.

  That task also fixes the language sentence. The sentence, or the describe prompt, has to say that the language governs only `summary` and `prose`, and that labels, names and values are copied as written.

  Until then, the checker, the renderer and the legend merge are built and module-tested with stubs. AC-15 to AC-20 wait for their model parts. The Orchestrator relays it.

- [non-blocking] **Dependency on the shared language task.** SPEC-013's Architect ruled provisionally, and the ruling is under reading:
  - `language_hint` lives in a new `language.py`;
  - each `read` call of `page_reader`'s reader gains `language=None`;
  - a code appends one fixed sentence;
  - it lands with PDF before slice 1.

  SPEC-014 forwards the code and computes it as stated. Its rule proposal and its `kk` and `en` handling are that task's to fix. AC-14's model part waits for it, and its stub part does not. If the final ruling differs, only the forwarding line and AC-14 change here.
- [non-blocking] **For the Orchestrator, status.** The amendment changes built behaviour: R-1's repetition rule, `language` on `read_visual`, AC-6 and the new AC-13 and AC-14. By "Changing a ready specification" in `methodology/08-specification.md`, the Orchestrator sets `draft` and a Verifier reads the amended lines: the section "Amended after real files", the three edited lines it points from, AC-6, AC-13 and AC-14.

- [non-blocking] **For the owner, restricted runs (SPEC-013's question).** In a restricted private run, `MEMORY_OS_ALLOWED_PAGES` also selects which pictures of an image file, and which DOCX or PPTX pictures, may go to the page model, as picture ordinals. Recommendation: yes. It is one list, read per unit; it holds at most 16 numbers up to 9,999 (`model_roles.py`).
- [non-blocking] **For the owner, metadata kept.** The note keeps the capture date and offset. Location, camera make and model, serials and names are dropped and never sent. Recommendation: keep it so; location can be added later as an explicit setting.
- **Resolved 2026-11-25, standalone OCR eligibility.** The owner authorized the standalone transcription route described above. The decision covers standalone pictures and scans.
- [non-blocking] **For the owner, local recognition.** Apple Vision OCR (pyobjc) read 60 of 60 lines of an invented clean English page exactly, the same in two runs, in 0.5 s. The donor engine measured that it has no Kazakh and fails table and noisy scans (evidence about the donor only). Recommendation: not now. Add it later as one local reading route for PDF scans and pictures, when the customer's local mode is specified.
- [non-blocking] **Cost.** Two requests per picture means a file reads at most 16 transcriptions and, for short files, their descriptions. Recommendation: accept for the first release; the per-conversion budget is SPEC-013's.
- The owner's question on HEIC decoding was answered on 2026-11-23 ([Q-020](../archive/OWNER.md)): pillow-heif. It is removed from this list.
- [non-blocking] **Wording.** In the reuse key under "Arguments", `unit` means the unit's number, as in `normalize_picture(…, unit=…)`, not the unit name that `read_visual` takes; the Implementer takes that reading.
- Read 2026-11-23 by a Verifier (Opus), against the code of that day, with Pillow 13.0.0 and pillow-heif 1.8.1 measured on invented bytes in scratch. The reading raised 18 findings (9 blocking), and its confirmation found 1 more, which was blocking: reuse of identical pictures bypassed the decode bound. All 19 (10 blocking) were answered in the text and in DEC-014, and the answers were checked against the code and the measurements. The owner's answer to Q-020 closed the Architect's own blocking HEIC question. The confirmation left one label in AC-5 that the records check could not read; the Orchestrator corrected that label only (no change of meaning) and set the status to `ready` on 2026-11-23, as the Verifier stated it could be without another reading.
- Amendment read 2026-11-23 by a Verifier (Opus): the section "Amended after real files", the lines it points from, AC-6, AC-13, AC-14 and DEC-014's amendment, read against `pdf_text._visual_answer` (`pdf_text.py:186-205`) and the built `visual_input.read_visual`. It was corrected by 3 findings (1 blocking): the repetition rule now counts every occurrence without overlap, giving 40%, 75% and 360/362 for AC-13's cases (a), (b) and (c) (checked by computation). `PAGE_MODEL_STARTED` carries `language`. The code goes to each `read(…, language=None)` call, so one session keeps one budget. The language forwarding depends on SPEC-013's provisional ruling and was not judged here. Status set to `ready`.
- [non-blocking] **Filler-only lines.** Taken literally, step 5 of "The legend appears once" also removes a line with no token at all, because every token on it is then a table number. That is what removes the leftover `- ` and `|` around a merged block, so AC-18's `- 1. Вал` and table layouts merge. It also removes a filler-only line anywhere in the transcription, such as a `---` rule or a lone `*`. The Implementer takes the literal reading. The Architect may instead limit it to lines the block touched; either way the text is built once and `reverify` repeats it.
- Amendment "Amended for picture kinds (Q-024)" and DEC-018 read 2026-11-23 by a Verifier (Opus), once, against the built images converter (stage A plus R-1/R-2) and this repository's code. Mermaid 11.4.1 and the match rule were probed in scratch on invented strings. It was corrected by 19 findings, 10 of them blocking: the `read_visual` interface with `transcription`, AC-19's language path, the earlier criteria rewritten for `describe`, the match form, the single legend block, evidence after the merge, the stored structure re-checked by `reverify`, field limits with a reachable `structure_invalid`, `kind: text`, and the prose kept outside the legend. Every answer was checked in the text. The describe prompt, schema and per-request call remain the contract owner's dependency above. Status set to `ready`.
- Interface correction 2026-11-23, coordinated with SPEC-013's Verifier: `read_visual` takes `use_transcription` instead of `transcription`; the reader attaches its own last shape-valid `scan` text per ordinal to `describe`, and the caller can only withhold it; the reuse key uses that text's digest. The checker's input, the request content and the outcomes are unchanged, so the status stays `ready`.
- Amendment "Amended 2026-11-23: model text is placed inert" and AC-21 read 2026-11-23 by a Verifier (Opus), once. It was checked against the built images converter (as accepted after the real-file run: `_blocks`, `render_block`, `_cell`, `_label`), the PPTX converter's `markdown_escape.py`, SPEC-016's escaping and the evidence contract (`text_guide.py:160`). It was corrected by 5 findings, 1 of them blocking: the published quote is now the escaped body slice, as in PPTX. The non-blocking findings set AC-21's decoding by range kind, escaped chart header cells, added a fourth Obsidian rule for block ids (`^id`) and fixed AC-21's tag check. The escape set covers CommonMark, GFM tables and the Obsidian constructs. Decoding is exact apart from removed indentation. SPEC-016 still names three Obsidian rules; adopting the fourth is relayed by the Orchestrator. Status set to `ready`.
- Amended 2026-11-24 by the DOCX Architect, at the Orchestrator's ruling that the shared module's gaps found by SPEC-015's Verifier are fixed in the module now: the new section "Amended 2026-11-24: two more shared rules" (a heading's closing `#` run; `!` and `^` before, `(` and `:` after a U+FFFC stand-in), its test cases, and the AC-21 line naming the two rules. Measured in scratch on the module patched outside the repository. Status set to `draft` until one Verifier reading of that section and the AC-21 line.
- Amendment "Amended 2026-11-24: two more shared rules" and its AC-21 line read 2026-11-24 by a Verifier (Opus), once, against `markdown_escape.py` with the two rules applied in scratch. Every example in the section holds, and as heading text `Plan #`, `Plan ##`, `Plan # `, `C #` and `#` each keep their `#`. On 40,000 random texts without U+FFFC, the only added backslashes were before a closing `#` run, so the other formats change only on the stated inputs. Chunks of 8, 3 and 1 characters gave the same text and map as unchunked on 18,000 texts that include U+FFFC, `!`, `(` and `:`. The map gives a stand-in's backslashes to the character beside it, never to U+FFFC. Two non-blocking findings, for an in-place correction: in AC-21, the line about "two more shared rules" and the Mermaid line are run together on one line; and the safe-cut reason should say that the `#` run's look-ahead passes only `#`, space and tab, none of which is a cut neighbour. Status set to `ready`.
- Corrected in place 2026-11-24 by the Orchestrator: the image converter's own trace keys `mode` and `limit` are named `pixel_mode` and `limit_kind`, because the host's shared vocabulary already holds `mode` and `limit` with other value forms (lines of the trace table, the time/memory row and AC-6's trace line). Behaviour is unchanged; the status stays `ready`.
- [non-blocking] **For the host round (deferred by the Orchestrator).** The host's own sets in `apps/server/src/PipelineProcess.ts` (counters, codes, versions, forms) and `PipelineResult.ts` (`serviceReasons`) learn every key, form and reason this amendment adds to `host_vocabulary.json`, including the form `zero_one_none` and the moves to `trace_only_reasons`. `Pipeline.test.ts`'s `traceFacts` removes a trailing `?` from a key (`key?=value` in the samples); without that, its relay test fails once `image.txt` is in the sample folder. That round runs `pnpm check` and `pnpm test`. Until it lands, the host drops trace lines carrying the new keys; notes are unaffected.
- [non-blocking] **For the DOCX and PPTX specifications.** They read pictures through `read_visual`. They take string modes and the one emitter without change of their own, call `admit` without a trace and `session.summarize` once, and lose `can_describe`. Their samples do not repeat the three `PAGE_MODEL_*` blocks. The Orchestrator relays it.
- [non-blocking] **Occurrence search cost, measured and left as is.** `occurs` steps through every failed candidate in Python. Measured: a 200-row callout answer whose names are all `a`, over a transcription of 32,000 `a` characters, takes 1.1 s in `check_structure`; an 8 × 8 chart takes 0.11 s. `check_structure` runs about three times per unit, so 16 such units cost about 50 s, inside the 1,200 s conversion limit. This is linear in the transcription for each item and bounded by the schema's item counts, so it is not a blocker. A regular-expression search with the boundary rule as look-arounds would make it C-speed, if a later measurement asks for it.
- [non-blocking] **Not confirmed: `first` in `visual_child.py` as dead code.** The review named it. As read, `first` is assigned and then used for the unit orientation in both `inspect` and `normalize`. The Implementer removes it only if a reading of the code shows it unused.
- Amended 2026-11-24 by the images Architect, after the two-reviewer review before integration, at the Orchestrator's decisions on its findings: the new section "Amended 2026-11-24 (review before integration)"; inline lines in "`admit`", "Decoding happens in a child process", "How `read_visual` uses…", "`requests`", "Reading a picture source", the observer, the trace table, the sample paragraph, the language and Mermaid lines and `escape_block`'s line rule; the new criteria AC-22 to AC-29; and amended AC-1, AC-4, AC-6, AC-7, AC-12, AC-14 and AC-21. Measured in scratch on the built code with invented inputs, the shared modules changed only in memory. Status set to `draft` until one Verifier reading of that section, the inline lines it names and the new and amended criteria.
- Corrected 2026-11-24 by the images Architect, after the Verifier's reading of that amendment. The reading found 2 blocking and 11 non-blocking findings, and SPEC-013 needs no amendment. Each is answered in the text:
  - **B-1:** `accept` is optional. Without it the answer is accepted unchanged; `characters` comes from its `prose` (`describe`) or `text`, and `kind` from the answer. What `accept` returns is stated: a reading with a `text` string and, for `describe`, a `kind`. `scenarios/check_describe_request.py` and `MAP.md` are named in the files, and SPEC-013 AC-9 is run again (AC-25).
  - **B-2:** `picture_event(event, outcome, **facts)` takes `started`, `accepted` or `refused`, so the three block literals occur only in `visual_evidence.py` and PDF's `pdf_text.py` (AC-25).
  - **Non-blocking:**
    1. `visual_structure.py` is in the files.
    2. The reference's closing-`#` check ends a line at CR.
    3. AC-27(a)'s "before" sentence is corrected.
    4. `unexpected_error` is counted in `requests`; the dispatch equality holds for runs without it, and AC-27(a) states 4 against 3.
    5. `admit` refuses `model_budget` once the 16 decodes are spent for an undecoded ordinal; the summary covers it (AC-28(e)).
    6. `picture_event` and `event` join `TRACE_NAMES`.
    7. The watchdog's GIL limit is stated. AC-29 adds AC-12's largest PNG at the default limit and checks `memory_guard` where the converter writes it.
    8. AC-21 renders the diagram to SVG and checks for no KaTeX element.
    9. The language is read from `session.roles.visual_language`.
    10. "Pre-merge" and "before merge" become "before integration", and "the branch that owns the shared picture input" becomes "the images format's change".
    11. Picture lines always carry `language`, unlike SPEC-013's PDF wording.

  Status stays `draft` until the Verifier confirms the corrected lines.
- Amendment "Amended 2026-11-24 (review before integration)", the inline lines it names, AC-22 to AC-29 and the amended AC-1, AC-4, AC-6, AC-7, AC-12, AC-14 and AC-21 read 2026-11-24 by a Verifier (Opus), once, against the built code of the shared picture input, `model_roles.page_reader`, `visual_evidence.read_describe`, `scenarios/check_describe_request.py`, `tests/trace_support.py`, `tests/fixtures/host_vocabulary.json` and SPEC-013's describe block and AC-9. Measured in scratch on invented inputs: the CR patterns give every stated case, with an exact map, equal chunked output and paragraphs only on 3,000 random texts; the linear legend search gives the built search's block on 24,000 random cases (letter numbers, case variants and duplicate rows included) in 0.008 s at 32,000 characters; the boolean-mode defect reproduces (`invalid_mode`, `requests` 2 against 1 dispatch); `setrlimit` refuses `RLIMIT_AS` and `RLIMIT_DATA` on macOS arm64. It was corrected by 13 findings, 2 of them blocking: `read_describe`'s `accept` and what it returns (SPEC-013 AC-9's driver keeps working and is run again), and a single emitter that takes an outcome instead of a block name. The confirmation read the corrected lines only. SPEC-013 needs no amendment. Two non-blocking notes stay for the Implementer: `admit`'s `decoded=True` also covers an ordinal whose decode the caller holds as a refusal, so that unit keeps its own reason; a DOCX or PPTX picture that could be reused after the 16 decodes are spent is refused with `model_budget`, which is accepted as safe. Line 731's "AC-21's SVG render checks it" now means AC-21's SVG render. Status set to `ready`.
- 2026-11-25 · Independent Verifier reviewed the standalone OCR amendment, the image authorization path, the compact header and its regression fixtures. The image-specific serializer preserves multiline conversion evidence in one physical YAML line. The TIFF fixture retains both pictures in the recovered body and checks that only the permitted ordinal supplies text requests and guide evidence. Specification ready. Live acceptance is recorded separately.

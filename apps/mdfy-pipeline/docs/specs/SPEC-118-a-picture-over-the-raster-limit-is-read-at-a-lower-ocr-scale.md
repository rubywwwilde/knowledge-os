---
id: SPEC-118
title: A picture over the image route's raster limit is read at a lower OCR scale, not held
roadmap: R-05
status: ready
created: 2026-12-15
updated: 2026-12-15
---

## What we build

**Why.** A person drops a phone photo of a printed page, a phone screenshot, a scanned page saved as a picture or a
multi-page TIFF from a scanner into a watched folder. Under the product's profile the pipeline gives it no note at all:
the log says `UNIT_FAILED stage=scope reason=docling_held docling_reason=comparison_image_raster_limit` (or, for a
TIFF of pages that would each fit, `comparison_image_aggregate_limit`). Measured on 2026-12-15 on the current tree with
the pinned Docling 2.99.0 and Granite Docling V2 500M, no models: an invented 1000 × 1300 picture is read (Granite, 4
of 4 words), and an invented 1224 × 1584 scan, a 1179 × 2556 screenshot, a 4032 × 3024 photo, a blank 3024 × 4032
photo and a five-page TIFF of 1224 × 1584 scans are all held with no note. These are the ordinary sizes of a phone's
camera and screen and of a scanner. Without the profile the same pictures take the earlier route (`DOCLING_FALLBACK`),
which reads them only through a configured page model; Granite never sees them (SPEC-115, Amendment 3, "A known limit:
larger pictures never reach Granite"; DEC-102, "The known limit").

What holds it (facts of 2026-12-15, read in the code and in the pinned Docling 2.99.0):

- `visual.normalize_picture` brings every picture unit to a **frame**: a PNG of at most 2,048 px on its long edge and
  4,000,000 pixels (`MAX_EDGE`, `MAX_OUT_PIXELS` in `visual_child.py`). Docling, Granite and the page model all read
  this frame.
- `raster_bytes` (`converters/docling_image_trial.py`), run by the host in `stage_frames` and again by the worker in
  `extract_png`, charges the frame's renders at scales 1, 2 and 3 and holds it when one passes `RASTER_EDGE` (5,200 px
  on an edge) or `RASTER_AREA` (16,000,000 pixels). At scale 3 that holds every frame over 1,733 px on an edge or
  about 1.78 million pixels. `stage_frames` also adds the charges of all the file's frames and holds the file when the
  sum passes `RASTER_BYTES` (300,000,000 bytes), though each frame is read by its own worker process, one after
  another (`read_worker` per frame, `workers_at_once=1`).
- The three scales are the worker's own renders, not only a budget. In Docling's image pipeline, scale 1 is the page
  image the layout model reads; scale 2 is `images_scale` of the worker's `pdf_options` (the picture crops; the table
  model also renders at 2); scale 3 is the OCR. Docling's RapidOCR model sets its scale to 3 in its constructor (no
  option sets it), renders the whole picture at that scale (a picture is all bitmap, so the OCR region is the whole
  page) by resizing the frame to `round(side × scale)` on each side, and divides the boxes it finds by the same scale.
  That render is not cached; nothing else reads it.
- The OCR does not read that enlargement as it is. RapidOCR 3.10.0, inside the pinned runtime, first reduces any input
  whose long side passes 2,000 px to about 2,000 px (1,984, a multiple of 32; its `max_side_len`, which neither Docling
  nor the worker sets), and detects and recognises text on that. Every frame this specification touches has a long side
  of at least 1,334 px and an OCR scale of at least 2, so its render passes 2,000 px and the OCR reads it at about
  2,000 px on its long side, whatever its scale. Measured: four of the pictures below read at scale 1 and at the scales
  of part 1 gave the same words, and the same lines but one (the screenshot: 125 of 135 at scale 1, 124 at its scale).
- Granite reads the frame's PNG, not the worker's page image, reduced to 2.1 million pixels when larger
  (`GRANITE_MAX_PIXELS`), and its boxes come back through `picture_locator` and `pixel_box` to the frame and to the
  picture's own pixels.

So the limit holds pictures for a render the OCR reduces again, and multi-page files for memory never used at once.
The frame itself fits: at scale 2 every frame `normalize_picture` can produce stays within the limit (2,048 × 2 =
4,096 px ≤ 5,200; 4,000,000 × 4 = 16,000,000). A file of several frames that passes the route's other limits (more
than 16 frames, more than 16 MiB of staged frames, or the attempt's time) is also held with no note today; part 6
reads the frames that fit and names the rest, by the product session's decision.

**The idea in one example.** A 12 MP photo, 4032 × 3024, becomes a frame of 2048 × 1536 as today. Instead of being
held, the worker's OCR renders it at scale 2.254 (4616 × 3462 px, within the limit) in place of 3; RapidOCR reduces
that to about 2,000 px wide, as it reduces every such picture today, and reads it. The layout model still reads the
frame at scale 1 and the picture crops are still taken at 2. The note is the photo's note, with its boxes in the
photo's own pixels as today, and Granite reads the frame as it reads any picture in which the OCR found text.

Measured on 2026-12-15, no spend, with the guarded worker of the pinned Docling 2.99.0 and Granite Docling V2 500M on
invented pictures through `door_steps.convert` with the profile (T-159's Evidence has every figure; the screenshot was
measured at 2.539, the scale before part 1.1's edge rule, which gives it 2.531; both renders pass 2,000 px, so the OCR
reads the same). Words: the share of the invented words the note returns; lines: the invented lines it returns exactly.

| Picture (frame) | This design: OCR at a lower scale | Frame shrunk to fit scale 3 | OCR's 2,000 px cap lifted |
|---|---|---|---|
| scan 1224 × 1584, 10–11 pt (1224 × 1584, scale 2.872) | words 0.998, lines 31/32 | 0.998, 31/32 | 1.000, 32/32 |
| screenshot 1179 × 2556, 15–17 px text (944 × 2048, 2.531) | 0.990, 124/135 | 0.972, 124/135 | 0.998, 133/135 |
| photo 4032 × 3024 of an A4 page, 8–10 pt (2048 × 1536, 2.254) | 0.995, 34/37 | 0.998, 36/37 | 0.998, 36/37 |
| the same photo, 7 pt | 0.991, 7/10 | 0.914, 3/10 | 1.000, 10/10 |
| the same photo, 6 pt | 0.620, 0/10 | 0.200, 0/10 | 0.957, 4/10 |
| Kazakh A4 scan 1654 × 2339, 9–11 pt (1448 × 2048, 2.322) | 0.765, 5/20 | 0.774, 7/20 | 0.739, 4/20 |
| the door's whole convert time per picture, Granite off | 5.7–8.2 s | 5.5–8.4 s | 6.6–9.2 s |
| the worker's peak memory | 2,039–2,165 MiB | 2,004–2,129 MiB | 3,255–4,743 MiB |

With Granite on (SPEC-115's rule, part 5), both of the first two ways give the same: the scan 1.000 (32/32), the
screenshot 0.999 (134/135), the photo 0.949 (20/37) and 0.951 (22/37); Granite took 6.3 to 11.8 s per picture at a
peak of 1,909 to 2,358 MiB. The Kazakh scan kept its OCR text in both (`kept_ocr=1`); the OCR's Kazakh errors are
letters (қ read as к, ә as э, ұ as у), the same at every size.

**Alternatives.**

- The OCR at a lower scale for each frame (chosen). It keeps every pixel of the frame for the OCR, Granite and the page
  model, needs no new frame or mapping, and leaves every picture that reads today as it is (its scale stays 3). Its
  cost: the worker sets one attribute of Docling's OCR model, which Docling offers no option for (part 2).
- Shrinking the frame to fit scale 3 (the first probe of this defect). It changes only the host, but it throws away
  source pixels: a 4:3 frame goes from 2048 to 1539 px wide, a tall one from 2048 to 1733 px high. Equal on print of
  8 pt and more, it loses a point size of small print (7 pt: 0.914 of words against 0.991), and Granite and the page
  model would read the smaller frame too, unless the worker got a second frame with its own pixel binding and mapping.
- Lifting RapidOCR's 2,000 px cap for pictures. It reads small print and dense screenshots best, but at 1.5 to 2.2
  times the worker's memory and 6 to 23 % more time, and it changes the OCR of every picture that reads today. The
  product session deferred it (T-161, "Deferred findings of R-05").
- Shrinking the frame when even scale 1 does not fit, as the product session's direction allowed: no frame that
  `normalize_picture` produces needs it (the lowest scale part 1 gives is 2), so nothing is built for it; a test pins
  the bounds instead (part 1.4).

### Terms

- **Frame**: the normalized PNG of one picture unit, as `normalize_picture` makes it today.
- **OCR scale**: the scale at which Docling's OCR renders the frame before RapidOCR reduces and reads it. It is a
  whole number of thousandths, `k / 1000`.
- **Raster limit**: `RASTER_EDGE`, `RASTER_AREA` and `RASTER_BYTES` as `raster_bytes` applies them.

### Part 1 · The OCR scale of a frame

1. One function in `docling_image_trial.py`, which the host and the worker both run from the same file as they run
   `raster_bytes` today, gives a frame's OCR scale from its width and height:
   - 3 when its render at 3 fits the raster limit (3 × side is a whole number, so nothing more is needed);
   - otherwise the largest `k` below 3,000 for which both of these hold:
     - the render fits: `ceil(side × k / 1000)`, computed in whole numbers as `(side × k + 999) // 1000`, stays within
       `RASTER_EDGE` on each side and the product of the two within `RASTER_AREA`;
     - no box can pass the frame's edge: on each side, `round(side × s) / s ≤ side` with `s = k / 1000`, computed in
       floating point as the worker computes it. Docling's image backend renders `round(side × s)` pixels, RapidOCR
       clips its boxes to that render, and Docling divides them by `s`, so a box touching the render's right or
       bottom edge comes back at `round(side × s) / s`. When `side × s` rounds up, that passes the frame's side, and
       `pixel_box` then refuses the item and the worker fails with no note (reading 1, finding B1; reproduced on a
       1734 × 15 strip of text at 2.998).

   Examples: 2048 × 1536 gives 2.254, 944 × 2048 gives 2.531 (2.539 without the edge rule), 1224 × 1584 gives 2.872,
   1448 × 2048 gives 2.322, 1734 × 15 gives 2.966, 2000 × 2000 and 2048 × 1953 give 2, 1733 × 15 and 1000 × 1300 give
   3. Clamping the boxes in the worker was the other way: it was not chosen because it changes the boxes the OCR found
   and would hide, at every scale, a box out of the frame that `pixel_box` exists to refuse, while the edge rule costs
   at most a few thousandths of scale.
2. `raster_bytes` charges the frame at scales 1, 2 and its OCR scale, each side counted as in 1.1, with the same bounds
   and the same per-unit bytes (each scale's pixels × 4 bytes × 2).
3. Each frame's own charge must stay within `RASTER_BYTES`; the file's sum is no longer a bound (part 6).
4. A frame that does not fit at scale 2, or whose OCR scale would be below 2, is refused by `raster_bytes`
   (`comparison_image_raster_limit`) and, in a file, not read while the others are (part 6.1). No frame of
   `normalize_picture` is: a test pins that `MAX_EDGE × 2 ≤ RASTER_EDGE`, `MAX_OUT_PIXELS × 4 ≤
   RASTER_AREA` and that the largest frame's per-unit charge (288,000,000 bytes at 2000 × 2000) is within
   `RASTER_BYTES`, so a later change of either module's bounds fails a test instead of holding pictures. Over 70,554
   sampled frame sizes above the old limit, every one gets a scale of at least 2 and no box can pass its edge. No
   picture is shrunk by this specification.
5. A frame whose OCR scale is 3 is read as today: the worker sets nothing, and a picture within the old limit whose
   frame has text gets today's note, byte for byte (part 4 changes only a frame with no text).

### Part 2 · The worker reads at that scale

1. The worker (`extract_png`, in the guarded Docling worker as today; its command line, `PINS`, `LAYOUT_OCR` and the
   options of `pdf_options` do not change) computes the OCR scale from the size in the PNG's header. When it is below
   3, after the `PINS` and `LAYOUT_OCR` check and before converting, it:
   - builds the image pipeline with `DocumentConverter.initialize_pipeline(InputFormat.IMAGE)` (public);
   - reads the built pipeline from `converter.initialized_pipelines` (a public attribute) and checks that there is
     exactly one, of Docling's class `StandardPdfPipeline`, whose `ocr_model` is Docling's `RapidOcrModel` with a
     `scale` of 3;
   - sets that model's `scale` to the OCR scale.

   Docling 2.99.0 keeps the scale only there: its RapidOCR model sets it to 3 in its constructor, renders with it and
   divides its boxes by it, and each conversion's OCR stage uses the pipeline's `ocr_model`. `convert` reuses that
   pipeline as long as the pipeline options are unchanged, which they are: the worker builds them once and does not
   change them afterwards. If a check fails, the worker fails `image-ocr-scale-unavailable` before converting (the host
   logs `docling_reason=docling_image_ocr_scale_unavailable`). The `PINS` check already refuses any other Docling, so
   this check guards against a change inside the pinned runtime, not a new version. The worker is one process per
   frame, so the setting never reaches another frame.
2. The layout model (scale 1), `images_scale` (2), the table model (2) and RapidOCR's own settings, its 2,000 px cap
   included (deferred, T-161), do not change.
3. The worker's reply gains `metrics.ocr_scale_milli`, the OCR scale it used in thousandths as a whole number (3000
   when it set nothing). The host checks it against its own value for the frame; a difference ends the attempt
   `comparison_image_binding_invalid`, as a difference of the frame's size does today.
4. No box is mapped anew. Docling divides the OCR's boxes by the same scale, and by part 1.1 a box ends at most at the
   frame's edge, so the worker's items are in the frame's pixels as today, and `unit_items` and `pixel_box` give each
   item's `normalized_box` in the frame and its `displayed_box` in the picture's own pixels as today. Granite reads the
   frame as today (`picture_locator`, `pixel_box`). Measured: the boxes of the same text read at scales 2.254 to
   2.872 and from a shrunk frame at scale 3 agree within 2 to 8 px in the picture's own pixels; the 1734 × 15 strip
   whose text touches its right and bottom edges fails the worker at 2.998 (`docling_worker_valueerror`) and reads at
   2.966, its box ending on the strip's edges.

### Part 3 · What is logged and kept

- `PICTURE_OCR_SCALED` (importance 8), once per file in which at least one frame's OCR scale is below 3, after
  `DOCLING_IMAGE_PREFLIGHT`: `pictures` (how many frames), `smallest_scale` (the smallest OCR scale of the file, with
  three decimals, such as `2.000` or `2.254`) and `largest_side_px` (the largest long side of those frames, in the
  frame's pixels).
- The vocabulary (`tests/fixtures/host_vocabulary.json`) gains the key `smallest_scale` with a new form, `ocr_scale`
  (pattern `[12]\.\d{3}`, sample `2.254`), and the key `largest_side_px` as a `counter`; `pictures` is already a
  counter. The server (`apps/server/src/PipelineProcess.ts`) relays them the same way: `largest_side_px` in its
  counters, `smallest_scale` in its key forms as `/^[12]\.\d{3}$/`. The tests' collector refuses an unknown key.
- The receipt's `image.pixels[n]` gains `ocr_scale` (a JSON number, `k / 1000`) for each frame read below 3; a frame
  read at 3 has no such key, so today's receipts keep their shape. `DOCLING_IMAGE_PREFLIGHT`'s `raster_bytes` keeps its
  meaning, the sum of the frames' charges of part 1.2, now a fact and no longer a bound.
- Part 6.8 adds `PICTURE_FRAMES_NOT_READ` and the receipt's `image.limits` for frames a limit left unread.
- Nothing in the note's text changes for a frame whose text was read.

### Part 4 · A picture with no text says so

Today, on the image route, a frame for which nothing was added but its heading gets the line "Picture N not read:
<reason>." in its note, where the reason is the page job's (`model_not_configured` when no page model is set up), and
`note_unread_pictures` counts every frame no page-model reading accepted by that reason; a frame whose only item is a
layout region ("Figure in picture N", such as a photo of a scene) gets no such line. A blank photo, once this
specification lets it through, gets "Picture 1 not read: model_not_configured." That line names a code and does not
say that the picture has no text. This part applies SPEC-117 part 4's rule (the product session's answer to its open
question 1: one rule for every scan from which nothing was read) to pictures.

1. **No text.** A frame the worker read has no text when its section, as finally composed, holds no item of `origin`
   `ocr` or `granite` (no paragraph and no table read from it) and no accepted page-model reading (`scan` or
   `describe`). A layout region is not text. "As finally composed" is the section `compose` gives last: after Granite,
   and after the second `compose(local={})` when Granite's reply is refused. So the test does not depend on what
   Granite admits (`ocr_cells ≥ 1`, which can hold for a frame with no OCR item): a frame Granite read has text, and a
   frame whose Granite reading was dropped is judged on what is left.
2. Such a frame gets, after its other items, the unread line "No text could be read from picture N."; it replaces
   today's "Picture N not read: <reason>." for that frame. A frame read below scale 3 says nothing more, since the
   frame itself was not reduced.
3. **One count, from the final sections.** `note_unread_pictures` moves out of `read_units`, where it runs today before
   Granite, to one point after the last `compose`, as SPEC-117 part 4.2 moved `note_unread_crops`. There it counts each
   frame the worker read once: a frame with no text as `no_ocr`, in place of the page job's reason, also when that
   reason is `model_abstained` (not counted today, as it is in `not_run.NOT_DUE`); a frame with text as today. The
   convert stage's `jobs_not_run` and `MODEL_JOB_NOT_RUN` then say `no_ocr` for it, and the web app's row and the line
   under the note say that no text was recognised (SPEC-111's words for `no_ocr`). A page model's refusal for such a
   frame is then no longer in the count or in `MODEL_JOB_NOT_RUN`; it stays in `PICTURE_READINGS_REFUSED` and in the
   receipt's `image.visual`. A frame a limit left unread is counted by part 6, never here.
4. A frame with text keeps today's line (none), count and reason (the page job's, when no page model read it). A unit
   the normalizer refused (`unread`, such as `picture_malformed`) keeps today's line and reason. A picture with no
   other text is skipped by the description as today (`no_eligible_text`).

### Part 5 · Phone photos reach Granite

The product session decided on 2026-12-15: SPEC-115's rule stays as it is, so a picture this specification lets
through and in which the OCR found text is read by Granite, photos included. Today such a photo gets no note, so its
reading is a gain. Measured on the photographed page: Granite returns 0.949 of the words (20 of 37 lines) against 0.995
(34 of 37) from the OCR alone, and on small print 0.752 of the words at 7 pt against 0.991; on the scan and the
screenshot Granite reads as well or better (the screenshot 0.999 against 0.990). Sending photos to the OCR and
screenshots to Granite belongs to the owner's question on phone photos after the volume run (DEC-102, "The known
limit"), not to this specification. The Kazakh rule of SPEC-115 keeps the OCR text of a Kazakh-bearing picture
(measured: `kept_ocr=1`).

### Part 6 · A picture with several frames is read frame by frame, and what a limit leaves out is named

The product session decided on 2026-12-15: a scanned file never ends with no note. This is the same rule as SPEC-117's
"text not read", and as nothing failing silently. For a file with several frames that passes a limit, the route reads
the frames that fit, in order, publishes the note with them, and says in the note and in the receipt which frames were
not read and why. The limits themselves stay.

1. **The raster charge is per frame.** `stage_frames` checks each frame's own charge against `RASTER_BYTES` (part 1.3)
   and no longer adds the charges of the file's frames. The frames are read one after another, each by its own worker
   process that ends before the next starts, so the sum bounded no memory used at once. Measured: a TIFF of 16 scans
   of 1224 × 1584 charged 3,288,560,640 bytes in sum and 205,535,040 per frame; the worker's peak was 2,151 MiB per
   frame, as for one picture. A frame whose own charge does not fit (none that `normalize_picture` makes, part 1.4) is
   not read and is shown as a unit the normalizer refused is today: "Picture N not read: picture_limit.", with
   `picture_limit` in the receipt's `image.unread` (a picture over a size limit, not counted, as today).
2. **Three limits stop the reading, in the frames' order.** Each frame is read by at most one of them, and every frame
   after the first one a limit stops is not read either:
   - **frame limit**: `UNIT_LIMIT`, 16 frames. Frames 17 and after are not staged and not read.
   - **size limit**: `STAGING_LIMIT`, 16 MiB of staged PNG, which the host keeps in memory for the whole attempt and
     hands to the workers, Granite and the page model. Staging stops at the first frame whose PNG would pass it; that
     frame and the later ones up to 16 are not read. The first frame always fits: a frame's PNG is at most 4 MiB
     (`MAX_PNG_BYTES`). Measured: invented noisy grey scans stage about 1.07 MB a frame, so the 15th passes; the
     photo's frame staged 3.4 MB, so the 5th such frame would.
   - **time limit**: the attempt's deadline (`min(unit deadline, start + MEMORY_OS_DOCLING_TIMEOUT_SECONDS)`, default
     240 s). The reading stops 20 s before it, at the **reading end**, the same margin Granite keeps before the
     deadline (`GRANITE_DEADLINE_MARGIN`), left for composing and writing the note. No frame is staged,
     no worker started and no page-model request sent after the reading end, and each worker's timeout is the time
     left to the reading end (`read_worker` with the reading end as its deadline; as today, `subprocess.run` kills the
     worker when that passes). A frame whose worker is killed so, or that was not reached, is not read for the time
     limit, with every later frame up to the other limits. So no worker starts with less than 20 s left, where today
     one could still finish: a small loss, intended, so that a file ends with a note rather than a timeout.
3. **The frames already read keep everything read.** When the time runs out with a worker in flight, that worker is
   killed and its reply dropped; the frames before it keep their items. The page model and Granite then read only
   frames the workers read, with the time left: the page model sends no request after the reading end (a request
   already sent ends by its own timeout, as today), and records each frame it did not reach as `model_budget` in its
   ledger, the page job's reason for a used-up budget; Granite's budget already ends at the reading end (its frames
   not reached keep their OCR, `granite_no_time` as today). After the reading end, the route's checks before composing
   and before writing the receipt still check the attempt's identity (a source that changed, a unit made obsolete:
   `comparison_image_obsolete_unit`, as today) but no longer the time, so a file whose frames were read is never
   turned into a timeout by composing it, or by Granite's kill at its budget plus 10 s. The 20 s are not a bound on
   the attempt's end: a page-model request sent just before the reading end runs up to its own `CALL_SECONDS` (90 s),
   so the attempt can end about 70 s past its deadline. That is harmless: the door checks no deadline when it publishes
   a non-media conversion. When at least one frame was read, the note is published and the convert stage ends `done`,
   with or without the profile: a limit no longer ends such an attempt with `comparison_image_unit_limit`,
   `comparison_image_aggregate_limit`, `comparison_image_timeout` or `comparison_worker_timeout`.
4. **The note says which frames were not read and why.** Each frame a limit left unread gets no section of its own.
   After the last section, the note has one line per limit that stopped the reading, a supplement as today's unread
   line is, naming the frames as a range: "Pictures 17–20 not read: frame limit 16.", "Pictures 15–16 not read: the
   file's pages are too large to read together (16 MiB).", "Pictures 3–5 not read: time limit." (one frame: "Picture
   20 not read: frame limit 16."). The time line names no seconds, since the unit's deadline can be the earlier bound.
   The note's header still lists every picture of the file with its size, as today. A note read in part is told from a
   whole one only by these lines in its body, by `jobs_not_run` and by the receipt's `image.limits`, as a note with
   `text_incomplete` or `picture_beside` is today: its header has no flag, and the description and search read its
   text as they read any note's.
5. **When nothing of the file was read** (the first frame did not fit a limit: only the time limit can do this, part
   6.2, or the per-frame raster charge of part 6.1, which no frame of `normalize_picture` meets), SPEC-090's rule
   decides, unchanged:
   - **Without `MEMORY_OS_DSH_PROFILE`**, the attempt ends as today, so the earlier reader converts the file in the same
     unit (`DOCLING_FALLBACK`), with the limit's code as `docling_reason`: `reason=docling_timeout` with
     `comparison_image_timeout` when no worker started before the reading end, or `comparison_worker_timeout` when the
     first frame's worker was killed at it; `reason=docling_held` with `comparison_image_raster_limit` for the raster
     charge. The earlier reader writes a note, reading the picture through a configured page model, and a hung runtime
     still shows as a fallback.
   - **Under the profile** no earlier reader runs, so the note is published with picture 1's heading and part 4's line
     with the limit: "No text could be read from picture 1: time limit." (for the raster charge, "Picture 1 not read:
     picture_limit." as in part 6.1), then, for a file with more frames, "Pictures 2–5 not read: time limit." It is a
     note like any other; with no other text the description is skipped as today (`no_eligible_text`).
6. **The count: one reason per limit, each frame counted once.** Each limit that stopped the reading notes its frames
   once with its own reason: `frame_limit`, `frame_bytes_limit` or `frame_time_limit` (in the job `read_pages`), and
   with picture 1 in part 6.5's note counted under `frame_time_limit`, not `no_ocr`. A frame a limit left unread is not
   offered to the page job and is never counted under another reason. The three reasons are not in `not_run.NOT_DUE`:
   they are counted. The convert stage's `jobs_not_run` then holds, for the 20-page TIFF,
   `{job: "read_pages", reason: "frame_limit", units: 4}`, and `MODEL_JOB_NOT_RUN` says the same.
7. **The web app's row reads "Partly read".** A frame a limit left unread is text left out of the note, a loss in the
   sense of SPEC-111 (`apps/web/src/processingWords.ts`, where `text_incomplete` and `picture_beside` are the losses
   today). The three reasons join `losses`, so the row reads "Partly read" in the warning tone, and they join the
   order of the sentences after `picture_beside` (that order lists the losses by name, so a loss it does not name is
   left out of the sentences). Their words, in the page reasons' table: `frame_limit` "the file has more than 16
   pages", `frame_bytes_limit` "the file's pages are too large to read together", `frame_time_limit` "the time for
   reading the file ran out". The tooltip then says, for the 20-page TIFF, "4 pictures or pages were not read (the
   file has more than 16 pages)." `model_budget` stays what it is today, not a loss.
8. **Log and receipt.**
   - `PICTURE_FRAMES_NOT_READ` (importance 9), once per limit that stopped the reading, when it stops it:
     `first_picture` (the first frame not read), `pictures` (how many frames that limit left unread) and `reason`
     (`frame_limit`, `frame_bytes_limit` or `frame_time_limit`). All three keys are in the vocabulary today
     (`first_picture` and `pictures` counters, `reason` a code) and the server relays them; the three reasons join
     `trace_only_reasons` in `tests/fixtures/host_vocabulary.json`, beside `no_ocr` and `picture_beside`, so the
     static scan of the module's reasons admits them. `apps/server/src/PipelineProcess.ts` needs no change.
   - `DOCLING_IMAGE_PREFLIGHT`'s `units` counts the frames staged; `DOCLING_COMPARISON_EXTRACTED`'s `items` the frames
     the workers read.
   - The receipt's `image` gains `limits`, one entry per limit that stopped the reading: `{"first": 17, "last": 20,
     "reason": "frame_limit"}`; absent when none did, so today's receipts keep their shape. `metrics.worker_starts`
     counts the workers started, no longer the frames staged.
9. What else bounds a file's frames is unchanged and is not the raster sum:
   - Granite gets the candidates of all frames in one call (at most 64 pages, at most `ASSET_LIMIT`, 24 MiB of PNG,
     above `STAGING_LIMIT`) and reads them one at a time, each reduced to 2.1 million pixels (its peak was 1,909 MiB
     for 16 frames, as for one);
   - the page model reads frame by frame in one session, within `PAGE_CALLS` (16 requests) and `PAGE_BUDGET_SECONDS`
     (600 s), with the frames already decoded; the receipt (`REPLY_LIMIT`) and the note (`MAX_MARKDOWN_BYTES`) keep
     their bounds;
   - measured times: 16 clean scans took 141 s with Granite on (the workers 94 s, Granite 46 s with 124 s of budget
     left to it), 5 noisy scans 47 s. A slower or busier machine reaches the reading end sooner, and then reads fewer
     frames, as part 6.2 says.

### Part 7 · A picture the route refuses as a whole ends with the refusal's own reason

Today, under the profile, a picture the inspection step refuses as a whole (`stage_frames`: `inspect_picture` returns a
refusal) ends with a generic reason, and the person cannot tell why. `stage_frames` raises
`ComparisonError("inspect", reason)` (`"unsupported"` for `picture_unsupported`, and for the route's own
`empty_source`); `docling_route.classify` makes stage `inspect` the fallback `failed` and stage `unsupported` the
fallback `held`; and `door_steps`, under the profile, stores `failed / docling_failed` or `failed / docling_held`. The
web app's row then reads "Not read: the converter could not read the file.", while `picture_malformed` or
`picture_limit` is only in the log's `docling_reason`. Without the profile the earlier image reader runs and stores
the refusal's own reason. This part changes the words stored, and under the profile the outcome of the one case of
7.4 (a file of which nothing was read ends `failed` instead of `done`); it adds no limit path, and reading the rest
of such a file stays outside this specification (part 8).

1. Under the profile, a picture refused as a whole by the inspection ends with the refusal's own reason and the
   outcome the earlier image reader gives the same file (`routes._UNSUPPORTED["image"]`):
   - `picture_malformed` (an unreadable unit, a damaged file, the decoder child failing) and `picture_limit` (over
     `MAX_PIXELS` or `MAX_DECODE_EDGE`, more than 2,000 units, the inspection past its 30 s or the child's memory):
     `failed` with that reason;
   - `picture_unsupported`, and the route's own `empty_source`: `unsupported` with that reason.
   - A picture over the source limit (`MAX_SOURCE_BYTES`, 50 MiB, which `prepare` reads it within; the door admits
     up to 2 GiB) ends `failed / source_limit`, as the earlier image reader stores it. Today `classify` makes
     `source_limit` the fallback `held`, so under the profile it is stored `docling_held`. An uncompressed multi-page
     TIFF passes 50 MiB easily (an A4 page at 300 dpi in RGB is about 26 MB, in grey about 8.7 MB). The change is
     made for the picture route only, where the profile's failure is stored; `classify` serves every route and does
     not change, so the PDF, Office and web routes keep `docling_held` for it.
2. The log keeps one line, `UNIT_FAILED stage=inspect route=docling reason=<the refusal's reason>
   docling_reason=<the same>` (stage `unsupported` for `picture_unsupported` and `empty_source`, as `stage_frames`
   raises them, and stage `source` for `source_limit`), after `PICTURE_REFUSED stage=inspect` as today for the
   inspection's refusals. The five reasons are already in the vocabulary's `reasons`, and the server lists them among
   its service reasons; the web app already has their words, and its row reads "Not read: <the reason's words>" for
   each, an `unsupported` stage included ("Not supported" is given only to `unsupported_format` and
   `unsupported_source`): "Not read: the picture file is damaged.", "Not read: the picture is too large to decode.",
   "Not read: the picture's format is not one Knowledge OS decodes.", "Not read: the file is empty.", "Not read: the
   file is too large.". Nothing changes in the vocabulary, the server or the web app.
3. Without the profile nothing changes: the attempt falls back as today and the earlier reader stores its own reason.
4. A unit the normalizer refuses inside a file that was inspected (`picture_malformed`, `picture_limit`,
   `model_budget` for one frame) is not a whole-file refusal: its frame is shown "Picture N not read: <reason>." and the
   others are read, as today. **But a file of which the normalizer refused every unit, so that nothing was read** (a
   one-frame PNG cut short in its image data passes the inspection and is refused here), is a refusal of the whole
   file under the profile: it ends with the first refused unit's reason and outcome (`failed / picture_malformed`,
   `failed / picture_limit`), with no note, so the web app's row reads "Not read: the picture file is damaged.". The
   log says `PICTURE_REFUSED stage=normalize reason=<that reason>`, `DOCLING_IMAGE_PREFLIGHT units=0`, then
   `UNIT_FAILED stage=inspect route=docling reason=<that reason> docling_reason=<that reason>`. Without the profile
   nothing changes: the Docling note is published as today, with "Picture 1 not read: picture_malformed." (the earlier
   image reader, were it to run, would store `model_not_configured` for this file, a worse account). Today, under the
   profile, such a file ends `done` with a note that holds only "Picture 1 not read: picture_malformed." and a row
   that names no reason, since `picture_malformed` is not counted (`not_run.NOT_DUE`); that is the case the product
   session's condition names (a picture refused as a whole shows its reason in the row). A file of more than 16
   units whose first 16 the normalizer all refused is not this case, since the units after the 16th are left out by
   the frame limit, not refused: it is published with each refused frame's line and "Pictures 17–N not read: frame
   limit 16.", and the row reads "Partly read"; this is rare and accepted. Added after the code reviews of T-159.
5. Elsewhere on the picture route, a generic reason stays where it is the right one: a worker's failure
   (`docling_failed` with the worker's code), a timeout (`docling_timeout`), the note's and the receipt's size
   (`comparison_image_markdown_limit`, `comparison_image_receipt_limit`, `docling_held`). The other source errors
   (`source_changed`, `source_missing`, `source_unreadable`) already keep their own reason; `source_limit` did not,
   and part 7.1 gives it back. No other specific picture reason is hidden: the
   route's other refusals were read in its code.

### Part 8 · What else changes, and what does not

- Without the profile, such a picture takes the Docling route instead of `DOCLING_FALLBACK` to the earlier route. A
  file past a limit falls back as today only when nothing of it was read (part 6.5); when a frame was read, it gets
  the Docling route's note with the unread frames named, where today it fell back.
- **Outside this specification.** The inspection step's refusals of a whole file (one unit unsupported, malformed or
  over `MAX_PIXELS` or `MAX_DECODE_EDGE`, more than 2,000 units, or past the 30 s `INSPECT_SECONDS`) and a worker's
  failure on one frame for a cause other than a limit still leave a file with no note under the profile, and fall
  back without it, as today; part 7 only names their reason. Recorded in T-161.
- **Spend.** These pictures now reach the page job when a page model is configured (its scan and describe requests,
  under the egress rules, as for any picture within the old limit today), and a note with eligible text reaches the
  Harness description under the profile (within its cap of USD 0.50 a description). Both can spend where they spent
  nothing before, since the picture was held.
- An item already stored `failed / docling_held` for this reason stays as it is. It gets a note through `again` or when
  the file is dropped again.
- **A known limit: small print.** The OCR reads a frame at about 2,000 px on its long side, so what counts is the
  text's size in the frame. Measured on the photo of an A4 page across a 12 MP landscape frame, the OCR alone: text
  whose em is about 11 px in the frame (7 pt) returns 0.991 of its words and 7 of 10 lines exactly; about 13 px (8 pt)
  0.987 and 9 of 12; about 10 px (6 pt) 0.620 and no line; 8 px and less is lost (5 pt, 0.022; 4 pt, nothing). 11 px
  is one em in about 185 of the frame's long side, or about 22 px in the 4032 px photo. The same page filling an
  upright frame would read down to about 5 pt (computed from that threshold, not measured). A 1179 × 2556 screenshot's
  15 px text is 12 px in its frame and returns 0.99 of its words. Those were clean renders photographed by a program
  (perspective, blur, noise); a real photo with glare or motion fails sooner. Lifting the OCR's cap reads smaller print
  (T-161).
- The values of `UNIT_LIMIT`, `STAGING_LIMIT` and the attempt's deadline are unchanged; what passing one does changes
  (part 6): the frames that fit are read and the note names the rest.
- Unchanged: `normalize_picture` and its bounds, the raster limit's values, the worker's options and pins, the earlier
  image reader, and the PDF route.

### Example

`photo-01.jpg`, 4032 × 3024, a photographed page of invented text. Today: `UNIT_FAILED stage=scope reason=docling_held
docling_reason=comparison_image_raster_limit`, no note. After: `PICTURE_NORMALIZED picture=1 width=2048 height=1536`,
`DOCLING_IMAGE_PREFLIGHT raster_bytes=253738488`, `PICTURE_OCR_SCALED pictures=1 smallest_scale=2.254
largest_side_px=2048`, the worker reads the frame with its OCR at 2.254, and the note holds the invented lines with
their boxes in the photo's pixels; with Granite on, `GRANITE_PAGE_READ picture=1 outcome=read scaled=1`.

## Acceptance criteria

### AC-1 · An ordinary picture over the old limit gets a note

- **Verified by:** route tests with the pinned Docling worker and the profile on, Granite off and then on, on an
  invented 1224 × 1584 scan (10 and 11 pt lines), a 1179 × 2556 screenshot (rows of 15 to 17 px text) and a
  4032 × 3024 JPEG photo of a printed page (8 to 10 pt lines, with perspective, blur and noise); and the live check of
  T-159 through a watched folder.
- **Passes when:** each file gets a note on the Docling route that holds its invented lines. With Granite off, the
  note's text is the OCR's and returns at least 0.95 of the invented words (measured 0.990 to 0.998), the scan at least
  0.99 (0.998). With Granite on, each picture has Granite's items and its note returns at least 0.90 of the invented
  words (measured: the scan 1.000, the screenshot 0.999, the photo 0.949). On the code before the change each file
  ends `docling_held` with `comparison_image_raster_limit` and no note.
- **Trace:** `PICTURE_OCR_SCALED` with `smallest_scale` `2.872`, `2.531` and `2.254` respectively,
  `DOCLING_IMAGE_PREFLIGHT`, `CONVERT_ROUTE_FINISHED route=docling outcome=done`, no `UNIT_FAILED`, no
  `DOCLING_FALLBACK`; with Granite on, `GRANITE_PAGE_READ outcome=read` for each.

### AC-2 · The scale is the largest that fits and keeps boxes inside, and a picture within the old limit is unchanged

- **Verified by:** unit tests of the OCR scale and of `raster_bytes`; the bounds test of part 1.4; a route test on an
  invented 1000 × 1300 picture with text, run on the code before and after the change.
- **Passes when:** frames of 2048 × 1536, 944 × 2048, 1224 × 1584, 1448 × 2048, 1734 × 15 and 2000 × 2000 get 2.254,
  2.531, 2.872, 2.322, 2.966 and 2; each passes `raster_bytes` and meets part 1.1's edge rule on both sides; for each,
  every larger `k` below 3,000 either fails the limit or breaks the edge rule; 1733 × 15 and 1000 × 1300 get 3; every
  frame within `MAX_EDGE` and `MAX_OUT_PIXELS` gets a scale of at least 2 and a per-unit charge within `RASTER_BYTES`;
  the 1000 × 1300 picture's note is byte for byte the same before and after, its receipt has no `ocr_scale`, and no
  `PICTURE_OCR_SCALED` is logged.
- **Trace:** no `PICTURE_OCR_SCALED` for the 1000 × 1300 picture.

### AC-3 · The OCR reads at the chosen scale and the boxes are the picture's own

- **Verified by:** tests with the pinned worker on an invented 4032 × 3024 picture with lines drawn at known places;
  on an invented 1734 × 15 strip of text and an invented 944 × 2048 frame, each with text running over its right and
  bottom edges; a test driver run in the pinned interpreter that patches Docling's `StandardPdfPipeline._make_ocr_model`
  (to return a model that is not RapidOCR, and one whose scale is not 3) and calls `extract_png` directly, with no hook
  in the production code; a host test whose worker reply names another `ocr_scale_milli`.
- **Passes when:** the photo's reply has `metrics.ocr_scale_milli` 2254; every OCR item's `displayed_box` lies within
  the picture, each drawn line's box lies within the `displayed_box` of the item that holds its text widened by 1 % of
  the picture's long side, and each item's `normalized_box` is its `displayed_box` scaled to the frame within 1 px; the
  strip gets a note with its text and its box ending on the strip's edges, and a test that forces the scale 2.998
  without the edge rule fails the strip `docling_worker_valueerror` (today's code holds the strip
  `comparison_image_raster_limit` before any worker); the 944 × 2048 frame gets a note with the text inside the frame
  and every box within it (its lines cut by the edge are not expected whole, and only the strip exercises the edge
  rule); the patched models end `image-ocr-scale-unavailable` before any conversion; the other `ocr_scale_milli` ends
  `comparison_image_binding_invalid`.
- **Trace:** `PICTURE_OCR_SCALED` for the strip and the frame; `docling_reason=docling_image_ocr_scale_unavailable`
  and `comparison_image_binding_invalid` for the failing cases.

### AC-4 · A Kazakh picture keeps its OCR text

- **Verified by:** a route test with the pinned worker and Granite on, on an invented Kazakh A4 scan of 1654 × 2339
  (lines with `ә ғ қ ң ө ұ ү і`, over the old limit).
- **Passes when:** the file gets a note whose text is the OCR's, with no Granite item; on the code before the change it
  is held with no note.
- **Trace:** `PICTURE_OCR_SCALED`, `GRANITE_READ_STARTED pages=0 kept_ocr=1`, no `GRANITE_PAGE_READ`.

### AC-5 · A picture with no text says so

- **Verified by:** route tests with no page model, Granite off and on, on an invented blank 3024 × 4032 photo and a
  blank 1000 × 1300 picture; a host test with a worker reply whose only item is a layout region; host tests where the
  page job refused (`model_not_configured`) and abstained (`model_abstained`) on a frame with no text; the same with an
  invented picture with text and with a unit the normalizer refuses; host tests with a stubbed Granite on a frame
  whose reply has OCR cells but no OCR item, once with Granite's items accepted and once with its reply refused at
  rendering (the second `compose`); and T-159's live check in the web app.
- **Passes when:** each frame with no text has a note with the line "No text could be read from picture N.", the
  region-only frame included, and is counted once in `jobs_not_run` as `no_ocr`, with no `model_not_configured` and
  no `model_abstained` count for it; the frame Granite read is not counted `no_ocr`, the frame whose Granite reply was
  refused is, once; the count is made once, after the last `compose`; the web app's row and the line under the note
  say that no text was recognised; the picture with text keeps today's line, count and reason; the refused unit keeps
  today's line and reason; on the code before the change the blank photo is held and the blank 1000 × 1300 picture
  reads "Picture 1 not read: model_not_configured.".
- **Trace:** `MODEL_JOB_NOT_RUN reason=no_ocr units=1` for each frame with no text; the page job's refusal in
  `PICTURE_READINGS_REFUSED`.

### AC-6 · A picture with several frames gets a note, and the frames a limit left out are named

- **Verified by:** route tests with the pinned worker and the profile on an invented TIFF of 5 scans of 1224 × 1584 and
  on the existing TIFF of two 1300 × 1100 pages; host tests with the profile, a stubbed worker (one invented OCR line
  per frame) and a stubbed page session, none of them a long run:
  - (a) an invented TIFF of 20 small pages;
  - (b) an invented TIFF of 6 small pages, with `STAGING_LIMIT` lowered by the test so that its 3rd frame passes it;
  - (c) an invented TIFF of 5 small pages, with a page model and Granite stubbed in, where the test's clock passes the
    reading end while frame 3's worker runs (the stub then raises what `read_worker` raises when its subprocess passes
    its timeout);
  - (d) an invented one-page picture with text, and the 5-page TIFF of (c), each given a deadline that has already
    passed when the attempt starts; and the one-page picture given a deadline 10 s ahead, with a stub that returns at
    once;
  - (e) `raster_bytes` called directly on a 2600 × 2600 frame, and a 3-page TIFF whose 2nd frame the test makes
    `raster_bytes` refuse.
- **Passes when:**
  - the five-scan TIFF gets a note with every page's invented lines (measured: 0.989 of the words, 0.979 to 0.995 per
    page, with Granite on), and the two 1300 × 1100 pages get a note with both pictures read by the worker;
  - (a): frames 1 to 16 are read and in the note, and the note ends "Pictures 17–20 not read: frame limit 16."; no
    worker starts for 17 to 20; `jobs_not_run` holds `frame_limit` with 4 units and no other entry for 17 to 20; the
    receipt's `image.limits` is `[{"first": 17, "last": 20, "reason": "frame_limit"}]`;
  - (b): frames 1 and 2 are read, the note ends "Pictures 3–6 not read: the file's pages are too large to read
    together (16 MiB).", `frame_bytes_limit` with 4 units;
  - (c): frames 1 and 2 keep their OCR items; the note ends "Pictures 3–5 not read: time limit."; `frame_time_limit`
    with 3 units; the page model sends no request after the reading end and its ledger has `model_budget` for the
    frames it did not reach; Granite ends `granite_no_time` and frames 1 and 2 keep their OCR text;
  - (d), under the profile: no worker starts; the one-page note holds picture 1's heading and "No text could be read
    from picture 1: time limit.", the five-page note that line and "Pictures 2–5 not read: time limit.";
    `frame_time_limit` with 1 and 5 units, and no `no_ocr`; the picture 10 s ahead gives the same one-page note, since
    no worker starts with under 20 s left (today's code reads it and publishes its text: the intended loss of part
    6.2); the case without the profile is AC-8's;
  - (e): the 2600 × 2600 frame is refused `comparison_image_raster_limit`; in the 3-page TIFF frames 1 and 3 are read
    and frame 2's section says "Picture 2 not read: picture_limit.";
  - in (a) to (d) the note is published: the convert stage ends `done`, and the receipt's `status` is `ready`, or
    `failed / comparison_chunks_missing` when the note has no chunk, as (d)'s does (a receipt status that is wrong
    for a published note, found before this change and fixed by T-160, not here).
  - On the code before the change the five-scan TIFF is held `comparison_image_raster_limit`, the two 1300 × 1100 pages
    and (b) `comparison_image_aggregate_limit`, (a) `comparison_image_unit_limit`, (c) ends `docling_timeout` with
    `comparison_worker_timeout`, and (d) with the deadline already passed `docling_timeout` with
    `comparison_image_timeout`, each with no note.
- **Trace:** one `DOCLING_COMPARISON_IMAGE_WORKER` per frame read, `DOCLING_IMAGE_PREFLIGHT units=5` for the five
  scans; `PICTURE_FRAMES_NOT_READ first_picture=17 pictures=4 reason=frame_limit` for (a), `first_picture=3 pictures=4
  reason=frame_bytes_limit` for (b), `first_picture=3 pictures=3 reason=frame_time_limit` for (c),
  `first_picture=1` for (d); `MODEL_JOB_NOT_RUN` with the same reason and units; `CONVERT_ROUTE_FINISHED
  route=docling outcome=done`, no `UNIT_FAILED`.

### AC-7 · The host relays the new lines

- **Verified by:** the module's vocabulary test and the server's `PipelineVocabulary` and `PipelineProcess` tests,
  with a `PICTURE_OCR_SCALED` line from AC-1 and a `PICTURE_FRAMES_NOT_READ` line from AC-6; the module's test that
  every line of a default-route conversion passes the vocabulary (its picture case, whose stubbed worker times out,
  then publishes a note and logs `PICTURE_FRAMES_NOT_READ`); the static scan of the module's reasons.
- **Passes when:** both lines pass the module's collector; the server relays `pictures`, `smallest_scale` and
  `largest_side_px`, and `first_picture`, `pictures` and `reason`, with their values; a `smallest_scale` of `3.000`,
  `0.900`, `2.25` or text is refused by both; the static scan finds `frame_limit`, `frame_bytes_limit` and
  `frame_time_limit` listed, and none of them in `not_run.NOT_DUE`.
- **Trace:** `PICTURE_OCR_SCALED` and `PICTURE_FRAMES_NOT_READ` relayed with their three keys each.

### AC-8 · Without the profile, and for an item already held

- **Verified by:** a route test without `MEMORY_OS_DSH_PROFILE` on the 4032 × 3024 photo; host tests without the
  profile, with the stubs of AC-6, of (c) (frames 1 and 2 read before the reading end) and of (d) with the deadline
  already passed, and of (d) with the first frame's worker killed at the reading end; and a test of `again` on an item
  stored `failed / docling_held` with `comparison_image_raster_limit`.
- **Passes when:** without the profile the photo takes the Docling route, with no `DOCLING_FALLBACK`; (c) gets the
  Docling route's note with "Pictures 3–5 not read: time limit." and no fallback (today it falls back); (d) falls back
  to the earlier reader as today, which converts the picture in the same unit, with `docling_reason` the limit's code;
  `again` on the held item gives it a note.
- **Trace:** `CONVERT_ROUTE_FINISHED route=docling` for the photo and (c); for (d) `DOCLING_FALLBACK
  reason=docling_timeout docling_reason=comparison_image_timeout`, and `docling_reason=comparison_worker_timeout` for
  the killed worker, then `CONVERT_ROUTE_FINISHED route=earlier fallback=timeout`; for `again` a `restarted` event
  then the photo's line.

### AC-9 · The web app says a file was partly read

- **Verified by:** the web app's tests of `processingWords.ts` with a ready note whose `notRead` holds each of
  `frame_limit`, `frame_bytes_limit` and `frame_time_limit`, beside `model_budget`; and T-159's live check in the
  browser.
- **Passes when:** each of the three makes the row "Partly read" in the warning tone, and the tooltip holds its
  sentence before the others' (for 4 units of `frame_limit`: "4 pictures or pages were not read (the file has more
  than 16 pages)."); `model_budget` alone does not make the row "Partly read". On the code before the change the row
  keeps its label ("Ready", or "Not enriched") and the sentence names the bare code.
- **Trace:** none in the module; the server relays `jobs_not_run` as it is.

### AC-10 · A picture the route refuses as a whole names its reason under the profile

- **Verified by:** route tests with the profile on invented pictures: a damaged one (a PNG of Dauren Alzhanov's bakery
  price list cut short in its image data), a PNG whose header declares 40,000 × 40,000 pixels, a TIFF in a
  compression code the decoder does not know (not one it knows but cannot read, such as ZSTD, which gives a one-frame
  `picture_malformed`), an empty `.png` (tested at the conversion step, since the door skips an empty file before the
  picture route), and an uncompressed TIFF of three A4 pages at 300 dpi in RGB
  (about 78 MB, over the 50 MiB source limit); a two-frame file whose frames the normalizer refuses `picture_limit`
  then `picture_malformed`, which pins the first refused unit's reason; the same files without the profile; and a
  test of `processingWords.ts` with the stored reasons.
- **Passes when:** under the profile the damaged picture (cut short in its image data, so that it passes the
  inspection and the normalizer refuses its only unit, part 7.4) is stored `failed / picture_malformed`, as is a PNG
  whose header is damaged (refused by the inspection), the oversized one
  `failed / picture_limit`, the refused compression `unsupported / picture_unsupported`, the empty file
  `unsupported / empty_source` and the large TIFF `failed / source_limit`; the web app's row reads "Not read: the
  picture file is damaged.", "Not read: the picture is too large to decode.", "Not read: the picture's format is not
  one Knowledge OS decodes.", "Not read: the file is empty." and "Not read: the file is too large."; the two-frame
  file is stored `failed / picture_limit`. Without the profile each file the inspection refuses falls back to the
  earlier reader, which stores the same reasons, as today, and the picture cut short in its image data is published
  as today, its note saying "Picture 1 not read: picture_malformed.". On the code before the
  change, under the profile, the picture cut short in its image data ends `done` with that line and a row naming no
  reason, and the PNG with a damaged header and the oversized one are stored `failed / docling_failed` (the row "Not read: the converter
  could not read the file.") and the other three `failed / docling_held` (the row "Not read: the converter held the
  file back at one of its limits or checks.").
- **Trace:** for the PNG with a damaged header `PICTURE_REFUSED stage=inspect reason=picture_malformed`, then
  `UNIT_FAILED stage=inspect route=docling reason=picture_malformed docling_reason=picture_malformed` (the same with
  `picture_limit`); for the picture cut short in its image data `PICTURE_REFUSED stage=normalize`, then
  `DOCLING_IMAGE_PREFLIGHT units=0` and the same `UNIT_FAILED`; `UNIT_FAILED
  stage=unsupported` with `picture_unsupported` and with `empty_source`; `UNIT_FAILED stage=source
  reason=source_limit docling_reason=source_limit`; without the profile `DOCLING_FALLBACK` with today's `reason` and
  the refusal's code as `docling_reason`.

## Scope of change

- `converters/docling_image_trial.py`: the OCR scale, `raster_bytes`, the per-frame bound in `stage_frames`, the
  worker's setting of the scale and its echo, the host's check, `PICTURE_OCR_SCALED`, the receipt's `ocr_scale`,
  part 4's line and its single count after the last `compose` (`note_unread_pictures` leaves `read_units`), and part
  6's reading in order within the limits: `stage_frames` stopping at the frame limit and the size limit, the reading
  end for staging, the workers and the page model's reads, `confirm()` checking only identity after the reading end,
  the note's limit lines, the count, `PICTURE_FRAMES_NOT_READ` and the receipt's `image.limits`.
- The log vocabulary (`tests/fixtures/host_vocabulary.json`) and the server's key sets (`PipelineProcess.ts`): the
  event's keys and the `ocr_scale` form; `frame_limit`, `frame_bytes_limit` and `frame_time_limit` in
  `trace_only_reasons` (the server needs nothing for them).
- The web app (`apps/web/src/processingWords.ts` and its tests): the three reasons as losses, in the order of the
  sentences, with their words (part 6.7).
- `door_steps.py`, under the profile and for the picture route only: a picture refused as a whole by the inspection,
  or over the source limit, ends with the refusal's own reason and outcome (part 7); without the profile its fallback
  is unchanged, and `docling_route.classify` and the other routes do not change.
- Must not change: `docling_structured_child.py` (the worker's options, its command line and the PDF guard),
  `visual_child.py` and `visual_input.py` (the frame's bounds), `granite_route.py` and `granite_child.py` (Granite
  gets the attempt's deadline as today), `docling_comparison.read_worker` (it gets the reading end as its deadline),
  `not_run.py` (the new reasons are not in `NOT_DUE`), the earlier image reader (`converters/image.py`), the worker's
  `PINS` and `LAYOUT_OCR`, and every dependency and pin.
- Tests, scenarios and records that assert today's holds and change with them:
  - `tests/test_docling_image_trial.py`: in `test_scale_edge_and_summed_preflight_before_any_worker`, the 1734 × 15
    half becomes a read at 2.966 and the two 1300 × 1100 frames a read (part 6); its tests of the unit limit, the
    staged size and the attempt's time now expect a note with the limit lines. The lines "Picture 2 not read" and
    "Picture 1 not read" that it asserts, and the count that `tests/test_docling_default.py` asserts through
    `note_unread_pictures`, change by part 4 where the frame has no text.
  - `scenarios/check_docling_image_comparison.py`: the `edge-out` and `aggregate` cases are no longer held, and its
    independent reckoning of the guard (`112 × w × h`, `w × 9`, `h × 3` per unit, and the sum against the frame limit)
    uses the OCR scale and the per-frame bound; a file past a limit is expected to give a partial note.
  - `tests/test_docling_default.py`: the picture case of the vocabulary test, whose stubbed worker times out, now
    publishes a note (AC-7). `docling_route.TIMEOUTS` keeps `comparison_image_timeout` and `comparison_worker_timeout`
    for the other routes and for stored rows; the image route no longer ends an attempt with them.
  - SPEC-090's `docling_timeout` names "the whole-attempt cap of the web or image route": for the image route the cap
    now ends the reading, not the attempt; SPEC-115's sentence that a Granite call cannot make the attempt end
    `comparison_image_timeout` holds the more, since the image route no longer ends that way. Both are named in the same
    way as SPEC-087 below.
  - The SPEC-115 scenario (`scenarios/SPEC-115-granite-reads-scans.md`, `scenarios/check_granite_scans.py`): the
    full-size `photo.jpg` and `no-text.png` are no longer held; the photo is read by Granite, the blank picture ends
    with part 4's line.
  - SPEC-115: its Amendment 3's known limit ends, by an amendment that names this specification, following "Changing a
    ready specification". SPEC-087's sentence on the guard ("OCR scale 3 allocations", and the per-attempt aggregate)
    is read with this specification's parts 1 and 6, named in the same way.
  - DEC-102, "The known limit": phone photos now reach Granite by this specification and the product session's
    decision of part 5; the owner's question it names stays for the routing of photos and screenshots.
  - The module's `AGENTS.md`: in "The Docling default route", a bullet like SPEC-117's for `PICTURE_OCR_SCALED`, the
    per-frame bound, part 4's rule for a picture with no text and part 6's rule that a file past a limit gets a note
    naming the frames not read (`PICTURE_FRAMES_NOT_READ`, the three reasons, "Partly read"), and that a file of
    which nothing was read still falls back without the profile, so the sentence that the earlier reader converts a
    file Docling holds, fails or times out stays true; in "The Docling default route", the sentence on what fails
    under the profile also names part 7's exception (a picture the inspection refuses, or over the source
    limit, keeps its own reason); in
    "Granite reads scans", the sentence "Known limit: a picture whose frame is over 1,733 px … takes the earlier route
    before Granite is reached" goes, replaced by one saying that such a picture is read with a lower OCR scale (this
    specification) and reaches Granite like any other.
- Keeps working: every picture within the old limit whose frame has text, byte for byte (AC-2); the PDF route and
  SPEC-117; the earlier image reader without the profile for pictures the Docling route does not admit.

## Open questions

No question is open for this specification. Reading the rest of a file past an inspection refusal, or past a worker's
failure on one frame, is outside it (part 8), recorded in T-161 for the product session.

### Reading 1, 2026-12-15

Opus: not ready, 2 blocking, 9 should-fix, 7 nits. The blocking findings were a box past the frame's edge at a scale
whose render rounds up (B1), and AC-1's bound against the measured Granite reading with photos reaching Granite, a
choice DEC-102 leaves to the owner (B2). The revision of 2026-12-15 answers all of them: part 1.1's edge rule, checked
on the pinned worker with a 1734 × 15 strip and a 944 × 2048 frame whose text runs over their edges (B1); part 5 records
the product session's decision and AC-1 holds per route (B2); the root cause stated for the frames this specification
scales (S1); part 4 defines "no text", the region-only frame and `model_abstained`, and names where a refusal stays
(S2, S3); "byte for byte" limited to frames with text (S4); part 6 bounds a picture's frames one by one, measured on a
five-scan and a 16-scan TIFF (S5); part 2.1 names the pipeline's checks and AC-3 the test driver (S6); part 7 names the
spend (S7); the figures corrected (S8); DEC-102, `AGENTS.md`'s Docling section and the web app's words in the scope and
AC-5 (S9); the render size, whole-number thousandths, the largest charge, line lengths, the 7 pt figure, the
failing-first list and the echo's type (N1 to N7).

### Reading 2, 2026-12-15

Opus: not ready, 0 blocking, 2 should-fix, 4 nits; every finding of reading 1 answered. The revision of 2026-12-15
answers all of them: part 4 judges "no text" on the sections as finally composed and counts once after the last
`compose`, with `note_unread_pictures` out of `read_units` (R2-S1); part 6 writes in the product session's decision
that a scanned file never ends with no note: the frames within the frame, size and time limits are read in order, the
note and the receipt name the rest, the count has one reason per limit, the web app's row reads "Partly read", and
AC-6 and AC-9 test it with stubs, no long run (R2-S2, replacing its question); the page model's bounds named (R2-N1);
AC-3 says what today's code does with the strip and checks the 944 × 2048 frame only on the text inside it (R2-N2,
R2-N3); line lengths (R2-N4).

### Reading 3, 2026-12-15

Opus: not ready, 0 blocking, 1 should-fix, 5 nits; reading 2's findings answered. The revision of 2026-12-15 answers
all of them: SPEC-090's rule decides a file of which nothing was read, fallback without the profile and the "no text"
label under it, with at least one frame read the note on both (part 6.5, AC-6(d), AC-8; R3-S1); a request in flight
can end the attempt about 70 s past its deadline (R3-N1); AC-6(d)'s deadlines and the intended loss under 20 s
(R3-N2); a note read in part is told only by its lines, `jobs_not_run` and `image.limits` (R3-N3); the inspection's
whole-file refusals and a worker's failure on one frame named outside, recorded in T-161 (R3-N4); the size line in
words (R3-N5). Also, at the product session's word, part 7 and AC-10: under the profile a picture the inspection
refuses ends with the refusal's own reason.

### Reading 4, 2026-12-15

Opus: not ready, 0 blocking, 1 should-fix, 3 nits. The revision of 2026-12-15 answers its findings: a picture over
the 50 MiB source limit keeps `source_limit` under the profile, for the picture route only, with part 7.5 corrected
(R4-S1); the row is "Not read: <the reason's words>" for an `unsupported` stage too (R4-N1); AC-10 tests
`picture_unsupported`, `empty_source` and `source_limit` (R4-N2). R4-N3 is the coordinator's.

### Reading 5, 2026-12-15

Opus: ready, 0 blocking, 0 should-fix, 3 nits, answered here: the RGB page size (about 26 MB; eight pages are about
209 MB), the unknown TIFF compression code in AC-10, and where the empty picture is tested.

### The code review of T-159, 2026-12-15

Two reviewers (Opus, Sonnet): 0 and 1 blocking. Changed here, so the status is `draft` until a Verifier reads these
changes: part 7.4 gives a file of which the normalizer refused every unit the refusal's own reason (the blocking
finding: such a damaged picture ended `done` with no reason in the app's row); AC-6's receipt status names the
`comparison_chunks_missing` of a note with no chunk as T-160's; AC-10's damaged picture is the one cut short in its
image data again, with a damaged header beside it.

The second round (Opus as the Verifier of these changes, Sonnet): Opus found that the no-profile sentence of 7.4 was
untrue (the earlier image reader stores `model_not_configured` for such a file, not its reason) and broke 7.3's
"Without the profile nothing changes"; 7.4 is now under the profile only, AC-10's TIFF has three pages, its Trace
names the normalizer's refusal, a two-frame file pins the first refused unit's reason, and the rare file of more than
16 refused units is recorded in 7.4.

The third round: Opus, as the Verifier, found 0 blocking and 0 should-fix and marked this ready, with two wording
nits fixed here and in the module's AGENTS.md. Sonnet's third round: approved, 0 blocking, 0 should-fix, one nit on STATE's wording.

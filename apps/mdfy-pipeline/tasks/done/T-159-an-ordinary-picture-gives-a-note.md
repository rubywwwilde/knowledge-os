---
id: T-159
title: An ordinary picture gives a note
status: done
roadmap: R-05
created: 2026-12-15
updated: 2026-12-15
---

# T-159 · An ordinary picture gives a note

## Goal

A standalone picture of an ordinary size (a phone photo, a phone screenshot, a scan saved as a picture, a multi-page
TIFF from a scanner) gets a note under the product's profile instead of being held with none, as
[SPEC-118](../../docs/specs/SPEC-118-a-picture-over-the-raster-limit-is-read-at-a-lower-ocr-scale.md) describes. The
Docling worker's OCR renders such a frame at a lower scale instead of 3. A picture's frames are bounded one by one,
and a file past a limit gets a note with the frames that fit and names the rest. A picture from which no text could
be read says so. Found on the real door with invented pictures; a fix under the owner's freeze, like T-154.

## Acceptance criteria

- [x] Spec · SPEC-118 is read and ready (five readings).
- [x] Tests · SPEC-118's AC-1 to AC-10 as tests with invented pictures, the pinned Docling worker and, for the limits,
  stubs with no long run; every criterion but AC-2 fails on the code before the change.
- [x] Live · On an invented stand without paid models, through a watched folder with the product's profile, Docling and
  Granite on: an invented 1224 × 1584 scan, a 1179 × 2556 screenshot and a 4032 × 3024 photo each get a note with
  their invented text, a five-page TIFF of scans gets every page's lines, a Kazakh picture keeps its OCR text, and a
  blank photo gets a note that says no text was read; a TIFF of 20 invented small pages gets a note with pages 1 to
  16 and the line that pages 17 to 20 were not read for the frame limit; with `MEMORY_OS_DOCLING_TIMEOUT_SECONDS` set
  to 40, the five-page TIFF gets a note with the pages read before the reading end and the line naming the rest for
  the time limit; in the browser, the web app's row and the line under the blank photo's note say that no text was
  recognised, and both TIFFs' rows read "Partly read" with the sentence of their limit; an invented damaged picture
  under the profile reads "Not read: the picture file is damaged.".

## Evidence

- 2026-12-15 · Tests (Implementer, Sonnet; checked by both reviewers). Failing first: 75 Python tests and 2 web tests
  failed on the code before the change (all but AC-2's); after it, the SPEC-118 files and the touched suites pass. The
  first full module run found 5 tests of `test_spec118_limits.py` that passed alone and failed after the PPTX and
  sheet tests, which drop `memory_os.visual_input` from `sys.modules`; a fixture now patches the module the route
  imports (5 failed without it in that order, 60 passed with it). Before the commit: the full module suite 4,064
  passed, 1 skipped, 1 failed (a Harness broker test outside this change that passed in the other full run and 3 of 3
  alone, kept in T-161); the server's tests 1,135 passed, the web app's 377 passed, `pnpm check` clean.
- 2026-12-15 · Review (Opus and Sonnet, three rounds, and both again on the fixture). Round 1: 0 and 1 blocking (a PNG
  cut short in its image data ended `done` with no reason in the row); round 2: 1 and 0 blocking (without the profile
  that file fell back to a reader that stores `model_not_configured`); round 3: both approve, and Opus as Verifier
  marked the amended SPEC-118 ready. The Opus reviewer checked all 1,480,421 normalized frame sizes over the old limit
  (every scale at least 2, no box past the frame's edge), confirmed AC-2's digests on the code before the change, and
  confirmed with the real worker that the photo's lost text is lost at scale 3 within the old limit too (T-160).
- 2026-12-15 · Live (Verifier, Sonnet), on an invented stand with no model jobs, the product's profile, Docling and
  Granite on, through a watched folder and the browser: PASS, 8 of 8. The 1224 × 1584 scan, the 1179 × 2556
  screenshot and the 4032 × 3024 photo got notes (`PICTURE_OCR_SCALED` 2.872, 2.531, 2.254; Granite read each; word
  share 1.00, 0.83, 0.95; receipts ready); the five-page TIFF all five pages; the Kazakh picture kept its OCR
  (`kept_ocr=1`); the blank photo "No text could be read from picture 1." (`no_ocr`); the 20-page TIFF pictures 1 to
  16 and "Pictures 17–20 not read: frame limit 16." (`frame_limit` 4); with a 40 s time limit a new five-page TIFF
  pages 1 to 3 and "Pictures 4–5 not read: time limit." (`frame_time_limit` 2, Granite `granite_no_time`); the damaged
  PNG `failed / picture_malformed` with no note. In the browser the TIFFs' rows read "Partly read" with their limit's
  sentence in the tooltip, the damaged picture's row "Not read" with "Not read: the picture file is damaged." in its
  tooltip, and the blank photo's
  row and note say no text was recognised. The log has no `comparison_image_raster_limit`. The orchestrator checked
  the scales, the limit lines and every store row against the stand's log and store. The full report stays with the
  stand.

- 2026-12-15 · Facts, no spend (Orchestrator, before this task). On the current tree, the real door with Docling and
  Granite on: an invented 1000 × 1300 picture is read (Granite, 4 of 4 words); a 1224 × 1584 scan, a 1179 × 2556
  screenshot and a 4032 × 3024 photo end `UNIT_FAILED stage=scope reason=docling_held
  docling_reason=comparison_image_raster_limit`, no note. Shrinking the frame to fit scale 3 made all three read, on
  pictures with large text.
- 2026-12-15 · Code facts (Architect, Opus), read in the module and in the pinned Docling 2.99.0 runtime:
  - The scales 1, 2 and 3 of `raster_bytes` are the worker's own renders in Docling's image pipeline: 1 is the page
    image the layout model reads, 2 is `images_scale` of the worker's `pdf_options` (picture crops; the table model
    also renders at 2), 3 is the OCR. Docling's RapidOCR model sets `self.scale = 3` in its constructor, with no
    option; it renders the whole picture (all bitmap) at that scale by resizing the frame, and divides its boxes by it.
    The image route's worker kind `image` takes no argument (`docling_structured_child.main` runs `extract_png` of
    `docling_image_trial.py` by path), so the scale can be chosen per frame only by the worker itself, from the same
    file the host runs; `PINS` and `LAYOUT_OCR` (a digest of versions and weights, not options) are unaffected.
  - RapidOCR 3.10.0 reduces every input to 2,000 px on its long side (`Global.max_side_len`, default, set by neither
    Docling nor the worker) before detecting and recognising; checked directly: a 6144 × 4608 input becomes
    1984 × 1504. A frame whose render passes 2,000 px is read at about 2,000 px on its long side; every frame SPEC-118
    scales does (long side at least 1,334 px, scale at least 2). A frame under 2,000 px read at scale 1 is not
    reduced.
  - Granite reads the staged frame's PNG (`granite_route.Candidate.png`), reduced to 2.1 Mpx with LANCZOS when larger
    (`granite_child.scaled_size`), and its 512-grid boxes return through `picture_locator` and `pixel_box`.
  - Every frame `normalize_picture` makes (≤ 2,048 px, ≤ 4 Mpx) fits the limit at scale 2, and the largest per-unit
    charge at the scales of SPEC-118 part 1 is 288,000,000 bytes (2000 × 2000), within `RASTER_BYTES`.
- 2026-12-15 · Measurements (Architect, Opus), no spend, one run at a time, through `door_steps.convert` with the
  profile `synthetic`, the pinned Docling 2.99.0 in its guarded worker and Granite Docling V2 500M, on invented pictures
  (persona Dauren Alzhanov, a bakery in Almaty). The ways were patched only in a scratch copy of the module's source:
  "lower scale" sets the OCR model's scale to SPEC-118 part 1's value; "shrunk" resizes the frame (LANCZOS) to fit
  scale 3; "scale 1" sets the OCR's scale to 1; "cap lifted" sets the OCR's scale to 2 and RapidOCR's cap above the
  render. Words: the share of invented words the note returns (each counted once); lines: invented lines returned
  exactly. Time: the door's seconds per picture. Memory: the worker's peak resident memory.
  - Before (today's code): the scan, the screenshot, the photo, the Kazakh scan, a blank 3024 × 4032 photo and a
    two-page TIFF all end `docling_held /
    comparison_image_raster_limit` in 0.2 to 0.4 s, no note.
  - Scan 1224 × 1584, 10 and 11 pt at 144 dpi, tilted 0.6°, noise (frame 1224 × 1584, scale 2.872): lower scale 0.998,
    31/32, 6.3 s, 2,165 MiB; shrunk (1172 × 1516) 0.998, 31/32, 6.3 s, 2,129 MiB; scale 1 the same words, 2,005 MiB;
    cap lifted 1.000, 32/32, 6.7 s, 3,255 MiB. Granite on: 1.000, 32/32 both ways, 12.9 and 13.2 s.
  - Screenshot 1179 × 2556, 45 rows of a 16–17 px bold title, a 15–16 px grey line and a time (frame 944 × 2048,
    2.539): lower scale 0.990, 124/135 (grey lines 34/45), 8.2 s, 2,051 MiB; shrunk (798 × 1733) 0.972, 124/135, 8.4 s;
    scale 1 0.990, 125/135, 1,831 MiB; cap lifted 0.998, 133/135, 9.2 s, 3,490 MiB. Granite on: 0.999, 134/135 both
    ways, 20.0 and 20.3 s, Granite 11.6 to 11.8 s at 2,358 MiB.
  - Photo 4032 × 3024 JPEG of an A4 page (a 14 pt title, 12 lines each of 10, 9 and 8 pt; the page 0.9 of the
    height, perspective, lighting, blur, noise; 8 pt = 26 px em in the photo, 13 px in the frame) (frame 2048 × 1536,
    2.254): lower scale 0.995, 34/37 (8 pt 9/12), 6.6 s, 2,158 MiB; shrunk (1539 × 1154) 0.998, 36/37, 6.5 s; scale 1
    the same as lower scale; cap lifted 0.998, 36/37, 7.6 s, 4,743 MiB. Granite on: 0.949, 20/37 (8 pt 0.888, 2/12)
    and shrunk 0.951, 22/37; Granite 7.1 to 7.3 s, `scaled=1` on the 2048 frame.
  - Small-print sweep, the same photo framing with 10 lines each of 7, 6, 5 and 4 pt (in the frame 11.5, 9.8, 8.2 and
    6.6 px em): lower scale 0.991 (7/10), 0.620, 0.022, 0; shrunk 0.914 (3/10), 0.200, 0.045, 0; cap lifted 1.000
    (10/10), 0.957 (4/10), 0.343, 0.013 at 4,593 MiB. Granite on: 7 pt 0.752 (lower scale) and 0.703 (shrunk).
  - Kazakh A4 scan 1654 × 2339 at 200 dpi, 14 lines of 11 pt and 6 of 9 pt (frame 1448 × 2048, 2.322): lower scale
    0.765, 5/20; shrunk (1121 × 1585) 0.774, 7/20; cap lifted 0.739, 4/20; 5.5 to 6.6 s. With Granite on, both ways
    `GRANITE_READ_STARTED pages=0 kept_ocr=1`, the note is the OCR's. The OCR's errors are letters (қ read as к, ә as
    э, ұ as у), the same at every size: the recognizer's, not the scale's.
  - The same text's boxes, read at the lower scale, shrunk and with the cap lifted, agree within 2 px (scan), 4 px
    (photo) and 8 px (Kazakh) in the picture's own pixels.
  - Within the old limit: the 1000 × 1300 picture under the lower-scale code (scale 3, nothing set) gives a note byte
    for byte the same as today's.
  - Still held with the scale alone: a TIFF of two 1224 × 1584 pages, `comparison_image_aggregate_limit` (folded into
    SPEC-118 part 6 at the product session's word; measured below). A blank 3024 × 4032 photo gets a note with
    "Picture 1 not read: model_not_configured." and is counted `model_not_configured` (SPEC-118 part 4 changes both).
  - What it shows: scale 1 and the fitted scale read identically, so the OCR's scale itself changes nothing the OCR
    reads; what matters is the frame's pixels (the shrunk frame loses 7 pt print) and, for small print, RapidOCR's
    cap. Time and memory are the same for the lower scale and the shrunk frame; the cap lifted costs 1.5 to 2.2 times
    the memory and 6 to 23 % more time (deferred: T-161).
- 2026-12-15 · Decisions of the product session (relayed to the Architect for the revision of SPEC-118):
  - Granite: SPEC-115's rule stays unchanged here; a photo that reaches Granite is read by it. Today a photo gets no
    note, so Granite's reading is a gain: on small print in a photo Granite returns 0.949 of the words (20 of 37 lines)
    against 0.995 (34 of 37) from the OCR alone; on screenshots Granite reads better (0.999 against 0.990). Routing
    photos to the OCR and screenshots to Granite goes into the owner's question on phone photos after the volume run
    (DEC-102).
  - RapidOCR's 2,000 px cap: deferred, kept in T-161 ("Deferred findings of R-05").
  - Pictures with several frames are folded into this task (SPEC-118 part 6), not a task of their own.
- 2026-12-15 · Decision of the product session after reading 2 (relayed to the Architect): a scanned file never ends
  with no note, the same rule as SPEC-117's "text not read" and as nothing failing silently. For a file with several
  frames past a limit (the frame count, the 16 MiB handed to the worker, or the attempt's time, a page model's calls
  on the same deadline included): read the frames that fit, in order; publish the note with them; name in the note and
  the receipt which frames were not read and why; if not even the first frame fits, use the "text not read" label.
  The limits themselves stay. Written into SPEC-118 part 6 and AC-6, AC-7 and AC-9. Code facts it rests on: every
  frame is read by its own worker, whose timeout is the time left to the deadline it is given (`subprocess.run` kills
  it then); the first frame always fits the 16 MiB (a frame's PNG is at most 4 MiB); Granite's budget already ends
  20 s before the attempt's deadline; the web app makes a row "Partly read" only for the losses it names
  (`text_incomplete`, `picture_beside`) and lists the losses' sentences by name.
- 2026-12-15 · Decisions of the product session after reading 3 (relayed to the Architect): when nothing of a file
  was read, SPEC-090's rule stays (the earlier reader without the profile, the "text not read" label under it); a note
  read in part is told only by its limit lines, `jobs_not_run` and `image.limits`, as for `text_incomplete`; the
  inspection's whole-file refusals stay outside SPEC-118's limit paths (recorded in T-161), but under the profile each
  must show its own reason in the app's row. Code facts: today `stage_frames` raises stage `inspect` (or `unsupported`
  for `picture_unsupported` and `empty_source`), `docling_route.classify` makes it `failed` (or `held`), and under the
  profile `door_steps` stores `docling_failed` (or `docling_held`), so the row reads "Not read: the converter could
  not read the file."; the four reasons are already in the vocabulary's `reasons` and the web app's words.
- 2026-12-15 · Revision after reading 1 (Architect, Opus), no spend, the same scratch copy and driver:
  - Box past the frame (reading 1, B1). Docling's image backend renders `round(side × s)`, RapidOCR clips boxes to
    that render, Docling divides by `s`. Under the first draft's rule a 1734 × 15 strip of 17 px text running over its
    right and bottom edges, read at 2.998, failed the worker (`docling_reason=docling_worker_valueerror`, no note).
    Under SPEC-118 part 1.1's edge rule (`round(side × s) / s ≤ side` on both sides, in floating point as the worker
    computes it) it reads at 2.966: 1.0 of its words, its box ending on the strip's edges (1734, 15). An invented
    944 × 2048 frame with lines running over its right edge and a line cut by its bottom edge reads at 2.539 and at
    2.531 (2.531 under the rule), its boxes ending 0.9 to 1.2 px short of the edges in both. Over 70,554 sampled frame
    sizes above the old limit (within `MAX_EDGE` and `MAX_OUT_PIXELS`), the rule leaves no box able to pass an edge
    and the lowest scale is 2.0; 2048 × 1536, 1224 × 1584 and 1448 × 2048 keep 2.254, 2.872 and 2.322.
  - Pictures with several frames, per-frame bound (`stage_frames` checks each frame's own charge, not the sum), Granite
    on: a TIFF of five invented 1224 × 1584 scans (12 pt title, 24 lines of 11 pt, light noise) is held
    `comparison_image_raster_limit` on today's code and `comparison_image_aggregate_limit` with the lower scale and the
    sum; with the per-frame bound it gets a note in 47.0 s (the workers 29.0 s, Granite 17.3 s for 5 pages), 0.989 of
    the words, 0.979 to 0.995 per page, 112 of 125 lines; the worker's peak 2,146 MiB per frame. A TIFF of 16 such
    scans with the same noise is held `comparison_image_aggregate_limit` at its 15th frame by `STAGING_LIMIT` (16 MiB
    of staged PNG; about 1.07 MB a frame). A TIFF of 16 clean scans (staged 5.1 MB) gets a note in 141.4 s of the
    240 s deadline: the workers 94.1 s, Granite 45.5 s for 16 pages at a peak of 1,909 MiB (124 s of budget left to
    it), every page `outcome=read`, 0.985 of the words, 355 of 400 lines; `raster_bytes` summed 3,288,560,640 against
    205,535,040 a frame, the worker's peak 2,151 MiB.

## Work log

- 2026-12-15 · Architect (Opus) · Investigated, measured and wrote SPEC-118 as a draft. Stopping point: the
  specification's reading.
- 2026-12-15 · Architect (Opus) · Reading 1 of SPEC-118 (Opus): not ready, 2 blocking, 9 should-fix, 7 nits. Revised
  for all of them with the product session's three decisions (Granite reads photos; the OCR's cap to T-161; frames
  bounded one by one, folded in here); the edge rule and the per-frame bound measured on the pinned worker. Stopping
  point: reading 2.
- 2026-12-15 · Architect (Opus) · Reading 2 of SPEC-118 (Opus): not ready, 0 blocking, 2 should-fix, 4 nits. Revised
  for all of them: the no-text count taken once from the final sections; the product session's decision that a file
  past a limit gets a note naming the frames not read (part 6, AC-6, AC-9). Stopping point: reading 3.
- 2026-12-15 · Architect (Opus) · Reading 3 of SPEC-118 (Opus): not ready, 0 blocking, 1 should-fix, 5 nits. Revised
  for all of them with the product session's answers: a file of which nothing was read falls back without the profile
  (SPEC-090's rule), and a picture the inspection refuses keeps its own reason under the profile (part 7, AC-10).
  Stopping point: reading 4.
- 2026-12-15 · Orchestrator · The build (Implementer, Sonnet) and two code review rounds (Opus, Sonnet). Deviations
  from SPEC-118 as first written, each now in the spec or in T-160: the large TIFF of AC-10 has three A4 pages (about
  78 MB), enough to pass the 50 MiB source limit; AC-6(d)'s note with no chunk has the receipt `failed /
  comparison_chunks_missing` (T-160's first cause); AC-1's screenshot and phone photo may end with the receipt
  `failed / comparison_chunk_coverage_invalid` while their notes are published, because the worker's chunks leave out
  one OCR text, the same at scale 3 within the old limit (T-160's second cause; checked by the Opus reviewer with
  the real worker); a PNG cut short in its image data passes the inspection, so part 7.4 now ends such a file with
  its reason under the profile and leaves it as today without the profile (the second round's blocking finding).
  Stopping point: the second fix round, then a third review.
- 2026-12-15 · Orchestrator · Tests, three review rounds, the full suites and the live check pass; every criterion is
  accepted. Done. T-160 (the two receipt causes) and the galaxica-m sync wait, by the owner's pause.

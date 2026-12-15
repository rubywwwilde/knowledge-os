---
id: SPEC-117
title: A PDF page larger than the reader's raster limit is read at a reduced size, not held
roadmap: R-05
status: ready
created: 2026-12-15
updated: 2026-12-15
---

## What we build

**Why.** A person drops a scanned A3 drawing into a watched folder. Under the product's profile the pipeline gives it
no note at all: the log says `UNIT_FAILED reason=docling_held docling_reason=comparison_office_pdf_raster_limit`, and
the person sees only "the converter held the file back at one of its limits or checks". The volume run's pilot met
the same with an invented scan whose page is 1224 × 1584 pt (twice US Letter). "Any file becomes a note" is the
product's promise, and the file is ordinary: A3, A2, US Legal and a long receipt are all held today.

What holds it (facts of 2026-12-15, read in the code and the specifications):

- The Docling route's PDF preflight, `pdf_geometry` in `converters/docling_office_trial.py`, reckons for every page
  the render buffers of Docling's renderer at scales 1, 2 and 3 (a scanned page needs scale 3 for OCR), each 1.5 times
  the output for PDFium's bitmap. It holds the whole file `pdf_raster_limit` when one buffer passes `EDGE` (4096 px on
  an edge) or `AREA` (12 million pixels). At scale 3 the buffer is 4.5 times the page in points, so a page whose long
  side passes 910.2 pt (about 32 cm), or whose area passes 592,592 pt² (1.18 A4 pages), is held (SPEC-081 amendment 10,
  part 9: "Large page formats", kept).
- The limit is a memory bound of the worker, not a property of the page: the window account (`PIXELS` 96 million,
  `RASTER_BYTES` 384 MB) is built on it, and the worker's `guard_pdf_rasters` charges every render against it.
- One page over the limit holds the whole file. Under `MEMORY_OS_DSH_PROFILE` no earlier reader runs after a hold
  (SPEC-081 amendment 10, part 7; `door_steps.py`), so the file ends with no note. Without the profile the earlier PDF
  reader converts it after `DOCLING_FALLBACK`: it reads a text layer, and a scan only through a configured page model
  (without one, the scan ends `visual_unread`).
- The Granite specification (Granite reads scans, on the scans line's branch) expects A3 pages and reads them at about
  104 dpi, but they never reach it: the preflight holds them first.

**The idea in one example.** The scanned A3 page, 842 × 1191 pt, is scaled in place by 0.764 to 643 × 910 pt in a
copy of the file that only the worker reads. At scale 3 its render is 1930 × 2730 px, within the limit, and the OCR
reads the scan at about 165 dpi. The note is the A3 file's note: its page numbers, page sizes and every stored location
refer to the A3 page.

Measured on 2026-12-15 on invented pages with the module's PDFium (pypdfium2 5.14.0) and the pinned Docling 2.99.0 in
its guarded worker under `sandbox-exec`, no spend: scaled copies of A3 (also at `/Rotate 90`, and with an offset
CropBox), A2 and double-Letter scans pass `pdf_geometry` and the worker's `pdf-geometry-mismatch` check, and the OCR
reads their invented lines; an A3 text layer is read the same before and after; a blank A3 gives its full-page scan
and `scan-text-unavailable`; 128 A3 pages admit with a window of 2; the in-place scaling of part 1 renders identically
to the original at the matching scale and keeps an annotation. A receipt of 227 × 2400 pt becomes 86 × 910 pt, and
the OCR read none of its text (open question 2).

**Alternatives.** The request allowed scaling the page to the limit, falling back to the picture model or OCR, or both.
- Scaling alone (chosen): every reader after it (Docling's layout, its OCR, the page model's crops, Granite) works
  unchanged on a page within the limit, and it needs no model and spends nothing. Its cost: the page is read at less
  than the full resolution (A3 at about 165 dpi for OCR), and a very elongated page loses its text (part 4 says so).
- A fallback to the page model for a held file: it spends on every large page, needs a configured model (none on a
  stand without models), and still leaves the file with no Docling base, so no description.
- A fallback to the earlier reader under the profile: it is the very thing the profile turned off (only a Docling base
  is described), and it reads no scan without a page model.
- A page that still reads no text after scaling keeps its picture and says so (part 4); a page-model reading of it is
  the page model's ordinary work when one is configured, not a new fallback.

### Terms

- **Raster limit**: `EDGE` and `AREA` as `pdf_geometry` applies them, at scales 1 to 3 with the 1.5 bitmap factor.
- **Oversized page**: a page whose renders pass the raster limit.
- **Reading copy**: the PDF the worker reads when the file has an oversized page.
- **Factor**: the scale of an oversized page in the reading copy, below 1.

### Part 1 · The reading copy

1. A first pass over the original, a function of its own beside `pdf_geometry` (which does not change), checks each
   page as `pdf_geometry` does and reports every oversized page with its effective size, instead of holding at the
   first one. It holds as today for any other reason (`pdf_page_limit`, `pdf_geometry_invalid`,
   `pdf_geometry_unsupported`), whichever page it is on: a file with an oversized first page and an invalid box on a
   later page is held `pdf_geometry_invalid`, where today it is held `pdf_raster_limit` at the first page. The window
   account and `pdf_book_limit` are judged only on the PDF the worker reads.
2. For an oversized page the factor is the largest value of three decimals for which every render of the scaled page
   (scales 1 to 3, the 1.5 bitmap factor, `math.ceil` as today) stays within `EDGE` and `AREA`.
3. When the file has at least one oversized page, the route builds the reading copy: the original's bytes opened in
   PDFium and saved after each oversized page is scaled in place, about the origin, by its factor:
   - its content (`FPDFPage_TransFormWithClip`);
   - its annotations (`FPDFPage_TransformAnnots`, which moves each annotation's rectangle and appearance), and the
     QuadPoints of each annotation that has them (highlight, underline, strike-out, squiggly, link), read and written
     with `FPDFAnnot_GetAttachmentPoints` and `FPDFAnnot_SetAttachmentPoints`, so that one drawn from its points without
     an appearance stays on its text;
   - its boxes: the page's MediaBox and CropBox are both set on the page itself to its effective box
     (`page.get_bbox()`, the crop box with the page tree's inheritance, which `pdf_geometry` already uses) times the
     factor; a BleedBox, TrimBox or ArtBox on the page is set to the same scaled box (PDFium cannot remove a box, and
     none of them is read by the worker). PDFium's `get_mediabox` and `get_cropbox` do not inherit from the page tree
     (a page whose MediaBox is on `/Pages` reads as US Letter), so they are not used.

   Its `/Rotate` is not touched and no rotation is added. Every other page, and the document's outline, form, optional
   content and other structures, are kept as they are. A polygon, polyline or line annotation keeps its points unscaled
   (PDFium cannot write them); without an appearance stream PDFium draws it neither on the original nor on the copy
   (measured in reading 3), and with one its appearance moves with its rectangle, so the copy shows what the original
   shows.

   **A known limit: pattern fills** (found in the code review of T-154). `FPDFPage_TransFormWithClip` also changes the
   matrix of each pattern in the page's resources. Where pages share their resources, a pattern is changed once per
   scaled page and on a page that is not scaled as well (measured: an unscaled A4 page beside an A3 page renders with a
   mean difference of 31.7, two A3 pages sharing resources 17.5 each); where the resources are inherited from `/Pages`,
   PDFium leaves the pattern as it was (17.5). PDFium's interface cannot give a page its own copy of its resources. A
   way around it exists in the same document (measured in the second round of the code review): the scaled page's
   drawing becomes a form object (`FPDF_NewXObjectFromPage`, `FPDF_NewFormObjectFromXObject`), placed scaled, and the
   page's content is generated again; the outline and the form stay. It draws all four pattern cases exactly (0.00),
   and the worker read the page's text whole. It is not taken in this fix: pages with an offset or inherited CropBox
   and with every box set then differ by 1.03 (AC-3 allows 1), tagged content and duplicated resources are untried
   risks, and it has not been tried on scans or annotations. It is a follow-up for the product session. A pattern is a
   fill such as hatching on a drawing: the page's text and its other content are scaled right, so what is read changes
   only where text lies on a pattern fill. A test pins the limit: the copy is admitted and the text of both pages
   reads.
4. `pdf_geometry` runs on the reading copy and its result is the admission's preflight (`preflight.pages` is the
   copy's; the worker is bound to it). The copy is the bytes the worker reads (`admission.wire`). The page count, the
   window account and every hold apply to the copy as they apply to a PDF today. The module's own text reading
   (`pdf_text.extract_text`, `layer_only`) still reads the original.
5. The file is held `pdf_raster_limit`, as today, with the facts of the first oversized page and one more fact,
   `copy`, when the copy is not admitted: `unbuilt` (PDFium could not build or save it), `over_limit` (its
   `pdf_geometry` still holds `pdf_raster_limit`) or `over_input` (it passes the worker's input limit, 32 MiB). A hold
   of today, with no oversized page, has no `copy` fact.
6. The copy lives only in memory and in the worker's input; it is not stored.
7. A PDF PDFium opens only with a password is held `encrypted_pdf` as today, before any copy. One with an owner
   password only (it opens without one) is copied like any other; a copy PDFium cannot save is `copy=unbuilt`.

### Part 2 · Locations refer to the person's file

Through the conversion every box is in the copy's points: the worker's items, the crops the host takes for picture
readings (from the copy, so that one coordinate space runs through the conversion), Granite's scan picture and its
boxes, and `keep_one_reading`. Once `keep_one_reading` has run (on the Granite branch: after its last call, the one
after a Granite failure), and before the receipt is written, the records `render_office` returns are mapped to the
original's points for each scaled page:

- every box field: an item's `location.bbox`, `location.regions`, a list's member boxes, `office.slots[].bbox`,
  `metrics.ocr_regions`, and the location of each `metrics.losses` entry;
- each box object is mapped once: a picture item's `location` and its slot share one `bbox` object after `reconcile`,
  so the mapping builds new boxes (or tracks the objects it has mapped) and never scales a shared box twice;
- each coordinate is multiplied by the ratio of the original's size to the copy's size on its own axis (width for x,
  height for y), then clamped to the original page;
- every `page_width` and `page_height` on a scaled page becomes the original's, a list's members included.

The same point, once per conversion, is where part 4 counts an unread scan: on the Granite branch `keep_one_reading`
may run twice (again after a Granite failure), and the count must not.

Page numbers do not change. The receipt's `office.preflight` gains `scaled: [{page, factor, width, height,
copy_width, copy_height}]` (the original's and the copy's sizes in points), which the scenario readers that compare
the receipt with the original (`scenarios/check_docling_office_comparison.py`) use for those pages.

### Part 3 · What is logged

- `PDF_PAGES_SCALED` (importance 8), once per file whose copy is admitted, after its preflight: `pages` (how many were
  scaled), `smallest_factor` and `largest_side_pt` (the largest side of the scaled pages in the original, rounded to a
  point).
- The hold of part 1.5 carries `copy` in `DOCLING_OFFICE_HELD`'s facts and in the receipt's `office.preflight`.
- Nothing in the note's text changes for a scaled page whose text was read.

### Part 4 · A scan whose text cannot be read says so

Today a full-page scan's picture is labelled "Full-page scan · page N" by the worker and shown as the picture's alt
text in the note; when its page gives no text, the worker reports `scan-text-unavailable` only into the receipt's
`metrics.losses`, which no person reads. A full-page scan is also a picture slot: the page job's reason for a slot it
did not read (`model_not_configured` when no page model is set, or the model's refusal) is counted by
`note_unread_crops`, so the person sees "1 picture or page was not read (no page model is set up)", which does not say
that the page has no text.

1. A full-page scan whose page ends with no text item from any reader (the OCR, the page model, Granite) keeps its
   picture, and its label says, in words a person reads, that no text could be read from the scan on that page; on a
   scaled page it also says that the page was read at a reduced size, as a whole percent of its size (the factor ×
   100, rounded half up, at most 99, so a scaled page never reads 100 %). This holds for every full-page scan, scaled
   or not (the product session's answer to open question 1). The label is set in `keep_one_reading`; setting it again
   on Granite's second call changes nothing.
2. Such a page is counted once, with one reason. `note_unread_crops`, which today runs in `prepare_office` right after
   `read_office_slots` (before Granite and `keep_one_reading`), moves to part 2's single point and counts each unread
   slot once there; for a full-page scan whose page ends with no text it counts `no_ocr` in place of the slot's
   page-job reason. The convert stage's `jobs_not_run` then says `no_ocr` for it, and the web app's row and the line
   under the note say that no text was recognised on a page (SPEC-111's words for `no_ocr`). A scan whose page has
   text keeps today's count and reason. Two changes follow and are intended: for a page with no text, a page model's
   refusal (`egress_not_allowed`, `model_budget` and the like) is replaced by `no_ocr`, since what the person needs is
   that the page has no text (the refusal stays in the log's `MODEL_JOB_NOT_RUN` of the page job); and a page the page
   model abstained on, not counted today, is counted `no_ocr` when nothing else read it.
3. The label is picture alt text, which is not eligible text for a description: a note with no other text is skipped
   as today (`no_eligible_text`).
4. A page whose text is only partly read (a very tall page, open question 2) is not marked: the label speaks only when
   nothing was read.

### Part 5 · What else changes, and what does not

- Without the profile, a file with an oversized page now takes the Docling route instead of `DOCLING_FALLBACK` to the
  earlier reader, as any qualified PDF does.
- An item already stored `failed / docling_held` for this reason stays as it is. It gets a note through `again` (a full
  conversion on the current route) or when the file is dropped again; the pilot's file and any A3 scan already held
  become notes that way.
- A scaled page's stored picture is the copy's render at scale 2 (for A3, 1287 × 1820 px).
- With Granite on, Granite reads a scaled scan from the copy's picture, which it scales to its 2.1 megapixels as it
  does an A3 page today.
- **A known limit: a very tall page.** A tall narrow page is scaled until its long side is 910 pt, so its text shrinks
  with it. Measured on 2026-12-15 with the guarded worker on invented scans (T-154's Evidence): the text survives while
  it stays at about 4 pt or more after scaling. A receipt 80 mm wide with 8.5 pt text, or a phone screenshot 390 pt
  wide with 15 pt text, reads whole up to a height of about 8 times its width (1:8); from about 1:12 lines are lost
  (85 to 94 % of the words still read), at 1:16 half of the words (one line in ten), at 1:24 everything. Those pages
  were clean renders; a worn thermal receipt fails sooner. Such a page is not cut into several pages in this
  specification (the product session's answer to open question 2): when nothing is read, part 4 says so; a partial
  loss is not marked.
- Unchanged: the raster limit, the window account and the worker's guard keep their values; a `UserUnit` page, an
  invalid page box, more than 128 pages and every other hold of SPEC-081 amendment 10 hold as today; the image route's
  raster guard (SPEC-090; the known limit of the Granite specification's Amendment 3) is a separate guard on pictures
  and is not part of this specification.

### Example

`scan-01.pdf`, one page of 1224 × 1584 pt with a scanned picture of invented text. Today: `UNIT_FAILED
reason=docling_held`, no note. After: `PDF_PAGES_SCALED pages=1 smallest_factor=0.552 largest_side_pt=1584`, the worker
reads a page of 676 × 874 pt, the OCR reads the invented lines, and the note is the scan's note with page 1 and its
boxes and page size in the original's points.

## Acceptance criteria

### AC-1 · An oversized scan is read, not held

- **Verified by:** unit tests of the route with invented scanned PDFs (an A3 page of 842 × 1191 pt and a double-Letter
  page of 1224 × 1584 pt, lines of invented text), with the profile and the pinned Docling worker, Granite off; and the
  live check of T-154.
- **Passes when:** each file gets a note whose body holds the invented lines as the OCR read them (or Granite, when it
  is on), with no `docling_held`; on the code before the change both end `docling_held` with
  `comparison_office_pdf_raster_limit`.
- **Trace:** `PDF_PAGES_SCALED`, the preflight admitted, no `DOCLING_OFFICE_HELD` and no `UNIT_FAILED`.

### AC-2 · The factor is the largest that fits, and the first pass sees every page

- **Verified by:** unit tests of the factor and of the first pass.
- **Passes when:** for pages of A3, A2, double Letter (0.552), US Legal and 227 × 2400 pt, the factor's renders pass
  `pdf_geometry` and the factor plus 0.001 does not; a page within the limit is not scaled; a file with pages of mixed
  sizes scales only its oversized pages and reports all of them; a PDF with no oversized page is sent to the worker
  byte for byte as today; `pdf_geometry` itself and its tests are unchanged.
- **Trace:** `PDF_PAGES_SCALED` with `pages` equal to the oversized pages and the smallest factor.

### AC-3 · The page keeps what it shows

- **Verified by:** tests with the pinned worker on invented A3 pages: a text layer, `/Rotate 90`, an offset CropBox,
  a MediaBox inherited from `/Pages` (none on the page), a CropBox inherited from `/Pages`, an annotation with an
  appearance, and a highlight with QuadPoints and no appearance; and a file with an outline and a form field.
- **Passes when:** the text layer reads as the same text on an A4 page; the rotated, cropped and inherited-box pages
  read their lines, pass the worker's `pdf-geometry-mismatch` check, and render (scaled back to the original's size)
  within a mean pixel difference of 1 of the original; the annotation and the highlight are drawn over the same text as
  in the original; the unscaled page renders identically (unless it shares a pattern fill's resources with a scaled
  page: part 1.3's known limit, which also holds for the scaled page itself), and the outline's titles and the form's
  field names are the same as the original's.
- **Trace:** `PDF_PAGES_SCALED`, and the preflight admitted on the copy.

### AC-4 · Locations and sizes are the original's

- **Verified by:** tests of the mapping on the records `render_office` returns, and search's metadata built from the
  note.
- **Passes when:** every box field of part 2 on a scaled page lies within the original page, equals the copy's box
  times the per-axis ratio within 0.01 pt (before the clamp), and every `page_width` and `page_height` on it is the
  original's, a list's members included; a picture slot's box, shared with its item, is mapped once; page numbers are
  unchanged; a page not scaled keeps its boxes exactly; search keeps the note's locations (no
  `metadata_location_invalid`); the receipt's `scaled` list names each scaled page with both sizes.
- **Trace:** `PDF_PAGES_SCALED`; no `metadata_location_invalid` from search.

### AC-5 · A scan that reads no text says so

- **Verified by:** tests with a blank scanned page at A4 and a blank scanned A3 page, no page model, Granite off; and
  the same two with a second, Granite-failure call of `keep_one_reading` (on the Granite branch).
- **Passes when:** each picture's label says no text could be read from the scan on its page, and the A3 one says it
  was read at 76 % of its size; each page is counted once in `jobs_not_run`, as `no_ocr` and with no
  `model_not_configured` for its slot, also after the second call; a scan whose page the OCR read keeps today's label,
  count and reason; on the code before the change the A4 label is "Full-page scan · page 1" and the page is counted
  `model_not_configured`, and the A3 file is held.
- **Trace:** `MODEL_JOB_NOT_RUN` with `reason=no_ocr` and `units=1` for each such page.

### AC-6 · What still holds says why

- **Verified by:** tests with a PDF over 128 pages, a `UserUnit` page, an invalid page box, and a copy builder made to
  fail, to stay over the limit and to pass 32 MiB.
- **Passes when:** the first three hold as today with no `copy` fact; the last three hold `pdf_raster_limit` with
  `copy=unbuilt`, `copy=over_limit` and `copy=over_input`.
- **Trace:** `DOCLING_OFFICE_HELD` with the reason and, for a copy, the `copy` fact.

### AC-7 · Without the profile, and for an item already held

- **Verified by:** a test without `MEMORY_OS_DSH_PROFILE`, and a test of `again` on an item stored `docling_held`.
- **Passes when:** without the profile an A3 scan takes the Docling route, with no `DOCLING_FALLBACK`; `again` on the
  stored held item gives it a note.
- **Trace:** `CONVERT_ROUTE_FINISHED route=docling`, and for `again` a `restarted` event then the same line.

## Scope of change

- `converters/docling_office_trial.py`: the first pass, the factor, the reading copy in `admit`, the mapping after
  `keep_one_reading`, the scan label and the `no_ocr` count.
- `converters/docling_comparison.py`: the receipt's `scaled` list and the `copy` fact of a hold.
- The log vocabulary (`host_vocabulary.json`) and the server's line schema and key sets: the event `PDF_PAGES_SCALED`
  with `pages`, `smallest_factor` and `largest_side_pt`, and the hold's `copy` key with its values `unbuilt`,
  `over_limit` and `over_input` (the tests' collector in `conftest.py` refuses an unknown key).
- `pdf_geometry` and its test of the raster limit (`tests/test_docling_office_trial.py`) do not change; the first pass
  is a function of its own.
- Tests and fixtures that assert today's hold and change with it: `tests/test_docling_holds_a10.py`
  (`test_a_pdf_of_129_pages_and_an_a3_pdf_are_still_held`, whose A3 half becomes AC-1), the `native-950.pdf` fixture of
  `scenarios/docling_office_fixtures.py`, and the receipt reader of `scenarios/check_docling_office_comparison.py`.
- SPEC-081: its table row for `pdf_raster_limit` and its acceptance item "an A3 PDF: `pdf_raster_limit`" change by an
  amendment that names this specification, following "Changing a ready specification".
- Written after the Granite route (on the scans line's branch) is in `main`, as it changes `keep_one_reading` and the
  scan path.

## Open questions

1. [answered] **Does part 4 mark every unread full-page scan, not only a scaled one?** The product session answered on
   2026-12-15: yes, one rule for every scan from which nothing was read.
2. [answered] **A very tall page.** The product session answered on 2026-12-15: it is not cut into pages in this fix and
   is named as a known limit; the measurement it asked for is in part 5 ("A known limit: a very tall page") and in
   T-154's Evidence. Whether cutting such a page is worth a task of its own is the product session's to decide.

### Reading 1, 2026-12-15

Opus: not ready, 3 blocking, 8 should-fix, 8 nits. The blocking findings were the criteria's form, where and how boxes
are mapped back (the Granite picture and the page model's crops, search's page size), and annotations and document
structures lost by a copy built from form objects. The revision answered all of them: the method's criteria, part 2's
single mapping after `keep_one_reading`, and part 1.3's in-place scaling.

### Reading 2, 2026-12-15

Opus: not ready, 2 blocking, 3 should-fix, 7 nits; every finding of reading 1 answered. The blocking findings were
page boxes inherited from the page tree (PDFium's box getters do not inherit, so an A3 page whose MediaBox is on
`/Pages` was copied as a Letter corner) and part 4's count colliding with the slot's existing `model_not_configured`
count. The revision answers all of them: the effective box `get_bbox()` for both boxes, one reason per page counted at
the single mapping point, each box object mapped once, QuadPoints scaled, every page size, the Trace lines, the log
keys in the scope, and owner-password-only files.

### Reading 3, 2026-12-15

Opus: ready once one sentence is fixed; 0 blocking, 1 should-fix, 3 nits; every finding of reading 2 answered, the
QuadPoints rewrite measured identical to the original on a highlight with and without an appearance and on ink. The
should-fix was where part 4's count runs (`note_unread_crops` runs before the single point today); the nits were the
polygon limit, which does not exist, the words of part 5's figures, and what replacing a slot's reason changes. All
four are answered in the text, and the specification is `ready`.

### The code review of T-154, 2026-12-15

Two reviewers (Opus, Sonnet) of the built change: 0 blocking. Changed here to match: part 1.1 names the order of the
holds, part 1.3 sets a BleedBox, TrimBox or ArtBox to the scaled box (PDFium cannot remove one) and records the
pattern fills as a known limit, part 4.1 caps the percent at 99. AC-3 accepts a page with a shared or inherited
pattern fill outside its render bound, by that limit; nothing else the criteria accept changes.

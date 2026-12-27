---
id: SPEC-121
title: A note keeps every line the table model left out, and its receipt is true about chunks
roadmap: R-05
status: ready
created: 2026-12-16
updated: 2026-12-16
---

## What we build

**Why.** Dauren Alzhanov photographs a supplier list and takes phone screenshots of his bakery's orders. On the Docling
default route (SPEC-090) three different faults sit behind what T-160 called "a published note with a false receipt":

1. **Lines are lost before the note is written, and no receipt says so.** In a screenshot in which Docling's layout
   model finds a table, the table model (TableFormer) leaves out some lines the OCR read, and Docling drops them. They
   are not in the note, so search cannot find them. The receipt does not notice: the screenshot of seed 5 loses 5
   lines with a receipt that would be `ready`, and the same screenshots saved as a one-page scanned PDF lose lines with
   a `ready` receipt.
2. **A heading line makes the receipt `failed` though nothing is lost.** When the layout model labels a line of a
   picture `section_header` (the title line of a phone photo or screenshot), Docling's chunker carries that line only as
   the heading of the next chunks, never as a chunk item. The image route has no rule for that, so its coverage check
   ends the receipt `failed / comparison_chunk_coverage_invalid`. The line is in the note and in search. This, not a
   lost row, is the failure T-159's route test allows for the screenshot and the photo.
3. **A note with nothing to chunk gets `failed / comparison_chunks_missing`.** A blank picture, a TIFF whose frames have
   no text, a picture whose only line is a heading, a PDF page of one heading, or a blank scan is published, but the
   receipt says `failed` because there are 0 chunks.

The product session asked first for the lost row, then for the false status. Its assumption "once the row is kept, the
coverage check passes on its own" does not hold: faults 1 and 2 are independent (measured below), so this
specification fixes both, then fault 3.

Words are counted as a multiset (the OCR cells' words minus the words of every item's text and table cell), so a short
lost line cannot hide as part of another text. **Measured on 2026-12-16**, no spend, with the pinned Docling 2.99.0 worker and tokenizer, Granite off, on the
invented pictures of `tests/spec118_pictures.py` normalized as the host does (`visual_input.normalize_picture`), through
`door_steps.convert` with the profile and directly in the pinned interpreter (the scratch probes of T-160's Evidence).

| Invented input | OCR lines | Lost from the document (fault 1): lines (words) | Heading lines no chunk names (fault 2) | Receipt today |
|---|---|---|---|---|
| screenshot, seed 2 (T-159's) | 90 | 2 (23) | 1 (`#/texts/0`, the title) | `failed / comparison_chunk_coverage_invalid` |
| screenshot, seeds 3, 4, 5 | 90 each | 2 (42), 8 (96), 5 (52) | 1, 1, 0 | seed 5 has no coverage failure: its 5 lost lines pass unnoticed |
| screenshot, seed 9 (the Verifier's) | 90 | 4 (65) | — | — |
| screenshot, seeds 6, 7, 8 | 90 each | 0 (seeds 6 and 7 have no table; seed 8 has one and loses nothing) | 0, 14, 0 | — |
| photo, seeds 3 (T-159's), 5, 6, 7 | 37 each | 0 | 1 each (the title line) | seed 3: `failed / comparison_chunk_coverage_invalid` |
| scan, seeds 1, 2, 3 | 32 each | 0 | 0 | `ready` |
| TIFF of 2 scans (`tiff(2)`) | — | 0 | 1 (page 1's title) | `failed / comparison_chunk_coverage_invalid` |
| screenshot seeds 4 and 5 as a one-page scanned PDF at 150 dpi, on the route (the scaled reading copy of SPEC-117) | 90 each | 7 (105) and 7 (122) | 0 (the PDF route's rule covers headings) | `ready` |
| the page with text below (`tests/fixtures/spec121/page-with-text-below.pdf`), on the route | 93 | 4 (61) | 0 | `ready` |
| blank photo, blank TIFF of 2 frames, a picture whose one line is a heading | — | — | — | `failed / comparison_chunks_missing`, 0 chunks |
| A4 and A3 PDFs of one heading line ("Weekly Order"), A3 page with a heading and a filled square, blank A4 scan | — | — | — | `failed / comparison_chunks_missing`, 0 chunks |

With Granite on, Granite's reading replaces the OCR items of a picture, so the seed-2 screenshot and the seed-3 photo
get `ready` receipts: that is why T-159's live stand saw `ready` for the same builders. A Kazakh picture keeps its OCR
items under Granite (SPEC-115), so fault 2 reaches it with Granite on.

### Root cause of fault 1: the table model's cell matching drops OCR lines

The worker runs Docling with `TableStructureOptions(mode=ACCURATE, do_cell_matching=True)`
(`converters/docling_structured_child.py:123`). Docling hands the table model the text cells of the table's layout
cluster; with cell matching, a text cell that no predicted table cell takes (including TableFormer's own orphan pickup)
is in no table cell, and Docling's assembly writes the table only from its cells, so the line is in no item at all
(`docling/models/stages/table_structure/table_structure_model.py`, lines 227–300 in the pinned runtime). In the seed-2
screenshot the table model predicts 43 rows; its cells cover y 1,619–1,679 and then 1,723–1,783 px of the frame, and
the two OCR lines at y 1,680–1,697 ("Wednesday walnuts supplier balance …") and 1,705–1,722 ("Night shift tray 253")
lie in that gap, inside the table's layout cluster. Neither the worker nor the host compares the OCR's lines with what
the table holds, and the coverage check (`docling_comparison.project`) compares chunks with items, never items with the
OCR, so the loss is silent.

The same Docling step serves every page the layout model finds a table on: standalone pictures and PDF pages, scanned or
with a text layer (on a page with a text layer the table model is fed word cells). DOCX, PPTX, XLSX, CSV, HTML and EPUB
take their tables from the file's own structure and never run the table model: they cannot lose a line this way.
Captions and a lone title are not in a table cluster and are not lost by this step (fault 2 is their only effect).

The rule this specification adds was checked against what was lost, by word multiset: on the screenshots of seeds 2,
3, 4, 5, 8 and 9 it picks cells holding exactly the 23, 42, 96, 52, 0 and 65 lost words (no lost word missed, no kept
word picked). A prototype in the pinned interpreter that applied it before chunking left 0 words out of the items of
those screenshots, with no word added twice and every recovered item in a chunk. On the three scanned PDFs, through
the route (`prepare_office`, which gives the worker SPEC-117's scaled reading copy of these tall pages, logged
`PDF_PAGES_SCALED`), the Verifier's reading 3 applied the rule to the copies the host sends: it picks the 7, 7 and 4
lost lines, leaves 0 of the 105, 122 and 61 lost words out, adds none, counts 0 under 1.7, and moves no other item.
(Called directly on the original PDFs, without the copy, the worker sees other pixels and loses other lines: 66, 152
and 51 words. Only the route's figures count.)

### Root cause of fault 2: the image route lacks the PDF route's heading rule

Docling's `HybridChunker` (docling-core 2.82.0) never puts a `title` or `section_header` item in a chunk's `doc_items`;
it carries its text in the `headings` of the chunks that follow (measured: the seed-2 screenshot's 8 chunks all name
only `#/tables/0` with `headings=["Dauren Alzhanov invoice 955"]`; the seed-3 photo's 3 chunks name `#/texts/1–3` with
the title as heading). The PDF and Office route already knows this: `chunk_document`
(`docling_structured_child.py:964–985`, the comment at :977) marks an item no chunk names a supplement when it is a
heading, a picture, a caption or a text inside a picture. The image route's `extract_png`
(`converters/docling_image_trial.py:157–177`) maps every text item to a `paragraph` with its Docling `label`, takes the
chunks as they are, and marks nothing, so `project` (`docling_comparison.py:350–351`) finds the title uncovered and
raises `comparison_chunk_coverage_invalid`. A picture whose only line is a heading has items and no chunk at all, and
`docling_image_trial.py:595–596` and :710–711 end it `comparison_chunks_missing`.

### Root cause of fault 3: `project` calls 0 chunks a failure even when nothing needs one

`project` (`docling_comparison.py:326`) raises `comparison_chunks_missing` whenever the worker proposed no chunk, before
it looks at the records. When every record is a supplement (the generated "Picture 1" heading and "No text could be
read from picture 1."; a PDF page's heading and picture; a blank scan's picture), nothing in the note needs a chunk:
coverage is already complete. The receipt is then `failed` (the trial, text, CSV and web routes log it at importance 10,
`docling_comparison.py:538, :633, :727, :853`), while the note is published.

### Who reads the receipt's status and chunks (checked in the code on 2026-12-16)

- **Describe (the Harness).** `harness_structured.load_receipt` (`harness_structured.py:14–15, :55`) accepts `ready`
  and the three chunk reasons alike and reads only items, spans and digests. The passes route calls
  `harness_validation.prepare` with `chunks=None` (`harness_passes.py:1097`); the one check that would refuse an empty
  chunk list (`harness_validation._section_starts`, :456–459) is reached only with a receipt passed as `chunks`, which no
  caller in `src` does.
- **Search** never reads the receipt: it cuts the note's bytes itself (`apps/search/src/kos_search/cut.py`,
  `cut_note`). Measured with search's own cutter on today's notes: the blank photo gives 1 unit, the blank TIFF 2, the
  heading-only picture 1 unit holding its heading, the seed-2 screenshot 4 units of which one holds its title, the seed-3
  photo 3 units, one holding its title. So fault 2's line is found by search today, and fault 1's lines cannot be.
- **The web app, `GET /v1/notes` and the host's verification** carry no receipt status: the server relays the
  pipeline's log lines (their reasons are in `tests/fixtures/host_vocabulary.json`) and reads the note and its stages.
- **The log**: `DOCLING_COMPARISON_HANDOFF` (`outcome`, `reason` or `docling_reason`, `count`).

So the true status for a note with nothing to chunk is `ready` with `chunks: []`: no reader treats it differently from
today's accepted `failed`, and the log stops reporting a failure that did not happen. A note with content and no chunk
keeps its failure.

### What changes

**Part 1. Every text cell the table model left out becomes a line right after its table, under a label.**

*1.1 Which cells.* In the worker, after Docling converts a picture or a window of PDF pages and before items are made
and chunked, for each table the table model predicted on each page, a text cell of the table's layout cluster is
**left out** when all three hold: its box shares no area with the box of any of the table's cells; its
whitespace-normalized text occurs in none of the table's cells' whitespace-normalized texts; and no other top-level layout
cluster of the page holds it (`page.predictions.layout.clusters`, the clusters the document's items come from; the
table's own child clusters do not count), so a line a picture region also holds is never written twice.

*1.2 What they become.* Each left-out cell becomes a Docling text item (label `text`, the cell's text, its own box on
that page) inserted into the document right after the table, the cells of one table in reading order (top to bottom,
then left to right). It gets its own `#/texts/N` reference, appended after the document's existing references, so no
other reference changes; it is chunked like any text. The worker marks it as its table's: on the PDF route its item's
location has `table_text_for: "#/tables/K"` (shifted by `renumber` like `caption_for`); on the image route the reply
row carries `table_text_for` with the table's reference, which `unit_items` checks names a table of the same reply
and keeps, prefixed, in the item's location.

*1.3 The limit, named.* A recovered line's row and column are not known: the table model is what would have said
them, and it did not take the line. So a recovered line is never put into a cell or a row; it stays a paragraph of
the note after the table, and the table's rows stay exactly as Docling built them.

*1.4 The label.* Right before the recovered lines of each table the note has one generated line, exactly:
`Lines read inside the table above that could not be placed in its cells:`. The words are fixed here, not only their
meaning (08 asks for the meaning), because the product chose this mark and AC-1 to AC-3 compare exact bytes. It is a
paragraph and a supplement, like the note's other labels ("Figure in picture N", Granite's label), with
`table_text_for` naming its table in its location. On the image route the host makes it in `unit_items` from the rows
marked `table_text_for`: id `picture-N/#/tables/K:table-text`, top-level `supplement: true`, location `{"picture": N,
"origin": "generated", "table_text_for": …}`. On the PDF route the worker makes it after `render_items`: id
`#/tables/K:table-text` (which `renumber` shifts), top-level `supplement: true`, location with the table's `page` and
`bbox`, `supplement: "table-text-label"` and `table_text_for`, the form `full-page-scan` items have
(`docling_structured_child.py:843–845`). Because it carries its table's `page`, the PDF route's replacement of a scan
page by Granite or the page model, which removes every non-picture item of that page
(`docling_office_trial.py:1644–1648`), removes it with its lines, and `order_pdf_items` never files it under no page. What it changes: the note's bytes only where lines were recovered
(one line per such table); nothing where nothing was recovered; the coverage check not at all (a supplement); search
gets its words in the unit that holds the recovered lines; the Harness reads it as it reads the other labels.

*1.5 Where they go, one statement.* In the note a table is followed at once by its label and then its recovered lines,
before anything else that followed the table. On a PDF page the page's reading order is computed exactly as today,
without the label and the recovered lines (`order_pdf_page`, `order_picture_text` and the `docling_order` metric see
today's items), and they are inserted right after their table in the ordered page, so no other item moves. On a picture
the worker's document order already puts them there.

*1.6 Under Granite.* When Granite's reading replaces a picture's or a scanned page's OCR items (SPEC-115), the recovered
lines are OCR items like the others: they are in Granite's alignment input (`ocr_items`) and are replaced with the rest,
and the label goes with them (no label without its lines): on a picture `compose` drops it with the OCR rows; on a
PDF page the existing replacement drops it by its `page` (1.4). A Granite note can therefore differ from today's only on a
picture or page where lines were recovered (its alignment saw more OCR words). Where Granite keeps the OCR (a Kazakh
picture), lines and label stay.

*1.7 What is left, counted.* After the recovery the worker counts, per table, the words of its layout cluster's cells
that are in no item: not in the table's cells, not in its recovered lines, and not held by another top-level cluster of
the page (a cell 1.1's third condition kept out is another item's text, so it is not counted), as a multiset. A loss the rule could not recover (a
short line whose text happens to occur in a cell, a line whose box touches a cell that did not take it) is thus
counted, never silent. In the measured cases the count is 0.

*1.8 In the receipt.* The worker's reply metrics carry, per picture, `table_text_recovered` (lines) and
`table_text_dropped` (words, 1.7); for a PDF a list `table_text: [{"page": N, "table": "#/tables/K", "lines": n,
"dropped": m}]` (table references shifted by `renumber`), each only when a number is above 0. The image receipt writes
them as `image.pixels[N].table_text_recovered` and `.table_text_dropped`, whether or not Granite then replaced the OCR
items; the office receipt carries the worker's `metrics.table_text`. Counts, not item ids, so no receipt names an item
Granite replaced.

**Part 2. A picture's heading line that no chunk names is a supplement, as on a PDF page.** In the image route, the
worker marks a reply row that no chunk names a supplement when it is a heading (Docling label `title` or
`section_header`), a caption another item owns, or a text inside a picture region: the predicate `chunk_document`
applies (`docling_structured_child.py:978–984`), written once and used by both. The PDF and Office predicate stays
exactly as it is (a caption counts only when owned, `caption_for`), so PDF and Office receipts do not change by part 2;
`unit_items` accepts a row's boolean `supplement` and keeps it. The mark changes no byte of the note; `project` then attaches the
line to the chunk that follows it in the same section (`attach_leading_supplements`, as today for the generated
heading). An item of any other label that no chunk names still fails coverage. The check at
`docling_image_trial.py:595` counts a picture as missing its chunks only when it has an item that is not a supplement
and no chunk.

**Part 3. Nothing to chunk is not a failure.** `project` returns `[]` when the worker proposed no chunk and every
record is a supplement; the receipt is `ready`, `reason: null`, `chunks: []`. When the worker proposed no chunk and a
record is not a supplement, or the body has no record at all, `comparison_chunks_missing` stays. The other chunk
failures stay as they are.

**Unchanged.** `do_cell_matching` stays `True` and no pin changes (Docling, docling-core, the layout and table weights,
`LAYOUT_OCR`, `PINS`): the tables Docling builds are the same, so a note in which no line was left out is the same
bytes as today (checked by AC-3: `OLD_NOTE_SHA256` of `test_spec118_route.py`, the seed-1 scan, the seed-3 photo, the
seed-8 screenshot, the A4 and A3 one-line PDFs). Parts 2 and 3 change no note byte at all: only the receipt's status,
chunks and supplement marks. Granite's reading (but for 1.6), the page model, the raster limits, the Harness, search, the server and
the web app are untouched. Office, HTML, EPUB and CSV receipts change only by part 3, where it applies.

**[Logs](../architecture/LOGGING.md)**.

- New `DOCLING_TABLE_TEXT_RECOVERED`, importance 8 (a recovered problem), once per conversion when at least one line
  was recovered or one word is left (1.7), after the worker's reply and before `DOCLING_COMPARISON_HANDOFF`: `kind`
  (`image` or `pdf`), `pictures` or `pages` (how many had either), `tables`, `lines` (recovered), `dropped` (words still
  in no item). Keys the host already knows (`dropped` is a counter in `tests/fixtures/host_vocabulary.json`); no text.
- `DOCLING_COMPARISON_HANDOFF` keeps its form. For a note with nothing to chunk it says `outcome=ready count=0` at
  the route's importance for success (8, the image route 9), where today it says `outcome=failed
  reason|docling_reason=comparison_chunks_missing` (at importance 10 on the trial, text, CSV and web routes).
- No new reason code; `comparison_chunks_missing` and `comparison_chunk_coverage_invalid` stay in the vocabulary for
  the cases they still name.

## Acceptance criteria

AC-1, AC-2 and AC-9 (fault 1), AC-4 (fault 2), AC-6 (fault 3) and AC-10 (the worker's rules) fail on the code before
the change, as measured where measured; each
"Passes when" says what that code gives. AC-3, AC-5 and AC-7 guard what must not change and pass on that code by design.
"Lost words" is always the multiset measure of "Measured on 2026-12-16".

### AC-1 · A screenshot whose table loses lines today keeps every line the OCR read, under the table's label

- **Verified by:** the invented screenshots of seeds 2, 3, 4 and 5 (`spec118_pictures.screenshot`) through
  `door_steps.convert` with the pinned worker, the profile and Granite off (`tests/spec118_route.py`'s `stand`),
  spying the worker's reply; and `tests/test_spec121_worker.py`, a new test module that runs the worker's own functions
  in the pinned interpreter (`MEMORY_OS_T325_PYTHON`, skipped without it, like `test_docling_holds_a10`) on the same
  normalized frames and counts the page's OCR words against the Docling document's words after the repair.
- **Passes when:** 0 words lost and 0 words added on each of the four (the code before the change loses 23, 42, 96 and
  52). The seed-2 note's body holds "Night shift tray 253" and the line beginning "Wednesday walnuts supplier balance",
  which it does not before the change. Each note has, right after its table, exactly one label line `Lines read inside
  the table above that could not be placed in its cells:`, then the recovered lines (2, 2, 8, 5), then whatever
  followed the table before; the table's rows are those of the note before the change. Each recovered line is in one
  of the receipt's chunks; the label is a supplement. The receipt has `image.pixels["1"].table_text_recovered` 2, 2, 8,
  5 and no `table_text_dropped`.
- **Trace:** `DOCLING_TABLE_TEXT_RECOVERED kind=image pictures=1 tables=1 lines=2 dropped=0` (8, 5 lines for seeds 4,
  5; 2 for seed 3), then `DOCLING_COMPARISON_HANDOFF`.

### AC-2 · A scanned PDF page whose table loses lines today keeps every line the OCR read, and nothing else moves

- **Verified by:** the screenshots of seeds 4 and 5 saved as a one-page PDF at 150 dpi (Pillow), and the page with text
  below, kept as the fixture `tests/fixtures/spec121/page-with-text-below.pdf` (457,416 bytes, SHA-256
  `72ad4094a38247cb971c8864e11933028232b1d8a82de24c58b01ab62218c006`; the test checks the digest first). It is invented
  and was built so: `spec118_pictures.screenshot(seed=5)` converted to RGB and pasted at (0, 0) on a white RGB page of
  1179 × 2976 px; three lines drawn in `spec118_pictures.ARIAL` at 30 px, fill (20, 20, 20), at (48, 2600), (48, 2660)
  and (48, 2720): "Delivery checked by Dauren Alzhanov at the Medeu branch on Monday morning.", "Flour and sugar stored
  on the lower shelf, walnuts kept in the dry room.", "Next order is due on Friday before the evening shift starts.";
  saved by Pillow as PDF at resolution 150. The fixture, not the recipe, is what the test reads: the layout model's
  finding of the table depends on the drawn pixels, and another font build or position finds no table (the Verifier's
  rebuild at y 2640 found none). A rebuild by the recipe gives the same 457,416 bytes but another SHA-256, only
  because Pillow writes the date of the build (`/CreationDate`, `/ModDate`); with those 8 bytes removed the bytes are
  equal (reading 3). All three go through `docling_comparison.prepare_office` with the pinned worker and the profile
  (`test_spec117_route.convert`), spying the worker's reply.
- **Passes when:** on this route (each page is taller than the raster limit, so the worker reads SPEC-117's scaled
  copy), 0 of the reply's `metrics.ocr_regions` words lost and 0 added, where the code before the change, on the same
  route, loses 105, 122 and 61 words (7, 7 and 4 lines) while the receipt says `ready`. In each note the table is
  followed by one label line, then its recovered lines (7, 7, 4), then what followed it before; with the label and the
  recovered lines removed, the receipt's items are in the same order, with the same ids, as the code before the change
  gives on the route (the two screenshots: heading, the full-page scan, a paragraph, the table; the page with text
  below: the full-page scan, the table, the paragraph below, its heading line and the paragraph above being read into
  the table's first row by the table model, today as after), and `docling_order` is the same. The receipt's
  `metrics.table_text` names page 1, the table, `lines` 7, 7, 4 and no `dropped`.
- **Trace:** `PDF_PAGES_SCALED`, then `DOCLING_TABLE_TEXT_RECOVERED kind=pdf pages=1 tables=1 lines=7 dropped=0` (7, 4),
  then `DOCLING_COMPARISON_HANDOFF outcome=ready`.

### AC-3 · Where nothing was left out, the note is the same bytes and nothing is logged

- **Verified by:** the same routes on the seed-1 scan, the seed-3 photo, the seed-8 screenshot (a table that loses
  nothing), the 1000 × 1300 scan of seed 7, the A4 and A3 one-line PDFs (`raw_pdf`), and the module's existing table
  tests of PDF, DOCX, PPTX, XLSX, HTML and CSV.
- **Passes when:** each note's SHA-256 equals the one the code before the change writes for the same input (the seed-7
  scan still gives `OLD_NOTE_SHA256`); no note has the label line; the receipts have no `table_text_recovered`,
  `table_text_dropped` or `table_text`; the PDF and Office receipts' supplement marks are the same as before (part 2
  does not touch them); the existing table tests pass without a change to what they assert.
- **Trace:** no `DOCLING_TABLE_TEXT_RECOVERED` line.

### AC-4 · A picture's title line no longer fails the receipt, and the note does not change

- **Verified by:** the route of AC-1 on the seed-2 screenshot, the seed-3 photo, the seed-7 screenshot (14 lines
  labelled `section_header`) and the 2-page TIFF (`spec118_pictures.tiff(2)`), Granite off; and `test_spec118_route.py`
  with its T-160 allowance removed.
- **Passes when:** each receipt is `ready` with at least one chunk; every record not in a chunk is a supplement; the
  seed-3 photo's title record (`picture-1/#/texts/0`) is a supplement whose bytes lie inside the first chunk. The code
  before the change gives `failed / comparison_chunk_coverage_invalid` on all four. The seed-3 photo's note has the same
  SHA-256 as before the change. `test_spec118_route.py` asserts `ready` for the scan, the screenshot and the photo,
  with no exception by T-160's name.
- **Trace:** `DOCLING_COMPARISON_HANDOFF outcome=ready count=N` with N ≥ 1.

### AC-5 · A line that is not a heading and is in no chunk still fails the receipt

- **Verified by:** unit tests of the image route with a stubbed worker reply: (a) a reply with OCR paragraphs (label
  `text`) and `chunks: []`; (b) a reply whose chunks name all items but one paragraph labelled `text` and not marked a
  supplement; and the existing
  `test_inline_marker_and_zero_proposals_preserve_distinct_base`, the DOCX of
  `test_a_failed_receipt_with_comparison_chunks_missing_is_described_like_a_ready_one` and the CSV case of
  `test_docling_delimited_trial.py`, unchanged.
- **Passes when:** (a) and the DOCX end `failed / comparison_chunks_missing`, (b) ends `failed /
  comparison_chunk_coverage_invalid`, the CSV with no proposal ends `comparison_chunks_missing`, as on the code before
  the change.
- **Trace:** `DOCLING_COMPARISON_HANDOFF outcome=failed` with that reason.

### AC-6 · A note with nothing to chunk has a `ready` receipt with 0 chunks

- **Verified by:** the route on the blank photo (`blank_photo`), a TIFF of two blank frames, a picture whose only line
  is a heading (a white 1240 × 1754 picture with "Alzhanov Bakery weekly order" at 64 px), the picture whose reading the
  deadline stopped (`test_spec118_limits.py`'s time-limit case); `prepare_office` on an A4 and an A3 PDF of one heading
  line (`raw_pdf(text="Weekly Order")`), the A3 page with a filled square (`annotated("appearance")`) and a blank A4
  scan (`scan_pdf(A4, blank=True)`).
- **Passes when:** each receipt is `status: ready`, `reason: null`, `chunks: []`, and the note is published with the
  same SHA-256 as before the change. The code before the change gives `failed / comparison_chunks_missing` on each. The
  assertions that pin the old reason (`test_spec118_limits.py:196–198`, `test_spec117_route.py:184–187` and :217–220)
  assert `ready` with 0 chunks, and the time-limit case keeps its other assertions unchanged (the ledger
  `frame_time_limit`, `image.limits`, `PICTURE_FRAMES_NOT_READ`), so a `ready` receipt never hides an unread picture:
  that stays in `jobs_not_run` and the row's "Partly read".
- **Trace:** `DOCLING_COMPARISON_HANDOFF outcome=ready count=0` (importance 9 on the image route, 8 on the office
  route); no importance-10 line for the unit.

### AC-7 · Describe, search and the web app take a note with 0 chunks as before

- **Verified by:** describe with a stubbed Harness (as `test_harness_amendment10.py` does) on the heading-only A4 PDF and
  on the heading-only picture; search's `cut_note` (`apps/search`, `uv run --locked`) on the notes of AC-6; the live
  check of AC-8 for the web app and `GET /v1/notes`.
- **Passes when:** `load_receipt` returns the receipt and the Harness receives the same input and gives the same
  outcome as the code before the change gives; `cut_note` gives at least one unit for each note, with the same reader
  and refusal as today (pictures: no refusal, blank photo 1 unit, blank TIFF 2, heading-only picture 1 holding the
  heading; PDFs: 1 unit, cut by headings with `no_facts`, as every PDF without a description is cut today);
  `GET /v1/notes/{sha256}` answers `final: true`, `stages.convert` `done`, with the note.
- **Trace:** the describe unit's usual lines; no `HARNESS_NOT_PUBLISHED reason=section_map_unavailable` for these notes.

### AC-8 · On the stand, a watched folder shows every row read, finds the recovered line, and logs no failed receipt

- **Verified by:** a copy of the app started as `docs/development.md`, "Checking a change in the running app", with
  Granite not configured and no models file, so search answers by words and exact terms and no model, paid or local, is
  called; the invented files dropped into a watched folder: the seed-2 and seed-4 screenshots, the seed-3 photo, the
  2-page TIFF, the blank photo, the heading-only picture, the A4 one-heading PDF, the seed-4 screenshot as a scanned PDF
  and the page with text below; then, in a real browser, the Processing column, each Note panel and a search; and the
  instance's `docling/` receipts and the server's log read independently.
- **Passes when:** every row ends converted (no "Failed"); the seed-2 screenshot's Note panel shows, after the table,
  the label line and then "Night shift tray 253", and a search for "Night shift tray 253" returns that screenshot's
  note; the page with text below shows its paragraph below the table after the recovered lines; every receipt on disk
  is `ready` (the blank and heading-only ones with `chunks: []`); the log has `DOCLING_TABLE_TEXT_RECOVERED` for the two
  screenshots and the two scanned PDFs and no `DOCLING_COMPARISON_HANDOFF outcome=failed`. A second pass with Granite
  configured: the screenshot and photo receipts are `ready`, as on T-159's stand, and no label line stands without its
  lines.
- **Trace:** per file `CONVERT_ROUTE_SELECTED route=docling`, `DOCLING_TABLE_TEXT_RECOVERED` where lines were left
  out, `DOCLING_COMPARISON_HANDOFF outcome=ready`, `CONVERT_ROUTE_FINISHED outcome=done`.

### AC-9 · A loss the rule cannot recover is counted, never silent

- **Verified by:** a test in the pinned interpreter on the seed-2 screenshot's frame with the rule's text condition made
  to hold for one of its two left-out lines (a test-only replacement of the rule's predicate, as the scratch probes
  replace `convert_document`), so that line is not recovered; then the reply handed to the host's image route.
- **Passes when:** the reply's `table_text_recovered` is 1 and `table_text_dropped` equals that line's word count; the
  receipt carries both; the code before the change reports no count at all for the same loss.
- **Trace:** `DOCLING_TABLE_TEXT_RECOVERED kind=image pictures=1 tables=1 lines=1 dropped=N` with N the line's words.

### AC-10 · The worker's own heading rule and third condition do what parts 1 and 2 say, on constructed inputs

- **Verified by:** `tests/test_spec121_worker.py` in the pinned interpreter, calling the worker's functions on inputs
  built with Docling's own types (so the recovery function takes a page's layout clusters and table predictions, and
  the predicate takes a document item, its owners and the chunked references, rather than a whole conversion):
  (a) a `DoclingDocument` with a `section_header`, a caption that a table owns, a caption no item owns and a text inside
  a picture, none named by a chunk; (b) a page whose table cluster holds a cell the table's cells do not take and that
  a picture cluster of the page also holds; (c) the same page without the picture cluster.
- **Passes when:** (a) the heading, the owned caption and the text inside the picture are supplements, the unowned
  caption is not, and the PDF route's `chunk_document` gives the same marks on the same items as the code before the
  change; (b) the cell is not recovered and the table's dropped-word count is 0; (c) the cell is recovered as one text
  item right after the table and the count is 0. On the code before the change there is no recovery and the image
  route marks none of (a).
- **Trace:** none (worker functions; the worker does not log).

## Scope of change

May change:

- `src/memory_os/converters/docling_structured_child.py`: the table-text recovery and its count (one function, called
  per PDF window and by `extract_png`), the supplement predicate shared with the image route (unchanged for PDF and
  Office), the PDF label made after `render_items`, `order_pdf_items` (order without the label and recovered lines,
  then insert them after their table), `renumber` (`table_text_for`, the label's id, `metrics.table_text`),
  `convert_pdf_windows` (gather each window's `table_text` into the metrics, as it gathers `losses` and
  `ruled_header_spans`).
- `src/memory_os/converters/docling_image_trial.py`: `extract_png` (recovery, the counts, `table_text_for` and
  `supplement` on reply rows), `unit_items` (check and keep both; make the label), the missing-chunks check at :595,
  Granite's `compose` (drop the label with the OCR rows it replaces), the receipt's counts and the log line.
- `src/memory_os/converters/docling_comparison.py`: `project`'s rule for nothing to chunk; the log line in
  `prepare_office`.
- Tests: new failing-first tests for AC-1, AC-2, AC-4, AC-6, AC-9 and AC-10 (with `tests/test_spec121_worker.py`), guards
  for AC-3, AC-5 and AC-7; the fixture `tests/fixtures/spec121/page-with-text-below.pdf` (added with this
  specification); the assertions
  named in AC-4 and AC-6; the scenario expectations that pin the old outcome (`scenarios/check_docling_default.py:104`
  `receipt_may_fail_with`, `scenarios/check_docling_image_comparison.py:338`).
- `AGENTS.md`, "The Docling default route": one sentence each on recovered table lines (with their label and limit)
  and on `ready` with 0 chunks.

Must not change: the pinned runtimes and their pins, `pdf_options` (including `do_cell_matching`), the raster
limits, Granite's reading itself, the Harness, `apps/search`, `apps/server`, `apps/web`, the stored notes (nothing is
converted again; a new version or `again` converts on the new code), the host vocabulary (the new line uses known
keys).

Must keep working: SPEC-117's and SPEC-118's tests and goldens, the PDF route's ruled-header repair and page order,
Granite's reading of pictures and scans, the office route's tables.

## Open questions

- [non-blocking] A picture's line labelled `section_header` stays a paragraph in the note (part 2 marks it, it does not
  render it as a heading), so its note keeps its bytes. Rendering it as a heading would change every such note and the
  sections search cuts. Recommendation: leave it a paragraph; revisit only with the volume run's notes.
- [non-blocking] A body with no record at all keeps `comparison_chunks_missing` (part 3 covers only records that are all
  supplements). No such note was seen on this route; a blank native PDF page without a picture would be the case to
  measure if it appears.
- [non-blocking] Tables on PDF pages with a text layer: the Verifier's one invented page (a ruled 13-row table with a
  free line inside its area) lost nothing and the rule picked nothing; the table model is fed word cells there and the
  rule reads the cluster's cells, and its three conditions keep it from adding a line a table holds. AC-3 checks that
  the existing PDF table tests do not change; 1.7's count would show a loss the rule misses.
- [non-blocking] The heading-only A3 page was measured with `raw_pdf(A3, text="Weekly Order")` (the layout model labels
  its line a heading): `failed / comparison_chunks_missing` today, like A4.

## Review

- 2026-12-16 · Reading 1 by a Verifier (Opus): not ready, 2 blocking, 6 should-fix, 4 nits. The Verifier re-measured
  fault 1 by word multiset (seeds 3 and 9: the rule picks exactly the lost words), fault 3 on new heading-only PDFs,
  part 1's order on the two scanned PDFs and one text-layer PDF. The product session, after reading the three faults,
  accepted the recovered lines as paragraphs after their table and asked to name the limit and mark them without
  guessing the cell.
- Changes by the Architect, 2026-12-16:
  - B1: one statement of where the lines go (1.5): the PDF page is ordered as today without them, then they follow
    their table; AC-2 asserts the other items' order and `docling_order` on a new invented page with text below a table
    that loses 5 lines (measured: 51 words before, 0 after the prototype, the other items in today's order).
  - B2: the limit named (1.3); one generated supplement label before each table's recovered lines, its exact words,
    where it is made and what it changes (1.4); AC-1, AC-2, AC-3 and AC-8 assert it.
  - S1: the residual count (1.7, `dropped` on the log line, the receipt's counts) and AC-9. S2: AC-1 and AC-2 measure
    lost and added words by multiset (figures re-measured: 23, 42, 96, 52; PDFs 66, 152, 51). S3: the third condition
    (no other top-level cluster holds the cell). S4: Granite (1.6, counts instead of ids in 1.8). S5: one predicate,
    the PDF one unchanged, AC-3 and AC-5 (c). S6: recorded as an open question for the Orchestrator.
  - N1 (AC-7 wording), N2 (which criteria fail first, stated before AC-1), N3 (AC-6 keeps the time-limit assertions),
    N4 (AC-8: no models file).
- 2026-12-16 · Reading 2 by a Verifier (Opus): not ready, 1 blocking, 3 should-fix, 4 nits; all twelve findings of
  reading 1 fixed, and the figures re-measured as written (23, 96, 52, 65 words; the page with text below 51 words and
  5 lines, its item order unchanged).
- Changes by the Architect, 2026-12-16:
  - NB1: the page with text below is kept as an invented fixture, `tests/fixtures/spec121/page-with-text-below.pdf`,
    with its size and SHA-256 in AC-2, and the exact recipe it was built by (words, font, size, positions) beside it;
    the fixture is what the test reads, since a rebuild with other pixels finds no table.
  - S-a: the PDF label's location carries its table's `page` and `bbox` and the mark `supplement: "table-text-label"`
    with top-level `supplement: true` (1.4), so the scan-page replacement removes it with its lines (1.6).
  - S-b: 1.7 counts only words in no item (a cell another top-level cluster holds is not dropped).
  - S-c: AC-5's case (c) moved to a new AC-10 that runs the worker's own predicate and recovery in the pinned
    interpreter on constructed inputs (an unowned caption stays unmarked; a cell a picture also holds is not
    recovered and not counted).
  - Nits: the answered open question on T-160's reviewers removed; AC-1's check named as `tests/test_spec121_worker.py`;
    `convert_pdf_windows` added to Scope; why the label's words are fixed (1.4).
- 2026-12-16 · Reading 3 by a Verifier (Opus): not ready, 1 blocking, 1 nit; all of reading 2 fixed. Blocking: AC-2's
  PDF figures and the fixture's item order had been measured by calling the worker on the original PDFs, while AC-2's
  route reads SPEC-117's scaled copy of these tall pages; on the route the pages lose 7, 7 and 4 lines (105, 122, 61
  words), the fixture's items are the full-page scan, the table and the paragraph below, and the rule recovers every
  lost word there with nothing added or moved and a 1.7 count of 0.
- Changes by the Architect, 2026-12-16: re-measured on the route with today's code (`prepare_office` through
  `test_spec117_route.convert`, `PDF_PAGES_SCALED` on all three; the same 105, 122 and 61 words, 7, 7 and 4 lines, the
  same item orders) and replaced the "Measured" rows, the paragraph on the rule's check and AC-2's figures, order and
  trace with them, saying they are the scaled copy's. Nit: AC-2 says a rebuild by the recipe differs only in Pillow's
  build date.
- 2026-12-16 · Reading 4 by a Verifier (Opus): ready; reading 3's 2 findings (1 blocking, 1 nit) corrected and
  checked against the route measurements.

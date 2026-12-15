# Granite reads scans and photographed pages

The live pass of [SPEC-115](../docs/specs/SPEC-115-granite-docling-reads-scans-in-a-second-pinned-runtime.md), part 10.
A Verifier who did not build the change runs it on stands of the integrated pipeline, one stand at a time. Every input
is invented. The driver `scenarios/check_granite_scans.py` freezes the corpus digests, places nothing itself and calls
no model; it reads, independently of each other, the service's HTTP replies, `door.sqlite3` (read-only), the receipts
in `docling/` and the relayed host log, and judges them.

## The corpus

Files named as the measurement's part 8 set (`tests/measure/granite_scans/`): `multi.pdf`, `photo.jpg` (full size, the expected held case), `photo-1100.jpg` (the photo scaled to 1100 x 1556 by
`tests/measure/granite_scans/scripts/make_photo_1100.py SOURCE OUTPUT`, Lanczos, JPEG quality 90), `no-text.png`,
`kk.pdf`, `ru-kk-mix.pdf`, `ru-kk-lines.pdf`, `ru-kk-names.pdf`, `dense.pdf` (image-only) and `ru-plain.jpg`. `freeze`
writes their SHA-256 into `manifest.json` before the first run; `check` refuses a file whose digest differs.

## The stands

- **A**: Docling variables and `MEMORY_OS_GRANITE_PYTHON`, `MEMORY_OS_GRANITE_WEIGHTS` set; no page job, no Harness profile.
- **B**: as A plus a `read_pages` job on DeepSeek V4.1 Flash through OpenRouter, synthetic layer, an egress rule for
  `multi.pdf`'s digest listing no pages.
- **C**: as A with `MEMORY_OS_FAULT=raise:<multi digest>:granite`.
- **D**: as A with the weights folder naming a copy in which `generation_config.json` differs by one byte.
- **E**: as A with `MEMORY_OS_DOCLING_TIMEOUT_SECONDS` = the measured Docling time of `photo-1100.jpg` (about 5.1 s) plus about 12 s.

## Running the driver

From `apps/mdfy-pipeline`, with the module's own Python and `MEMORY_OS_DOOR_TOKEN` in the environment:

    uv run --locked python -B scenarios/check_granite_scans.py freeze --corpus CORPUS > manifest.json
    uv run --locked python -B scenarios/check_granite_scans.py check --stand A|B|C|D|E --manifest manifest.json \
        --instance INSTANCE --service http://127.0.0.1:PORT --host-log HOST.log --evidence DIR

Place the corpus in a watched folder, wait until every item is final, then run `check`. Exit status 0 means no problem;
`report.json` in the evidence directory holds the figures.

## What `check` judges

On every stand the first `GRANITE_RUNTIME_CHECKED` line is the start check and says `outcome=available`; the line carries
`swept=N`, the stale work folders the start removed. Each stand is judged only for what its entry says; the files it
does not name are not judged.

- **A**: no later `GRANITE_RUNTIME_CHECKED` line (Granite stays on). Every scanned page of `multi.pdf` the page model
  did not read has Granite items (`origin` `granite`) and a `GRANITE_PAGE_READ outcome=read`; `photo-1100.jpg` is read by
  Granite (`GRANITE_PAGE_READ outcome=read scaled=0`). The full-size `photo.jpg` and `no-text.png` (1200 x 1600) are above
  the raster limit and are held: `DOCLING_FALLBACK stage=scope reason=docling_held
  docling_reason=comparison_image_raster_limit`, a note of the earlier route (its converter is not
  `docling-comparison`), no `GRANITE_*` line. `ru-plain.jpg` is read by Granite or, if above the raster limit, held the
  same way. The Kazakh-bearing files (`kk`, `ru-kk-mix`, `ru-kk-lines`, `dense`) keep their OCR (AC-8's trace:
  `GRANITE_READ_STARTED pages=0 kept_ocr=N`, no `GRANITE_PAGE_READ`, no `GRANITE_READ_FINISHED`,
  `DOCLING_SCAN_OCR_DROPPED unread=1 local=0`, no Granite item); `ru-kk-names` is not Kazakh-bearing and is read by
  Granite. Every judged item is `done` with fallback `none` (a held one takes the earlier route by its own line); no log
  line of the new blocks holds a path, a key or document text; the receipt's markdown digest is the note's conversion
  base.
- **B**: `multi.pdf` only: the pages the page model read (the receipt's `office.slots` with `outcome` `read`) have no Granite
  item and no `GRANITE_PAGE_READ` line; at least one such page must exist, else the stand proves nothing and is a problem.
- **C**: AC-7's trace: `FAULT_FIRED step=granite mode=raise`, `GRANITE_READ_FINISHED outcome=unavailable
  granite_reason=granite_metal_unavailable`, every page `not_started`, then one later `GRANITE_RUNTIME_CHECKED
  outcome=unavailable reason=runtime_unavailable`. `multi.pdf` must go first: place it in the watched folder before the
  others and wait until its item is final. The driver judges as "nothing sent" (no `GRANITE_*` line, no Granite item,
  the item `done`) only the files whose conversion unit starts after `FAULT_FIRED` in the host log (the file's `CONVERT_ROUTE_SELECTED` line,
  not an earlier line that carries its digest); at least one file must be judged, else "no file was converted after the fault" is a problem; a file processed before it
  is read normally and is not judged.
- **D**: the first `GRANITE_RUNTIME_CHECKED` says available, `GRANITE_READ_FINISHED
  granite_reason=granite_weights_mismatch` follows, and one later `GRANITE_RUNTIME_CHECKED outcome=unavailable
  reason=runtime_unavailable`. Files whose conversion starts after it send nothing, as on C (and at least one must be judged); the notes equal those of a stand without
  the variables (read by hand).
- **E**: `photo-1100.jpg` only: it ends `done` on Docling with `granite_reason=granite_no_time`, no Granite item and no
  `comparison_image_timeout`.

Left for the Verifier by hand: the MCP note bytes against the HTTP bytes (as in the SPEC-090 scenario) and the app's
Note panel.

## Observed

Not yet run.

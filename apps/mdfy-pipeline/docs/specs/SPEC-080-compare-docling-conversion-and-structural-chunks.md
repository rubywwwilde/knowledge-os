---
id: SPEC-080
title: Compare Docling conversion and structural chunks with the existing route
roadmap: R-03
status: ready
created: 2026-12-05
updated: 2026-12-05
---

## What we build

An isolated comparison takes the same verified fictional files through the current readers and
through a candidate Docling route. The candidate turns the structured document into raw Markdown,
uses HybridChunker for the first cut, and supplies these bytes and chunk boundaries to the
existing model segmenter so it can join and split within a section. The comparison uses the
Harness output and an independent validator as evidence for the choice of reader by format.

### Routes and the current pilot

| Input | Candidate arm | Reference arm |
| --- | --- | --- |
| Native, scanned and mixed PDF | Enable Docling layout and table structure recognition with preinstalled local weights. Run local OCR on full scans and image-only regions of mixed pages. Preserve native text without duplicating it through OCR, and retain source page and region provenance. | Existing PDF route |
| DOCX, PPTX, XLSX, saved HTML | Docling structured conversion with the format-specific preservation rules below. Read saved HTML locally. | Existing reader for the format |
| Speech transcript, correspondence, other plain text | Use the existing source reader. Speech recognition stays local when the input is a recording. The model segmenter receives `SOURCE` with `CHUNKS` omitted. | Same source reader and existing text-block path |
| Other formats, restricted or page-limited inputs, and inputs outside the trial manifest | Ineligible for the candidate. Use the normal route, subject to its existing access rules. | Normal route |

The [current pilot](SPEC-052-try-docling-picture-placement-on-dev.md) is an explicit digest
opt-in for PDF and DOCX. Its child returns a narrow set of text and picture blocks with OCR and
table recognition off. A direct import would bring Docling's dependencies into the service
environment, and the pilot output lacks the structure needed for this experiment. Reuse the
separate interpreter and verified-byte exchange, adding an explicitly selected structured
comparison mode. The historical pilot settings and saved-note replay still select the pilot
behavior. Keep the comparison selectable only in an isolated run against the frozen fictional
manifest. Keep the application lock and ordinary routing.

The child gets verified input bytes and a bounded request with the selected format and mode.
It uses a preinstalled package, tokenizer and local weights, with remote services and network
access disabled and no model credentials. Validate the complete response and recheck source
identity before handing data to any configured model. Missing weights, a timeout, a partial or
malformed worker response, or unusable chunk boundaries stop the affected stage with a specific
reason. Keep a verified base if the failure occurs after conversion. A structurally valid
conversion with missing or misplaced content is evidence of a fidelity loss. Preserve it for
scoring and continue to the comparison consumer if its handoff is valid. Fallback output cannot
count as candidate evidence. Existing source changes and permission refusals take precedence.

### Raw Markdown and the item map

Render the ordered structured result, with explicit format supplements where required. Use one
deterministic UTF-8 render. Walk source items in reading order, emitting headings, paragraphs,
lists, code and whole tables. Preserve nesting and cell associations, including merged cells,
and use an atomic Markdown block with an HTML table where Markdown pipes cannot express the
structure. A heading is the first content in its section. Keep visible source locations and
asset references local to the conversion.

Escape prose and ordinary pipe cells as Markdown text. In generated HTML tables, escape each
cell's literal `&`, `<` and `>` as entities. Express cell line breaks with generated `<br>` tags
and emit only converter-owned tags and numeric row and column spans. Separate the table from
adjacent blocks with blank lines and keep its whole markup in one run of nonempty lines. Emit a
nested list as one list block with its indentation. For code, keep the payload's indentation and
text inside a fence longer than any run of its delimiter in the payload. Keep prose escaping and
trimming outside the fence. If literal content collides with the consumer's reserved anchor or
Contents marker syntax after rendering, retain the conversion and refuse the handoff with a reason.

| Required source material | Rendering and placement |
| --- | --- |
| Full-page PDF scan | Take the raster from the structured page record. Emit one local asset reference for the full scan at its page position, with page ordinal and its scan reading where available. Preserve a readable table as structured text where the converter can recover it. Record an unread image or page explicitly. |
| DOCX inline image | Preserve the decodable image and place its local reference at its position between surrounding blocks. |
| XLSX anchored image | Keep sheet names, order and addressed cell values. Bind the image to its sheet ordinal and cell anchor from structured metadata, preserving both corners when supplied. Render a labelled asset reference at the owning sheet's position after its intact table, with the address visible. Supplement missing positions from the existing spreadsheet package reader. |
| PPTX speaker notes | Recover the speaker notes from the existing PowerPoint package reader when the structured result lacks them. Match by original slide ordinal, keep them under that slide in a labelled block after slide content, and emit each note once. |
| Saved HTML | Keep visible text, headings, cell associations and captions. Use the existing local HTML extraction for eligible embedded pictures or captions missing from the structured result. Skip hidden text and remote assets. |

During this render, record each emitted item's stable source reference (or deterministic
supplement reference), source location, section and `[start_byte, end_byte)` written into the
same Markdown. Count encoded bytes at the point of emission. Record enclosing table or list
spans and retain child locations where available. Boundaries used for chunks come from the
outer blocks. Keep the Markdown, item map and chunk list together for the run, bound to the
verified source digest and the SHA-256 of the actual `SOURCE`. Any picture reads or supplements
that write bytes belong to this render before offsets are fixed. Rendered assets use local
references and can be independently verified by location and digest. Preserve whitespace in the
rendered byte stream and record the ownership of separators in the block map.

### Handoff to Enrich

`SOURCE` points to the exact raw Markdown file, before the downstream runner inserts anchors or
adds a generated header. In both arms take the body from the committed conversion note. Use the
existing note split to remove exactly its one generated conversion envelope and separator. Keep
the remaining bytes verbatim, including any source-authored front matter and its line endings.
The candidate item map and chunks address those body bytes after any conversion-time normalization.
The optional `CHUNKS` input keeps its existing shape.

```json
[{"start_byte": 0, "end_byte": 184, "headings": ["Results"]}]
```

Use the block partition from the existing Harness input contract. It groups runs of nonempty
lines and keeps each table, list, fenced code block and source front matter whole. Separate
independent rendered blocks and section transitions with blank lines. Adjacent converter items
inside one protected block share its outer interval. Check the emitted boundaries against that
partition before dispatch.

Project HybridChunker's item references onto those blocks by source item identity. Coalesce
adjacent proposals that share an outer block after projection, including tokenizer splits and
repeated context, then cut at section transitions. Attach synthetic blocks to the section and
position established by their source locations. Inter-block separators belong to the preceding
span, with any leading bytes assigned to the first span. Require every source block to map to
one section and every boundary to map unambiguously. Use the original Markdown for all text.

`headings` is the section path from outermost to innermost, or `[]` for an unheaded preamble.
Equal paths indicate the same section. When distinct sections have the same heading path, use a
deterministic occurrence suffix on the repeated heading labels in the metadata, keeping the
paths distinct even when a literal heading contains the suffix. Render the original headings in
`SOURCE`. The intervals have integer zero-based byte offsets, positive length, and contiguous
coverage from zero through the UTF-8 byte length. They start on valid UTF-8 and Markdown block
boundaries. For structured files, a valid `CHUNKS` list is required. For the unstructured path,
omit `CHUNKS`. Treat mismatched digests, missing structured chunks, gaps, overlaps, invalid
boundaries or ambiguous ownership as a failed handoff before segmentation.

The segmenter may join neighboring chunks in one section or split at existing block boundaries.
Check the final paired anchor ranges in `OUT` against `SOURCE` and the block map. An anchor may
neither split a protected block nor cross a candidate section transition, including at the edge
of a segmentation window. A violation fails the structural check even if the restored bytes
match. The handoff changes only the inputs. The Enrich prompts, schema, engine, model roles and
later pipeline stages are outside this specification.

### Comparison protocol

Before running, freeze fixture digests, required source items and their order, expected section
starts, question–answer pairs, table boundaries and questions with exact answers and source
cells. The fixture set includes a mixed-layout PDF stress case, separate born-digital and scan
PDF controls, a DOCX with an image, a PPTX with speaker notes, an XLSX with an anchored image,
saved HTML, a transcript and a correspondence thread. Include multibyte text, repeated headings,
source-authored front matter, and an atomic table large enough to cause a proposed internal split.
Add a merged cell with literal angle brackets, an ampersand and a line break, and a code block
with indented lines and an embedded fence run. Freeze their decoded content and protected
intervals. Include a long structured case with a scored section transition or protected block
at a segmentation-window edge. Determine the edge with the pinned runner configuration before
the comparison and verify that the observed window trace exercises it.

The stress case is one fictional PDF. It switches between two and three columns and includes a
heading and a table spanning columns, a borderless table, merged table headers, and raster and
vector figures with captions interrupting the columns. It has a mixed page with a raster-only
text region and a full-page scan with a table and no text layer. Put distinct check values in the
raster-only text and in the scanned table, and use repeated labels and different values in nearby
table cells. Freeze expected reading order at the column changes, figure and caption placement,
and cell-to-header associations for both digital and scanned tables. Record which values are
available only in pixels and their source regions. Score OCR and table structure independently
so a correct OCR transcript with shifted table cells fails the structure probe.

Use the same module revision, model configuration, fixture checks and resource limits in both
arms. Keep the normal PDF page-reading role configured, with the same pinned recipient, model,
permissions and budget in both arms. The local Docling worker still has no network access. Run
the service arms through conversion with the in-service description disabled. Submit via
`POST /v1/notes`, then use `GET /v1/notes/{sha256}` to read the committed conversion and its
result. Verify the conversion unit and note digest in the changes feed. Export the exact body
and optional `CHUNKS` to per-attempt comparison evidence. Record their digests and handoff
validation independently of the downstream result.

Invoke the existing standalone DeepSeek Harness with its pinned master prompt on the exported
input. In the reference arm it uses the ordinary Markdown-block segmentation path. In the
candidate arm it receives `CHUNKS` where eligible. Read the resulting note from its separate
`OUT` and the verdict from the existing independent validator run against that `OUT` and
`SOURCE`. The conversion API reports the conversion. If the existing consumer or independent
validator is unavailable, record the affected downstream checks as not run and retain the
conversion, OCR, table and handoff evidence that can be checked. A full comparison and any
recommendation to change the default wait for both checks to run. Service integration of
the Harness and development of its validator belong to the separate Enrich work.

Freeze the Docling and tokenizer versions, chunk limits, weight digests, runner revision,
request budgets and cache policy. For each arm and fixture use a fresh service process and empty
instance for the cold attempt. For the warm attempt keep that process live and start a new
epoch with `POST /v1/notes/{sha256}/again`. Verify a new conversion unit and committed result
in that epoch. Give the Harness a fresh working directory and `OUT` on both attempts. Warm
attempts may reuse runtime and resource caches only. Keep installed weights in place for both.
Record worker lifetimes and the cache policy. When the Docling child is per invocation, the
warm service still starts a fresh child. Run both attempts in a predetermined order.

Measure end-to-end and stage wall times, actual segmentation calls including retries, and peak
sampled combined RSS of the participating local process trees using the same interval. Record
failures and skipped stages. Separate the Docling worker, other conversion operations such
as page reading, and downstream calls in the egress report. Record observed recipients,
request counts, payload kinds and byte counts.

Keep the fixture manifest, per-attempt receipts, input pairs and item maps, `OUT` or explicit
failure results, and the independent scores. Keep verified conversion evidence even after a
later failure. Record a technical failure by its stage and a checked fidelity loss by its
source probe. Score OCR and table structure separately on the converted evidence even when
there is no `OUT`. Mark a probe that could not run as not run. A missing or misplaced item in
an inspectable conversion fails its probe. For example, recovered scan text still passes OCR
when shifted cells fail the table-structure probe.

A format qualifies only when all its required candidate checks pass in both attempts and there
is no loss of a frozen heading, question–answer, whole-table or table-answer probe that the
reference passes in the matching cache condition. Keep a failure in either attempt visible in
the format verdict. A missing comparison result or a required check that could not run leaves
the verdict incomplete. Time, model-call counts and peak memory inform the recommendation. The
owner decides whether to adopt Docling broadly, adopt it for selected formats, or keep the
current readers.

## Acceptance criteria

### AC-1 · The same corpus exercises both routes with explicit eligibility

- **Verified by:** use the normal note API and changes feed to inspect conversion in each arm and
  epoch. Inspect the separate comparison artifacts for handoff, `OUT` and validator verdict. Also
  exercise an unlisted digest, a restricted or page-limited input, and an existing saved pilot
  note under its original mode.
- **Passes when:** the structured fixtures select Docling only in the candidate arm. Speech and
  correspondence take the unstructured path in both arms. Ineligible inputs never reach the
  candidate child. The historical pilot continues to handle its own settings and saved output.
  Each attempt has a fresh conversion unit. The conversion, exported input, consumer result
  and validator result are separately identifiable. Missing downstream components yield
  explicit not-run results, with the available conversion checks still recorded.
- **Trace:** correlate each source digest with arm, epoch, conversion unit, route, eligibility and
  result. Record page-role use and the conversion note and input digests.

### AC-2 · The candidate preserves and locates required source content

- **Verified by:** inspect the returned Markdown, its item map and the local assets against the
  frozen originals and their expected locations.
- **Passes when:** all mandatory source probes resolve in order, including the full-page scan,
  the DOCX image, the XLSX anchor on its owning sheet and the PPTX notes under their own slides.
  The stress PDF keeps column order, connects figures to their captions, recovers the frozen
  raster-only text through local OCR, and places the digital and scanned table values under
  their expected row and column headers. Decode the test cell and verify its literal content
  and owning row and column. Verify indentation and literal delimiter characters in the fenced
  block. Every recorded span opens and closes on the bytes of its item or enclosing block in the
  same `SOURCE`.
- **Trace:** record conversion status, OCR pages and regions, recognized table counts, item and
  asset counts, supplements and reasons for losses.

### AC-3 · The handoff is byte-exact and rejects invalid pairs

- **Verified by:** independently read the conversion note, exported `SOURCE`, supplied `CHUNKS`
  and separate `OUT`. Check the generated envelope removal, source front matter, offsets, digests,
  section paths and anchored ranges. Exercise a final cut inside a protected block and a
  fragment that crosses a section boundary using otherwise byte-restorable `OUT` examples.
  Replay with a tampered digest, a chunk boundary inside a UTF-8 character or table, and an
  unavailable Docling child.
- **Passes when:** valid chunks cover `SOURCE` once, with exactly its bytes and no boundary inside
  a protected block. Each final anchor covers the intended interval from the same `SOURCE` and
  respects both protected blocks and candidate sections, including at the observed window edge.
  Require both structural acceptance and byte-exact restoration by the independent validator.
  A wrong final cut fails the structural check even when the restore succeeds. A rejected input
  never reaches the segmenting model and leaves any verified base readable.
- **Trace:** record handoff outcome, source and Markdown digests, block and chunk counts, and
  any handoff or downstream structural failure reason.

### AC-4 · The comparison supports a recommendation by format

- **Verified by:** run both arms and independently score the frozen structural and table-answer
  probes against the source, conversion evidence and separate `OUT`. Check an OCR success with
  a shifted cell and no `OUT`, and a cold/warm pair with one failed attempt. Inspect outbound
  observations in each phase.
- **Passes when:** each file and arm has the outcomes and measurements defined in the protocol.
  Each available note is scored against the expected cells. An incorrect or missing answer in
  an available note fails that probe. A missing note has a separate stage result and unrun
  note probes. The example with no `OUT` still records OCR success and table-structure failure.
  A failure in either attempt prevents the format from qualifying. The isolated Docling worker
  makes no outbound requests, including downloads. The receipts account for conversion and
  downstream sends and record the verdict by format.
- **Trace:** correlate outcomes, stage durations, model-call and egress summaries by arm, fixture
  and attempt. Logs carry counts and digests without source or note text.

## Scope of change

The isolated comparison route, the structured conversion and renderer, chunk projection and
validation, and the reproducible evidence for fictional files. The existing downstream runner is
used through its input contract for acceptance. Enrich changes, new production defaults,
dependency changes in the main application, and private-source runs are outside this work.

## Open questions

2026-12-05 · One independent Verifier read the draft and confirmed corrections for all five
blocking findings.

- [non-blocking] Which formats qualify for a default change is the result of the comparison.
  A default change needs a separate owner decision.

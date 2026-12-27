---
id: SPEC-022
title: Pictures and scans, DOCX, PPTX and XLSX/CSV reach the watched folder directly, and every other placed file ends as an unsupported item
roadmap: R-06
status: ready
created: 2026-11-24
updated: 2026-12-15
---

> Amendment of 2026-12-15 ([SPEC-113](SPEC-113-the-describing-model-reads-the-files-names-beside-its-text.md)): the
> host's asynchronous hand-off and its restarts send `names`, the names under which the person keeps the file, computed
> at each dispatch (a retry or a replay carries the list of its own dispatch); `[]` when no file holds the content open;
> when the host cannot compute them, the request goes without the key and the host logs `NAMES_UNAVAILABLE`.

Owner's decision: [Q-035](../archive/OWNER.md) (2026-11-24, «Directly first»): the four converters reach the watched folder now through today's mechanism, the module's route registry and the host's pipeline files, and the five slices of the converter contract ([SPEC-013](SPEC-013-one-registration-per-format.md)) follow as a refactor. His priority for these days: the finished pipeline from intake of a file to its Markdown, its status readable by API, failures shown, and an agreed set of formats. The converters are those accepted at stage A under [SPEC-014](SPEC-014-standalone-pictures-and-scans.md), [SPEC-015](SPEC-015-docx-to-source-linked-markdown.md), [SPEC-016](SPEC-016-read-pptx-slides-from-their-xml.md) and [SPEC-019](SPEC-019-read-xlsx-and-csv-into-addressed-sheet-tables.md), with their pinned dependencies in one regenerated lock (Q-036). Builds on [SPEC-030](SPEC-030-a-pipeline-view-for-other-server-code.md) (T-041: the one hand-off rule, the pipeline view) and lands after [SPEC-031](SPEC-031-a-status-screen-sees-every-item-queue-and-log.md) (T-040) by default. Paths are relative to the repository root; `MOD` is `apps/mdfy-pipeline`; `SRV` is `apps/server/src`.

## What the code does now (read 2026-11-24)

Read in the code state this specification is built on: the published code with T-041's host files and the four converters merged, with one lock (the coordinator reports its 2,301 tests green; not run here). Line numbers below are of that state.

- **Host predicate (T-041).** `SRV/FolderWatch.ts` exports `HandOffRules` (`text: [".txt", ".md"]`, `media: mediaSuffix`), the value `handOffRules`, `placementOf(path, rules)` → `{textCandidate, mediaCandidate}` and `registrationFor(...)`. The folder pass hands off **every** version it starts (`pass`, the `handoff(registrationFor(...))` call); the filtering is done later. `SRV/Pipeline.ts` (`currentVersions`) builds the reconciliation's registrations with `registrationFor`. `SRV/PipelineViewLive.ts` `candidate()` answers `candidate` for a text or media placement, otherwise reads the PDF prefix through the dependency `hasPdfPrefix`, remembered in `prefixVerdicts` (`not_a_candidate`, `blob_unreadable`).
- **Host dispatch.** `SRV/PipelineQueue.ts` `submitJob`: media → `MEDIA_CANDIDATE_SELECTED`; text → `TEXT_CANDIDATE_SELECTED`; anything else reads the blob's first 5 bytes (`hasPdfPrefix`, `:135`) and ends `not_pdf` (`PREFIX_SKIPPED`) or `unreadable_blob` without submitting, or goes on (`PREFIX_SELECTED`). `reconcile` skips every registration that is neither text, media nor PDF-prefixed (`:604`), and resubmits a text registration whose item is `unknown`. `admit` (`:481`) links a second watch registration of the same key (digest, or `digest:media`) to the job already held (`LINKED`); the job's first registration decides what is submitted.
- **Host client.** `SRV/PipelineClient.ts` `submit` sends `format` only as `text` or `media` (the request body type allows nothing else); `recover` and `observe` promote an `unknown` item only for text; `observe` ends a final non-`done` conversion with its reason and refuses a kind outside `pdf`, `text`, `media` with `event_result_mismatch`. A request is bounded by `MAX_REQUEST_MS = 10_000`; `request_timeout` is retryable.
- **Host checks.** `SRV/PipelineResult.ts`: `KnownKind` (`Receipt.kind`) is `pdf | text | media`; `Snapshot.kind` is `pdf | text | media | unknown | null`; the note `header` union knows `pdf`, `media`, `text`; `serviceReasons` is closed; `descriptionSkipped` accepts `no_eligible_text`, `model_not_configured`, `section_map_unavailable`, `speech_text_not_authorized`; `checkedSnapshot` (`:209-217`) accepts a non-`done` conversion only as `failed` or `unsupported`, with top-level `state: "failed"` and `describe: skipped / not_converted`, whether `final` is true or false; the feed's `change` list and `ItemHistory` know `converted`, `failed`, `unsupported` for a conversion. `SRV/PipelineProcess.ts` `decodePipelineTrace` relays a line only if every key is in its sets (`counters`, `codes`, `flags`, …) with a value of its form.
- **Host sample test.** `SRV/Pipeline.test.ts` relays every `.txt` file of `MOD/tests/fixtures/trace_samples/` and `speech_v2/trace_events.txt`, taking each line as it is. The format samples are templates, not lines: `pptx.txt`, `xlsx.txt` and `csv.txt` have `#` comment lines, no timestamp, no `operation_id`/`sha256`/`reader` (their header comment says every line carries them), empty values (`mode=`) and optional keys written `?key=`; `docx.txt` has the placeholders `OP` and `SHA` and no timestamp; `image.txt` writes optional keys `key?=value`. The module reads them with its own parsers (`tests/trace_support.py`, `pptx_support.py`, `sheet_support.py`, `test_docx_trace_sample.py`).
- **Vocabulary.** `MOD/tests/fixtures/host_vocabulary.json` in this state is already the union of the four formats' vocabularies: 349 keys, of which 105 are new (89 counters, 11 codes and 5 keys with forms of their own), and 34 new reasons; no key has two forms. `unsupported_source` is in `trace_only_reasons`.
- **Module admission.** `MOD/src/memory_os/door.py` `Door.submit` and `door_http.py` `_call` accept `format` only as `text` or `media` (else 400 `usage`). `door_source.py` `hash_source` hashes the whole file at submission and again at take-in for every non-media source, whatever its size: a PDF signature wins; a hinted non-media source becomes `text`; an unhinted non-PDF source is `unknown`. `door_store.py` `DoorStore.receive` promotes an `unknown` item only to `text`, `pdf` or `media`. `Door._note` re-raises a take-in refusal kept in `last_refusals` when the item does not exist, and over an existing item only when its hint was `text`.
- **Module steps.** `door_steps.convert`: `media` → speech; `pdf`, `text` → `routes.convert_source`; `unknown` → `read_unrecognized`, which ends `unsupported / unsupported_format`, `unsupported / empty_source` or `failed / source_limit`. `door_steps.describe` sends any other kind to the legacy `roles.describe` branch, which SPEC-013's slice 3 removes. `door.py` `_run_step`: a description is due after `done` when the kind is `text` or `media` or a text role is configured. `door.py` `_note`: a `failed` or `unsupported` conversion has top-level `state: "failed"`.
- **Converters.** Entry points: `image_reader.read_host_image(path, sha256, *, roles)` → `ImageResult` (`model`, no `outcome` on conversion); `converters/docx.read_host_docx(path, sha256, *, roles)` → `DocxResult` (`outcome`, `counts` with `pictures_read`, no `model`); `pptx_reader.read_host_pptx(path, sha256, *, roles)` → `PptxResult` (`model`, no `outcome`); `sheet_reader.read_host_xlsx` / `read_host_csv(path, sha256, *, roles)` → `SheetResult` (`outcome`, `model`). `docx.UNSUPPORTED` and `sheet_reader.UNSUPPORTED` hold their kinds' `unsupported` sets; the image and PPTX code hold none. Each verifies the bytes against the digest with `reader._regular_file`, which raises `unsupported_source` for a non-regular file; reads embedded pictures through the shared picture layer when a page role is given; writes its own note header; returns `operation_id` (32 hex digits, `uuid4().hex`), `markdown`, `reason` and `provenance`; and logs on a logger under `memory_os`.
- **Text route.** `converters/text.normalize_text` refuses bytes that start with a binary signature, such as PNG's, with `unsupported_format` (`:111-112`).
- **Checks that assert today's filtering or prefix gate:** `MOD/scenarios/check_host_pipeline.py` (`:541`, the non-PDF file `plain` ends `not_pdf` and leaves the feed unchanged; `:576`, the PDF chain holds `PREFIX_SELECTED`); `MOD/scenarios/check_text_host_versions.py` (`:44`, the text item's epoch is 0; `:48-50`, `a.unknown` and `plain` end `not_pdf` and `plain` has no item); `MOD/scenarios/check_http_service.py` (`:418-421`, an unhinted non-PDF file submitted over HTTP ends `unsupported / unsupported_format`); `MOD/scenarios/check_pipeline_view.mjs` (`:101`, `:138`, `:327`, `:331`, `:379`, two invented `.png` files that are `not_a_candidate`); [SPEC-021](SPEC-021-the-hand-off-loses-no-version-and-never-blocks-the-folder.md) AC-2 (its `:153`, "one refused `not_pdf` ends at once") and the dispatcher test that accepts it; SPEC-030 AC-3's clauses on a PNG blob and an unreadable blob (`PipelineView.test.ts`).

Not checked: the converters' run time under the service on the largest stage-A fixtures; the disk read speed of hashing (SHA-256 of 256 MiB in memory took 0.09 s here); whether the converters' logs reach the service's stderr handler unchanged in the service process (AC-9 shows it).

## Choices

- **Description.** (a) *Converted-only now* — chosen: DOCX, PPTX, XLSX and CSV notes are published as converted; their description is skipped with a new stable reason. (b) The legacy header description (`roles.describe` on eligible text): a model call on a branch SPEC-013 removes, with its own egress check to build, replaced within days. (c) Build SPEC-013's slice 3 now (re-verification, span checks, the `fragments` writer and offline reader for non-text spans, `eligible_runs`): that is the refactor itself, days of work, which Q-035 put after. At the original integration pictures also skipped description. The subsequent decision in SPEC-014 makes standalone OCR eligible for the shared guide. The page model's readings of pictures are part of every conversion, so a converted note already holds the model's transcriptions and descriptions of its pictures.
- **Admission.** (a) *By hint; the converter refuses at conversion* — chosen, as text is admitted today: a hinted source becomes an item of that kind, and bytes that are not that format end the conversion with the format's reason. Every placed file then has an item, which the status screen lists. (b) SPEC-013's `inspect` at admission: a refusal is a 422 held only in the service's memory, with no item; it waits for slice 2.
- **Unsupported files.** (a) *The host hands every placed file to the service, and the service records an item whose conversion is skipped* — chosen; it is the shape agreed with T-040. (b) The host keeps them back and only the view answers `not_a_candidate`: the service's own listing (SPEC-031) would never show them.
- **Same bytes under two names.** (a) *A hinted registration waits for an unhinted job of the same digest and is admitted again when it ends* — chosen; when the unhinted copy reached the service first, the hinted one promotes the item to its kind in a new epoch. (b) Hold an unhinted submission until its folder pass ends, in case a hinted copy follows, so the item keeps epoch 0: a timing coupling between the pass and the dispatcher, for a rare case whose only cost is one extra epoch. Rejected.
- **Conversion summary.** The formats' summaries (`pictures`, `counts`, `slides`, `sheets`, `table`) are not published in `stages.convert` now: that needs SPEC-013's `summary` projection and a host schema per key. They stay in the trace and, where the format writes them, in the note's header.

## What we build

A file placed in a registered folder is handed to the service; the service converts it with the converter of its kind and publishes its note; the host verifies the result and logs its outcome; the note and the item's state are read through `GET /v1/notes/{sha256}` and through `PipelineView` (`states`, `note`). A file of no supported kind becomes a final item that says so.

### The kinds

There are five kinds for the four formats; XLSX and CSV are two kinds (SPEC-019). The hint the host sends is the kind's name. The table records the original direct-route contract. For new XLSX and CSV descriptions, [SPEC-025](SPEC-025-enrich-xlsx-and-csv-with-row-citations.md) replaces its configured-text-role skip. Stored terminal notes keep their original outcome.

| Kind = hint | Host suffixes (any letter case) | Converter | Conversion ends `unsupported` for | Description with a text role |
|---|---|---|---|---|
| `image` | `.jpg` `.jpeg` `.png` `.gif` `.webp` `.bmp` `.tif` `.tiff` `.heic` `.heif` `.avif` | `read_host_image` | `empty_source`, `picture_unsupported` (held in `routes.py`) | shared TXT/Markdown route on standalone OCR (SPEC-014 AC-10); `skipped / no_eligible_text` without OCR |
| `docx` | `.docx` | `read_host_docx` | the result's `outcome` (`docx.UNSUPPORTED`: `empty_source`, `not_docx`, `docx_variant_unsupported`, `docx_encrypted`, `docx_legacy_binary`) | shared TXT/Markdown route on native text (SPEC-015 AC-9/10); `skipped / no_eligible_text` without native text |
| `pptx` | `.pptx` | `read_host_pptx` | `empty_source`, `pptx_not_presentation`, `pptx_encrypted`, `pptx_legacy_binary`, `pptx_strict_unsupported` (held in `routes.py`) | `skipped / description_not_built` |
| `xlsx` | `.xlsx` `.xlsm` `.xltx` `.xltm` `.xls` | `read_host_xlsx` | the result's `outcome` (`sheet_reader.UNSUPPORTED["xlsx"]`) | `skipped / description_not_built` |
| `csv` | `.csv` `.tsv` | `read_host_csv` | the result's `outcome` (`sheet_reader.UNSUPPORTED["csv"]`) | `skipped / description_not_built` |

Any other reason of these kinds ends the conversion `failed`. The suffix lists are the formats' specifications' own; `.docm`, `.pptm`, `.doc` and `.ppt` are not registered and end as unsupported items. Text (`.txt`, `.md`) and media (`mediaSuffix`) keep their suffixes; the lists do not overlap. A PDF signature still outranks every hint: a `.jpg` holding PDF bytes is a `pdf` item.

Without a text role, the description unit after each `done` conversion ends `skipped / model_not_configured`. With a text role, only the verified native text ranges of a DOCX or the verified OCR ranges of an image are sent for description.

### Size bound for every non-media file

The service refuses any non-media source larger than 2 GiB with 422 `source_limit` before reading bytes. This refusal is final. The host logs `OUTCOME ok=false reason=source_limit`, the view answers `given` with `service.known: false`, and the service's listing has no item. For files from 50 MiB to 2 GiB, registered converters report `source_limit` at conversion where their size limit applies, and unhinted non-PDF files end `skipped / unsupported_source`.

Hashing an allowed source can exceed the 10-second request timeout on slower storage. The host's non-media POST therefore sends `expected_sha256` and `submission_id`, the host operation UUID, even when it has no format hint. The authenticated request with `submission_id` and `wait_seconds: 0` checks the path, file type and size using metadata, then returns a provisional receipt. The worker streams and verifies the bytes, path identity and expected digest at take-in before committing an item or beginning conversion. The same UUID and arguments replay the provisional acknowledgment while the worker retains the receipt. Reusing the UUID with different arguments returns `400 usage`. The standalone request without the UUID keeps its existing behavior, as does media intake.

The host polls the provisional receipt by UUID and SHA-256. The durable receipt binds that request to the item, epoch, kind and event in the feed, including `seen_again` on an `unknown` item when the current hint cannot promote it. An older refusal cannot settle a different request. Once the receipt matches the feed, the host observes the durable item by item ID. For an older `unknown` or a digest without an item, the Processing column shows a take-in refusal for the matching host receipt. A valid note already stored for the digest remains readable. When the worker is replaced, reconciliation checks durable state before another POST for a watch whose reply might have been lost.

The host starts up to four requests at once and keeps up to 64 background submissions in flight or awaiting an observer. There can also be four active observations. This bounds the worker's intake burst and prevents its retained receipts from being overrun by the host's own unobserved submissions. At the bound, background hand-offs wait in the host FIFO. This refines SPEC-021's rule for submission at saturation and preserves its case with 20 submissions before the first conversion ends. Final reconciliation reports and explicit operations keep their own FIFO and can be dispatched while background intake is full. The observer concurrency still applies to both.

### Host

1. **One hand-off rule, extended (`FolderWatch.ts`).** `HandOffRules` gains `formats: ReadonlyArray<{hint, suffixes}>`, and `handOffRules` lists the five kinds above. `placementOf` returns `{textCandidate, mediaCandidate, format?}`: `format` is the hint of the first kind whose suffix ends the lowercased path, absent for text, media and unregistered names. `registrationFor` passes it on unchanged, so the pass, the reconciliation (`Pipeline.ts`) and the view read one value. No second rule exists. The comment above `HandOffRules` that names the dispatcher's PDF prefix read is corrected at step 5.
2. **Dispatch and admission (`PipelineQueue.ts`).**
   - `Registration` gains `format?`. `submitJob` traces `CANDIDATE_SELECTED kind=<hint>` for a format and submits with that hint; text and media keep their blocks.
   - *Every placement is submitted* (step 5). A placement with no hint is traced `CANDIDATE_SELECTED kind=-` and submitted without a hint; the service decides it by its bytes (PDF, or unsupported). The dispatcher no longer reads the PDF prefix, so `PREFIX_SELECTED`, `PREFIX_SKIPPED`, `PREFIX_UNREADABLE`, `not_pdf` and `unreadable_blob` are no longer produced, and `hasPdfPrefix` is removed with its last caller. A blob the service cannot open ends with the service's refusal (`not_found`, `unreadable`, …), as for any submission.
   - **A hinted version needs a submission of its own when the host has another request for the digest.** In `admit`, a watch registration with no hint links to a watch job of its key (`LINKED`). A hinted registration links to a watch job with the same hint and lane. If the host holds a watch job under a different hint in the same lane, or an explicit restart or recovery, it keeps the hinted version with that job. It logs `LINK_DEFERRED` (with `digest`, `hint`, `shared_operation_id`) and admits the waiting version after that job ends (`HANDOFF_ENQUEUED origin=deferred`). The view reports that version as held in intake until its own hand-off can begin. Two different hints for one digest (a `.csv` and a `.txt` of the same bytes) give one item of the kind that reached the service first. The other version observes it.
   - **Reconciliation** (`reconcile`) offers every current version (step 5). For one key it keeps a hinted registration over an unhinted one. It resubmits a registration whose name tells its kind (text, a format or media) if the service has an `unknown` item or is still taking in the digest without an item ID. If the note read reports an earlier take-in refusal, reconciliation checks the current lookup row. A null or refusal-only row means there is no item. An existing `unknown` row is read by its item ID with the expected digest checked again before the host decides whether to resubmit. If a registration under the current name needs a new submission and an older job is in the way, the same worker start queues it behind that job. A worker exit puts deferred versions back in the host's intake.
   - **A rename made while the server was off** can reach the Lake after the first worker reconciliation. A resumed folder watch offers the same version if the rename changes its hint to a known one. A path left to settle by the first pass stays eligible on later passes until it settles. A new version formed in the pass has its ordinary hand-off.
3. **The format sent (`PipelineClient.ts`).** `submit` and `recover` take `format?`. The host includes the hint, when it has one, in the receipt request. An `unknown` can be promoted when take-in verifies a recognized kind. The receipt identifies the resulting epoch for the observer. Recovery resubmits a hinted registration whose lookup is `unknown` or has no item. `observe` accepts the five kinds as it accepts `pdf`.
4. **Results (`PipelineResult.ts`).**
   - `KnownKind`, and so `Receipt.kind`, and `Snapshot.kind` add `image`, `docx`, `pptx`, `xlsx`, `csv` (a media receipt may name the kind of an item that already holds those bytes; the view's `ServiceView.kind` follows `Snapshot.kind`). The note `header` union adds one member per kind, `{kind, sha256}`, as for `pdf`; `verifyNote` takes the five kinds.
   - `serviceReasons` adds every reason in the vocabulary's `reasons`: the 34 of the formats, `unsupported_source` and `description_not_built` (list at the end).
   - `descriptionSkipped` adds `description_not_built`, valid only for `docx`, `pptx`, `xlsx`, `csv`; `no_eligible_text` stays valid for any kind but `media`.
   - `checkedSnapshot`'s non-`done` branch accepts convert `skipped` only with reason `unsupported_source`, kind `unknown`, top-level `state: "done"`, `stage: "convert"`, `reason: "unsupported_source"`, `note: null` and `describe: skipped / not_converted`, whether `final` is true or false (a repeat submission makes a finished item briefly non-final, as for `failed` and `unsupported` today). Convert `skipped` with anything else is `invalid_response`. `convert.model` is allowed for the five kinds (the page model), as for `pdf`.
   - The feed's `change` list adds `skipped`; `ItemHistory` treats it like `unsupported` (a convert transition whose `step_finished` outcome is `skipped`).
5. **Trace keys (`PipelineProcess.ts`).** `decodePipelineTrace` relays every key of the vocabulary with its form: the 89 new counters added to `counters`; `decision`, `delimiter`, `description`, `fallback`, `form`, `format`, `limit_kind`, `main_type`, `memory_guard`, `transcription`, `type` added to `codes`; and five keys with forms of their own, each matched in full: `declared_matches` `(?:0|1|none)`, `encoding` `(?:utf-8|utf-8-bom|utf-16-le|utf-16-be|windows-1251)`, `media_type` `(?:[a-z0-9][a-z0-9.+-]{0,60}/[a-z0-9][a-z0-9.+-]{0,60}|other)`, `pixel_mode` `[A-Za-z0-9;]{1,8}`, `state` `(?:visible|hidden|veryHidden|other)`. A line with any other key is still dropped whole and counted (`RELAY_DROPPED`).
6. **The view's verdict (`PipelineViewLive.ts`, `candidate()` and the code only it uses).** `candidate()` derives its verdict from `placementOf` and `HandOffRules`, never from its own list. Step 1: it answers `candidate` when `placement.format` is set, as it does for text and media. Step 5: it answers `candidate` for every placement of a watched folder without reading the blob. The `hasPdfPrefix` dependency, `prefixVerdicts` and the `hasPdfPrefix` argument in `Pipeline.ts` are removed, since nothing reads them any more. `verdictLimit` stays, because the `not_offered` memory uses it. `not_a_candidate` and `blob_unreadable` stay in the schema and are no longer produced. Agreed with T-040, which does not touch `candidate()`.

### Module

1. **Registry (`routes.py`).** Next to `_ROUTES`, a dict `FORMATS` from kind to its description skip reason (`None` for `image` and `docx`, `description_not_built` for the others). `HINTS = {"text", "media"} ∪ FORMATS`; `PROMOTABLE = {"text", "pdf", "media"} ∪ FORMATS`. `convert_format(kind, path, digest, roles)` imports the kind's converter on first use (the PDF, text and speech paths import nothing new), calls it with the service's `roles`, and returns `{outcome, reason, markdown, provenance, model, operation_id}`:
   - the reason first goes through `door_steps._source_reason`, so a converter's `unsupported_source` (a non-regular file at open) becomes `source_changed`, as for PDF and text;
   - `outcome` is `done` with `markdown`; otherwise it is the result's own `outcome` for `docx`, `xlsx` and `csv`. For `image` and `pptx`, whose code holds no set, it is `unsupported` when the reason is in the set the table gives (kept in `routes.py`), else `failed`. A mapped `source_changed` is always `failed`;
   - `model` is the result's `model`; for `docx`, whose result has none, it is the page role's model when `counts["pictures_read"]` is above 0, else none.
2. **Hints (`door.py` `Door.submit`, `door_http.py` `_call`).** `format` may be any of `HINTS`; anything else is still 400 `usage`. `Door.submit` and `Door._take` pass the hint to `Door._hash`, and `Door._hash` to `hash_source`.
3. **Kind and size at intake (`door_source.py` `hash_source`).** Gains `hint=None`. A non-media source over 2 GiB is refused with `source_limit` before it is opened for reading ("Size bound"). With a verified expected digest and no PDF signature: `media` → `media`; a hint in `FORMATS` → that kind; otherwise `text`, with today's recognition of an earlier `unknown`.
4. **Promotion (`door_store.py` `DoorStore.receive`).** An `unknown` item is promoted to any kind in `PROMOTABLE` (a new epoch, as for text today).
5. **Conversion (`door_steps.py` `convert`).**
   - Kind `unknown`: no source is read; the unit logs `CONVERSION_SKIPPED reason=unsupported_source` and ends `skipped / unsupported_source`.
   - A kind in `FORMATS`: `routes.convert_format`; the step result carries the note (`_note(markdown)`), `route` = the kind, `model`, and the converter's `provenance` (bound to the current epoch for DOCX and image); then `READER_RETURNED reader_operation outcome reason route=<kind>`.
   - PDF, text and media are unchanged.
6. **Description (`door_steps.py` `describe`).** After the `model_not_configured` check, a kind with a skip reason logs `DESCRIPTION_SKIPPED reason=<the kind's reason>` and ends `skipped` before any source read. DOCX re-derives its base note without a model and then uses the shared text guide on verified eligible ranges as specified in SPEC-015. An image re-derives its OCR ranges as specified in SPEC-014 and uses the same guide. The original picture placements and readings remain in the published body.
7. **The reply (`door.py` `Door._note`).**
   - A conversion `skipped` gives top-level `state: "done"`, `stage: "convert"`, `reason` = the conversion's reason, `review: []`. The `describe` part stays `{"state": "skipped", "reason": "not_converted"}`, as for every conversion that did not end `done`.
   - A take-in refusal kept in `last_refusals` is re-raised over an existing item for every hint, not only `text`: a hinted submission's refusal must not be hidden behind an older item of the same bytes, for example an `unknown` one. Media submissions are never kept there, as today.

So an unsupported placement reads, in `GET /v1/notes/{sha256}` and in the host's `Snapshot`:

```json
{"item_id": "<uuid>", "sha256": "<digest>", "kind": "unknown", "epoch": 0, "final": true,
 "state": "done", "stage": "convert", "reason": "unsupported_source", "note": null,
 "stages": {"convert": {"state": "skipped", "reason": "unsupported_source", "at": "<time>"},
            "describe": {"state": "skipped", "reason": "not_converted"}}}
```

`final` is false only while a repeat submission or a restart of the same bytes is pending, as for any item. Its feed is `received`, `step_started` (convert), `skipped` (reason `unsupported_source`), `step_finished` (outcome `skipped`). It is never `failed` (T-040's `counts.failed` does not count it). The host's `OUTCOME` is `ok=false reason=unsupported_source`, as a refused conversion is today. Items stored before this change keep their replies; `again` on an old `unknown` item now ends `skipped / unsupported_source`.

**Why the contract stays `memory-os-door/2`.** The document receipt fields are additive and require the caller to opt in. The five `kind` strings and five `format` hints, convert `skipped`, feed change `skipped`, and new reasons extend the registered values. The host changes in the same step. An unhinted non-PDF submitted through the original interface now ends `skipped / unsupported_source` as agreed for the status screen (SPEC-031). The store schema stays at version 5. The SQLite item and feed remain durable and the worker retains its provisional receipts in memory.

### Shared vocabulary and samples

- **Vocabulary.** `MOD/tests/fixtures/host_vocabulary.json` stays the one merged file it already is (above). This specification changes only its reason lists: `unsupported_source` moves from `trace_only_reasons` to `reasons`, and `description_not_built` is added to `reasons`. The keys this specification's own events use (`format`, `kind`, `reason`, `route`, `reader_operation`, `outcome`, `text_hint`, `promoted`) are already listed.
- **Samples stay as the formats wrote them.** The module reads them with its own parsers, and they are not rewritten. A new `MOD/tests/fixtures/trace_samples/door_formats.txt` is written in `pdf.txt`'s form: complete lines, each with its timestamp, every key present with a value of its form, no placeholder, no optional marker. It has one line each for:
  - `[take][ROUTE_SELECTED] operation=… sha256=… kind=docx text_hint=False format=docx`;
  - `[convert][READER_RETURNED] … reader_operation=… outcome=done reason=- route=docx`;
  - `[convert][CONVERSION_SKIPPED] … reason=unsupported_source`;
  - `[describe][DESCRIPTION_SKIPPED] … reason=description_not_built`.

  The convert and describe lines carry the unit's identifiers (`operation`, `item_id`, `sha256`, `epoch`, `unit`). A module test drives the four events and requires their keys to equal the sample's.
- **The host expands the templates (`SRV/Pipeline.test.ts`, `sampleEvents`).** Before relaying, each line of every sample file is turned into a line of the trace format:
  1. drop empty lines and lines starting with `#`;
  2. prefix `2026-01-01 00:00:00,000 ` to a line without a timestamp;
  3. replace the placeholders `OP` with the `identifier` form's sample and `SHA` with the `digest` form's sample;
  4. remove the optional marker in either spelling, `?key=` and `key?=`, keeping the key;
  5. fill an empty value with the sample of the key's form in the vocabulary;
  6. add `operation_id`, `sha256` and `reader=-` with their forms' samples to a line that lacks them.

  The four existing relay tests then run on the expanded lines unchanged: every line is relayed with every key, the real writer keeps every fact, reserved keys and unknown keys drop it. `SRV/PipelineVocabulary.test.ts` relays every listed key with its form's sample and accepts every listed reason.

### Logs

- **Module.** `ROUTE_SELECTED kind text_hint format` after the first successful digest check, at take-in for a receipted document or at submission for a standalone caller (`format` is the hint or `-`); `RECEIPT_COMMITTED kind promoted`; the converter's own events (functions `read_host_image`, `read_host_docx`, `read_host_pptx`, `read_host_xlsx`, `read_host_csv`) with their `operation_id`, linked to the unit by `READER_RETURNED reader_operation`; `CONVERSION_SKIPPED`; `DESCRIPTION_SKIPPED`; `RESULT_COMMITTED step outcome reason`; `SOURCE_REFUSED reason=source_limit` for a source over 2 GiB.
- **Host.** `HANDOFF_ENQUEUED` (`origin=deferred` for a re-admitted hinted version), `LINKED`, `LINK_DEFERRED`, `CANDIDATE_SELECTED kind`, `SUBMISSION_ACKNOWLEDGED`, `RESULT_VERIFIED` and `OUTCOME`. A relayed service line keeps every key; `RELAY_DROPPED` counts 0 in every acceptance run.

### Order of landing

One after another, each step accepted before the next. The code state already holds all four converters, the merged vocabulary and all five samples, so step 1 makes the host relay all of them. Steps 2–4 then add only a kind's route line, its suffixes and its acceptance.

0. **Before:** T-041 is in the code state. T-040 lands first by default (target 2026-11-27), on `door.py` `_take` (activity `taking_in`), `door_http.py` `_call` (the quiet-read header and new routes) and the shared host files. This specification's edits are written onto T-040's code, unless the exact hunks show no conflict.
1. **Machinery, vocabulary and pictures:**
   - the module: routes `FORMATS`, hints, size bound, promotion, the `convert` and `describe` branches, `Door._note`;
   - the host: the format sent, kinds, `Receipt`, header members, the link rule, every reason, every key and the template expansion, `candidate()`'s format clause;
   - `door_formats.txt`, and the `image` route line and suffixes.

   Accepted by AC-1, AC-5 (image cases), AC-9 (sample relay and vocabulary) and AC-10.
2. **DOCX:** route line and suffix. AC-2, AC-5 (DOCX cases).
3. **PPTX:** route line and suffix. AC-3, AC-5 (PPTX cases).
4. **XLSX and CSV:** route lines and suffixes. AC-4, AC-5 (the rest), AC-8, AC-9 (log reconstruction).
5. **Every placement handed over:** the dispatcher and reconciliation stop filtering and `hasPdfPrefix` goes; the `skipped / unsupported_source` item; `candidate()` without a prefix read. AC-6, AC-7, AC-11, AC-12.

### Coordination with T-041 and T-040

- **Functions this specification changes**, so the two tasks can order their edits:
  - `SRV/FolderWatch.ts`: `HandOffRules`, `handOffRules`, `placementOf`, and the comment above them.
  - `SRV/PipelineQueue.ts`: `Registration`, `PipelineClientLike.submit` and `.recover` (a `format` argument), `submitJob` (the watch branch), `admit` (the link rule and `origin`), `reconcile` (offer all; hinted preferred; hinted `unknown` resubmitted), `hasPdfPrefix` (removed at step 5). Not the queue-contents reads T-040 adds.
  - `SRV/PipelineClient.ts`: the request body type, `submit`, `recover`, `observe` (promotion and accepted kinds), and the exported `submit`/`recover` wrappers. Not `lookup` or any new read.
  - `SRV/PipelineProcess.ts`: the module-level key sets and the per-key form matching in `decodePipelineTrace`.
  - `SRV/PipelineResult.ts`: `KnownKind` and `Receipt`, `Snapshot` (`kind`), `event` (`change`), `header`, `serviceReasons`, `descriptionSkipped`, `checkedSnapshot`, `verifyNote` (its kind type), `ItemHistory`'s event handling.
  - `SRV/PipelineViewLive.ts`: `candidate()`, the `hasPdfPrefix` dependency and `prefixVerdicts`; `SRV/Pipeline.ts`: the `hasPdfPrefix` argument only.
  - `MOD/tests/fixtures/host_vocabulary.json`: the two reason entries.
- **Module files, unavoidable.** The direct route cannot avoid `door.py`, `door_http.py` and `door_store.py`: the hint is validated, passed, promoted and its refusal kept there. The edits are one to three lines in each of `Door.submit`, `Door._hash`, `Door._take`, `Door._note`, `door_http._call` (the submit branch) and `DoorStore.receive`. T-040 changes `_take` and `_call` first; these lines are written onto its code. `door.py` `_run_step` (`describe_due`) is not changed here: T-040's no-model rule changes it.

### What stays for SPEC-013's slices, and what this duplicates

- **Duplicated now, replaced later:** the hint list in two places (`handOffRules` in the host, `FORMATS` in the module); the `unsupported` sets of `image` and `pptx` in `routes.py`, which the record's `unsupported` field will hold; per-kind branches in `door_steps.convert` and `describe` that `convert` and the adapter replace (slices 2–3); the five header members and kind literals that slice 5's table generates; `CANDIDATE_SELECTED kind=` written per branch.
- **Not built here:** `inspect` at admission and signatures (slice 2); `reverify`, the span checks, the `fragments` writer and offline reader for non-text spans, `eligible_runs`, and so the description of DOCX, PPTX, XLSX and CSV (slice 3); the shared visual service (slice 4); the host format table and per-format files with header fields, body validators and summary keys (slice 5); the `summary` projection in `stages.convert`.
- **Effects on other specifications, amended by their own Architect:**
  - SPEC-013: AC-2's case "a non-PDF file with an unregistered suffix → `not_pdf`" becomes `skipped / unsupported_source`, and the PDF host chain loses `PREFIX_SELECTED` (`CANDIDATE_SELECTED kind=-` instead). Its goldens (slice 1) are recorded on a code state that includes this change.
  - SPEC-030: AC-3's clauses "a PNG blob is `not_a_candidate`" and "an unreadable blob is `blob_unreadable`" no longer hold.
  - SPEC-021: AC-2's clause "one refused `not_pdf` ends at once" no longer holds.

### How the formats' stage-B criteria are met

| Stage-B criterion | Here |
|---|---|
| SPEC-014 AC-10 (watched picture, standalone OCR, `again`) | AC-1, AC-8 |
| SPEC-014 AC-11 (`.jpg` with PDF bytes, `.png` with text, `.heic` with MP4, `.txt` with PNG) | AC-5, with the refusals as `unsupported` items, not admission refusals |
| SPEC-015 AC-8 (watched `.docx`, same note; `not_docx`, `docx_encrypted`) | AC-2, AC-5 |
| SPEC-015 AC-9, AC-10 (description, re-derivation refusal) | shared DOCX description route and verified native ranges |
| SPEC-015 AC-11, SPEC-019 restricted mode (pictures in restricted runs) | the converters' own, accepted at stage A; unchanged, not repeated |
| SPEC-016 AC-9 (watched deck; DOCX named `.pptx`; `.pptm`) | AC-3, AC-5; `.pptm` ends `skipped / unsupported_source` (was `not_pdf`); its description part waits for slice 3 |
| SPEC-016 AC-10, SPEC-019 AC-13 (changed bytes before description) | not reached: no description runs; waits for slice 3 |
| SPEC-019 AC-12 (watched workbooks and CSV, `.xlsm`, `.xls`, renamed DOCX, `.tsv` UTF-16LE, Windows-1251) | AC-4, AC-5; the description part waits for slice 3 |

## Acceptance criteria

All runs go through the real watched folder of a running host started by `scenarios/check_watched_formats.py` (new; it builds on `check_host_pipeline.Host`, the harness of the text and speech drivers), on invented files only, made by each format's fixture script (`image_fixtures.py`, `docx_fixtures.py`, `pptx_fixtures.py`, `sheet_fixtures.py`).
- Each file is placed only after the previous one is final.
- Every placement has bytes of its own: no two placements of a run share a digest, except where AC-7 asks for it.
- Each note is read three ways and compared by SHA-256: `GET /v1/notes/{sha256}`; `PipelineView.note` and `PipelineView.states` through the driver channel `view`; and the host's `RESULT_VERIFIED`/`OUTCOME`.
- **Run A**: no model role. **Run B**: page role and text role both `gpt-6.1-terra` at the OpenAI endpoint, each through `scenarios/counting_proxy.py`, which counts requests by role.
- Run A and run B each use their own host data directory and their own service instance, so no item of one is seen by the other.
- A run ending `model_unreachable` on a picture is repeated; after 3 such runs the criterion is reported pending.

### AC-1 · A picture placed in a watched folder ends as a final `image` item with its note, with and without the page model

- **Verified by:** `check_watched_formats.py NEW_DIRECTORY image` places SPEC-014's HEIC photo, three-page TIFF scan and PNG diagram, in run A and in run B; `scenarios/read_host_image.py` on the same files with the same roles for comparison.
- **Passes when:**
  - Each item is `final`, kind `image`, convert `done`; the three readings of each note agree on its SHA-256; `states` answers `handOff: given`, `service.known: true`, `final: true`.
  - Run A: each note's SHA-256 equals the stage-A reader's, 0 model requests, describe `waiting / not_described` (or `skipped / model_not_configured` once T-040's rule is in). Each final within 120 s of placement.
  - Run B: `convert.model` is `gpt-6.1-terra`; each note has a `### Visual content (picture N)` section for at least one unit; the page requests per file equal the stage-A reader's count for that file (2 for a one-picture file); a scan with verified transcription gets Brief and Contents. Without eligible OCR the description is `skipped / no_eligible_text` with zero text requests. Each final within 10 minutes.
- **Trace:** host `CANDIDATE_SELECTED kind=image`; module `ROUTE_SELECTED format=image`, `RECEIPT_COMMITTED kind=image`, `read_host_image` `ROUTE_SELECTED kind=image` … `FINISHED outcome=success`, `READER_RETURNED outcome=done route=image`, run B `PAGE_MODEL_STARTED picture=N`, `DESCRIPTION_SKIPPED reason=no_eligible_text`; host `OUTCOME ok=true`.

### AC-2 · A DOCX ends as a final `docx` item with its note and its pictures read

- **Verified by:** as AC-1, with SPEC-015's main fixture and its pictures fixture, compared with `scenarios/read_host_docx.py`.
- **Passes when:** as AC-1, with kind `docx`; run A notes equal the stage-A reader's byte for byte and `convert.model` is absent. The pictures fixture in run B keeps a reading block and `convert.model` is `gpt-6.1-terra`. In run B both notes have `describe: done`, the same text model, and a valid compact guide and eligible runs under SPEC-015 AC-9. Time bounds as AC-1.
- **Trace:** `CANDIDATE_SELECTED kind=docx`, `read_host_docx` events, `READER_RETURNED outcome=done route=docx`, run B `PROVENANCE_VERIFIED`, `TEXT_NOTE_PACKAGED`.

### AC-3 · A PPTX ends as a final `pptx` item with its note and its pictures read

- **Verified by:** as AC-1, with SPEC-016's main and picture fixtures, compared with `scenarios/read_host_pptx.py`.
- **Passes when:** as AC-2 for conversion, with kind `pptx`. In run B the description is `skipped / description_not_built` with zero text requests.
- **Trace:** `CANDIDATE_SELECTED kind=pptx`, `read_host_pptx` events, `READER_RETURNED outcome=done route=pptx`.

### AC-4 · Workbooks and CSV files end as final `xlsx` and `csv` items with their notes

- **Verified by:** as AC-1, with SPEC-019's main workbook, picture workbook and 50,001-row workbook, a `.xlsm` copy of the main workbook with one changed cell (so its bytes differ), a `.tsv` in UTF-16LE and a Windows-1251 `.csv`, compared with `scenarios/read_host_sheet.py --kind xlsx|csv`.
- **Passes when:** conversion is `done` with kind `xlsx` (including `.xlsm`) or `csv`. The `.tsv` note says `delimiter: tab` and the Windows-1251 note `source_encoding: windows-1251`, matching the stage-A reader. The 50,001-row workbook is final within 120 s in run A. In run B, [SPEC-025](SPEC-025-enrich-xlsx-and-csv-with-row-citations.md) governs description. A successful description carries a reversible compact guide with verified eligibility. A failed description records the actual reason and leaves the conversion readable. Run A still preserves the exact conversion bytes and records `model_not_configured`.
- **Trace:** `CANDIDATE_SELECTED kind=xlsx|csv`, `read_host_xlsx` / `read_host_csv` events, `READER_RETURNED outcome=done route=xlsx|csv`, and for run B the matching re-verification and description outcome events under SPEC-025.

### AC-5 · A file that is not what its name says ends with its kind's stable reason, and the bytes decide over the name

- **Verified by:** run A placements: an empty `.docx`; an encrypted-package `.docx` (SPEC-015 fixture); a ZIP named `.docx`; a DOCX named `.pptx`; a truncated `.pptx` (central directory cut); a CFB stand-in named `.xls`; a DOCX named `.xlsx`; a UTF-32 `.csv`; a `.png` holding UTF-8 text; a `.heic` holding an MP4; a `.jpg` holding a fictional PDF; a `.txt` holding PNG bytes. Each fixture made distinct from the others where two would share bytes.
- **Passes when:** each is a final item:
  - `docx` `unsupported / empty_source`; `docx` `unsupported / docx_encrypted`; `docx` `unsupported / not_docx`;
  - `pptx` `unsupported / pptx_not_presentation`; `pptx` `failed / pptx_malformed`;
  - `xlsx` `unsupported / xlsx_legacy_binary`; `xlsx` `unsupported / xlsx_not_workbook`; `csv` `unsupported / csv_encoding_unsupported`;
  - `image` `unsupported / picture_unsupported`, twice;
  - the `.jpg` a `pdf` item converted `done`; the `.txt` a `text` item `unsupported / unsupported_format`.

  Each of these refused items has `note: null`, top-level `state: "failed"` and `describe: skipped / not_converted`, and the host logs `OUTCOME ok=false` with the same reason. 0 model requests.
- **Trace:** the converter's `FAILED stage reason error_class` once, then `READER_RETURNED outcome=unsupported|failed reason=<r>`, `RESULT_COMMITTED step=convert outcome=… reason=<r>`.

### AC-6 · A file of no supported kind ends as a final item that says so

- **Verified by:**
  - run A placements: `notes.zip` (a fictional ZIP), `legacy.doc` (a CFB stand-in), an extensionless file of 4 KiB random bytes, a 1 GiB file of random bytes named `big.bin`, and an extensionless fictional PDF; then the T-040 listing (`GET /v1/items`);
  - a module test submitting a sparse non-media file of 2 GiB + 1 byte, with no hint and with the hint `docx`.
- **Passes when:**
  - The four unsupported files are items of kind `unknown` with exactly the reply shown under "The reply" (convert `skipped / unsupported_source`, `final: true`, `state: "done"`, `note: null`, `describe: skipped / not_converted`). The host decodes each without `invalid_response` and logs `OUTCOME ok=false reason=unsupported_source`. `states` answers `handOff: given`, `service.known: true`, `final: true`, `convert.state: "skipped"`.
  - No conversion reads their bytes (`CONVERSION_SKIPPED`, no reader event). `big.bin` is final within 60 s of placement.
  - The extensionless PDF is a `pdf` item converted `done`.
  - In the listing, the four rows are `idle` and counted in `final`, not in `failed`.
  - The 2 GiB + 1 byte file is refused 422 `source_limit` both times, with 0 bytes read (no `SOURCE_READ`) and no item.
- **Trace:** host `CANDIDATE_SELECTED kind=-`; module `ROUTE_SELECTED kind=unknown format=-`, `RECEIPT_COMMITTED kind=unknown`, `CONVERSION_SKIPPED reason=unsupported_source`, `RESULT_COMMITTED step=convert outcome=skipped reason=unsupported_source`; no `PREFIX_*` line; `SOURCE_REFUSED reason=source_limit` for the oversized file.

### AC-7 · A hinted version is never answered as unsupported because the same bytes have another name

- **Verified by:** run A, four cases:
  1. `report.docx` and `report.docx.bak` with the same bytes, placed in one pass;
  2. the `.bak` placed first and `report.docx` 2 s later;
  3. `scan.bin` placed and final as an `unknown` item, then renamed `scan.png`, then the worker restarted by the driver;
  4. a module test: a `docx`-hinted submission of bytes already held by an `unknown` item, changed between submission and take-in, then read with `GET /v1/notes/{sha256}`.
- **Passes when:**
  - In cases 1–3 the item ends kind `docx` (or `image`), converted `done`, its note equal to the stage-A reader's, and the `.docx` and `.png` versions end `OUTCOME ok=true`.
  - The `.bak` version ends `ok=true` or `ok=false reason=unsupported_source`, never anything else.
  - Where the unhinted copy reached the service first, the item has a promotion epoch (`RECEIPT_COMMITTED promoted=True`).
  - In case 3 the promotion is made by reconciliation after the restart.
  - In case 4 the read answers 409 `changed_since_submitted`, not the `unknown` item.
- **Trace:** `LINKED`, or `LINK_DEFERRED` then `HANDOFF_ENQUEUED origin=deferred`, for the hinted version; `RECEIPT_COMMITTED kind=docx promoted=True` where the bytes were first `unknown`; `RECONCILE_FOUND` and `HANDOFF_ENQUEUED origin=reconcile` for case 3; `RECEIPT_REFUSED reason=changed_since_submitted` for case 4.

### AC-8 · Reprocess works for every new kind and for an unsupported item

- **Verified by:** after AC-1 to AC-4 and AC-6 in run A, the driver channel's `again` on one item of each of the five kinds and on the `notes.zip` item; then `POST /v1/notes/{sha256}/again` with `"step": "describe"` on the DOCX item.
- **Passes when:** each `again` opens a new epoch (`RESTART_COMMITTED`) that ends final with the same note SHA-256 as before (the five kinds) or again `skipped / unsupported_source` (`notes.zip`), and the host logs `RESULT_VERIFIED` or `OUTCOME` for the new epoch; the describe-only request is refused 422 `step_not_supported`, as for every kind but media.
- **Trace:** `RESTART_COMMITTED`, then the kind's sequence from AC-1–AC-6.

### AC-9 · The logs alone reconstruct a success and a failure, and the host drops no line

- **Verified by:**
  - a Verifier reads only the host log and the relayed service log of run B's DOCX-with-pictures placement and of AC-5's truncated `.pptx`, and reconstructs for each: the stages reached, the route chosen, the outcome, and for the failure the last boundary passed before it; compares them with the service's reply and the feed;
  - `pnpm test` runs `Pipeline.test.ts` and `PipelineVocabulary.test.ts`; `uv run --locked pytest` runs the module's sample tests and `door_formats.txt`'s.
- **Passes when:** both accounts match the reply and the feed; every service line of both runs appears in the host log with all its keys; `RELAY_DROPPED` appears 0 times in every run of AC-1 to AC-8; every line of every sample file, expanded as stated, is relayed with all its keys; every listed key and reason is accepted; the module's samples are unchanged and still pass their own tests.
- **Trace:** success: `CANDIDATE_SELECTED kind=docx` → `RECEIPT_COMMITTED` → `read_host_docx` `PAGE_MODEL_*` → `READER_RETURNED outcome=done` → `RESULT_COMMITTED step=convert` → `DESCRIPTION_SKIPPED` → `RESULT_VERIFIED`; failure: … `read_host_pptx` `FAILED stage=… reason=pptx_malformed` → `READER_RETURNED outcome=failed` → `OUTCOME ok=false reason=pptx_malformed`.

### AC-10 · The host's closed sets stay closed

- **Verified by:** host tests with a stub service.
- **Passes when:**
  - Refused:
    - an unregistered kind in a snapshot or a receipt gives `invalid_response`;
    - a note whose header kind differs from the item's gives `invalid_note_header`;
    - an unlisted reason gives `invalid_response`;
    - convert `skipped` gives `invalid_response` with any reason but `unsupported_source`, on a kind other than `unknown`, with a note, with top-level `state` other than `done`, with `stage` other than `convert`, or with `describe` other than `skipped / not_converted`;
    - `description_not_built` on `image`, `pdf`, `text` or `media` gives `invalid_response`;
    - a trace line with an unlisted key, or with `state=` outside its form, is dropped and counted.
  - Accepted: the five kinds in snapshots and receipts; `skipped / unsupported_source` with `final: true` and with `final: false`; every listed reason.
- **Trace:** the host's existing refusal events.

### AC-11 · PDF, text and speech behave as before, except where the filtering was asserted

- **Verified by:** `scenarios/check_host_pipeline.py NEW --only versions`, `check_watched_text.py`, `check_text_host_versions.py`, `check_http_service.py`, `check_mixed_pdf_host.py` (real page and text roles), `check_watched_speech.py NEW SOURCE interrupt`, `check_speech_formats.py`, `check_pipeline_view.mjs`; `uv run --locked pytest`; `pnpm check` and `pnpm test`.
- **Passes when:** all pass. Their PDF, text and speech notes and reasons are as before. The only assertions that change are those of today's filtering, and they change exactly so:
  - `check_host_pipeline.py:541`: `plain` ends `skipped / unsupported_source` as an item, and the feed gains that item's events.
  - `check_host_pipeline.py:576`: the PDF chain holds `CANDIDATE_SELECTED` in place of `PREFIX_SELECTED`.
  - `check_text_host_versions.py:44`: `first["epoch"]` is 0. When `a.unknown` reached the service first, it is the promotion epoch instead, which the item's feed shows as `started_again` after `received`. `bodySha256` is unchanged.
  - `check_text_host_versions.py:48`: `a.unknown`'s outcome is `ok=true` or `unsupported_source`.
  - `check_text_host_versions.py:49-50`: `plain` ends `unsupported_source` and has an item of kind `unknown`.
  - `check_http_service.py:418-421`: the unhinted non-PDF file ends `skipped / unsupported_source`, with top-level `state: "done"` and `review: []`.
  - `check_pipeline_view.mjs`: the two invented `.png` files are renamed `i0.bin` and `i1.bin` at step 1, where they are still `not_a_candidate`. From step 5 they are `given`, with `service.known: true` and convert `skipped / unsupported_source`, and their notes are still not found.
- **Trace:** each scenario's own.

### AC-12 · Files already in a folder when the service starts are all handed over once

- **Verified by:** with the host stopped, a watched folder receives 20 invented files (4 of each kind) and 5 unsupported files, 25 distinct contents; then the host starts (run A).
- **Passes when:**
  - all 25 become final items within 5 minutes of `READY_VALIDATED`;
  - each content has exactly one item with exactly one `received` event;
  - for the first worker, `RECONCILED`'s `submitted + observed + final` equals 25 and `lookup_failed` is 0. The folder pass's own hand-offs are counted as `observed`.
  - no file of the five kinds ends `unsupported_source`.
- **Trace:** `HANDOFF_ENQUEUED` for each placement (origin `handoff` or `reconcile`), `RECONCILED`, then each kind's sequence.

## Scope of change

**May change — host (steps 1–5):**
1. `SRV/FolderWatch.ts`: `HandOffRules`, `handOffRules`, `placementOf`, the comment above them.
2. `SRV/PipelineQueue.ts`: `Registration`, `PipelineClientLike`, `submitJob`, `admit`, `reconcile`, `hasPdfPrefix` (removed).
3. `SRV/PipelineClient.ts`: the request body type, `submit`, `recover`, `observe`, the exported wrappers.
4. `SRV/PipelineResult.ts`: `KnownKind`/`Receipt`, kinds, `event` changes, `header`, `serviceReasons`, `descriptionSkipped`, `checkedSnapshot`, `verifyNote`, `ItemHistory`.
5. `SRV/PipelineProcess.ts`: the key sets and form matching of `decodePipelineTrace`.
6. `SRV/PipelineViewLive.ts`: `candidate()`, the `hasPdfPrefix` dependency and `prefixVerdicts`; `SRV/Pipeline.ts`: the `hasPdfPrefix` argument.
7. Tests:
   - `Pipeline.test.ts`: the template expansion in `sampleEvents`;
   - `PipelineVocabulary.test.ts`;
   - `PipelineQueue.test.ts`: prefix cases become submissions, the link rule, the `not_pdf` dispatch case of SPEC-021 AC-2 removed;
   - `PipelineView.test.ts`: SPEC-030 AC-3's PNG and unreadable-blob clauses;
   - `PipelineClient.test.ts`.

**May change — module:**
1. `MOD/src/memory_os/routes.py`: `FORMATS`, `HINTS`, `PROMOTABLE`, `convert_format`.
2. `door_source.py`: `hash_source`.
3. `door.py`: `Door.submit`, `Door._hash`, `Door._take`, `Door._note`.
4. `door_http.py`: `_call` (submit branch).
5. `door_store.py`: `DoorStore.receive`.
6. `door_steps.py`: `convert`, `describe`.
7. `MOD/tests/fixtures/host_vocabulary.json` (two reason entries), `MOD/tests/fixtures/trace_samples/door_formats.txt` (new), module tests: the new branches, the size bound, `Door._note`'s refusal for a `docx` hint over an `unknown` item (AC-7 case 4), the `door_formats.txt` comparison.
8. `MOD/scenarios/check_watched_formats.py` (new) and its scenario record; the assertions AC-11 lists in `check_host_pipeline.py`, `check_text_host_versions.py`, `check_http_service.py` and `check_pipeline_view.mjs`.
9. `MOD/docs/architecture/MAP.md` rows; `MOD/AGENTS.md`'s "Run with Knowledge OS" sentence on what the watcher routes.

**Must not change:**
- the converters' code, their trace samples and their notes as accepted at stage A (a defect found is a defect of that format, fixed under its specification);
- `SRV/PipelineView.ts` and every function of `PipelineViewLive.ts` but the three named; the client's lookups and reads; the queue-contents reads; the service's listing, per-item log and quiet reads (T-040's);
- `door.py` `_run_step` (`describe_due`, T-040's no-model rule);
- the store schema (version 5) and the contract `memory-os-door/2`; prompts, schemas, budgets, egress rules and private-run switches; the 50 MiB document limit and the 2 GiB media limit;
- the PDF, text and speech routes and their notes.

**Has to keep working:** every scenario of AC-11, as AC-11 states; the restricted-mode rules of every converter; SPEC-021's hand-off guarantees (no version lost, the folder never waits).

## Open questions

- [non-blocking] **For the owner (the Orchestrator asks): description of DOCX, PPTX, XLSX and CSV.** After this change these notes are converted, with their pictures read by the page model, but without the Brief, Contents and Outcomes that text gets. That needs SPEC-013's slice 3. Recommendation: build slice 3 next, before the other slices, so these four kinds get their description first; until then the status screen says "enrichment of this file type is not built yet".
- [non-blocking] **For the owner: the first start after step 1, and again after step 5, hands over files already in the watched folders.**
  - After step 1, every file of the new kinds is converted, and with a page role its pictures are read: about 2 page requests per picture file and up to 16 per document.
  - After step 5, every other file up to 2 GiB gets an item of its own, a row on the status screen, and is hashed twice by the service.

  Recommendation: accept (time over money, as the owner's defaults say). A start without the page role converts them locally, and `again` reads the pictures later.
- [non-blocking] **Known limit.** A rename while the folder watch is running starts no version (`FolderWatch.ts`). A file renamed from an unregistered name to a registered one is offered under its kind at the next worker start (AC-7, case 3). A copy under the new name is handed over at once. If the server was off at the time of the rename, the resumed watch can also offer the changed hint while it catches up.
- 2026-11-24 · Architect: answered the Verifier's reading (4 blocking, 13 non-blocking), each checked in the combined code state:
  - **B1.** `checkedSnapshot` accepts `skipped / unsupported_source` whatever `final` is, as `failed` and `unsupported` are accepted (`PipelineResult.ts:209-217`). AC-10 states both values.
  - **B2.** Option (a). The samples stay templates. `Pipeline.test.ts` expands them in six stated steps. `door_formats.txt` is written in `pdf.txt`'s complete-line form. Step 1 now relays the whole vocabulary and all samples, because the code state already holds them; steps 2–4 add only route lines and suffixes.
  - **B3.** Accepted the extra promotion epoch. Holding an unhinted submission until its pass ends would couple the pass to the dispatcher for a rare case. With the swap removed, the link rule has one path (`LINK_DEFERRED`, then re-admission). AC-11 states the changed assertions of `check_text_host_versions.py:44` and `:48`.
  - **B4.** `Door._note` re-raises a kept take-in refusal for every hint. It is in the changed lists and has a module test for `docx` (AC-7, case 4).
  - **N1.** The model of a DOCX conversion is derived from `counts["pictures_read"]`. There is one vocabulary file, already merged; only two reason entries change.
  - **N2.** A converter's `unsupported_source` goes through `_source_reason` and becomes `source_changed`.
  - **N3.** `KnownKind`/`Receipt` get the five kinds and are listed for T-040.
  - **N4.** `candidate()` derives its verdict from `placementOf`: the format clause at step 1, no prefix read at step 5. `hasPdfPrefix`, `prefixVerdicts` and the `Pipeline.ts` argument are removed; `verdictLimit` stays. T-040 does not touch `candidate()`.
  - **N5.** The `.txt` holding PNG bytes ends `unsupported / unsupported_format` (`text.py:111-112`).
  - **N6.** Runs A and B use separate host data and instances, and placements have unique bytes.
  - **N7.** AC-7's case 3 is a rename followed by a worker restart.
  - **N8.** AC-12 counts `submitted + observed + final` = 25 and requires one `received` per item.
  - **N9.** AC-11 and the effects now list `check_host_pipeline.py:576`, `check_http_service.py:418-421`, `check_pipeline_view.mjs` and SPEC-021 AC-2 (its `:153`); "Why the contract stays `memory-os-door/2`" is added.
  - **N10.** A non-media file over 2 GiB is refused 422 `source_limit` before it is read, which is not retryable. This is an accepted limit; such a file has no item. The open question states that every other unsupported file gets a row at first start.
  - **N11.** The deferral is logged `LINK_DEFERRED`, and its re-admission `HANDOFF_ENQUEUED origin=deferred`.
  - **N12.** `docx`, `xlsx` and `csv` use their result's `outcome`; only `image` and `pptx` keep a set in `routes.py`, because their code holds none.
  - **N13.** The vocabulary line is rewritten: the file is already the union, and only the two reason entries change.
  - Also: T-040 lands first by default and this specification's edits are written onto it. The sentence on where T-041 lands is replaced by its presence in the code state. The open question on `candidate()` is closed by the agreement with T-040.

  Status stays `draft` for a reading of the changed lines.
- [non-blocking] **Wording, for the Implementer.** In `Door._note`, "every hint" means a hinted submission (text or one of the five formats), not an unhinted one: an unhinted refusal still does not hide an existing item, as today. Under "Size bound", unhinted files from 50 MiB to 2 GiB end `skipped / unsupported_source` only when they are not PDF; an unhinted PDF of that size still ends `failed / source_limit`.
- [non-blocking] **For later (the status screen).** A non-media file over 2 GiB is refused at submission and has no item, so the view answers `given` with `service.known: false` for as long as it stays. Accepted here: such files already fail at the 50 MiB document limit, so only where the failure shows changes, and a bound is needed for PDF and text as well, which are unhinted or hinted alike. If the screen must show these files, keep the host's last refusal per version and show it in the view.
- 2026-11-24 · Verifier: read once (4 blocking, 13 non-blocking findings); the corrected lines were confirmed against the code state. The six-step template expansion turns every line of the six sample files into a line whose keys and values all fit the vocabulary's forms. All blocking findings are answered. Status `ready`.

## Result reasons for the status screen

Every reason a conversion or description of the five kinds and of an unsupported item can end with, and one plain phrase each. The list is closed: a reason not in it is a defect. Refusals before an item exists (`not_found`, `unreadable`, `symlink`, `changed_during_read`, `changed_since_submitted`, `source_limit` over 2 GiB, …) are shared by every kind and not listed here. A picture that could not be read inside a document is named in the note, not here.

| Reason | Stage, kinds | Words |
|---|---|---|
| `unsupported_source` | convert `skipped`, unknown | Knowledge OS doesn't read this kind of file yet. |
| `empty_source` | convert, all five | The file is empty or holds nothing to read. |
| `source_limit` | convert, all five | The file is larger than 50 MiB. |
| `source_changed` | convert, all five | The file changed while it was being read. |
| `source_missing` | convert, all five | The file was gone when it was read. |
| `source_unreadable` | convert, all five | The file could not be read from disk. |
| `markdown_limit` | convert, docx, pptx, xlsx, csv | The converted note would be larger than 16 MiB. |
| `unexpected_error` | convert, all five | The converter stopped on an error it does not recognise. |
| `unexpected` | convert or describe, all | The work stopped on an unexpected error. |
| `attempts_exhausted` | convert or describe, all | The work was started 3 times without finishing and was given up. |
| `picture_unsupported` | convert, image | The picture's format is not one Knowledge OS decodes (for example SVG, RAW or EPS). |
| `picture_limit` | convert, image | The picture is too large to decode. |
| `picture_malformed` | convert, image | The picture file is damaged. |
| `not_docx` | convert, docx | The file is not a Word document. |
| `docx_encrypted` | convert, docx | The document is password-protected. |
| `docx_legacy_binary` | convert, docx | The document is in the old Word format (.doc). |
| `docx_variant_unsupported` | convert, docx | Macro-enabled, template and Strict Word files are not read. |
| `docx_malformed` | convert, docx | The Word document is damaged. |
| `docx_archive_limit` | convert, docx | The Word document's package is larger than the limits. |
| `docx_xml_limit` | convert, docx | The Word document's content is larger or deeper than the limits. |
| `visual_unread` | convert, docx | The document holds only pictures, and none of them could be read. |
| `pptx_not_presentation` | convert, pptx | The file is not a PowerPoint presentation. |
| `pptx_encrypted` | convert, pptx | The presentation is password-protected. |
| `pptx_legacy_binary` | convert, pptx | The presentation is in the old PowerPoint format (.ppt). |
| `pptx_strict_unsupported` | convert, pptx | Presentations saved as Strict Open XML are not read. |
| `pptx_malformed` | convert, pptx | The presentation file is damaged. |
| `pptx_limit` | convert, pptx | The presentation is larger than the limits. |
| `xlsx_not_workbook` | convert, xlsx | The file is not an Excel workbook. |
| `xlsx_encrypted` | convert, xlsx | The workbook is password-protected. |
| `xlsx_legacy_binary` | convert, xlsx | The workbook is in the old Excel format (.xls). |
| `xlsx_binary_unsupported` | convert, xlsx | Binary workbooks (.xlsb) are not read. |
| `xlsx_strict_unsupported` | convert, xlsx | Workbooks saved as Strict Open XML are not read. |
| `xlsx_malformed` | convert, xlsx | The workbook file is damaged. |
| `xlsx_limit` | convert, xlsx | The workbook is larger than the limits. |
| `csv_not_text` | convert, csv | The file is not text. |
| `csv_encoding_unsupported` | convert, csv | The file's text encoding is not one Knowledge OS reads. |
| `csv_malformed` | convert, csv | The table file is damaged. |
| `csv_limit` | convert, csv | The table is larger than the limits. |
| `csv_setting_invalid` | convert, csv | The service's setting for old text encodings is invalid. |
| `not_described` | describe `waiting`, all five | Waiting for enrichment. |
| `model_not_configured` | describe `skipped`, all five | No text model is configured, so the note was not enriched. |
| `no_eligible_text` | describe `skipped`, image or docx | The file has no eligible text to enrich. |
| `description_not_built` | describe `skipped`, pptx, xlsx, csv, or historical docx | Enrichment of this file type is not built yet; the converted note is complete. |
- Note 2026-11-24 by the Orchestrator, no change of behaviour: the owner decided that files uploaded through the app are processed like watched files (a later task adds that hand-off). So the suffix→kind table of `HandOffRules` is also exposed as one exported function that decides the kind from a bare file name, which `placementOf` uses; the upload hand-off will call the same function. Status stays `ready`.
- 2026-11-24 · Orchestrator: the owner's answer to the open question on describing DOCX, PPTX, XLSX and CSV: «Yes, converted first» (Q-037) — converted-only now, SPEC-013's slice 3 next.
- 2026-11-25 · The merge into `dev` (this specification together with the uploaded-files work, SPEC-032): the rule of this specification is the one the host keeps. Every placement of a watched folder is offered and the service decides a file by the hint of its name and its bytes; the host's PDF-prefix gate (`hasPdfPrefix`, `PREFIX_SELECTED`/`PREFIX_SKIPPED`) and the view's `candidate()` and `not_a_candidate` are gone. An upload follows the same rule: it is registered by the name it was uploaded with (`registrationFor(..., nameFor(fileId), rules)`, so `hintOfName` gives its hint) and is offered like a placed file, so a file of no read kind reads `given` with the service's `skipped / unsupported_source` item, which the app shows as "Not supported" ([SPEC-051](SPEC-051-a-file-uploaded-in-the-app-is-processed.md), U2). This replaces the clauses SPEC-032 named for it: its `not_a_candidate` branch of "What we build" 5, AC-2, AC-4's `s.txt` clause and AC-6's `w.bin` clause. Also from the merge: a description follows every `done` conversion, so a converted file of these kinds ends `describe: skipped` (`model_not_configured` with no text role, `description_not_built` with one) rather than `waiting`; and the picture route's child status 77 is listed with the service's own statuses.

## Amendment of 2026-12-15: the describe-only request is no longer refused for every kind but media ([SPEC-114](SPEC-114-enrich-again-from-the-stored-base.md))

- AC-8's last clause ("the describe-only request is refused 422 `step_not_supported`, as for every kind but media") is
  replaced. A describe-only request on the DOCX item is accepted and opens a describe-only epoch from the stored base with
  no conversion; it is refused 422 `step_not_supported` only for an item of kind `unknown` (the `notes.zip` item).
- Nothing else in this specification changes: the `again` that is a full request still converts on the current route.

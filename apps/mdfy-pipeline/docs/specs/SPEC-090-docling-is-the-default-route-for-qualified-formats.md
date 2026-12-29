---
id: SPEC-090
title: Docling is the default conversion route for the qualified formats, with the earlier readers as fallback
roadmap: R-03
status: ready
created: 2026-12-07
updated: 2026-12-07
---

## What we build

The owner's word on 2026-12-07 (translation): "We make Docling the default route right after the
gate run." The product's format qualification (product decision 350) found
Docling fit for most admitted formats. Today Docling converts a file only in two opt-in trials. The
first trial is SPEC-052, for DOCX and PDF digests listed in `MEMORY_OS_DOCLING_ALLOWED_SHA256`. The
second is the comparison trial of module specifications [80](SPEC-080-compare-docling-conversion-and-structural-chunks.md) and [83](SPEC-083-qualify-docling-for-plain-text-and-markdown.md) to [88](SPEC-088-qualify-docling-for-timed-media.md), for digests listed in the
manifest under `MEMORY_OS_T325_DIRECTORY`. Every other file takes the earlier readers.

After this change, a new conversion of a switched kind goes through Docling by default. The route
for each kind is the qualified Docling route. When Docling holds the file, fails, times out or is
not installed, the earlier reader converts the same file in the same unit. The note is then the
earlier reader's note, as it is today. The log says which route ran and why. Kinds that are not
switched keep the earlier readers. Instances that would lose something keep them too: a
description by the earlier Enrich, or a page-limited egress rule. No stored note is converted
again by this change.

The build starts after the Harness gate run (product decision 359) has finished on this working
copy. The gate measured the text route, which this change leaves as it is. So the gate's result
stands.

### What was checked in the code

These points were read in the combined working copy on 2026-12-07. Points that were not checked
are marked.

- `door_steps._convert` order: media first, then the unknown kind, then `_compare_docling` when
  `MEMORY_OS_T325_DIRECTORY` is set, then `local_document` for HTML and EPUB, then the SPEC-052
  route (`docling_dev.interpreter`), then the earlier readers. `_compare_docling` returns `None`,
  which means the earlier route, in several cases: a text role is set, the item is page-limited,
  the layer is not synthetic, the page rule lists pages, or the digest is unlisted. For CSV, saved
  web and images it refuses the item when a text, direct or speech role or local Whisper is
  configured (`comparison_csv_policy_invalid`, `comparison_web_policy_invalid`,
  `comparison_image_policy_invalid`).
- The Office route holds every picture unread unless the page role's endpoint is on loopback
  (`comparison_office_visual_relay_required`). The image route needs a loopback role or a Flash
  role with provider `order` and `only` equal to `[wafer, deepinfra]`
  (`comparison_image_recipient_invalid`). The models file accepts `order`, `allow_fallbacks`,
  `require_parameters` and `quantizations` under `provider`, but not `only`. These guards are why
  one instance could not hold local speech together with the Docling image and saved-web routes.
- `door.py` passes the conversion deadline and `confirm_attempt` to `convert` only for media, and
  for images while `MEMORY_OS_T325_DIRECTORY` is set. The unit's budget is 1,200 s.
- `_describe_harness` (in `door_steps.py`) describes only the `text`, `html` and `pdf` kinds. For
  `text` it passes `report=None` and verifies the base against the earlier text reader
  (`_verified_text_body`). For `html` and `pdf` it reads the Docling receipt through
  `harness_structured.load_receipt`. That function calls `docling_comparison.select(kind, digest)`,
  expects mode `local-web` or `local-office`, and reads the receipt from `Trial.directory`. Other
  kinds end `skipped / model_not_configured` (`unsupported_pilot_kind`).
- The earlier Enrich (`describe` without `MEMORY_OS_DSH_PROFILE`) rebuilds its input from the
  earlier reader of DOCX, PPTX, XLSX, CSV, HTML, EPUB, images and PDF. A Docling base of these
  kinds would fail that check. The only exception is a SPEC-052 base (`_is_docling_base`).
- The service gets one `text` hint for both TXT and Markdown. The host sends no format for text
  (`FolderWatch.ts`), so the service cannot tell the two apart. Specification 83 forbids picking the
  Markdown or literal mode from the name or by guessing from the content.
- The host relays a pipeline trace line only if every key is known and every value fits its form.
  A `code` value is at most 30 characters and has no dash. `route=docling-comparison` is the one
  special case. A Docling hold code such as `comparison_office_word_table_ownership` (38
  characters) does not fit a `code` key.
- The Docling worker runs in its own interpreter under `/usr/bin/sandbox-exec` with the network
  denied and offline. Each route checks the versions in the worker's reply:
  - every route: Docling 2.99.0, docling-core 2.82.0 and the tokenizer digest;
  - the web route also checks docling-parse 6.2.0;
  - the CSV route also checks transformers 5.8.1 and tokenizers 0.22.2.

  The layout and TableFormer weights come from the local Hugging Face cache. The RapidOCR ONNX
  models come from the `rapidocr` package's own folder.
- The timeouts: each worker call times out at `min(240 s, deadline)`. The web route also caps its
  whole attempt at 240 s. The image route caps its whole attempt, which can hold up to 16 worker
  calls, at 240 s too (`SECONDS`).
- The Office route holds a PDF that has more than 128 pages, uses `ObjStm` or `UserUnit`, or
  exceeds the raster budget of 96 megapixels or 384 MB. The share of real PDFs that this sends to
  the fallback was not measured.
- Not checked: which image containers beyond PNG and TIFF the module's image qualification corpus
  covered (HEIC, AVIF, GIF, WebP, BMP). Not checked either: that OpenRouter with provider
  `order: [wafer, deepinfra]` and `allow_fallbacks: false` never routes to a third provider.
  AC-6 checks the actual recipient.

### Which formats switch

The qualified route of each kind is the one its module task accepted. Its receipts, mode and note
format stay as accepted. The module specifications [80](SPEC-080-compare-docling-conversion-and-structural-chunks.md) and [83](SPEC-083-qualify-docling-for-plain-text-and-markdown.md) to [88](SPEC-088-qualify-docling-for-timed-media.md), and their tasks
([T-105](../../tasks/done/T-105-qualify-docling-for-plain-text-and-markdown.md), [T-106](../../tasks/done/T-106-qualify-docling-for-delimited-tables.md), [T-107](../../tasks/done/T-107-qualify-docling-for-epub-and-saved-html.md), [T-108](../../tasks/done/T-108-qualify-docling-for-pdf-and-office.md), [T-109](../../tasks/done/T-109-qualify-docling-for-standalone-images.md), [T-110](../../tasks/done/T-110-qualify-docling-for-timed-media.md)), are in this module. The converter name in the note header stays `docling-comparison`, because
the receipt readers check it and the host relays it.

| Kind (service hint) | Variants on Docling | Mode | Evidence |
| --- | --- | --- | --- |
| `pdf` | Digital, scanned and mixed pages within the Office route's limits | `local-office` | Specification 86 and its task: 171 of 175 broad checks, a 32-check focused replay. The stress PDF passed the live check through MCP (the product's live file-to-MCP check). `scan-control.pdf` was cited at rank 1 with page and rectangle (product wave B, 2026-12-07). |
| `docx` | Documents with no Word table and no hidden or unowned picture | `local-office` | Specification 86. `dune2.docx` (wave B): Flash read the inline picture at its place. |
| `pptx` | All the route admits | `local-office` | Specification 86. `ember.pptx` (wave B): the picture and the speaker notes were kept. |
| `xlsx` (XLSX, XLSM, XLTX, XLTM by the same hint) | Workbooks within the grid and book limits | `local-office` | Specification 86. `flint.xlsx` (wave B): the merge A1:C1 was kept and the picture at E3 was read. |
| `csv` (CSV and TSV) | Inputs within the compact envelope of specification 84 | delimited | Specification 84 and its task: 9 CSV and 5 TSV inputs passed on both epochs, 140 attempts and 33 controls. |
| `html` (HTML, HTM) | Saved pages without standalone `aria-hidden` prose | `local-web` | Specification 85 and its task: 107 observations. The product's live file-to-MCP check covered the resource HTML and the long table live through MCP. |
| `epub` | All the route admits | `local-web` | Specification 85: chapter bytes, order and asset places. Live picture reading is closed by AC-1 here. |
| `image` | Every container the image route admits | `local-image` | Specification 87 and its task: 216 observations. `gale.png` (wave B): the note was cited at rank 1 and the picture box kept. |

These stay on the earlier readers:

| Kind | Why |
| --- | --- |
| `text` (TXT and Markdown) | Both are qualified (specification 83), but switching them now loses description and gains nothing. (1) The service cannot tell TXT from Markdown, and the mode decides whether chunks are made. (2) Both Enrich routes check a text base against the earlier text reader and would refuse a Docling base. Every text note would lose its description. (3) The note body is byte-identical; only the converter name and a receipt differ. The receipt is consumed by nothing in this change. (4) A cold conversion costs 13 to 15 s and up to 958 MiB instead of 1 to 2 ms. Text switches together with the SPEC-081 amendment that gives the Harness Docling's Markdown blocks (product decision 357), and with a host hint that names Markdown. |
| `media` (audio, video) | Docling does not convert media. Its timed trial only makes an experimental sidecar beside the Whisper note. Specification 88 keeps that sidecar in local rehearsal, and SPEC-081 keeps timed recordings on the speech route. The trial stays opt-in under `MEMORY_OS_T325_DIRECTORY`. |
| `unknown` | Nothing reads it (`skipped / unsupported_source`), as today. |

A variant that Docling holds goes to the earlier reader of its kind, file by file. Examples: a Word
table, a PDF beyond the limits, a CSV outside the envelope, HTML with standalone `aria-hidden`
prose, a legacy binary XLS. The earlier reader gives the outcome it gives today, including its
ordinary refusals.

### Routing rule

For each conversion unit, in this order:

1. `media` and `unknown` convert as today. `media` logs `CONVERT_ROUTE_SELECTED route=earlier
   reason=kind_not_switched` first. `unknown` keeps only its existing `CONVERSION_SKIPPED` line.
2. A digest listed in the manifest under `MEMORY_OS_T325_DIRECTORY` follows the comparison trial
   exactly as today, with its isolation rules, receipts directory and refusals. Reason
   `trial_listed`. A listed digest that the trial declines takes the earlier reader, as today, still
   with `trial_listed`. The trial declines in these cases: a text role is set, the item is
   page-limited, or the layer is not synthetic. A listed digest that the trial refuses ends as
   today. For example, a listed Office file on an instance with local Whisper or a speech role
   ends `failed / comparison_office_policy_invalid` and writes no receipt.
3. The earlier reader runs, with the first matching reason:
   - The kind is not switched (`kind_not_switched`).
   - The Docling runtime is unavailable (`docling_unavailable`).
   - The item is page-limited: restricted mode, or a models-file rule that lists pages for this
     source (`source_restricted`). This keeps the existing rule "a page-limited item is read by the
     standard readers". A models-file rule restricts only the sources it lists (Amendment 1, E).
   - The instance describes with the earlier Enrich, meaning `MEMORY_OS_DSH_PROFILE` is unset and a
     text role is configured (`earlier_describe_route`). Such an instance keeps the earlier readers
     until it moves to the Harness. Today that includes a deployed instance (product
     decisions 344 and 352).
4. Otherwise Docling converts the file in the kind's mode (`qualified`).

On the Docling route, these rules apply:

- The roles configured on the instance do not refuse or bypass the route. A speech, text or direct
  role, local Whisper, the Harness profile and the layer are all allowed. The trial's role refusals
  and its synthetic-layer gate apply only to trial-listed digests.
- Picture and page reads go only to the instance's `read_pages` job (the page role), under the same
  egress rules as the earlier readers. A picture the rules do not let out is not sent. It is
  counted as `MODEL_JOB_NOT_RUN job=read_pages reason=egress_not_allowed` in `jobs_not_run`. The
  loopback-relay hold of the Office route and the `only` pin of the image route apply only to
  trial-listed digests. On the default route the recipient is pinned by the models file (`order`
  with `allow_fallbacks = false`). These are the same recipients the earlier readers already use,
  so no new recipient is added.
- The unit's deadline, `confirm_attempt` and `cancelled` (the Door's stop) reach the Docling route
  for every switched kind. `door.py` passes `cancelled` to `convert` for these kinds.
- The timeout is `min(MEMORY_OS_DOCLING_TIMEOUT_SECONDS, remaining deadline)`. The variable
  defaults to 240 and allows integers from 1 to 1,200. It replaces the fixed 240 s in three places:
  - the bound of each worker call (`read_worker`);
  - the cap on the web route's whole attempt;
  - the cap on the image route's whole attempt (`SECONDS`).
- Receipts, assets and the worker's temporary files go to `docling/` in the instance's data folder.
  At start the Door creates the folder with mode 700 and hands its path to the Docling route. Their
  format and names are as the trial writes them.
- Old receipts are pruned only after a new note is stored. When a Docling or earlier note of epoch
  E of a digest has been stored, that digest's receipts and per-epoch asset folders of earlier
  epochs are removed. The Office route's asset folder is per digest (`<digest>.assets`) and is
  replaced by the next Office conversion, as in the trial.
- A receipt from an attempt that does not end in a stored Docling note is never read. This covers a
  fallback and a source change after the receipt was written. On fallback the attempt's receipt is
  removed. In every other case, pruning removes it with its epoch.
- How the trial and the Harness find the data: listed digests and the default route are told apart
  by a separate test, "is this digest listed in the trial manifest". It is no longer the same thing
  as `select`'s answer.
- `docling_comparison.select(kind, digest)` answers a default-route HTML or PDF digest with mode
  `local-web` or `local-office` and the `docling/` folder. The answer does not depend on whether
  the runtime is available or the Docling variables are set, so a stored Docling base stays
  readable. `harness_structured.load_receipt` then finds a default-route receipt with no change to
  `harness_*.py`.
- On fallback, the not-run ledger drops the Docling attempt's entries. The stored `jobs_not_run`
  describes only the note that was stored.
- The `aria-hidden` prose hold and the removal of the trial guards apply to the default route only.
  Trial-listed digests keep today's behaviour.

### Fallback

A default-route Docling attempt ends in exactly one of these classes. The order below decides a
case that could match two classes.

**1. Base published.** Docling's base note is stored, and there is no fallback. This includes a
failed handoff that leaves a verified base. Two examples are an image with no HybridChunker
proposal (`comparison_chunks_missing`) and chunks refused for HTML or PDF. The existing
`DOCLING_COMPARISON_HANDOFF outcome=failed` line records that.

**2. No fallback, and the unit ends as below.**
- Any `SourceError` other than `source_limit`, that is `source_changed`, `source_missing` or
  `source_unreadable`. The unit ends with that reason as today, and no note is written. The earlier
  reader checks the same identity and would end the same way.
- A superseded unit: `comparison_image_obsolete_unit`, or any refusal from `confirm_attempt`. The
  unit ends as today, and the Door discards its result.
- The service is stopping: `cancelled` is set when the attempt ends. The unit ends as today, and
  the result is discarded. The earlier reader is not started, so it reads no picture.
- A configuration defect on the default route, that is a `ComparisonError` of stage `configure`
  other than `comparison_runtime_unavailable`. Examples are `comparison_unit_missing`,
  `comparison_image_attempt_invalid` and `comparison_directory_invalid`. The unit ends
  `failed / unexpected`, which the host already knows, after
  `UNIT_FAILED stage=configure docling_reason=<code>` at importance 10. A build defect stays
  visible this way and is not hidden by a fallback.

**3. Fallback.** Every other end of the attempt falls back. The earlier reader runs once in the same
unit, and the fallback's `reason` follows the first matching rule:
- `docling_unavailable`: one of the runtime-unavailable codes listed below.
- `docling_timeout`: `comparison_worker_timeout`, or the whole-attempt cap of the web or image
  route.
- `docling_held`: an intentional refusal by the route's own admission, ownership or limit checks.
  These are a `ComparisonError` of stage `scope`, `unsupported` or `normalize`, an Office `Held`
  (`comparison_office_*`), a `CsvError` from the candidate's limits, the new `aria-hidden` prose
  hold, and `SourceError("source_limit")` (Docling's own size bound, not a change of the file).
- `docling_failed`: everything else that ends the attempt without a published base. This covers a
  `ComparisonError` of stage `worker` (any code not listed above), `render` or `handoff`, a version
  mismatch (for example `comparison_web_version_mismatch`), an invalid or oversized reply, an
  `OSError`, `ValueError` or `RecursionError`, and any other `Exception` subclass the route raises,
  such as `KeyError`, `TypeError`, `AttributeError` or `IndexError`. No such exception leaves the
  Docling attempt and ends the unit `failed / unexpected`.

The earlier reader's outcome is final. Its stage reasons are the ones the host already knows. A
picture already read in a failed Docling attempt is not reused, and its cost shows in the log.

**Runtime unavailable.** The following `docling_reason` codes mean the runtime is unavailable, as
`read_worker` turns them into names:
- `comparison_runtime_unavailable`
- `comparison_network_sandbox_unavailable`
- `docling_worker_modulenotfounderror`
- `docling_worker_packagenotfounderror`
- `docling_model_weights_unavailable`
- `docling_tokenizer_unavailable`
- `docling_model_cache_unconfigured`

After the first of these, the service treats Docling as unavailable until it restarts, and logs
`DOCLING_RUNTIME_CHECKED outcome=unavailable reason=runtime_unavailable`. Later items go to the
earlier readers with `docling_unavailable`, so they do not each pay for a failed start.
`read_worker` also raises `comparison_runtime_unavailable` for any `OSError` in the worker call,
such as a full disk or a permission fault in `docling/`. Disabling Docling until restart in that
case too is accepted as a choice.

### What the log says

Every per-unit line carries the unit's item digest, epoch, unit and operation, as the worker trace
does now. The start lines carry only the service operation.

| Block | Importance | Keys |
| --- | --- | --- |
| `DOCLING_RUNTIME_CHECKED` (start, and when it becomes unavailable) | 9 | `outcome=available\|unavailable`, `reason=-\|not_configured\|interpreter_missing\|interpreter_broken\|tokenizer_missing\|sandbox_missing\|runtime_unavailable` |
| `DOCLING_SETTING_RETIRED` (start) | 9 | `variable=MEMORY_OS_DOCLING_ALLOWED_SHA256` |
| `DOCLING_SETTING_INVALID` (start) | 9 | `variable=<name>`; the safe value is used |
| `CONVERT_ROUTE_SELECTED` (each conversion unit) | 9 | `route=docling\|earlier`, `reason=qualified\|trial_listed\|kind_not_switched\|docling_unavailable\|source_restricted\|earlier_describe_route`, `mode=office\|web\|delimited\|image` on the Docling route |
| `DOCLING_FALLBACK` | 8 | `stage`, `reason=docling_held\|docling_failed\|docling_timeout\|docling_unavailable`, `docling_reason=<Docling's own code>`, `duration_ms` |
| `CONVERT_ROUTE_FINISHED` | 9, or 10 when failed | `route=docling\|earlier`, `fallback=none\|held\|failed\|timeout\|unavailable`, `outcome`, `reason`, `duration_ms` |

The existing lines are kept between `CONVERT_ROUTE_SELECTED` and `CONVERT_ROUTE_FINISHED`: the
`DOCLING_COMPARISON_*` lines of the route, the earlier reader's own lines, `READER_RETURNED`,
`MODEL_JOB_NOT_RUN` and `UNIT_FAILED`. `docling_reason` is a new key with the form
`[a-z0-9_.-]{1,72}`, the same as `harness_reason`. It is added to `tests/fixtures/host_vocabulary.json`
and to the host's key forms. Every line the service writes on the default route, those kept lines
included, must pass the host's relay:
- no host-reserved key among its facts (`timestamp`, `importance`, `function`, `block`, `source`,
  `child_timestamp`);
- a block name of at most 32 capital letters and underscores;
- each value in its key's form, so a code value has at most 30 characters and no dash.

A Docling code that does not fit travels under `docling_reason`. The live run found lines of the
Docling office and image routes that broke these rules (Amendment 1, H). The
stored state names the route independently: `step_finished.route` in the event feed and SQLite,
and the `converter` field of the note header.

On a trial-listed digest, `CONVERT_ROUTE_FINISHED reason=` can carry a trial reason longer than 30
characters, such as `comparison_office_visual_relay_required`. The host then drops that line. AC-4
judges the default route only.

### Settings

- `MEMORY_OS_DOCLING_PYTHON` (absolute path of the pinned Docling interpreter) and
  `MEMORY_OS_DOCLING_TOKENIZER` (absolute path of the pinned tokenizer file) turn the default route
  on. If either is unset, the runtime is `not_configured` and every kind takes the earlier readers.
  Unsetting them is the "force earlier readers" switch, and it needs no other setting. At start the
  service checks that both files exist, that the interpreter can be run, and that
  `/usr/bin/sandbox-exec` is present, then runs one bounded import probe of the interpreter (see the
  amendment of 2026-12-10). It starts no conversion process. The host already passes every
  `MEMORY_OS_*` variable to the service.
- `MEMORY_OS_DOCLING_ALLOWED_SHA256` and the SPEC-052 route (`docling_dev`, reader `docling`) are
  retired for new conversions. If the variable is set, the service logs `DOCLING_SETTING_RETIRED`
  once and does not read it. A stored SPEC-052 note keeps its bytes. Its earlier-Enrich
  re-derivation runs with `MEMORY_OS_DOCLING_PYTHON` and no list. If that no longer reproduces the
  base, the description fails visibly with `section_map_invalid` and the base stays. `again`
  converts the item on the current route.
- `MEMORY_OS_T325_DIRECTORY`, `MEMORY_OS_T325_PYTHON`, `MEMORY_OS_T325_TOKENIZER` and the manifest
  stay as a per-digest override for measurement. A listed digest behaves as today; an unlisted
  digest follows the default rule. The comparison scenarios and their tests keep working, and the
  timed-media and text trials stay reachable only this way.
- `models.toml` gets no Docling section. Docling is a local converter: it needs no key and sends
  nothing. Its picture reads are the `read_pages` job that the file already governs. `config check`
  and `model_config.py` do not change.

### Enrich

Enrich's text route stays as it is in this change. `report=None` and the heading and window
fragments of SPEC-081 amendment 5 remain. The reasons are given under "Which formats switch":
text is not converted by Docling here, and the gate's evidence is on exactly this input. Giving the
Harness Docling's Markdown blocks (product decision 357) is an amendment of SPEC-081, owned by the
Harness work, together with switching text. The Harness keeps describing HTML and PDF from their
Docling receipts. Because these two kinds now come through Docling by default, the Harness's
structured route covers every HTML and PDF on the default route, not only listed digests. A
fallback base of these kinds is described as today: `failed / section_map_invalid`. The Harness
does not describe DOCX, PPTX, XLSX, CSV, EPUB or images (`unsupported_pilot_kind`). That is the
same for a Docling base and for an earlier base.

### Held items

| Item | Treatment | Blocks the switch? |
| --- | --- | --- |
| Word table (`comparison_office_word_table_ownership`) | That file goes to the earlier DOCX reader, so a note is always published | No, DOCX switches |
| Picture source ranges in public citations | Positions stay in the receipts and item map, and the note carries the slot label. Public citations of Office and image pictures keep note offsets only, as in the qualification. Joining the item map in Search belongs to specification [82](SPEC-082-index-dec-346-semantic-fragments-in-search.md). | No |
| One instance for every route | Solved here: no role refusals and no relay or `only` pin on the default route. AC-1 shows speech, Docling with Flash, and the Harness on one instance. AC-11 shows that a page role that is not on loopback no longer holds or refuses the route. | Was blocking; this spec is the fix |
| Harness instability on a short PDF (`survey-control.pdf` failed once in two runs) | A Harness behaviour, not a conversion fault. It belongs to the Harness work. | No |
| Standalone `aria-hidden` prose in HTML | Held. The file goes to the earlier HTML reader until there is a visibility decision. Docling's accepted exclusion of a hidden figure stays. | No |
| CSV outside the compact envelope | Goes to the earlier CSV reader | No |
| EPUB live picture reading | AC-1 reads one EPUB picture through Flash | No |
| Image with no HybridChunker proposal | The base is published, and the handoff is held as qualified | No |
| Warm runs not measured | A new worker per file, as measured cold. A long-lived worker is a later specification with its own lifecycle evidence. | No |

### Install, startup, time and memory

- **Install.** The Docling runtime is a separate Python environment outside the module's `uv.lock`;
  the module never imports Docling. It holds the pinned packages listed above, RapidOCR with the ONNX
  models in its package folder, and the HybridChunker tokenizer file. The layout and TableFormer
  weights are fetched beforehand into the local Hugging Face cache. It runs offline. It also needs macOS `/usr/bin/sandbox-exec`, which is
  deprecated but present. Without the sandbox the route is unavailable and the earlier readers run.
  The acceptance uses the runtime already installed for the trials. A pinned, hashed requirement
  file for a fresh install changes the dependency set, so it is a step the owner runs or allows.
  Until it exists, a machine without that runtime keeps the earlier readers.
- **Startup.** No conversion process starts. Only the file checks above and one bounded import probe
  (`docling`, `docling_core` at top level, about 0.03 s measured, at most 10 s) run, so the service's
  30-second ready window still holds.
- **Time.** Each Docling conversion starts a new worker. Measured costs: about 7 s for the import
  alone (6.95 to 6.96 s), 8 to 19 s for a cold conversion of the qualified fixtures (8.1 to 18.5 s, picture reads included), and 8.1 s
  median for CSV and TSV. The earlier readers take milliseconds. The Door converts one unit at a
  time. A first sync of a folder of 300 switched files therefore takes about an hour longer than
  today. A fallback adds the Docling attempt's time to the earlier reader's.
- **Memory.** One Docling child runs at a time. In the text and CSV qualifications, the candidate's
  sampled combined RSS peaked at 0.5 to 1.0 GiB. No Office, web or image figure exists on its own.
  In wave B the whole stand tree peaked at 1.2 to 2.4 GiB.
- **Disk.** The receipts and assets of the current epoch of each Docling item stay in `docling/`,
  plus one Office asset folder per digest.

### Existing notes

Nothing stored is converted again. A note made before this change keeps its bytes, converter,
provenance and description. The host's restart only submits versions the service lacks. A new
version of a file, or `POST /v1/notes/{sha256}/again`, converts on the current route. This spec
defines no bulk conversion.

A finished conversion keeps the number of its reading method (`convert_method`, `methods.READING`, one
per kind). A person raises it when old results should be made again; NULL is older, unknown. A whole
start that ends without a note, or without a description where the earlier note had one, gives the
earlier note back with everything beside it, under a describe-only epoch marked `given_back`, if the
source still has the same bytes; `reread_failed` keeps the reason and `reread_step` the step.

### A hyphen at the end of a line

Docling joins the lines of a paragraph and drops the hyphen at the end of a line, as in a divided word.
Where a digit stands right before that hyphen or begins the next line, or Roman numerals stand on both
sides of it, or a space stands before it, no word is divided and the sign stays: `12-` / `14` is `12-14`,
`A-` / `14` is `A-14`. Notes made before keep the joined number until their file is read again.

Limits: cells of tables, and a number broken between two blocks, columns or pages, are not covered.

## Acceptance criteria

The live pass runs on one Knowledge OS stand with the integrated pipeline, started from the
product's launch configuration, one stand at a time. The stand is configured as follows:
- a models file of the `synthetic` layer;
- `read_pages` on `deepseek/deepseek-v4.1-flash` through a loopback forwarding proxy, declared
  `cloud` with `forwards_to` OpenRouter, provider `order = ["wafer", "deepinfra"]` and
  `allow_fallbacks = false`; the proxy records each request's model, provider and payload digest;
- the Harness jobs of the product's first Harness profile, with `MEMORY_OS_DSH_PROFILE=synthetic`.
  The Harness needs a listed text egress rule that allows each digest it describes, so the stand's
  models file lists the digests of the PDF, HTML and text files of the corpus;
- local Whisper for speech;
- Pandoc for the earlier HTML and EPUB reader;
- `MEMORY_OS_DOCLING_PYTHON` and `MEMORY_OS_DOCLING_TOKENIZER` set;
- no `MEMORY_OS_T325_*` variable.

All inputs are invented. Before any run, their digests are frozen in the driver's manifest:

| File | Kind | Expected route | Source |
| --- | --- | --- | --- |
| `scan-control.pdf` (`ba9d4b56…`) | pdf | docling | product wave B |
| `survey-control.pdf` (`ebae3e2f…`) | pdf | docling | product wave B |
| `winter-survey.pdf` (`dfc4c288…`) | pdf | docling | product live file-to-MCP check |
| `html-resources.html` (`80ed6753…`) | html | docling | product live file-to-MCP check |
| `maple.html` (`91661d53…`) | html | docling | product Flash-to-Search replay |
| a new HTML with one standalone `aria-hidden` paragraph | html | earlier, fallback held | new |
| `dune2.docx` (`9bbf9dd9…`) | docx | docling | product wave B |
| `dune.docx` (`7cd08284…`, Word table) | docx | earlier, fallback held | product wave B |
| `ember.pptx` (`ef4ea008…`) | pptx | docling | product wave B |
| `flint.xlsx` (`49edbcb4…`) | xlsx | docling | product wave B |
| one CSV and one TSV within the envelope | csv | docling | Specification 84 corpus |
| one CSV held at the candidate limit | csv | earlier, fallback held | Specification 84 corpus |
| one EPUB with one chapter picture holding a printed code | epub | docling | Specification 85 corpus, or new |
| `gale.png` (`47b10f72…`) | image | docling | product wave B |
| one short WAV | media | earlier (`kind_not_switched`) | new, or the product's live file-to-MCP check |
| `heldout__n-invitation-en.md` and one TXT | text | earlier (`kind_not_switched`) | product decision 359 set, new |
| one file of an unregistered suffix | unknown | skipped | new |

**Spend.** The estimate comes from the receipts of wave B and of the live file-to-MCP check: Flash reads about 15 pictures at
about USD 0.0002 each, under USD 0.01 in all. Harness descriptions of five PDF and HTML files and
two text files come to about USD 0.06. Search is under USD 0.01. A second epoch, by `again` on `ember.pptx`,
`scan-control.pdf`, `html-resources.html` and the in-envelope CSV, adds about USD 0.02. The total is about **USD 0.10**. The driver's hard cap is USD 1.00, inside the
USD 3 task limit and the USD 10 day limit. The controls in AC-2, AC-3 and AC-11 make no paid model call.

### AC-1 · One instance converts every switched kind through Docling and keeps the other routes

- **Verified by:** place the corpus in the stand's watched folder. For every file, read the
  following independently:
  - `processing` and `read_note` over the app's MCP;
  - `GET /v1/notes/{sha256}` and `GET /v1/changes` of the service;
  - `door.sqlite3`, opened read-only;
  - the `docling/` receipts;
  - the proxy's request log.
- **Passes when:**
  - Every file marked `docling` has `converter: docling-comparison` in its note header and
    `route: docling-comparison` in `step_finished`, plus a receipt whose `markdown_sha256` equals
    the digest of the note body (for a note described by the Harness, see Amendment 1, driver).
    The receipt's status is `ready`, with one exception: `gale.png`
    may have `status: failed` with `reason: comparison_chunks_missing`, because its handoff is held
    while its base is published. That case shows `fallback=none`.
  - The MCP note bytes equal the HTTP note bytes.
  - The WAV has its timed note from local Whisper and no cloud request.
  - The text files have their earlier text notes. The Markdown file is described by the Harness as
    before.
  - The PDF and HTML files on Docling reach `HARNESS_CONVERSION_BOUND`. `survey-control.pdf` is
    reported but not judged on its description.
  - The quote stored in the manifest appears in the note of each picture-bearing file, at its slot:
    dune2 inline, ember slide 1, flint E3, gale picture 1, maple, the scan-control page, and the
    EPUB chapter picture.
  - No `comparison_*_policy_invalid`, `comparison_image_recipient_invalid` or
    `comparison_office_visual_relay_required` appears anywhere.
- **Trace:** `DOCLING_RUNTIME_CHECKED outcome=available` at start. For each file:
  `CONVERT_ROUTE_SELECTED`, then the route's lines, then `CONVERT_ROUTE_FINISHED` with
  `fallback=none`. The picture reads show as `PAGE_MODEL_STARTED`, `PAGE_MODEL_ACCEPTED` and
  `PAGE_MODEL_REFUSED`. Their started count equals the proxy's request count plus the retries the
  log records (Amendment 1, driver item 5).

### AC-2 · A held variant or a failed Docling attempt falls back per file and the note is the earlier reader's

- **Verified by:**
  - In the AC-1 pass, read `dune.docx`, the `aria-hidden` HTML and the held CSV.
  - Then run three controls on a fresh instance with no page or text role, on `ember.pptx` and
    `scan-control.pdf`. (a) `MEMORY_OS_DOCLING_TIMEOUT_SECONDS=1`. (b) `MEMORY_OS_DOCLING_PYTHON`
    names an existing Python without Docling. (c) Unit tests: one replaces the worker reply with
    an invalid one, and one makes the route raise a `KeyError` during reconciliation.
- **Passes when:**
  - Each fallback file has a published note whose `converter` is the earlier reader's (`mammoth …`,
    `pandoc_local_document`, `csv-rfc4180/1`, `pptx-ooxml/1`, `pdfium`). Its stage outcome and
    reason equal those of a run with Docling unset.
  - `dune.docx` keeps its table text and its picture reading.
  - The `aria-hidden` paragraph's text is in the HTML note.
  - No receipt remains for these units: a fallback removes its attempt's receipt.
  - In control (c), both cases fall back. Neither ends `failed / unexpected`.
  - In control (b), only the first file pays a worker start. The second shows
    `reason=docling_unavailable` with no Docling child.
- **Trace:** `DOCLING_FALLBACK` with the following values, then the earlier reader's
  `READER_RETURNED`, then `CONVERT_ROUTE_FINISHED route=earlier fallback=<held|timeout|unavailable|failed>`:
  - `dune.docx`: `reason=docling_held docling_reason=comparison_office_word_table_ownership`;
  - control (a): `docling_timeout`;
  - control (b): `reason=docling_unavailable docling_reason=docling_worker_modulenotfounderror`,
    then `DOCLING_RUNTIME_CHECKED outcome=unavailable reason=runtime_unavailable`;
  - control (c): `reason=docling_failed`.

### AC-3 · Kinds not switched and instances that keep the earlier readers say why

- **Verified by:** these controls run with no model call:
  - an instance with neither Docling variable set;
  - an instance with a text role on a closed loopback port and no `MEMORY_OS_DSH_PROFILE`, where
    only conversion is judged;
  - an instance in restricted mode. Restricted mode is refused together with a models file, so
    this instance runs with no models file;
  - an instance whose models file lists pages for `scan-control.pdf`. The stand's proxy refuses
    that page read, so no model call is made (Amendment 1, E).
  Each converts `ember.pptx` and `scan-control.pdf`.
- **Passes when:** every conversion takes the earlier reader, except as Amendment 1, E amends control
  (d). The notes are byte-identical to those
  that the build before this change makes on the same instance configuration. The service of the first instance
  reaches ready with no Docling child process.
- **Trace:** `CONVERT_ROUTE_SELECTED route=earlier` with these reasons:
  - `docling_unavailable` and `DOCLING_RUNTIME_CHECKED reason=not_configured`;
  - `earlier_describe_route`;
  - `source_restricted` (two cases).
  In AC-1 the WAV and the text files show `kind_not_switched`. The unknown file shows only its
  existing `CONVERSION_SKIPPED`.

### AC-4 · The log alone tells which route ran and why

- **Verified by:** a Verifier reconstructs, from the host's relayed log only, each AC-1 and AC-2
  file's route, fallback reason and outcome. It then compares the result with SQLite and the HTTP
  replies.
- **Passes when:**
  - All files match.
  - For every unit of an AC-1 or AC-2 file on the default route, each block the service's own log
    holds appears the same number of times in the host's log. That covers every block, not only the
    new ones, and includes the picture-read and page lines (Amendment 1, H).
  - Lines without a `unit` belong to a unit by their place. This covers the earlier readers'
    `read_picture`, `extract_text` and `read_host_image` lines, which carry only `operation_id`.
    - The Door converts one unit at a time. So such a line belongs to the unit whose
      `CONVERT_ROUTE_SELECTED` to `CONVERT_ROUTE_FINISHED` window holds it, and all lines with its
      `operation_id` belong to the same unit.
    - A line that falls in no convert window is compared as part of a per-block total for the
      pass.
  - The host's dropped-line count for those units is 0.
  - No line carries a path, document text or a key.
- **Trace:** the blocks of "What the log says".

### AC-5 · Settings: the retired allow-list, the trial override and invalid values

- **Verified by:** three parts.
  - (a) Restart the AC-1 stand with `MEMORY_OS_DOCLING_ALLOWED_SHA256` set to `dune2.docx`'s digest
    and `MEMORY_OS_DOCLING_TIMEOUT_SECONDS=abc`, then `again` `dune2.docx`.
  - (b) Start a separate instance with no speech role, no local Whisper, no text or direct role, a
    models file of the `synthetic` layer, and no page role. Give it the Docling variables, plus
    `MEMORY_OS_T325_DIRECTORY` (a manifest listing `flint.xlsx` as
    `{"kind": "xlsx", "mode": "local-office"}`), `MEMORY_OS_T325_PYTHON` and
    `MEMORY_OS_T325_TOKENIZER`. Convert `flint.xlsx` and `ember.pptx`.
  - (c) Restart the AC-1 stand with the same three T325 variables, then `again` `flint.xlsx`.
  Also run the module's existing comparison tests.
- **Passes when:**
  - (a) `dune2.docx` converts on the default route, not the SPEC-052 route (no
    `converter: docling`), and the timeout used is 240 s.
  - (b) `flint.xlsx` follows the trial and writes its receipt in the trial directory, not in
    `docling/`. `ember.pptx`, which is not listed, takes the default route and writes its receipt
    in `docling/`.
  - (c) `flint.xlsx` ends as today on an instance with local Whisper:
    `failed / comparison_office_policy_invalid`, with no trial receipt, no fallback and no default
    route. This is read through the service's HTTP and SQLite.
  - The comparison tests pass.
- **Trace:** (a) `DOCLING_SETTING_RETIRED` and
  `DOCLING_SETTING_INVALID variable=MEMORY_OS_DOCLING_TIMEOUT_SECONDS`. (b) and (c)
  `CONVERT_ROUTE_SELECTED reason=trial_listed` for `flint.xlsx`. (b)
  `CONVERT_ROUTE_SELECTED route=docling reason=qualified` for `ember.pptx`.

### AC-6 · Picture reads go only to the configured recipient

- **Verified by:** the proxy log of AC-1. Then a second, short run with a models file whose rule
  for `read_pages` excludes `gale.png`'s digest.
- **Passes when:**
  - Every proxied request has model `deepseek/deepseek-v4.1-flash` and provider `wafer` or
    `deepinfra`.
  - The request count equals the picture reads that the receipts and earlier-reader provenance
    record, plus the retries the log shows.
  - With `gale.png` excluded, no request is made for it. It still takes route `docling` with
    reason `qualified`: only a rule that lists pages makes an item `source_restricted`. Its note is
    published, and `jobs_not_run` holds `read_pages / egress_not_allowed`.
- **Trace:** `MODEL_JOB_NOT_RUN job=read_pages reason=egress_not_allowed`.

### AC-7 · Stored notes are not converted again, and `again` uses the current route

- **Verified by:** convert `ember.pptx` and `html-resources.html` on the build before this change.
  Then restart the same instance on the new build and wait for the host's start scan. Then call
  `POST /v1/notes/{sha256}/again` on `ember.pptx`.
- **Passes when:** after the restart, both notes, their epochs and `step_finished` rows are
  unchanged and no conversion unit runs for them. After `again`, `ember.pptx` has a new epoch on
  the Docling route.
- **Trace:** no `CONVERT_ROUTE_SELECTED` for the two items before `again`. One with
  `route=docling` after it.

### AC-8 · A source changed during a Docling conversion does not fall back

- **Verified by:** these three checks:
  - a unit test that changes the source between the worker's reply and the source check;
  - a unit test in which `confirm_attempt` finds the unit superseded;
  - a live run on a stand with the AC-11 configuration, where the watched `ember.pptx` is replaced
    by other invented bytes while its Docling worker runs (about 12 s).
- **Passes when:**
  - The changed-source test ends `failed / source_changed`.
  - The superseded unit ends as today, with its result discarded.
  - In the live run, the old version's unit ends `source_changed` or superseded with no note, and
    the new version is converted in its own unit. (Replaced by Amendment 1, F.)
  - In none of them does the earlier reader run. In the two unit tests, no note is written for the
    changed bytes (Amendment 1, F).
- **Trace:** `UNIT_FAILED` with the source or identity reason, and no `DOCLING_FALLBACK`.

### AC-9 · Startup, time and memory stay within the measured bounds

The time bound below is replaced by Amendment 1, D.

- **Verified by:** the AC-1 pass. Record the service's start-to-ready time with and without the
  Docling variables, each switched file's conversion `ms` from `step_finished`, and the peak RSS of
  the stand's process tree, sampled every 100 ms.
- **Passes when:**
  - Start-to-ready differs by less than 2 s.
  - The median Docling conversion is at most 25 s, and none reaches the 240 s timeout.
  - The stand's peak RSS is at most 3 GiB.
  - After the second epoch of the four files named under "Spend", the `docling/` folder holds
    only current-epoch receipts and per-epoch assets for them.
  - The figures are reported per kind.
- **Trace:** `CONVERT_ROUTE_FINISHED duration_ms`.

### AC-10 · The module's suites, the host vocabulary and the spend

- **Verified by:** the following:
  - `uv run --locked pytest` in the module;
  - the host's vocabulary and `PipelineProcess` tests under that repository's rules;
  - the driver's spend ledger against the provider-reported costs.
- **Passes when:** the suites pass with no new failure against the baseline recorded before the
  build. The live spend is at most USD 1.00. A search for the forbidden strings over the evidence
  folder finds nothing.

### AC-11 · A page role that is not on loopback no longer holds or refuses the Docling route

- **Verified by:** a control with no paid call, on an instance configured as follows:
  - a models file of the `synthetic` layer;
  - local Whisper configured;
  - `read_pages` on the OpenRouter base URL, declared `cloud` (not on loopback), with a placeholder
    key value set only in the control's environment;
  - a `pages` egress rule that lists the digest of an unrelated invented file, so no picture of the
    corpus may leave;
  - the Docling variables set.
  Convert `ember.pptx`, `gale.png` and `scan-control.pdf`. Read the log, the HTTP replies and
  SQLite. Watch the outgoing connections of the service tree during the run.
- **Passes when:**
  - All three take route `docling` with reason `qualified` and publish a note.
  - Their picture and page slots are unread with `egress_not_allowed`, and `jobs_not_run` holds
    `read_pages / egress_not_allowed`.
  - No `comparison_office_visual_relay_required`, `comparison_image_recipient_invalid` or
    `comparison_*_policy_invalid` appears.
  - No request leaves for the page role's host.
- **Trace:** `CONVERT_ROUTE_SELECTED route=docling reason=qualified`,
  `MODEL_JOB_NOT_RUN job=read_pages reason=egress_not_allowed`, and
  `CONVERT_ROUTE_FINISHED route=docling fallback=none`.

## Scope of change

- **May change** (module paths):
  - `src/memory_os/door_steps.py`: `_convert` routing, the fallback classes and their dropped
    not-run entries, and `_docling_base`'s interpreter for stored SPEC-052 notes.
    `_describe_harness` and `describe` keep their logic.
  - `src/memory_os/door.py`: the deadline, `confirm_attempt` and `cancelled` passed to `convert`
    for switched kinds. Also the start-time runtime check and its events, creating `docling/` and
    handing its path to the Docling route at start, and pruning earlier epochs after a note is
    stored.
  - `src/memory_os/converters/docling_comparison.py`: the listed-digest test kept apart from
    `select`, `select` answering the default route, the receipts folder, removing a fallback
    attempt's receipt, the runtime-unavailable codes, and the timeout setting in `read_worker` and
    the web route's attempt cap.
  - `docling_office_trial.py`, `docling_image_trial.py`, `docling_web_trial.py` and
    `docling_delimited_trial.py` in `src/memory_os/converters/`: their trial-only guards scoped to
    listed digests, the `aria-hidden` prose hold for the default route only (in the web route), and
    the timeout setting for the image route's attempt cap (`SECONDS`).
  - `src/memory_os/converters/docling_dev.py`: retiring the allow-list for new conversions.
  - One new module for the routing decision, `src/memory_os/converters/docling_route.py`.
  - Tests, `tests/fixtures/host_vocabulary.json` (the new blocks and `docling_reason`), and a new
    scenario driver `scenarios/check_docling_default.py` with its scenario page.
  - `AGENTS.md`: the Docling paragraph and the variables. `docs/architecture/MAP.md`.
  - In the repository's server: `apps/server/src/PipelineProcess.ts` gets only the `docling_reason`
    key form, with its test, under that repository's rules.
- **Must not change:**
  - every `harness_*.py` file, including SPEC-081 amendment 6, which may land in parallel;
  - `model_config.py`, the models-file schema and `docs/models.example.toml`;
  - the earlier readers' own code: `pdf_text.py`, `docx*.py`, `pptx*.py`, `xlsx*.py`,
    `csv_table.py`, `local_document.py`, `image.py`, `text.py`, `routes.py`;
  - the text and media conversion routes, and both Enrich routes;
  - the note formats, the HTTP API shapes, the SQLite schema (no migration), and the stage reasons
    the host knows;
  - Search;
  - the trial's behaviour for listed digests.

  Several of these files carry other sessions' uncommitted changes. Code in a file another session
  has named waits until that session releases it. The SPEC number and the task number are reserved
  with the other session before use.
- **Keeps working:**
  - every conversion when Docling is not configured, byte for byte;
  - the comparison scenarios of specification 80 and specifications 83 to 88;
  - the Harness on text, and on HTML and PDF from receipts;
  - the host's start scan, `again` and recovery;
  - restricted mode.

## Open questions

- [answered] TXT and Markdown, decided by the owner. The question was whether they move to Docling
  later, together with the Harness amendment. The owner answered on 2026-12-07 (translation): "Yes,
  later." That is the owner's product decision of 2026-12-07. TXT and Markdown stay on the earlier
  reader in this change. They move to Docling in the same change that gives the Harness Docling's
  blocks for text, under a later SPEC-081 amendment, with a host hint for Markdown. The answer does
  not change this spec's design.
- [non-blocking, owner] An instance that describes with the earlier Enrich keeps the earlier readers
  (`earlier_describe_route`). Today that includes a deployed instance, which stays as it
  is until it moves to the Harness.
- [non-blocking, owner] A fresh install, such as the customer's machine, needs a pinned, hashed
  requirement file for the Docling runtime. That changes the dependency set. It also needs a reading
  of the licences of the bundled weights and OCR models before an outside install. The acceptance
  uses the runtime already installed.
- [non-blocking] The header's converter name stays `docling-comparison`. Renaming it touches the
  receipt readers and the host, and is left for later.
- [non-blocking] Docling's PDF holds (more than 128 pages, `ObjStm`, `UserUnit`, the raster budget)
  may send a large share of real PDFs to the fallback. A count on the owner's layer is possible
  only with the owner's word.
- [non-blocking] A fallback HTML or PDF base on a Harness instance still fails its description with
  `section_map_invalid`, as every unlisted HTML or PDF does today. Describing such a base belongs to
  the Harness work.
- 2026-12-07 · Read once by an independent Verifier (Opus). Corrected by its 5 blocking findings:
  1, the receipt status for a held handoff in AC-1; 2, the non-loopback control AC-11; 3, the
  trial override in AC-5; 4, the runtime-unavailable codes; 5, the closed fallback classes and
  `cancelled`. Also taken in: the non-blocking findings 6 to 9, 11 to 14 and 16, and the scope
  additions of 18. Finding 10 is recorded as a choice, and 15 by a sentence on where the cited
  specifications are. The status was set to `ready` on the coordinator's instruction after the
  corrections.

## Amendment 1 · 2026-12-07 · Live acceptance: the time measure, models-file rules per source, the live half of AC-8, the host's relay

The live acceptance of 2026-12-07 found three places where the specification, not the code, has to
decide: D, E and F below. The evidence comes from the acceptance's main pass and its controls:
- the service's own log and the host's relayed log;
- SQLite, the receipts and the proxy's request log.

Everything ran on invented data. The status stays `ready` on the coordinator's instruction. A
Verifier reads this section once. A first reading found three blocking points: the cause of the
host's dropped lines, the image route's worker time, and AC-3(d)'s note comparison. This text
answers them, in H, D and E.

This amendment also changes the text above in the following places:
- Short pointers at the routing rule (step 3), AC-1's receipt check, AC-3, AC-8 and AC-9.
- The relay rule in "What the log says", replacing the claim that all other keys fit their forms.
- AC-1's Trace: the picture-read lines replace `MODEL_OUTCOME`.
- AC-3's "Verified by": control (d)'s page read is refused by the stand.
- AC-4's "Passes when": every block of the default route reaches the host.
- AC-8's last "Passes when" bullet, now scoped to the unit tests.

### What the live run measured

- **Conversion time, split.** For each Docling conversion, the time splits into two parts. The
  worker time is `DOCLING_COMPARISON_EXTRACTED duration_ms`. The picture reads are the unit's
  `PAGE_MODEL_STARTED` to `PAGE_MODEL_ACCEPTED` or `PAGE_MODEL_REFUSED` intervals. For every Docling
  conversion, the two add up to the conversion's `CONVERT_ROUTE_FINISHED duration_ms` within 0.5 s,
  so the worker time does not include the picture reads.
- **Per-file figures.** On the latest epoch of each of the ten Docling files the acceptance judged:
  - The end-to-end median was 40.0 s; the old bound was 25 s.
  - The worker-time median was 11.8 s, with a range of 8.3 to 47.0 s.
  - On the first epoch alone, the worker-time median was 11.2 s, with a range of 8.3 to 15.0 s.
- **Picture reads.** They took most of the end-to-end time of the picture-bearing files:
  | File | Picture reads | End-to-end |
  |---|---|---|
  | winter-survey.pdf | 59.9 s for three reads, one refused (58.2 s for the two accepted) | 71.5 s |
  | dune2.docx | 37.8 s | 48.0 s |
  | maple.html | 28.2 s | 38.7 s |
  | ember.pptx, second epoch | 32.2 s | 45.6 s |
  - The earlier readers make the same Flash reads:
    - The held `dune.docx` took 20.9 s, of which 20.5 s was its picture read.
    - The proxy log shows that this request was byte-identical to the one the Docling route sent for
      `dune2.docx`, which took 37.7 s.
    - The same payload sent twice by the same route also varied: 25.2 s and 32.2 s for
      `ember.pptx`.
    - A held HTML page took 12.8 s, of which 12.5 s was its picture reads.
    - The read time therefore depends on the provider, not on the route.
  - In AC-11, where no picture may leave, `ember.pptx` converted in 11.5 s.
  - Only DOCX has been shown to send the same picture requests on both routes. For PDF, PPTX, XLSX,
    HTML and images, D asks for this to be checked.
- **Worker time varies with load.** The two largest worker times came from the second epoch: the
  CSV took 47.0 s, and `scan-control.pdf` took 24.0 s. In control (d), `ember.pptx`'s worker alone
  took 27.5 s, with no reads, while other control stands ran. Harness descriptions also overlapped
  conversions in the first epoch. The worker time is sensitive to load on the machine; the cause
  of these two figures was not established.
- **What passed.**
  - Start-to-ready differed by 0.04 to 0.15 s (pass).
  - Peak RSS was 2,912 MiB (pass, close to the 3 GiB bound).
  - No conversion reached 240 s.
- **What the host dropped.** The host relayed every `DOCLING_COMPARISON_EXTRACTED` and
  `CONVERT_ROUTE_FINISHED` line. It dropped 29 lines with a count, and one more line without a
  count:
  - 28 lines carried the fact `function=`, which is one of the host's reserved keys:
    - `PAGE_MODEL_STARTED`, 9;
    - `PAGE_MODEL_ACCEPTED`, 8 of 20;
    - `PAGE_MODEL_REFUSED`, 1;
    - `PAGE_READ`, 6;
    - `DOCUMENT_OPENED`, 4.
    All of them came from files on the Docling office route.
  - One `DOCLING_OFFICE_HELD` line carried `reason=comparison_office_word_table_ownership`. That is
    38 characters, over the 30-character form of a code value.
  - `DOCLING_COMPARISON_IMAGE_PREFLIGHT` was ignored without a count. Its name has 34 characters,
    over the host's 32-character limit for a block name.
  - A `route=docling-comparison` value is accepted by the host by name, and both such lines were
    relayed. The dash was not the cause; defect H is.

### D · AC-9 bounds the Docling worker; the picture reads are compared, the sync estimate is reported

- **Decision.** The 25 s median applies to the Docling worker time, not to the whole conversion.
  The picture reads go to the configured picture model. The earlier readers make the same reads
  for the same slots, and their time depends on the provider, not on the route. A bound on
  end-to-end time would judge the provider, not this change. What this change could worsen is the
  number and size of the picture requests. AC-9 now judges those against the earlier reader.
- **The image route's measure.** The image route logs `DOCLING_COMPARISON_EXTRACTED` with
  `duration_ms`, the sum of its workers' `worker_ms`, once per conversion (code item I). From then
  on, every Docling route has the same measure.
- **AC-9's new "Verified by".**
  - The AC-1 pass runs with no other stand, Docling worker or Harness run of another pass on the
    machine.
  - For each Docling conversion, record:
    - the worker time, from `DOCLING_COMPARISON_EXTRACTED duration_ms`;
    - the end-to-end time, from `CONVERT_ROUTE_FINISHED duration_ms`;
    - the picture-read time of its unit, from its `PAGE_MODEL_*` lines in either log, which are
      equal once H is fixed;
    - its picture reads: the count of the unit's `PAGE_MODEL_STARTED` lines, and from the proxy's
      log the distinct `payload_sha256` values with their `payload_bytes`.
  - Run the same corpus once on a fresh instance of this build with the Docling variables unset,
    and record the same per-file figures. A fresh instance is needed so that no picture reading is
    reused. It adds about USD 0.01.
  - Record start-to-ready and peak RSS as before.
- **AC-9's new "Passes when":**
  - Start-to-ready differs by less than 2 s.
  - Every Docling conversion of the pass logs `DOCLING_COMPARISON_EXTRACTED` with `duration_ms`.
  - The median worker time over the first epoch's Docling conversions is at most 25 s.
  - No conversion of the AC-1 pass ends with fallback `timeout`.
  - The Docling route reads no more pictures than the earlier reader, by the picture-read rule
    below.
  - The stand's peak RSS is at most 3 GiB.
  - The `docling/` check after the second epoch is unchanged.
- **The picture-read rule.** It compares each file's picture reads on the two builds.
  - **What counts as a read.** A read is one `PAGE_MODEL_STARTED` line of the file's unit. As a
    cross-check, it is one distinct `payload_sha256` among the file's requests in the proxy's log.
    A retry repeats a payload, so it is not a read, on either build.
  - **What counts as size.** The size of a read is its request's `payload_bytes`, taken once per
    distinct payload. That figure includes the prompt and the request's JSON, which differ slightly
    between the routes. So sizes are compared with a margin of 10 %. The acceptance's one
    comparable pair, `scan-control.pdf`, differs by 688 bytes (1 %): 67,769 against 67,081 bytes
    for the same single read.
  - **DOCX, PPTX, XLSX and HTML: judged per file.** The two routes read the same picture slots.
    - The Docling route makes no more reads than the earlier reader.
    - Its total size is at most 110 % of the earlier reader's.
  - **PDF and images: judged as a total over the files of the kind.** The two routes cut these
    files differently by design:
    - The earlier PDF reader reads per page, and the Docling route reads per picture.
    - The earlier image reader reads the whole picture, in scan and then describe mode. The Docling
      image route's reads have not been measured live, because of defect B.
    - For each of these kinds, the Docling total of reads may exceed the earlier total only by
      reads that the report explains one by one. An explained read is a picture on a page or in a
      picture the earlier reader also read, read separately. A read of a page or picture the earlier
      reader did not read fails.
    - The total size is at most 110 % of the earlier total, plus the explained reads' own size.
- **Reported per kind, not judged.**
  - The worker, end-to-end and picture-read medians, and the earlier readers' medians.
  - An estimate of the time this change adds to a first sync of 300 switched files: 300 times the
    first-epoch median worker time. One unit converts at a time.
  - The bound of 25 s was set from wave B figures that included picture reads. Applied to the
    worker alone, it leaves about twice the measured median. It is kept as written. A tighter bound
    is a later choice and needs figures from a quiet machine.
- **Trace.** `DOCLING_COMPARISON_EXTRACTED duration_ms` and `CONVERT_ROUTE_FINISHED duration_ms`.
- **The switch.**
  - No format is blocked. Every measured kind's worker time was within the bound: 8.3 to 15.0 s on
    the first epoch, including CSV at 11.6 s and TSV at 15.0 s.
  - The image route was not measured: defect B sends every image to the fallback, and the route
    lacked the line of code item I. It is judged in the same pass after both fixes.
- **Sync time.** The measured worker median puts the added time for a 300-file first sync at about
  56 minutes (300 × 11.2 s). That confirms the hour already stated under "Time" above. The largest
  relative cost falls on CSV and TSV, where the earlier reader takes milliseconds. This is recorded
  as an owner question below, not as a blocker.

### E · A models-file rule that lists pages restricts only the sources it lists

- **Decision.** The routing is decided per source, as the code does. Routing rule step 3 already
  says "a models-file rule that lists pages for this source". AC-6 already says that only a rule
  listing pages makes an item `source_restricted`. AC-3(d) as first written was the outlier. The
  pointer added at step 3 makes the scope explicit:
  - Such a rule sends the sources it lists to the earlier reader.
  - Every other file of the same instance follows the rest of the rule, and takes Docling when it
    qualifies.
  - Restricted mode is different: it limits the whole instance, so every source takes the earlier
    reader.
- **AC-3, control (d), new "Verified by" addition.**
  - The models file lists pages for `scan-control.pdf` only. That page may leave by the rule.
  - The stand's proxy refuses the call, so the control makes no paid model call, as AC-3 requires.
  - The file therefore ends `failed / visual_unread` with no note on both builds.
- **AC-3, control (d), new "Passes when".** Each file is compared with a run of the same
  configuration with the Docling variables unset:
  - `scan-control.pdf` takes the earlier reader with `source_restricted`. It ends with the same
    stage outcome, the same reason, the same `jobs_not_run`, and the same note bytes if a note
    exists.
  - `ember.pptx` takes Docling with `qualified`, `fallback=none`, and a published note with
    `converter: docling-comparison`.
- **Controls (a) to (c).** They are unchanged: both files take the earlier reader. Their comparison
  is read the same way: outcome, reason, `jobs_not_run`, and the note bytes where a note exists.
- **AC-3's new "Trace".**
  - Control (a): `docling_unavailable` with `DOCLING_RUNTIME_CHECKED reason=not_configured`.
  - Control (b): `earlier_describe_route`.
  - Control (c): `source_restricted` for both files.
  - Control (d): `source_restricted` for `scan-control.pdf`, and
    `CONVERT_ROUTE_SELECTED route=docling reason=qualified` for `ember.pptx`.
  - The AC-1 lines on `kind_not_switched` and on the unknown file are unchanged.

### F · The live half of AC-8 checks two versions with their own notes; `source_changed` is a unit-test matter

- **Why the old text cannot pass.** The Door does not read the watched file. It reads the host's
  stored copy, which is addressed by content. When the watched file is replaced, the new bytes get
  a new digest and their own unit. The bytes under a running worker cannot change through the
  watched folder. So `source_changed` and a superseded unit cannot be produced live by replacing a
  file. Two unit tests cover them, and both are already among the passing tests:
  - a test that changes the source between the worker's reply and the source check;
  - a test in which `confirm_attempt` finds the unit superseded.
  AC-8's last "Passes when" bullet now scopes "no note is written for the changed bytes" to those
  tests.
- **AC-8's new live check.** It runs on a stand with the AC-11 configuration. While the Docling
  worker of the watched `ember.pptx` runs, replace the file with other invented bytes. The check
  passes when all of the following hold:
  - The replacement landed while the old worker ran. The replaced file's modification time falls
    between the old unit's `DOCLING_OFFICE_WORKER_START` and its `DOCLING_COMPARISON_EXTRACTED`.
    A run where it does not is repeated, not judged.
  - Each of the two digests ends `done` on route `docling` with `fallback=none`, in its own unit.
  - Each digest's note is made from that digest's own bytes:
    - the receipt's `markdown_sha256` matches the conversion base, by the rule under "Driver"
      below;
    - `GET /v1/notes/{sha256}` for each digest returns a different note;
    - the second digest's note holds a marker string that only its bytes contain.
  - Neither digest has a `DOCLING_FALLBACK` line or an earlier reader's `READER_RETURNED` line.
  - Which version the app shows as current is the host's existing rule. It is not judged here.
- **AC-8's new "Trace".**
  - In the live check: two `CONVERT_ROUTE_FINISHED route=docling fallback=none` lines, one per
    digest, and no `DOCLING_FALLBACK`.
  - In the unit tests: `UNIT_FAILED` with the source or identity reason, and no
    `DOCLING_FALLBACK`, as before.

### Driver: the scenario driver changes

The driver `scenarios/check_docling_default.py` must change in five ways. It is already in this
specification's scope, and the Implementer makes the changes.

1. **Read the host's log as it is.** The host's log has one JSON object per line, with `block`,
   `function`, `importance` and the line's keys. The driver reads that form directly. It reads the
   `[IMP:n][function][BLOCK]` text form only for the service's own stderr log. AC-4 compares the two
   logs per unit and per block. It places lines without a `unit` by AC-4's rule: the convert window
   and `operation_id`.
2. **Check the receipt against the conversion base.** AC-1's receipt check compares
   `markdown_sha256` with the body the Docling route produced:
   - For a note the Harness did not describe, that is the note body, as now.
   - For a note the Harness described (the PDF and HTML files), it is the `source` that
     `memory_os.harness_note_reader.read_note` returns for the note's bytes. The driver only
     imports that reader; no `harness_*.py` file changes.
   AC-1's "Passes when" is read with this rule.
3. **The AC-9 measures of D.**
   - The worker time, the end-to-end time and the picture-read time, per file and per kind.
   - The per-file reads and their sizes on both builds, judged by D's picture-read rule. This
     includes the per-kind totals for PDF and images, and the list of explained reads.
   - The first-epoch median worker time against 25 s, the earlier readers' medians, and the 300-file
     estimate.
4. **The expectations of E and F,** wherever the driver or its scenario page encodes the controls.
   These are the AC-3 comparison by outcome, reason, `jobs_not_run` and note bytes, the per-source
   routes of control (d), and AC-8's two-digest check with its timing condition.
5. **AC-1's Trace without `MODEL_OUTCOME`.** No route writes `MODEL_OUTCOME`, and the service log
   carries no upstream request ID. Picture reads log `PAGE_MODEL_STARTED`, `PAGE_MODEL_ACCEPTED` and
   `PAGE_MODEL_REFUSED`. Per file, the number of their started reads must equal the proxy's request
   count plus the retries the log records.

### Code items found by the live run and its reading

A, B, C and H are defects against the text as written. I is a new line that D requires. The
Implementer fixes them, and the next acceptance pass checks them under the criteria named.

- **A.** `html-resources.html` and a page with a hidden figure and its figcaption were held with
  `comparison_web_aria_hidden_prose`. Under "Held items", Docling's accepted exclusion of a hidden
  figure stays, and only standalone `aria-hidden` prose is held. Text inside a hidden `figure`,
  its `figcaption` included, does not count as prose. Pages with real hidden prose were held
  correctly. Judged by AC-1 and AC-2.
- **B.** Every image falls back with `docling_failed / docling_worker_importerror`. The worker runs
  `docling_image_trial.py` as a standalone file, and a relative import added at the top of that file
  fails there. The worker file must import nothing from the package by a relative path. A unit
  test must load it the way the worker does. Judged by AC-1, AC-9 and AC-11.
- **C.** A PDF on the office route logged `PICTURE_READINGS_REFUSED`, but no
  `MODEL_JOB_NOT_RUN job=read_pages reason=egress_not_allowed` line and no `jobs_not_run` entry. The
  routing rule requires both. PPTX on the same route had both, in AC-11 and in control (d). The
  Implementer reports two fixes since the run: the PDF branch, and unread pictures on the image
  route. The next pass checks `scan-control.pdf` and `gale.png` under AC-11.
- **H. The host drops lines of the Docling route.** These are the 30 lines described under "What
  the live run measured". Two pass-throughs let the reserved key `function` into the Door's trace:
  - `docling_comparison.prepare_office` hands the Door's `trace` to `office.admit`. That passes it
    to `pdf_text.extract_text`, which writes `function="extract_text"` as a fact.
  - `read_office_slots` forwards every fact through `on_event`, including `function="read_picture"`
    from the picture reader.

  The earlier readers' adapters drop that key; the Docling office route does not. The fix is in the
  service, at the root:
  1. **Strip the reserved keys.** The Door's `_trace` is the one pass-through every step's trace
     goes through. It drops any fact whose key the host reserves: `timestamp`, `importance`,
     `function`, `block`, `source` and `child_timestamp`. This covers the current Docling adapters
     and any later one.
  2. **Rename the block.** `DOCLING_COMPARISON_IMAGE_PREFLIGHT` becomes `DOCLING_IMAGE_PREFLIGHT`,
     within 32 characters. Its keys are unchanged. Evidence from earlier waves uses the old name,
     so a comparison across waves maps one name to the other.
  3. **Move the long code.** `DOCLING_OFFICE_HELD` carries Docling's code under `docling_reason`, as
     `DOCLING_FALLBACK` does, not under `reason`. This also holds for any other line of the default
     route whose Docling code does not fit a 30-character code value without a dash.
  4. **Add a unit test.** It captures the Door's lines for one default-route conversion of each
     kind: a PDF and a PPTX with a picture read, a held Word file, an image, an HTML page and a CSV.
     It checks every line with `tests/trace_support.check_vocabulary`. It also checks that each
     line has no reserved key among its facts and a block name of at most 32 capital letters and
     underscores.

  Items 1 to 3 also change a trial-listed digest's log lines, because those lines are shared:
  - its office-route page and picture lines lose the `function` fact;
  - its `DOCLING_OFFICE_HELD` line carries the code under `docling_reason`;
  - its image preflight line has the new name.

  They change nothing else in a listed digest's run. Its routes, outcomes, reasons, receipts and
  notes stay as they are, as "Must not change" requires.

  Judged by AC-4 as amended: every block the service writes for a default-route unit reaches the
  host's log.
- **I. The image route logs its worker time.** After its worker loop,
  `docling_image_trial.prepare` logs `DOCLING_COMPARISON_EXTRACTED` once, at importance 8. It
  carries:
  - `items`, the number of frames its workers read;
  - `duration_ms`, the sum of the workers' `worker_ms`, the same figure its receipt holds.
  The keys already exist in the host's vocabulary. Judged by AC-9.
- **G.** Not part of this specification. One test of `tests/test_replay_provider.py` fails in the
  full suite, and the second full run deselected all 11 tests of that file. The other 10 must pass
  in AC-10. The failing test counts as a known failure only if a reading shows it fails the same
  way without this change.

### Open questions of this amendment

- **[non-blocking, owner] The added time of a first sync.**
  - The switch adds about 11 s of Docling worker time to each switched file: about an hour for a
    300-file first sync, most of it on files the earlier readers convert in milliseconds.
  - A worker kept warm across files would lower this. That is a later change, and it changes the
    worker's isolation, so it needs its own specification.
  - The owner may want it before the customer's first large sync.
- **[non-blocking] The office route's lines name no route.** The web route's page and picture lines
  carry `route=docling-comparison`; the office route's do not. When a Docling attempt reads a
  picture and then falls back within the same unit, its reads are told from the earlier reader's
  only by the missing `reader=` and `operation_id`. Adding the tag to the office route's lines is a
  small later change. AC-4 does not need it.
- **[non-blocking] Stripping is silent.**
  - Under H, `_trace` drops a reserved key without a trace. A later fact with such a name would
    vanish from both logs, and H's unit test sees only the lines after stripping.
  - Two later fixes are possible: a test that inspects the facts handed to `_trace` before the
    filter, or `_trace` raising under tests when a reserved key arrives.
  - Today only `function` arrives, and only from the office route.
- 2026-12-07 · Amendment 1 read once by an independent Verifier (Opus), its corrected lines then re-read. Corrected by 4 blocking findings: the cause of the host's dropped lines (H), the image route's worker-time line (I), AC-3(d)'s note comparison, and AC-9's picture-read rule; none remains open.
- 2026-12-10 · Amendment: the interpreter probe. Once at service start, after the file checks pass, the Door runs the configured interpreter (`-I`, a clean environment) with a 10-second limit to import `docling` and `docling_core`. The import is of the top-level packages only, so it proves the packages are present and runnable, not that a heavy dependency such as torch works; a later failure there still takes the per-file fallback. A non-zero exit, a timeout or a failure to start gives `DOCLING_RUNTIME_CHECKED outcome=unavailable reason=interpreter_broken`, and the route is unavailable until restart, so files take the same fallback as for any unavailable runtime. A passing probe changes nothing. The probe runs once, never per file, and logs only the outcome and the reason. This supersedes the earlier line "nothing is imported at start" for this one check.

## Amendment 2 · 2026-12-13 · Local OCR reads Cyrillic; a scanned page the page model read keeps one reading

The owner's decision of 2026-12-13, [DEC-086](../decisions/DEC-086-local-ocr-reads-cyrillic-and-a-scanned-page-keeps-one-reading.md),
on the measurements of [T-114](../../tasks/done/T-114-local-ocr-reads-cyrillic-scans.md). Two defects on a Cyrillic
scan: the pinned recognizer `PP-OCRv6_rec_small` reads no Cyrillic letter, and the orientation classifier turns some
ordinary Cyrillic lines by 180°. The OCR text then sits in the note body after the page model's reading, as a tail of
digits and punctuation. This amendment changes the paragraph "The layout and TableFormer weights come from the local
Hugging Face cache. The RapidOCR ONNX models come from the `rapidocr` package's own folder" by what follows, and adds
nothing else to the criteria above.

### A · The OCR models

- `pdf_options` of `docling_structured_child.py` takes the recognizer `cyrillic_PP-OCRv5_rec_mobile.onnx` from the
  `rapidocr` package's own folder, beside the detector `PP-OCRv6_det_small.onnx` and the classifier
  `ch_ppocr_mobile_v2.0_cls_mobile.onnx`, which stay. The names are the module constant `OCR_MODELS`, and
  `RapidOcrOptions` gets `use_cls=OCR_ORIENTATION_CLASSIFIER` (false); nothing else in the options changes.
- `lang` stays `["chinese"]`. With the three model paths given, it still makes Docling name a dictionary and a font
  file under the artifacts folder that do not exist (RapidOCR logs that they are not found); the recognizer then takes
  its alphabet from the dictionary embedded in the ONNX file (850 entries, Cyrillic and Latin included). That embedded
  dictionary is required: without it RapidOCR would try to download one, and the worker has no network.
- The worker's `pdf_artifact_sha256` keeps naming the three paths it uses, now with the Cyrillic recognizer under
  `rec_model_path`. A missing file fails as today (`docling_model_weights_unavailable`).
- The image route checks a digest of those pins (`LAYOUT_OCR` of `docling_image_trial.py`, and the same constant in
  `scenarios/check_docling_image_comparison.py`): the SHA-256 of the pins `pdf_options` writes, as compact JSON with
  sorted keys. Both take the new value `8e8d05286a50f01178e9c5d76180a79ff138f9b9cb11887c1779c2ad9d415dad` (the same
  computation gives today's `fa4c7f02…` on the earlier code).
- The recognizer's identity: 8,074,092 bytes, SHA-256
  `90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711`, the file `rapidocr` 3.10.0 lists as
  `cyrillic_PP-OCRv5_rec_mobile` in its `default_models.yaml`. No package is added or changed.
- The install guide (`docs/install.md` of the repository, "The Docling runtime", step 3) fetches it with the pinned
  package's own downloader, which checks the digest `default_models.yaml` gives: `download_task(root_dir / 'models',
  FileInfo(EngineType.ONNXRUNTIME, OCRVersion.PPOCRV5, TaskType.REC, LangRec.CYRILLIC, ModelType.MOBILE))` from
  `rapidocr.utils.download_models`. (`RapidOCR()` alone fetches nothing: its models load lazily, and the default ones
  come inside the wheel.) The table lists the new digest; the row of `PP-OCRv6_rec_small.onnx` goes, since the route no
  longer reads it, though the file stays in the package. The guide's "Update" list says that an install updating to
  this version fetches the file before the restart: until it is there, every PDF and picture ends
  `docling_model_weights_unavailable`.

### B · One reading of a scanned page

- On the PDF office route, on the host after the windows are joined and reconciled, after the page model's reads and
  before the final render (`keep_one_reading` of `docling_office_trial.py`, called from `prepare_office`), the route
  finds every page that has a full-page scan item (`full-page-scan:<page>`, made only for a page without native text)
  whose picture slot ended `read`. Every non-picture item of that page (paragraphs, list items, headings, tables and
  captions, all made by OCR) is left out of the body and of the receipt's `items`. Picture items stay, the scan and any
  figure Docling's layout found inside it, with their assets, slots and readings, so `asset_count` does not change.
- Chunks: Docling's chunks never name a scan item, so dropping ids alone would leave a one-page scan with no proposal
  and the receipt `failed / comparison_chunks_missing`. Instead, in each projected proposal every left-out id is
  replaced by its page's scan id, kept once per proposal; proposals stay in number and order. `docling_proposals`
  keeps the worker's raw chunks, `projected_proposals` holds the replaced ones. A read one-page scan thus gets one chunk
  over the scan and its reading, and the receipt stays `ready`.
- What else stays: the receipt's `metrics.ocr_regions` and `ocr_pages` (the worker's measurements, not the body),
  `office.slots` and `office.requests`. `DOCLING_COMPARISON_EXTRACTED items=` counts the items after the drop.
- A scan whose read ended otherwise (refused, not issued, no page model) keeps its OCR items, as today.
- Mixed pages, figures inside a page and the image route are unchanged; on the image route a picture the page model
  read keeps both readings (DEC-086, consequences).
- The Harness's masking of duplicate readings (`_duplicate_readings`) stays; on such a page it now finds nothing to
  mask.
- The log line, once per PDF that has at least one full-page scan, at importance 8:
  `DOCLING_SCAN_OCR_DROPPED pages=<scanned pages read> items=<items left out> unread=<scanned pages whose OCR stays>`.
  The three keys already exist in the host's vocabulary.

### Criteria of this amendment

- **A2-1 · The models.** A unit test reads the worker's options without Docling: the recognizer path ends in
  `cyrillic_PP-OCRv5_rec_mobile.onnx` and `use_cls` is false. The suite passes as in AC-10.
- **A2-2 · A Russian scan without a page model.** On a running service with the Docling route and no page job, an
  invented one-page Russian scan (persona Dauren Alzhanov, at least 70 words) converts `route=docling fallback=none`;
  the note body holds at least 90 % of the scan's distinct words, and no OCR paragraph of it lacks a letter.
- **A2-3 · The same scan with a page model.** With a page job on the synthetic layer, the receipt's items are
  `[full-page-scan:1]`, its status is `ready` and its chunks are not null; the body is the scan's picture link and the
  page model's reading only; the log has `DOCLING_SCAN_OCR_DROPPED pages=1 items=<n> unread=0` with n > 0 and
  `CONVERT_ROUTE_FINISHED route=docling fallback=none`. Without the Harness profile, describe ends
  `skipped / model_not_configured` as for any note.
- **A2-4 · Unit tests of B.** A read scan drops its page's non-picture items and maps their ids to the scan; a scan not
  read keeps them; a PDF without a full-page scan and the other kinds are untouched. With the real worker and a stubbed
  page job, a read one-page scan gives the receipt of A2-3.
- **A2-5 · English is not worse.** An invented English scan converted with no page job, before and after the change
  (the earlier code from the commit before it): the share of its distinct words found in the body does not fall.
- **A2-6 · The install.** Following the guide's step 3 in the existing runtime fetches the file, and its digest equals
  the table.

### Readings of this amendment

- 2026-12-13 · Read once by an independent Verifier (Opus): 2 blocking findings (empty chunk proposals after the drop;
  which items leave, given figures inside a scan) and 7 non-blocking (the `lang` statement, unstated effects, the
  `LAYOUT_OCR` value, the install command, the observables of A2-3, the page job of A2-5). The text above answers all of
  them; none remains open.

## Amendment 3 · 2026-12-15 · The image route's guard and its time cap are read with SPEC-118

[SPEC-118](SPEC-118-a-picture-over-the-raster-limit-is-read-at-a-lower-ocr-scale.md) changes two things this specification describes for the image route; this amendment only names
them, and SPEC-118 is the text of record.
- The raster guard charges a picture's frame at scales 1, 2 and its OCR scale (the largest up to 3 that fits and keeps
  every box inside the frame), and each frame on its own instead of the file's sum: a phone photo, a screenshot or an
  ordinary scan is read, not held `comparison_image_raster_limit` or `comparison_image_aggregate_limit`.
- `docling_timeout`'s "whole-attempt cap of the web or image route": for the image route the cap now ends the reading
  20 s before it, and a file of which at least one frame was read is published with the frames not read named (the
  `jobs_not_run` reasons `frame_limit`, `frame_bytes_limit`, `frame_time_limit`). A file of which nothing was read
  still ends `comparison_image_timeout` or `comparison_worker_timeout` without the profile, and falls back as here;
  under the profile it gets a note that says no text could be read from picture 1 for the time limit.
- Under the profile, a picture the inspection refuses as a whole, one of which the normalizer refused every unit, or
  one over the source limit, keeps its own reason instead of `docling_failed` or `docling_held` (SPEC-118 part 7).

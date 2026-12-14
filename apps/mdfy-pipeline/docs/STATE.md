---
updated: 2026-12-14
audited: 2026-11-24
---

# State: mdfy-pipeline

## What works

**Enrich is the Harness passes route alone** ([SPEC-099](specs/SPEC-099-harness-enrich-with-review-passes-is-the-only-enrich.md), [SPEC-095](specs/SPEC-095-harness-enrich-is-a-free-draft-then-review-passes.md), [SPEC-081](specs/SPEC-081-enrich-with-the-harness-and-check-the-note-against-the-source.md)). Every kind is described by an agent in a sealed container: a free draft of the whole file, then review passes; the host checks structure and that each quote occurs in the source, and drops what fails. It runs only under `MEMORY_OS_DSH_PROFILE` (`synthetic` or `owner`, equal to the models file's layer), with the two jobs `harness_generate` and `harness_review` pinned to one model and provider route, and the ceiling `MEMORY_OS_DSH_PILOT_CAP_USD` (a UTC day's under `owner`, the process's under `synthetic`; without it a description ends `harness_budget_config` or `pilot_cap_unset`); the pinned `linux/arm64` image is checked on a local Docker before the first description. Without the profile a note is converted and its description ends `skipped / model_not_configured` with nothing sent. The earlier text route (the text role, discovery windows, the document-type request, the direct summary) is removed: its jobs and variables are ignored and logged `job_retired`, and its notes stay readable.

**Note formats** (this paragraph is kept by the formats session). A Harness note carries `enrich_format_version: 1`; `MEMORY_OS_HARNESS_NOTE_FORMAT=2` writes format 2, a lean header with quote ranges and no Contents ([SPEC-097](specs/SPEC-097-the-harness-note-format-v2-a-lean-header-with-quote-ranges-and-no-contents.md)). Search indexes Harness fragments ([T-104](../tasks/done/T-104-index-harness-fragments-in-search.md)). Notes of the removed route (compact 3, 4 and 6, speech guide 1, 2, 3 and 5, PDF facts 1 and 2; [T-089](../tasks/done/T-089-the-note-header-holds-everything-enrich-knows.md), [T-097](../tasks/done/T-097-a-long-text-note-carries-its-parts-in-the-header-and-a-contents-tree.md)) stay readable by the scenario readers, search and the web Note panel.

**Docling is the default conversion** of PDF, DOCX, PPTX, XLSX, CSV and TSV, HTML, EPUB and pictures when `MEMORY_OS_DOCLING_PYTHON` and `MEMORY_OS_DOCLING_TOKENIZER` name a runtime ([SPEC-090](specs/SPEC-090-docling-is-the-default-route-for-qualified-formats.md), qualified per kind by [T-105](../tasks/done/T-105-qualify-docling-for-plain-text-and-markdown.md) to [T-110](../tasks/done/T-110-qualify-docling-for-timed-media.md); live check `scenarios/SPEC-090-docling-is-the-default-route.md`). It runs offline in a sandbox; what happens when it is unavailable, holds, fails or times out depends on the Harness profile: without `MEMORY_OS_DSH_PROFILE`, the earlier reader converts the file when the route is unset or unavailable, or when Docling holds the file, fails or times out (`DOCLING_FALLBACK`). With the profile, such a file fails instead: `UNIT_FAILED reason=docling_unavailable` when the route is unset or unavailable, `docling_held`, `docling_failed`, `docling_timeout` or `docling_unavailable` with `docling_reason` after an attempt. A page-limited item and the kinds Docling does not take (TXT, Markdown, media) keep the earlier readers either way. Only a Docling base is described. `MEMORY_OS_DOCLING_ALLOWED_SHA256` of the earlier trial is retired.

**The graph** (`apps/graph`, beside this module) extracts objects and links from enriched notes on the direct route or on the Harness ([SPEC-089](specs/SPEC-089-object-extraction-runs-on-the-harness-measured-against-flash.md), [SPEC-096](specs/SPEC-096-object-extraction-is-a-harness-draft-from-the-enrich-header-then-review-passes.md)), proposes new types to the owner's inbox, which the app shows as a page and as MCP tools ([SPEC-074](specs/SPEC-074-new-types-through-the-owners-inbox-and-extraction-in-stages.md), [SPEC-101](specs/SPEC-101-the-inbox-of-proposed-types-is-a-page-of-the-app-and-tools-of-its-mcp.md)), and the app's "Update graph" button runs it.

The work of the four paragraphs above is on `main` since the week-50 merge; its acceptance records are not in this module.

PDF: native text, and scanned and hybrid pages read by the page model in page order ([T-077](../tasks/done/T-077-enrich-pdf-scans.md), [T-078](../tasks/done/T-078-enrich-hybrid-pdfs.md)); picture readings get the document's language from code ([T-022](../tasks/done/T-022-tell-the-page-model-the-document-language.md)).

Text: watched TXT, Markdown, JSON and XML, older encodings by one rule ([T-008](../tasks/done/T-008-watched-text-and-markdown.md), SPEC-023, [T-112](../tasks/done/T-112-read-json-and-xml-as-text.md)).

Speech: a long recording converts, recognized segments past a window are clipped ([T-014](../tasks/done/T-014-recognize-speech-that-runs-past-a-window.md)); a stored recording can be described again without recognition ([T-013](../tasks/done/T-013-describe-a-stored-recording-again.md)); a transcript goes to a model only under a rule that names `transcripts`.

Host: the folder watch never waits for conversion and loses no version ([T-032](../tasks/done/T-032-the-hand-off-loses-no-file-and-never-blocks-the-folder.md)). Other server code reads the pipeline through `PipelineView` ([T-041](../tasks/done/T-041-give-other-server-code-a-pipeline-service.md), [T-040](../tasks/done/T-040-show-every-file-and-stage-of-the-pipeline-to-a-status-screen.md)). The web app shows a "Processing" column and a "Note" panel ([T-060](../tasks/done/T-060-show-processing-and-the-note-in-the-web-app.md)); agents read both over MCP ([T-079](../tasks/done/T-079-agents-read-processing-and-the-note-over-mcp.md)). No uv env file reaches the pipeline's children ([T-100](../tasks/done/T-100-no-uv-env-file-reaches-the-pipelines-children.md)).

Flash jobs on a declared provider: the models file may move every DeepSeek V4.1 Flash job (Harness Enrich, both graph routes, page reading, search's answer) to a provider it declares, such as a subscription on Anthropic Messages or Chat Completions, while embed and rerank stay where they are; spend settles on the provider's declared figure, a 403 or an exhausted allowance ends the item with its own reason, and switching back is a change of the file only. The graph's Harness pass stops when the agent repeats the same step, or a cycle of up to four steps, with the same results (SPEC-096 amendments (k) and (l)). Accepted live on the synthetic stand on Go and on OpenRouter ([T-113](../tasks/done/T-113-flash-jobs-run-on-the-provider-the-models-file-declares.md), [DEC-085](decisions/DEC-085-flash-jobs-follow-the-provider-the-models-file-declares-and-caps-settle-on-its-declared-cost.md)).

Models and search: one `models.toml` per instance names each job's model, key reference and egress ([T-082](../tasks/done/T-082-one-models-file-per-instance.md)). Agents and people search the notes by words and meaning over MCP, the console and the web app ([T-081](../tasks/done/T-081-search-notes-by-words-and-meaning-over-mcp.md), [T-084](../tasks/done/T-084-a-person-searches-the-notes-from-the-console-and-the-web-app.md), [T-086](../tasks/done/T-086-a-smaller-limit-gives-the-top-of-the-larger-answer.md)); the `answer` job writes a short answer from the passages found, within its spend caps ([SPEC-091](specs/SPEC-091-search-gets-a-short-answer-written-from-the-found-passages.md)).

**Local OCR reads Cyrillic** ([T-114](../tasks/done/T-114-local-ocr-reads-cyrillic-scans.md), [DEC-086](decisions/DEC-086-local-ocr-reads-cyrillic-and-a-scanned-page-keeps-one-reading.md), SPEC-090 amendment 2). The Docling worker's OCR uses RapidOCR's `cyrillic_PP-OCRv5_rec_mobile` recognizer with the orientation classifier off, so a Russian or Kazakh scan gives readable text with no cloud model (measured on invented scans: 96 % of the words, English 100 %); the install fetches that file (`docs/install.md`, step 3). On a PDF full-page scan the page model read, the OCR items of that page leave the note and the page keeps one reading (`DOCLING_SCAN_OCR_DROPPED`). An upside-down scan gives no local text, and a photographed page on the image route keeps both readings.

**The answer uses the graph and checks meaning** ([T-118](../tasks/done/T-118-a-question-is-answered-from-the-notes-and-the-graph-together.md), [SPEC-105](specs/SPEC-105-a-question-is-answered-from-the-notes-and-the-graph-together.md), [DEC-092](decisions/DEC-092-search-reads-the-graph-store-by-a-declared-column-contract-and-a-statement-that-fails-the-meaning-check-is-removed.md)): the answer joins the graph's current facts to the passages that hold their quotes, and a second call checks decisions, commitments, dates, sums, assignees and who said what against the cited passages; a statement that fails is removed. `graph: false` writes from the passages alone. On the 40-question control set the graph does not raise quality (pass rate 0.525 without, 0.500 with). A described recording's passages are cut without markup (`CUT_VERSION` 13) and wait for the transcripts consent. Known limit: the graph records a run over a described recording as `text` (graph module).

## What is broken or missing

- A file of a Docling kind that an earlier reader converted (without the profile: no runtime, or a fallback) keeps its note without a description (`section_map_unavailable`); under the profile a Docling failure fails the unit (`docling_<what happened>`) and no earlier reader converts it.
- A page reading that loses lines or inserts junk tokens passes the checks; seen on invented pages (T-091).
- A page-model call logs no tokens or cost (T-092); the Harness calls log theirs.
- A provider's server error is not told from its refusal and retried ([T-031](../tasks/backlog/T-031-tell-a-refusal-from-a-server-error-and-retry-the-error.md)).
- A recording near 120 minutes converts inside the 20-minute limit only with the accelerator (Q-016), and the trace does not say which was used (T-028).
- The watched-text example driver fails on an allowed model retry (T-029).
- MCP cannot yet submit or restart a file (T-006); the change feed gets no MCP tool by decision (DEC-061).
- Legacy Office formats and RTF are deferred; visual content in video is pending.
- General Markdown rendering, a reprocess button and an all-file status page are open (eight limits recorded in T-060).
- Backlog tasks written for the removed text route (T-090, T-094, T-095, T-096) wait for the owner to close or rewrite them.

## In progress

- [T-009](../tasks/active/T-009-fragments-topics-and-synthesis.md): its one open criterion is the private transcript.
- [T-011](../tasks/active/T-011-watched-speech-to-timed-markdown.md): the scripted WhatsApp criterion and the review of seam audio context remain.
- [T-012](../tasks/active/T-012-improve-timed-note-reading.md): AC-2's long-reading clause and AC-7 are open; AC-1 waits for Q-010.
- [T-015](../tasks/active/T-015-one-contract-for-format-converters.md): the common converter registration under SPEC-013 remains.
- [T-016](../tasks/active/T-016-decide-how-enrichment-adapts-to-content.md): the study is done; the adaptation principles are not decided.
- [T-017](../tasks/active/T-017-convert-standalone-images-and-scans.md), [T-018](../tasks/active/T-018-convert-docx.md), [T-019](../tasks/active/T-019-convert-pptx.md), [T-025](../tasks/active/T-025-convert-spreadsheets.md): converters in main with their open criteria.
- [T-020](../tasks/active/T-020-measure-enrichment-across-kinds-of-content.md): the measurement ran; its acceptance is not asked for.
- [T-033](../tasks/active/T-033-connect-the-new-formats-to-the-watched-folder.md), [T-034](../tasks/active/T-034-read-text-in-an-older-encoding.md), [T-047](../tasks/active/T-047-hand-uploaded-files-to-the-pipeline.md), [T-061](../tasks/active/T-061-process-a-file-uploaded-in-the-web-app.md): published; their recorded criteria remain.
- [T-085](../tasks/active/T-085-search-takes-its-models-from-the-models-file.md): search takes its models from `models.toml`; the latency part of AC-3 is open.
- [T-102](../tasks/active/T-102-enrich-on-flash-the-next-round.md): frozen by product decision 351; no work is done on it.
- [T-116](../tasks/active/T-116-graph-objects-and-the-inbox-made-trustworthy.md): the graph keeps a Task only with its doer, asks about a spelling variant of a person, names no object by a hash, links a named file, and the inbox reads plainly (SPEC-103); built and accepted on invented data on its own branch, except the Harness task counts of
  AC-3 and AC-4 (model judgment), AC-11 live and AC-12 (waits for line 2's months graph).

## Next step

Run the drift audit the check asks for: compare the active and backlog tasks with the Harness-only Enrich and the Docling default route, and ask the owner which tasks of the removed text route (T-090, T-094, T-095, T-096, T-102) to close.

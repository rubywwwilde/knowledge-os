---
status: approved
approved_in: Q-048
---

# Roadmap: mdfy-pipeline

## Now

### R-03 · More source material yields useful text and metadata

Watched TXT and Markdown now reach verified, enriched notes in synthetic host runs and in a check on real files outside version control. The [text-route specification](../specs/SPEC-007-watched-text-and-markdown.md) covers source recognition, reversible navigation, grounded evidence and verification through the host. The [completed text task](../../tasks/done/T-008-watched-text-and-markdown.md) records the private verification and TXT encoding boundary. The [owner’s priority decision](OWNER.md#q-002--decision--closed--prioritize-the-watched-txt-and-markdown-route) records this change.

The [native text slice](../specs/SPEC-008-fragments-topics-and-synthesis.md) now produces thematic Contents and a cited synthesis through the watch while preserving physical fragments for chunking. Fictional acceptance passed. The private comparison found semantic gaps, so [T-009](../../tasks/active/T-009-fragments-topics-and-synthesis.md) remains active. The [owner’s direction](OWNER.md#q-004--decision--closed--prioritize-meaningful-navigation-and-synthesis-for-text) puts different kinds of conversation and the private transcript in acceptance.

The [compact native note](../specs/SPEC-009-compact-source-linked-markdown.md) now places a brief, thematic Contents and qualified outcomes before one recoverable copy of the source. The [live and offline scenarios](../../scenarios/T-010-compact-source-linked-markdown.md) exercise different conversation types, source links and recovery.

The PDF route already delivers [mixed-page reading](../../tasks/done/T-004-read-and-enrich-mixed-pdfs.md), a [whole-book section map](../../tasks/done/T-005-whole-book-section-map.md) and [attributed evidence](../../tasks/done/T-007-grounded-document-evidence.md).

The [verified compact native note](../../tasks/done/T-010-compact-source-linked-markdown.md) met both size limits and all six private probes. The [implemented speech slice](../specs/SPEC-010-watched-speech-to-timed-markdown.md) also runs from the watched folder. An interrupted fictional meeting resumed from its committed prefix. A private recording (kept outside the repository) produced a timed guide that answered the frozen questions only in part. The [acceptance record](../../scenarios/T-011-watched-speech-to-timed-markdown.md) distinguishes technical delivery from these reading results.

### R-04 · A reader can understand an enriched note and check it against the source

Start with the [speech guide task](../../tasks/active/T-012-improve-timed-note-reading.md). Use the already recognized text to improve the Brief, thematic Contents, and visible timestamp links. Test channel attribution separately when a recording identifies its microphone and remote audio. Close the remaining scripted voice and disputed seam checks in the [speech task](../../tasks/active/T-011-watched-speech-to-timed-markdown.md). Check short messages, technical documents, long books, and interviews as well as working meetings. Verify that scan text and important information from diagrams can be found in PDF notes, and that unread material is disclosed.

[Hybrid PDF enrichment](../../tasks/done/T-078-enrich-hybrid-pdfs.md) is on main at [`0bb92c7`](https://github.com/rubywwwilde/knowledge-os/commit/0bb92c76b5a93f497406c94688ad181ba8b74e98). In Chrome on the working instance, a new mixed PDF reached Ready after one upload. The scan-only opening condition appeared in both the summary and Contents.

[Long-recording Enrich](../../tasks/done/T-080-describe-a-two-hour-recording-within-the-enrich-budget.md) describes the invented 1:53:24 recording inside the 1,200 s limit through the app (703.7 s and 732.0 s, 21 requests each): on a long transcript, source review cites evidence by row ([SPEC-062](../specs/SPEC-062-describe-a-long-recording-within-the-enrich-budget.md)). Its reading findings continue in the [speech guide task](../../tasks/active/T-012-improve-timed-note-reading.md).

At the 27 November checkpoint, the [paired distillation study](../../tasks/done/T-065-compare-distilled-and-direct-note-headers.md) retained direct Luna as the research comparator. Direct input gave 16/18 full decisive answers and 44/47 literal search phrases. Distilled input gave 15/18 and 29/48. The built-in review trial restored more summary conditions on the same drafts and still lost some material that the drafts had right.

[Header polish](../../tasks/backlog/T-064-preserve-decisive-rules-in-note-summaries.md) and [long Markdown and PDF verification](../../tasks/backlog/T-066-verify-enrich-on-long-markdown-and-pdf.md) are in the backlog. The long-document check has separate criteria for comparison with the original and for the existing Enrich time budget.

The [paired source-review study](../../tasks/done/T-071-compare-three-enrich-source-review-routes.md) and the [field-scoped replay](../../tasks/done/T-072-test-field-scoped-enrich-corrections.md) found that additional review could restore omissions and introduce regressions. The short-source comparisons measured [one-call Luna](../../tasks/done/T-073-compare-one-call-direct-summary.md) and [one-call Terra](../../tasks/done/T-074-compare-terra-and-luna-direct-summaries.md) against a recorded Enrich candidate. The [fresh Markdown comparison](../../tasks/done/T-075-compare-direct-terra-on-fresh-short-and-long-markdown.md) found that one-call Terra retained 17 of 18 late checkpoints, including all six conditions. Both Enrich models exhausted the time limit before final synthesis on both dense long inputs.

The summary prompt experiments are closed. The [opt-in direct Terra integration](../../tasks/done/T-076-connect-direct-terra-summary-to-enrich.md) passed the isolated Chrome check on short and long Markdown. Each note included a cited summary, the source-heading Contents and its original text. The direct route is disabled by default. An instance can opt in with its configured OpenAI Terra text role.

### R-05 · Knowledge OS exposes the correct note or processing outcome for each file version

The web app shows processing in a "Processing" column and the note for the version shown in a "Note" panel ([T-060](../../tasks/done/T-060-show-processing-and-the-note-in-the-web-app.md)). Watched folders and the app's upload button share the published pipeline ([T-047](../../tasks/active/T-047-hand-uploaded-files-to-the-pipeline.md), [T-061](../../tasks/active/T-061-process-a-file-uploaded-in-the-web-app.md)). The host view covers version recovery, file stages and errors, both queues, per-file history and worker health ([T-032](../../tasks/done/T-032-the-hand-off-loses-no-file-and-never-blocks-the-folder.md), [T-040](../../tasks/done/T-040-show-every-file-and-stage-of-the-pipeline-to-a-status-screen.md), [T-041](../../tasks/done/T-041-give-other-server-code-a-pipeline-service.md)). The five independently accepted [T-048](../../tasks/done/T-048-make-the-failing-recorded-scenarios-pass-again.md) reliability replays are aligned with the published pipeline. The Note panel can follow generated Contents in PPTX, XLSX and CSV. Agents read the same processing state and the note of a version over the app's MCP ([T-079](../../tasks/done/T-079-agents-read-processing-and-the-note-over-mcp.md), the owner's choice of readers in [Q-044](OWNER.md)). General Markdown rendering, a reprocess button and the next pipeline's note-ready signal (R-07) remain open.

### R-08 · Workspaces are kept fully apart on one server

The owner's word of 2026-12-11 on the product's roadmap: one person keeps several workspaces, each with its own folders, uploads, notes, Lake, graph, inbox, search, models file and spending, and nothing crosses between them; an agent addresses one workspace; today's install is the default workspace. Specified in [SPEC-102](../specs/SPEC-102-workspaces-are-kept-apart-on-one-server.md), built in [T-115](../../tasks/done/T-115-workspaces-are-kept-apart-on-one-server.md) ([DEC-087](../decisions/DEC-087-one-server-builds-a-whole-separate-stack-per-workspace.md), [DEC-088](../decisions/DEC-088-a-workspace-lives-at-w-id-and-the-default-keeps-todays-addresses.md)). Sign-in, sharing and a shared pool of children come later.

## Next

### R-06 · The first release covers the agreed visual and office formats

The direct routes for pictures and scans, DOCX, PPTX, XLSX and CSV are in `main` ([T-033](../../tasks/active/T-033-connect-the-new-formats-to-the-watched-folder.md)). DOCX enriches eligible native text and standalone pictures enrich verified OCR. [PowerPoint enrichment](../../tasks/done/T-035-enrich-pptx-through-the-app.md) and the first [XLSX and CSV enrichment](../../tasks/done/T-036-enrich-xlsx-and-csv-with-row-citations.md) slice are published, with Contents controls to exact source lines or records. Embedded XLSX pictures can get a scan after mixed abstention ([XLSX embedded-scan acceptance](../../scenarios/T-025-read-xlsx-and-csv-in-place.md#embedded-scan-fallback-ac-19)). Full spreadsheet qualification under SPEC-019 AC-12 and AC-13 remains open. Unsupported inputs receive a reason from the service, and older text and CSV encodings use a shared decoder ([T-034](../../tasks/active/T-034-read-text-in-an-older-encoding.md)). The common converter contract remains a separate refactor ([Q-035](OWNER.md)). Local HTML and EPUB are published and use configured Pandoc. The separate Docling trial for selected PDF and DOCX files is off by default. Legacy Office intake and RTF are deferred. Visual evidence from video remains pending. URL intake, calendars and Telegram exports remain deferred ([Q-033](OWNER.md)). See [State](STATE.md#published-in-main) for the checks that ran.

### R-07 · The next pipeline can consume a verified note by version

Start downstream chunking and vectorization when the host can retrieve the correct version and a local reader can recover fragments and their source references from a book, a document and a conversation without an extra model call. This contract can be tested while additional converters are being added. Graph enrichment belongs to the downstream pipeline.

## Later

### R-02 · A caller can observe, restart and recover processing through either interface

HTTP and the watched-folder route already expose processing, recovery and terminal evidence. The owner chose the screen and MCP as the readers of the status ([Q-044](OWNER.md)); agents read the status and the note over MCP since T-079, and submitting and restarting over MCP ([T-006](../../tasks/backlog/T-006-scope-mcp-parity.md)) remain.

Search and the graph are separate pipelines like this one over the finished notes, integrated with Knowledge OS or built inside it, how still to be decided (the owner, 2026-11-23 and 2026-11-24); this module delivers the notes and the signal they read.

## Done

### R-01 · Knowledge OS can submit a file and read its Markdown

The running host consumed two distinct versions at the same placement and reprocessed the first version from its original blob. Independent evidence covers the [PDF reader](../../tasks/done/T-001-read-a-host-pdf-in-place.md), the [standalone HTTP service](../../tasks/done/T-002-observe-and-restart-one-pdf-over-http.md) and [startup, version handling and recovery in Knowledge OS](../../tasks/done/T-003-run-the-first-pdf-through-knowledge-os.md).

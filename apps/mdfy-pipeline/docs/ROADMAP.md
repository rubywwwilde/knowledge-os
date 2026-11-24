---
status: approved
approved_in: Q-048
---

# Roadmap: mdfy-pipeline

## Now

### R-03 · More source material yields useful text and metadata

Watched TXT and Markdown now reach verified, enriched notes in synthetic host runs and in a check on real files outside version control. The [text-route specification](specs/SPEC-007-watched-text-and-markdown.md) covers source recognition, reversible navigation, grounded evidence and verification through the host. The [completed text task](../tasks/done/T-008-watched-text-and-markdown.md) records the private verification and TXT encoding boundary. The [owner’s priority decision](../OWNER.md#q-002--decision--closed--prioritize-the-watched-txt-and-markdown-route) records this change.

The [native text slice](specs/SPEC-008-fragments-topics-and-synthesis.md) now produces thematic Contents and a cited synthesis through the watch while preserving physical fragments for chunking. Fictional acceptance passed. The private comparison found semantic gaps, so [T-009](../tasks/active/T-009-fragments-topics-and-synthesis.md) remains active. The [owner’s direction](../OWNER.md#q-004--decision--closed--prioritize-meaningful-navigation-and-synthesis-for-text) puts different kinds of conversation and the private transcript in acceptance.

The [compact native note](specs/SPEC-009-compact-source-linked-markdown.md) now places a brief, thematic Contents and qualified outcomes before one recoverable copy of the source. The [live and offline scenarios](../scenarios/T-010-compact-source-linked-markdown.md) exercise different conversation types, source links and recovery.

The PDF route already delivers [mixed-page reading](../tasks/done/T-004-read-and-enrich-mixed-pdfs.md), a [whole-book section map](../tasks/done/T-005-whole-book-section-map.md) and [attributed evidence](../tasks/done/T-007-grounded-document-evidence.md).

The [verified compact native note](../tasks/done/T-010-compact-source-linked-markdown.md) met both size limits and all six private probes. The [implemented speech slice](specs/SPEC-010-watched-speech-to-timed-markdown.md) also runs from the watched folder. An interrupted fictional meeting resumed from its committed prefix. A private recording (kept outside the repository) produced a timed guide that answered the frozen questions only in part. The [acceptance record](../scenarios/T-011-watched-speech-to-timed-markdown.md) distinguishes technical delivery from these reading results.

### R-04 · A reader can understand an enriched note and check it against the source

Start with the [speech guide task](../tasks/active/T-012-improve-timed-note-reading.md). Use the already recognized text to improve the Brief, thematic Contents, and visible timestamp links. Test channel attribution separately when a recording identifies its microphone and remote audio. Close the remaining scripted voice and disputed seam checks in the [speech task](../tasks/active/T-011-watched-speech-to-timed-markdown.md). Check short messages, technical documents, long books, and interviews as well as working meetings. Verify that scan text and important information from diagrams can be found in PDF notes, and that unread material is disclosed.

### R-05 · Knowledge OS exposes the correct note or processing outcome for each file version

Delivered: the web app shows each watched file's processing in a "Processing" column and the note of the version shown in a "Note" panel ([T-060](../tasks/done/T-060-show-processing-and-the-note-in-the-web-app.md)), read through the pipeline layer's view ([T-041](../tasks/done/T-041-give-other-server-code-a-pipeline-service.md)); after a restart, converted files still read as done for their own version ([T-032](../tasks/done/T-032-the-hand-off-loses-no-file-and-never-blocks-the-folder.md)). Also delivered: the status contract — every file with its stage and error in one request, the queue on both sides, one file's history, the worker's health ([T-040](../tasks/done/T-040-show-every-file-and-stage-of-the-pipeline-to-a-status-screen.md)). Next: files uploaded with the app's button go through the same pipeline ([T-047](../tasks/backlog/T-047-hand-uploaded-files-to-the-pipeline.md), [Q-061](../OWNER.md), [Q-046](../OWNER.md)). Remaining: where a person opens the note (Markdown rendering, a reprocess button), an agent reading the status and the note over MCP ([Q-044](../OWNER.md)), and the signal that tells the next pipeline a note is ready (R-07).

## Next

### R-06 · The first release covers the agreed visual and office formats

The formats of the first release are pictures and scans, DOCX, PPTX, XLSX and CSV ([Q-013](../OWNER.md)); web pages, calendars and Telegram exports are put off by the owner's word ([Q-033](../OWNER.md)). They are connected to the watched folder directly first, the common converter contract following as a refactor ([Q-035](../OWNER.md)); DOCX with its embedded pictures goes first, then standalone pictures, PPTX and XLSX/CSV; DOCX, PPTX and XLSX/CSV arrive converted-only, their description next ([Q-037](../OWNER.md)). Any other placed file ends with an observable reason. A text in an older encoding is read, not refused ([Q-047](../OWNER.md)). Visual evidence from video follows when included in the release. Each route is accepted through a Knowledge OS folder.

### R-07 · The next pipeline can consume a verified note by version

Start downstream chunking and vectorization when the host can retrieve the correct version and a local reader can recover fragments and their source references from a book, a document and a conversation without an extra model call. This contract can be tested while additional converters are being added. Graph enrichment belongs to the downstream pipeline.

## Later

### R-02 · A caller can observe, restart and recover processing through either interface

HTTP and the watched-folder route already expose processing, recovery and terminal evidence. The owner chose the screen and MCP as the readers of the status ([Q-044](../OWNER.md)); MCP parity ([T-006](../tasks/backlog/T-006-scope-mcp-parity.md)) follows the status contract of R-05.

Search and the graph are separate pipelines like this one over the finished notes, integrated with Knowledge OS or built inside it, how still to be decided (the owner, 2026-11-23 and 2026-11-24); this module delivers the notes and the signal they read.

## Done

### R-01 · Knowledge OS can submit a file and read its Markdown

The running host consumed two distinct versions at the same placement and reprocessed the first version from its original blob. Independent evidence covers the [PDF reader](../tasks/done/T-001-read-a-host-pdf-in-place.md), the [standalone HTTP service](../tasks/done/T-002-observe-and-restart-one-pdf-over-http.md) and [startup, version handling and recovery in Knowledge OS](../tasks/done/T-003-run-the-first-pdf-through-knowledge-os.md).

---
id: DEC-061
title: The MCP tools for processing and notes name only files, contents, note contents and epochs, give a note in UTF-8 byte pages checked by its note content ID, and do not expose the pipeline's feed
status: accepted
date: 2026-11-30
decided_by: architect
---

## Context

[SPEC-061](../specs/SPEC-061-agents-read-processing-and-the-note-over-mcp.md) (task [T-079](../../tasks/done/T-079-agents-read-processing-and-the-note-over-mcp.md)) gives agents two tools on the app's `/mcp`: `processing`, which says where the pipeline stands with files or contents, and `read_note`, which gives the pipeline's note of a version. The owner is still deciding where the finished note lives. The options weighed at the product level include leaving it in the pipeline's store (as today), recording it on the source file in the Lake with its bytes in the blob store, and keeping it as a file of its own, without a folder, its bytes in the blob store.

Checked in the code on 2026-11-30 at `2e01b19`:
- A note is at most 16 MiB (`MAX_MARKDOWN_BYTES` in `src/memory_os/notes.py`). Its digest is the SHA-256 of its UTF-8 bytes. `PipelineView.note` gives the whole note at once.
- `read_file` gives at most 10,000,000 bytes in one answer and has no `structuredContent`, because Claude Code then gives its model only `structuredContent` (`apps/server/src/ReadFile.ts`).
- The pipeline's feed (`PipelineView.changes`) is positioned by the service's own event numbers, and its events name the service's own item IDs. Nothing outside the server reads it.

Criteria:
- an agent sends and reads the same things whichever option the owner chooses for the note;
- a client such as Claude Code can read a note, including one of 16 MiB, completely;
- a note that changes while it is being read is detected, never joined with another;
- nothing names the pipeline's store, its item IDs or its event numbers;
- no new dependency, and no change to the pipeline layer's files.

## Options

**What the tools name.**
- **A. File IDs, content IDs, note content IDs and epochs only (chosen).** A note content ID is `sha256:` and the digest of the note's bytes. It is the same value in every option: the pipeline computes it today, and either Lake option would keep the note's bytes in the blob store under exactly that content ID.
- **B. Also the pipeline's item IDs, as its HTTP service and its feed do.** Item IDs exist only in the pipeline's store. A Lake record would have to carry them for good, or the contract would break when the note moves.

**How a long note is given.**
- **A. Pages counted in the note's UTF-8 bytes, ending at a character boundary (chosen).** The caller sends `offset` and `maxBytes` and gets `next`. It passes the first page's note content ID with each later page, and the call is refused if the note has changed. Nothing is kept between calls. The joined pages are checked against the digest the pipeline already computes. A byte offset means the same wherever the bytes are kept.
- **B. Pages counted in characters.** JavaScript counts UTF-16 units and Python counts code points, so an offset would be read two ways, and it would not map onto the bytes the digest covers.
- **C. A server-side cursor or token for each read.** It adds state to the server and a rule for when a token expires, and the token would be tied to today's store.
- **D. The whole note in one answer up to a cap, as `read_file` does.** 16 MiB is far beyond what a model takes from one answer, and a note over the cap could not be read at all.

On the answer's form, `read_note` is registered directly, as `read_file` is: a JSON item, then the page as text, and no `structuredContent`. A toolkit tool would put the note inside `structuredContent`, so the model would see JSON-escaped Markdown, and the toolkit's text copy would double the answer's size. `processing` is all JSON, so it is a toolkit tool.

**The feed.**
- **A. Not exposed in this slice (chosen).**
- **B. A tool that passes `PipelineView.changes` through.** No MCP client polls: an agent asks when it works, and `processing` already says which versions are final and their note content IDs. The reader that needs a "new note" signal is the next pipeline (R-07), a program the server starts, not an MCP client. A saved position in the service's numbering would mean nothing once notes are kept elsewhere, so such a tool would be a contract to break when the owner decides.

## Decision

A for each choice. The contract of both tools names only file IDs, content IDs, note content IDs and epochs. `read_note` gives a note in UTF-8 byte pages, at most 1,000,000 bytes each and 32,000 by default, each ending at a character boundary, with the change check on the note content ID. The `note_written` feed gets no MCP tool now. The "new note" signal that a downstream reader needs is one record per verified final note (file ID, source content ID, note content ID, epoch), and it is specified together with the note's home.

## Consequences

- Agents read processing and notes by file and by content, and never see the pipeline's internals. The note's storage can move without changing either tool.
- Every page reads the whole note once: 17 reads for a note of 16 MiB in pages of 1,000,000 bytes. A short-lived cache by note content ID can be added later without changing the contract.
- In every option, `read_note`'s `state`, `final` and enrichment stage still come from the pipeline, unless a later record carries them too.
- No feed position or item ID is promised to anyone. The R-07 signal remains to be specified.
- Exposing the feed, or naming anything else in these tools, needs a new decision that supersedes or amends this one.

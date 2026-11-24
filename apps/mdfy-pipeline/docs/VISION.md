---
status: approved
approved_in: Q-048
---

# Vision: mdfy-pipeline

## Problem

A file in Knowledge OS may be a document, an image or a recording. Its caller needs readable material and a reliable answer to “what happened to this file?” before it can extract knowledge from it.

## Audience

Knowledge OS submits and versions files. Its users and agents consume the resulting Markdown and can inspect progress or request a fresh conversion.

## What the product does

Knowledge OS and the pipeline ship together. The host submits the absolute path of a file on their shared filesystem. The service opens that file read-only, creates no intake copy, and returns the Markdown text with a metadata header in the response. Expensive processing may continue after the submission returns. The caller can read the note, follow step events, see why a file needs attention, and restart that file from its source. A configured model may enrich eligible material under the applicable data policy.

The PDF route delivers a note that a reader can navigate by concept. Each section of a long book has paired boundaries and an entry in the contents with its title, description and keywords. The reader can find a concept in the contents and locate its supporting passage. The book-level header draws on the complete section map. Knowledge OS can reuse those boundaries and keywords for later chunking and graph work.

For a long text or conversation, a reader should be able to tell what it covers, what matters and where the source supports it. The reader follows topics through a short contents list. A downstream consumer can recover finer source fragments for chunking. A working discussion may yield commitments, an interview may yield one speaker’s account, and a lecture may yield an explanation. The document itself determines what belongs in the header.

One self-contained Markdown should answer four questions: where the original exchange is, which topics recur, what each exchange establishes, and what the reader should take away from the whole conversation. A reader should reach the brief and topics at the beginning. A program should recover the eligible source passage for a claim, participant, or due phrase by reference, offline. The normalized source appears once. See the [single-note direction](../OWNER.md#q-005--decision--closed--commission-a-compact-single-note-conversation-slice).

## Non-goals

Knowledge OS owns file management and versions. Search and the graph are not part of this module: they are separate pipelines like this one over the finished notes, integrated with Knowledge OS or built inside it; how is still to be decided (the owner, 2026-11-23 and 2026-11-24). The Knowledge OS UI decides how to display progress. The pipeline exposes the data for that UI. Knowledge OS retains the original. The pipeline returns the converted note and exposes its processing history.

## Signs of success

- A Knowledge OS caller submits the path of a fictional PDF, follows its processing and reads the resulting Markdown and metadata. The PDF remains at its original path, unchanged, with no second source file in pipeline storage.
- The same file submitted twice identifies the same content. An explicit restart gives that file a new processing history segment while earlier events remain readable.
- A file with an unsupported format or damaged content produces an observable status and reason. Other files can still be processed.
- Both HTTP and MCP expose the agreed operations, so a caller can use either interface to obtain the same result.

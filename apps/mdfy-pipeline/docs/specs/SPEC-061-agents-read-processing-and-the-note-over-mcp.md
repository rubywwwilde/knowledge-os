---
id: SPEC-061
title: An agent reads over the app's MCP where the pipeline stands with files and contents, and the pipeline's note of a version in pages
roadmap: R-05
status: ready
created: 2026-11-30
updated: 2026-11-30
---

Task: [T-079](../../tasks/done/T-079-agents-read-processing-and-the-note-over-mcp.md). Builds on [SPEC-030](SPEC-030-a-pipeline-view-for-other-server-code.md) and [SPEC-031](SPEC-031-a-status-screen-sees-every-item-queue-and-log.md) (the service `PipelineView`), [SPEC-050](SPEC-050-show-processing-and-the-note-in-the-web-app.md) (the Processing column's mapping, `POST /processing`, `GET /notes`) and [SPEC-051](SPEC-051-a-file-uploaded-in-the-app-is-processed.md) (the state `not_watched`). Decision: [DEC-061](../decisions/DEC-061-mcp-reads-notes-by-content-in-byte-pages-without-the-feed.md) (what the tools name, how a note is paged, why the feed is not exposed). The owner chose the screen and MCP as the readers of the status ([Q-044](../archive/OWNER.md)). Paths are relative to the repository root.

## Current state (checked in the code on 2026-11-30 at `2e01b19`)

- `/mcp` serves the Lake's toolkit (`apps/server/src/Mcp.ts`: JSON results in `structuredContent`, strict inputs: an unknown field or a malformed value is JSON-RPC `-32602`; a declared failure is `isError: true` with its message) and `read_file` (`ReadFile.ts`), registered on the MCP server directly: a JSON `text` item, then the bytes, and no `structuredContent`, because Claude Code then gives the model only `structuredContent`. `read_file` answers at most 10,000,000 bytes and reads at most two blobs at once.
- `main.ts` serves `McpRoutes` and `ProcessingRoutes` from one `HttpRouter.serve(...)` and provides `Pipeline.layer`, which gives `PipelineView`; the MCP routes can therefore take `PipelineView` with no change to `main.ts`. `Mcp.test.ts` and `WebApp.test.ts` build `McpRoutes` without it.
- `PipelineView.states` takes 1–200 `{ fileId, contentId }` and answers the availability and one `VersionView` per version, in order, for at most one service request. `PipelineView.note(contentId)` answers the whole note (up to 16 MiB, the module's `MAX_MARKDOWN_BYTES`) after checking its digest, `{ found: false }`, or `NoteUnavailable` (`pipeline_unavailable` with the availability; a code that passes by itself; `note_digest_mismatch`; another code that does not).
- `ProcessingState.ts` exports the column's pure mapping `processingOf(view, availability, firstUnhandedAt, now)`, `processingOfNote` (the state a read note belongs to) and the closed list `states` (ten, `not_watched` included). `ProcessingRoutes.ts` exports `memory()` and `staleAfter`, with which it keeps per file and digest the last state it answered and its first `not_handed_yet` time, and logs through `pipelineTrace` with the function `ProcessingRoutes`.
- A note's digest is the SHA-256 of its UTF-8 bytes. The pipeline's store keeps one current note per source digest: `items.note`, `note_sha256`, `note_bytes`, `epoch` in `<DATA_DIR>/mdfy-pipeline/door.sqlite3`.
- `PipelineView.changes` gives the service's event feed: positions are the service's event numbers (`seq`), events name the service's `item_id`. Nothing outside the server reads it.

Not checked: how much of one tool answer Claude Code passes to its model by default today. The default page below assumes a limit of the order of 25,000 tokens.

## What we build

Two read-only tools on the existing `/mcp`, in one new file `apps/server/src/McpPipeline.ts`. They read the pipeline only through `PipelineView` and the files only through the server's copy of the Lake. They hold no pipeline logic: a version's state is `processingOf`'s, a note's state `processingOfNote`'s. They write nothing: not to the Lake, not to the data directory, not to the pipeline.

They reach nothing the same devices do not reach already. `/mcp` admits only the owner's devices (`LocalOnly.ts`), and these devices already read any content's note through `GET /notes/<content ID>` and any content's bytes through `GET /content/<content ID>`, behind the same check. `read_note` by content ID does give an earlier version's note, which `read_file` cannot give (it reads only a file's current version); that is accepted, because those two routes already give an earlier version's note and bytes to the same devices.

Words. A file's **version** has a **content ID** (`sha256:` and 64 lowercase hex digits), which names its bytes. The pipeline makes one **note** per content: the Markdown it writes from those bytes. It is not a text of the Lake. The note's own **note content ID** is `sha256:` and the SHA-256 of the note's UTF-8 bytes. The **epoch** counts the pipeline's runs on a content: a reprocess starts a new epoch and writes a new note.

### `processing`

A toolkit tool, in a toolkit of its own beside the Lake's; its answer is in `structuredContent`.

Input, strict: `fileIds` (optional, file IDs) and `contentIds` (optional, content IDs). At least one ID and at most 200 in all. A call with none, with more than 200, with a content ID that is not `sha256:` and 64 lowercase hex digits, or with an unknown field is malformed: `-32602`.

The versions asked:
- A file ID asks for that file's current version in the server's copy of the Lake. A file in the trash is answered as any file. An ID no object has, an object that is not a file, or a file with no version yet refuses the whole call (`isError: true`): the message names the ID, what is wrong with it and the call's operation ID, and no version is answered.
- A content ID asks for every file of the server's copy whose current version has that content, files in the trash included, ordered by file ID. A content ID that no file's current version has goes into `notHeld`; its note can still be read with `read_note`.
- More than 200 versions in all after that (one content in many files) refuses the call, naming the count.
- Order: the file IDs' versions as asked, then the content IDs' versions as asked. An ID asked twice is answered twice.

All versions go to one `PipelineView.states` call; with none to ask (every content ID in `notHeld`), the view is not called, `versions` is empty and `pipeline` is `PipelineView.availability`. Each version's answer is `processingOf(view, availability, mark, now)`: `now` from the `Clock` the tool's handlers are built with (`yield* Clock.Clock` when the layer is built, as `ProcessingRoutes.ts` does), so that a test clock reaches it; `mark` from the tool's own memory, kept as the route keeps its own (`memory()` and `staleAfter`, imported from `ProcessingRoutes.ts`; the key is the file ID and the digest). This memory is separate from the route's.

The answer:

```
{
  operationId: string,                       // this call's operation, in the server's log
  pipeline: { state: "starting" } | { state: "ready" } | { state: "down", reason } | { state: "stopping" },
  versions: [{
    fileId, contentId,
    state,                                   // one of the column's ten states
    why?,                                    // the reason code, when the mapping gives one
    final,                                   // true: changes only when the content is processed again
    running,                                 // true while the worker is on this version in the step the state names
    note: { contentId, bytes, epoch } | null,  // the note content ID, its size in bytes, the epoch that wrote it
    stages: { epoch, convert: Stage, describe: Stage } | null
  }],
  notHeld: [contentId]
}
Stage = { state: "waiting" | "done" | "failed" | "unsupported" | "skipped", reason?, model?, at? }
```

- `note` is given exactly when the column's `note` is true, with the column's note digest.
- `stages` is the service's own answer for the content, given whenever the view's answer for the version holds one with an item (`service.known` and an item ID); `at` is when that stage ended, on the pipeline's clock, as the service wrote it. Otherwise `stages` is null: the host holds the version, has not handed it over, the pipeline is not ready, the read failed, or the service has not taken the content in yet.
- `state` combines the host's hand-off and the service's answer as the column does, so it can say `queued` while `stages` still shows the previous run's finished stages (a version the host is handing over again).
- A pipeline that is not ready is an answer, as in `POST /processing`: `pipeline` says so, and each version reads what the mapping gives it (`unavailable` with the pipeline's state as `why`, or its hand-off state).

Same as the column: for the same versions at the same moment, `processing` and `POST /processing` give the same availability and, per version, the same `state`, `why`, `final` and `running`, and a note exactly when the other does, with the same digest. The one exception is a version the service does not know yet (the column's lines 8–9, `why: not_handed_yet`): each reader counts its own 60 seconds, so one may say `queued` while the other says `not_handed_over`.

### `read_note`

Registered on the MCP server directly, as `read_file` is and for the same reason: its answer has no `structuredContent`.

Input, strict: exactly one of `fileId` (the note of that file's current version) and `contentId` (the note of that content, whatever file holds it, as `GET /notes/<content ID>`); optional `offset` (an integer from 0, default 0), `maxBytes` (1,024 to 1,000,000, default 32,000) and `noteContentId` (the note content ID the caller got on an earlier page). Both or neither of `fileId` and `contentId`, a number out of range, a malformed content ID or note content ID, or an unknown field is malformed: `-32602`. A file ID is refused as in `processing` (`isError: true`).

The answer's content:
1. a `text` item holding the answer as JSON;
2. only when a note is found: a `text` item holding the page, the note's text from byte `offset` of its UTF-8 bytes for at most `maxBytes` bytes, ending at the last character boundary that fits, so no character is ever split.

The JSON, with a note:

```
{
  operationId, pipeline,
  fileId: string | null,           // the file asked for, or null when asked by content
  contentId,                       // the source version's content ID; the note's header names the same digest
  found: true,
  note: { contentId, bytes, epoch },
  state, why?, final,              // processingOfNote's, as GET /notes answers them
  describe: Stage,                 // the enrichment step as the pipeline reports it
  page: { offset, bytes, next }    // next: the offset of the next page, or null when this page ends the note
}
```

`state` tells an enriched note from a base one: `ready` (enriched), `ready_base` (final without enrichment; `why` says why, such as `model_not_configured`), `enriching` (the base note, with enrichment still to come; `final: false`).

The JSON without a note, and no second item, `isError: false`: `{ operationId, pipeline, fileId | null, contentId, found: false, reason }`, where `reason` is `no_note` (the pipeline has no note for the content now; `processing` says why), `pipeline_unavailable` (the pipeline is not ready; `pipeline` says how) or a read failure that passes by itself (`transport_failed`, `request_timeout`, `door_busy`, `queue_full`, `stopping`). It is answered whatever `offset` and `noteContentId` say.

Refused (`isError: true`, the message naming what was wrong and the operation ID), in this order:
- a read failure that does not pass by itself (`note_digest_mismatch`, `invalid_response`, a code the service refused the read with): the message names the code;
- `noteContentId` given and the note now has another note content ID: the note changed (the content was processed again, or the file has a new version). The message names the current note content ID, its epoch and its source content ID, and says to read again from offset 0;
- `offset` at or past the note's size (offset 0 always reads), or inside a character (on a UTF-8 continuation byte).

Pages. Joined in order from offset 0, following `next` until it is null, the pages are the note's bytes, and their SHA-256 is the digest in the note content ID. A caller that passes the first page's `note.contentId` as `noteContentId` with every later page never gets pages of two notes; a caller that does not can still compare `note.contentId` on every page, and the digest of the joined pages. A page is shorter than `maxBytes` only when it ends the note or when the next character did not fit, so by at most 3 bytes. The default page, 32,000 bytes, is sized for a model to read through a client such as Claude Code; larger pages are for programs. A page of 1,000,000 bytes stays under 16 MiB as JSON whatever its characters.

Cost. Every page reads the whole note once through `PipelineView.note` and keeps nothing after the answer. At most two `read_note` calls hold a note at once; a third waits, as `read_file`'s reads do. A note of 16 MiB in pages of 1,000,000 bytes costs 17 reads.

### Failures inside the server

- `PipelineView.states` refusing the list (`InvalidRequest`), which the tool's own input checks make unreachable: the call is refused (`isError: true`) with "The pipeline view can't take this list of versions." and the operation ID, and logged `MCP_PROCESSING_FAILED reason=view_refused` with the view's reason.
- An error nobody foresaw inside either tool (a defect, a Lake read or the view that throws): caught at the tool's entry and answered `isError: true` with a message that says an error inside the server stopped the call and names the operation ID, never Effect's generic internal-error text, which has none. It is logged once, `MCP_PROCESSING_FAILED` or `MCP_NOTE_FAILED` with `reason=unexpected` and `error_class` (the error's class name, never its message), importance 10.

### What stays when the note's storage moves

The owner is deciding where the finished note lives. The options weighed at the product level include leaving it in the pipeline's store (as today), recording it on the source file in the Lake with its bytes in the blob store, and keeping it as a file of its own, without a folder, its bytes in the blob store. The contract holds for each of them: none changes what an agent sends or reads.

- **Stable inputs:** file IDs, content IDs, `offset` and `maxBytes` in bytes, `noteContentId`.
- **Stable outputs:** `fileId`, `contentId`, the note's `contentId`, `bytes` and `epoch`, `state`, `why` and `final` from the closed list, `stages`, `describe`, the page fields, `pipeline`, `notHeld`, `operationId`. The note content ID is the content ID of the note's bytes, which is what either Lake option would keep them under in the blob store.
- **Never in either tool:** the pipeline's item IDs, its feed's event numbers, its database, its address and token, units, attempts, receipts, the previous note.
- **What would change behind the tools only:** where `read_note` learns which note belongs to a content and where it reads the bytes (today the pipeline's store through `PipelineView.note`; in either Lake option a record in the Lake and the blob store); where `processing` takes `note` from.
- **What still comes from the pipeline in every option:** `processing`'s `state`, `why`, `final`, `running` and `stages`, and `read_note`'s `state`, `why`, `final` and `describe`, which `processingOfNote` takes from the pipeline's enrichment stage. A Lake record of the source content ID, the note content ID and the epoch does not carry them, so `read_note` keeps asking the pipeline for them, and answers `found: false` with `pipeline_unavailable` while the pipeline is not ready, whichever option is chosen. A record that also carried the enrichment stage and `final` would let `read_note` answer without the pipeline; the contract allows that and does not assume it.
- **What a caller must already allow for:** while a version is not final, which note is given may differ between options. Today it is the base note while enriching and none during a reprocess; an option that records only final notes would give the last final note until the new one is final. A caller keeps a note when `final` is true. This is not a change of the contract.

### The change feed is not exposed in this slice

`PipelineView.changes` (with `note_written`) gets no MCP tool now:
- No MCP client would poll it. An agent asks when it works, and `processing` tells it which versions are final and their note content IDs. The reader that needs a "new note" signal is the next pipeline (search, R-07): a long-running program the server starts, as it starts this one, not an MCP client. How it learns of a new note is decided with the note's home.
- Its positions are the service's event numbers and its events name the service's item IDs. A saved position would mean nothing once notes are recorded in the Lake, so a tool over it would be a contract to break at the owner's decision.
- What a downstream reader needs is one record per verified final note, by file and version (file ID, source content ID, note content ID, epoch). That record is fixed together with the note's home (open question below; [DEC-061](../decisions/DEC-061-mcp-reads-notes-by-content-in-byte-pages-without-the-feed.md)).

### What an agent is told

- `instructions` gains a part that tells: the pipeline makes a Markdown note from a file's current version, which is not a text in the Lake and is kept outside it for now; `processing` says where the pipeline stands with files or contents; `read_note` gives the note in pages, the next page at `next`, with the first page's note content ID passed along, starting again from offset 0 when the note changed; a note with `final: false` may still change. The overview's opening no longer says that every tool reads and changes the Lake. The instructions name no reason code or other word with an underscore besides tool names: `Mcp.test.ts` takes every such word in them for a tool name.
- Each tool's description says its inputs, what it answers, the paging and change rule (`read_note`), and that it changes nothing.
- Both carry the hints read-only, not destructive, idempotent, not open world.

### Log

Through `pipelineTrace` (one JSON line per event on the server's stderr), function `McpPipeline`. Fields are identifiers, counts, states, reason codes, digests (the raw 64-hex form the host's events use), sizes and offsets; never a path, a file name, note text, an error's message, or a value from the caller other than a content ID that passed its pattern or a file ID that names a file of the Lake (a file ID that names none is never logged, only its place in the list). Each call is one operation: a new UUID in each of its events, in the answer's `operationId`, and in a refusal's message. A call refused with `-32602` never reaches the tools and writes nothing.

Known limit, accepted: every request the view sends to the service has an operation ID of its own (`PipelineViewLive.ts`), so a tool call's events link to the host's and the service's events only by `digest`, as the route's do.

| Event | Importance | When | Fields besides `operation_id` |
|---|---|---|---|
| `MCP_PROCESSING_CHANGED` | 8 | a version key (file and digest) gets a `state` other than the one this tool last answered for it in this server process | `digest`, `file_id`, `from` (`none` the first time), `to`, `why`, `final`, `epoch` and `note_sha256` when given |
| `MCP_STATE_UNEXPECTED` | 10 | a version maps to `unexpected_state` with no read failure, once per change of its key's state | `digest`, `hand_off`, `convert_state`, `describe_state` |
| `MCP_PROCESSING_READ` | 9 | `processing` answered | `file_ids` and `content_ids` (counts asked), `versions`, `not_held`, `pipeline`, one count per state, `elapsed_ms` |
| `MCP_PROCESSING_REFUSED` | 9 | a file ID refused, or too many versions | `reason` (`unknown_file`, `not_a_file`, `no_version`, `too_many_versions`), `list` and `index` of the ID (never its value), `versions` |
| `MCP_PROCESSING_FAILED` | 10 | the call is refused for a fault inside the server: the view answered another number of versions than asked, refused the list, or an error nobody foresaw | `reason` (`view_mismatch`, `view_refused` with `view_reason`, `unexpected` with `error_class`) |
| `MCP_NOTE_READ` | 9 | a page given | `digest`, `file_id` when asked by file, `epoch`, `note_sha256`, `note_bytes`, `offset`, `page_bytes`, `next`, `state`, `final` |
| `MCP_NOTE_ABSENT` | 9 | `found: false` | `digest`, `file_id` when asked by file, `reason`, `pipeline` |
| `MCP_NOTE_CHANGED` | 9 | refused because the note changed | `digest`, `expected_note_sha256`, `note_sha256`, `epoch` |
| `MCP_NOTE_REFUSED` | 9 | a file ID or an offset refused | `reason` (`unknown_file`, `not_a_file`, `no_version`, `offset_out_of_range`, `offset_inside_character`), and `digest`, `note_bytes`, `offset` when known |
| `MCP_NOTE_FAILED` | 10 | a read failure that does not pass by itself, or an error nobody foresaw | `digest` when known, `reason` (`unexpected` with `error_class` for the latter), `retryable` |

## Acceptance criteria

The stand for the live criteria is the one `docs/development.md` sets for a check of the pipeline ("Checking a change in the running app"): the server of this change, started from its worktree on a free port with a new empty `DATA_DIR` and `BLOB_DIR`, without `OPENAI_API_KEY` and without any `MEMORY_OS_*` variable, so no model role is configured and a text's note ends `ready_base` with `model_not_configured`. AC-8 restarts it with the same command and `PIPELINE_DISABLED=true` added. A new folder outside both directories, added with `POST /folders` (or "Add folder" in the app), holds invented files only:
- `a.txt` (UTF-8, about 2 kB) and `b.md` (about 2 kB), each holding the invented marker `QUOKKA-LANTERN-7`;
- `data.bin`, whose bytes do not start with `%PDF-` and whose suffix the pipeline does not register;
- `big.txt`, 3,000,000 to 3,500,000 bytes of UTF-8 mixing ASCII, Cyrillic (2 bytes a character), CJK (3 bytes) and emoji (4 bytes), holding the marker too, and holding one unbroken run of at least 66,000 bytes of 3-byte characters only (no newline or other character inside it). Since 32,000 is not a multiple of 3, a default page that starts and ends inside that run must end inside a character, and a run that long always holds one such page;
- prepared beside the folder, not in it: `big2.txt`, the same size in bytes as `big.txt` and byte for byte the same over its first 1,100,000 bytes, different after them (for example a run of characters replaced by others of the same UTF-8 length), and `u.md` (about 2 kB, holding the marker, its bytes those of no other file of the stand).

The Verifier calls `/mcp` with JSON-RPC over HTTP POST as `Mcp.test.ts` does (`initialize`, `notifications/initialized`, then `tools/call` with the session header), and takes file IDs and versions from `list_objects` with `typeId` `system:file`. It reads the pipeline's store itself, read-only, with SQLite: `<DATA_DIR>/mdfy-pipeline/door.sqlite3`, table `items` (`sha256`, `epoch`, `convert`, `reason`, `describe`, `describe_reason`, `note_sha256`, `note_bytes`, `json_extract(note, '$.markdown')`) and `max(seq)` of table `events`; the Lake's history in `<DATA_DIR>/sync.sqlite`, table `events`; the server's log on its stderr. A file's digest is the SHA-256 of its bytes, computed by the Verifier.

### AC-1 · Both tools are listed as strict read-only tools, and an agent is told how to use them

- **Verified by:** `initialize` and `tools/list` on the stand.
- **Passes when:** `tools/list` has `processing` and `read_note` besides the earlier tools; each has an `inputSchema` of type `object` with `additionalProperties: false` and the hints `readOnlyHint: true`, `destructiveHint: false`, `idempotentHint: true`, `openWorldHint: false`; `instructions` names both and tells the four points of "What an agent is told"; `processing` has an `outputSchema`, and `read_note` none.
- **Trace:** none.

### AC-2 · `processing` by file ID gives each current version's state, stages and note as the pipeline's store has them

- **Verified by:** after the folder is added, `processing` with the file IDs of `a.txt`, `b.md` and `big.txt`, every second until all three are final.
- **Passes when:** each version's `fileId` and `contentId` are the file's ID and current version in `list_objects`; the last answer gives each `state: "ready_base"`, `why: "model_not_configured"`, `final: true`, `running: false`; `note.contentId` is `sha256:` and `items.note_sha256`, `note.bytes` is `items.note_bytes` and `note.epoch` and `stages.epoch` are `items.epoch` of the row whose `sha256` is the version's digest; `stages.convert.state` is `items.convert` (`done`), and `stages.describe`'s `state` and `reason` are `items.describe` and `items.describe_reason` (expected `skipped`, `model_not_configured`); `pipeline` is `{ "state": "ready" }`; `notHeld` is empty; `operationId` is a UUID.
- **Trace:** per digest, `MCP_PROCESSING_CHANGED` with `from=none` at the first answer and a last one `to=ready_base why=model_not_configured final=true` whose `note_sha256` is `items.note_sha256`. That last one is preceded in the log by the host's `HANDOFF_ENQUEUED` and `SUBMITTED` for the digest (until `SUBMITTED` the host's job is `submitting`, and the column reads a version being handed over as `queued`). An `OUTCOME` for the digest is somewhere in the run's log, before or after it: the service's row can be final before the host's observer has verified the note and written `OUTCOME`. One `MCP_PROCESSING_READ` per call with the answer's `operationId` and the count `ready_base=3` in the last one.

### AC-3 · A version not processed yet reads as not final with no note, and then reaches its final state without a step back

- **Verified by:** (a) on the stand, 30 more invented small `.txt` files put into the folder at once, and `processing` with their file IDs at once and every 200 ms until all are final; checked only if observed, since with no model a small text is taken in within about 50 ms and the first answer may already be final (AC-8 shows a version not processed yet whatever the timing). (b) The tool's tests on a fake `PipelineView`.
- **Passes when:** (a) no version is ever `not_supported`, `not_read` or `unavailable`; a version not final has `final: false` and no note, or, while `enriching`, the base note; once a version is final it never reads otherwise again; all 30 end `ready_base`. (b) For every line of the column's mapping (SPEC-050's table with SPEC-051's line), the tool's version answers exactly as `POST /processing` answers for the same fake view, availability and test clock (both readers asking for the first time at the same moment), including lines 8–9 crossing 60 s on the test clock.
- **Trace:** (a) each digest's first `MCP_PROCESSING_CHANGED` has `from=none`; its `to` values never go from a final state to another.

### AC-4 · `processing` by content ID answers every file whose current version has that content, and lists a content no file holds

- **Verified by:** copy `a.txt` to `copy/a-copy.txt` in the folder (same bytes, a second file); then overwrite `b.md` with other invented text and wait until `processing` by `b.md`'s file ID is final for its new content. Call `processing` with `contentIds`: `a.txt`'s content ID, `b.md`'s former content ID and a well-formed content ID of no file (`sha256:` and 64 zeros).
- **Passes when:** `versions` holds two versions, the two files whose current version has `a.txt`'s content, in the order of their file IDs, each with that content ID; `notHeld` is exactly `b.md`'s former content ID and the zero content ID; no refusal.
- **Trace:** `MCP_PROCESSING_READ` with `content_ids=3`, `versions=2`, `not_held=2`.

### AC-5 · A file the pipeline does not read is "not supported" and has no note

- **Verified by:** `processing` and `read_note` with the file ID of `data.bin`, once it is final.
- **Passes when:** `processing` gives `state: "not_supported"`, `why: "unsupported_source"`, `final: true`, `note: null`, `stages.convert` `skipped` with `unsupported_source`; the store's row for its digest has `convert = 'skipped'`, `reason = 'unsupported_source'`, `note_sha256` null; `read_note` answers `isError: false` with one content item, `found: false`, `reason: "no_note"`.
- **Trace:** `MCP_PROCESSING_CHANGED to=not_supported why=unsupported_source`; `MCP_NOTE_ABSENT reason=no_note` with its digest.

### AC-6 · An unknown file ID, an object that is not a file, or too many versions refuses the call and answers nothing

- **Verified by:** on the stand, `processing` with `fileIds` [`a.txt`'s ID, `00000000-0000-0000-0000-000000000000`], `processing` with `fileIds` [`system:thing`], `read_note` with `fileId` `00000000-0000-0000-0000-000000000000`; in the tool's tests, more than 200 versions from one content ID, a file with no version, a view answering fewer versions than asked, a view refusing the list (`InvalidRequest`), and an error thrown inside each tool (the fake view's `states` and `note` dying).
- **Passes when:** each answer is `isError: true` with no `structuredContent` and no versions; its message names the ID and says it is unknown or not a file (or, in the tests, names the count of versions, says the file has no version yet, says the server couldn't tell where the versions stand, says the pipeline view can't take the list, or says an error inside the server stopped the call), and holds the operation ID; no answer is Effect's generic internal-error text.
- **Trace:** `MCP_PROCESSING_REFUSED reason=unknown_file list=fileIds index=1` and `reason=not_a_file list=fileIds index=0`, `MCP_NOTE_REFUSED reason=unknown_file`, each with the operation ID of its message; no `MCP_PROCESSING_READ` with those operation IDs; in the tests, `too_many_versions`, `no_version`, `MCP_PROCESSING_FAILED` with `reason=view_mismatch`, `reason=view_refused`, and `reason=unexpected` with an `error_class`, and `MCP_NOTE_FAILED reason=unexpected` with an `error_class`, each once.

### AC-7 · Malformed input is a JSON-RPC parameter error and reaches neither tool

- **Verified by:** on the stand, `processing` with `{}`, with `contentIds: ["abc"]`, with an unknown field, with 201 IDs in all; `read_note` with both `fileId` and `contentId`, with neither, with `offset: -1`, `maxBytes: 1023`, `maxBytes: 1000001`, `noteContentId: "abc"`, and with an unknown field.
- **Passes when:** each answer is a JSON-RPC error with code `-32602` and no `result`.
- **Trace:** no event of the function `McpPipeline` is written between the first and the last of these calls.

### AC-8 · A pipeline that is not running is an answer, not an error, for both tools

- **Verified by:** stop the stand's server; start it again with the same command on the same directories, with `PIPELINE_DISABLED=true` added; put an invented `c.txt` into the folder; call `processing` with the file IDs of `a.txt`, `data.bin` and `c.txt`, `read_note` with `a.txt`'s file ID, and `POST /processing` with the same three versions. Then start the server again without the variable and call `processing` for `c.txt` until it is final. Checked only if observed: on the stand without the variable, right after killing the pipeline's child process, `processing` shows `starting`.
- **Passes when:** with the pipeline disabled, both tools answer `isError: false` with `pipeline` `{ "state": "down", "reason": "disabled" }`; every version is `unavailable` with `why: "pipeline_down"`, `final: false`, `note: null`, `stages: null`, as `POST /processing` answers them; `read_note` gives `found: false`, `reason: "pipeline_unavailable"`. After the restart without the variable, `c.txt` ends `ready_base`, final, with a note whose digest is its row's `note_sha256`.
- **Trace:** the host's `PIPELINE_DISABLED` at start; `MCP_PROCESSING_READ pipeline=down unavailable=3`; `MCP_NOTE_ABSENT reason=pipeline_unavailable pipeline=down`; after the restart (a new server process, so a new memory), `c.txt`'s first `MCP_PROCESSING_CHANGED` has `from=none` and its last `to=ready_base`; in that run's log the last one is preceded by the host's `HANDOFF_ENQUEUED` (from the reconciliation at the worker's start) and `SUBMITTED` for its digest, and an `OUTCOME` for the digest is somewhere in that run's log, before or after it (as in AC-2).

### AC-9 · `read_note` gives a small note in one page, byte for byte as the pipeline stores it

- **Verified by:** `read_note` with `a.txt`'s file ID and no other input.
- **Passes when:** `isError: false`, no `structuredContent`, exactly two `text` items; the JSON has `found: true`, `fileId` = `a.txt`'s, `contentId` = its current content ID, `note.contentId` = `sha256:` and `items.note_sha256`, `note.bytes` = `items.note_bytes`, `note.epoch` = `items.epoch`, `state: "ready_base"`, `why: "model_not_configured"`, `final: true`, `describe`'s `state` and `reason` = `items.describe` and `items.describe_reason`, `page` `{ offset: 0, bytes: note.bytes, next: null }`; the second item is exactly the store's `json_extract(note, '$.markdown')`, its UTF-8 size is `note.bytes`, its SHA-256 is the note's digest, and the `sha256` of its header is `a.txt`'s digest.
- **Trace:** `MCP_NOTE_READ` with the answer's operation ID, `a.txt`'s digest and file ID, `note_sha256` = the note's digest, `offset=0`, `page_bytes` = `note_bytes`, `next=null`, `state=ready_base`.

### AC-10 · `read_note` by content ID gives that content's note whatever file holds it, an earlier version's included, as `GET /notes` does

- **Verified by:** `read_note` with `a.txt`'s content ID, and `GET /notes/<that content ID>` right after; after AC-4's overwrite of `b.md`, `read_note` with `b.md`'s former content ID and with `b.md`'s file ID.
- **Passes when:** by `a.txt`'s content ID the answer is AC-9's with `fileId: null`, and its `note.contentId`, `note.epoch`, `state`, `why`, `final` and page text equal `GET /notes`'s `sha256`, `epoch`, `processing.state`, `processing.why`, `processing.final` and `markdown`; by `b.md`'s former content ID the note is the one the store keeps for the former digest, and by `b.md`'s file ID the note of the new content, each matching its own row.
- **Trace:** `MCP_NOTE_READ` per call with the digest and `note_sha256` of the note given; the route's `NOTE_SERVED` with the same `note_sha256`.

### AC-11 · A note larger than a page is read whole in pages and joined with its digest checked; an offset past the end or inside a character is refused

- **Verified by:** `read_note` with `big.txt`'s file ID from offset 0, following `next` until it is null, passing the first page's `note.contentId` as `noteContentId`: once with the default `maxBytes` and once with `maxBytes: 1000000`. Then `offset` equal to `note.bytes`, and an offset one byte after the start of a character inside the run of 3-byte characters (found in the store's note).
- **Passes when:** for both reads, every page's `offset` is the previous `next` (the first 0); every page's text is non-empty, its UTF-8 size is `page.bytes`, at most `maxBytes`, and at least `maxBytes − 3` unless `next` is null; `note.contentId` is the same on every page; the pages joined are `note.bytes` bytes long, equal the store's note, and their SHA-256 is `items.note_sha256`; the read with the default has at least 90 pages and at least one page that is not the last with `page.bytes` below `maxBytes` (certain with the fixture's run of 3-byte characters). Both offset calls answer `isError: true`, naming the offset and the note's size.
- **Trace:** one `MCP_NOTE_READ` per page with that page's `offset`, `page_bytes` and `next` and the same `note_sha256`; `MCP_NOTE_REFUSED reason=offset_out_of_range` and `reason=offset_inside_character`.

### AC-12 · A note that changes between pages is refused, never stitched

- **Verified by:** read page 1 of `big.txt`'s note by its file ID with `maxBytes: 1000000`; overwrite `big.txt` with `big2.txt`'s bytes; wait until `processing` by its file ID is final for the new content; ask page 2 at page 1's `next` with page 1's `note.contentId` as `noteContentId`; ask it again without `noteContentId`; ask page 2 by the former content ID with `noteContentId`. Because `big2.txt` has the same size and the same first 1,100,000 bytes, the new note's header differs from the old one's only in its source digest (of the same length) and its bytes up to past page 1's `next` are the same, so that offset is a character boundary of the new note too. In the tool's tests: a fake view whose note for one content ID changes between two calls (a reprocess).
- **Passes when:** with `noteContentId` by file ID the answer is `isError: true` and its message names the new note content ID (`sha256:` and the new row's `note_sha256`), its epoch and the new content ID, and says to start again from offset 0; without `noteContentId` the page is given and carries the new `contentId` and `note.contentId`, both different from page 1's, so a caller sees that it belongs to another note; by the former content ID the page is given and is the former note's (the content's note did not change). In the tests, the second call is refused as changed. (Had the overwrite changed bytes before `next`, the call without `noteContentId` could be refused as `offset_inside_character`: also not a stitch, but it would prove the offset rule, not this criterion; the fixture rules that out.)
- **Trace:** `MCP_NOTE_CHANGED` with `expected_note_sha256` = page 1's digest and `note_sha256` = the new one; `MCP_NOTE_READ` for the other two calls with their digests.

### AC-13 · `processing` answers what `POST /processing` answers for the same versions at the same moment

- **Verified by:** with every file of the stand final, `POST /processing` with `{ "versions": [{ fileId, contentId }, …] }` for all of them and `processing` with their file IDs, the two calls within one second, three times; and AC-8's pair with the pipeline disabled.
- **Passes when:** `pipeline` equals the route's; per version, `state`, `why` and `final` are equal, `running` is true exactly when the route's `running` is, and `note` is given exactly when the route's `note` is true, with `note.contentId` = `sha256:` and the route's `noteSha256`.
- **Trace:** the route's `PROCESSING_READ` and the tool's `MCP_PROCESSING_READ` have the same count per state.

### AC-14 · Neither tool writes anything

- **Verified by:** with every file final, 50 calls of `processing` (all files of the stand by file ID) and 50 of `read_note`: 25 by `a.txt`'s file ID (its one page) and 25 by `big.txt`'s file ID from offset 0 following `next` with the default `maxBytes` (its first 25 pages), with the counts below taken before and after.
- **Passes when:** the Lake's history has the same number of events; the pipeline's store has the same `max(seq)` in `events` and the same `items` rows; the blob directory has the same files.
- **Trace:** 100 operations of the function `McpPipeline`, none with an event of importance 10.

### AC-15 · The log follows every call by its operation ID and holds no note text, path or file name

- **Verified by:** the server's stderr after AC-1–AC-14 and AC-17.
- **Passes when:** every `operationId` answered, and every operation ID in a refusal's message, has at least one event of the function `McpPipeline` with it as `operation_id`, and every such event belongs to one call; no event of `McpPipeline` holds `QUOKKA-LANTERN-7`, any text of a note, the folder's path, a file name of the stand (`a.txt`, `big.txt`, `data.bin`, `u.md` …), `00000000-0000-0000-0000-000000000000` or `system:thing` (the IDs refused in AC-6).
- **Trace:** as stated.

### AC-16 · What worked before still works

- **Verified by:** `pnpm check` and `pnpm test` from the repository root; on the stand, `read_file` with `a.txt`'s file ID; `curl` to `/mcp` calling `read_note` with a foreign `Origin` header, and with a foreign `Host`.
- **Passes when:** both commands pass, `ProcessingRoutes.test.ts` and `ProcessingState.test.ts` unchanged; `read_file` answers as `docs/mcp-schema.md` says (the file's JSON, then its text); both `curl` calls get 403, as every MCP request does.
- **Trace:** none.

### AC-17 · A file uploaded in the app is answered by both tools as a watched one is

- **Verified by:** `POST /files?name=u.md` with `u.md`'s bytes as the body (the app's upload route, as `scenarios/check_uploads.mjs` drives it); `processing` with the file ID it answers, every second until final, and with `u.md`'s content ID; `read_note` with that file ID.
- **Passes when:** `list_objects` shows the file with `folderId: null` and `path: null`; `processing` by its file ID ends `ready_base`, `why: "model_not_configured"`, `final: true`, with `note.contentId` = `sha256:` and the row's `note_sha256` for `u.md`'s digest; by its content ID the version is listed with that file ID and `notHeld` is empty; `read_note` gives `found: true`, `fileId` = the upload's, one page equal to the store's note, whose SHA-256 is the note's digest.
- **Trace:** the host's `HANDOFF_ENQUEUED` (origin `upload`) and `SUBMITTED` for the digest before the tool's last `MCP_PROCESSING_CHANGED to=ready_base` with `file_id` = the upload's ID; `OUTCOME` for the digest somewhere in the run's log (as in AC-2); `MCP_NOTE_READ` with that file ID.

### Tests the Implementer adds

Behaviour, not count. In `apps/server/src/McpPipeline.test.ts`, over the MCP endpoint as `Mcp.test.ts` speaks to it, with the server's copy of the Lake holding files made by the file operations, a fake `PipelineView` as in `ProcessingRoutes.test.ts`, a test clock and the log captured:
- `processing`: order, duplicates, both lists together, a content in several files ordered by file ID with one in the trash and one uploaded (a file with no folder), `notHeld`; the refusals and failures of AC-6 and the malformed calls of AC-7; every mapping line answering as `ProcessingRoutes` does on the same fake (AC-3 b); the 60-second rule and its stale mark on the test clock given to the tool's layer; `note` and `stages` given and withheld as stated; a pipeline not ready; the events and their fields, and no file ID in an event for an ID that names no file.
- `read_note`: no `structuredContent` and its two items; pages over a note with 2-, 3- and 4-byte characters at the cut, for several `maxBytes`, joined and checked by digest; both offset refusals; a note that changes between two calls (AC-12); `found: false` for no note, `pipeline_unavailable` and a code that passes; `isError` for `note_digest_mismatch`, `invalid_response` and an error thrown inside the tool; by file ID the current version's note, an uploaded file's included; `state`, `why`, `final` equal to `GET /notes`'s on the same fake; a third call waiting while two hold a note; no note text in any event.
- `Mcp.test.ts`: both tools in the lists of read tools and repeatable tools; a fake `PipelineView` given where `McpRoutes` is built.

## Scope of change

May change:
- New: `apps/server/src/McpPipeline.ts` (the toolkit with `processing` and its handlers; `read_note` registered on the MCP server as `read_file` is) and `apps/server/src/McpPipeline.test.ts`.
- `apps/server/src/Mcp.ts`: `McpRoutes` adds the new toolkit and `read_note` to its tools; `instructions` as above; the file's head comment.
- `apps/server/src/Mcp.test.ts`: the tool lists, and a fake `PipelineView` where `McpRoutes` is built. `apps/server/src/WebApp.test.ts`: a fake `PipelineView` where it builds `McpRoutes` (needed for the types; never called).
- `docs/mcp-schema.md`: the opening paragraph (the tools read and change the Lake, and two of them read the pipeline's processing and notes, which are outside it); a row for each tool in "Tools"; a section on processing and notes (inputs, answers, pages, the change rule, failures, what stays when the note's storage moves, why there is no feed); `read_note` beside `read_file` in "Success, refusals and malformed input"; both in "Repeating a call"; "Current limits": the bullet on earlier versions (`read_note` by content ID reads an earlier version's note, while no tool reads its bytes or lists a file's versions), and new bullets (the note is outside the Lake; a page reads the whole note; no feed).
- `docs/architecture.md`: one line of the diagram (the two tools reach the pipeline's view); the paragraph on MCP's descriptions (about line 51: `read_note` is registered apart, as `read_file` is); the first paragraph of "Files on the server" (about line 57: "MCP access to the pipeline remain open" is no longer true); the `apps/server` sentence of "Tests"; the limit "an agent over MCP not at all" (about line 302).

Written with this specification: [DEC-061](../decisions/DEC-061-mcp-reads-notes-by-content-in-byte-pages-without-the-feed.md).

Must not change: `apps/server/src/main.ts` (if the compiler shows that `PipelineView` does not reach `McpRoutes`, the one provide line is the change, recorded under `Deviations:`); `PipelineView.ts`, `PipelineViewLive.ts`, `Pipeline*.ts`, `ProcessingState.ts`, `ProcessingRoutes.ts` (only imported: `processingOf`, `processingOfNote` and `states`; `memory` and `staleAfter`); `ReadFile.ts`; `packages/lake`; the web app; everything in `apps/mdfy-pipeline` other than this file and DEC-061; the dependency set (no `pnpm add`, no lock change).

Must keep working: every existing MCP tool and its tests, `read_file` included; `POST /processing` and `GET /notes` and their tests; the e2e tests; `pnpm check` and `pnpm test`.

To tell the shared-pipeline session: the tools read `PipelineView.states`, `PipelineView.note` and `availability`, and import `ProcessingState.ts`'s and `ProcessingRoutes.ts`'s exports named above, so a change of those names or meanings reaches the MCP tools; the module's `AGENTS.md` sentence on who reads the pipeline through `PipelineView` may name the MCP tools (their file).

## Open questions

- [non-blocking] The default page of 32,000 bytes assumes Claude Code passes about 25,000 tokens of one answer to its model; not measured here. If a live read in Claude Code shows a page cut, the default goes down: a constant and two descriptions, no change of the contract.
- [non-blocking] The 60-second memory is the tool's own, not shared with the route's, so the two readers can differ for a version the service does not know yet (lines 8–9). Recommendation: keep apart, which leaves `ProcessingRoutes.ts` and its traces as accepted; share it (a small move of `memory()` into a service both take) if agents and the page are seen to disagree.
- [non-blocking] Every page reads the whole note. A short-lived cache by note content ID would make long reads cheaper. Recommendation: not now; measure first.
- [non-blocking] `processing` answers a file's current version by file ID and the current holders by content ID; an earlier version's state, which the page asks as `{ fileId, contentId }`, is left out (its note is read by content ID). Recommendation: add when a caller needs it.
- [non-blocking] The "new note" signal for R-07 is not specified here: one record per verified final note `{ fileId, contentId, noteContentId, epoch }`, fixed with the note's home (the owner's open choice at the product level).

Read on 2026-11-30 by one Verifier; corrected by 12 findings (2 blocking).

## Amendment of 2026-12-15: the pipeline's tools gain one that acts ([SPEC-114](SPEC-114-enrich-again-from-the-stored-base.md))

- `processing`'s `VersionAnswer` gains `enrichAgain` (boolean, present only when true).
- The tool `enrich_again` is added: `{ fileId, contentId }`, hints `readOnly: false`, `destructive: false`,
  `idempotent: false`, `openWorld: true`. It starts one description of the file's current version from its stored base, is
  off unless the workspace's models file sets `mcp_enrich_again`, and is counted against a daily limit for agents. The
  statement that the pipeline's tools only read is replaced by this one for that tool; `processing` and `read_note` are
  unchanged.

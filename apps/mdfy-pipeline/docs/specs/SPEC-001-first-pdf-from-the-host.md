---
id: SPEC-001
title: Knowledge OS reads Markdown from its first local PDF
roadmap: R-01
status: ready
created: 2026-11-20
updated: 2026-11-20
---

## What we build

Start Knowledge OS with `pnpm start`. Its server starts the bundled Python worker service, submits the absolute path of a host-managed PDF version on the shared filesystem, follows progress over authenticated loopback HTTP and reads Markdown with its YAML header. The first fixture is a fictional, unencrypted PDF with selectable text. No model is configured.

The host's version has a `contentId`. Resolve it through `BlobStore.pathOf(contentId)` in `apps/server/src/BlobStore.ts`, as the existing content route does. Submit this absolute, extensionless path directly. Identify the PDF from its bytes. The host verifies the returned digest against its version before using the result. A filename, a download URL or an additional intake copy cannot supply that identity.

## Acceptance criteria

### AC-1 · Read the host version in place

- **Verified by:** Run the reader on an extensionless fixture containing a known sentence and on a damaged PDF. Account for every filesystem write by the reader and its descendants, including temporary, cloned, linked and deleted files. Use a filesystem trace, or an isolated run with enforced write boundaries and instrumented I/O covering all permitted writes. Verify the bytes consumed through the stable source descriptor or stream against the host version digest. In a separate run replace the source with a different fixture at the read boundary.
- **Passes when:** The valid result has the expected sentence and a YAML header identifying the PDF and its SHA-256. The input stays at the same path with unchanged bytes. Every write is accounted for as processing metadata, events or Markdown. No intake copy exists even temporarily, and the parser consumes the verified source bytes. Damaged input gives a reason, and bytes that change while being read never produce a successful result for the original digest.
- **Trace:** The conversion outcome identifies the item digest, reader and success or reason. Logs omit the source text and token.

### AC-2 · Observe one worker and reprocess one item over HTTP

- **Verified by:** Submit the path twice with `POST /v1/notes`. Use zero wait, then poll `GET /v1/notes/{ref}` with bounded waits. Read `GET /v1/status` and `GET /v1/changes`. Call `POST /v1/notes/{ref}/again` and poll to finality. Repeat with separate fixtures after removing the source, replacing its bytes, and denying read permission to the service account (confirm that account cannot open it). With valid credentials send separate requests with a foreign Host and a foreign Origin. With a valid Host and no Origin send a request without the token.
- **Passes when:** The same bytes resolve to one item. Status lists one worker. Submission can return before completion. On the successful run, `final` is true, conversion is done and the result contains Markdown. Reprocessing reads the host path again and yields an epoch above `again.from` with earlier events still readable. A missing, unreadable or changed source gives a reason and no stale success. The service binds to IPv4 loopback, returns HTTP 403 for each foreign Host or Origin probe, and refuses the missing token with HTTP 401.
- **Trace:** The numbered feed contains receipt, paired conversion events (`step_started` and `step_finished` linked by `unit`) and the recorded restart. A queued request gains a durable record when the worker takes it.

### AC-3 · Exercise the bundled host through its normal startup and version handling

- **Verified by:** Start an isolated host with `pnpm start`, place the fictional PDF in a watched folder, then replace it with a distinct fictional PDF at the same placement and wait for the next pass. The proposed integration automatically submits after a successful PDF version registration in the existing FolderWatch change loop (apps/server/src/FolderWatch.ts, Record → Files.record or NewVersion → Files.newVersion). Observe the host process consuming both results. Then have the independent scenario invoke the production host client’s reprocessing operation on the already accepted first digest. The client calls `again` explicitly and polls to finality. Version registration triggers submission only. Stop the host.
- **Passes when:** The server starts the service, consumes its ready address, submits the exact path resolved for that version and receives the expected header and sentence. No file bytes cross the submission interface. After reprocessing, the host receives Markdown for the first version, with its original digest and body, and an `epoch` greater than `again.from`. The source requires no rename or extension. The host closes its child on shutdown. Host checks and tests pass.
- **Trace:** Add a host-side completion log after the caller reads the change feed, parses the returned YAML header, checks its digest against the host version and hashes the actual UTF-8 Markdown body. Emit the source digest, body digest and observed conversion unit ID. The verifier independently compares the body digest to the known fixture body and the unit to the feed for that item, for both versions and for the explicit reprocessing of the first. Capture the old and new epochs observed by the host client. Retain startup and shutdown evidence. The log contains no Markdown text or credential.

## Scope of change

1. Adapt the donor's text-layer PDF reader (`src/memory_os/converters/pdf_text.py`) and note rendering to a read-only source and a guarded failure. Detect the format by content and verify the digest of the bytes consumed, including after a queued wait.
2. Connect conversion to one worker, durable events and the HTTP operations above. Use the wait, finality, token and epoch rules in the design. After a server interruption, look up the hash and resubmit a lost request on 404, checking the new digest. An unchanged epoch permits retrying a lost reprocessing request.
3. Wire the scoped child and host caller into `apps/server/src/main.ts`, using the version from the existing watched-file flow. Run the host acceptance scenario with isolated host and pipeline state.

The first slice covers the HTTP operations exercised here. MCP, full contract parity, recognition of scanned pages, enrichment, other formats and user interface changes are outside this slice. The host remains responsible for source versions under DEC-002.

## Open questions

2026-11-20 — Independently read and corrected for two findings. The criteria now identify the host trigger and evidence of consumption for both versions, trace temporary file activity, and exercise access refusals and unreadable input.

2026-11-20 — Checked the amended AC-1 and AC-3. Either filesystem observation method accounts for every permitted write. The host client explicitly reprocesses the first version after the second arrives and verifies its digest, Markdown and new epoch.

---
id: DEC-050
title: The web app reads processing states and notes from the pipeline through the server, not from Lake events or a store of the server's own
status: accepted
date: 2026-11-24
decided_by: architect
---

## Context

[SPEC-050](../specs/SPEC-050-show-processing-and-the-note-in-the-web-app.md) has the folder page show each file's processing state and the file page show the note of the version it shows, for a demonstration on 2026-11-29. Checked in the code on 2026-11-24 (`main` at `6678870`):

- The pipeline's durable record of every version it received, its stage states and its current note is the service's SQLite (`door.sqlite3` under the host data directory), reachable only through the service's HTTP interface, whose origin and token only the host's pipeline layer knows (`apps/server/src/Pipeline.ts`).
- The host's queue of versions not yet handed over lives in memory (`PipelineQueue.ts`); the hand-off predicate (text, media, `%PDF-`) is applied there and in `FolderWatch.ts`. Both are the shared-pipeline session's code.
- The browser holds its own copy of the Lake and reads it through live queries; the server's copy syncs with it. A file version's content ID is `sha256:<digest>`, the pipeline's key.
- Where the note lives for good (in the Lake as an object or property, as files beside the original, or in the pipeline) is an open choice of the owner. The Lake's schema and events are not to change for this run.

Criteria: no change to `packages/lake` or the Lake's events; survives a server restart; the note shown belongs to the version shown; a folder of 10,000 files costs bounded work per refresh; the page's source of the note can change later without rewriting the page; nothing that could disagree with the pipeline's own record is added; the hand-off predicate and the host queue are not copied into our code.

This record decides where states and notes are read from. The shape of the service between the pipeline layer and our route is that session's (`PipelineView`, their [SPEC-030](../specs/SPEC-030-a-pipeline-view-for-other-server-code.md)), built from the facts SPEC-050 lists; options A and A′ below differ only in how much of the reading it does.

## Options

**A. Served from the pipeline through the server, with the host's view in the layer's service (chosen).** Two server routes (`POST /processing`, `GET /notes/<content ID>`) read `PipelineView` (SPEC-050 N1–N3) on demand: availability, each version's host view (not handed over, held, given, unknown) with the service's state without the note body, and one note. The browser polls only for the rows it draws.
- Costs: the page needs the server and a running pipeline to show states and notes (a down pipeline is shown as such; known terminal states stay shown; the rest of the page works); the other session builds a richer service than a client; per refresh, requests for the drawn rows only.
- Nothing new to keep consistent: the pipeline's SQLite stays the only record, so a restart loses nothing.

**A′. Served through the server, the layer exposing only a read-only client (cheaper variant of A).** The layer hands out a client of the service (`lookup` by digest and the note, origin and token kept inside it); our route does the rest: it resolves placements, applies the predicate, reads the host queue's memory, decodes `workers`, drops note bodies.
- Costs to the other session: less (a client is nearly there today). Costs to us: the hand-off predicate copied a third time, or the queue's private state and the `%PDF-` check exported piecemeal; a mapping that drifts when the host's rules change (the formats session's planned host table); note bodies of up to 16 MiB parsed by our route for every non-final row on every poll until their T-040.
- Lost: it puts the host's own rules in two owners' code, which the criteria rule out, and the cost bound of polling would rest on our cache instead of on the layer that knows the service.

**B. Written into Lake events.** The host writes a processing state, and the note, as Lake changes (a property of the file, or a note object per version).
- Costs: a schema and event change in `packages/lake`, which the owner has kept open; every state change of every file becomes a synced event on every device (a folder of 10,000 files gives tens of thousands of events per pass); notes up to 16 MiB in the Lake's history, forever; two records of the same state that can disagree after a crash between the pipeline's write and the Lake's.
- Lost: it decides the owner's open question by the back door, and it is the most expensive to undo (events are history).

**C. A server-side store of its own.** The server mirrors states and notes into its own SQLite (or files) from the pipeline's feed.
- Costs: a new store, its schema and migration, a follower of the feed with a cursor, and a recovery when the mirror falls behind; a second copy of notes on disk.
- Lost: it adds a store that must be kept consistent with the pipeline's for no gain the owner asked for; when T-040 brings a list request, A costs one request per refresh anyway.

**D. The browser calls the pipeline directly.**
- Costs: the pipeline's address and bearer token would go to the browser; the service accepts only `Host` 127.0.0.1/localhost, so another device could not reach it; the host's own queue (versions not yet handed over) and the hand-off predicate are invisible from the service, so "not supported" and "waiting to be handed over" could not be shown.
- Lost: it breaks the trust boundary and cannot show two of the required states.

## Decision

A. The server serves states and notes, read from the pipeline layer's `PipelineView` on request; nothing about processing is written to the Lake, to a store of the server's own, or to the browser's storage. The host's rules stay in the layer that applies them. The page reads the note only through `noteOf` in `apps/web/src/noteSource.ts`, whose one implementation for this run asks the server. The shared-pipeline session has adopted N1–N3 as its service on 2026-11-24; the decision does not depend on that service's exact names.

## Consequences

- States and notes survive a server restart because the pipeline's SQLite keeps them; between the server's start and the pipeline's readiness a freshly loaded page says "Pipeline starting" instead of showing states.
- Another device sees states and notes only through the server (as it sees file bytes through `/content`, under `ALLOWED_HOST`), not from its synced Lake; offline, the panel says the server can't be reached.
- An agent over MCP does not see notes yet; that waits for the owner's choice of where the note lives.
- When the owner chooses where the note lives: if in the Lake, `noteSource.ts` gets an implementation that reads it by a live query and the panel stays; `GET /notes` may then go. If it stays in the pipeline, nothing changes. The processing column keeps its route either way, since states are the pipeline's.
- When T-040 lands, the pipeline layer answers N2 with one service request instead of one per non-final version; our route and page do not change.
- Our route depends on the pipeline layer's service, which our route imports and our tests replace with a fake.
- What becomes harder: a list of all files by state across the whole Lake (a query the browser could run on Lake data) needs a server request instead.

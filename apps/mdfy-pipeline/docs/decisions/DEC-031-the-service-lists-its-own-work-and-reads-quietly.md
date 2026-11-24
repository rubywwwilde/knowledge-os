---
id: DEC-031
title: The service lists its own items, queue and per-item log in body-less read routes, answers marked reads without logging, and the host's view passes them through one request at a time
status: accepted
date: 2026-11-25
decided_by: architect
---

## Context

A status screen and an API must show every file the pipeline knows, its stage, whether it is waiting or running, what is queued and in what order, its failures and crashes ([T-040](../../tasks/active/T-040-show-every-file-and-stage-of-the-pipeline-to-a-status-screen.md), [SPEC-031](../specs/SPEC-031-a-status-screen-sees-every-item-queue-and-log.md)). Checked on 2026-11-25: the service has five routes and none lists (`door_http.py:24-30`); its in-memory queue (`door.py`, `Door.queue`) leaves no event until take-in; the only per-version read sends the whole note; every request logs six lines (SPEC-030, "Not obtainable this week"); the view built from SPEC-030 reads item by item and keeps finals in a map (DEC-030).

## Options

Criteria: one request per screen refresh; no note bodies; waiting told from running; crashes told from failures; no state outside the service's SQLite and the Lake (DEC-024); quiet polling; ready by 2026-11-27.

**A. The host reconstructs everything from the event feed.** No Python change. But the feed has no in-memory queue, no position, no `workers`, and the host would keep a second model of every item that can drift from the service's. Lost: it cannot show the service's queue at all.

**B. The service answers read routes over its own state (chosen).** `GET /v1/items` (all items, paginated, no bodies), `POST /v1/items/lookup` (up to 200 digests), `GET /v1/queue` (the work in the worker's own order), `GET /v1/notes/{ref}/log` (one item's events and units). Each is computed under the Door's lock from the same SQLite and queue the worker uses, so it cannot disagree with them. Costs a Python change and its tests; the contract stays `memory-os-door/2` because every route and field is additive.

**C. Push events from the service to the host (a stream).** Lowest latency, but a new long-lived channel, reconnection and replay rules; not buildable by 2026-11-27 and not needed at a 2-second refresh.

For quiet reads: (i) a host-side relay filter cannot know which relayed lines belong to its reads (SPEC-030); (ii) the service can hold a marked request's log lines and drop them when the request succeeds (chosen): exact, and a failure still logs everything; (iii) lowering the importance of all read lines would hide the observer's diagnostics too.

## Decision

B with (ii). The service is the one place that knows its items, queue and units; it answers them without bodies; a request marked quiet (`X-Log: failures`) on a read-only route writes no log line unless it fails, and then writes every line it held. The host's view passes these through, one request per call, and its finals map from DEC-030 goes: with body-less batch reads there is nothing left to save.

## Consequences

- DEC-030's cache and its exactness rules are retired for `states`; the admission counter and the pass counters stay, because `not_offered` still needs them.
- The service owns how "waiting", "running", "lost" and "stopped" are told apart; the host maps but never infers them.
- Each new route is part of the HTTP contract of SPEC-002 and is tested on the service's own suite; the host decodes it with Schemas under SPEC-013's closed sets.
- A future push channel (option C) can be added beside these routes without changing them.
- The owner decided who reads the status from outside (OWNER.md Q-044, 2026-11-25, translated): "Screen plus MCP." The screen uses the app's routes over `PipelineView`; agents get MCP tools over the same methods (T-006); no third HTTP API is built.
- The service, not the host, tells a submission being taken in (`taking_in`) from one still queued, so a label never steps back while a large file is hashed.

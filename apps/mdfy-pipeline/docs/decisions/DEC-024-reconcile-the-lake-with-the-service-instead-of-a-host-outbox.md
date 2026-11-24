---
id: DEC-024
title: No watched version is lost because the host submits at once and reconciles the Lake's current versions with the service at every worker start, not because it keeps an outbox of its own
status: accepted
date: 2026-11-24
decided_by: architect
---

## Context

Two pre-push reviews of the module's commits found that a watched version can be left unconverted for good ([T-032](../../tasks/done/T-032-the-hand-off-loses-no-file-and-never-blocks-the-folder.md), [SPEC-021](../specs/SPEC-021-the-hand-off-loses-no-version-and-never-blocks-the-folder.md)). Checked in the code on 2026-11-24:

- the folder watch offers a version once, inside the loop that commits the pass's Lake changes (`apps/server/src/FolderWatch.ts:218-241`), and the offer's result is discarded (`apps/server/src/Pipeline.ts:51`);
- the host keeps the offer in memory, submits it only while fewer than four observations are open (`PipelineQueue.ts:131`), starts its deadline at admission (`:190-193`) and drops a waiting offer whose deadline passes (`:251-258`);
- a pass interrupted while waiting rejects the offer `watch_interrupted` (`:216`, `:230`);
- when the child exits, the queue is closed for the life of the server process (`Pipeline.ts:33`, `PipelineQueue.ts:318-329`);
- the service keeps a submission in memory until its worker takes it in (`door.py:109`, `:512-607`); only the receipt is durable. Take-in runs before any conversion unit (`door.py:474-480`), so that window lasts one hashing of the file.

Two things are already durable and already say what must be converted: the Lake knows the current version of every file of every watched folder, and the service's SQLite knows every version it received and where each stands. What is lost today lives only in memory between them.

Criteria for the choice, from the task: a version is never lost by a slow queue, a worker exit, a host restart or an interrupted pass; registration never waits; the design adds as little state as possible that can disagree with the Lake; a test and a live check can show it.

## Options

**A. A durable outbox in the server's own SQLite.** The pass writes a pending hand-off row for each started version; the dispatcher deletes the row when the service has a receipt.
- Costs: a new database or table with its schema and migration; a second write beside each Lake commit, in another database, so a crash between the two either loses the row (and a reconciliation is needed anyway) or keeps a row for a version the Lake has since replaced; removal needs the receipt, which for media arrives later and asynchronously; two records of "what is current" that can disagree.
- Lost: it adds a store that must be kept consistent with the Lake and still needs a recovery pass for the crash window.

**B. Submit at once; reconcile from the Lake at every worker start (chosen).** The pass hands a version to an in-memory intake right after its commit, without waiting. The dispatcher submits from the intake at once and retries a retryable refusal until the service accepts it. Each time the worker becomes ready — first start, restart after an exit, start of a new server run — the host reads every current version of every file in the folders it watches and asks the service about each one: unknown versions are submitted, versions not yet final are observed, final ones are counted.
- Costs: one lookup per current version at each worker start (a loopback request each; thousands of files take seconds, in the background); the in-memory intake must not drop entries while the worker runs (it overflows only past a bound, and an overflow triggers a reconciliation when the intake drains).
- Cannot cover: a folder that is no longer watched. Its versions are not converted; that is the meaning of removing the folder.

**C. Periodic full reconciliation without an intake.** The host polls the Lake every few minutes and submits what the service lacks.
- Costs: every new file waits up to one period; the full scan runs all the time, not only when something could have been lost.
- Lost: latency and constant cost, for no case that B does not cover.

**D. The service reads the Lake or the blob store itself.** 
- Lost: the module would learn the host's storage model, against the boundary set in [DEC-002](DEC-002-read-host-files-in-place.md) (the host hands the module a path; the module knows nothing of the Lake).

## Decision

Option B. The Lake stays the single record of what is current and the service's SQLite the single record of what was received and converted; the host keeps only an in-memory intake and its observations, and everything in memory is rebuilt from those two stores at every worker start. A crash anywhere loses nothing that the next worker start cannot find again, and there is no third store to keep consistent.

Two rules follow and are part of the decision:
- The host's time limit for a version is no longer a limit on waiting but an observation bound. It runs from the moment the host sees the first unit start of that version's epoch in the item feed, with one value per lane of [SPEC-013](../specs/SPEC-013-one-registration-per-format.md) (media and every `again`/`recover` 55 minutes, unchanged; documents with a model role 42 minutes; documents without one 120 s). A limit that passes ends the host's observation and its log line; it never cancels the service's work and never drops the version.
- The child is restarted with backoff after every exit or failed start, instead of the queue being closed for the process lifetime.
- Reconciliation looks every version up by digest before it submits anything, recordings included: a lookup never hashes, while a media submission is hashed whole at take-in (up to 120 s). An existing item is observed from its lookup.

## Consequences

- Every worker start costs one lookup per current version in the watched folders. If a Lake of very many files makes that slow, a batch lookup in the service is the next step, not an outbox.
- The host keeps no record of its own; deleting nothing of the host's can lose a conversion, and the server's data directory gains no new file.
- Only current versions are reconciled. A version still in the host's intake is submitted and converted even if the Lake has since replaced it; one that was superseded and also dropped from memory by a crash or a child exit is not converted. A version is "lost" only if it is current and the service has no item for it after a worker start; that is what the acceptance checks.
- With no host record, the host cannot know from storage which final versions it already reported. Reconciliation therefore reports a final version it finds only when it owes one: this server process handled it and has not reported that epoch, or the epoch became final after the current worker started (the service's `started_at`). A failure the service settles before the host can look (a unit given up at the worker's start) still reaches the host log, and a host start does not repeat the outcomes of earlier runs. A version that became final in an earlier run but was never reported there (its observer had not reached it when the host stopped) is not reported again; the relayed service trace of that run carries its result.
- Diagnostics paths (`again`, `recover`, `recoverWatch`) gain a real caller: reconciliation follows `recoverWatch`'s lookup table, except that a media digest is looked up before it is submitted.
- The behaviour of SPEC-003 that this replaces (unavailable until the next host start; 16 waiting positions and a suspended pass; no replay of earlier versions) is listed in [SPEC-021](../specs/SPEC-021-the-hand-off-loses-no-version-and-never-blocks-the-folder.md), and SPEC-003 points there.
- Rewriting the host adapter in Effect's style (child process, HTTP client, Schema parsing) remains a separate task; this decision does not depend on it.

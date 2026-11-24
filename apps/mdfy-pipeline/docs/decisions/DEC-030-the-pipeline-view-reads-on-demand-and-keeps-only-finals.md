---
id: DEC-030
title: The pipeline view answers from host memory and on-demand service reads, keeps only final summaries, and drops one when the host itself asks the service about that content
status: accepted
date: 2026-11-24
decided_by: architect
---

## Context

Other server code — first the application's processing column and note panel — needs, for up to 200 versions at a time and every 2 seconds per open tab, what the host and the service know about each version, without note bodies, plus one version's note on demand ([T-041](../../tasks/active/T-041-give-other-server-code-a-pipeline-service.md), [SPEC-030](../specs/SPEC-030-a-pipeline-view-for-other-server-code.md)). It must be usable on 2026-11-26, so the Python service does not change: the only read it offers per version is `GET /v1/notes/{sha256}`, which always sends the whole note (up to 16 MiB). The consumer's bounds: at most 8 service requests at once; a version the service has answered final costs no later service request in the same server process unless a reprocess was asked; nothing written; successful reads not logged by the host.

Checked in the code on 2026-11-24 (`6678870`): the host holds the service's only token (`PipelineProcess.ts`), so every change to an item's state starts either in the service's worker (which moves only items that are not final) or in a request from the host's queue (submission, `again`, `recover`), all admitted through `PipelineQueue.ts` `admit`. A final item can leave its final state only through such a request: a submission of the same content (which can promote an `unknown` item or make it briefly non-final), or a restart.

## Options

Criteria: no Python change this week; the consumer's cost bounds; no stored state that can disagree with the Lake or the service (DEC-024); a later batch read (T-040) can replace the mechanism without changing what callers see.

**A. Read every asked version from the service on every call.** Simplest. Costs up to 200 requests and 200 note bodies per call per tab; breaks the "final costs nothing later" bound. Lost on cost.

**B. Keep a summary of a final answer by digest, only when the host had nothing in flight for that digest during the read; drop it when the host's queue admits any request for that digest (chosen).** Exact, because the host is the only caller that can make a final item change, and every such change starts with an admission: a summary is kept only if neither lane (`digest`, `digest:media`) has a job and the per-digest admission counter is unchanged, both checked before the request and after the answer, and any later admission drops it. Dropping on admission alone is not enough: the service still answers the old final epoch while an `again` is held or submitting, and a read in flight when the admission ran would store the old final after the drop. Costs a small in-memory map (no bodies) and one counter per digest. Non-final versions are read each call, which is what changes anyway.

**C. Follow the service's global event feed and drop cached summaries for items with new events.** Also exact, and would allow caching non-final items too. Costs a walk of the whole feed once per server process to find its head (the service reports no head), one feed read per call, and one more service log line per poll; the feed's events name items, not digests, so a first read per digest is still needed. Lost: more requests and more service log lines than B for no gain the consumer needs this week; it is the natural mechanism for T-040's feed.

**D. Add a body-less batch read to the service now.** The best end state (one request per call), but a Python and contract change that cannot be built, reviewed and checked by 2026-11-26. Left to T-040.

## Decision

Option B. The view answers what the host knows from memory (its availability, its queue, what it has known and dropped, the hand-off predicate on the Lake's placement), reads the service only for versions that are `given` or `held submitting` and not kept final, at most 8 at a time, and keeps for each digest only the summary of a final answer read with nothing in flight, never a body. The queue tells the view every digest it admits, and the view drops that digest's summary at once. Nothing is written anywhere; a server restart starts with an empty map.

## Consequences

- The view must never admit, submit, mark handled or reported, or log an outcome: it is a reader beside the queue, not a client of it.
- The predicate that decides whether a placement is handed over lives in one function used by the folder watch, reconciliation and the view; SPEC-013's slice 5 replaces that one function with its format table.
- Each service read still produces six of the service's own lines in the server log (`REQUEST_RECEIVED` through `REPLIED`): only a module change can silence them (T-040).
- A candidate the host has let go before the service had it is shown as `dropped` from the queue's in-memory records, without a service request; a candidate no process offered is established `not_offered` by one read and then remembered in the view's memory, and only when no folder pass was in its hand-off step during that read (two in-memory pass counters the folder watch keeps), because the Lake copy shows a committed version a moment before its pass enqueues it and gives no commit time to tell them apart; every other candidate is `given`, and the service's answer is the authority, so finals survive a server restart in the view; removing those drops is [T-045](../../tasks/backlog/T-045-a-candidate-the-host-drops-is-handed-off-again.md).
- When T-040 adds a batch read or follows the feed, it replaces the map behind the same service methods; callers do not change.
- The kept finals are exact only while no process other than this host changes the service's store: a kept final goes stale if some other client sends `again` to the service, since the host's admission counter cannot see it.
- A version a folder pass has committed to the Lake but not yet enqueued reads `given` with `known: false`, never `dropped not_offered`, because the view reads the folder watch's two pass counters before and after the 404 and answers `not_offered` only when they show no pass in its hand-off step; without them it could read `dropped not_offered` for one call.
- The queue's admission counts and drop records, and the view's prefix and `not_offered` verdicts, keep the newest 100,000 digests; after 100,000 newer digests an evicted admission count reads as 0, so a very old digest could be answered `not_offered`, but only if it is also not held, the worker's reconciliation has finished and the service answers 404, which is then true.

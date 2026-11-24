---
id: SPEC-031
title: A status screen sees every item, the queue in order, each item's log and its failures and crashes, through quiet body-less reads and the pipeline view
roadmap: R-05
status: ready
created: 2026-11-25
updated: 2026-11-25
---

Task: [T-040](../../tasks/active/T-040-show-every-file-and-stage-of-the-pipeline-to-a-status-screen.md). Decision: [DEC-031](../decisions/DEC-031-the-service-lists-its-own-work-and-reads-quietly.md). Builds on [SPEC-030](SPEC-030-a-pipeline-view-for-other-server-code.md) (the view `PipelineView`) and [SPEC-021](SPEC-021-the-hand-off-loses-no-version-and-never-blocks-the-folder.md) (hand-off, restart, reconciliation, reporting). Owner's direction (relayed, his words): «необходимо, естественно, отображать статус и иметь возможность отдавать его по API. Статус обработки файлов и на каком этапе каждый файл сейчас находится. … Ошибки, падения тоже отображать.» Target: usable 2026-11-27. Paths are relative to the repository root; `MOD` is `apps/mdfy-pipeline`.

## What the code offers now (checked 2026-11-25, working tree over `6678870` with SPEC-030 built)

- The service has five routes (`door_http.py:24-30`): submit, read, again, changes, status. None lists items; `status` gives only counts. A queued submission or restart lives in `Door.queue` in memory and leaves no event until take-in. The worker takes `Door.queue` first, then `store.due()` by receipt (`door.py` `_work`), so that is the order of the work.
- Waiting and running are told apart only by `workers[0]` (`door.py` `_runtime`). A unit's end is an event (`step_finished`); a requested stop marks its `attempts` row `released` (schema 5, `door_store.py:118-126`); a unit whose process died has a `step_started` and an unreleased attempt and nothing else.
- A PDF converted with no text role stays `final` with `describe` `waiting / not_described` and top-level `state: "waiting"` (`door.py` `_note`: `describe` is `NULL`), while text and media in the same case end `skipped / model_not_configured`.
- Every request writes six log lines (`REQUEST_RECEIVED`, `LOOPBACK_ACCEPTED`, `AUTHORIZED`, `ROUTE_SELECTED`, the route's own line, `REPLIED`), relayed into the server log.
- `PipelineView` (`apps/server/src/PipelineView.ts`) offers `availability`, `states`, `note`; `states` reads item by item and keeps finals (DEC-030). Reprocess and recovery are reachable only on the diagnostics channel (`Pipeline.ts`, driver). The supervisor keeps its phase but no history.
- The application's own routes (`POST /processing`, `GET /notes/<content ID>`, not part of this change) call `PipelineView`; this specification does not change them.

## What we build

### A. Service: four body-less read routes (contract stays `memory-os-door/2`, all additive)

Every row below describes one item without its note body; the same row shape is used by all four routes:

```
Row = {
  item_id, sha256, kind, epoch, received_at, final,
  state, stage, reason,                       # as GET /v1/notes/{ref} defines them
  stages: { convert: {state, reason?, model?, at?, since?, pages?}, describe: {state, reason?, model?, at?, since?} },
  activity: "queued" | "taking_in" | "waiting" | "running" | "idle",
  running: "convert" | "describe" | null,     # the step the worker is in for this item now
  position: int | null,                       # 1-based place in the worker's order; null unless activity is queued or waiting
  attempts: { convert: int, describe: int },  # counted attempts of the current epoch (SPEC-021 D)
  lost: int,                                  # units of this item whose process died: started, not finished, not released, not running now
  note: { sha256, bytes } | null,
  previous_note: { epoch, sha256 } | null     # SPEC-021 E, without its body
}
```

- `activity`: `queued` for a submission still in `Door.queue` (no item yet: `item_id`, `kind`, `received_at` are `null`, `epoch` 0); `taking_in` for the one submission the worker has taken out of `Door.queue` and is hashing, from that moment (`door.py:575`) until its receipt or refusal (up to 120 s for media; no item yet, or the existing item when the digest is known); `waiting` when the item has a step due and is not running, or a restart of it is in `Door.queue`; `running` while the worker's current unit is this item's; `idle` when nothing is due (the item is final). A version's label moves only forward along `queued` → `taking_in` → `waiting` → `running` → `idle`, except that a new epoch (a restart) starts again at `waiting`. The Door records the entry it takes in (digest, hint, submission ID) under its condition before it releases the condition to hash, and clears it with the receipt or the refusal.
- `position`: the worker's order — entries of `Door.queue` first in their order, then due items by receipt — counting from 1; the running unit and the submission being taken in are not counted (they are the head of the work, `position: null`). It is computed under the Door's lock with the rest of the row.
- **`GET /v1/items?after=<receipt>&limit=<1..1000>`** (default 200): every item in receipt order after the cursor, then `next` (the last receipt sent) and `more`. The first page (`after` absent or 0) also carries `queued`: first the submission being taken in (activity `taking_in`), then the rows of submissions in `Door.queue` (activity `queued`), in queue order. Every page carries `worker` (`workers[0]`), `head` (the feed's head) and `counts`: `items` (rows with an item), `queued` (submissions without an item, the one being taken in included), `waiting`, `running` and `idle` (items by `activity`), `final` (items with `final: true`), `failed` (final items whose top-level `state` is `failed`: a convert `failed` or `unsupported`, or a description `failed`).
- **`POST /v1/items/lookup`** with `{"sha256": [1..200 digests]}`: one row per asked digest, in the asked order: the item's row, a `queued` or `taking_in` row for a digest that is pending (`Door.pending_digests`: in `Door.queue` or being taken in), or `null` when the service knows none of these; a digest whose last take-in was refused answers `{refused: code}` (the retained refusal of `door.py`).
- **`GET /v1/queue?limit=<1..1000>`**: the work in the worker's order: `running` (the current unit: `item_id`, `sha256`, `step`, `unit`, `epoch`, or `null`), `taking_in` (the submission being hashed: `sha256`, `hint`, `submission_id?`, or `null`), then up to `limit` entries, each `{position, kind: "submission" | "restart" | "due", sha256, item_id?, step?, hint?}`, and `total`.
- **`GET /v1/notes/{ref}/log?after_event=<seq>&limit=<1..1000>`**: the item's events from the feed in sequence order (as `/v1/changes?item=` gives them) and its `units`: one entry per unit ever started for the item, `{unit, epoch, step, started_at, ended: "finished" | "stopped" | "lost" | "running" | "unknown", outcome?, reason?, ms?}` — `finished` has a `step_finished`; `running` is the worker's current unit; `stopped` was released by a requested stop; `lost` has an `attempts` row, unreleased, and is not running (its process died mid-unit); `unknown` is an unfinished unit started before schema 5, which has no `attempts` row, so a stop cannot be told from a death. `lost` in the row counts only `lost` units. No content, no paths.
- **No model, the same end on every route.** From now on a description is due after every conversion that ends `done`, for every kind: a PDF converted with no text role gets its description unit like text, and that unit ends at once `skipped / model_not_configured` (`door_steps.describe` already does so, `DESCRIPTION_SKIPPED`), with its events (`description_skipped`, `step_finished`), so the item is final with top-level `state: "done"`. Rows already stored keep today's reply: the service does not store whether a role existed when they were converted, and items converted before descriptions existed also have `describe` `NULL` (schema 1→2 and 2→3 migrations), so no reply is rewritten from `NULL`. The host already accepts `skipped / model_not_configured` for PDF (`PipelineResult.ts` `descriptionSkipped`) and verifies the extra unit like text's. Checks that assert a fresh PDF without a text role ends `waiting / not_described` with one unit change: `tests/test_door.py:75`, `scenarios/check_http_service.py:232` (T-002's scenario), `scenarios/check_pdf_recovery.py:311`, and any other found by that assertion; `tests/test_door_models.py:195` (an upgraded legacy item) keeps its expectation.
- Limits and errors: `limit` outside its range → 400 `invalid_limit`; a malformed cursor → 400 `invalid_cursor`; more than 200 digests or a malformed digest → 400 `usage`; an unknown `{ref}` on `log` → 404 `item_not_found`. Each route reads under the Door's condition, so a row, its position and the worker's state are one consistent moment.

### B. Service: quiet reads

A request carrying the header `X-Log: failures` on a read-only route (read, changes, status, items, lookup, queue, log) writes no log line when it answers 200: the service holds that request's lines (the six request lines and the Door's own lines for it, such as `wait RETURNED` and `EVENTS_READ`) and drops them on success. On any other status, or an unexpected error, it writes every held line, in order, as today. Without the header nothing changes. Any other value of the header, or the header on submit or again, → 400 `usage`. The host's view and its reconciliation lookups send it.

### C. Host: `PipelineView` grows; its first three methods keep their meaning

`PipelineView.ts` adds these schemas and methods (exact names; the Implementer may tighten checks without changing a name, type or meaning):

```ts
export const ServiceRow = Schema.Struct({
  itemId: Schema.NullOr(Schema.String), sha256: Schema.String, contentId: Schema.String,
  kind: Snapshot.fields.kind, epoch: Schema.Int, receivedAt: Schema.NullOr(Schema.String), final: Schema.Boolean,
  state: Schema.Literals(["waiting", "done", "failed"]), stage: Schema.Literals(["convert", "describe"]), reason: Schema.String,
  convert: ConvertView, describe: StageView,
  activity: Schema.Literals(["queued", "taking_in", "waiting", "running", "idle"]),
  running: Schema.NullOr(Schema.Literals(["convert", "describe"])),
  position: Schema.NullOr(Schema.Int),
  attempts: Schema.Struct({ convert: Schema.Int, describe: Schema.Int }),
  lost: Schema.Int,
  note: Schema.NullOr(Schema.Struct({ sha256: Schema.String, bytes: Schema.Int })),
  previousNote: Schema.NullOr(Schema.Struct({ epoch: Schema.Int, sha256: Schema.String }))
})

export const ItemsPage = Schema.Struct({
  availability: Availability, rows: Schema.Array(ServiceRow), queued: Schema.Array(ServiceRow),
  next: Schema.Int, more: Schema.Boolean, head: Schema.Int,
  counts: Schema.Struct({ items: Schema.Int, queued: Schema.Int, waiting: Schema.Int, running: Schema.Int,
    idle: Schema.Int, failed: Schema.Int, final: Schema.Int })
})

export const QueueEntry = Schema.Union([
  Schema.Struct({ where: Schema.Literal("host"), contentId: Schema.String,
    phase: Schema.Literals(["intake", "retry_wait", "submitting", "dropped"]), reason: Schema.optionalKey(Schema.String) }),
  Schema.Struct({ where: Schema.Literal("service"), position: Schema.Int, contentId: Schema.String,
    kind: Schema.Literals(["submission", "restart", "due"]), itemId: Schema.optionalKey(Schema.String),
    step: Schema.optionalKey(Schema.Literals(["convert", "describe", "full"])) })
])

export const QueueView = Schema.Struct({
  availability: Availability,
  running: Schema.NullOr(Schema.Struct({ contentId: Schema.String, itemId: Schema.String,
    step: Schema.Literals(["convert", "describe"]), epoch: Schema.Int })),
  takingIn: Schema.NullOr(Schema.Struct({ contentId: Schema.String, hint: Schema.optionalKey(Schema.String) })),
  entries: Schema.Array(QueueEntry), serviceTotal: Schema.Int
})

export const UnitView = Schema.Struct({
  unit: Schema.String, epoch: Schema.Int, step: Schema.Literals(["convert", "describe"]), startedAt: Schema.String,
  ended: Schema.Literals(["finished", "stopped", "lost", "running", "unknown"]),
  outcome: Schema.optionalKey(Schema.String), reason: Schema.optionalKey(Schema.String), ms: Schema.optionalKey(Schema.Int)
})

export const ItemLog = Schema.Struct({
  contentId: Schema.String, itemId: Schema.String,
  events: Schema.Array(Feed.fields.items.schema),   // the service's feed entries for this item
  units: Schema.Array(UnitView), next: Schema.Int, more: Schema.Boolean
})

export const Health = Schema.Struct({
  availability: Availability,
  serverStartedAt: Schema.String,                    // this server process
  workerStartedAt: Schema.NullOr(Schema.String),     // the service's `started_at` of the current worker
  starts: Schema.Int,                                // worker starts in this server process
  events: Schema.Array(Schema.Struct({               // the supervisor's last 50 events, oldest first
    at: Schema.String,
    event: Schema.Literals(["start_began", "ready", "start_failed", "exited", "stopping"]),
    reason: Schema.optionalKey(Schema.String), exitCode: Schema.optionalKey(Schema.NullOr(Schema.Int)),
    signal: Schema.optionalKey(Schema.NullOr(Schema.String))
  }))
})

export const ReprocessAccepted = Schema.Struct({ contentId: Schema.String, step: Schema.Literals(["full", "describe"]),
  baseline: Schema.Int, epoch: Schema.NullOr(Schema.Int) })

export class PipelineReadError extends Schema.TaggedError<PipelineReadError>()("PipelineView/ReadError", {
  reason: Schema.String, retryable: Schema.Boolean, availability: Schema.optionalKey(Availability)
}) {}

export class ReprocessRefused extends Schema.TaggedError<ReprocessRefused>()("PipelineView/ReprocessRefused", {
  reason: Schema.String, retryable: Schema.Boolean
}) {}

// added to the PipelineView service shape:
readonly health: Effect.Effect<Health>
readonly items: (page: { readonly after?: number; readonly limit?: number }) => Effect.Effect<ItemsPage, PipelineReadError | InvalidRequest>
readonly queue: (limit?: number) => Effect.Effect<QueueView, PipelineReadError | InvalidRequest>
readonly log: (contentId: string, page?: { readonly after?: number; readonly limit?: number }) => Effect.Effect<ItemLog, PipelineReadError | InvalidRequest>
readonly changes: (after: number, limit?: number) => Effect.Effect<typeof Feed.Type, PipelineReadError | InvalidRequest>
readonly reprocess: (contentId: string, step: "full" | "describe") => Effect.Effect<ReprocessAccepted, ReprocessRefused | InvalidRequest>
readonly recover: (fileId: string) => Effect.Effect<{ readonly handOff: HandOff }, InvalidRequest>
```

- **`states`** keeps its answer (SPEC-030 N2) and now costs **one** service request per call: one `POST /v1/items/lookup` for every version whose `handOff` is `given` or `held submitting` (still none when not `ready`, none for the other kinds). `ServiceView` gains the optional fields `activity`, `position`, `attempts`, `lost`, `previousNote` (the consumer ignores fields it does not know). DEC-030's map of finals is removed; the admission counter and the pass counters stay for `not_offered`.
- **`items`** passes `GET /v1/items` through (one request) and maps rows; **`queue`** merges the host's own holdings first — intake, retry_wait, submitting and dropped jobs, in the host's order, each with its reason — then the service's `GET /v1/queue` entries (one request); **`log`** maps `GET /v1/notes/{sha256}/log` (one request; 404 → `PipelineReadError item_not_found`, not retryable); **`changes`** passes the feed through (one request).
- **`health`** answers from memory: the supervisor now keeps its last 50 events (start began, ready, start failed with reason, worker exited with reason, exit code and signal, stopping) and the server process's start time.
- **`reprocess(contentId, step)`** is refused at once `ReprocessRefused pipeline_unavailable` (retryable) when the availability is not `ready`; otherwise it admits an `again` with `step` through the queue (`digest_busy` refused as today). The queue gains an acknowledgment hook for explicit entries, resolved when the client logs `RESTART_ACKNOWLEDGED` (baseline, and epoch when the service reports it restarted) or when the service refuses the request; the method returns then, not at the `OUTCOME`. It returns when the service acknowledged it (`baseline`, and `epoch` once restarted) or refused it (`item_not_found`, `step_not_supported`, `epoch_not_final`, `base_unavailable`, `speech_text_not_authorized`, `pipeline_unavailable`, …). The outcome is observed and reported by the queue as for any `again` (`OUTCOME`); the caller follows it with `states`, `items` or `log`. The diagnostics channel keeps its functions; they call the same code.
- **`recover(fileId)`** re-offers the file's current version through the queue as reconciliation does (the hand-off predicate, then lookup-then-submit) and answers the resulting `handOff`. It is the way to retry a `dropped` version before T-045 removes the drops.
- All reads use the quiet header; a successful read writes no host line; a failed one writes `VIEW_READ_FAILED` once (SPEC-030). Concurrency stays at most 8 service requests at once across the view.

### D. Failures and crashes, told apart

A caller distinguishes, from these reads alone:

| What happened | Where it shows |
|---|---|
| A file failed with a stable reason | its row: `state: "failed"`, the stage's `reason` (e.g. `malformed_pdf`, `unexpected`, `model_refused`) |
| The worker died while a file was converting | the file's `lost` > 0 and a `lost` unit in its `log`; `health.events` has `exited` with reason, exit code and signal at that time |
| A file kept killing the worker | its row: `failed / attempts_exhausted`, `attempts` 3, three `lost` units |
| The service is down or restarting | `availability` `down` + reason or `starting`; `health.events` |
| The server restarted | `health.serverStartedAt` later than the file's events; `health.starts` |
| A requested stop interrupted a file | a `stopped` unit in its `log`, then a `finished` one after the restart |
| The host let a candidate go | `states`' `handOff: dropped` + reason; `queue` host entry `dropped` |

### E. External callers

The owner decided (OWNER.md Q-044, 2026-11-25, translated): "Screen plus MCP." No new HTTP API is added. Inside the server, `PipelineView` is the interface; over HTTP, the application's own routes (`POST /processing`, `GET /notes/<content ID>`) serve the screen, and they can call the new methods when they are extended. For agents, the status goes to MCP tools in [T-006](../../tasks/backlog/T-006-scope-mcp-parity.md), built on these view methods.

## Acceptance criteria

Live checks follow SPEC-021's acceptance preamble: an agent that did not write the change, a new empty data directory, a server environment without `OPENAI_API_KEY` or any `MEMORY_OS_*` of the checker's own, invented files, `scenarios/slow_model_stub.py` where conversions must stay slow, `door.sqlite3` read-only as independent state. The screen-like client is a Node preload (`MOD/scenarios/check_pipeline_status.mjs`, loaded into `node src/main.ts` with `--import`) that gets `view` from the driver channel; no browser is needed.

### AC-1 · One request lists every item without bodies, with waiting told from running and the order of the work

- **Verified by:** `uv run --locked pytest` against the HTTP service: 5 items done, 1 running (a hook holds the worker), 3 due, 2 submissions held before take-in, 1 restart queued.
- **Passes when:** `GET /v1/items` returns 9 rows and `queued` 2 rows; exactly one row is `running` with its step; the due items are `waiting` with positions after the 3 entries of `Door.queue` (submissions and the restart first, in their order); final rows are `idle` with `position: null`; no row contains `markdown`; paging with `limit=4` returns every item exactly once with `next`/`more`; `counts` match; `GET /v1/queue` lists the same order with `total`; `POST /v1/items/lookup` for 200 digests (known, queued, unknown, refused) returns rows, `queued`, `null` and `{refused}` in the asked order.
- **Trace:** with the quiet header none; without it the request lines and `ITEMS_LISTED count=…`.

### AC-2 · A route without a model ends the same way on every route

- **Verified by:** `uv run --locked pytest`: a PDF and a TXT fixture converted with no text role (media already ends this way, SPEC-010, and needs recognition weights the suite does not have), and an instance holding a PDF row stored before this change with `describe` `NULL`; `pnpm test`: the host verifies such a PDF result.
- **Passes when:** both new conversions are final with a description unit ended `skipped / model_not_configured` (events `description_skipped`, `step_finished`) and top-level `state: "done"`, in `GET /v1/notes/{ref}` and in `/v1/items`; the stored older row still reads `waiting / not_described`; the host's `OUTCOME` is `ok=true` with `describe_state=skipped`; the checks listed in A pass with their changed expectation.

### AC-3 · One request returns one item's log, with units told apart

- **Verified by:** `uv run --locked pytest`: a unit finished, a unit stopped by SIGTERM, a unit whose process was killed, the running unit; an unknown ref.
- **Passes when:** the log's events equal `/v1/changes?item=` for that item; `units` has `finished` (with outcome, reason, ms), `stopped`, `lost` and `running` for the right units; paging works; an unknown ref is 404 `item_not_found`; no path, note or content appears.

### AC-4 · A quiet read writes nothing; a failed quiet read writes everything

- **Verified by:** `uv run --locked pytest`, capturing the service's log.
- **Passes when:** 100 quiet requests across the seven read-only routes answering 200 produce 0 log lines; a quiet read of an unknown ref (404) produces the same lines as the same request without the header; the header on submit or again, or with another value, is 400 `usage`; a request without the header logs as before.

### AC-5 · The view passes it all through, one request per call

- **Verified by:** `pnpm test` with a counting fake service.
- **Passes when:** `states` for 200 versions sends exactly 1 request when at least one is `given` or `held submitting` and `ready`, and 0 otherwise, and keeps SPEC-030's answer (its AC-3 to AC-8 still pass, AC-5's cache clauses replaced by this one); `items`, `queue`, `log`, `changes` each send exactly 1 request; `queue` lists host intake, retry_wait (with reason), submitting and dropped (with reason) entries before the service's; `health` sends none; no successful read writes a host line.

### AC-6 · Reprocess and recover are methods, not only diagnostics

- **Verified by:** `pnpm test` with a fake service; the live run of AC-8.
- **Passes when:** `reprocess(contentId, "full")` of a final item returns `ReprocessAccepted` with its baseline and, once restarted, its epoch; the item later shows a new epoch and an `OUTCOME` in the host log; `"describe"` on a text item is refused `step_not_supported`; on an item already in another request, `digest_busy`; `recover(fileId)` of a `dropped dispatch_failed` version admits it and answers `held` or `given`; the diagnostics functions still work.

### AC-7 · Failures and crashes can be told apart by a caller

- **Verified by:** `pnpm test` (supervisor events with stub launches); the live run of AC-8.
- **Passes when:** each row of the table in D is observed as stated: a failed file's reason; after `SIGKILL` of the worker mid-file, that file's `lost` is 1 and its log has a `lost` unit, and `health.events` has `exited` with `signal: "SIGKILL"`; with `MEMORY_OS_FAULT=exit:<digest>:convert`, the row is `failed / attempts_exhausted` with `attempts.convert` 3 and three `lost` units; during the outage `availability` is `starting` or `down`; after a server restart `health.serverStartedAt` is later and `starts` restarts from 1.

### AC-8 · A screen-like client follows a watched folder from queued to done (live)

- **Verified by:** live, `check_pipeline_status.mjs` on a new data directory: 30 invented files (20 TXT, 4 MD, 3 PDF, 2 PNG, 1 poisoned TXT with `MEMORY_OS_FAULT=raise:<digest>:convert`), the slow stub at 20 s; the client polls `items`, `queue` and `states` every 2 s, follows 3 items' `log`, kills the worker once mid-file, reprocesses one done item, and records every observed row.
- **Passes when:**
  - every candidate's labels move only forward (`queued`, `taking_in`, `waiting`, `running`, `idle`, a reprocess starting again at `waiting`), each seen at least as `waiting` or earlier before `running`; positions never repeat in one answer; the `queue` order matches the order in which the items became `running`;
  - all 28 candidates end final: 27 `done` (`describe` failed `model_refused` from the stub, the note present) and the poisoned one `failed / unexpected`; the 2 PNG are `not_handed_over not_a_candidate` in `states`;
  - the killed file shows `lost` 1 and a `lost` unit, then `finished`; `health.events` shows the exit and the restart;
  - the reprocessed item shows a new epoch, `running`, then `idle`, with its log showing `started_again`;
  - during polling the server log has 0 relayed `ROUTE_SELECTED` lines whose route is `items`, `lookup`, `queue` or `log` (every read of the client goes through those routes, quietly; the queue's observers still read `read` loudly and are not counted), and 0 host lines from the view except `VIEW_READ_FAILED` while the worker was down;
  - each poll of `items` (one page of 30) and of `states` for 30 versions answers within 1 s at the 95th percentile.
- **Trace:** the observer's `OUTCOME` per candidate and the reprocess; `CHILD_EXIT`, `CHILD_RESTART_SCHEDULED`, `READY_VALIDATED`.

### AC-9 · The contract is documented where callers look

- **Verified by:** the review reads `docs/specs/SPEC-002-observe-and-restart-a-pdf-over-http.md` (a pointer line to this specification for the new routes), `MOD/AGENTS.md` "Standalone HTTP service" and "Run with Knowledge OS", and `MOD/docs/architecture/MAP.md`.
- **Passes when:** the four routes, the row, the quiet header and the PDF no-model reply are described; `PipelineView`'s new methods are named; the application's own files and `docs/development.md` / `docs/architecture.md` are not edited by this task.

## Scope of change

May change:
- module: `door_http.py` (routes, quiet header), `door.py` (rows, positions, queue, the entry being taken in, log, quiet line holding, a description due after every done conversion), `door_store.py` (row and unit queries; no schema change), their tests, the checks named in A for the no-model end (`tests/test_door.py`, `scenarios/check_http_service.py`, `scenarios/check_pdf_recovery.py`, and host scenario checks that count a PDF's units), `scenarios/check_pipeline_status.mjs` (new), the vocabulary fixture for new keys (SPEC-021 F);
- host: `PipelineView.ts`, `PipelineViewLive.ts`, `PipelineClient.ts` (the new reads, the quiet header, `again` with a step), `PipelineQueue.ts` (`again` with a step, the acknowledgment hook, a read-only listing of host holdings), `PipelineProcess.ts` (the event history), `PipelineResult.ts` (row, page, queue and log schemas), `Pipeline.ts` (driver channel), their tests;
- docs: `MOD/AGENTS.md` (the two sections named), `MOD/docs/architecture/MAP.md`, one pointer line under SPEC-002's title, and one under SPEC-030's title (its finals cache removed; its AC-5 cache clauses replaced by AC-5 here).

Overlap with the format converters (not part of this change): `PipelineQueue.ts`, `PipelineClient.ts`, `PipelineProcess.ts` and `PipelineResult.ts` are also changed by their work (`FolderWatch.ts` is not changed here). The files are exchanged before each slice (`MOD/AGENTS.md`). SPEC-013's AC-2 goldens are recorded again once, after the no-model end lands.

Must not change: the existing routes' fields and meaning except the PDF no-model reply above; the event feed's change names; SPEC-013's closed sets (new codes and keys are added to the shared sets); the hand-off, reconciliation and reporting of SPEC-021; SPEC-030's answers for `availability`, `states` and `note`; the application's own files.

Has to keep working: every host and module test; SPEC-021's and SPEC-030's acceptance; the T-002, T-003, T-032 and pipeline-view scenarios (with `wait RETURNED` counts read as "unless quiet").

## Open questions

- [non-blocking] Answered by the owner (Q-044, "Screen plus MCP"): see E.
- [non-blocking] The PDF no-model end (A) changes what SPEC-002/SPEC-003 callers read for new conversions without a text role; SPEC-013's AC-2 goldens recorded before this lands need recording again once. The format converters' work is told.
- [non-blocking] After SPEC-013's slice 5 every placed file gets an item, unsupported ones `skipped / unsupported_source`; the row and the queue need no change for it.

### Reading (Verifier, Claude Opus 5.5, 2026-11-25)

Read once as a draft against the working tree, then the corrected lines and the Architect's answers against the same code. Corrected by 8 findings, 2 of them blocking; all are answered.

The no-model end is now a description unit due after every `done` conversion. `door_steps.describe` ends it at once with `skipped / model_not_configured` before any source read (`door_steps.py:225-227`). The host's feed check treats the extra unit like text's (`PipelineResult.ts` `ItemHistory.verify`). Stored `NULL` rows keep today's reply.

`taking_in` covers the take-in window (`door.py:575`), and `lookup` reads the pending digests. Counts, `lost` and `unknown` units, `reprocess` and its acknowledgment hook, AC-8's numbers and its attribution, the SPEC-030 pointer, the overlap with the formats work and Q-044 are stated. One point remains:

- [non-blocking] An item that already exists, is final and receives another submission of the same content (the same bytes at a new path, or `recover`) reads `final: false` while that submission is pending (`door.py` `_final` excludes pending digests), and then `final` again after its `seen_again` receipt. A has no `activity` for it: `queued` and `taking_in` are defined only for a submission without an item, or for the take-in itself. Say which label it shows; `idle` keeps "labels only move forward". AC-8 uses distinct files and does not reach this case.

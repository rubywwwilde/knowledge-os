---
id: SPEC-030
title: Other server code reads the pipeline's availability, the state of up to 200 versions and one version's note through one Effect service
roadmap: R-05
status: ready
created: 2026-11-24
updated: 2026-11-24
---

> An upload is no longer `not_watched` and `not_offered` for an upload needs its name row: N2 steps 2 and 5, the upload clauses of AC-3 and AC-9 and the reading's note on `Upload.ts` are replaced by [SPEC-032](SPEC-032-uploaded-files-are-handed-to-the-pipeline.md).

> Its finals cache (N2 "What is kept", DEC-030) is removed and the cache clauses of its AC-5 are replaced by [SPEC-031](SPEC-031-a-status-screen-sees-every-item-queue-and-log.md) AC-5: `states` now costs one service request per call.

Task: [T-041](../../tasks/done/T-041-give-other-server-code-a-pipeline-service.md), read part first (owner's order Q-040). Decision: [DEC-030](../decisions/DEC-030-the-pipeline-view-reads-on-demand-and-keeps-only-finals.md). Consumer: the application's processing column and note panel, which code against their own port with one adapter and need this service on 2026-11-26. Their seam, "What the route needs from the pipeline layer" (N1 availability, N2 states, N3 note, with cost bounds), is the requirement; every fact it names is obtainable below, with the one exception stated under "Not obtainable this week". Paths are relative to the repository root; `MOD` is `apps/mdfy-pipeline`. The Python service does not change.

## What the code offers now (checked 2026-11-24, `6678870`)

- `Pipeline.layer` (`apps/server/src/Pipeline.ts:15-96`) provides only `PipelineHandoff`; the queue's `again`, `recover` and `recoverWatch` are reachable only on the diagnostics channel (`:72`).
- The service's only per-version read is `GET /v1/notes/{sha256}`; it always sends the whole note (`door.py` `_note`), its `workers` (`door.py:422`: `{"state":"working","item":…,"unit":…,"step":…}` while a unit runs, `{"state":"working"}` during a take-in, `{"state":"idle"}`), and for a digest whose last take-in was refused it answers with that refusal (`door.py:438-441`). The host's `Snapshot` (`PipelineResult.ts:33-60`) does not decode `workers`.
- The host's queue keeps every job by key (digest, or `digest:media`) with a state `intake | delayed | submitting | submitted | observing | ended` (`PipelineQueue.ts:76-89`); a reconciliation job that only observes carries the lookup it found (`:44`). Every request reaches the service through `admit` (`:446-488`); the host holds the service's only token (`PipelineProcess.ts`).
- The hand-off predicate is written twice: `FolderWatch.ts:226-232` (text suffix `.txt`/`.md`, `mediaSuffix`) and `Pipeline.ts:42-46`; the PDF prefix check is `hasPdfPrefix` (`PipelineQueue.ts:107`), run by the dispatcher (`:345`) and by reconciliation (`:560`, where an unreadable blob counts as not a PDF).
- The supervisor (`PipelineProcess.ts:280-518`) calls `ready` and `exited(reason)` and logs `STARTUP_FAILED reason` and `CHILD_RESTART_SCHEDULED`; it keeps no state another module can read.
- A content ID is `sha256:` and 64 lowercase hex digits (`packages/lake/src/File.ts:13`). The server's copy of the Lake answers `Queries.file(fileId)` with the file's current version, folder, path and `gone` (`packages/lake/src/Read.ts:58-78`); the blob store answers `has(contentId)`.

## What we build

### The service

A new file `apps/server/src/PipelineView.ts` defines the service, its schemas and its errors; `Pipeline.layer` provides it beside `PipelineHandoff`, from the same construction (`Layer.effectContext`, returning a context that holds both services), so both share one queue and one supervisor. Exact definition:

```ts
import { Context, Effect, Schema } from "effect"

export const ContentId = Schema.String.check(Schema.isPattern(/^sha256:[0-9a-f]{64}$/))

export const VersionRef = Schema.Struct({ fileId: Schema.String, contentId: Schema.String })
export type VersionRef = typeof VersionRef.Type

export const Availability = Schema.Union([
  Schema.Struct({ state: Schema.Literal("starting") }),
  Schema.Struct({ state: Schema.Literal("ready") }),
  Schema.Struct({ state: Schema.Literal("down"), reason: Schema.String }),
  Schema.Struct({ state: Schema.Literal("stopping") })
])
export type Availability = typeof Availability.Type

export const HandOff = Schema.Union([
  Schema.Struct({ kind: Schema.Literal("not_handed_over"),
    reason: Schema.Literals(["not_a_candidate", "blob_unreadable", "not_watched"]) }),
  Schema.Struct({ kind: Schema.Literal("held"), where: Schema.Literals(["intake", "retry_wait", "submitting"]),
    refusal: Schema.optionalKey(Schema.String) }),
  Schema.Struct({ kind: Schema.Literal("given") }),
  Schema.Struct({ kind: Schema.Literal("dropped"),
    reason: Schema.Literals(["dispatch_failed", "lookup_failed", "overflow", "not_offered"]) }),
  Schema.Struct({ kind: Schema.Literal("unknown_version") })
])

const StageView = Schema.Struct({
  state: Schema.Literals(["waiting", "done", "failed", "unsupported", "skipped"]),
  reason: Schema.optionalKey(Schema.String),
  model: Schema.optionalKey(Schema.String),
  at: Schema.optionalKey(Schema.String)
})

export const ServiceView = Schema.Union([
  Schema.Struct({ known: Schema.Literal(false) }),
  Schema.Struct({
    known: Schema.Literal(true),
    itemId: Schema.NullOr(Schema.String),
    epoch: Schema.Int,
    kind: Snapshot.fields.kind,  // the host's registered kinds (SPEC-013), shared with `Snapshot`: today pdf, text, media, unknown, or null
    final: Schema.Boolean,
    state: Schema.Literals(["waiting", "done", "failed"]),
    stage: Schema.Literals(["convert", "describe"]),
    reason: Schema.String,
    convert: StageView,          // with `pages` when the service sends them (PDF)
    describe: StageView,
    note: Schema.NullOr(Schema.Struct({ sha256: Schema.String, bytes: Schema.Int })),
    running: Schema.NullOr(Schema.Literals(["convert", "describe"]))
  })
])

export const ReadFailure = Schema.Struct({ reason: Schema.String, retryable: Schema.Boolean })

export const VersionView = Schema.Struct({
  contentId: Schema.String,
  handOff: HandOff,
  service: Schema.optionalKey(ServiceView),
  failure: Schema.optionalKey(ReadFailure)
})

export const StatesAnswer = Schema.Struct({ availability: Availability, versions: Schema.Array(VersionView) })

export const NoteRead = Schema.Union([
  Schema.Struct({ found: Schema.Literal(false) }),
  Schema.Struct({ found: Schema.Literal(true), epoch: Schema.Int, final: Schema.Boolean, sha256: Schema.String,
    markdown: Schema.String, describe: StageView })
])

export class InvalidRequest extends Schema.TaggedError<InvalidRequest>()("PipelineView/InvalidRequest", {
  reason: Schema.Literals(["empty", "too_many", "invalid_content_id"]),
  index: Schema.optionalKey(Schema.Int)
}) {}

export class NoteUnavailable extends Schema.TaggedError<NoteUnavailable>()("PipelineView/NoteUnavailable", {
  reason: Schema.String,
  retryable: Schema.Boolean,
  availability: Schema.optionalKey(Availability)
}) {}

export class PipelineView extends Context.Service<PipelineView, {
  readonly availability: Effect.Effect<Availability>
  readonly states: (versions: ReadonlyArray<VersionRef>) => Effect.Effect<typeof StatesAnswer.Type, InvalidRequest>
  readonly note: (contentId: string) => Effect.Effect<typeof NoteRead.Type, NoteUnavailable>
}>()("knowledge-os/server/PipelineView") {}
```

The Implementer may refine a schema's checks (for example `ContentId` on `contentId` fields, `Counter` for `epoch` and `bytes`, the `pages` struct of `PipelineResult.ts`) without changing a field's name, type or meaning; the app's adapter reads only these names. The methods are written with `Effect.fn("PipelineView.states")` and `Effect.fn("PipelineView.note")`; no method fails with a defect: every exception from the client, the Lake read or the blob read becomes a `failure` of that version or a `NoteUnavailable`. `PipelineView` has no default: a composition without `Pipeline.layer` does not compile.

Camel case (`itemId`) is the view's own naming; the service's snake-case fields are mapped once inside the view.

### N1 · `availability` — from memory, never a request

The supervisor keeps its current phase and the view reads it:
- `starting` — from the server's start until its first pipeline start ends (ready or failed); and, after a ready worker has exited, from that exit (the backoff wait included) until the restart ends;
- `ready` — a validated worker is up (after `READY_VALIDATED`);
- `down` with `reason` — a start failed; it stays `down`, with the reason of the latest failed start, through the following backoff waits and retries until a start reaches `ready`. `reason` is the stable code the supervisor logged (`environment_sync_failed`, `startup_timeout`, `instance_in_use`, `spawn_failed`, `child_exited` when a restart's worker exits before it is ready, …);
- `stopping` — host shutdown has begun (the intake is closed).

So "starting" and "down" are told apart, and `down` does not flicker to `starting` at each retry. A worker exit alone is `starting`, not `down`: the restart follows after 1 s.

### N2 · `states(versions)`

- 1 to 200 versions; otherwise `InvalidRequest` (`empty`, `too_many`); a `contentId` that is not a content ID gives `InvalidRequest invalid_content_id` with its `index`. Answers come in the asked order, one per asked version, duplicates answered each time. `availability` is read once at the start of the call and returned with the answer.
- **`handOff`**, in memory except one 5-byte read per content not judged yet:
  1. The file is read from the server's copy of the Lake (`Queries.file`). No such file, or its current version is another content and the blob store does not have the asked content: `unknown_version`.
  2. The file has no folder (an upload), is `gone` from its folder, or its folder is not among the folders the server watches now (`WatchedFolders`, `asked`): `not_handed_over not_watched`, with no `service` part.
  3. The hand-off predicate on the file's path: text suffix or media suffix, else the PDF prefix of the asked content's blob. A blob that cannot be read: `not_handed_over blob_unreadable`; no `%PDF-` prefix: `not_handed_over not_a_candidate`. The prefix verdict is remembered by content ID for the life of the server process (content never changes; a read failure is not remembered). The predicate is one exported function, used by the folder watch, reconciliation and the view, so the two copies of today become one and SPEC-013's slice 5 replaces one function.
  4. A candidate is looked up in the queue by its key (digest, or `digest:media` for a media suffix) without changing the queue: state `intake` → `held intake`; `delayed` → `held retry_wait` with `refusal` set to the last refusal reason (the job keeps it); `submitting` → `held submitting`; a job that only observes a lookup, `submitted` or `observing` → `given`.
  5. A candidate with no job in either lane is `dropped` only on positive knowledge, and otherwise `given`:
     - `dropped` with a reason from the closed list `dispatch_failed`, `lookup_failed`, `overflow`, `not_offered`. The first three come from the queue's **drop records**, kept per key in memory, set when the host lets a candidate go before the service has it, and cleared when the digest is admitted again or a later reconciliation lookup finds it: `dispatch_failed` — a submission threw and the job ended (`PipelineQueue.ts:372-373`), although marked retryable; `lookup_failed` — a reconciliation lookup gave up (`:518`, `:582`); `overflow` — the intake was full and the version was not kept (`:470-474`). `not_offered` is established by a read (below).
     - `given` — every other candidate of a watched folder that the host does not hold and has not dropped, whether this process handled it or not: a version handed over by this process, a version reconciliation found in the service and counted without admitting it (`PipelineQueue.ts:594-602`), a version handed over by an earlier server process, an earlier version of the file. For `given` the service's answer is the authority. So after a server restart an already-converted file is `given` with `known: true, final: true`.
     - **`not_offered`.** A `given` version whose service answer is 404 is answered `dropped not_offered` in that same call only when four things hold, each checked both before the request is sent and again after the 404 arrives: this process has never admitted its digest (the queue's per-digest admission counter is 0, so no hand-off is between submission and take-in); no job holds it in either lane; the current worker's reconciliation has finished (so reconciliation, which offers every current candidate, has passed it by); and **no folder pass was in its hand-off step at any time during the call**. For the last, the folder watch keeps two process-wide monotonic counters in memory, `passesStarted` and `passesHandedOff`: a pass raises the first before its first Lake change and the second when its loop of Lake changes and hand-offs is over, in a finalizer, so a pass that fails or is interrupted raises it too. The view reads both counters before it reads the Lake copy for the call and again after the 404; it may answer `not_offered` only if the two counters were equal at the first reading and both are unchanged at the second. Any version the view saw in the Lake copy was then committed by a pass that had finished its hand-off step before the call began, so a version committed to the Lake but not yet enqueued by its pass can never get `not_offered`; it reads `given` with `known: false`, and the service's answer is the authority. (The Lake copy gives no commit time or pass per version, so the view cannot ask which pass committed a version; the counters make that unnecessary. Watched files change versions only through the folder watch.) The counters are one in-memory object that the folder watch writes and the pipeline layer reads, both receiving the same instance from the server's context. Examples: a file renamed from a non-candidate name to a candidate name after that reconciliation (a rename starts no version, `FolderWatch.ts:225`); an earlier version of a file that no process converted. The view remembers the verdict by digest in its own memory (the queue is not touched), stamped with the digest's admission count and the worker's generation, and answers it again without a request until either changes; then the version is `given` again and read once more.
     So `given` with `known: false` happens only between a hand-off and the service's take-in, or for a version not yet established as `not_offered` because the current worker's reconciliation has not finished or a folder pass was in its hand-off step during the call. A label never steps back from `given` to `dropped` for a version its pass is still handing over. An admission refusal is not a drop reason: `admit` refuses only a content ID with no blob path (`:458`), which a valid content ID always has (`BlobStore.ts:178-181`), and the view refuses invalid content IDs before. These drops are defects of SPEC-021's built behaviour; [T-045](../../tasks/backlog/T-045-a-candidate-the-host-drops-is-handed-off-again.md) removes them, after which `dropped` stays in the schema and is rarely or never seen.
  This is what the application's specification states, and the view meets it word for word: "`{ kind: "given" }`: every candidate of a watched folder that this server process is not holding and has not dropped, whether or not this process handled it (after a server restart, for instance, every version reconciliation found final, and every version it has not reached yet); the service's answer is the authority." — "`dropped` is positive knowledge: this process stopped handing the version over, or its layer established that the service does not have a candidate nobody holds. A candidate nobody ever offered reads `given` with `known: false` until the layer calls it `dropped` (`not_offered`) or our 60-second rule does." One precision: each version has exactly one `handOff`, decided in the order of the steps above (`unknown_version` first, since an unknown file has no folder or path to judge), so the consumer's mapping order cannot see two of them at once.
- **Which versions cost a service request.** Only a version whose `handOff` is `given` or `held submitting` at the start of the call, and only when the availability at the start of the call is `ready`, and only when no final summary is kept for it (below). A version in `held intake`, `held retry_wait`, `dropped`, `not_handed_over` or `unknown_version` costs no service request, in any availability; the one read that turns a `given` version into `dropped not_offered` is that version's read as `given`, and the verdict then costs no request until it is forgotten.
- **`service`** is present when `handOff` is `given` or `held submitting` and the availability at the start of the call was `ready`:
  - a summary the view keeps for the digest (below) is returned without a request;
  - otherwise the view sends `GET /v1/notes/{sha256}?wait_seconds=0` through a quiet client of the current worker, at most 8 requests at once across all calls of the view, each bounded by 10 s. 404 `item_not_found` → `{ known: false }`. A 200 answer is decoded with `Snapshot` (which gains an optional `workers` field) and checked with `checkedSnapshot` (SPEC-013's closed sets stay closed), then mapped: `itemId`, `epoch`, `kind`, `final`, `state`, `stage`, `reason`, `convert` and `describe` with `state`, `reason`, `model`, `at` and `pages`; `note` is `{ sha256, bytes }` with `bytes` the UTF-8 length of the markdown, or `null`; `running` is the `step` of `workers[0]` when it names this item, else `null`. The markdown is not kept beyond the mapping.
  - While the service holds the submission but has no receipt, the answer is `known: true` with `itemId: null`, `kind: null`, `epoch: 0`, `reason: "queued"`, as the service sends it.
- **`failure`** replaces `service` when the read failed: `transport_failed`, `request_timeout`, `door_busy`, `queue_full`, `stopping` with `retryable: true`; the service's own code with `retryable: false` when it refused the read (for example a retained take-in refusal such as `changed_since_submitted`); `invalid_response` with `retryable: false` when the answer could not be decoded or checked. A version's failure never fails the call.
- **What is kept (DEC-030).** A final answer's mapped summary is kept by digest (no body), at most 100,000 summaries, oldest dropped first, only when the host had nothing in flight for that digest during the read: the queue keeps a per-digest admission counter (raised by every admission in either lane: hand-off, reconciliation, `again`, `recover`); the view reads the counter and checks that neither key (`digest`, `digest:media`) has a job, both before the request is sent and after the answer arrives, and keeps the summary only if both checks find no job and the counter is unchanged. Every admission also drops a kept summary for its digest before `admit` returns. So a read made while an `again` is held or submitting (the service still answers the old final epoch until it takes the restart), or in flight when an admission ran, is returned to its caller but never kept. Between calls the view also keeps the PDF prefix verdicts and the watched-folder list (read from `WatchedFolders` at most once every 2 s, shared by concurrent calls); nothing is written.
- **Disk reads per call.** Besides the 5-byte prefix read per content not judged yet, a call may read `watched-folders.json` (at most once every 2 s, above) and asks the blob store whether it has a content that is not the file's current version (one `stat`).
- **What a read never does (SPEC-021).** It does not admit, enqueue, submit, mark a digest handled or reported, write an `OUTCOME`, or change a job. It logs nothing on success. A failed read is logged once per call and digest with `VIEW_READ_FAILED` (importance 10) carrying `digest`, `reason`, `retryable` and `error_class` when there is one.

### N3 · `note(contentId)`

- An invalid content ID: `NoteUnavailable invalid_content_id`, not retryable. Availability not `ready`: `NoteUnavailable pipeline_unavailable` with `retryable: true` and the `availability`.
- Otherwise one `GET /v1/notes/{sha256}?wait_seconds=0` (counted in the 8). 404, or an answer whose `note` is `null`: `{ found: false }`. Otherwise the view checks that the answer's `sha256` is the asked digest and that the SHA-256 of the UTF-8 markdown equals `note.sha256`; on success `{ found: true, epoch, final, sha256, markdown, describe }`, where the note may be a base note while the description runs. A digest mismatch: `NoteUnavailable note_digest_mismatch`, not retryable. Other failures: the codes and `retryable` of N2's `failure`.
- This is the check N3 asks for, not the observer's full verification (feed, units, header rules), which stays the basis of the host's `OUTCOME`. The body is passed through once and not kept; no summary is kept from a note read.

### The supervisor, the queue and the wiring

- `PipelineProcess.ts` keeps its phase (above) and exposes it read-only; the queue exposes read-only `held(key)`, `admissions(digest)`, `dropRecord(key)`, `generation()` and `reconciledThisWorker()`, keeps the drop records and the admission counters (in memory), calls an `admitted(digest)` hook from `admit`, and a job keeps its last refusal reason. No other behaviour of either changes: in particular a drop record changes nothing the queue does (T-045 does).
- `Pipeline.layer` provides `PipelineView` and `PipelineHandoff` from one construction. It needs the server's copy of the Lake, `WatchedFolders` and `BlobStore`, which it already has; `apps/server/src/main.ts` does not change for this specification (the application adds its own route there).
- For the live check only, the driver channel (`knowledge-os.pipeline.driver`, published only when a subscriber exists) also carries `view: { availability, states, note }` as promise-returning functions that run this same service.

## Not obtainable this week

- **Service log lines of a read.** Each service read makes the service log six lines, which the host relays into the server log: `REQUEST_RECEIVED` (8), `LOOPBACK_ACCEPTED`, `AUTHORIZED`, `ROUTE_SELECTED`, `wait RETURNED` and `REPLIED` (9) (`door_http.py:149,156,324,343,354`; `door.py:375,408`). N2's "a successful read is not logged at importance 7 or above" therefore holds for the host's own lines only. With kept finals, one tab polling 50 versions of which 10 are not final every 2 s adds about 60 relayed lines per call, about 30 a second, while conversions run; none once all are final. The host does not filter them before T-040: the relay could only match a reply's `X-Operation-Id`, and the service's lines can reach stderr before the reply does, so it would have to hold back every service line. Silencing them needs a module change (a read the service does not log), left to T-040.
- One request per call (N2's bound "after T-040") needs a body-less batch read in the service: T-040.

## Acceptance criteria

The live check (AC-9) runs as in [SPEC-021](SPEC-021-the-hand-off-loses-no-version-and-never-blocks-the-folder.md)'s acceptance preamble: an agent that did not write the change, a new empty data directory and blob store, a server environment without `OPENAI_API_KEY` or any `MEMORY_OS_*` of the checker's own, invented files, `scenarios/slow_model_stub.py` where conversions must stay slow, and `door.sqlite3` read-only as the independent state. It needs no browser: it drives the running server.

### AC-1 · The service is exported with the exact names, and a composition without it does not compile

- **Verified by:** `pnpm check`; a type test that a program requiring `PipelineView` and given `Pipeline.layer` compiles, and one given no provider fails to compile (`@ts-expect-error`).
- **Passes when:** `PipelineView.ts` exports `PipelineView`, `Availability`, `VersionRef`, `HandOff`, `ServiceView`, `ReadFailure`, `VersionView`, `StatesAnswer`, `NoteRead`, `InvalidRequest` and `NoteUnavailable` with the fields above; `pnpm check` reports no Effect language-service error or warning in the new code.

### AC-2 · Availability follows the supervisor from memory

- **Verified by:** `pnpm test`, the supervisor with stub launch commands and a fake clock.
- **Passes when:** before the first start completes `starting`; after `READY_VALIDATED` `ready`; after a failed first sync `down environment_sync_failed`, still `down environment_sync_failed` during the backoff and the next start, `down startup_timeout` if that start fails another way, `ready` when a start succeeds; after a ready worker exits `starting` through the backoff and the restart; after host shutdown begins `stopping`. Reading it sends no request (a counting fake client sees none).

### AC-3 · The hand-off view is decided as the host decides, once

- **Verified by:** `pnpm test`, a fake Lake copy, a fake blob store and a real queue with a fake client.
- **Passes when:** a `.txt`, a `.md`, a `.mp3` and a PDF-prefixed blob without suffix in a watched folder are candidates; a PNG blob is `not_a_candidate`; an unreadable blob is `blob_unreadable` and is judged again on the next call; an upload, a file gone from its folder and a file of a folder no longer watched are `not_watched` with no `service` part; an unknown file ID and a content the server has no bytes for are `unknown_version`; a queued job, a delayed job (with its refusal reason) and a submitting job are `held intake`, `held retry_wait` and `held submitting`; a submitted, observing or observe-only job is `given`; with no job, a digest the queue admitted or found is `given`, a dispatch that threw is `dropped dispatch_failed`, a lookup that gave up is `dropped lookup_failed`, an overflowed version is `dropped overflow`; a version reconciliation found final and counted, and one converted by an earlier server process (a new queue over a service that already holds it), are `given` and read `known: true, final: true`; a current version of a watched file renamed `x.bin` → `x.txt` after the worker's reconciliation reads 404 once as `given`, is answered `dropped not_offered` in that call and costs no request on the next 10 calls; a read made while a fake pass has committed a version to the fake Lake copy and is held before its hand-off (counters unequal) answers `given` with `known: false`, never `dropped`, and after the pass ends the version reads `held` or `given`; a pass that starts after the view's first counter reading and before the 404 arrives (a fake service delays its 404 until then) also leaves the version `given`; an admission or a job that appears while the 404 is out (the same delay) also leaves it `given`; the same version before that reconciliation has finished stays `given` with `known: false`; an earlier version no process converted becomes `dropped not_offered` the same way; a later admission of the digest, or a new worker, makes it `given` and read again; a later admission of a dropped digest makes it `held` or `given` again. The folder watch, reconciliation and the view call one predicate function (a test changes its answer and all three follow). A second call on the same PDF content reads no blob byte.

### AC-4 · Service answers are mapped without bodies, and failures stay per version

- **Verified by:** `pnpm test`, a fake service answering per digest.
- **Passes when:** a final PDF answer maps every listed field, `note.bytes` equals the UTF-8 length of the markdown and no markdown appears in the answer; a working `workers[0]` on the item gives `running: "describe"`, one on another item or `{"state":"working"}` without item gives `null`; a pending submission gives `known: true, itemId: null, reason: "queued"`; 404 gives `known: false`; a retained refusal gives `failure { reason: "changed_since_submitted", retryable: false }`; a transport failure gives `retryable: true`; an unknown reason or kind gives `invalid_response`; in a batch of 20 with 3 failures the other 17 are answered; availability not `ready` gives no `service` and no request.

### AC-5 · A final answer costs no later request until the host itself asks the service about that content

- **Verified by:** `pnpm test` with a counting fake service.
- **Passes when:** a version answered final once is answered again on 10 later calls with 0 requests; after the queue admits that digest (a hand-off of the same content, an `again`, a `recover`) the next call reads it again; a final answer read while a job for that digest exists in either lane (an `again` held or submitting), or while an admission happens during the read (the fake service delays its answer until the admission), is returned but not kept: the next call reads it again; a version not final is read on every call; versions in `held intake`, `held retry_wait`, `dropped` (each reason), `not_handed_over` (each reason) and `unknown_version` cause 0 requests in every availability, and `given` and `held submitting` cause none unless the availability is `ready`; never more than 8 requests are in flight across two concurrent calls of 200 versions each; the view keeps no markdown (the kept summaries contain no `markdown` key).

### AC-6 · A read changes nothing the hand-off owns and logs nothing on success

- **Verified by:** `pnpm test`: the queue's handled and reported sets, its jobs and its trace before and after 50 calls of `states` and `note`.
- **Passes when:** the queue's state and the host trace are unchanged by successful calls (no `HANDOFF_ENQUEUED`, `OFFER`, `SUBMITTED`, `OBSERVATION_STARTED`, `OUTCOME` or other host line); one failing read gives exactly one `VIEW_READ_FAILED` per call and digest.

### AC-7 · `states` refuses only a malformed request

- **Verified by:** `pnpm test`.
- **Passes when:** 0 versions gives `InvalidRequest empty`, 201 gives `too_many`, a content ID `sha256:ABC…` gives `invalid_content_id` with its index; 200 valid versions are answered in the asked order, duplicates included.

### AC-8 · The note is returned with its digests checked, or a typed absence

- **Verified by:** `pnpm test` with a fake service.
- **Passes when:** a final note returns `found: true` with the markdown and `describe`; a base note of an item whose description runs returns `found: true, final: false`; 404 and a `note: null` answer give `found: false`; a markdown whose SHA-256 differs from `note.sha256`, or an answer for another digest, gives `NoteUnavailable note_digest_mismatch`; availability `down` gives `NoteUnavailable pipeline_unavailable` with the availability; each call sends exactly one request.

### AC-9 · The running server answers the page's polling within its bounds

- **Verified by:** live, a driver (`MOD/scenarios/check_pipeline_view.mjs`, loaded into `node src/main.ts` with `--import`) that gets `view` from the driver channel, on a new data directory. The folder holds 50 invented files: 40 TXT, 4 MD, 2 PDF with `.pdf`, 1 PDF without suffix, 2 PNG, 1 MP3-named file that is not audio; plus one uploaded file (`/files`) and one made-up file ID. The text role points to the slow stub at 60 s, so that while the first 40 are final the last 10 are not.
- **Passes when:**
  - every version's `handOff` is the one AC-3 predicts (48 candidates `given` or `held`, none `dropped`, 2 PNG `not_a_candidate`, the upload `not_watched`, the made-up ID `unknown_version`); the MP3-named file is a candidate whose answer ends either final with a failed conversion or as a per-version `failure` with the service's code, never a defect;
  - polling all 52 every 2 s until every candidate is final, the 95th percentile of call times is at most 1 s while at most 10 are not final;
  - once all are final, 30 more calls cause 0 relayed service request lines in the server log (no `REQUEST_RECEIVED`, `wait RETURNED` or `REPLIED`; nothing else calls the service then) and 0 host lines other than failures; while conversions run, the relayed request lines per call are at most 6 times the number of versions not final (recorded, not a pass condition beyond that bound);
  - the host log has exactly one `HANDOFF_ENQUEUED` and one `OUTCOME` per candidate version, the same as without polling: the reads add none;
  - `note` for 5 TXT returns the markdown whose `sha256` equals `door.sqlite3`'s note for that item; for the PNG it returns `found: false`;
  - killing the worker (`SIGKILL` to the last `READY_VALIDATED` worker PID) gives `starting` within 2 s, calls during the outage answer every version with `handOff` and no `service`, `note` gives `pipeline_unavailable`; after `READY_VALIDATED` the calls answer again, and nothing fails with a defect throughout.
- **Trace:** no host line from the view except `VIEW_READ_FAILED` during the outage, if a read was in flight when the worker died.

### AC-10 · The module's instructions say how other server code reads the pipeline

- **Verified by:** the review reads `MOD/AGENTS.md` "Run with Knowledge OS" and `MOD/docs/architecture/MAP.md`.
- **Passes when:** they name `PipelineView` and its three operations, say the note is checked by its digest only, and drop the sentence "the note is not yet shown in Knowledge OS or readable through it" only once the app's route exists (until then they say other server code can read it through `PipelineView`).

## Scope of change

May change:
- `apps/server/src/PipelineView.ts` (new) and its tests; `Pipeline.ts` (provides both services, driver channel `view`); `PipelineQueue.ts` (the read-only accessors, drop records and admission counters, the `admitted` hook, the job's last refusal reason, the shared predicate's use in reconciliation); `PipelineProcess.ts` (the phase); `PipelineResult.ts` (optional `workers` in `Snapshot`); `PipelineClient.ts` (a quiet read that returns the decoded answer or the 404); `FolderWatch.ts` (the predicate moves into one exported function, same results; the two pass counters `passesStarted` and `passesHandedOff`, raised as N2 step 5 says);
- `MOD/scenarios/check_pipeline_view.mjs` (new); `MOD/AGENTS.md` "Run with Knowledge OS"; `MOD/docs/architecture/MAP.md`.

Must not change:
- the Python service and its contract `memory-os-door/2`;
- the hand-off, reconciliation, reporting and observation behaviour of SPEC-021 (a read is invisible to them);
- SPEC-013's closed sets;
- the application's code: `apps/server/src/ProcessingRoutes.ts`, `ProcessingState.ts`, `main.ts`, web files, `docs/development.md`, `docs/architecture.md`. This specification edits no paragraph of the last two.

Has to keep working: every host and module test, SPEC-021's acceptance, the T-003 and T-032 scenarios.

## Left for T-040

The feed (`changes`), reprocess (`again` with `full` or `describe`) and recovery as service methods, replacing the diagnostics channel as the only way; a queue position per version; a body-less batch read in the service, so one call costs one request and kept summaries can go; a read the service does not log; `previous_note` (SPEC-021 E) in `NoteRead`. They extend `PipelineView` with new methods and optional fields; the three methods here keep their meaning.

## Open questions

- [non-blocking] N1 now follows the application's specification wording (`down` kept through retries until ready; `starting` until the first start ends and after a ready worker's exit).
- [non-blocking] `not_watched` covers an upload, a file gone from its folder and a folder no longer watched; versions of the last two may have notes from earlier. `states` shows them without `service`, while `note` by content ID still finds any note the service holds.
- [non-blocking] The six relayed service lines of each read stay in the server log until T-040 (see "Not obtainable this week"). If the consumer needs them gone this week, that is a module change outside this step's frame (the Python service does not change for 2026-11-26), to be decided by the Orchestrator with the consumer.

- [non-blocking] Amendment of 2026-11-24 (the application's "labels never step back"): only N2 step 5's `not_offered` bullet and its summary sentence, AC-3's `not_offered` clauses, and the `FolderWatch.ts` entry of "May change" changed; the status is `draft` until a Verifier confirms these lines. It also answers the first non-blocking point of the reading below (conditions checked again after the 404).

### Reading (Verifier, Claude Opus 5.5, 2026-11-24)

Read once as a draft against `6678870` and N1–N3, then the corrected lines and the Architect's answers against the same code. Corrected by 6 findings, 2 of them blocking; all are answered. The finals cache is now exact: a summary is kept only when neither lane has a job and the per-digest admission counter is unchanged before the request and after the answer, and every host change of a final item starts with an admission (reconciliation's owed report included, `PipelineQueue.ts:599-601`). `dropped` is positive knowledge with closed reasons, and `given` with `known: false` no longer hides a dropped candidate beyond the current worker's reconciliation; the drop sources and `BlobStore.ts:178-181` are as cited. The root causes are in T-045. Remaining points:

- Amendment of 2026-11-24 (pass counters for `not_offered`) read and confirmed against `FolderWatch.ts`. The only code that changes a watched file's version or placement is the pass's change loop (`FolderWatch.ts:118-125`, called at `:218-242`). The only other file writer, `Upload.ts:126`, records a file with no folder, which is `not_watched`. Counters equal before the Lake read and unchanged after the 404 therefore exclude a version committed but not yet enqueued. The three earlier conditions are now re-checked after the 404, which closes my first note.
- [non-blocking] "Watched files change versions only through the folder watch" holds for the app's code. The sync server accepts pushed events from any local client (`SyncServer.ts`), but no client of the app sends file events. A version that arrived that way is never handed off, and `not_offered` is then the right answer.
- [non-blocking] How both sides get the same counters: `main.ts` does not change, so let `Pipeline.layer` provide them in the context it returns, and have `FolderWatch.ts` read them as `PipelineHandoff` is read today (a `Context.Reference` with a do-nothing default, which the server's composition overrides). Raise `passesStarted` and register the finalizer in one step that cannot be interrupted between them (`Effect.acquireUseRelease`), so `passesStarted` is never raised without a matching `passesHandedOff`.
- [non-blocking] AC-9's bound "relayed request lines per call at most 6 times the versions not final" counts lines the view cannot own: the queue's observers and the service poll the service at the same time and produce the same six lines. Record it as information, or count only lines whose operation answers the view's requests (the reply's `X-Operation-Id`, read afterwards from the log).

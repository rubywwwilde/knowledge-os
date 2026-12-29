---
id: SPEC-050
title: The web app shows each watched file's processing state on the folder's page and the note of the version a file's page shows
roadmap: R-05
status: ready
created: 2026-11-24
updated: 2026-12-15
---

Task: [T-060](../../tasks/done/T-060-show-processing-and-the-note-in-the-web-app.md). Decision: [DEC-050](../decisions/DEC-050-processing-state-and-notes-are-served-not-recorded.md). Related tasks of the shared-pipeline session: [T-040](../../tasks/done/T-040-show-every-file-and-stage-of-the-pipeline-to-a-status-screen.md) (status contract in the Python service) and [T-041](../../tasks/done/T-041-give-other-server-code-a-pipeline-service.md) (the `PipelineView` service the host's layer provides; that session's [SPEC-030](SPEC-030-a-pipeline-view-for-other-server-code.md)). Paths are relative to the repository root.

## Current state (checked in the code on 2026-11-24, `main` at `6678870`; the change is built on `d2ca293`)

- `apps/server/src/main.ts` serves `McpRoutes, SyncRoutes, ContentRoutes, FolderRoutes, UploadRoutes, WebApp`; each route file is `HttpRouter.use(...)` behind `LocalOnly.layer`. `Pipeline.layer` provides only `PipelineHandoff` (`FolderWatch.ts:59`); the service's origin and token exist only inside the `ready` callback of `startPipelineProcess` (`Pipeline.ts`).
- The hand-off predicate: text by `.txt`/`.md` (`FolderWatch.ts:231`), media by `mediaSuffix` (`FolderWatch.ts:56`), otherwise only a blob that starts with `%PDF-` (`PipelineQueue.ts:107`, private). A version that fails it ends in the host queue `not_pdf` (`PipelineQueue.ts:352`) and is never submitted; nothing outside the server's log says so. Only a new version is handed over (`FolderWatch.ts:224`), not a new placement of the same version.
- The host queue (`PipelineQueue.ts`) holds jobs in memory by key `digest` or `digest:media`, states `intake | delayed | submitting | submitted | observing | ended` (`:82`); an ended job leaves the map. Up to 100,000 waiting, 4 submissions and 4 observations at once. Reconciliation covers only folders with `asked === true` (`Pipeline.ts:36`).
- `PipelineClient.lookup` is `GET /v1/notes/{sha256}?wait_seconds=0`; `undefined` on 404 `item_not_found`. Every answer carries the whole note (up to 16 MiB) and `"workers": [worker_state]` (`door.py:422`), which the host's `Snapshot` schema does not decode today. A digest not yet taken in answers `reason: queued`, `kind: null`, `epoch: 0`, `item_id: null` (`door.py:425`). A read of a digest whose last submission was refused at take-in answers that refusal's code (`door.py:441`) until the service restarts. During a reprocess an item answers `previous_note` (`door.py:451`).
- Web: the folder page lists files through `ObjectList` with `fileColumns` (`fileColumns.tsx`), whose cells read each file's `FileFacts` (`id`, `version.contentId`, `folderId`, `path`, `gone`) by a live query; rows are windowed (`dataTable.tsx`: row 36 px + 2 px gap, overscan 12). The file page shows `FileRows`, `FileContent` (text as the first 64 kB in a `<pre>`, keyed by content ID) and `FolderFiles` (`objectPage.tsx`). Server data is fetched from the page's own origin (`files.ts`). The Vite proxy (`vite.config.ts`) passes `/sync`, `/mcp`, `/content`, `/folders`, `/files`.
- e2e tests start `node src/main.ts` with an empty `DATA_DIR` and `childEnv` (`e2e/childEnv.ts`: no `OPENAI_API_KEY`, no `MEMORY_OS_*`), so the server starts the pipeline as a child (`e2e/fixtures.ts`).

Not checked: whether `uv` is on the `PATH` of the CI runners, so whether the pipeline starts in e2e; the timing of the first `uv sync` on the stand; the browser's cost of a `<pre>` with several MB of text.

## Dependencies

The service `PipelineView` (the facts below) is the pipeline layer's: the shared-pipeline session's file `apps/server/src/PipelineView.ts` (Schemas, errors, the tag), provided by their `Pipeline.layer` beside `PipelineHandoff`, as their [SPEC-030](SPEC-030-a-pipeline-view-for-other-server-code.md) (T-041) specifies. Our route imports it, and our tests give it a fake layer. What the layer answers for a version that is not the file's current one in the server's Lake (its own state by digest when the server has its bytes, `unknown_version` when it has not) is the layer's behaviour, accepted in that session's specification; our route passes it through.

## What the route needs from the pipeline layer

The facts our route and page rely on. The shared-pipeline session has adopted them as its service `PipelineView` (names as in its [SPEC-030](SPEC-030-a-pipeline-view-for-other-server-code.md); where a name differs, theirs wins and only our imports follow). Our code is tested with a fake of it.

**N1 · Availability.** `availability: Effect<Availability>`, answered from memory, never a request.
`Availability` is one of: `{ state: "starting" }` (from the server's start until its first start of the pipeline ends, and during a start after a worker that was ready has exited); `{ state: "ready" }`; `{ state: "down", reason }` after a start failed, kept through the following retries until a start reaches ready, `reason` being the last stable code the layer logged (`environment_sync_failed`, `startup_timeout`, an exit reason, …); `{ state: "stopping" }`.

**N2 · Versions' states without notes.** `states(versions: ReadonlyArray<{ fileId, contentId }>)` with 1 to 200 versions: `Effect<{ availability: Availability; versions: ReadonlyArray<VersionView> }, InvalidRequest>`, one `VersionView` per asked version, in the asked order. `InvalidRequest` (`empty`, `too_many`, `invalid_content_id` with the index) only for an empty list, more than 200, or a `contentId` that is not `sha256:` and 64 lowercase hex digits. A failure of one version never fails the batch.

`VersionView`:
- `contentId` as asked.
- `handOff` — the host's own view, available whatever the availability:
  - `{ kind: "not_handed_over", reason }`: the host does not give this version to the service. `reason` is `not_a_candidate` (not text, not media, no `%PDF-` prefix — the hand-off predicate, applied by the layer, not copied by us), `blob_unreadable`, or `not_watched` (the file is not placed in a folder the server watches now: an upload, a file gone from its folder, a folder no longer watched). No `service` part is given for it.
  - `{ kind: "held", where, refusal? }`: the version is in the host's in-memory queue and the service does not have it yet; `where` is `intake`, `retry_wait` (with the last refusal's code) or `submitting`.
  - `{ kind: "given" }`: every candidate of a watched folder that this server process is not holding and has not dropped, whether or not this process handled it (after a server restart, for instance, every version reconciliation found final, and every version it has not reached yet); the service's answer is the authority.
  - `{ kind: "unknown_version" }`: the server's copy of the Lake has no such file, or the file's current version is another one and the server has no bytes for the asked content: the browser is ahead of the server. A version whose read threw inside the layer is also answered `unknown_version`, together with `failure: { reason: "unexpected", retryable }`; with a `failure` present the version is not "behind" (mapping line 2).
  - `{ kind: "dropped", reason }`: a candidate this server process has stopped handing over, or that its layer has established the service does not have while nobody holds it; `reason` from the host's closed list (`dispatch_failed`, `lookup_failed`, `overflow`, `not_offered` — a candidate the host was never given, such as a rename to a candidate name — and codes still to come). It waits for the next start of the pipeline's worker. A read never admits work (the shared-pipeline session rejected re-admission on a read); the causes are fixed in that session's later task.
  `dropped` is positive knowledge: this process stopped handing the version over, or its layer established that the service does not have a candidate nobody holds. A candidate nobody ever offered reads `given` with `known: false` until the layer calls it `dropped` (`not_offered`) or our 60-second rule (mapping line 9) does.
  The predicate is applied to the file's placement path in the server's copy of the Lake, as reconciliation applies it; the `%PDF-` verdict of a content may be remembered for good (content never changes).
- `service` — present when `handOff.kind` is `given` or `held` with `where: "submitting"` and the availability is `ready`:
  - `{ known: false }` for 404 `item_not_found`;
  - `{ known: true, itemId, epoch, kind, final, state, stage, reason, convert: { state, reason?, model? }, describe: { state, reason?, model? }, note: { sha256, bytes } | null, running }`, the service's fields with the same meaning as its item answer, `itemId` and `kind` null while the service has not taken the version in, `note` without its body, and `running` = `"convert"` or `"describe"` when the service's worker is on this item and that step now, else `null` (a worker taking in a submission, `working` without an item, is `null`).
  - Any `convert.state` the service may send is accepted, including `skipped` with reason `unsupported_source` (the formats session's planned host table, where every placed file gets an item).
- `failure` — present instead of `service` when this version's read failed: `{ reason, retryable }`. `retryable: true` for `transport_failed`, `request_timeout`, `door_busy`, `queue_full`, `stopping`; `false` with the service's stable code when the service refused the read (such as a retained take-in refusal) or `invalid_response` when its answer could not be decoded.

Cost bounds, because the page asks up to once a second per open tab while new rows are drawn (a scroll), and every 2 seconds while drawn rows are in progress:
- One call for up to 200 versions; the host-side parts are in memory, except one 5-byte read per content not yet judged.
- No note body crosses the seam in N2, and none is kept by the layer after the call.
- Before T-040 the layer may read item by item: at most 8 service requests at once, and a version the service has already answered `final` costs no service request on a later call in the same server process (unless a reprocess was asked for it). After T-040 one call costs at most one service request. A `held`, `dropped`, `not_handed_over` or `unknown_version` version costs no service request. Until T-040 each service read makes the host's log carry six relayed lines of the service: at a 2 s poll about 3 lines per second per non-final drawn row (accepted).
- For 50 versions of which at most 10 are not final, a call answers within 1 s on loopback (95th percentile), the note bodies the service sends included.
- A successful read is not logged by the host at importance 7 or above; a failed one is, once, with digest and reason.

**N3 · One version's note.** `note(contentId): Effect<NoteRead, NoteUnavailable>`.
`NoteRead` is `{ found: false }` (no item, or an item with no note yet) or `{ found: true, epoch, final, sha256, markdown, describe: { state, reason?, model? } }`, where the layer has checked that the SHA-256 of `markdown` equals `sha256` and that the item's digest is the asked content's. It answers for any content the service knows, `not_watched` ones included. `NoteUnavailable` is `{ reason, retryable, availability? }` with the same codes as N2's `failure`, plus `pipeline_unavailable` (with the availability), plus `note_digest_mismatch`. One service request per call; the body (up to 16 MiB) is passed through once and not kept.

Not needed now: the feed, a reprocess, the queue's order, `previous_note`. When T-040 adds a position in the queue, `VersionView.service` may gain `position`; the page ignores fields it does not know.

## Reported to the shared-pipeline session

Versions a candidate of a watched folder can be left in, not held by the host and unknown to the service, until the next start of the pipeline's worker (that session's code, read on 2026-11-24 against `6678870`): a submission that throws ends the job `dispatch_failed` (`PipelineQueue.ts:372`); a blob the dispatcher cannot open ends it `unreadable_blob`, and a malformed content ID is refused `invalid_content_id` (`:458`); past 100,000 waiting a version is not kept, `HANDOFF_OVERFLOW` (`:473`), and found again only after the intake drains; a reconciliation's failed lookup counts `lookup_failed` (`:582`) and leaves the version; a rename that makes a non-candidate placement a candidate (`x.bin` to `x.txt`) hands nothing over, because only a new version is handed (`FolderWatch.ts:224`), and the next reconciliation is the only way in. That session answers these with the `dropped` kind (N2) and fixes the causes in a later task of its own; our page shows each as "Not handed over" with its reason (mapping line 3).

## What we build

### Server: two routes (new file `apps/server/src/ProcessingRoutes.ts`)

Both behind `LocalOnly.layer`, both answer `Cache-Control: no-store` and `X-Operation-Id: <uuid>` (the operation of this request, also in its log events). A refusal is `{ "message": … }` in words for the person, as `FolderRoutes.ts` answers.

**`POST /processing`** with body `{ "versions": [{ "fileId": string, "contentId": string }, …] }` (1–200 entries).
- 200: `{ "pipeline": Availability, "versions": [Processing, …] }` in the asked order.
- 400: the body is larger than 64 kB, is not that shape, is empty, has more than 200 entries, has a `fileId` longer than 64 characters, or names a malformed content ID.
- No 5xx for a pipeline that is down: that is an answer (`pipeline.state`, and each row's state).
- 502: `{ "message" }` when the view answers a different number of versions than asked (logged `REQUEST_REFUSED reason=view_mismatch` at importance 10).

`Processing` is `{ contentId, state, why?, running?, final, note: boolean, noteSha256? }` (`why` omitted where the table has "—", `running` omitted unless true; the refusal code of a `retry_wait` version is not carried) with `state` from the closed list below, computed by a pure function `processingOf(view, availability, firstUnhandedAt, now)`, where `now` is read by the route from Effect's `Clock` (so the 60 s rule of lines 8–9 is tested with a fixed time, and through the route with a test clock) in `apps/server/src/ProcessingState.ts`.

**`GET /notes/<content ID>`**, such as `/notes/sha256:9f86…`: the note of that content, whatever file it belongs to (the address names the content, as `/content/<content ID>` does).
- 200: `{ "contentId", "epoch", "final", "sha256", "markdown", "processing": Processing }` where `processing` is the state the note belongs to, computed by `processingOf` as for a converted version (`given`, convert `done`) from N3's `describe` and `final` ( `running` is not told here).
- 404: `{ "message": "The pipeline has no note for this version yet." }` for N3 `found: false`.
- 400: a malformed content ID.
- 503: `{ "message", "pipeline": Availability }` when the pipeline is not ready (`pipeline_unavailable`, whatever its `retryable`), or the read failed with `retryable: true`.
- 502: `{ "message" }` for a non-retryable read failure other than `pipeline_unavailable`, or `note_digest_mismatch` whatever its `retryable`; the code is in the log, not in the message.

Nothing is written to the Lake, to the server's data directory or to a store of the route's own. The route keeps in memory only, per version key (the file's ID and the content's digest together), the last state it answered, the time of that answer, and, while it answers `given` with `known: false` (lines 8–9), the time of the first such answer (Effect `Clock`); at most 50,000 keys, oldest dropped. The 60-second mark is cleared as soon as that version's answer is anything else, and also when the previous answer for the key is more than 30 s old (no page was asking meanwhile, so the mark says nothing about now). Two files with the same bytes therefore keep separate states and marks.

### The closed list of states and the mapping

Nine states: `queued`, `converting`, `enriching`, `ready`, `ready_base`, `not_read`, `not_supported`, `not_handed_over`, `unavailable`. Evaluated in this order; the first matching line wins. `S` is `view.service` when `known: true`.

| # | Condition | `state` | `why` | `final` | Column label | Cell title (tooltip) |
|---|---|---|---|---|---|---|
| 1 | `handOff.kind = not_handed_over` | `not_a_candidate`: `not_supported`; `not_watched`: `not_supported`; `blob_unreadable`: `unavailable` | its `reason` | `not_a_candidate`: true; `not_watched`: false; `blob_unreadable`: false | Not supported / Not supported / Can't tell now | `not_a_candidate`: "Knowledge OS doesn't read this kind of file yet." `not_watched`: "Only files of a watched folder are processed." `blob_unreadable`: "The server can't read this file's bytes now. Asked again shortly." |
| 2 | `handOff.kind = unknown_version` and no `failure` on the version | `unavailable` | `server_behind` | false | Waiting for the server | "The server hasn't got this version yet." |
| 3 | `handOff.kind = dropped` | `not_handed_over` | its `reason` | false | Not handed over | "Not handed to the pipeline (<reason words>). The server tries again when the pipeline next starts." |
| 4 | availability is not `ready` | `unavailable` | `pipeline_starting` / `pipeline_down` / `pipeline_stopping` | false | Pipeline starting / Pipeline not running / Pipeline not running | "The pipeline is starting." / "The pipeline isn't running (<reason>). The server starts it again by itself." / "The pipeline is stopping." |
| 5 | `handOff.kind = held` and `where ≠ submitting` (the pipeline is `ready`, by line 4) | `queued` | `host_queue` | false | Queued | "Waiting to be handed to the pipeline." |
| 6 | `failure` with `retryable: true` | `unavailable` | `failure.reason` | false | Can't tell now | "The pipeline didn't answer (<reason>). Asked again shortly." |
| 7 | `failure` with `retryable: false` | `not_read` | `failure.reason` | true | Not read | "Not read: <reason words>." |
| 8 | `service.known = false` and the route's first `not_handed_yet` answer for this version key (file and digest) is less than 60 s old (or this is it) | `queued` | `not_handed_yet` | false | Queued | "Waiting to be handed to the pipeline." |
| 9 | `service.known = false` otherwise | `not_handed_over` | `not_handed_yet` | false | Not handed over | "The server hasn't handed this file to the pipeline yet. It tries again when the pipeline next starts." |
| 10 | `S.itemId` is null (the service answers `reason: queued`, `kind` null, `epoch` 0) | `queued` | `pipeline_intake` | false | Queued | "In the pipeline's queue." |
| 11 | `S.convert.state = skipped` and `S.convert.reason = unsupported_source`, or `S.convert.state = unsupported` and reason `unsupported_format` | `not_supported` | that reason | true | Not supported | "Knowledge OS doesn't read this kind of file yet." |
| 12 | `S.convert.state` is `failed`, or `unsupported` with another reason (such as `empty_source`) | `not_read` | `S.convert.reason` | true | Not read | "Not read: <reason words>." |
| 13 | `S.convert.state = waiting` and `S.running = convert` | `converting` | — | false | Converting | "Converting now." |
| 14 | `S.convert.state = waiting` | `queued` | `pipeline_queue` | false | Queued | "In the pipeline's queue." |
| 15 | `S.convert.state = done`, `S.describe.state = done` | `ready` | — | true | Ready | "Converted and enriched." |
| 16 | `S.convert.state = done`, `S.describe.state = skipped` | `ready_base` | `S.describe.reason` | true | Not enriched | reason words |
| 17 | `S.convert.state = done`, `S.describe.state = failed` | `ready_base` | `S.describe.reason` | true | Not enriched | "Enrichment failed (<reason words>). The note without enrichment is shown." |
| 18 | `S.convert.state = done`, `S.describe.state = waiting`, `S.final = true` | `ready_base` | `S.describe.reason` (`not_described`) | true | Not enriched | "No text model is set, so it isn't enriched." |
| 19 | `S.convert.state = done`, `S.describe.state = waiting`, `S.final = false` | `enriching` | — | false | Enriching (`running = describe`) / Waiting to enrich (else) | "Converted; enriching now." / "Converted; waiting to be enriched." |
| 20 | anything else | `unavailable` | `unexpected_state` | false | Can't tell now | "The pipeline gave a state Knowledge OS doesn't know. Asked again shortly." (logged at importance 10, once per change of that version's state) |

A `failure` on the version wins over `unknown_version`: the layer answers a version whose read threw inside it as `unknown_version` with `failure: { reason: "unexpected", … }`, and that version goes on to lines 4–7 (the pipeline's state while it is not ready, then "Can't tell now" when retryable, "Not read: an error in the pipeline." when not), never to line 2; `not_handed_over` and `dropped` keep their precedence. Lines 1–3 do not depend on the pipeline and come before the availability line: a dropped version keeps "Not handed over" whatever the availability, since its tooltip already says it waits for the next start. A held version is evaluated after the availability line (line 4): a queue that cannot move does not read as a queue, so while the pipeline is not `ready` a held row shows the pipeline's state, and "Queued" only when it is `ready`. A dropped version meets line 3 at once. Lines 8–9 cover `given` + `known: false`: the moment between the hand-off and the take-in, or a candidate nobody offered that the layer has not yet called `dropped`; after 60 s line 9 says "Not handed over". After a server restart the rows of AC-3 are `given`: lines 4 then 10–20 apply (the pipeline's state before ready, the service's final answer after). `not_handed_over` is not terminal: it is asked again every 10 s.

`running` is `true` only in lines 13 and 19 with `S.running` naming that step. `note` is `true` when `S.note` is present (lines 15–19; in 19 it is the base note).

The same bytes placed both at a text path and at a media path are two host lanes but one service item per digest: both rows show that item's state and the panel its note. Accepted as rare; `fileId` does not decide it.

Reason words: a fixed table in the web app — `model_not_configured`/`not_described` "no text model is set", `no_eligible_text` "no text to enrich", `speech_text_not_authorized` "the recording isn't approved for the text model", `model_refused` "the model refused", `model_answer_invalid`/`model_answer_truncated` "the model's answer was unusable", `model_timeout`/`media_timeout` "it took too long", `model_unreachable` "the model couldn't be reached", `empty_source` "the file is empty", `invalid_text_encoding` "the text isn't UTF-8", `malformed_pdf` "the PDF is damaged", `encrypted_pdf` "the PDF is encrypted", `source_limit`/`page_limit`/`character_limit`/`media_limit` "the file is too large", `no_audio_stream` "no sound track", `no_speech` "no speech found", `source_changed`/`source_missing` "the file changed while it was read", `attempts_exhausted` "it failed three times", `unexpected` "an error in the pipeline", `dispatch_failed` "the hand-off failed", `unreadable_blob` "the server couldn't read the file", `overflow` "too many files were waiting", `lookup_failed` "the pipeline couldn't be asked", `not_offered` "the server never offered it, for example after a rename". Any other code the service or the host can send (the host's `serviceReasons`, a `dropped` reason added later) is shown as the code itself; that is accepted. Words never come from the service.

The browser cannot tell lines 16–18 apart, so a `ready_base` tooltip is chosen from `why` alone: `not_described` and `model_not_configured` read "No text model is set, so it isn't enriched."; the model-failure codes (`model_refused`, `model_answer_invalid`, `model_answer_truncated`, `model_timeout`, `model_unreachable`, `attempts_exhausted`, `unexpected`) read "Enrichment failed (<reason words>). The note without enrichment is shown."; any other code reads "Not enriched: <reason words>."

A version is terminal when its answer says `final: true`: `ready`, `ready_base`, `not_read`, and `not_supported` only for `not_a_candidate` (line 1) or the service's `unsupported_format` / `unsupported_source` (line 11). `not_supported` for `not_watched` is not final (a folder just added may be missing from the layer's list for a moment, a folder may be watched again) and is asked again at the 10 s cadence; for an upload in `#file`'s table this costs a request answered from the host's memory, with no service read. `blob_unreadable` (an I/O failure) and line 20 are `unavailable`, not final, asked again at the 10 s cadence. The others change by themselves.

### Web: the column "Processing"

- A column `file:processing`, label "Processing", in `#file`'s table and therefore on the folder's page, placed first after Name (first in `fileColumns.tsx`'s list), so a person sees each file's name and state together without scrolling sideways. It is at most 170 px wide. It cannot be sorted (no `sortValues`), it can be hidden; its icon is the Implementer's choice. An empty cell for a file with no version. Before the store's first answer about a version its cell is empty; it shows a label within 3 s of its row being drawn while the row stays drawn and the server answers within 1.9 s, and "Can't tell now" once a request fails. A file gone from its folder or in a folder no longer watched shows "Not supported" ("Only files of a watched folder are processed."); the folder page lists neither gone nor trashed files, so this is seen only in `#file`'s table.
- `fileColumns.tsx`: one import of `ProcessingCell` from the new `processingColumn.tsx`, and one entry first in its `columns` list, written as an object literal `{ spec: { id, label, icon, width, hideable: true }, cell: (facts) => <ProcessingCell facts={facts} /> }`, not through its `column` helper (which always sets `sortValues`); its head comment gains a sentence.
- The cell shows the label of its state, with the tooltip text; `not_supported`, `not_read`, `not_handed_over` and `unavailable` are visually distinct from progress states (existing muted/warning text styles).
- Requests (new `apps/web/src/processing.ts`): one module-level store for the whole page session, shared by every table and the note panel, living until the page reloads (`pages.tsx`, `folderFiles.tsx` and `objectPage.tsx` give no place for a provider). It is not a Lake read and calls no operation, as `files.ts` fetches from the page's own origin. A drawn cell or panel registers `{ fileId, contentId }` from its live `FileFacts` and unregisters on cleanup; registrations are counted, so the same version drawn in two tables and the panel is asked once and stays asked until the last one leaves. A request names registered versions that are open or due for a recheck, so rows that left the window meanwhile are not asked. The starts of two requests of one tab are at least 1 s apart. A new registration is asked 100 ms after it arrives, or, if that is sooner than 1 s after the last request started or a request is in flight, as soon as both allow: a registration arriving while a request is in flight is asked right after that request ends (subject to the 1 s floor), never left for the next slow poll. So a row that stays drawn shows a label within 3 s of being drawn while the server answers within 1.9 s. Besides new registrations, the store asks:
  - every 2 s while at least one of them is in a progress state (`queued`, `converting`, `enriching`) and the pipeline is `ready`, or while the pipeline is `starting` (the route then answers from memory, with no service read), so rows show their states within about 2 s of the pipeline becoming ready;
  - every 10 s while the pipeline is `down` or `stopping`, after a failed request, or while none is in a progress state but one is not final in another state — `not_handed_over`, `unavailable` (including `blob_unreadable` and `unexpected_state`) or `not_supported` for `not_watched` (the pipeline `ready`);
  - not at all while all registered versions are terminal with no recheck due, or while the document is hidden; a new registration (as above) or the document becoming visible sends one request as soon as the 1 s floor allows.
- The rule on terminal states: the store judges a version terminal by the answer's `final`, not by its `state`; the store keeps the terminal answer while the pipeline restarts. A rename or an observed note for the same bytes can require a bounded recheck under [SPEC-051](SPEC-051-a-file-uploaded-in-the-app-is-processed.md). While a recheck is pending, the last answer remains visible. After a reload every version is unknown again, and while the pipeline is not ready every supported row shows the pipeline's state.
  - Numbers: about 25 rows on screen plus up to 24 overscan, so at most about 50 versions per request (never more than 200: with more than 200 registered versions not terminal, one request carries 200, those never asked or asked longest ago first, and the rest wait for the next request a floor later, so such a set is asked in turns at about one request per second instead of one per 2 s), at all times at most one request started per 1 s per tab (a fast scroll through 5,000 rows, about 22 s, sends at most about 22 requests), and, while no new row is drawn, at most one per 2 s while a drawn row is in progress and none once every drawn row is terminal and its rechecks are done; a request carries no note body; a scrolled-through folder of 10,000 files asks only about the drawn rows not yet terminal. Known cost until T-040: each service read makes the host's log carry six relayed lines, so about 3 log lines per second per non-final drawn row at the 2 s poll; `held` and `dropped` rows cost no service read.
  - At most one `POST /processing` is in flight per tab; the next poll waits for its answer or its limit. Each `POST /processing` has a 10-second limit; passing it is a failed request, and an answer that arrives later is ignored. A failed request (network, non-2xx, limit passed) keeps the last answers on screen, marks the non-terminal and never-answered cells "Can't tell now", and retries after 10 s.
- `folderFiles.tsx`, `pages.tsx`, `dataTable.tsx`, `addFolder.tsx` are not changed.

### Web: the panel "Note" on a file's page

- A framed panel "Note" under "Content" (new `apps/web/src/notePanel.tsx`; one line in `objectPage.tsx`), for a file with a version; keyed by the content ID of the version the page shows, as `FileContent` is.
- It reads through a source interface (new `apps/web/src/noteSource.ts`): `noteOf(fileId: () => string, contentId: () => string): Accessor<NoteView>`, where `NoteView` is `{ status: "waiting", processing } | { status: "shown", processing, markdown, sha256 } | { status: "none", processing } | { status: "error", message }`. The panel reads nothing else. The only implementation for this run, `serverNotes`, takes the state from the processing store (the panel registers its version) and fetches `GET /notes/<content ID>` when the state says `note: true` and its `noteSha256` differs from the shown one, and once for a `not_supported` version whose `why` is `not_watched` (a file gone from its folder or in a folder no longer watched may still have a note); for `not_supported` with `not_a_candidate`, and for `unavailable` with `blob_unreadable`, it asks nothing; it checks that the answer's `contentId` is the asked one and, when the state named one, that `sha256` equals `noteSha256`, or shows nothing of it. The fetch rule, complete:
  - It fetches when the state says `note: true` and its `noteSha256` differs from the digest of the note shown, or once for `not_watched` as above; a note shown is not fetched again for the same digest.
  - A failure (network, the 10-second limit, 5xx, a `contentId` or digest mismatch) keeps the note already shown, if any, with the line "The newer note couldn't be read yet; asked again shortly." when the state names another digest; with no note shown it shows "The note couldn't be read from the server. Asked again shortly."
  - A 404 while the state says a note exists shows "The note isn't there yet." (or keeps the note shown).
  - After each failure or such a 404 the panel fetches again 10,000 ms later, while it is on a visible tab, and not sooner whatever the state answers bring in between; a 404 for `not_watched` (no note) is not retried. Where the note lives for good is the owner's open choice; another implementation (for instance a Lake read) replaces `serverNotes` in `noteSource.ts` and the panel does not change.
- Before the store's first answer about its version the panel says "Waiting for the pipeline's answer." A `GET /notes` has the same 10-second limit; passing it is a failure under the fetch rule above ("The note couldn't be read from the server. Asked again shortly." with no note shown).
- What it shows, by state:
  - `queued`, `converting`, `not_handed_over`, `unavailable`: one sentence, the column's tooltip for that state, and no note: "Waiting to be handed to the pipeline." (`host_queue`, `not_handed_yet`); "In the pipeline's queue." (`pipeline_intake`, `pipeline_queue`); "Converting now."; "Not handed to the pipeline (<reason words>). The server tries again when the pipeline next starts." or "The server hasn't handed this file to the pipeline yet. It tries again when the pipeline next starts." (`not_handed_yet`); "The server hasn't got this version yet." (`server_behind`); "The pipeline is starting."; "The pipeline isn't running (<reason>). The server starts it again by itself."; "The pipeline is stopping."; "The pipeline didn't answer (<reason>). Asked again shortly." (other `unavailable`); after a failed request "The server didn't answer. Asked again shortly." The label is not repeated before it. A note already shown on this page stays shown while the pipeline restarts.
  - `enriching`: the base note, with the line "Enriching; this is the note before enrichment." It is replaced by the enriched note when the state becomes `ready`.
  - `ready`: the note.
  - `ready_base`: the note, with the line naming why it isn't enriched (lines 16–18 words).
  - `not_read`: "Not read: <reason words>." No note.
  - `not_supported`: the column's tooltip for its `why`, no note; only for `not_watched` with a note found, that note with "This file isn't watched now; this is its last note."
  - A 404 from `/notes` while the state says a note exists: "The note isn't there yet." (or the note shown is kept), and the note is asked again under the fetch rule above: 10 s after each failure.
  - During a reprocess (not started from this app; out of scope) the version's state is `queued`/`converting`/`enriching` and the panel shows no note or the base note, not the earlier one (`previous_note` is not read).
- The note is shown as text in a `<pre>`, as `TextShown` shows text: no Markdown is rendered, no HTML is run, no link is followed. Up to the first 2,000,000 characters are shown; a longer note shows that part and a line "The first 2,000,000 characters of N."
- A replaced file: the page's version changes, the panel is rebuilt for the new content ID, and until the new version has a note it shows the new version's state; the earlier version's note is never shown under the new version.

### Plumbing

- `apps/server/src/main.ts`: `ProcessingRoutes` added to `Layer.mergeAll`; `PipelineView` comes from the pipeline layer already provided there.
- The path `/processing` and the prefix `/notes` are added to the Vite proxy (`vite.config.ts`), to the lists of the server's own paths in the comments of `vite.config.ts`, `main.ts`, `WebApp.ts`; in `docs/development.md` the `WEB_DIR` paragraph of `## Start and restart` and the Tailscale paragraph of `## Other devices` (both list the server's own paths), and `## The pipeline` (a sentence: the folder page shows each file's processing and the file page its note); in `docs/architecture.md` the first paragraph of `## Files on the server` (the note becomes readable through the server, replacing "is not yet shown … cannot be read through it") and `## The web app` (the processing store and the note panel).

### Log

States are computed and logged only when a page asks: with no page open there is no `PROCESSING_CHANGED`, and the pipeline service's own events are the history of processing. Events through `pipelineTrace` (JSON lines on the server's stderr), function `ProcessingRoutes`; fields are identifiers, counts, states and reason codes; never a path, a file name, note text or a token. `digest` is always the raw 64-hex form the host's own events use, not the content ID.

- `PROCESSING_READ` (6) per `POST /processing`: `operation_id`, `versions`, `pipeline` (availability state), counts per state, `elapsed_ms`.
- `PROCESSING_CHANGED` (8) for each version key (file and content) whose answered `state` (not `why`) differs from the one this server process last answered for that key: `operation_id`, `digest`, `file_id` (the Lake object's ID, an identifier, as the module's "Trust" allows; never a name or path), `from` (`none` for the first answer about that key in this server process), `to`, `why`, `running`.
- `PIPELINE_SEEN` (9) when the availability either route answers changes (`/notes` answers one with a 503): `from` (`none` for the first answer of the process), `to`, `reason`.
- `STATE_UNEXPECTED` (10) for every version that maps to line 20 (a `given` or `held submitting` one with neither `service` nor `failure` included), once per change of that version key's (file and digest) state: `operation_id`, `digest`, `hand_off` (the kind), and `convert_state`, `describe_state`, `final` only when a service item is known.
- `NOTE_SERVED` (8): `operation_id`, `digest`, `epoch`, `note_sha256`, `bytes`, `state`.
- `NOTE_ABSENT` (9) for the 404 and every 503: `operation_id`, `digest`, `reason` (`no_note`, `pipeline_unavailable`, a read failure code), `status`. `/notes` does not change the states the route remembers.
- `NOTE_FAILED` (10), only for a 502: `operation_id`, `digest`, `reason`, `retryable`.
- `REQUEST_REFUSED` (9): `operation_id`, `route` (`POST /processing` or `GET /notes`), `reason` (`body_too_large`, `malformed_body` — a body of the wrong shape, an empty list or an over-long `fileId` —, `too_many_versions`, `invalid_content_id`); at importance 10 with `view_mismatch`.

## Acceptance criteria

The stand for every criterion, unless it says otherwise: a new empty `DATA_DIR` and `BLOB_DIR`; servers started from the project's launch configuration without the checker's own `OPENAI_API_KEY` or `MEMORY_OS_*`, with only these set: `MEMORY_OS_TEXT_MODEL` and `MEMORY_OS_TEXT_ENDPOINT` (the text model), `OPENAI_API_KEY` loaded as the repository says; for the recording `MEMORY_OS_WHISPER_MODEL` naming the preinstalled weights by an absolute path, `ffmpeg` and `ffprobe` on the server's `PATH`, `MEMORY_OS_SPEECH_TEXT_MODEL` and `MEMORY_OS_SPEECH_TEXT_ENDPOINT`, and `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256` set to the SHA-256 of the invented `talk.wav`, computed before the server starts; `MEMORY_OS_PAGE_MODEL` and `MEMORY_OS_PAGE_ENDPOINT` only if the invented PDF has pages without native text. The web app is opened in a real Chrome (`docs/development.md`, "Checking a change in the running app"). A new folder outside both directories holds invented files: a PDF of at least 3 pages with native text (`book.pdf`), a Markdown file of at least 2,000 characters that does not start with `<html`, `<head`, `<body`, `<!doctype html` or `<?xml` and contains in its body the text `<b>x</b>` and a script line with an effect a check can observe, such as `<script>window.memoRan = true</script>` (`memo.md`), a WAV recording of 20–60 s of speech (`talk.wav`), and a file of an unsupported kind whose bytes do not start with `%PDF-` (`data.bin`). Every note of the stand is shorter than 2,000,000 characters. The folder is added in the app with "Add folder".

"The pipeline's ready", where a criterion times from it, is the `timestamp` of the host's own event `WORKER_STATUS` (function `PipelineProcess`, `apps/server/src/PipelineProcess.ts`), which the host writes when the worker has answered its status and just before it hands the worker to the queue, whether or not a page is open. It is compared with the time at which the Verifier's polling of the page (every second or faster) first sees the rows' states; `PIPELINE_SEEN` is not used for timing, since a page's request writes it.

### AC-1 · The folder page's "Processing" column shows each supported file pass its states to "Ready", and the unsupported file as not supported

- **Verified by:** the invented files are in the new folder when it is added in the app ("Add folder"); within 5 s of adding it, open the folder's page and keep it open, then record each row's "Processing" cell every 2 s (accessibility tree or screenshot) until all are terminal or 40 minutes pass. States are computed and logged only while a page asks, so the page must be open before the states are recorded; a rerun needs fresh invented files (new digests).
- **Passes when:** `data.bin` shows "Not supported" within 10 s of its row appearing and never another label; each of `book.pdf`, `memo.md`, `talk.wav` shows at least one of "Queued", "Converting", "Enriching" / "Waiting to enrich" before it shows "Ready"; the labels seen per file follow the order queued → converting → (enriching) → ready with no step back; all three end at "Ready"; no cell of a row that stays drawn is empty more than 3 s after its row is drawn, and none shows a label outside the closed list; on the folder's page as first opened in a window of 1,280 × 720 (the sidebar as the app opens, default columns, no column widened, no horizontal scroll), the Name and Processing cells of every row on screen lie horizontally inside the table's visible area.
- **Trace:** for each of the three digests, `PROCESSING_CHANGED` events whose `to` values follow the same order and end at `ready`, correlated by `digest` with the host's `HANDOFF_ENQUEUED`, `SUBMITTED` and `OUTCOME`; for `data.bin`'s digest, one `PROCESSING_CHANGED from=none to=not_supported why=not_a_candidate` and the host's `PREFIX_SKIPPED reason=not_pdf`.

### AC-2 · The file page shows the enriched note of each of the three supported files, as text, of the version shown

- **Verified by:** open each of the three files' pages after AC-1; read the "Note" panel; independently read the service's item for the same digest through its own HTTP service or SQLite on the stand (a means this change did not add).
- **Passes when:** each panel shows the whole note text, whose SHA-256 equals the service's current `note.sha256` for that content's digest; the text starts with the note's YAML header (`---`) and the header's `sha256` equals the digest of the version's content ID; each note is enriched: the PDF's and the text's header names the text model (`enriched_by` or the section map), the recording's header carries `speech_guide_version` and `enriched_by`; `memo.md`'s note shows `<b>x</b>` and its script line as characters and runs nothing: the script line's effect is absent (for the example, `window.memoRan` is undefined), no `<b>` or `<script>` element is inside the panel, no `pageerror`, no dialog; `data.bin`'s page shows "Knowledge OS doesn't read this kind of file yet." and no note, makes no `GET /notes` request, and logs no console error for the app's requests to `/processing` and `/notes` (a favicon 404 on a fresh load does not count).
- **Trace:** one `NOTE_SERVED` per page open of the three with `digest`, `note_sha256` equal to the shown text's SHA-256, `bytes` equal to its UTF-8 size; no `NOTE_ABSENT` for `data.bin`'s digest.

### AC-3 · After a restart of the server the states and notes are still there

- **Verified by:** after AC-2, record each file's label and note SHA-256 and the service's highest event number; stop the server by any stop the stand offers, start it again on the same directories; keep the folder page open through the restart, then reload it and open the file pages.
- **Passes when:** whatever the timing: no row of a file that was final shows "Queued", an empty cell for more than 3 s after it is drawn, or a terminal label other than its own before the restart; within 4 s of the later of the pipeline's ready and the page's load, every file shows the same terminal label as before and each page the same note SHA-256; the service's feed has no new `step_started` for these items (no model request). **Checked only if observed:** while the server is down the open page's rows show "Can't tell now" (retried every 10 s); while the pipeline is starting supported rows show "Pipeline starting".
- **Trace:** `PIPELINE_SEEN from=none to=…` ending at `to=ready`; per digest `PROCESSING_CHANGED from=none` ending at its terminal state; `NOTE_SERVED` with the same `note_sha256` as before the restart; the host's `RECONCILED` with `final` counting the final versions.

### AC-4 · Replacing a file shows the new version's state and then its note, never the old note under it

- **Verified by:** with `memo.md`'s page open at "Ready", overwrite `memo.md` in the folder with different invented text; watch the page and the folder row.
- **Passes when:** within 10 s of the new version appearing on the page (its size or modification time changes), the panel no longer shows the old note and shows the new version's state or its note; the old note's SHA-256 is never shown after that moment; the panel then shows the new version's enriched note, whose header `sha256` is the new content's digest; the folder row ends at "Ready" for the new version.
- **Trace:** a first `PROCESSING_CHANGED from=none` for the new digest (whatever its `to`), ending at `to=ready`; `NOTE_SERVED` with the new digest; no `NOTE_SERVED` for the old digest after the first `PROCESSING_READ` naming the new one.

### AC-5 · A pipeline that is not running is shown as such, not as a queue that never moves; known terminal states stay as they are

- **Verified by:** (1) start the server with no `uv` on its `PATH`, add a folder with `memo.md` and `data.bin`; (2) on the stand after AC-1, add one more invented `.txt` file and, while it is not yet ready, stop only the pipeline child, then watch the open folder page through the restart; then reload the page while the pipeline is still starting; (3) stop the pipeline child again and, while it is not ready, open the page of a file that is "Ready" from the folder page without reloading.
- **Passes when:** (1) `memo.md` shows "Pipeline not running" with a tooltip naming the logged reason within 15 s and keeps it (never "Queued") while starts fail; `data.bin` shows "Not supported"; `memo.md`'s page shows the same sentence and no error; after the first answer `down`, the browser sends at most one `POST /processing` per 10 s for that page. (2) Before the reload, the rows already "Ready" keep "Ready" and the new file's row shows "Pipeline starting" or "Pipeline not running"; after the reload, while the pipeline is not ready, every supported row shows "Pipeline starting" or "Pipeline not running"; within 4 s of the pipeline's ready every row shows its state again, and the new file ends "Ready". (3) The page of a file already "Ready", opened while the pipeline is not ready, shows its note without a reload within 15 s of the pipeline's ready. Checked only if the page was opened before the pipeline's ready (the pipeline is back about 1.2 s after a kill on the stand; the Verifier opens the page in a new tab right after killing the pipeline's process, and repeats the kill if it was too late); otherwise this part is shown by the note source's unit test (a failure then success shows the note after 10 s).
- **Trace:** (1) the host's `STARTUP_FAILED` with a reason and `PIPELINE_SEEN to=down reason=<the same code>`; `PROCESSING_READ pipeline=down` at most once per 10 s. (2) the host's `CHILD_UNAVAILABLE`; `PIPELINE_SEEN from=ready to=starting` (or `to=down`), then `to=ready`.

### AC-6 · A version the host holds or has not handed over yet shows "Queued", and never stays "Queued" for good

- **Verified by:** the route's tests with a fake `PipelineView` and a test clock; on the stand, add a folder of 30 small invented `.txt` files at once and read the column during the first seconds. Without a model each small text is taken in within about 50 ms, so the first answer may already be terminal and "Queued" may never be seen on the stand; the `held` and `not_handed_yet` cases are shown by the route's tests.
- **Passes when:** in the tests, `held` (`intake`, `retry_wait`) gives `queued` / `host_queue` while the pipeline is `ready` and the pipeline's state (`unavailable`, "Pipeline starting" / "Pipeline not running") while it is not, and `dropped` keeps "Not handed over" in both; `held submitting` with a service answer gives the service's state; `dropped` with each reason gives `not_handed_over` with that reason at once (an unknown reason shown as the code), label "Not handed over", polled every 10 s; `given` + `known: false` gives `queued` / `not_handed_yet` and, 60 s after the first such answer, `not_handed_over` / `not_handed_yet`. On the stand every one of the 30 rows shows "Queued" or a later state from its first answer, none is empty, none shows "Not supported", and all reach "Ready" or "Not enriched".
- **Trace:** on the stand, the first `PROCESSING_CHANGED from=none` per digest has `to=queued` with `why` one of `host_queue`, `not_handed_yet`, `pipeline_intake`, `pipeline_queue`, or a terminal `to`, and never `to=not_supported`; in the tests, `PROCESSING_CHANGED to=not_handed_over` after the clock passes 60 s.

### AC-7 · A failed conversion and a failed or skipped enrichment are told apart, with their reasons

- **Verified by:** on the stand, an invented `broken.pdf` that starts with `%PDF-` and is otherwise damaged, and an invented `empty.md` of zero bytes; with the module's test setting `MEMORY_OS_FAULT=raise:<digest of an invented note.md>:describe` set for the pipeline, an invented `note.md`. The route's tests cover every line of the mapping table with a fake.
- **Passes when:** `broken.pdf` ends "Not read" with a tooltip naming its reason (`malformed_pdf` words), its page says the same and shows no note; `empty.md` ends "Not read" ("the file is empty") — or "Not supported" if the service answers `unsupported_format`; `note.md` ends "Not enriched" with "Enrichment failed (…)" and its page shows the base note (its header without `enriched_by`); in the tests, all 20 lines of the table give their stated state, `why`, `final` and `note`, including the future answer `convert.state = skipped, reason = unsupported_source` → `not_supported`.
- **Trace:** `PROCESSING_CHANGED to=not_read why=malformed_pdf`; `PROCESSING_CHANGED to=ready_base why=<describe reason>` for `note.md`; `NOTE_SERVED` for `note.md` with the base note's SHA-256.

### AC-8 · The server's copy of the Lake behind or ahead of the browser's does not show a wrong state or another version's note

- **Verified by:** the route's tests with a fake `PipelineView`: (a) `unknown_version` for an asked version; (b) several asked versions of one file with different answers from the view. On the stand: open a file's page, overwrite the file, and read the panel's requests while sync brings the new version. (What the layer answers for a version that is not the file's current one is under "Dependencies".)
- **Passes when:** (a) gives `unavailable` / `server_behind`, label "Waiting for the server", and the store asks again at the next poll; (b) the answer for each asked content ID is the view's answer for that content, in the asked order, never another version's; the panel asks `/notes/<content ID>` only with the content ID of the version the page shows, and discards an answer whose `contentId` or `sha256` differs from what it asked.
- **Trace:** `PROCESSING_CHANGED to=unavailable why=server_behind` in the test's captured log for (a).

### AC-9 · A folder of thousands of files costs a bounded number of requests and no note bodies per refresh

- **Verified by:** on a stand without model variables, a folder of 5,000 invented `.txt` files; open its page and keep it open until every drawn row is terminal, then scroll from the top to the bottom and back; count `POST /processing` requests, their start times and sizes in the browser's network log and the server's `PROCESSING_READ` events, during the scroll and for 60 s after it. Run `pnpm -F @knowledge-os/web perf tables` once on this change and once on the base commit `d2ca293`. The 2 s cadence while a drawn row is in progress is not observable on this stand (every file is final within about 90 s); it is verified by the store's unit tests on fake timers and by AC-1's live run.
- **Passes when:** no request names more than 200 versions (expected about 50); no two requests of the tab start less than 1 s apart, scrolling or not, measured between request starts in the browser's network capture to within 20 ms (the capture's clock and the page's timer differ by about a millisecond); every request names only rows drawn when it was sent, read from the network log as: the versions named in one request are at most 60 and belong to consecutive rows of the table near the scroll position at that time (by the rows' order in the table); 10 s after every drawn row is terminal and nothing scrolls, the page sends none; no `/processing` answer is larger than 64 kB; no `/notes` request is made from the folder page; `pnpm -F @knowledge-os/web perf tables` passes on this change by the check's own bars; the base commit's numbers are recorded beside them and not compared; a failed run is repeated once, and two failed runs fail the criterion.
- **Trace:** `PROCESSING_READ` with `versions ≤ 200` per event, and (one tab open) a count of events matching the browser's requests; these events are stamped at the response, so their gaps are not the measure of the 1 s floor; none in the 60 s after the scroll once all drawn rows are terminal.

### AC-10 · Only the owner's devices reach the routes, and malformed requests are refused

- **Verified by:** the route's tests, one of them with `ALLOWED_HOST` configured (a request for that host is served, one for another host is refused); `curl` on the stand with a foreign `Origin` and with a foreign `Host`.
- **Passes when:** both routes answer 403 for an `Origin` or `Host` that is neither a loopback name nor `ALLOWED_HOST` (`LocalOnly.ts`), and answer for `ALLOWED_HOST` as for `localhost` — so a note is readable from the owner's other devices, as `/content` is; `POST /processing` answers 400 with a message for a non-JSON body, an empty list, 201 entries and a content ID that is not `sha256:` + 64 hex; `GET /notes/abc` answers 400; nothing is written to the Lake by either route (the Lake's event count is unchanged across 100 requests).
- **Trace:** `REQUEST_REFUSED` with the reason for each 400.

### AC-11 · A recording not approved for the text model ends "Not enriched", with its reason, and its base note is shown

- **Verified by:** on the stand, with `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256` naming only `talk.wav`'s digest, add an invented second recording `other.wav`.
- **Passes when:** `other.wav` ends "Not enriched" with the tooltip "the recording isn't approved for the text model"; its page shows its transcript note without `speech_guide_version`; no request about `other.wav` reaches the speech text model (the service's `stages.describe.reason` is `speech_text_not_authorized`).
- **Trace:** `PROCESSING_CHANGED to=ready_base why=speech_text_not_authorized`; `NOTE_SERVED` for its digest.

## Scope of change

May change (ours):
- New: `apps/server/src/ProcessingRoutes.ts`, `apps/server/src/ProcessingState.ts` and their tests (with a fake `PipelineView` layer); `apps/web/src/processing.ts`, `processingColumn.tsx`, `noteSource.ts`, `notePanel.tsx` and their unit tests; an e2e spec file for the column and the panel; styles for the panel next to the file panel's in `apps/web/src/styles/`.
- Not ours, imported: the pipeline layer's `apps/server/src/PipelineView.ts` ([SPEC-030](SPEC-030-a-pipeline-view-for-other-server-code.md)).
- Edited: `apps/server/src/main.ts` (one route in `mergeAll`, the comment of paths); `apps/web/src/fileColumns.tsx` (one import, one entry written as an object literal, its comment); `apps/web/src/objectPage.tsx` (one line); `apps/web/vite.config.ts` (two proxy entries, comment); `apps/server/src/WebApp.ts` (comment); `apps/web/src/styles/shell.css` (the cell's tones, the panel); the existing e2e tests `apps/web/e2e/files.spec.ts` and `folders.spec.ts`, only where they enumerate or make room for the file table's columns; the new `apps/web/e2e/processing.spec.ts`; the paragraphs of `docs/development.md` and `docs/architecture.md` named under "Plumbing".

Belongs to the shared-pipeline session, not edited by us: `apps/server/src/Pipeline*.ts` including `PipelineView.ts`, `apps/server/src/FolderWatch.ts`'s hand-off lines, everything in `apps/mdfy-pipeline/src`, the module's `AGENTS.md`.

Must not change: `packages/lake` (schema, events, queries); `apps/web/src/folderFiles.tsx`, `pages.tsx`, `dataTable.tsx`, `addFolder.tsx`; `Content.ts`, `FolderRoutes.ts`, `Upload.ts`, `LocalOnly.ts`.

Must keep working: the folder watch never waits for the pipeline; the folder and file pages work with the server down (the cell shows "Can't tell now", the panel says the server can't be reached); every existing e2e and unit test; the long-table speed check.

Tests that guard it (behaviour, not count): the mapping gives each table line's state, `why`, `final` and `note`, including the future `unsupported_source` answer, `unknown_version` with a `failure` (retryable and not), a `dropped` kind, the 60 s rule on a test clock and an unknown state; the route answers 400/403/404/502/503 as stated, serves a request for a configured `ALLOWED_HOST` and refuses another host, and orders its answer as asked; the store counts registrations, batches them into one request, stops polling when all are terminal, keeps terminal answers through an unavailable pipeline, polls every 2 s while the pipeline is starting and slows to 10 s when it is down or stopping, and resumes on a new registration; the panel asks no note for `not_a_candidate` or `blob_unreadable`; `serverNotes` with a fake store and a fake fetch: a failure then success shows the note after 10 s, a terminal version is retried, a lasting 502 while enriching is not fetched more often than every 10 s, a shown digest is not fetched again; the store treats `not_watched` and line 20 as not terminal; the route keeps separate states and 60 s marks for two files of the same digest and clears a stale mark; the panel never shows a note whose content ID or digest differs from the page's version; e2e on the built app: an unsupported file's row shows "Not supported" and its page says so; a supported file's row shows a label from the closed list (the Processing cell assertions in `files.spec.ts` use that list, not any text); and the e2e test waits until the note panel shows either a note whose text begins with `---` or one of the panel's sentences listed above, and fails otherwise (whether or not the pipeline starts in the test).

## Open questions

- [non-blocking] Dependency on the shared-pipeline session's `PipelineView` (replaces the earlier blocking line on the seam's shape). Our code relies on the facts of N1–N3, which that session adopted. If one is missing when their commit lands — most likely the `dropped` kind — the mapping still holds (line 9 after 60 s, without a reason); a missing `running`, `handOff` or note-less N2 would be a defect to report to them, not a change of our page. The schedule dependency is under "Dependencies".
- [non-blocking] The column also appears in `#file`'s table across folders (uploads, gone files and files of folders no longer watched show "Not supported" — "Only files of a watched folder are processed."). Recommendation: keep; it costs no change to `pages.tsx`. Hiding it there needs `pages.tsx`.
- [non-blocking] Rendering the note's Markdown would read better in a demo (headings, the Contents list). Recommendation: not now; raw text in a `<pre>` keeps "no HTML is run" simple. A rendering without HTML (headings and lists only) is a separate change.
- [non-blocking] The route serves the service's state; the host's own verification of a result (`OUTCOME` with `markdown_digest_mismatch`, `invalid_note_header`, …) is in its log and memory only, so a note the host rejected can still be shown as ready. N3 checks the note's digest; a full header check is not asked of the seam. Recommendation: leave until the owner decides where the note lives.
- [non-blocking] A processed `x.txt` renamed to `x.bin` (same version) shows "Not supported" (line 1) although the service holds a ready note, because the predicate is applied to the current placement. Product choice; recommendation: let the service's known state win over `not_a_candidate` once N2 gives a `service` part for it (it does not today), and until then accept it.
- [non-blocking] During a reprocess the panel shows the new epoch's state and no earlier note (`previous_note` is not in N2/N3). Product choice; recommendation: accept while reprocess is not started from the app.
- [non-blocking] Known limit: the note body (up to 16 MiB) is cut to 2,000,000 characters only in the browser, after the whole answer is parsed. Recommendation: keep; the pipeline's own 16 MiB limit bounds it. (Its double UTF-8 encoding on the server is fixed now: "To build".)
- [non-blocking] Known limit: each version key seen for the first time in a server process logs `PROCESSING_CHANGED from=none` at importance 8, so a first request of 200 versions writes 200 lines. Recommendation: keep; the criteria trace these first answers.
- [non-blocking] Known limit: the page's store does not prune answers during the page's life (one small entry per version drawn; 100,000 files scrolled through hold 100,000 entries). Recommendation: keep until a measurement shows a cost.
- [non-blocking] `docs/architecture.md` says the note "is not yet shown in Knowledge OS and cannot be read through it"; the module's `AGENTS.md` says the same. The architecture paragraph is edited by us ("Plumbing"); the module's `AGENTS.md` sentence is the pipeline session's.

- Read on 2026-11-24 by one Verifier; corrected by 20 findings (7 blocking). Read again on 2026-11-24 after the first live acceptance; corrected in total by 27 findings over all passes (8 blocking). Read a third time on 2026-11-24 after the second live run; corrected in total by 32 findings over all passes (9 blocking). Read a fourth time on 2026-11-24 after the two pre-commit code reviews; corrected in total by 36 findings over all passes (10 blocking).

Criteria to accept again after these changes, beyond the unit tests: AC-2 (the panel's fetch and sentences; `data.bin`'s page); AC-3 (notes on the file pages after a restart, now through the retry rule); AC-4 (the replaced note: base, then enriched, through the new fetch rule); AC-5 parts 2 and 3 (terminal states kept by `final`; the new part); AC-7 and AC-11 (their pages' notes and sentences); AC-8's stand part (the panel's requests); AC-9's stop clause (no request once every drawn row is final, now judged by `final`); AC-10 (the new 400s for body size and `fileId`, Schema decoding). AC-1 and AC-6 need no live rerun: their labels and states are unchanged for the files they use, and the `file_id` now in `PROCESSING_CHANGED` adds a field without changing what their traces check.

## Amendment of 2026-12-14: two more labels, and what was not read ([SPEC-111](SPEC-111-the-web-app-says-when-a-pictures-text-was-left-out-and-when-the-key-was-refused.md))

- The closed list of labels gains **"Partly read"** (tone `warn`): a `ready` or `ready_base` row whose convert stage
  counts text left out of a picture or page reading (`text_incomplete`) or a picture stored beside a local HTML page
  (`picture_beside`); and **"Key refused"** (tone `warn`): a `ready_base` row whose description ended
  `model_key_refused`. "Key refused" comes first.
- Lines 15 to 18 of the mapping carry `notRead`, the convert stage's units not read, on `ready` and `ready_base` only.
  Every entry adds one sentence to the tooltip, whatever the label; the Note panel's line under the note for `ready`
  is those sentences, and for `ready_base` the tooltip as before.
- Every other label, tone and tooltip is unchanged.


## Amendment of 2026-12-15: the Note panel gains a control ([SPEC-114](SPEC-114-enrich-again-from-the-stored-base.md))

- The Note panel's head gains a button "Enrich again" beside the title, shown exactly when the version's processing carries
  `enrichAgain: true`. A click sends the one request of SPEC-114 (S2); until the service opens the new epoch the
  version is `queued` with why `enrich_again_waiting` and the panel says it waits, over the current note; then it
  moves to the "Enriching" state. A refusal or no answer shows a status line under the head. The waiting state is
  given only to a version whose "Enrich again" was accepted; the column shows it as "Queued". `processingOf` adds the `enrichAgain` flag and `processingWords.ts` the words
  for `model_budget`.
- The "Processing" column gains no column, label or tone; its one new tooltip is "Waiting to be enriched again." for the
  waiting state above.
- The table of states gains one line, read before line 15: `S.convert.state = done`, `S.final = false`, nothing running,
  the version's epoch still the one at which this host accepted "Enrich again" (the view's `askedAgain: "describe"`) →
  `queued` / `enrich_again_waiting` / not final / "Queued" / "Waiting to be enriched again." The Note panel keeps the
  current note under the sentence "Waiting to be enriched again. The note below is the current one until the description
  starts." The line ends when the epoch opens, on a result or a refusal other than a lost reply, when the pipeline child the request
  went to is gone, or when the service drops the request; every other shape keeps its line.

## Amendment of 2026-12-15: a terminal row is asked again while the page is visible ([T-149](../../tasks/done/T-149-a-terminal-row-is-asked-again-while-the-page-is-visible.md))

**Why.** A version's terminal answer was kept until the page reloaded, a rename or a note for the same bytes, and the
store sent no request at all once every registered version was terminal. A version that someone described again
elsewhere (another tab, another window, an agent over MCP with `enrich_again`, the service's own `again`) went on
reading "Ready" with its old note in every other open page: the waiting state of
[SPEC-114](SPEC-114-enrich-again-from-the-stored-base.md), the enriching state and the new note never reached it.
This amendment **replaces the rule "no requests while every registered version is terminal"** with a slow sweep of the
terminal versions while the page is visible: a page that did not ask can then see a change made elsewhere, at the cost
of one small request per 30 s per visible tab.

**The sweep.** In "Requests", the bullet "not at all while all registered versions are terminal …" is replaced by:

- Terminal versions are asked again on one page-wide clock, the sweep. A sweep is due 30 s after the start of the last request that carried
  the sweep (or after the store's first terminal answer, when no request has carried one yet), and when the document
  becomes visible; a request that carried no sweep leaves the clock as it was. Once a sweep is due, the next request carries
  every registered terminal version as well as the open ones; when no other request is due before it, a request is
  sent for the sweep alone (as soon as the 1 s floor allows). The terminal versions a request carries do not set the
  cadence: the 2 s and 10 s rules above are judged on the open versions alone, so a page with one row "Not handed
  over" and others "Ready" still sends at most one request per 10 s. No sweep is sent while the document is hidden.
  With more than 200 versions to carry, the open versions go first, then the terminal ones asked longest ago; the
  terminal ones left out are carried by the next request, a floor later, and the sweep's clock restarts once all were
  carried.
- A failed request that carried only terminal versions is retried at the next sweep (30 s), not after 10 s, and marks
  no cell; a request that succeeds ends the failed state whatever it carried: a failed request still marks only non-terminal and never-answered cells "Can't tell now".

**What may replace a terminal answer.** This rule is for the answers a sweep brings, nothing else: a SPEC-051
  recheck, a version registered anew and the asks after "Enrich again" keep their own rules (an answer they bring
  replaces the old one, as before). An answer a sweep brings to a terminal version replaces it only when it is final itself, when
it is the service's own progress (`converting`, `enriching`, or `queued` with why `pipeline_intake`, `pipeline_queue`
or `enrich_again_waiting`), or when it is `not_watched` (the route's own state for a file that left its watched folder, shown "Not supported": the
host's stable knowledge, and the panel then says the note shown is its last). Any other answer (`unavailable` of any
why, such as "Pipeline starting" or "Can't tell now", `not_handed_over`, or `queued` with why `host_queue` or
`not_handed_yet`) leaves the terminal answer on screen and the version on the sweep; the pipeline's availability from
that answer is still taken. So the rule on terminal states holds as written: the terminal answer stays while the
pipeline restarts, and AC-5's rows already "Ready" keep "Ready". An answer that replaces a terminal one with a
non-final state puts the version under the 2 s or 10 s cadence its new state calls for; an answer that names another
note digest makes the Note panel fetch that note under the fetch rule (`noteSource.ts` already does this).

**SPEC-051's rechecks.** A sweep's answer counts as one of the bounded rechecks of SPEC-051 only when that recheck was
due; otherwise it is taken as an answer and the recheck stays as it was.

**Text this replaces.**

- "Numbers" bullet: "none once every drawn row is terminal and its rechecks are done" becomes "once every drawn row is
  terminal and its rechecks are done, one sweep per 30 s while visible and none while hidden".
- AC-9, "Passes when": "10 s after every drawn row is terminal and nothing scrolls, the page sends none" becomes "once
  every drawn row is terminal and nothing scrolls, the page sends at most one request per 30 s while visible and none
  while hidden, each naming only drawn rows". Each visible tab sweeps on its own clock: N tabs cost N requests per
  30 s, which is accepted.
- AC-9, "Trace": "none in the 60 s after the scroll once all drawn rows are terminal" becomes "at most 2".
- "Tests that guard it": "stops polling when all are terminal" becomes "asks terminal versions only on the 30 s sweep
  while visible and never while hidden".
- "Requests": "A request names registered versions that are open or due for a recheck" gains "and, when a sweep is
  due, the terminal ones".
- "Numbers" bullet, its tail: "a scrolled-through folder of 10,000 files asks only about the drawn rows not yet
  terminal" gains "and, once per 30 s while visible, the drawn terminal ones".
- The failed-request rule ("retries after 10 s") holds for a request that carried an open version; one that carried
  only terminal versions is retried at the next sweep, as above.
- The head comment of `apps/web/src/processing.ts` states the new cadence.
- A sweep that falls due while open versions are on the 10 s cadence rides on their next request, so it can come up
  to 10 s after it fell due; the live criterion's 31 s then reads 41 s for a page with such a row.

**Accepted when.**

1. Unit tests of the store on fake timers (they fail on the code before this amendment):
   - a registered version answered `final: true` is asked again 30 s later while the document is visible, not while it
     is hidden, and at once (after the 1 s floor) when the document becomes visible;
   - a sweep answered `enriching` (or `queued` / `enrich_again_waiting`) shows that state and returns the version to
     the 2 s cadence; then `ready` with another note digest ends it terminal again;
   - a sweep answered `unavailable` / `pipeline_starting`, or a failed sweep, keeps "Ready", with no 2 s polling and
     the next request at the next sweep;
   - a mixed set (one `not_handed_over` row, one `ready` row): the `ready` row rides on a 10 s request every 30 s, and
     no extra request is sent beside the 10 s cadence.
   The existing tests that assert 60 s or 120 s of silence after a final answer (in `processing.test.ts`, "stops when
   every registered version is terminal…", "rechecks an unsupported sibling…", "keeps a terminal answer through an
   unavailable pipeline and a failed request", "causes exactly one request for a version with a final answer…", "asks
   a final 'Not supported' twice more…") are rewritten to the new bound (sweeps at 30 s, nothing in between), not
   deleted. A `noteSource` test: `ready` → `enriching` (base digest) → `ready` (new digest) fetches twice and ends on
   the new note.
2. Live, in a real browser, on an invented stand: a note capped under `MEMORY_OS_FAULT=cap:<sha>:describe`, then the
   server restarted without the fault (one real description follows, within the task's spending limit). The note's page is open in two browser windows side by side, both visible. "Enrich again" is clicked in the first. From the moment the first tab shows
   "Waiting to be enriched again" or "Enriching", the second window (never clicked) shows the waiting or enriching state,
   or already the new note, within 31 s; after the description ends it shows "Ready" and the new note with no reload:
   the SHA-256 of its panel text equals the service's `note.sha256` for that digest (read independently, as in AC-2)
   and differs from the note shown before. A hidden tab (a third one, at the back of a window) sends no `POST /processing` until it is shown, and one within
   about 1 s after.

**Must not change.** The cadences of non-terminal versions, labels, tooltips, `noteSource.ts`, the routes and their
answers, the server.

## Amendment of 2026-12-28: a file read again whose reading or description failed

- The closed list of labels gains **"Reread failed"** and **"New description failed"** (tone `warn`), after "Key refused" and
  before "Partly read". "Reread failed": the reading failed and the earlier text is kept. "New description failed": the file
  was read, its new description failed, and the earlier text and description are kept. The answer of `POST /processing`
  carries `rereadFailed` or `newDescriptionFailed` with the reason code, on `ready` and `ready_base`.

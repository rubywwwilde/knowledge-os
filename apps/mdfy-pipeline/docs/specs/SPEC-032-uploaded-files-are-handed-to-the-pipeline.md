---
id: SPEC-032
title: A file uploaded in the app is handed to the pipeline like a watched one, its kind fixed by its name at upload
roadmap: R-05
status: ready
created: 2026-11-24
updated: 2026-11-24
---

Task: [T-047](../../tasks/active/T-047-hand-uploaded-files-to-the-pipeline.md). Decision: [DEC-032](../decisions/DEC-032-an-uploads-kind-is-fixed-by-its-name-at-upload.md). Owner: process uploaded files ([Q-061](../archive/OWNER.md#q-061--decision--closed--process-files-uploaded-in-the-app)), built right after T-040 on today's hand-off rule ([Q-046](../archive/OWNER.md#q-046--decision--closed--build-uploads-before-the-format-converters-hand-off-rule)). Builds on [SPEC-021](SPEC-021-the-hand-off-loses-no-version-and-never-blocks-the-folder.md) (hand-off, reconciliation), [SPEC-030](SPEC-030-a-pipeline-view-for-other-server-code.md) and [SPEC-031](SPEC-031-a-status-screen-sees-every-item-queue-and-log.md) (the view). The app's side (upload route, labels, live check from the button) is the app session's draft specification 051 (not in this module yet); its requirements on this side are answered under "Requirements from the app's specification 051". Paths are relative to the repository root; `MOD` is `apps/mdfy-pipeline`.

## What the code does now (checked 2026-11-24, working tree with T-040)

- `Upload.ts` stores the bytes, records a file with no folder and no path through `Files.record({ name, version })` (`name` from the request, optional, becomes the file object's name) and answers `{ id }`. It hands nothing to the pipeline. Node interrupts the request's fiber when the client closes the connection.
- Reconciliation (`Pipeline.ts`, `currentVersions`) walks only `filesIn` of the watched folders and skips a file with no path. The view (`PipelineViewLive.ts`, `decide`) answers `not_handed_over not_watched` for `folderId === null`; `recover` re-offers only a file with a path.
- The rule is one value: `handOffRules` (type `HandOffRules`), `placementOf(path)` and `registrationFor(fileId, run, contentId, path)` in `FolderWatch.ts` (text and media by suffix; otherwise the PDF prefix of the blob). `Registration` carries no path; the queue reads the blob by content ID. Nothing in the queue needs a folder.
- A file object can be renamed (`Objects.rename`; the app, the MCP tool `rename`) and trashed (MCP `trash`). `FileFacts` has no name; `Queries.object(fileId)?.name` has it, trash included (`Queries.individual` leaves the trash out).
- `states` costs one `POST /v1/items/lookup` per call for the versions it asks about (SPEC-031); no final answer is kept.
- `ProcessingState.ts` turns `not_handed_over not_a_candidate` into a final "Not supported", which the app does not ask again.

## The name rule

[DEC-032](../decisions/DEC-032-an-uploads-kind-is-fixed-by-its-name-at-upload.md): an upload's kind is decided by **the name it was uploaded with**, recorded by the host per file ID, or by its bytes; a rename in the app never changes it. Once the service knows the digest, its item is the authority, as for every version. Rejected there: the object's current name until take-in (the app session's proposal), and the name recorded with the version in the Lake.

`nameFor(fileId)`:
- a row with a name → that name;
- a row with no name → `""` (bytes only: only a PDF prefix makes it a candidate);
- no row → `Queries.object(fileId)?.name ?? ""`. No row means an upload recorded before this change, or a folderless file that did not come through `Upload.ts` (none today), or a row lost with a set-aside file.

So renaming an uploaded `notes` to `notes.txt` changes nothing: it stays `not_a_candidate`. The remedy is to upload it again with its extension (a PDF is read by its bytes whatever its name). Uploads from before this change follow their current name. Trash changes nothing.

## What we build

1. **The name record** (new `apps/server/src/UploadNames.ts`), `upload-names.sqlite` in the server's data directory, one row per uploaded file ID `(fileId, name | null)`, shape version in `PRAGMA user_version`. It is the truth for the rule, not a cache:
   - Read once when `Pipeline.layer` is built. A read that fails (the file locked, an I/O error) is retried after 1, 2, 4 … s up to 60 s, never deleting or rewriting the file meanwhile. A file that is not a record at all (not SQLite, or no table of this shape) is renamed aside to `upload-names.sqlite.unreadable` (replacing an older one) and logged once at importance 10 (`UPLOAD_NAMES_SET_ASIDE`); a new file is started. An older shape is migrated in place in one transaction; a newer shape is neither read nor written (`UPLOAD_NAMES_NEWER_SHAPE`, once), and the record works from memory.
   - Until the first read has ended (read, set aside or newer), reconciliation's walk of uploads waits for it (the walk of watched folders does not), and the view answers an upload with no row in memory `given` with a per-version `failure` `{ reason: "upload_names_unread", retryable: true }` and no service part.
   - Written in memory first and in the file second. A row whose write fails stays pending in memory and is written again with the next write, or within 60 s, whichever comes first. `UPLOAD_NAME_NOT_WRITTEN` (with `error_class` and `pending`) is logged at the first failure after a success or after the start, not again while the failures go on; `UPLOAD_NAMES_CAUGHT_UP written=N` once the pending rows are in the file. When the file is found gone or unusable while the server runs, a new one is written with every row in memory.
   - Rows are never removed; a row for a file ID the Lake does not know is ignored.
2. **The upload hand-off**, in the same file: a `Context.Reference` `UploadHandoff` of type `(upload: { readonly fileId: string; readonly contentId: string; readonly name: string | undefined }) => Effect.Effect<void>`, default a no-op (as `PipelineHandoff`, so the isolated route and its tests run without a pipeline); `Pipeline.layer` provides the real one. One synchronous step: put the row in memory, enqueue `registrationFor(fileId, freshRun, contentId, name ?? "")` into the same intake as a watched version with origin `upload`, then write the row to the file. Every upload is enqueued, as every new watched version is: the dispatcher reads the PDF prefix of one that is neither text nor media and ends it `PREFIX_SKIPPED reason=not_pdf` without submitting it. It returns at once and never fails its caller.
3. **The rule's callers for an upload** — the upload hand-off, reconciliation, the view and `recover` — pass `nameFor(fileId)` where a watched file passes its path. The rule stays the one value `handOffRules`.
4. **Reconciliation** at every worker start walks, besides the watched folders' files, every file with `folderId === null` and a version (trash included), registered with `nameFor`. Lookup, submit, observe, count and report exactly as SPEC-021 C. `RECONCILED` gains `uploads` (upload versions in the run) and `by_current_name` (those with no row).
5. **The view** (`states`, `decide`), for an upload:
   - `unknown_version` as today; never `not_watched`, which stays for a file gone from its folder and a file of a folder no longer watched.
   - The rule on `nameFor` and the bytes. A candidate goes on exactly as a watched one: `held` by its lane key, `dropped` by its drop record, `given` with the service's part.
   - Not a candidate by name and bytes: a job held for either key answers as that job says (its own job waiting for the dispatcher's prefix check, or a duplicate's job); else, when the availability is `ready`, its digest joins the call's one lookup. Only a `null` answer gives `not_handed_over not_a_candidate`. A known row → `given` with the service's part; a `{refused}` row → `given` with that failure (as a watched `given`); a failed read → `given` with the per-version `failure` (retryable as today); availability not `ready` → `given` with no service part and no request. So a call whose only asked versions are non-candidate uploads sends 1 request. `blob_unreadable` is unchanged.
   - `dropped not_offered` for an upload also requires its row in memory. The row enters memory in the same synchronous step as the enqueue, so a call that sees an upload in the Lake before its hand-off answers `given known:false`, never `dropped`. An upload with no row never reads `dropped not_offered` (accepted: reconciliation offers it at every worker start).
   - `recover(fileId)` re-offers an upload as reconciliation would, with `nameFor`.
6. **Docs**: `MOD/AGENTS.md` "Run with Knowledge OS" says uploads are handed over and reconciled, their kind fixed by the name at upload; `MOD/docs/architecture/MAP.md` names `UploadNames.ts` and `upload-names.sqlite`; `docs/development.md` (data directory, about line 84; upgrade, about line 37) and `docs/deployment.md` (about line 152) say `upload-names.sqlite` is not safe to delete (unlike `watched-files.sqlite`: without it past uploads follow their current names), and that the first worker start after the upgrade converts every past upload the pipeline has not converted, by its current name, and sends its text to the text model when one is configured.

**When the formats session's change of the hand-off rule lands**, every upload is offered: the non-candidate branch of 5 (the extra lookup) is removed, AC-2, AC-4's `s.txt` clause and AC-6's `w.bin` clause are replaced by that change's criteria, and the recorded name feeds its `hintOfName` instead of `placementOf`; the name record and the rule "a rename changes nothing" stay.

### What `Upload.ts` must do (the app's file)

- Read `UploadHandoff` once when the route is built, beside `lake` (as `ProcessingRoutes.ts` reads `view`): `const handOff = yield* UploadHandoff` (from `./UploadNames.ts`). `main.ts` already gives `Pipeline.layer`'s context to the HTTP routes.
- Make `Files.record` and the hand-off one uninterruptible step, so a client that closes after the record cannot leave an upload with no row and no intake entry; the bytes' stream stays interruptible:

```ts
const recorded = yield* Effect.uninterruptible(Effect.gen(function*() {
  const recorded = yield* Files.record({ name, version: { ...content, modifiedAt: modifiedAt(time.value) } }).pipe(/* Caller, lake as today */)
  yield* handOff({ fileId: recorded.id, contentId: content.contentId, name })
  return recorded
}))
```

- `name` is the value given to `Files.record` (`undefined` when the request had none). No call for a refused or cut-off upload or a failed `Files.record`. The name goes nowhere else; the route needs no `PassCounters`.

## Acceptance criteria

Live runs use a new data directory, invented files, the clean environment of SPEC-021, uploads through `POST /files` on the running server, renames and trash through the MCP tools `rename` and `trash`, and reads through the view on the driver channel, in a driver `MOD/scenarios/check_uploads.mjs` loaded into `node src/main.ts` with `--import`. "Before take-in" is made certain as SPEC-021 AC-5 does: the server runs with `uv` missing from its PATH, so the worker cannot start. "Absent from the service" means the digest is in no row and no `queued` row of `items` (all pages).

### AC-1 · An upload of a kind the pipeline reads is handed over at once and converted

- **Verified by:** live: upload `a.txt`, `b.md`, `c.pdf` (PDF bytes) and a PDF with no name, all distinct bytes; poll `states`.
- **Passes when:** each upload is answered before its conversion ends; the host log has exactly one `HANDOFF_ENQUEUED origin=upload` and one `OUTCOME ok=true` per digest; each reads `held` or `given` while it runs and ends `given` with `known: true, final: true`; `note` returns its Markdown with a digest that checks.
- **Trace:** `HANDOFF_ENQUEUED origin=upload`, `SUBMITTED`, `OUTCOME ok=true`.

### AC-2 · An upload of a kind it does not read stays `not_a_candidate` and is never submitted

- **Verified by:** live: upload `p.png` (PNG bytes), a PNG with no name, and a text file named `notes`; rename `notes` to `notes.txt`; restart the server.
- **Passes when:** each has one `HANDOFF_ENQUEUED origin=upload` followed by `PREFIX_SKIPPED reason=not_pdf`, and no `SUBMITTED`; each then reads `not_handed_over not_a_candidate`, before and after the rename and the restart; each is absent from the service; after the restart `RECONCILED` counts all 3 in `skipped` and submits none.

### AC-3 · After a restart every upload's current version is found, and nothing is converted twice

- **Verified by:** live: run A with `uv` missing: upload 3 text files of distinct bytes and move one to the trash with MCP `trash`; stop; run B with `uv`; stop when all are final; run C.
- **Passes when:** in run B `RECONCILED` reports `uploads=3`, `submitted=3`, and all 3 (the trashed one included) end `given known:true final:true`; in run C `RECONCILED` reports `uploads=3`, `final=3`, `submitted=0`, and no second `OUTCOME` for any of them.

### AC-4 · A rename in the app before take-in changes nothing

- **Verified by:** live, with `uv` missing: upload `r.txt` (text), `s.bin` (PNG bytes) and a PNG with no name `t`; rename them `r.png`, `s.txt` and `t.txt`; read `states`; stop; start with `uv`.
- **Passes when:** before the restart all three read `held intake` (their jobs wait for the worker; none has been checked or submitted); after it `RECONCILED` has `submitted=1`, `r.png` is converted as text (service `kind: text`) and ends `given known:true final:true`, and `s.txt` and `t.txt` read `not_handed_over not_a_candidate`, with no `SUBMITTED` for their digests.

### AC-5 · A rename after take-in changes nothing

- **Verified by:** live: a converted upload `d.txt` is renamed `d.png`, read, then the server restarted.
- **Passes when:** `states` still answers `given` with the same `itemId`, `epoch` and note digest; after the restart `RECONCILED` counts it `final`, with no `SUBMITTED` and no second `OUTCOME`.

### AC-6 · Duplicates of a watched file's bytes share one item

- **Verified by:** live: a watched folder holds `w.txt`; upload the same bytes as `w.txt`, as `w.bin`, and once more as `w.txt`.
- **Passes when:** the service holds one item for the digest, its epoch unchanged and one `convert` unit in its `log`; the four versions (watched and three uploads) read `given` with the same `itemId`; `w.bin` reads `given` (the service knows the digest), not `not_a_candidate`.

### AC-7 · `not_watched` is never an upload's answer; an upload not yet handed over is never `dropped`; only the service's `null` makes `not_a_candidate`

- **Verified by:** `pnpm test` with a fake Lake, queue and service; and the live runs above.
- **Passes when:** a file gone from its folder and a file of a folder no longer watched read `not_watched`; no upload does in any run; a call made after the fake Lake has the upload and before its hand-off answers `given known:false`, and after it `held` or `given`; an upload whose row exists, nobody holds, the service answers 404 and the worker's reconciliation has finished reads `dropped not_offered`; one with no row reads `given known:false`; a non-candidate upload reads `not_a_candidate` only on a `null` row, `given` with `failure` on a failed read (retryable as for a watched version), `given` with the refusal on a `{refused}` row, and `given` with no service part and 0 requests when not `ready`; a call whose only asked versions are non-candidate uploads sends exactly 1 request.

### AC-8 · The name record is kept as the truth

- **Verified by:** `pnpm test`; live: run 1 with `uv` missing: upload `r.txt` (text), rename it `r.png`; stop; delete `upload-names.sqlite`; run 2 with `uv`.
- **Passes when:** in run 2 `RECONCILED` reports `by_current_name=1` and `skipped=1`, `r.png` reads `not_handed_over not_a_candidate` and is absent from the service (it is decided by its current name). In tests: rows written before a restart are read back; a row with no name gives `""`; a first read that fails twice and then succeeds leaves the file's bytes unchanged and every row read; a file that is not a record is renamed aside, logged once, and a new one started; an older shape is migrated with its rows; a write that fails leaves the upload answered 200 with its `{ id }`, the version enqueued, `UPLOAD_NAME_NOT_WRITTEN` logged once across 3 failing writes, and the pending rows in the file after the next good write (`UPLOAD_NAMES_CAUGHT_UP written=3`); a file deleted while running is written again with every row in memory; until the first read ends, reconciliation has not walked uploads and an upload with no row in memory reads `given` with `failure upload_names_unread`.
- **Trace:** `UPLOAD_NAME_NOT_WRITTEN`, `UPLOAD_NAMES_CAUGHT_UP`, `UPLOAD_NAMES_SET_ASIDE`, `RECONCILED … by_current_name=1`.

### AC-9 · The hand-off rule stays one value for all its upload callers

- **Verified by:** `pnpm test`.
- **Passes when:** a test that gives other `HandOffRules` in place of `handOffRules` sees the upload hand-off, reconciliation, the view and `recover` follow it; each receives `nameFor(fileId)` (a named row's name, `""` for a row with no name, the current name only with no row).

### AC-10 · `recover` re-offers an upload

- **Verified by:** `pnpm test` with a fake service that has no item for an upload's digest (the upload reads `dropped not_offered`, or `dropped lookup_failed` after the fake's lookups fail).
- **Passes when:** `recover(fileId)` looks the upload up and submits it as reconciliation would, with its recorded name and lane, and it then reads `held` or `given`.

### AC-11 · The watched path behaves as before

- **Verified by:** `pnpm test`; `MOD/scenarios/check_pipeline_view.mjs` and `check_pipeline_status.mjs` on a new data directory.
- **Passes when:** every existing test of SPEC-021, SPEC-030 and SPEC-031 passes unchanged except the upload clauses: the upload of `PipelineView.test.ts` "knows an upload, a gone file and an unwatched folder as not watched" (about lines 281–292) no longer reads `not_watched`, and the upload in `check_pipeline_view.mjs` (about line 332, `uploaded.txt`) reads `given` or `held`; the host log for the watched files has the same `HANDOFF_ENQUEUED` and `OUTCOME` counts as before.

### AC-12 · An upload interrupted after its record is still handed over

- **Verified by:** `pnpm test` of the composed upload route with a fake hand-off: the client's connection is closed (the request fiber interrupted) right after `Files.record` returns.
- **Passes when:** the Lake has the file, and the hand-off was called once for it with its name (the row and the intake entry exist); an upload cut off while its bytes arrive records nothing and calls no hand-off.

## Scope of change

- **May change:** `apps/server/src/UploadNames.ts` (new) and its test; `Pipeline.ts` (provides `UploadHandoff`, reconciliation walks uploads, `nameFor` for the view); `PipelineQueue.ts` (origin `upload`, the `RECONCILED` counts); `PipelineViewLive.ts` (an upload's decision, the `not_offered` row condition, `recover`); `FolderWatch.ts` (only if the rule's helpers move; their results stay); the tests of these files, `PipelineView.test.ts` included; `MOD/scenarios/check_uploads.mjs` (new), `MOD/scenarios/check_pipeline_view.mjs` (the upload's expected answer); `MOD/AGENTS.md`, `MOD/docs/architecture/MAP.md`, `docs/development.md`, `docs/deployment.md`.
- **Not touched here:** `Upload.ts` and the app session's other files (it makes the change above, with AC-12's test); the Lake package; the Python service; the formats session's files.
- **Replaces:** SPEC-030's clauses that an upload is `not_watched` (N2 step 2, AC-3, AC-9) and its Verifier's note that an upload is `not_watched` (the reading's note on the pass counters); SPEC-030's `not_offered` argument (N2 step 5) gains the row condition for uploads; SPEC-031's `states` bullet and AC-5 (a call whose only asked versions are non-candidate uploads now sends 1 request); SPEC-021 C's limitation of reconciliation to watched folders.
- **Keeps working:** everything SPEC-021, SPEC-030 and SPEC-031 accept for watched files; the upload route answers as before when no pipeline is provided.

## Requirements from the app's specification 051

From the app session's draft specification 051 (under reading), "what the pipeline layer must make true":

- **P1 · The hand-off takes an upload** — met by What we build 2–3, with one difference: the registration uses the recorded name.
- **P2 · Reconciliation includes uploads** — met by 4, with one difference: an upload is registered by `nameFor` (declined: "by its object's current name", for the reasons in DEC-032). Trash: met.
- **P3 · The view decides an upload like a watched file** — met by 5, with the same difference, and with the app's later request: only the service's `null` gives `not_a_candidate`; a failed read or a worker not ready gives `given`. P3's cost line referred to SPEC-030's kept finals, which SPEC-031 removed: here a non-candidate upload joins the call's one lookup, so `states` still costs at most one request per call.
- **P4 · What each `handOff` answer means** — met; `not_watched` is never an upload's answer.
- **P5 · An interrupted upload is still handed over** — met by the uninterruptible step required of `Upload.ts` and AC-12.

## Open questions

- [non-blocking] Rows of `upload-names.sqlite` are never removed (one per upload, the name only). If files can later be deleted from the Lake for good, pruning can follow.
Answers to the reading of 2026-11-24 (4 blocking, 11 non-blocking findings) are in the text above: the record is kept as the truth (What we build 1); a row with no name is `""` (The name rule, AC-4, AC-9); the record and the hand-off are one uninterruptible step (What `Upload.ts` must do, AC-12); `not_a_candidate` only on the service's `null` (5, AC-4, AC-7); the formats session's change of the rule (after 6).
- 2026-11-24 · Verifier (Claude Opus 5.5): read once and corrected by 15 findings (4 blocking, 11 non-blocking); the corrected lines confirmed against `PipelineQueue.ts` (every new version enqueued; a non-text, non-media, non-PDF blob ends `PREFIX_SKIPPED reason=not_pdf` without a submission) and `Pipeline.ts`, with no contradiction of SPEC-021, SPEC-030 or SPEC-031. Left to the Implementer, non-blocking: the first read merges file rows into memory (file IDs never overlap); a first read that keeps failing is logged once; AC-2's two PNGs have distinct bytes.
- 2026-11-25 · The formats' direct connection ([SPEC-022](SPEC-022-connect-the-new-formats-to-the-watched-folder-directly.md)) landed before this work was accepted, and the two were merged into one branch: the service decides which files it reads, so an upload is offered like a file of a seen folder. The name record and the rule that a rename in the app changes nothing stay; the recorded name now feeds `registrationFor`, and so `hintOfName`, so an upload of a name a format registers is submitted with that hint. Replaced by that change, exactly as "The name rule" and "What we build" 5 said they would be: the non-candidate branch with its extra lookup, AC-2, AC-4's `s.txt` clause and AC-6's `w.bin` clause — an upload of a kind the service does not read now reads `given` with its skipped item and the reason `unsupported_source`, and the app shows "Not supported" (SPEC-051, U2). AC-7's rule stands with one part gone: only the service's answer says anything about a kind, and the view never answers `not_a_candidate` for an upload.

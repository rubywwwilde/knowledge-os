---
id: SPEC-051
title: A file uploaded in the web app is handed to the pipeline, shows its stages and gets its note, and only a kind the pipeline does not read says "Not supported"
roadmap: R-05
status: ready
created: 2026-11-24
updated: 2026-11-25
---

Task: the task cut from this specification (number reserved with the shared-pipeline session). Decision: [DEC-051](../decisions/DEC-051-an-upload-is-told-by-the-name-it-arrived-with-then-by-the-service.md). Builds on [SPEC-050](SPEC-050-show-processing-and-the-note-in-the-web-app.md) (the column, the panel, the routes, the mapping) and on the pipeline layer's view, [SPEC-030](SPEC-030-a-pipeline-view-for-other-server-code.md), extended by [SPEC-031](SPEC-031-a-status-screen-sees-every-item-queue-and-log.md). Paths are relative to the repository root.

The owner's word, 2026-11-24 (translated, relayed by the product session), on "Make files uploaded with the button processed too?": "Yes, process them." On the stand of SPEC-050 he had uploaded a text, a Word document and a picture with "Upload file"; all three read "Not supported".

## Current state (checked in the code on 2026-11-24, `main` at `29afeb0`)

- `apps/server/src/Upload.ts`: `POST /files?name=…&modified=…` writes the bytes, `BlobStore.put`, then `Files.record({ name, version })` with the channel `ui`, and answers `{ id }`. It never calls the hand-off. The name the browser sent becomes the Lake object's name and is kept nowhere else; without `name` the object has none.
- `FileFacts` (`packages/lake/src/Read.ts`) has no name; an upload has `folderId: null`, `path: null`, `gone: false`, and media type `application/octet-stream`.
- `Pipeline.ts` `currentVersions` walks `Queries.filesIn(folder)` of asked folders only, so an upload is never reconciled.
- `PipelineViewLive.ts` `decide` answers `not_handed_over not_watched` when `file.folderId === null || file.gone || file.path === null || folder not watched` — an upload included.
- The hand-off rule is one value in `FolderWatch.ts`: `placementOf(path)` (text by `.txt`/`.md`, media by `mediaSuffix`), `registrationFor(fileId, run, contentId, path)`; a candidate that is neither must start with `%PDF-` (the queue's prefix check). `placementOf` reads only the end of the string, so it takes a name as well as a path.
- `PipelineHandoff` is a `Context.Reference` whose call is in memory and returns at once (`Effect.sync(() => queue.enqueue(…))`); its default does nothing.
- Our mapping (`apps/server/src/ProcessingState.ts`, line 1 of SPEC-050's table) gives `not_watched` the state `not_supported`, not final, label "Not supported" (`apps/web/src/processingWords.ts`), tooltip "Only files of a watched folder are processed."
- The web app: "Upload file" (`apps/web/src/uploadFile.tsx`) under `#file`'s table; the new file's row comes by sync; the e2e test `apps/web/e2e/upload.spec.ts` uploads a PDF-prefixed file and checks its page.

Not checked: the timing of T-040's edits to `PipelineViewLive.ts`; what the formats session's rework of the hand-off rule will change in `placementOf` / `HandOffRules` beyond what it has announced.

## Dependencies

The pipeline layer's part for uploads is the shared-pipeline session's, specified in its own specification for uploads (in its own tree), built after its CI fix and its status contract ([T-040](../../tasks/done/T-040-show-every-file-and-stage-of-the-pipeline-to-a-status-screen.md)), all on today's rule (text and media by the name's suffix, PDF by the bytes); the formats session's rework of the rule is rebased onto it afterwards, and uploads follow that rule with no work of ours. Until that session's file `apps/server/src/UploadNames.ts` lands, our branch carries a file with only its `UploadHandoff` Reference, dropped at the rebase. Our part is committed together with that session's task for uploads, or after it, never before. Testable on a fake before that: U1, the mapping and words of U2, U2a, the panel's `not_watched` rule, and the e2e checks that do not need the pipeline. AC-1–AC-8 are accepted live only after the layer's part lands.

## What we rely on from the pipeline layer

Settled in that session's specification for uploads; stated here only as the facts our code and criteria rest on.

- **The hand-off for an upload** is `UploadHandoff`, a `Context.Reference` in `apps/server/src/UploadNames.ts`: `(upload: { fileId, contentId, name: string | undefined }) => Effect<void>`, default a no-op, the real one provided by `Pipeline.layer`. It records the name and hands the version to the same in-memory intake as a watched version; it returns at once.
- **The name rule for an upload** (DEC-051): the layer keeps a record of upload names by file ID in the server's data directory. The rule's input for an upload is the name recorded at upload; for an upload made before this change, its object's current name; with no name, the bytes only. Once the service knows the digest, its item is the authority. The trash changes nothing. So a rename of an uploaded file in the app changes nothing.
- **Reconciliation** includes uploads at every worker start, by the same rule.
- **Between an upload's record and its hand-off** a read of `states` answers `given` with the service not knowing it, never `dropped`; the route owes nothing for this.
- **The view's answers for an upload:** as for a watched candidate (`held`, `given`, `dropped`, `unknown_version`); `not_handed_over not_a_candidate` only when the rule does not take it and the service answered that it does not know the digest; a failed lookup is `given` with a per-version `failure` (retryable for transport and timeout); with the worker not ready, `given` with no service part. Our mapping shows these as SPEC-050 lines 6–7 ("Can't tell now" / "Not read") and line 4 (the pipeline's state); none reads "Not supported". `not_handed_over not_watched` is only a file gone from its folder or a file of a folder no longer watched, never an upload.

## What we build

### U1 · The upload route hands the version over (`apps/server/src/Upload.ts`)

Once per accepted upload, after `Files.record` succeeds and before the `{ id }` answer, the route calls `UploadHandoff({ fileId: recorded.id, contentId: content.contentId, name })`, with `name` as the browser sent it (or `undefined`). `Files.record` and that call run as one uninterruptible step, so a recorded file is always handed over; `UploadHandoff` is read once when the route is built. Not called for a refused or cut-off upload or a failed record. The route does nothing else with the name and does not use `PipelineHandoff`, `registrationFor` or `PassCounters`. The call returns at once, so the answer never waits for the pipeline. If the call dies after the file is recorded, the route still answers `{ id }` (an error would make the person upload a duplicate) and logs once `UPLOAD_HANDOFF_FAILED` (importance 10) with `operation_id`, `file_id`, `digest`, `error_class`; reconciliation finds the version at the next worker start. On success it logs `UPLOAD_HANDED_OVER` (importance 8) with `operation_id`, `file_id`, `digest`, `named` — never the name.

### U2 · Labels: "Not supported" only where the pipeline says it does not read the kind

The closed list of SPEC-050 gains one state, `not_watched`. `not_supported` ("Not supported") stays the one label for every version not read because of its kind: the host's `not_a_candidate` and the service's own `unsupported_format` / `unsupported_source` (SPEC-050 line 11) alike, all with the sentence below. SPEC-050's mapping line 1 becomes:

| `handOff` | `state` | `why` | `final` | Label | Tooltip / panel sentence |
|---|---|---|---|---|---|
| `not_handed_over not_a_candidate` | `not_supported` | `not_a_candidate` | true | Not supported | "Knowledge OS doesn't read this kind of file, or can't tell its kind: it goes by the extension of the file's name, and by the content for a PDF. If it is a kind Knowledge OS reads, give the file a name with its extension (an uploaded file: upload it again under that name)." |
| `not_handed_over not_watched` | `not_watched` | `not_watched` | false | Not watched | "This file isn't in a watched folder now, so it isn't processed." |
| `not_handed_over blob_unreadable` | `unavailable` | `blob_unreadable` | false | Can't tell now | unchanged |

- `not_watched` is asked again at the 10 s cadence, as today (a folder can be watched again; for a gone file it costs a request answered from the host's memory).
- The panel fetches a note once for `not_watched` (a gone file or a file of a folder no longer watched may still have one) and shows it with "This file isn't in a watched folder now; this is its last note." With none: the sentence above. That last note is an extra: the panel does not try to read it while the last processing answer says the pipeline is not ready, and reads it once when it is; a failed read keeps the state's own sentence and shows no error sentence (a 404 ends it; any other failure follows the 10-second retry rule).
- Any other case where a file of a kind the pipeline reads is not processed already has its own label in SPEC-050 ("Not handed over", "Pipeline not running", "Can't tell now", "Waiting for the server"); none reads "Not supported".
- One label, "Not supported", with a sentence true of both cases the host cannot tell apart (a kind the pipeline does not read; a kind the name does not tell, such as a text without its extension) and what the person can do (DEC-051). SPEC-050 line 11 (the service's `unsupported_format` / `unsupported_source`) shows the same sentence, so a file does not change its words when the formats session's rule moves it from the host's answer to the service's. The sentence names no extensions: the rule changes with the formats session's work.
- For an upload, "Not supported" needs the pipeline to be ready: the layer answers `not_a_candidate` for an upload only after the service has said it does not know the digest, so while the pipeline is not ready an upload of an unread kind reads the pipeline's state, unlike a placed file, whose kind is judged without the service.
- One sentence for a placed file and an upload alike: for a placed file a name with its extension is taken at the pipeline's next start (no new version, so no new hand-off; sooner once the other session's re-hand-off of dropped candidates lands), for an upload only a new upload under that name helps (the rule goes by the name recorded at upload).
- Pipeline availability `down` with reason `disabled` (a server setting that switches the pipeline off; it never starts by itself) reads "Pipeline not running" with "The pipeline is switched off on this server.", never "The server starts it again by itself." — in the column's tooltip and the panel's sentence.
- Until the server has read its record of upload names after a start, the pipeline layer answers an upload with a retryable failure, reason `upload_names_unread`; the page shows "Can't tell now" with "The pipeline didn't answer (the server is still reading its list of uploads). Asked again shortly."
- While a submission waits behind another request for the digest, the page shows "Queued" and keeps polling. Reconciliation keeps one submission per lane. Every current version in the lane whose name gives it a kind shares that wait and result. During hand-off, a final item or a retained take-in refusal from the previous submission also reads "Queued". An ongoing service stage is shown as soon as the service reports it. While the host catches up after a restart, a current version whose name gives it a kind keeps polling if the only answer is a final `unknown` item or a retained refusal. Each file's note appears without reloading the page.
- Our part lands with the pipeline layer's part ("Dependencies"), so there is no interval in which a processed upload reads "Not watched".

### U2a · A rename asks again (`apps/web/src/processing.ts`, `processingColumn.tsx`, `noteSource.ts`)

The kind of a placed file's version depends on its path, so an answer that rests on the path lasts only as long as the path (`x.bin` → `x.txt` in its folder: same content, new path). An upload's rule goes by the name recorded at upload, which a rename does not change, so for an upload the key carries no name and a rename asks nothing.

- A cell and the panel register the version together with the name the rule goes by: for a placed file its path (`FileFacts.path`, read live with `live(Queries.file, id)` as the cell already does); for an upload `""`.
- The store's key becomes file ID, content ID and that name together. When the name changes, the registration under the old key leaves and one under the new key comes: the new key has no answer, so it is asked once, as a new registration is (100 ms, the 1 s floor), and its first answer replaces what the page showed. Nothing is polled meanwhile; the request's body is unchanged (`fileId`, `contentId`).
- A rename reaches the server's copy of the Lake by the folder watch's pass (a rename in the folder) or by sync, and the request carries no name, so the first answer for the new key may still rest on the old name. An answer for a key that a rename created is therefore not trusted as final at once: when it comes back final and `not_supported`, the store asks about that key again 2 s later and once more 10 s after that, and keeps the final answer only if all three agree; a non-final answer on the way follows the normal cadence, and a different final answer replaces it. So a rename costs at most two extra requests (each subject to the 1 s floor and the one-in-flight rule). It is enough because sync between this browser and the server normally completes well within those 12 s; with the server unreachable the requests fail and the failed-request rule of SPEC-050 applies. Meanwhile the person sees the last answer — the old label — until an answer changes it, never an empty cell.
- Weighed: carrying the name in the request would let the server answer by the browser's name at once, but the route would then have to read the server's copy of the Lake, or the pipeline layer's view answer a name mismatch — both the other session's ground and a wider route. The store's re-check is built today within our files.
- Weighed: making `not_a_candidate` not final would also recover from a rename, but would ask every 10 s, for good, about every unread file on screen; a key that includes the name asks once, only when a name changes.

### U3 · Same bytes as an upload and as a file in a folder

One digest is one service item: an upload and a watched file with the same bytes show the same state and the same note (SPEC-050's rule for the same bytes at two paths); the second hand-off is linked or seen again by the queue, so the model runs once. The route's memory is already keyed by file and digest, so the two rows keep separate labels and 60 s marks while their hand-off answers differ (one `held`, the other `given`).

An observed note for a digest makes a cached `unsupported_source` for another file with those bytes eligible for a recheck, even if the old answer was final. The store asks the server about the old file as soon as the request floor allows, or when its row or note panel is drawn again. It keeps the old answer visible until the server answers. If the answer still says final `not_supported`, the same two bounded checks as for a rename apply. An unread digest with no observed note keeps its normal terminal behavior.

### U4 · Between the upload's answer and the file's arrival by sync

Nothing new to build: "Upload file" says "Uploading <name>…" until the answer; the row appears when sync brings the file, with its "Processing" cell under SPEC-050's rules (empty at most 3 s, then a label). The server's copy of the Lake has the file before the answer, so the first answer is never "Waiting for the server".

### U5 · The three files the owner tried

- The text: processed like a watched text, to "Ready" (or "Not enriched" with a reason).
- The `.docx` and the `.png`: kinds the pipeline does not read until the formats session's work lands, so they read "Not supported" with the sentence above (true: the kind is not read). When that work connects them, they take their stages (or keep "Not supported" for a kind the service refuses) with no work of ours.

### Docs

`docs/model.md`, "File": the upload bullets gain that an uploaded file is handed to the pipeline like a watched file, its kind told by the name it was uploaded with (kept by the server; a later rename does not change it) and, for a PDF, its bytes, and after the pipeline took it in by the pipeline's item; a file without its extension is uploaded again under a name with it. `docs/architecture.md`, "An uploaded file": the route hands the version over after recording it, in memory, without waiting. `docs/development.md`, "The pipeline": uploads are processed too and are found again at every pipeline start; the paragraph that warns about the first start after an upgrade gains that every earlier upload of a kind the rule takes is processed then too, and with a text model configured its text goes to that model.

## Acceptance criteria

The stand is SPEC-050's ("Acceptance criteria", first paragraph: directories, variables including the recording's allowed digest, real Chrome), with no folder added; "the pipeline's ready" and the 3 s label rule are as defined there. Each criterion starts from the "Upload file" button under `#file`'s table, with invented files: `memo.txt` (≥ 2,000 characters), `book.pdf` (≥ 3 pages, native text), `talk.wav` (20–60 s of speech, its digest allowed), `photo.png` and `letter.docx` (kinds the pipeline does not read yet), `notes` (a text with no extension).

### AC-1 · A text, a PDF and a recording uploaded with the button pass their stages to "Ready" and show their enriched notes

- **Verified by:** with `#file`'s page open, upload `memo.txt`, `book.pdf`, `talk.wav` one after another; record each row's "Processing" cell every 2 s until terminal or 40 minutes; then open each file's page; read the service's item for each digest independently (its HTTP service or SQLite).
- **Passes when:** each row shows at least one of "Queued", "Converting", "Enriching" / "Waiting to enrich" before "Ready", in that order with no step back, and ends at "Ready"; each page's "Note" panel shows the whole note, its SHA-256 equal to the service's `note.sha256`, its header's `sha256` the digest of the version, enriched as SPEC-050 AC-2 defines; no row reads "Not watched" or "Not supported" at any time.
- **Trace:** per upload one `UPLOAD_HANDED_OVER` with its `file_id` and `digest`, then the host's `HANDOFF_ENQUEUED`, `SUBMITTED` and `OUTCOME` for that digest; `PROCESSING_CHANGED` for that `file_id` ending at `to=ready`; one `NOTE_SERVED` per page open.

### AC-2 · A file not read because of its kind reads "Not supported" with its sentence, and only such a file

- **Verified by:** upload `mystery.bin` (invented random bytes, not starting with `%PDF-`); open its page. In the mapping's tests with a fake view: every `handOff` answer listed under "What we rely on from the pipeline layer". Observation, not a criterion: `photo.png` and `letter.docx` read "Not supported" before the formats session's work and their stages (or still "Not supported") after it.
- **Passes when:** its row reads "Not supported" with "Knowledge OS doesn't read this kind of file, or can't tell its kind: it goes by the extension of the file's name, and by the content for a PDF. If it is a kind Knowledge OS reads, give the file a name with its extension (an uploaded file: upload it again under that name)." within 3 s of the row being drawn and never another label; its page says the same, shows no note and makes no `GET /notes` request; in the tests `not_a_candidate` and the service's `unsupported_format` / `unsupported_source` give `not_supported` (final) with that sentence, `not_watched` gives `not_watched` ("Not watched", not final), `blob_unreadable` gives "Can't tell now".
- **Trace:** `UPLOAD_HANDED_OVER` with its `file_id` and `digest`; the host's `PREFIX_SKIPPED reason=not_pdf`; `PROCESSING_CHANGED to=not_supported why=not_a_candidate`.

### AC-3 · The upload never waits for the pipeline

- **Verified by:** start the server so that the pipeline cannot start (no `uv` on its `PATH`); upload `memo.txt` and a 50 MB invented `.bin` file; read each `POST /files` time in the browser's network log. Baseline: the same two uploads on a stand of the base commit `29afeb0` (no hand-off at all), same machine.
- **Passes when:** each `POST /files` answers within 0.5 s of the baseline's time for the same file; `memo.txt` reads "Pipeline not running" (never "Queued", never "Not watched"); the `.bin` file reads "Pipeline not running" too (an upload's unread kind is told only once the pipeline is ready; AC-2 covers "Not supported" then).
- **Trace:** for `memo.txt` the host's `HANDOFF_ENQUEUED` with the origin the pipeline layer gives an upload's hand-off and the route's `UPLOAD_HANDED_OVER` for its digest less than 100 ms apart by their timestamps; `UPLOAD_HANDED_OVER` for the `.bin` file too; `PIPELINE_SEEN to=down`.

### AC-4 · An upload the pipeline never received is picked up after a server restart

- **Verified by:** as AC-3, upload `talk.wav` while the pipeline cannot start (so it waits only in the host's memory); stop the server; start it again with `uv` on the `PATH`; keep `#file`'s page open or reopen it.
- **Passes when:** without a new upload, `talk.wav`'s row goes through its stages to "Ready" and its page shows the enriched note; the service received the digest once.
- **Trace:** after the restart, the host's `RECONCILED` counts the upload among `submitted` (`versions` includes it); `HANDOFF_ENQUEUED` with `origin=reconcile` for its digest; `PROCESSING_CHANGED` for its `file_id` ending at `to=ready`.

### AC-5 · Renaming an upload after the pipeline took it in changes neither its state nor its note

- **Verified by:** after AC-1, rename `memo.txt`'s object to `memo` (no extension) in the app; watch its row and page for 30 s; restart the server and watch again.
- **Passes when:** the row keeps "Ready" and the page the same note SHA-256, before and after the restart; the service's feed has no new `step_started` for the digest.
- **Trace:** no `PROCESSING_CHANGED` for that `file_id` after the rename except `from=none` after the restart, to `ready`.

### AC-6 · An upload with no extension: a PDF is read by its bytes, a text reads "Not supported" until it is uploaded again with its extension

- **Verified by:** upload `notes` (text, no extension) and a copy of `book.pdf` named `book` (no extension); rename `notes`'s object to `notes.txt` in the app and watch its row for 30 s; then upload the same text again as `notes.txt`.
- **Passes when:** `book` passes its stages to "Ready" (the PDF prefix) with the same note as `book.pdf` (same digest, U3); `notes` reads "Not supported" with "Knowledge OS doesn't read this kind of file, or can't tell its kind: it goes by the extension of the file's name, and by the content for a PDF. If it is a kind Knowledge OS reads, give the file a name with its extension (an uploaded file: upload it again under that name).", and still does 30 s after the rename; the new upload `notes.txt` passes its stages to "Ready" with its enriched note, while `notes` keeps "Not supported".
- **Trace:** `UPLOAD_HANDED_OVER` for each upload with its `file_id` and `digest`; the host's `PREFIX_SELECTED` for `book`'s digest and `PREFIX_SKIPPED` for `notes`'s; `PROCESSING_CHANGED to=not_supported why=not_a_candidate` for `notes`'s `file_id` and no change after the rename; for `notes.txt`'s `file_id` (same digest) `TEXT_CANDIDATE_SELECTED` and a series ending at `to=ready`.

### AC-7 · The same bytes uploaded and in a watched folder are processed once and show the same state and note

- **Verified by:** add a watched folder holding `copy.txt`, the same bytes as an uploaded `memo.txt`; open the folder's page and `#file`'s page.
- **Passes when:** both rows show the same terminal label and both pages the same note SHA-256; the service's feed has one item for the digest and one `step_started describe` for its epoch.
- **Trace:** two `PROCESSING_CHANGED` series, one per `file_id`, ending at the same `to`.

### AC-8 · A file gone from its folder, or of a folder no longer watched, reads "Not watched", not "Not supported"

- **Verified by:** with a watched folder holding `old.txt` at "Ready", delete `old.txt` from the folder; open `#file`'s page and `old.txt`'s page.
- **Passes when:** the row reads "Not watched" with "This file isn't in a watched folder now, so it isn't processed."; the page shows its last note with "This file isn't in a watched folder now; this is its last note."; the row is asked again at most every 10 s.
- **Trace:** `PROCESSING_CHANGED to=not_watched why=not_watched`; `NOTE_SERVED` for its digest.

## Scope of change

Ours (may change): `apps/server/src/Upload.ts` and `Upload.test.ts`; carried until the other session's commit lands: a copy of its `apps/server/src/UploadNames.ts` with only the `UploadHandoff` Reference; `apps/server/src/ProcessingState.ts` and its test (line 1, the new state); `apps/web/src/processingWords.ts` and its test (the new state, its label and sentences; the new sentence of "Not supported"); `apps/web/src/processingColumn.tsx` (the new state's tone; the name it registers, U2a); `apps/web/src/processing.ts` (the key with the name, U2a); `apps/web/src/processing.ts` (terminal by `final` already; `not_watched` in the 10 s cadence); `apps/web/src/noteSource.ts` and `notePanel.tsx` (the `not_watched` note and remark move to the new state); the closed label list in `apps/web/e2e/files.spec.ts` and `processing.spec.ts`; `apps/web/e2e/upload.spec.ts`; the `disabled` sentence in `processingWords.ts`; the docs paragraphs under "Docs".

This specification supersedes these parts of SPEC-050: mapping line 1 (`not_a_candidate` and `not_watched` as `not_supported`); in "Web: the column", the sentence that a file gone from its folder or in a folder no longer watched shows "Not supported"; the paragraph on terminal states where it names `not_supported` for `not_watched`; the 10 s polling bullet's "`not_supported` for `not_watched`"; the panel's fetch "once for a `not_supported` version whose `why` is `not_watched`" and its remark, which now belong to the state `not_watched`; AC-2's "Knowledge OS doesn't read this kind of file yet." for `data.bin`, which now reads the sentence of U2 under the same label "Not supported"; and line 11's tooltip, which now is that sentence too. The one line to add at the top of SPEC-050 when this is ready: "Mapping line 1 and the rules that name `not_supported` for `not_watched` are replaced by [SPEC-051](SPEC-051-a-file-uploaded-in-the-app-is-processed.md), U2."

The pipeline layer's (the shared-pipeline session's task and specification for uploads): `apps/server/src/UploadNames.ts`, `Pipeline.ts`, `PipelineViewLive.ts`, `PipelineQueue.ts`, `FolderWatch.ts` as that specification says.

Must not change: `packages/lake` (schema, events, queries); the upload's request and answer; `folderFiles.tsx`, `pages.tsx`, `dataTable.tsx`, `addFolder.tsx`, `uploadFile.tsx`.

Must keep working: every SPEC-050 criterion (a watched file's stages, the panel, the restart, the polling bounds); an upload's bytes, name, page and download (`upload.spec.ts`); an upload is answered whatever the pipeline's state.

Tests that guard it (behaviour): the upload route calls `UploadHandoff` exactly once per recorded file with its file ID, content ID and the name as sent (or `undefined`), never for a refused or cut-off upload or a failed record, answers the same with the default no-op, answers `{ id }` when the call dies, and reads the Reference once when built; the store asks again when a placed file's registered path changes (an upload's key carries no name), and keeps a final answer while the name stays (a fake fetch counts one request after a rename, none while nothing changes); on fake timers, a rename whose first answer is a final `not_supported` gets exactly two more requests, at 2 s and 10 s after it, and keeps "Not supported" only if both agree; a different answer on either check replaces it; a non-final answer on the way follows the normal cadence; no further request after the second check; the mapping gives `not_supported` for `not_a_candidate` and the service's unsupported answers, with one sentence, `not_watched` for `not_watched` (not final), `unavailable` for `blob_unreadable`; the words give "Not supported"'s new sentence, "Not watched" and its sentences, and the `disabled` sentence for a pipeline switched off; e2e on the built app (the test servers run with the pipeline switched off unless a test opts in, so the upload and processing tests assert membership in the closed set for that case: "Not watched" before the pipeline layer hands uploads over, "Pipeline not running" with "The pipeline is switched off on this server." after it, "Not supported" only where the pipeline runs): an uploaded `.bin` of random bytes reads "Not supported", and an uploaded text's row reads a label from the closed list other than "Not watched" and "Not supported".

## Open questions

- [non-blocking] Renaming an uploaded file does not change how it is read (the name recorded at upload decides, DEC-051); the remedy for a wrong name is a new upload. A Lake fact for the uploaded name stays the owner's and the app's author's choice. Recommendation: accept.
- [non-blocking] SPEC-050 (ready, committed) states mapping line 1's `not_watched` as `not_supported`; this specification replaces that line. Recommendation: the Orchestrator adds a one-line pointer to SPEC-050 when this becomes ready ("Changing a ready specification").
- [non-blocking] An upload's "Content" panel still shows no preview (its media type is unknown without a path). Recommendation: a separate change; the note panel works without it.
- [non-blocking] For the owner: a text whose name has no extension reads "Not supported" ("… or can't tell its kind …; give the name its extension"), because the host's rule tells text only by the name. Telling text from its bytes (valid UTF-8 with no NUL in the first bytes) would let such a file be read; it is the hand-off rule's change, owned by the shared-pipeline and formats sessions, costs a byte read per non-candidate and risks taking a binary file for text (DEC-051, D). Recommendation: not now; ask the owner whether he wants it, since it changes what he sees.
- [non-blocking] Recording consent: an uploaded recording goes to the speech text model only when its digest is in `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256`, exactly as a watched one. Recommendation: nothing changes; say it in the docs bullet.

- Read on 2026-11-24 by one Verifier; corrected by 13 findings over three passes (3 blocking). Read again on 2026-11-24 after the alignment with the pipeline layer's specification for uploads; corrected in total by 15 findings over all passes (4 blocking).

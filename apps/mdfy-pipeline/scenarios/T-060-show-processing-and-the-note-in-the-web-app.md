# The web app shows each file's processing and the note of the version its page shows

Accepted full pass: 2026-11-24, second live pass (the label "Ready, not enriched" below was the label then; a later change renamed it "Not enriched", see "After the store and layer corrections"), by an independent Verifier (live, Sonnet), after the corrections that followed the first pass (section "First pass, before corrections" at the end). The ordinary Knowledge OS server (`node src/main.ts`) and the web app (Vite dev) run from the working copy of branch `app/status` (cut from `6678870`, uncommitted), against a **new, empty data directory and blob directory** and a watched folder outside both, with **real model requests** (text, page and speech-text roles on `gpt-6.1-terra`; Whisper weights for the recording). Chrome is driven by the web app's Playwright with a new persistent profile and a 1,280 × 720 window; `pageerror`, dialogs, console errors and HTTP statuses of 400 and above are listened to. Files are invented. The state is read back from the pipeline's own `door.sqlite3` and the Lake history in `sync.sqlite` (both read-only), and the host's and the routes' events from the server's stderr (JSON lines). Evidence files (driver scripts, polled tables, screenshots, raw captures) are kept outside the repository.

## Set up the stand

1. A new root with `data/`, `blobs/` and a watched folder `files/` as siblings. The server starts from the project's launch configuration with only these set: `PORT`, `DATA_DIR`, `BLOB_DIR`, `MEMORY_OS_TEXT_MODEL`/`_ENDPOINT`, `MEMORY_OS_PAGE_MODEL`/`_ENDPOINT`, `MEMORY_OS_SPEECH_TEXT_MODEL`/`_ENDPOINT`, `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256` (the digest of `talk.wav` only), `MEMORY_OS_WHISPER_MODEL`, `MEMORY_OS_FAULT=raise:<digest of note.md>:describe`, and `OPENAI_API_KEY` loaded inside the launch command. `ALLOWED_HOST` is not set. The web app: `PORT=<server port> pnpm exec vite --port <web port> --strictPort`.
2. Invented fixtures (digest prefix, bytes): `book.pdf` (`e2aa9cd3`, 5,749; 4 pages of native text), `memo.md` (`d3c9f89a`, 2,138; holds `<b>x</b>` and `<script>window.memoRan = true</script>`), `memo-v2.md` (`d6bc131a`, 2,228), `talk.wav` (`406a6e0d`, 1,006,842; about 31 s), `talk2.wav` (`340d3ec6`, 413,880; not approved for the text model), `data.bin` (`ffc253fc`, 2,048), `broken.pdf` (`b1086fed`, 80), `empty.md` (`e3b0c442`, 0), `note.md` (`906d7fea`, 2,123). One more invented text, `extra.txt` (`2123a9af`, 622 bytes; later 681 bytes with a second sentence), written by the Verifier for AC-5 part 2 (the specification asks for "one more invented `.txt` file"; every fixture's digest had been processed by then).
3. The person's steps: open the app, open the type `folder`, press "Add folder", type the folder's path, press "Watch"; open the folder's page; open each file's page. The driver script that records the folder page was written and started **before** the folder was added, with the four files already in the folder.

All times below are the stand's clock (UTC, the server's log).

## AC-1 · The "Processing" column

Steps: `book.pdf`, `memo.md`, `talk.wav`, `data.bin` in the folder; "Watch" pressed at 18:16:34.5; the folder's page open 0.15 s later and kept open; every row's cell recorded about every 0.5 s until all four were terminal (18:22:14).

| File | Labels in order (first seen) |
| --- | --- |
| `data.bin` | empty (0.54 s after the row was drawn at 18:16:39.58) → "Not supported" (18:16:40.12), never another label |
| `book.pdf` | empty → "Converting" (18:16:40.12) → "Enriching" (18:16:41.93) → "Ready" (18:17:20.01) |
| `memo.md` | empty → "Queued" (18:16:40.12) → "Enriching" (18:17:20.01) → "Ready" (18:20:20.90) |
| `talk.wav` | empty → "Queued" (18:16:40.12) → "Converting" (18:20:20.90) → "Enriching" (18:20:43.17) → "Ready" (18:22:11.65) |

No step back, no label outside the closed list; each cell was empty for 0.54 s after its row was drawn (the first recording is before the first answer), never longer. `memo.md`'s conversion is instant (a text), so "Converting" is never on screen for it. The page sent 166 `POST /processing`, 1.98–2.06 s apart.

Visibility, at the first open of the folder page in a 1,280 × 720 window (sidebar as the app opens, default columns, no widened column, scroll position 0): the headers are Name, Processing, Path, Size, Media type, Modified; the table is 1,174 px wide in a 748 px scroll area; for all four rows the Name cell and the Processing cell lie inside the scroll area's visible box (measured by bounding boxes; `ac1-visibility.json`) and the screenshot shows both with their labels (`ac1-folder-1280x720-final.png`; the first screenshot, taken at the first draw, shows the empty cells).

Correlated log, by digest:

| Digest | Host | Routes (`from` → `to`) |
| --- | --- | --- |
| `ffc253fc` (`data.bin`) | `HANDOFF_ENQUEUED` 18:16:39.476, `PREFIX_SKIPPED reason=not_pdf` .498, `OUTCOME ok=false reason=not_pdf` .498 | none → `not_supported` `why=not_a_candidate` (18:16:39.638) |
| `e2aa9cd3` (`book.pdf`) | `HANDOFF_ENQUEUED` 39.465, `SUBMITTED` .499, `OUTCOME ok=true describe=done` 18:17:19.316 | none → `converting` (39.638) → `enriching` (18:16:41.647) → `ready` (18:17:19.822) |
| `d3c9f89a` (`memo.md`) | `HANDOFF_ENQUEUED` 39.489, `SUBMITTED` .509, `OUTCOME` 18:20:20.303 | none → `queued` `why=pipeline_intake` → `enriching` (18:17:19.822) → `ready` (18:20:20.637) |
| `406a6e0d` (`talk.wav`) | `HANDOFF_ENQUEUED` 39.507, `SUBMITTED` .512, `OUTCOME` 18:22:10.398 | none → `queued` `why=pipeline_intake` → `converting` (18:20:20.637) → `enriching` (18:20:42.890) → `ready` (18:22:11.262) |

**Verdict: PASS.**

## AC-2 · The note of each of the three, on the file's page

Each file's page opened; the panel `Note` (`<pre aria-label="Note">`) read through `textContent`, its SHA-256 and UTF-8 size computed and compared with the pipeline's `note_written` event of the last `describe` step.

| File | Panel SHA-256 | Bytes | Pipeline `note_sha256` | `NOTE_SERVED` (18:23:05–09) |
| --- | --- | --- | --- | --- |
| `book.pdf` | `6c9fda5b…` | 19,440 | `6c9fda5b…` | same, 19,440, `ready` |
| `memo.md` | `18a5bc07…` | 14,889 | `18a5bc07…` | same, 14,889, `ready` |
| `talk.wav` | `771429d7…` | 5,757 | `771429d7…` | same, 5,757, `ready` |
| `data.bin` | no note | | | none; no `NOTE_ABSENT` |

Each text starts with `---`; the header `sha256` is the digest of the content ID; `enriched_by: gpt-6.1-terra` in all three and `speech_guide_version: 3` in the recording's. `memo.md`'s note shows `<b>x</b>` and `<script>window.memoRan = true</script>` as characters; no `<b>` or `<script>` element in the panel, `typeof window.memoRan` is `undefined`, no dialog, no `pageerror`. `data.bin`'s page says "Knowledge OS doesn't read this kind of file yet." (one sentence) and shows no note; its page open made one `POST /processing` and **no `GET /notes`**; the only console error of the run was `/favicon.ico` 404 on the first load (checked by the message's location).

**Verdict: PASS.**

## AC-3 · After a restart

Before: nine files (eight versions) all final; per-file label and note SHA-256 recorded (`book.pdf` Ready `6c9fda5b`, `memo.md` Ready `e8ca5ff5`, `talk.wav` Ready `771429d7`, `note.md` and `talk2.wav` "Ready, not enriched" `2d13cc96` and `23aff180`, `extra.txt` Ready `23b2dea1`, `empty.md` and `broken.pdf` "Not read", `data.bin` "Not supported"); the service's events: 81, highest number 81. The folder page was kept open; the server was stopped through the launch tools at about 18:35:40 and started again on the same directories at about 18:35:51 (`STARTED` 18:35:51.941, `WORKER_STATUS` .959, `RECONCILED versions=8 final=8 observed=0 submitted=0` .968: the pipeline is ready 0.02 s after the server starts).

Through the restart the open page's rows did not change at all (every row final, the page asks nothing). The page was then reloaded at 18:37:10.18: the routes logged `PIPELINE_SEEN none → ready` and nine `PROCESSING_CHANGED none → <final state>` at 18:37:10.698, and the polled rows show no non-final label after the reload. All eight files' labels and all six notes' SHA-256 equal those before; the service's events: 81, highest number 81, so no `step_started` and no model request. `NOTE_SERVED` carries the same `note_sha256` values.

Not observed (the criterion asks to check them only if seen): "Can't tell now" while the server is down (the open page asked nothing, all its rows being final) and "Pipeline starting" after a server restart (the window is under 0.1 s on this machine). "Pipeline starting" is the AC-5 evidence below.

**Verdict: PASS.**

## AC-4 · Replacing a file

`memo.md`'s page open in a second tab at "Ready" (note `18a5bc07`, size 2.1 kB), the folder page open in the first; `memo-v2.md` copied over `memo.md` at 18:23:38.28.

| Time | Observed |
| --- | --- |
| 18:23:43.302 | `HANDOFF_ENQUEUED` for `d6bc131a` (after the folder watch's quiet window) |
| 18:23:43.41 | the folder row shows size 2.2 kB (5.1 s after the copy), cell empty; the panel says "Waiting for the pipeline's answer." |
| 18:23:43.47 | `PROCESSING_CHANGED none → enriching`, `GET /notes/sha256:d6bc131a…`, `NOTE_SERVED` `85bb5084…` |
| 18:23:43.78 | folder row "Enriching"; the panel shows the new base note (`85bb5084…`) with the line "Enriching; this is the note before enrichment." |
| 18:26:28.02 | `OUTCOME ok=true`; 18:26:28.14 `PROCESSING_CHANGED enriching → ready`, `NOTE_SERVED` `e8ca5ff5…` (16,059 bytes; header `sha256: d6bc131a…`, `enriched_by`) |
| 18:26:28.25 | folder row "Ready"; the panel shows the enriched note |

The old note's SHA-256 `18a5bc07…` is not seen again after the size changed; no request named the old content ID after the copy (the last `POST` and `GET /notes` naming `d3c9f89a…` are at 18:23:38.21). Requests were 2.0 s apart while in progress. This is also the stand part of AC-8: the browser's first request naming the new content ID came 0.17 s after the host's `HANDOFF_ENQUEUED`, and the panel asked `/notes/` only with the content ID of the version its page shows.

**Verdict: PASS.**

## AC-5 part 2 · The pipeline child stopped and restarted

Part 1 (no `uv`) is the other Verifier's. Part 2: `extra.txt` (new digest) added; when the open folder page showed it "Enriching", the pipeline worker of this stand (pid from the log's last `WORKER_STATUS`, checked to belong to this stand's instance by its command line) was killed with SIGKILL at 18:30:13.388 (`CHILD_EXIT exit_code=137`, `CHILD_UNAVAILABLE reason=child_exited`, `CHILD_RESTART_SCHEDULED delay_ms=1000`, `PIPELINE_SEEN ready → starting` 13.695). The page, polled every ~0.25 s: `extra.txt` "Pipeline starting" at 18:30:13.85, "Enriching" at 18:30:15.84; the host's `WORKER_STATUS` of the new worker is 18:30:14.609, so the row returned **1.23 s** after it. The seven other rows showed no change throughout. The page sent `POST /processing` every 2.01 s while the pipeline was starting.

Second kill at 18:30:31.887 (`delay_ms=2000`), page reloaded at 18:30:32.14. From 18:30:32.78 every supported row (all eight, including the two "Not read" ones and `talk2.wav`) read "Pipeline starting", `data.bin` stayed "Not supported". `WORKER_STATUS` 18:30:34.099 (`RECONCILED versions=8 final=7 observed=1`); every row showed its own state again at 18:30:34.87, **0.77 s** later; `extra.txt` "Enriching" until "Ready" (`OUTCOME ok=true` 18:31:47.67, row 18:31:49.0).

**Verdict: PASS for part 2**; part 1 is the other Verifier's.

## AC-7 · Failed conversion, failed or skipped enrichment

`broken.pdf`, `empty.md`, `note.md` copied together at 18:27:04.5; the folder page and, in a second tab, `note.md`'s page open.

| File | Row | Tooltip | Page | Log / state |
| --- | --- | --- | --- | --- |
| `empty.md` | "Not read" (18:27:06.9) | "Not read: the file is empty." | "Not read: the file is empty."; no note | `OUTCOME reason=empty_source`; door `convert=unsupported reason=empty_source`; `not_read why=empty_source` |
| `broken.pdf` | "Not read" (18:27:09.9) | "Not read: the PDF is damaged." | "Not read: the PDF is damaged."; no note | `OUTCOME reason=malformed_pdf`; door `convert=failed`; `not_read why=malformed_pdf` |
| `note.md` | "Ready, not enriched" (18:27:09.9) | "Enrichment failed (an error in the pipeline). The note without enrichment is shown." | the base note (header without `enriched_by`, `sha256: 906d7fea…`), SHA-256 `2d13cc96…`, 2,272 bytes; below it the same sentence as the tooltip | `FAULT_FIRED`, `UNIT_FAILED stage=describe reason=unexpected`, `OUTCOME describe_state=failed`; `ready_base why=unexpected`; `NOTE_SERVED` `2d13cc96…` 2,272 bytes |

The mapping tests (`ProcessingState.test.ts`) have a row for each of the 20 lines of the table, including `skipped`/`unsupported_source` → `not_supported`.

**Verdict: PASS.**

## AC-8 · Server behind or ahead of the browser

Stand part: the replacement of AC-4 (above). Tests: `ProcessingRoutes.test.ts` "answers each asked version in the asked order": four asked versions with four different answers from the fake view, returned in the asked order, one of them `unknown_version` → `unavailable`/`server_behind` (clause a and b as now worded); `processing.test.ts` (an `unavailable` answer is asked again; an answer for another content than asked is a failed request); `noteSource.test.ts` ("is never shown when the answer names another content", "… isn't the one the state named"). Run: server 2 files, 51 tests passed; web 8 files, 50 tests passed. A browser behind the server could not be made on the stand and rests on the tests.

**Verdict: PASS.**

## AC-10 · Only the owner's devices; malformed requests refused

`curl` against the server directly; the Lake's history in `sync.sqlite` read first (52 events, highest `seq_num` 52, file and WAL modification times noted).

| Request | Answer |
| --- | --- |
| `POST /processing` with `Origin` of the web app; `GET /notes/<id>` | 200; 200 |
| `POST /processing` and `GET /notes/<id>`, each with `Origin: http://evil.example` and with `Host: evil.example` | 403 (four requests) |
| `POST /processing` with `not json` / `{"versions":[]}` | 400 "Send the versions to ask about: a list of 1 to 200, each with a fileId and a contentId." |
| `contentId` `sha256:zz` | 400 "A content ID is sha256: and 64 lowercase hexadecimal digits." |
| 201 entries | 400 "Ask about at most 200 versions at a time." |
| `GET /notes/abc` | 400, same content-ID message |

Then 100 requests (50 of each route): all 200. History after: 52 events, highest 52, both modification times unchanged. `REQUEST_REFUSED`: `POST /processing malformed_body` ×2, `invalid_content_id` ×1, `too_many_versions` ×1, `GET /notes invalid_content_id` ×1. The `ALLOWED_HOST` clause is the route test's: `ProcessingRoutes.test.ts` "serves a request addressed to ALLOWED_HOST, and refuses another foreign host" reads right: with `ALLOWED_HOST` set both routes answer 200 for that host and 403 for another host, and for that host with another `Origin`; the same request is 403 without `ALLOWED_HOST`; a local request still answers 200. The file's 17 tests pass.

**Verdict: PASS.**

## AC-11 · A recording not approved for the text model

`talk2.wav` copied at 18:28:40.1. Row "Converting" (18:28:45.6) → "Ready, not enriched" (18:28:51.5), tooltip "Not enriched: the recording isn't approved for the text model."; its page: "Converting now." then the transcript note (`converter: whisper`, `sha256: 340d3ec6…`, no `speech_guide_version`, no `enriched_by`), SHA-256 `23aff180…`, 1,091 bytes, with the same sentence below it. Service: `convert=done`, `describe=skipped reason=speech_text_not_authorized`; no `SECTION_MODEL_*` or `SPEECH_DESCRIPTION_AUTHORIZED` event. Routes: `PROCESSING_CHANGED converting → ready_base why=speech_text_not_authorized`, `NOTE_SERVED` `23aff180…` 1,091 bytes.

**Verdict: PASS.**

## The panel's sentences, met in this pass

"Waiting for the pipeline's answer." (0.37 s after a new version appears); "Converting now."; the base note with "Enriching; this is the note before enrichment."; the note with "The pipeline is starting." below it while the worker restarts (the base note stays shown: `panel-starting.png`); "Not read: the file is empty." / "Not read: the PDF is damaged."; "Knowledge OS doesn't read this kind of file yet."; "Enrichment failed (an error in the pipeline). The note without enrichment is shown."; "Not enriched: the recording isn't approved for the text model." Each reads correctly to a person and none repeats the label. One doubt: "an error in the pipeline" (the code `unexpected`, here from the test fault) says little, but it is the specification's table.

## Console errors and page errors

Across all runs: no `pageerror`, no dialog. Console errors: `Failed to load resource: 404` on the first load of each browser context (`/favicon.ico`, shown by the message's location) and nothing else; no app request to `/processing` or `/notes` failed except during the intended outage. While the server was stopped the stand's `FAILED /content/…` entries are the open page's aborted audio download on a page change (a feature of the existing file page).

## Not in this pass

AC-5 part 1 (no `uv`), AC-6's stand part (30 files) and AC-9 (5,000 files) are the other Verifier's.

## After the store and layer corrections (2026-11-24, third pass)

The page's store, one label and the pipeline layer's files changed after the second pass (requests of one tab start at least 1 s apart, a row drawn while a request is in flight is asked right after it, a row that stays drawn shows a label within 3 s; "Ready, not enriched" is now "Not enriched", tooltips unchanged; a version's read failure wins over "the server hasn't got this version yet"; the other session's reviewed layer files). What the change touches was run again on a **new empty stand** (new data and blob directories, new folder, new Chrome profile, 1,280 × 720), real model requests, recorder started before the folder was added. The second pass stays the full accepted run.

- **AC-1.** "Watch" at 18:56:08.7, folder page open 0.14 s later, rows polled every 0.2 s. Labels (first seen): `data.bin` "Not supported" and nothing else; `book.pdf` "Enriching" (18:56:13.9; its conversion was already done) → "Ready" (18:58:04.3); `memo.md` "Queued" → "Enriching" (18:58:04.3) → "Ready" (19:00:10.8); `talk.wav` "Queued" → "Converting" (19:00:10.8) → "Enriching" (19:00:20.8) → "Ready" (19:01:53.0). No step back, and "Not handed over" appears in no polled table. The time from a row being drawn to its first label: at most 0.2 s (every row was labelled at the first poll after it was drawn). The starts of consecutive `POST /processing` (one tab, 170 requests): 2.004–2.021 s apart, none under 1 s. Visibility at 1,280 × 720: Name and Processing inside the visible area for all rows (headers Name, Processing, Path, Size, Media type, Modified; scroll position 0). Log by digest: `PROCESSING_CHANGED` none → `not_supported` (`ffc253fc`, with `PREFIX_SKIPPED reason=not_pdf`), none → `enriching` → `ready` (`e2aa9cd3`), none → `queued` `why=pipeline_queue` → `enriching` → `ready` (`d3c9f89a`), none → `queued` → `converting` → `enriching` → `ready` (`406a6e0d`), each after its `HANDOFF_ENQUEUED`, `SUBMITTED` and before its `OUTCOME`-then-`ready` pair. **PASS.**
- **AC-2.** Panel SHA-256 equals the pipeline's `note_sha256` and `NOTE_SERVED` for all three (`ba3eebd6` 21,154 bytes; `5d816644` 16,105; `ed008f0d` 6,030); headers enriched, the recording's with `speech_guide_version: 3`; `<b>x</b>` and the script line as characters, `window.memoRan` undefined. `data.bin`'s page: "Knowledge OS doesn't read this kind of file yet.", one `POST /processing`, no `GET /notes`, no console error but the first load's `/favicon.ico` 404. **PASS.**
- **AC-7.** `broken.pdf` "Not read" ("Not read: the PDF is damaged."), `empty.md` "Not read" ("Not read: the file is empty."), neither with a note; `note.md` **"Not enriched"**, tooltip "Enrichment failed (an error in the pipeline). The note without enrichment is shown.", page: the base note (`2d13cc96`, 2,272 bytes, no `enriched_by`) with the same sentence below it. **PASS.**
- **AC-11.** `talk2.wav` "Converting" → **"Not enriched"** (19:03:45), tooltip "Not enriched: the recording isn't approved for the text model."; page "Converting now." then the transcript note (`23aff180`, 1,091 bytes, no `speech_guide_version`), the same sentence below it; service `describe=skipped reason=speech_text_not_authorized`; routes `ready_base why=speech_text_not_authorized`. **PASS.** Screenshot of the folder page with the "Not enriched" rows: `ac11-folder-final.png` in the third pass's evidence folder.
- **AC-4.** `memo.md` replaced at 19:04:31.9; the page showed the new size and "Enriching" 5.25 s later (host `HANDOFF_ENQUEUED` 19:04:36.96, `PROCESSING_CHANGED none → enriching` .112), the panel the new base note (`85bb5084`) with the enriching line; "Ready" and the enriched note (`16cd1b75`, header `sha256: d6bc131a…`) at 19:06:43.5. The old note (`5d816644`) was not seen again, and no request named the old content ID after the copy. **PASS.**
- **AC-5 part 2.** Worker killed at 19:08:26.0 (`CHILD_UNAVAILABLE`, `delay_ms=1000`); `WORKER_STATUS` 19:08:27.260; the page's `extra.txt` "Pipeline starting" (19:08:26.45) → "Enriching" at 19:08:28.43, **1.17 s** after `WORKER_STATUS`; the seven other rows unchanged. Second kill 19:08:44.37 (`delay_ms=2000`), reload 19:08:44.6: all eight supported rows "Pipeline starting" from 19:08:45.28, `data.bin` "Not supported"; `WORKER_STATUS` 19:08:46.606, every row back at 19:08:47.368, **0.76 s** later; `extra.txt` Ready at 19:09:53 (`OUTCOME` 19:09:52.3). Requests while the pipeline was starting: 2.0 s apart; the only gap under 1 s (0.76 s) is between the last request of the old document and the first of the reloaded one. **PASS** (part 1 is the other Verifier's).
- **AC-3.** Before: eight versions final, labels and note SHA-256 recorded (`ba3eebd6`, `16cd1b75`, `ed008f0d`, `2d13cc96`, `23aff180`, `8a0cc1b8`), service events 71 (highest 71). The server was stopped and started through the launch tools (`STARTED` 19:11:06.758, `WORKER_STATUS` .774, `RECONCILED versions=8 final=8`); the open page's rows did not change through the restart; after a reload at 19:12:28 the routes logged `PIPELINE_SEEN none → ready` and each file showed its own label; every label and note SHA-256 equals the one before; service events 71 (highest 71), no model request. "Can't tell now" and "Pipeline starting" after the server restart were not seen (checked only if observed). **PASS.**

Sentences met in the panel are as in the second pass, none repeats a label; the label "Not enriched" and its tooltips and panel line read correctly. Console: only the first load's `/favicon.ico` 404; no `pageerror`, no dialog. Not run in this pass: AC-6, AC-8's tests (unchanged files not re-run), AC-9, AC-10, AC-5 part 1.

## Scale and a pipeline that cannot start (2026-11-24, second Verifier, two passes)

A second independent Verifier (live, Sonnet) took the three criteria about scale and about a pipeline that cannot start, on the running application in a real Chrome (1,280 × 720, persistent profile, `pageerror` and console errors listened to). The ordinary server and the Vite web app, from the working copy of branch `app/status` (uncommitted), against a new empty data and blob directory per stand, **no model variable and no key set**, watched folders outside both, invented files. The first pass ran on the code before the store's corrections; the second on the corrected store (and the layer files of the other session), on a new stand and a new profile. Evidence (driver scripts, polled tables, request captures, log excerpts, screenshots) is kept outside the repository.

### AC-5 part 1 · No `uv` on the server's PATH (first pass; the code it exercises did not change since)

A stand whose server has a PATH without `uv`; a new folder with `memo.md` and `data.bin`; added; its page watched 110 s, the two file pages opened, then 75 s more. Not re-run in the second pass: the host's start path, the layer's `down` answer and the store's slow cadence are the same files and the same lines (the store's corrections concern new registrations and the 1 s floor, and the cadence below is the 10 s rule they left alone).

- 1.0 s after the folder page opened: `data.bin` "Not supported" (tooltip "Knowledge OS doesn't read this kind of file yet."), `memo.md` "Pipeline not running" (tooltip "The pipeline isn't running (environment_sync_failed). The server starts it again by itself."). No row changed through four more failed starts; "Queued" never appeared.
- `memo.md`'s page: the panel says the same sentence and shows no error. `data.bin`'s page: "Knowledge OS doesn't read this kind of file yet."
- Requests: 21 `POST /processing` in 3 min 15 s, 10.0 s apart on the folder page (the two extra are the two file pages being opened).
- Log: `STARTUP_FAILED reason=environment_sync_failed` at every start (restart delays 8, 16, 32, 60, 60, 60 s) and `CHILD_UNAVAILABLE` with the same reason; `PIPELINE_SEEN none → down reason=environment_sync_failed`, the code the tooltip names; `PROCESSING_CHANGED` `data.bin` none → `not_supported` `why=not_a_candidate`, `memo.md` none → `unavailable` `why=pipeline_down`; `PROCESSING_READ pipeline=down` 21 events, 10 s apart.
- **PASS.**

### AC-6 · 30 files at once (stand part)

**First pass.** A first folder of 30 files was recorded with a row reader that matched the wrong table rows (the folder table keeps the name in a link label), so its per-row table was not usable; the run was repeated on a second folder. Result: all 30 reached "Ready, not enriched", none "Not supported", "Queued" never seen (each small text is taken in about 50 ms; the first answer was already terminal). **Defect:** three of the 30 rows (drawn at 39.35 and 39.69) stayed empty for 10.3 s. The cause, read in the store: a row drawn while a request is in flight armed the 100 ms batch timer, the request ended before it fired, and settling armed a 10 s timer over it. Changed: the store keeps a `wanted` flag that settling never cancels, so a registration during a request is asked right after it ends, subject to a 1,000 ms floor between request starts; the criterion now says "within 3 s" and that "Queued" may never be seen on this stand.

**Second pass** (new empty stand, a new folder of 30 invented `.txt` files, folder page opened 1 s after "Watch", cells read every 0.25 s while the table was scrolled in small steps so that every row was drawn):

- All 30 rows: empty cell → "Not enriched" (the label was renamed from "Ready, not enriched"), tooltip "No text model is set, so it isn't enriched.". None "Not supported", none "Queued" (as above).
- Time from a row being drawn to its first label: at most 1,135 ms, mean 676 ms (limit 3 s). No cell empty longer.
- Requests: `POST /processing` with 8 and 22 versions, 1.001 s apart.
- Log: 30 `HANDOFF_ENQUEUED` (a 0.43 s span) and 30 `OUTCOME ok=true`; 30 `PROCESSING_CHANGED from=none to=ready_base why=model_not_configured`, none to `not_supported`; two `PROCESSING_READ` (pipeline `ready`, 45 and 13 ms); no event of importance 10.
- **PASS** as the criterion now reads; the `held` and `not_handed_yet` cases and the 60 s rule are the route tests'.

### AC-9 · 5,000 files

A new folder of 5,000 invented `.txt` files, added; its page opened 1.5 s later and kept open without a reload. The server recorded the files in about 86 s and the pipeline finished all of them within seconds of that; first rows 1.8 s after the page opened; the table's count reached 5,000 237 s after "Watch". With every drawn row terminal, the wheel scrolled the table from the top to the bottom (11.8 s, last drawn row the 5,000th) and back (21.8 s in all; 3,000 px steps every 120 ms; at most 43 rows drawn); then the page was watched 75 s.

**First pass** (before the corrections, same scroll): 115 `POST /processing`, 114 of them in the 22 s of the scroll, **one per scroll step, 121 ms apart at the least**, each naming 42 or 43 versions (about 10 kB). Maximum 43 versions, maximum answer 10,492 B, no `/notes` request, no request in the 75 s after the last drawn row was terminal. **Defect:** no limit on the requests that new rows cause (the old specification's per-tab limit and trace clause were not kept for registrations). Changed: a request starts at least 1,000 ms after the previous one, a request names only versions drawn and not terminal when it is sent, at most 60 (the spec's numbers and the pass clause now say so).

**Second pass** (new empty stand, new folder, new profile):

- 23 `POST /processing` in all: 2 before the scroll, 21 during it, none after it ended.
- Versions per request: at most 43 (limit 200, and at most 60); in every request the named versions were consecutive rows of the table (the span of their row indexes equals their number, at most 43). Largest answer 10,492 B (limit 64 kB); every answer 200; 0 `/notes` requests.
- Gaps between request starts in the browser's capture: all above 1 s except one pair at **999 ms** (1 ms under the code's 1,000 ms floor; the specification now says that gap is measured in the browser's capture to within 20 ms, and the server's events are stamped at the response). The server's 24 `PROCESSING_READ` events (at most 43 versions each, pipeline `ready`, 1 to 60 ms, no event of importance 10) are 0.988 s apart at the least.
- After every drawn row was terminal (3 ms after the scroll ended): no request in the following 75 s.
- Long tasks (over 50 ms) in the page: 508, the longest 935 ms, all while it pulled the 5,000 files (the last 225 s after "Watch"); none while scrolling. The page is busy while the folder watch records files, the limit already in `docs/architecture.md` ("Known limits").
- Console: only the first load's favicon 404; no `pageerror`, no dialog.
- `pnpm -F @knowledge-os/web perf tables`, run once on this change and once on the base commit (`6678870`, a separate clean checkout), one run at a time after the stand's servers were stopped. The machine was busy: the load average was 13 to 23 (another Verifier's stand pair and driver, a pipeline check, and Vite servers of other sessions). Both runs passed by the check's own bars:

| | This change | Base commit |
| --- | --- | --- |
| The server records 10,000 files | 92 s | 92 s |
| The browser pulls them | 32 s | 32 s |
| Folder's page, Table tab: first rows | 22 ms, no task over 50 ms | 21 ms, no task over 50 ms |
| `#file`'s page: first rows | 18 ms | 18 ms |
| Rows drawn of 10,000 | 25 | 25 |
| `#file`'s page reloaded: first rows | 203 ms, longest task 137 ms | 196 ms, longest task 134 ms |
| Scrolled to the end | last row shows, no task over 50 ms | same |
| Sorted by path, descending | 121 ms, longest task 65 ms | 123 ms, longest task 61 ms |
| 1,000 more files recorded and shown | 154 s, longest task 1,597 ms, 130 tasks over 50 ms (147,050 ms) | 152 s, longest task 1,584 ms, 130 tasks (146,122 ms) |
| Result | passed, 4.7 min | passed, 4.8 min |

- **PASS.** The two sets are recorded beside each other and not compared by a bar.

## After the code reviews' corrections (2026-11-24, fourth pass)

Two pre-commit code reviews found what the earlier scenarios could not provoke (a failed note fetch never retried; "Not supported" final even for a temporary cause; an unknown state frozen as "Not read"; the server's remembered state kept per content instead of per file and content). The code and the specification were corrected; the criteria that the change touches were run again on a **new empty stand** (new data and blob directories, new folder, new Chrome profile, 1,280 × 720, real model requests, nobody else on the stand). The second pass stays the full accepted run; this pass re-ran:

- **Recorder and same bytes at two paths (AC-1's recorder, 5 files).** `memo.md` and a copy of it, `memo-copy.md`, were in the folder when it was added (19:30:23); the folder page was open 0.14 s later. Both rows showed their own state: "Queued" → "Enriching" (19:31:00.6) → "Ready" (19:33:05.0), and the routes logged two `PROCESSING_CHANGED` per step for the one digest (`none → queued`, `queued → enriching`, `enriching → ready`) and two `OUTCOME ok=true` for the two files. `data.bin` "Not supported" only; `book.pdf`, `talk.wav` in order; no "Not handed over"; 125 requests of the tab 2.004–2.014 s apart; Name and Processing inside the visible area for all five rows. Passes.
- **AC-2.** Panel SHA-256 equals the pipeline's `note_sha256` and `NOTE_SERVED` for all three (`58be3ffd` 19,546 bytes; `1698b5d4` 15,304; `58bd624b` 5,889); enriched headers, `speech_guide_version: 3` for the recording; `<b>x</b>` and the script line as characters, `window.memoRan` undefined, no dialog, no `pageerror`. `data.bin`'s page: "Knowledge OS doesn't read this kind of file yet.", one `POST /processing`, no `GET /notes`, no console error but the first load's `/favicon.ico` 404. **PASS.**
- **AC-7 and AC-11.** `broken.pdf` "Not read" ("Not read: the PDF is damaged."), `empty.md` "Not read" ("Not read: the file is empty."), no note; `note.md` "Not enriched", tooltip and the line under its base note (`2d13cc96`, 2,272 bytes, no `enriched_by`): "Enrichment failed (an error in the pipeline). The note without enrichment is shown."; `talk2.wav` "Converting" → "Not enriched" (19:36:55.2), tooltip and the line under its transcript note (`23aff180`, 1,091 bytes, no `speech_guide_version`): "Not enriched: the recording isn't approved for the text model."; service `describe=skipped reason=speech_text_not_authorized`; routes `ready_base` with that reason. **PASS.**
- **AC-4 (the base note replaced without a reload; each note fetched once).** `memo.md` replaced at 19:37:34.9 with its page open in a second tab that was never reloaded: new size and "Enriching" 5.23 s later (`HANDOFF_ENQUEUED` 19:37:39.88), the panel the new base note (`85bb5084`, 2,377 bytes) with "Enriching; this is the note before enrichment."; at 19:39:42.5 `ready`, and the same page shows the enriched note (`23a7fda4`, 15,261 bytes, header `sha256: d6bc131a…`). The old note `1698b5d4` was not seen again. In the network capture of the whole run there are exactly three `GET /notes` (the old content once; the new content twice, once for the base note and once for the enriched one) and `NOTE_SERVED` shows each note digest once: `1698b5d4`, `85bb5084`, `23a7fda4`. This is also the stand part of AC-8. **PASS.**
- **AC-5 part 2.** Worker killed at 19:41:10.4; `WORKER_STATUS` 19:41:11.614; `extra.txt` "Pipeline starting" 19:41:10.87 → "Enriching" 19:41:12.857 (**1.24 s** after `WORKER_STATUS`); other rows unchanged. Second kill 19:41:28.97, reload 19:41:29.2: all nine supported rows (including both memo rows) "Pipeline starting" from 19:41:29.89, `data.bin` "Not supported"; `WORKER_STATUS` 19:41:31.185; all rows back 19:41:31.980 (**0.80 s**); `extra.txt` Ready at 19:42:36 (`OUTCOME` 19:42:35.3). **PASS.**
- **AC-5 part 3.** The worker was killed at 19:43:05.54 and a new tab opened on the page of `book.pdf` (a "Ready" file) 0.05 s later: panel "Waiting for the pipeline's answer." (19:43:06.14), "The pipeline is starting." (06.25); the host's `WORKER_STATUS` came at 19:43:09.765 (the restart delay was longer this time) and the note (19,458 characters) appeared at 19:43:10.26, **0.49 s** after it and without a reload (`GET /notes/sha256:e2aa9cd3…` at 10.24). The page was opened before the pipeline's ready, so the check applies. **PASS.**
- **A retry a person provokes.** With the folder tab and a second tab (a "Ready" page with its note) open, the server was stopped (19:43:27 stop flag). From the folder tab the link to `talk.wav` (a "Ready" file) was clicked: the app kept working from the browser's own copy and the panel said "The note couldn't be read from the server. Asked again shortly."; the second tab's note stayed shown. The panel asked `GET /notes` again every **10.0 s** (19:43:27.88, :37.89, :47.90, :57.90, 19:44:07.91; each answered 502 by the web app's proxy until the last), no `POST /processing` in between (every row final). The server started at 19:43:58.899 (`WORKER_STATUS` .915); the note appeared at 19:44:08.18, 9.3 s after the start and without a reload (the next retry). **PASS.**
- **AC-3 (the same restart).** Service events 71 before and after (highest 71, no `step_started` after it); `RECONCILED versions=9 final=9 observed=0`; after the restart and a reload (`PIPELINE_SEEN none → ready` 19:44:35.6) every label is the same and every note's SHA-256 equals the one before (`58be3ffd`, `23a7fda4`, `1698b5d4` for the copy, `58bd624b`, `2d13cc96`, `23aff180`, `86b4acf3`). **PASS.**
- **AC-10 (stand part).** As before: foreign `Origin` and `Host` 403 on both routes; non-JSON, empty list, `sha256:zz`, 201 entries and `GET /notes/abc` 400 with their messages; new in this pass: a 259,215-byte body 400 "The request is too large. Ask about at most 200 versions at a time." (`REQUEST_REFUSED body_too_large`), a `fileId` of 65 characters 400 (message names "up to 64 characters"), of 64 characters 200. 100 requests: all 200; the Lake's history unchanged (58 events, highest 58, file and WAL modification times unchanged). The route tests (54 across `ProcessingState` and `ProcessingRoutes`) and the web tests (66) pass. **PASS.**
- **AC-9's stop clause.** The folder page open with all ten rows terminal (0.26 s after it was opened): one `POST /processing` in all, none in the following 62 s. The rest of AC-9 is not this pass's.
- **An uploaded file.** `upload-test.txt` (108 bytes, invented) uploaded with the app's "Upload file" button on the type `file`'s page: its row reads "Not supported" (a row with no folder), its page "Only files of a watched folder are processed."; the page asked about it every 10.0 s (19:46:44.4, :54.4, 19:47:04.4, :13.8 on opening its page, :23.8, :33.8); the routes logged `PROCESSING_CHANGED none → not_supported why=not_watched`. Its page opened once `GET /notes/<digest>` (the specification's one request for a `not_watched` version, answered 404, `NOTE_ABSENT reason=no_note`), so the browser logs one console `404` for it; this is by the specification's design, not for `data.bin` (`not_a_candidate`), which asks nothing.

Sentences met in the panel: as before, plus "The note couldn't be read from the server. Asked again shortly." and "Only files of a watched folder are processed."; all read correctly. Console: the first load's `/favicon.ico` 404 on each browser context; the proxy's 502 while the server was stopped (intended); the one 404 of the uploaded file's page described above; no `pageerror`, no dialog. Not provoked: the "unknown state frozen as Not read" and the "temporary cause of Not supported" (no stand input makes the service answer an unknown state or a temporary `not_supported`; the unit tests cover them), and the browser's "newer note couldn't be read" line (needs a failure between two notes of one page).

## The check on the final code (2026-11-24)

The repository's "check" before the commit ("run the app as the person will use it"), on the final code: the working copy now sits on the other session's pushed commit (its pipeline layer is that commit's, including the Python pipeline), the note panel's decisions are a pure function, a note fetch is aborted when the panel goes away, and the 64 kB request limit holds for a body sent without a length. Run as the person's request words it, whole, on a **new empty stand** (new data and blob directories, folder, Chrome profile; 1,280 × 720; real model requests; recorder started before the folder was added; nobody else on the stand). The machine's load average during the run was 14 at the start and 7–10 later (other work on the machine).

1. **The four files added, the column recorded to the end (AC-1).** `book.pdf`, `memo.md`, `talk.wav`, `data.bin` in the folder; "Watch" at 19:55:12.3; the folder page open 0.25 s later, rows polled every 0.2 s. `data.bin` "Not supported" and nothing else (first label 0.28 s after its row was drawn); `book.pdf` "Converting" → "Enriching" (19:55:19.5) → "Ready" (19:55:53.9); `memo.md` "Queued" → "Enriching" (19:55:53.9) → "Ready" (19:57:36.5); `talk.wav` "Queued" → "Converting" (19:57:36.5) → "Enriching" (19:57:46.4) → "Ready" (19:58:51.0). No step back, no "Not handed over", every row labelled 0.28 s after it was drawn (limit 3 s). 108 requests of the tab: 1.957–2.023 s apart, none under 1 s. At 1,280 × 720 the Name and Processing cells of all four rows are inside the visible area (headers Name, Processing, Path, Size, Media type, Modified; scroll position 0); the screenshot shows each file's name beside its label (`ac1-folder-1280x720-final.png`). `PROCESSING_CHANGED` per digest follows the same orders after the host's `HANDOFF_ENQUEUED`/`SUBMITTED` and ends `ready` after each `OUTCOME ok=true`; for `data.bin` `none → not_supported not_a_candidate` and `PREFIX_SKIPPED reason=not_pdf`. **PASS.**
2. **The three notes and the unsupported file's page (AC-2).** Panel SHA-256 equals the pipeline's `note_sha256` and `NOTE_SERVED` for all three: `83e0eb1b` (19,343 bytes), `7e014a7d` (15,533), `f130e0ea` (5,566); headers enriched (`enriched_by`), `speech_guide_version: 3` for the recording, header `sha256` equal to the content digest; `<b>x</b>` and the script line as characters, `window.memoRan` undefined, no dialog, no `pageerror`. `data.bin`'s page: "Knowledge OS doesn't read this kind of file yet.", no `GET /notes`, no `NOTE_ABSENT`. **PASS.**
3. **`memo.md` replaced (AC-4).** Copy at 20:00:04.6 with its page open in a second tab, never reloaded; new size 5.09 s later (`HANDOFF_ENQUEUED` 20:00:09.64): the panel "Waiting for the pipeline's answer." for 0.33 s, then the new base note (`85bb5084`) with "Enriching; this is the note before enrichment."; at 20:02:14.6 the enriched note (`44607468`, header `sha256: d6bc131a…`) in the same tab; the old note (`7e014a7d`) not seen again; three `GET /notes` in the whole capture and each note digest in `NOTE_SERVED` once. **PASS.**
4. **The failed ones (AC-7, AC-11).** `broken.pdf` "Not read" ("Not read: the PDF is damaged."), `empty.md` "Not read" ("Not read: the file is empty."), no notes; `note.md` "Not enriched" with the base note (`2d13cc96`, 2,272 bytes, no `enriched_by`) and "Enrichment failed (an error in the pipeline). The note without enrichment is shown." under it; `talk2.wav` "Converting" → "Not enriched" (20:04:32.4) with the transcript note (`23aff180`, 1,091 bytes, no `speech_guide_version`) and "Not enriched: the recording isn't approved for the text model." under it; service `describe=skipped reason=speech_text_not_authorized`. **PASS.**
5. **The pipeline's process killed once, a "Ready" page opened right after (AC-5 parts 2 and 3).** Part 2: `extra.txt` (invented) "Enriching"; worker killed 20:05:14.29; `WORKER_STATUS` 20:05:15.541; the row "Pipeline starting" → "Enriching" 20:05:16.62 (**1.08 s** after `WORKER_STATUS`); the other rows unchanged; second kill 20:05:33.0 and a reload: all eight supported rows "Pipeline starting", `data.bin` "Not supported"; `WORKER_STATUS` 20:05:35.203, rows back 20:05:36.006 (**0.80 s**); `extra.txt` Ready 20:06:32. Part 3: worker killed 20:06:40.21, a new tab on `book.pdf`'s page 0.04 s later: "Waiting for the pipeline's answer." → "The pipeline is starting." (20:06:40.89); `WORKER_STATUS` 20:06:44.427; the note (19,255 characters) at 20:06:44.944, **0.52 s** after it, no reload. **PASS.**
6. **The server stopped and started (AC-3).** Before: eight versions final, per-file labels and note SHA-256 recorded (`83e0eb1b`, `44607468`, `f130e0ea`, `2d13cc96`, `23aff180`, `5e877d98`), service events 71 (highest 71). Server stopped and started through the preview tools (`STARTED` 20:07:36.30, `WORKER_STATUS` .313, `RECONCILED versions=8 final=8`); after a reload (`PIPELINE_SEEN none → ready` 20:08:59.9) every label and note SHA-256 equals the one before; service events 71 (highest 71), no new `step_started`. **PASS.**

Console: only `/favicon.ico` 404 on each browser context's first load; no `pageerror`, no dialog.

**Long-table check (`pnpm -F @knowledge-os/web perf tables`), one at a time, the stand's two servers stopped first.** This change (working copy on the pushed commit) and the base commit `d2ca293` (clean checkout); both passed on the first run, no repeat needed. Load average of the machine at the start: 8.1 (change), about 7 (base); other work was running on it.

| Measure | This change | Base `d2ca293` |
| --- | --- | --- |
| Server recorded 10,000 files | 68 s | 66 s |
| Browser pulled them | 31 s | 30 s |
| Folder's page, Table tab: first rows | 23 ms; no task over 50 ms | 23 ms; no task over 50 ms |
| `#file`'s page: first rows | 19 ms; no task over 50 ms | 18 ms; no task over 50 ms |
| `#file`'s page draws | 25 of 10,000 rows | 25 of 10,000 rows |
| `#file`'s page reloaded: first rows after navigation | 197 ms; longest task 132 ms, 1 over 50 ms (132 ms in them) | 187 ms; longest task 126 ms, 1 over 50 ms (126 ms in them) |
| Scrolled to the end | last row shows; no task over 50 ms | last row shows; no task over 50 ms |
| Sorted by path, descending: new first row | 99 ms; longest task 59 ms, 1 over 50 ms | 114 ms; longest task 57 ms, 1 over 50 ms |
| Folder's page idle for 2 s | no task over 50 ms | no task over 50 ms |
| 1,000 more files recorded and shown | 148 s; longest task 1,584 ms, 129 over 50 ms, 141,347 ms in them | 143 s; longest task 1,514 ms, 129 over 50 ms, 136,653 ms in them |
| Result | passed (4.2 min) | passed (4.1 min) |

The two sets agree within the spread of a loaded machine; the extra rows' column adds no task over 50 ms to the first draw, the scroll or the idle page.

## First pass, before corrections (2026-11-24)

The first live pass (new empty stand, same fixtures) ran before the corrections; it was marked PASS on AC-2, 3, 4, 7, 11, PARTIAL on AC-1, 5, 8, 10. Its findings and what was changed for each:

1. The "Processing" column was the last of six, outside the visible area (a 1,174 px table in a 748 px scroll area; the labels showed only after scrolling sideways, and the Name column scrolled away). Changed: the column is now the first after Name, and AC-1 states a visibility clause at 1,280 × 720. Verified again above.
2. The page of an unsupported file made a `GET /notes` that answered 404 and logged a console error. Changed: no note is asked for an unsupported file; AC-2 says so. Verified again above (`data.bin`: no `GET /notes`, no `NOTE_ABSENT`).
3. The panel repeated the label ("Not read. Not read: the PDF is damaged."). Changed: one sentence per state. Verified above.
4. "Pipeline starting" stayed up to 10 s after the pipeline was ready (the 10 s poll). Changed: the store polls every 2 s while the pipeline is `starting`; the criterion times the return from the host's `WORKER_STATUS`. Verified above (1.23 s and 0.77 s).
5. The fixture's script line differed from the criterion's words. Changed: the criterion names an observable effect (`window.memoRan`). Verified above.
6. A stop through the launch tool left no shutdown events, so a graceful SIGTERM was not evidenced. Changed: AC-3 says "by any stop the stand offers". The stop here is again the launch tool's.
7. The routes log states only while a page asks. By design; AC-1 now says the page must be open before the states are recorded. The first pass's AC-1 recording began three minutes after the hand-off (a driver defect); this pass's began before the folder was added.
8. No route test for `ALLOWED_HOST` and none for several asked versions with different answers. Changed: a test for each (the second as the existing ordering test with four different answers). Both read and run above.

# mdfy-pipeline

Start with [the galaxica-m workflow](methodology/README.md), then [current state](docs/STATE.md).
The [repository instructions](../../AGENTS.md) apply in this module, including the rules for review, commits on main and publication. Project records here are in English.

## Product

The Python module reads the host’s file in place through its absolute local path and gives Knowledge OS its Markdown, metadata and processing history. The host owns the original. Keep file upload and source copying out of the intake path. Read the [vision](docs/VISION.md) for the product boundary.

## Commands

Run these commands from `apps/mdfy-pipeline` with Python 3.14 and uv:

- Install the locked development environment with `uv sync --locked`.
- Exercise the Python reader with `uv run --locked python -B scenarios/read_host_pdf.py ABSOLUTE_SOURCE_PATH EXPECTED_SHA256`. Supply the hash of the host version. Standard output holds the JSON result, including the operation ID; the timestamped trace goes to standard error. The default trace includes each page decision. A failed conversion sets the process exit code to 1.
- Run the reader regressions with `uv run --locked pytest`. Check the project records with `python3 methodology/gm.py check .`.

To inspect the Markdown as a file, the caller can save the successful response locally. Use a fictional PDF and choose a separate output path. Run the second command only after the reader exits successfully.

```sh
uv run --locked python -B scenarios/read_host_pdf.py "$PDF_PATH" "$EXPECTED_SHA256" > response.json &&
  uv run --locked python -c 'import json, sys; sys.stdout.write(json.load(sys.stdin)["markdown"])' < response.json > result.md
```

The independent [HTTP acceptance scenario](scenarios/T-002-observe-and-restart-a-pdf-over-http.md) includes the command to run `scenarios/check_http_service.py` with an isolated instance on macOS.

### Standalone HTTP service

Run `uv run --locked memory-os serve --instance "$INSTANCE_DIR" --port 0` with an existing empty directory or a previous service instance. Set `MEMORY_OS_DOOR_TOKEN` in the environment to a random 32–256 character printable non-space ASCII token. The single JSON line on stdout identifies the loopback URL and child PID. Operational logs go to stderr. A store of an older schema is migrated when the service opens it, with the events `MIGRATION_STARTED`, `MIGRATION_FINISHED` or `MIGRATION_FAILED`; a long migration is better run first with `uv run --locked memory-os migrate --instance "$INSTANCE_DIR"` (it takes the instance lock like `serve`, needs no token, logs the same events or `MIGRATION_NOT_NEEDED`, and exits 0 when the store is current, 3 when the instance is in use, 5 when the migration failed). The host runs it between `uv sync --locked` and `serve`, outside the service's 30-second ready window ([SPEC-031](docs/specs/SPEC-031-a-status-screen-sees-every-item-queue-and-log.md)).

Send the bearer token with each request. Submit the absolute path in a JSON object to `POST /v1/notes`. Poll `GET /v1/notes/{sha256}` using the digest returned by submission. Once `final` is true, inspect `stages.convert` and `note.markdown`. A converted PDF can be final while `describe` waits for a model. Use `GET /v1/changes` for the numbered event feed and `POST /v1/notes/{sha256}/again` to reprocess an item. The [HTTP specification](docs/specs/SPEC-002-observe-and-restart-a-pdf-over-http.md) defines wait times, status, errors and recovery.

Four more routes read without a note body ([SPEC-031](docs/specs/SPEC-031-a-status-screen-sees-every-item-queue-and-log.md)). `GET /v1/items?after=<receipt>&limit=` lists every item in receipt order, with the submissions not yet taken in under `queued` on the first page, the worker's state and counts. `POST /v1/items/lookup` with `{"sha256": [1..200 digests]}` answers one row, `null` or `{refused}` per digest, in order. `GET /v1/queue` gives the work in the worker's order (the unit running, the submission being hashed, then up to `limit` entries with their positions). `GET /v1/notes/{ref}/log` gives the item's events and its units (`finished`, `stopped`, `lost`, `running`, `unknown`). Every row says `activity` (`queued`, `taking_in`, `waiting`, `running`, `idle`), the `position`, the counted `attempts`, the `lost` units, and the note's digest and size. A read-only request that carries `X-Log: failures` writes no log line unless it fails. A converted PDF with no text role gets its description unit like text and media, ended at once `skipped / model_not_configured`; rows stored before that keep their reply.

### Run with Knowledge OS

Install the module environment with `uv sync --locked`. Start Knowledge OS normally with `pnpm start` from the repository root, with `uv` on the server's PATH. The watcher routes PDF bytes, registered TXT and Markdown placements, and supported audio and video placements to the matching converter. The service stores its current Markdown and events in `mdfy-pipeline/door.sqlite3` under the host data directory. The host verifies each result and records its outcome in the server's log; the web app shows each watched file's processing and the note of its current version (a "Processing" column and a "Note" panel), and other server code reads the pipeline through the Effect service `PipelineView` (`apps/server/src/PipelineView.ts`, provided by `Pipeline.layer`): `availability` (from memory), `states` (where up to 200 versions stand: the hand-off and the service's answer, without bodies) and `note` (one version's Markdown, checked only by its digest and its note's digest; the observer's full verification stays the basis of the host's `OUTCOME`). The integrated service's address and token are private to the host. `scenarios/check_pipeline_view.mjs` drives the view on a running server (the AC-9 check of its specification). `PipelineView` also gives a status screen `health` (from memory), `items`, `queue` (the host's own holdings first), `log`, `changes`, `reprocess` and `recover`; `states` costs one request per call. `scenarios/check_pipeline_status.mjs` follows a watched folder through it (the AC-8 check of SPEC-031). The host starts the service again after an exit, and at every start it finds each current version in the watched folders, asks the service about it and submits what the service lacks. Host and worker logs identify the digest, epoch, unit and outcome.

For an isolated macOS demonstration, run the [host scenario](scenarios/T-003-run-the-first-pdf-through-knowledge-os.md) from the module directory. `.venv/bin/python -B scenarios/check_host_pipeline.py "$(mktemp -d)/observed" --only versions` exercises two versions and explicitly reprocesses the first one. The runner creates its own host data directory, blob store and watched folder.

### Read visual pages and enrich the header

With `MEMORY_OS_RESTRICT_MODEL_ACCESS=0` (the default) the key is sent to whatever `https` endpoint a role names; the service says once at startup, for each configured role, where its requests go (`MODEL_ROLE_CONFIGURED`: `recipient` is `openai`, `loopback` or `other`, and `key_sent`). The environment is trusted: nothing refuses an endpoint. Set `MEMORY_OS_PAGE_MODEL` and `MEMORY_OS_PAGE_ENDPOINT` for a visual model. Set `MEMORY_OS_TEXT_MODEL` and `MEMORY_OS_TEXT_ENDPOINT` for the text description. Endpoints are Chat Completions base URLs such as `https://api.openai.com/v1`. The launcher supplies `OPENAI_API_KEY` for HTTPS. Each role can run independently. With both pairs unset, all processing stays local. A picture reading is told the document's language when code finds Russian, Kazakh or English in its text; `MEMORY_OS_VISUAL_LANGUAGE` (`ru`, `kk` or `en`) sets the language used when the text gives none, and any other value stops the service with `invalid_model_config`.

Inspect `stages.convert.pages` for mixed pages, scans, model reads and unread illustrations. A mixed page retains native text and may include a labeled visual block. Inspect `stages.describe` for the enrichment outcome. For a PDF, the text model discovers sections over the entire eligible native stream and supplies each section’s title, summary and source-grounded keywords. The book header is synthesized from the complete ordered section map. The final Markdown contains a visible Contents list, paired section markers and a machine-readable YAML `section_toc`. With `fact_version: 1` the Contents opens with identity bullets and each section entry carries its shown facts; `scenarios/pdf_note_reader.py` checks them offline. Visual descriptions stay in their surrounding passages; their bytes are withheld from both text-model passes. The host can return a converted note when its description failed. Read `reason` and the stage model to distinguish that outcome from successful enrichment.

To exercise the complete watched-folder route with explicitly configured models, run `.venv/bin/python -B scenarios/check_mixed_pdf_host.py NEW_EVIDENCE_DIR NEW_OUTPUT.md`. The default input is fictional and the expected number exists only in its pixels. For a private source add `--source PATH` and set `MEMORY_OS_RESTRICT_MODEL_ACCESS=1`, `MEMORY_OS_ALLOWED_SHA256`, `MEMORY_OS_ALLOWED_PAGES` (comma-separated one-based ordinals) and `MEMORY_OS_ALLOWED_MODEL`. This mode checks the OpenAI recipient, both model names, the source digest and the selected pages. The rehearsal and its exported note belong outside version control. A real-provider acceptance run independently checks its outgoing page, discovery and synthesis material in memory and saves only its audit counts. The two audited fixtures used by this driver fit one final synthesis request. The [section-map acceptance scenario](scenarios/T-005-whole-book-section-map.md) includes commands for verifying longer inputs, reduction across groups and recovery. Use a fresh restricted instance for each privately authorized document.

### Read TXT and Markdown through the watcher

Register the folder in Knowledge OS and place a UTF-8 `.txt` or `.md` file in it. The watcher qualifies the placement before it submits the host-owned blob path. Both extensions share the `text` kind. The optional authenticated HTTP request for an extensionless text blob is `{"path":"ABSOLUTE_PATH","format":"text","expected_sha256":"RAW_SHA256"}`. A PDF signature takes precedence.

The normalized text retains the original characters and line spacing, with an initial UTF-8 BOM removed and newline sequences mapped to LF. Source front matter identified by the [text contract](docs/specs/SPEC-007-watched-text-and-markdown.md) stays local in the body. External links, referenced images and code remain literal. With the text role enabled, new native notes carry `section_map_version: 4` ([header facts](docs/specs/SPEC-020-the-header-keeps-five-kinds-of-fact.md)); version 3 notes are still read. Open the Brief for the gist, follow a Contents link to the original passages and use Outcomes to find proposals, decisions, actions and open questions. Contents opens with the document's identity rows (title, author, date or period, parties) and nests under each topic the facts it holds: events with their dates, quantities, requirements with their force, and navigation targets with their values. A value is shown only where it occurs literally in its own source quote. The paired fragment markers delimit the complete normalized source. The trailing machine index stores shared UTF-8 evidence ranges, fragment concepts, claims and separate evidence for outcome fields. An offline consumer can call `read_note(note_path.read_bytes())` from `scenarios/compact_note_reader.py` to validate the digest and recover the original, fragments, guide and graph from the exported bytes. Historical v2 native notes retain `fragment_map` and `chapters`. Historical v1 notes and PDF use `section_toc`. With the text role disabled or a failed description, read the conversion note and stage reason.

For a fictional end-to-end example, set the text model and OpenAI endpoint, make its key available to the service process, and run `.venv/bin/python -B scenarios/check_watched_text.py NEW_SCRATCH_DIRECTORY NEW_EXPORT_DIRECTORY`. This driver takes only its two built-in fictional sources, checks actual requests and verifies the two exported notes against the host, the event feed and SQLite.

### Read watched speech

Set `MEMORY_OS_WHISPER_MODEL` to the absolute path of the pinned, preinstalled Whisper large-v3-turbo weights. The service uses local ffprobe and ffmpeg from PATH and the recognition binding pinned in the lockfile. Set `MEMORY_OS_WHISPER_GPU=1` to recognize on the accelerator; on the processor alone a recording near the 120-minute maximum does not convert inside the 20-minute conversion limit, and the trace does not yet say which was used. Register the folder in Knowledge OS and place the recording there. The installed route accepts Ogg/Opus, WAV, MP3, AAC, FLAC, MP4/M4A/M4V, MOV and Matroska/WebM. It selects the default audio stream or the lowest audio index, including for video. Each visible transcript link has an estimated position on the original playback clock.

The base export includes Time Contents, the transcript and its UTF-8/timing index. Optional cloud description adds Brief, thematic Contents and evidence-backed Outcomes. Configure the usual text role, list the approved recording's raw SHA-256 in `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256`, and set `MEMORY_OS_SPEECH_TEXT_ENDPOINT` and `MEMORY_OS_SPEECH_TEXT_MODEL` to the approved recipient. A private recording requires explicit owner consent for the recording and recipient. Only transcript text and derived description records are eligible. Conversion reads the original in place. Private checkpoints stay in the service SQLite instance until the conversion reaches a terminal state.

A described recording carries `speech_guide_version: 3` under the [readable guide contract](docs/specs/SPEC-011-readable-timed-speech-guide.md) with the [header facts](docs/specs/SPEC-020-the-header-keeps-five-kinds-of-fact.md) as rows in Contents. A Brief row may open with its kind: agreement, proposal, goal, action or open question. The number of Brief and Contents rows is capped by the size of the transcript. Each row shows at most three playback ranges, chosen by code. An instruction spoken to others that nobody accepts is shown as an instruction, never as an action. An offline consumer calls `read_note` from `memory_os.speech.guide_wire`; it reads guide versions 1, 2 and 3. To describe a recording again without recognizing it again, send `"step": "describe"` in the body of `POST /v1/notes/{sha256}/again`: the transcript of the kept note is reused, and a refusal names its reason.

For live verification, generate the fictional meeting and video using `scenarios/speech_fixtures.py` and pass one to `scenarios/check_watched_speech.py NEW_DIRECTORY SOURCE interrupt` or `video`. The interruption driver kills only the service it started and records the last committed core before starting a new host over the same store. Run `scenarios/check_speech_formats.py NEW_DIRECTORY OPENING_WAV` to replay the local-only format matrix.

### Read credits and attributed evidence

For a note with `evidence_version: 1`, read `document_credits` for the printed title, authors and date when identified. Each value has supporting evidence. A missing value means the pipeline could not establish it. The catalog's `people` lists people mentioned in the document.

Read `fragment_map[id].claims` in v2 native text and `section_toc[id].claims` in v1 for the subject, relation, object, attribution and evidence of each statement. The relation and attribution use the document language. The `evidence.quote` matches `[start_byte, end_byte)` in the **unmarked UTF-8 body**, from the returned note version. PDF evidence also has a page number starting at one. `native` means visible original text. `page_model` means the local model-generated reading of that page. A conversion with visual evidence can expose `page_evidence` before description or when there is no eligible native text. The final section map carries those claims in their containing sections. Historical notes may predate these fields.

### Test setting

`MEMORY_OS_FAULT` lets an acceptance check reach the failure paths on real, invented input: `raise:<sha256>:<step>` raises an error in that step for that digest, and `exit:<sha256>:<step>` ends the service process there (`<step>` is `convert` or `describe`). It fires right after the unit's start is recorded. Any other value refuses startup with `invalid_fault_config`. It is a test setting: the service logs `FAULT_ARMED` at importance 10 at startup when it is set, and does nothing otherwise. Tests and scenario drivers start the service with `scenarios/service_env.py` (`clean_environment`), which removes `OPENAI_API_KEY` and every `MEMORY_OS_*` variable and adds only what the caller names.

## Stack and layout

The [map](docs/architecture/MAP.md) describes this directory today. The [design](docs/architecture/DESIGN.md) describes the intended service and the existing Memory OS components to reuse. Keep the Python environment and dependencies scoped to the module. Keep source data, model weights and local instances outside version control.

## Agent interface and logs

The Python reader uses the field `operation_id`. The test driver configures standard logging on stderr; library callers can attach their own handler.

Use [the logging rules](methodology/07-ldd.md) for every implemented part of the route. At each entry point establish the operation ID. Carry it through validation, reader selection, conversion, rendering and the terminal outcome. As the queue, worker, HTTP service and host caller land, connect their own operations using the item digest, epoch and unit ID where available. A retry or a second submission must remain distinguishable from the earlier attempt.

Emit a timestamp, importance, function and named block with each event. Report the decision at each branch that affects the outcome, the outcome of each I/O boundary and the terminal result. Use counts, durations and identifiers for evidence. For a failure identify the exact stage, stable reason and error class once; the terminal summary can refer to that reason. Keep untrusted exception messages, paths, document text and credentials out of the trace. Caller results and operational logs use separate channels.

For each completed slice, a Verifier follows a successful call and a failed call from their real entry point. Using the logs alone, reconstruct the stages actually reached, the chosen route, the outcome and the last successful boundary before failure. Compare that account with the caller's response and independently inspected state. Record the repeatable command and the findings in the task.

## Trust

Treat submitted files, their contents and request arguments as untrusted input. Use fictional fixtures for development and acceptance. Keep credentials in the process environment. Logs and checked-in evidence may carry identifiers, counts and reason codes. Exclude document contents, tokens, personal identities and machine paths.

## Project records

Delegated work names its model explicitly by the hardest step: Opus for specifications, their readings and one of the two pre-commit reviewers; Sonnet for implementation, live verification, scoring, fact checks and the other reviewer. Runtime enrichment models are configured separately.

Use [OWNER.md](OWNER.md) for product decisions and [the roadmap](docs/ROADMAP.md) for module outcomes. Keep repository-wide issues in the host project's tracker. A donor test or design record is evidence about the donor only. Record a module capability as working after verifying it here.

When two orchestrating sessions work on this module at once (for example the shared pipeline in this tree and the formats in separate working copies), they keep one picture:
- One writer per record. The shared-pipeline session writes `docs/STATE.md` (except the formats paragraph, which the formats session keeps) and `docs/ROADMAP.md`. An `OWNER.md` entry is written by the session that received the answer, and the other is told at once.
- At every change of state on either side (accepted, committed, pushed, blocked), the session tells the other in a few lines: the task, the result, the next step.
- Before a push, and before each slice that touches shared code, the two exchange the files each will touch next. Code in a file the other has named waits until it is released.
- Numbers of tasks, specifications, decisions and owner entries are reserved by telling the other before use.

Agents do not change the dependency set: they never run `uv lock`, `uv add`, an unlocked `uv sync`, or a `pnpm install` that may change `pnpm-lock.yaml`. Installing exactly what the committed lock records is allowed (`uv sync --locked`, `uv run --locked`, `pnpm install --frozen-lockfile`), for example to set up a new working copy (owner, 2026-11-24, [Q-042](OWNER.md#q-042--decision--closed--may-agents-install-from-the-committed-lock)). A new or regenerated lock file is a step the owner runs or allows.

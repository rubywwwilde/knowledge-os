---
id: SPEC-021
title: The hand-off from the folder watch to the pipeline loses no version, never blocks the folder, and survives a failing worker
roadmap: R-03
status: ready
created: 2026-11-24
updated: 2026-12-15
---

> Amendment of 2026-12-15 (part B, a defect fixed in the host): an observation that follows a baseline (an `again`, a
> full reprocess, a restart retry) starts its limit at the first `step_started` of the first epoch after the baseline,
> never at the baseline epoch's, so a repeat that waits in the service's queue runs no limit; an epoch opened
> describe-only reuses its convert unit without work, and its limit starts at the `describe` step's start. While the
> item reads not final at the baseline, nothing limits the observation but the service's own budgets. When it reads
> final at the baseline, no new epoch will open: if the service had acknowledged the restart, it dropped it (it drops
> only a queued describe-only restart, when no stored base remains), and the observation ends `base_unavailable` with
> the trace `RESTART_DROPPED`; if the service never acknowledged it (a recovery after a refused or lost request, or
> after the service restarted), the host sends the restart again for a document (`RETRY_RESTART`) and ends
> `restart_unresolved` for a recording. A recovery that finds the item at the baseline and not final observes it instead
> of giving up.

> The start sequence is now sync, then migrate, then serve: `uv run --locked --no-sync memory-os migrate --instance …` runs between `uv sync --locked` and `serve`, under its own 10-minute limit and outside the 30-second ready window: see [SPEC-031](SPEC-031-a-status-screen-sees-every-item-queue-and-log.md).

Task: [T-032](../../tasks/done/T-032-the-hand-off-loses-no-file-and-never-blocks-the-folder.md). Decision: [DEC-024](../decisions/DEC-024-reconcile-the-lake-with-the-service-instead-of-a-host-outbox.md). Source: two pre-push reviews of the module's commits, kept outside the repository; the owner chose to fix before the push everything that breaks. Paths below are relative to the repository root; `MOD` is `apps/mdfy-pipeline`.

## What the code does now (checked 2026-11-24)

Read in the code for this specification; the reviews' line numbers were confirmed unless said otherwise.

- **Hand-off inside the pass.** `apps/server/src/FolderWatch.ts:218-241` commits each Lake change and, for a change that started a version, awaits the hand-off before the next change. The host's admission reads a PDF prefix (`PipelineQueue.ts:206-224`) and, when 16 offers wait, suspends the pass until a slot frees or the offer's deadline passes (`:228-244`). The pass's remaining Lake changes wait for conversions.
- **Offers are lost.** `Pipeline.ts:51` discards the offer's result. Submission waits until fewer than four observations are open (`PipelineQueue.ts:131`); the deadline starts at admission (`:190-193`); an offer still waiting when it passes is removed unsubmitted (`:251-258`). An interrupted pass rejects its offer `watch_interrupted` (`:216`, `:230`). A child that exits or fails to start closes the queue for the server's lifetime (`Pipeline.ts:33`, `PipelineProcess.ts:302-308`, `PipelineQueue.ts:318-329`). Nothing re-offers a version later. Correction to one review: nothing retries a `stopping` result; `PipelineClient.ts:45` only labels it retryable, and the label is logged.
- **The service's queue before take-in is in memory.** `door.py:109`; only the receipt (`door_store.py:132-154`) is durable. Take-in runs before any conversion unit (`door.py:474-480`); a media take-in hashes the whole recording, up to 120 s (`door.py:551-559`).
- **One exception stops the worker for good.** `door.py:500-503` catches it, logs `WORK_ABORTED` and sets `Door.stopping`; `cli.py:102` loops on the signal flag only, so the process stays up and answers 503 `stopping`. The step catch lists are narrow (`door_steps.py:102`, none after `convert_source` at `:114-140`, `:326-333`). `due()` takes the lowest receipt first (`door_store.py:118-121`), so a deterministic failure repeats at every start.
- **A full reprocess clears the note** when it is taken (`door_store.py:160-169`), before the new conversion runs.
- **The host drops a whole trace event** for one unknown key or malformed value (`PipelineProcess.ts:86`, `:111`), silently. `reader.py:161-163` emits `raw_bytes` and `frontmatter_unclosed` (an integer 0 or 1), neither known to the host, so `TEXT_NORMALIZED` never reaches the host log.
- **Reasons outside the host's closed set become `invalid_response`** (`PipelineResult.ts:110-131`, `:133-138`): `invalid_model_config` and `invalid_language` (`model_roles.py:216`, `:230`) among them.
- **U+2028 and U+2029 count as control characters in quotes** (`section_evidence.py:44-46`), in the shape checks of every discovery answer (`text_fragments.py:129`, `:144`, `:169`; `facts.py:192`) and in `_find_quote`'s first check (`section_evidence.py:57`). `converters/text.py:13` keeps them in the body. Two matchers ground quotes. `_find_quote` (`section_evidence.py:56-60`), used for claims, credits and facts (`section_evidence.py:253,263`, `section_map.py:97`, `text_fragments.py:477`), treats either separator as whitespace (`:12-13`). `_exact_link` and `_occurrences` (`text_fragments.py:205-240`), used for mentions, concepts, passages and signals (`text_fragments.py:283,299`) and by source review (`text_source_review.py:245,250`), compare the quote exactly and store the quote itself as the evidence text.
- **Tests and drivers pass the whole environment** to the service: `MOD/tests/test_door_http.py:27,147,164,186,239`, `scenarios/check_http_service.py:28`, `check_host_pipeline.py:140,421` and others.
- **Smaller items:** `text_fragments.py:481` calls `next()` without a default; `door_store.py:184-185` dereferences `self.item(item_id)` without a `None` check; PDF description skips the final source check (`door_steps.py:321-325`); `PipelineQueue.ts:173` has a bare `catch {}`; `PipelineClient.ts:55-57` maps every foreign error to `unexpected` without its class; `model_transport.py:83-102` maps a malformed request from its own parent to `model_answer_invalid`, which callers treat as a bad model answer; with `MEMORY_OS_RESTRICT_MODEL_ACCESS=0` any `https` endpoint receives `OPENAI_API_KEY` (`model_roles.py:66-71`); the host's document limit with models is 35 minutes (`PipelineQueue.ts:12`), shorter than the module's describe budget plus the media-style convert budget of 1,200 s each (`door.py:624`, `door_steps.py:29`; the convert budget is enforced only for media, `door.py:625-631`); the host starts `uv run --locked` (`PipelineProcess.ts:237`) inside a 30-second window (`:187`), so a first environment sync can exceed it; `tests/test_line_cuts.py:325` and `tests/test_header_facts.py:1216` skip unless `MDFY_REFERENCE_SRC` names an old copy of `src/`.
- **Docs claim a delivery that does not exist:** `MOD/AGENTS.md:35` "Use the service API to read a note" (the integrated service's port and token are private to the host); `docs/architecture.md:52` "verifies … before delivery". `docs/development.md` does not say what the pipeline needs.

Not checked: whether any real input makes a step raise outside the catch lists today; the review's scenarios H2–H4 were read in the code, not reproduced.

## What this specification replaces in SPEC-003 and the T-003 scenario

[SPEC-003](SPEC-003-run-the-pipeline-from-knowledge-os.md) (ready, its task done) stays in force except for the parts below, which this specification replaces. SPEC-003 carries a one-line pointer to this list, written in place: without it the built code would depart from a ready specification ([08-specification.md](../../methodology/08-specification.md), "Changing a ready specification"; [README](../../methodology/README.md), "Starting a session", step 4).

| SPEC-003 | Replaced by |
|---|---|
| Runtime contract, "Child lifecycle": the command `uv run --locked memory-os serve`; "A startup refusal, invalid or late readiness, or subsequent exit makes the child unavailable until the next host start. Report a reason, finish pending work as unavailable" | C: sync, then `uv run --locked --no-sync memory-os serve`; restart with backoff after every failed start or exit; open observations are suspended, not finished; the intake is kept |
| "Admission and observation", first paragraph: 16 waiting candidates, four active jobs, submission gated by a free slot | B: an intake of up to 100,000 entries, up to 4 submissions in flight, up to 4 observers; submission never waits for an observer |
| Second paragraph whole: the watch waits for space and resumes its pass; shutdown, an unavailable child or a deadline release the producer with a reason; explicit operations get a busy result when the buffer is full | A and B: the watch never waits; explicit operations enter the same intake and are refused only `digest_busy` (as today, for a digest already active in another mode) |
| Third paragraph, first sentence: "a 120-second deadline from the first admission attempt, including time suspended or queued" | B: the observation limit starts when the service starts the version's first unit; values in B. "At most 10 seconds per HTTP request" and the rest of the paragraph stay |
| "Explicit reprocessing and recovery", second paragraph: "After child unavailability, restart the host before invoking recovery … The host retains no durable handoff queue, and watches continue their normal passes without replaying earlier versions." | C: at every worker start the host reconciles the Lake's current versions with the service (DEC-024); it still keeps no durable queue of its own. The recovery table stays and is the path reconciliation uses, except that a media version is looked up before it is submitted |
| AC-1, Passes when: "The refused conversion offer has an observable unavailable outcome." | The offer stays in the intake; the refused start is logged `STARTUP_FAILED reason=instance_in_use` and retried on the backoff schedule while the independent owner holds the instance. The other clauses of AC-1 stand |
| AC-4, the saturation probe and its clauses: "admission of the suspended version resumes automatically when capacity returns"; "On child exit the host reports unavailability, pending work and any suspended admission end with retryable reasons" | There is no saturation to probe (AC-1 here); on child exit the child is restarted and every current version is reconciled (AC-3 here). The digest-mismatch and malformed-PDF clauses of AC-4 stand |
| AC-5: "check that the host does not automatically submit the interrupted version"; "The new service initially reports 404 for the lost submit … The client submits only the requested original blob after that 404"; "no earlier registration is replayed" | The lost submit is recovered automatically by reconciliation at the new worker's start (AC-4 here). The lost `again` half of AC-5 stands: reconciliation counts a final item and does not repeat a lost `again` |

The [T-003 scenario](../../scenarios/T-003-run-the-first-pdf-through-knowledge-os.md) steps that assert the replaced behaviour are AC-1 step 2 ("observe an unavailable pipeline outcome"), AC-4 steps 2 and 3 (saturation, suspension, retryable outcomes on child exit) and AC-5 steps 1 to 3 for the lost submit. The Verifier who accepts T-032 rewrites those steps to the new behaviour, and `scenarios/check_host_pipeline.py` changes its cases `startup`, `drain`, `exit` and `recovery` to match. In its cases `versions` and `failures` (the AC-2/AC-3 parts and `reconstruct`) only the assertions this change makes wrong are corrected, as the live acceptance found them: the `RECONCILED` line taken must be the one after the restart, not the first (empty) one at the first worker start; the counts of the service's SQL writes follow schema 5 (its migration and the `attempts` rows); `reconstruct` expects a watched version's `HANDOFF_ENQUEUED`, `PREFIX_SELECTED` and `SUBMITTED` instead of `OFFER` and `ADMITTED`. What those cases check is otherwise unchanged.

## How this fits SPEC-013

[SPEC-013](SPEC-013-one-registration-per-format.md) (ready; its slices are built separately) is not changed. This specification is built to fit it:

- **Closed sets stay closed** (SPEC-013, "Host registration", and its AC-5). Reasons the module returns today but the host does not know are added to the host's shared reason set: `invalid_model_config`, `invalid_language`, `step_not_supported`, `epoch_not_final`, `base_unavailable`; the new reasons of this specification are added there too: `attempts_exhausted`, `model_request_invalid`. An unknown reason is still `invalid_response`. Trace keys are added to the shared key sets, each with one value form. A line with an unregistered key is still dropped whole; the drop is no longer silent (F).
- **Budgets** keep SPEC-013's lanes: the media lane's 55-minute host budget, which also applies to every `again` and `recover`, is unchanged in value; only the moment it starts changes (B). The document lane's budget with a model role goes from 35 to 42 minutes.
- **What the format converters' work must know** (not an amendment): SPEC-013's table of host and module line references (`PipelineQueue.ts:85, 144-147, 188-231`, `PipelineProcess.ts:36-65`, `door.py:499-503, 571-615`, `door_store.py:137, 212-216, 238`, `door_steps.py:105-135, 183-325`) goes stale where this change edits those files; the readings it names remain (the dispatcher, not the admission, now reads the PDF signature). Its AC-3 compares host and service logs with goldens and AC-2 compares results and the feed: this specification adds events (listed under each criterion) and fields (`previous_note`, `dropped_lines`), so goldens recorded before T-032 lands must be recorded again once on a tree that includes it. The shared reason and key sets this specification extends are the "shared sets as they stand when slice 5 is built".

## Order with T-026

T-026's acceptance runs on a frozen copy of the module, so T-032's build proceeds in the working tree. Two edits touch code that SPEC-020 also governs: `text_fault` (which also checks fact quotes, `facts.py:192`) and `text_fragments.py:481` (SPEC-020's fact grounding). Neither changes a published note for input without U+2028/U+2029 or with every fact evidence inside its window, so T-026's criteria are unaffected; T-026's next rebuild starts from a tree that includes them. A fact dropped at line 481 is counted as `fact_without_evidence` (`facts.py:260-262`, reported in `FRAGMENT_EVIDENCE_OMITTED`), as any fact whose quote is not found.

## What we build

### A. The folder never waits for conversion (host)

- When a Lake change of a pass starts a version, the pass hands it to the pipeline by a synchronous, in-memory enqueue right after that commit: no I/O, no wait, no failure that reaches the pass. The pass then goes on to its next change. The PDF prefix check moves from the pass to the dispatcher. (The task's provisional wording, "every Lake change of a pass is committed before any hand-off", is met in substance: nothing of the hand-off can delay a commit. Enqueueing right after each commit leaves no window in which an interrupted pass has committed a version but not enqueued it.)
- The intake holds at most 100,000 entries. Past that, an entry is not kept: the host logs `HANDOFF_OVERFLOW` with the count, and when the intake next drains it runs a reconciliation (C). The intake survives a child restart.
- Entries for the same digest and lane are merged as today (`LINKED`, one submission, one outcome shared). An explicit `again` or `recover` from the diagnostics channel enters the same intake; it is refused `digest_busy` only when its digest is already active in another mode, as today, and never `queue_busy`.
- A version superseded in the Lake while it waits in the intake is still submitted and converted; the intake does not consult the Lake.
- `watch_interrupted`, `admission_timeout`, `queue_busy` and `ADMISSION_SUSPENDED` disappear.

### B. Submit at once; the observation limit runs from the start of work (host)

- The dispatcher submits each intake entry as soon as the worker is ready, with at most 4 submissions in flight, in intake order, without waiting for any observation. A retryable refusal (`transport_failed`, `request_timeout`, `door_busy`, `queue_full`, `stopping`) leaves the entry in the intake and is retried after 1 s, then 2 s, doubling to at most 30 s, while the worker is ready. A non-retryable refusal ends the entry with its reason in an `OUTCOME` line.
- Submitted versions are observed by at most 4 observers at a time, in submission order. Observation no longer gates submission.
- The observation limit is an observation bound, not a service deadline: it ends the host's observation and its log line, and never cancels or drops the service's work. It starts when the observer first sees, in the item's feed, the `step_started` of the target epoch; until then the observer reads the item feed on each poll (at most once a second), and no limit runs while the version waits in the service. Values (one per SPEC-013 lane): media lane and every `again` and `recover`, 55 minutes (unchanged); document lane with a model role configured, 42 minutes (was 35; the module's describe budget is 1,200 s and a page-model conversion can take as long again); document lane without a model role, 120 s (unchanged). A limit that passes logs `OUTCOME reason=deadline`; the service keeps the item and converts it.
- When the child exits, observations in progress end with `OBSERVATION_SUSPENDED reason=child_exited` and leave host memory; their versions, received or not, are found again by reconciliation (C). Intake entries not yet submitted stay in the intake.

### C. No version is lost: restart and reconcile (host)

- After the child exits or fails to start, the host starts it again after 1 s, doubling to at most 60 s; the delay returns to 1 s after the child has stayed ready for 10 minutes. Each start gets a new token. Only host shutdown closes the intake.
- Starting the child is two steps. First `uv sync --locked` in the module directory, with a 10-minute limit and its own trace (`ENVIRONMENT_SYNCED` with `elapsed_ms`, or `STARTUP_FAILED reason=environment_sync_failed`). Then `uv run --locked --no-sync memory-os serve …` with the 30-second window. Both failures are retried on the schedule above. Shutdown terminates the sync's process group like the service's, within SPEC-003's 15-second bound.
- On every `ready` the host runs one reconciliation. For each file of a folder the server watches now that is not gone and has a version, it takes the current version and keeps it when the dispatcher would accept its placement (text suffix, media suffix, PDF prefix). For each distinct digest and lane it looks the digest up with `GET /v1/notes/{sha256}` first, for every lane, media included:
  - 404: submitted, as a new submission of its lane (media with its hint, the receipt followed as today);
  - found, kind `unknown`, under a `.txt` or `.md` placement: submitted with the text hint (`recoverWatch`'s rule, `PipelineClient.ts:383`);
  - found, not final: observed from the lookup's snapshot with the lookup's epoch as the target, without a submission ID or receipt (for media as for PDF);
  - found and final: counted in `final`; and also observed from the lookup's snapshot, which runs the usual final checks and writes the version's `OUTCOME`, when the host still owes that version a report. It owes one when either (i) this server process enqueued, submitted or observed that digest and has not yet written an `OUTCOME` for it at the snapshot's epoch, or (ii) the epoch became final while the current worker has been running: the later of `stages.convert.at` and `stages.describe.at` in the snapshot is not earlier than the `started_at` that `/v1/status` returned at this ready (both are the service's clock). Otherwise no `OUTCOME` is written: the version was final before this worker started and this process never handled it, so an earlier run's log reported it. The host writes at most one `OUTCOME` per digest and epoch in one server process, whatever path reaches it (it keeps the set of reported digest-epoch pairs in memory).
  This is how a person reading the host log learns that a version failed even when the service settles it before the host can look: a version given up `attempts_exhausted` within a millisecond of the worker's start (AC-7), or one that finished between a child's exit and the next ready.
  Each version found by the lookup logs `RECONCILE_FOUND` with `epoch`, `final` and `owed`; an observation started by reconciliation logs `OBSERVATION_STARTED via=reconcile`. `SUBMITTED` is logged only when a submission request was acknowledged by the service, never for a version that was only looked up and observed.
  It logs one `RECONCILED` line with `versions` (accepted placements, distinct by digest and lane), `final`, `observed`, `submitted`, `lookup_failed` (these four add up to `versions`), `reported` (the final ones observed because a report was owed), `skipped` (placements not accepted) and `elapsed_ms`. A lookup that fails is retried with the submission backoff while the worker is ready.
- The reconciliation reads the server's copy of the Lake from the pipeline layer: the layer captures its services and a `FiberSet` (or an equivalent scoped runtime) when it is built, and the promise-based `ready` callback runs the reconciliation as a fiber of that set, interrupted when the layer's scope closes. It is never a floating promise.

### D. A failing unit fails alone; a dying worker makes its process exit (module)

- `Door._run_step` catches any `Exception` from a step (and from the media publication check) at the unit boundary. The unit ends `failed` with reason `unexpected` through the normal finish, and the trace carries `UNIT_FAILED` with `stage`, `reason=unexpected` and `error_class` (never the message). The worker goes on to the next item. For a description the base note stays, as for any failed description.
- Take-in is not a unit: an exception that escapes `_take` (from hashing beyond `SourceRefusal`, or from `store.receive`) ends that submission as a refusal `(500, "unexpected")` with `RECEIPT_REFUSED reason=unexpected error_class=…`, and the worker goes on. The host treats it as non-retryable; reconciliation submits the version again at the next worker start only.
- Attempts are bounded. A start of a unit counts as an attempt unless the service was asked to stop while that unit ran. A requested stop is SIGINT or SIGTERM: the main thread records it durably for the running unit as soon as its loop sees the signal, before the drain, so the host's SIGKILL after its 10-second grace (`PipelineProcess.ts:204-205`) cannot turn it into an attempt; this keeps SPEC-010's interrupted recording resumable. `Door.stop()` called after `WORK_ABORTED` is not a requested stop. Before the worker starts a unit whose epoch and step already have 3 counted attempts that did not finish, it finishes that unit `failed` with reason `attempts_exhausted` without reading the source, and logs `UNIT_FAILED reason=attempts_exhausted attempt=3`. The count lives in the service's SQLite outside the event feed (the host validates the feed's change names strictly, `PipelineResult.ts:65-72`); the schema version goes from 4 to 5 with a migration that keeps every existing row.
- If the worker still aborts (`WORK_ABORTED`, for example when the store cannot write), the HTTP loop stops and `memory-os serve` exits with status 4, a status no other refusal uses. A long-poll already waiting returns its current snapshot as SPEC-002 says today (`door.py:340-342`); calls that arrive after the abort get `503 stopping` (`door_http.py:348`). The host sees the exit and restarts the child (C).
- `MEMORY_OS_FAULT` is a test setting that lets acceptance reach these paths on real, invented input. Values: `raise:<sha256>:<step>` raises a `RuntimeError` in that step for that digest; `exit:<sha256>:<step>` ends the service process with `os._exit(70)` there. `<step>` is `convert` or `describe` (take-in is not a step). The fault fires right after `START_COMMITTED` of that step, before the source is read, so the attempt is already durable when the process exits. Any other value refuses startup with `invalid_fault_config`. When set, the service logs `FAULT_ARMED` at importance 10 at startup with `sha256`, `step` and `mode`. It is read once at startup and does nothing unless set. `MOD/AGENTS.md` documents it as a test setting.

### E. A full reprocess keeps the current note until the new conversion ends `done` (module)

- Taking a full restart no longer clears the stored note. The item keeps its last good note in a new column (`previous_note`, with its epoch) until the new epoch's conversion ends `done`; the new note replaces it in the same transaction as that finish. A conversion that fails or is unsupported leaves it in place.
- `GET /v1/notes/{ref}` keeps today's fields and meaning (`note` is `null` while the new epoch has none) and adds `previous_note: {"epoch": N, "note": {...}}` only while the current epoch has no note and an earlier one had. The host's decoder drops the field (Schema's default for excess keys) until delivery is designed (R-05).
- Describe-only restarts (`reopen_for_description`) keep their current behaviour.

### F. Logs and reasons reach the host

- **One shared vocabulary, checked from both sides.** `MOD/tests/fixtures/host_vocabulary.json` lists every trace key the module may emit, each with one value form, and every reason the module may return. Value forms are given as regular expressions in the file and cover what the host decodes today (`PipelineProcess.ts:36-111`): identifiers, digests, counters, counters that may be `-` or `None` (`duration_ms`, `previous_epoch`), versions, closed value sets (`container`, `media_kind`, `origin`, with their values), `stage` including the longer `speech_description_*` values, codes, configured model names, flags. `raw_bytes` and `frontmatter_unclosed` are counters.
- **How the module side is collected.** Two collectors, both required to find only listed keys with values in their form (inclusion: found ⊆ list; a listed key that no collector finds is allowed):
  - a static scan of `src/memory_os/` for literal keyword arguments of trace calls and `key=%s` pairs in `[IMP:…]` format strings;
  - a runtime collector: an autouse, session-wide pytest fixture installs a handler on the `memory_os` logger, parses every trace line any test emits in-process, and at the end of the session requires each key in the list and each value in its key's form. This sees the keys passed through `**` dicts (`door.py:163`, `:621`, `door_store.py:301,304`, `text_fragments.py:427,495,507`, `section_models.py:294,312,329`, `text_synthesis.py:389`, `speech/guide.py:234`) on every path the suite drives. A key emitted only on a path no test drives can still escape both collectors; such a line is then dropped and counted by the host (next point), not lost silently.
  - Reasons: a static scan collects reason literals of stage results, `ModelError`, `SourceError`, `SourceRefusal`, `DoorError` and `StartupRefused`; the runtime collector adds `reason=` values seen. Both ⊆ the list.
- **The host side.** A host test reads the same file and requires every listed key to be relayed with a sample value of its form, and every listed reason to be accepted (SPEC-013's shared sets plus registrations, once those exist). The host's closed sets stay closed (SPEC-013).
- **A dropped line is counted.** The host still drops a whole line with an unregistered key or a value outside its form (SPEC-013). It logs `RELAY_DROPPED` at most once a minute with `dropped_lines` (the count since the last one) and the `block` of the last dropped line (the block name passes the envelope's `[A-Z_]{1,32}` check; no key or value of the line is logged). A line that contains the token, or lacks `operation`/`operation_id`, is dropped as before and counted too.

### G. Smaller corrections (module and host)

- **U+2028 and U+2029 in quotes.** `text_fault(..., quote=True)` accepts the line and paragraph separators (`Zl`, `Zp`) as it accepts `\r\n\t`; the other categories stay control. So no discovery answer is rejected, retried or split for a separator (the defect the review found). Neither matcher is changed, and each record kind keeps its own grounding rule:
  - claims, credits and facts (`_find_quote`): a separator is whitespace, so a quote holding one is grounded to the source's own text wherever its words occur, and dropped only when its words are not found;
  - mentions, concepts, passages and signals (`_exact_link`, `_occurrences`): the quote must occur exactly, so a quote holding a separator is grounded only where the source holds the same separator at that place; otherwise that one record is dropped and counted, and the rest of the answer is kept.
  Why not make the exact matchers whitespace-tolerant as well: they store the model's quote itself as the evidence text, so tolerance would have to rewrite stored quotes to the source's text, a change to the records SPEC-008, SPEC-009 and SPEC-020 define, and `_occurrences` also decides source review's ambiguity hints (`text_source_review.py:245-250`, SPEC-017). That is a change of grounding rules for three specifications, one of them being rebuilt (T-026), for a character that occurs where text was pasted from a word processor; the answer-level defect is fixed without it. `facts.py` is not edited: it uses the shared check.
- **`text_fragments.py:481`.** `next()` gets a default; a fact whose evidence starts before the first fragment owner of its window is treated as unfound (`find` returns `None`) and counted as `fact_without_evidence`.
- **`door_store.reopen_for_description`.** An item that no longer exists returns `None`, so the request is dropped with `base_unavailable` as for a missing base.
- **PDF final source check.** PDF description confirms the source's identity after packaging and before publication, as text does, and logs `SOURCE_CONFIRMED`. A changed source fails the description `source_changed` and keeps the base note.
- **Error detail.** The dispatcher's failure and the client's foreign error log `error_class` (the class name, never the message). In `model_transport.py`, a request from the parent that cannot be parsed, or whose endpoint has no scheme `http`/`https` or no host, returns `model_request_invalid`; it is not a model answer, so it is neither retried nor split, and the description fails with that reason.
- **Where the key goes.** At startup the service logs `MODEL_ROLE_CONFIGURED` once per configured role with `role`, `recipient` (`openai` when the endpoint is the OpenAI base URL, `loopback`, otherwise `other`) and `key_sent`. `MOD/AGENTS.md` says that with restriction off the key is sent to whatever `https` endpoint is set. No refusal is added: the environment is trusted (`MOD/AGENTS.md`, "Trust").
- **The test environment.** One helper builds the environment of every service or host process that a test or scenario driver starts: it removes `OPENAI_API_KEY` and every `MEMORY_OS_*` variable, then adds exactly what the caller names. `tests/test_door_http.py` and every `scenarios/check_*.py` that starts the service or the host use it; a driver that needs the key (a real-provider run) names it.
- **The env-gated tests.** `tests/test_line_cuts.py:325` compares windows against a frozen fixture of today's window listing (cut positions only, no prompts), regenerated by a documented command, and runs in a normal `uv run --locked pytest`. `tests/test_header_facts.py:1216` is left as it is: it guards SPEC-020, whose rebuild (T-026) is under way; its reason string says that T-026 turns it into a frozen comparison once SPEC-020 is accepted.

### H. Docs

- `docs/development.md` gains a section on the pipeline that `pnpm dev` and `pnpm start` start: `uv` on the PATH, Python 3.14 (uv installs it when missing), the first start syncing the module environment, `ffmpeg` and `ffprobe` on the PATH and the Whisper large-v3-turbo weights named by `MEMORY_OS_WHISPER_MODEL` for speech, the optional model variables; and what happens when something is missing: the server starts, folders still register, conversion waits, the host retries the worker and logs why. General requirements only, no machine paths. The line "`pnpm start   # only the server, without file watching`" is corrected if it is wrong (the Implementer checks it against `apps/server/src/main.ts`). Its "Checking a change in the running app" gains one sentence: a check of the pipeline uses a new data directory, not a copy, because the server converts every file of the watched folders it finds.
- `MOD/AGENTS.md` "Run with Knowledge OS" and `docs/architecture.md` "Files on the server" say that the host verifies the result and records the outcome in the server's log, that the note is not yet shown in Knowledge OS or readable through it (R-05), and that the integrated service's address and token are private to the host. They describe restart and reconciliation in one sentence each.
- `MOD/docs/architecture/MAP.md` (Data, Boundaries) follows the code.

## Acceptance criteria

**Every live check** (AC-1, AC-3, AC-4, AC-6, AC-7) is run by an agent that did not write the change, under normal Knowledge OS startup per `docs/development.md` "Checking a change in the running app", with these differences, which hold for each of them:
- a **new, empty data directory** and a new blob store under a temporary root, never a copy of anyone's data: a copy keeps `watched-folders.json`, and with reconciliation its server would read and convert every file of that person's watched folders;
- a server environment built from scratch, **without `OPENAI_API_KEY` and without any `MEMORY_OS_*` variable** of the checker's own; the check sets only the variables it names;
- free ports, `node src/main.ts` with that `DATA_DIR` and `BLOB_DIR`, the web app from the tree, and the installed Chrome driven by the web app's Playwright with a temporary profile;
- invented files only, in a new folder outside both data roots, added through the web app's "Add folder";
- where conversions must stay slow, the text role points to `MOD/scenarios/slow_model_stub.py`, a loopback `http` endpoint (no key) that answers every request with HTTP 503 after a fixed delay given on its command line. Each text description then ends after one call with `model_refused`, and the version's `OUTCOME` is still `ok=true` with `describe_state=failed`. No real provider is needed: no model behaviour is judged;
- the service's state is read independently from `DATA_DIR/mdfy-pipeline/door.sqlite3` (read-only), and the host's trace from the server's stderr.

### AC-1 · New files appear in Knowledge OS while conversions run, and none waits for them

- **Verified by:** live. With the slow stub at 30 s, drop 5 invented TXT files, wait until their first description call is in flight (stub log), then drop 40 more invented TXT and Markdown files at once. Also a host test: a pass with 40 started versions against a dispatcher whose service never answers.
- **Passes when:** the browser's folder page shows all 45 files; the pass that records the 40 logs `40 new` while at least one of the first 5 has not ended (its `OUTCOME` comes later in the log); the host log has no `ADMISSION_SUSPENDED`, `watch_interrupted` or `admission_timeout`; later all 45 versions have `OUTCOME ok=true`. In the host test the pass returns with 40 recorded and 40 enqueued while no submission has completed.
- **Trace:** `Folder watch: … 40 new …`; `HANDOFF_ENQUEUED` ×40; `SUBMITTED` ×40; `OBSERVATION_STARTED`; `OUTCOME` ×45.

### AC-2 · Every handed-off version is submitted at once, and the observation limit runs only while the service works on it

- **Verified by:** `pnpm test`: a dispatcher test with a fake service and a fake clock.
- **Passes when:** 20 versions enqueued at once are all submitted before the first conversion ends, never more than 4 submissions in flight; the fake service converts one version per simulated 5 minutes; all 20 end `OUTCOME ok=true` and none `deadline`. A version whose first `step_started` was seen more than its lane's limit ago and is not final ends `OUTCOME reason=deadline`, and nothing is sent to the service for it. A submission refused `queue_full` twice and then accepted is sent again 1 s and 3 s after the first attempt (delays 1 s, 2 s); one refused `not_pdf` ends at once. Two entries for one digest give one submission and two `OUTCOME` lines with the same result.
- **Trace:** `SUBMITTED`, `SUBMIT_RETRY_SCHEDULED delay_ms`, `LINKED`, `OBSERVATION_STARTED`, `LIMIT_STARTED`, `OUTCOME`.

### AC-3 · A worker killed in the middle of a run is restarted, and every current version is converted

- **Verified by:** live. With the slow stub at 10 s and 20 invented TXT files converting, kill the Python worker (`SIGKILL` to the `worker_pid` of the last `READY_VALIDATED` in the host log). Right after the kill, drop 5 more files. Kill it again within 5 s of the next `READY_VALIDATED`. Also `pnpm test` with a stub `serve` script that exits.
- **Passes when:** the host logs `CHILD_EXIT`, `CHILD_RESTART_SCHEDULED delay_ms=1000`, then `READY_VALIDATED` and `RECONCILED`; after the second kill `delay_ms=2000`; the 5 later files appear in the browser; at the end `door.sqlite3` has a final item for each of the 25 current versions (25 rows, `convert = 'done'`), and the host log has an `OUTCOME` after the last `READY_VALIDATED` for every version not final at the kills. The stub test shows intake entries kept and submitted across three exits.
- **Trace:** `CHILD_EXIT`, `CHILD_RESTART_SCHEDULED`, `OBSERVATION_SUSPENDED reason=child_exited`, `ENVIRONMENT_SYNCED`, `READY_VALIDATED`, `RECONCILED versions=… final=… observed=… submitted=…`, `OUTCOME`.

### AC-4 · A host restart in the middle of a run loses no version

- **Verified by:** live. With the slow stub at 10 s, drop 30 invented files; when the host log shows at least 3 `OUTCOME` lines and at least 3 versions without one, stop the server with SIGTERM; start it again with the same data directory and blob store.
- **Passes when:** after the second start `RECONCILED` reports `versions=30` and `final + observed + submitted = 30`; `door.sqlite3` ends with a final item for each of the 30 versions and exactly one `received` event per digest (`submitted_again` allowed).
- **Trace:** `RECONCILED`, `OBSERVATION_STARTED`, `OUTCOME`.

### AC-5 · A worker that cannot start is retried, and what was added meanwhile is converted once it starts

- **Verified by:** `pnpm test` with stub launch commands; and a host run started with `uv` missing from the server's PATH, then stopped and started again with it, on a new data directory and the clean environment above.
- **Passes when:** a failing sync gives `STARTUP_FAILED reason=environment_sync_failed`, and failing starts are retried after 1, 2, 4 … s up to 60 s; a sync that takes 45 s (stub) is followed by a successful start, since the 30-second window applies to `serve` alone; during the failed run 5 invented files dropped into a watched folder appear in the browser; in the next run, with `uv` on the PATH, `RECONCILED` reports `submitted=5` and each of the 5 is converted.
- **Trace:** `ENVIRONMENT_SYNCED elapsed_ms`, `STARTUP_FAILED reason`, `CHILD_RESTART_SCHEDULED`, `RECONCILED`.

### AC-6 · One poisoned input fails its own unit with `unexpected`, and the others convert

- **Verified by:** live, with `MEMORY_OS_FAULT=raise:<digest of an invented TXT>:convert` and 10 other invented TXT files, no model role; and `uv run --locked pytest`: steps that raise `RuntimeError`, `ValueError` in `convert`, `StopIteration` and `sqlite3.OperationalError` from inside a step, for convert and describe; a take-in whose hashing raises.
- **Passes when:** the poisoned version's row in `door.sqlite3` has `convert = 'failed'` and reason `unexpected`, and its host `OUTCOME` says `reason=unexpected` (not `invalid_response`); the 10 others have `convert = 'done'`; the host log has no `CHILD_EXIT` and no relayed `WORK_ABORTED` between `FAULT_ARMED` and the last `OUTCOME`. In the tests a failing describe keeps the base note, and a failing take-in ends as `RECEIPT_REFUSED reason=unexpected` with the worker still taking the next entry.
- **Trace:** `FAULT_ARMED sha256 step=convert mode=raise`, `UNIT_FAILED stage=convert reason=unexpected error_class=RuntimeError`, `RESULT_COMMITTED outcome=failed reason=unexpected`.

### AC-7 · An input that kills the service is given up after 3 attempts, and the others convert

- **Verified by:** live, with `MEMORY_OS_FAULT=exit:<digest>:convert` and 10 other invented TXT files, no model role; and `uv run --locked pytest` on the attempt count, including a media unit stopped by SIGTERM three times.
- **Passes when:** the host log shows the service exiting during that unit (`CHILD_EXIT`) and restarting, at most 4 child starts in all; on the fourth take the unit ends `failed` with reason `attempts_exhausted` in `door.sqlite3`, and the host log has exactly one `OUTCOME ok=false reason=attempts_exhausted` for that digest, written after the last `READY_VALIDATED` (through reconciliation, since the service settles it before the lookup), without a fourth `FAULT` firing; the 10 others end `done`, each with exactly one `OUTCOME ok=true`, including any that finished before a kill. A host test with a fake service checks the reporting rule of C: a final item settled after the worker's `started_at` gets one `OUTCOME`; an owed one gets one; a final item from before the worker's start that this process never handled gets none; a second reconciliation writes no second `OUTCOME`. In the test, a unit stopped by SIGTERM three times (with the host's SIGKILL after the grace) still resumes and finishes on the fourth start.
- **Trace:** `CHILD_EXIT`, `START_COMMITTED recovering=True`, `UNIT_FAILED reason=attempts_exhausted attempt=3`, `RECONCILE_FOUND final=True owed=True`, `OBSERVATION_STARTED via=reconcile`, `OUTCOME ok=false reason=attempts_exhausted`, `RECONCILED … reported=…`.

### AC-8 · A worker that aborts makes `memory-os serve` exit

- **Verified by:** `uv run --locked pytest`, the service started as a process with a store whose finish raises.
- **Passes when:** after `WORK_ABORTED` the process exits with status 4 within 2 s; a long-poll already waiting returns its snapshot with 200; a call that arrives after the abort gets `503 stopping`; the instance lock is released (a new service starts on the same instance).
- **Trace:** `WORK_ABORTED reason=unexpected error_class`, `STOPPING`, a terminal `[main]` event with `status=4`.

### AC-9 · A full reprocess keeps the current note until the new conversion ends `done`

- **Verified by:** `uv run --locked pytest` through the HTTP service: convert an invented PDF, replace the file's bytes, `POST /again`; then a second item whose reprocess succeeds. `pnpm test`: the host decodes a reply with `previous_note`.
- **Passes when:** the failed reprocess ends `source_changed`, the reply has `note: null` and `previous_note` with the earlier epoch and the exact earlier Markdown (same `sha256`), and the SQLite row holds the same; the successful reprocess replaces the note and the reply has no `previous_note`; schema 4 instances open as 5 and keep every row; a describe-only restart behaves as before.
- **Trace:** `RESTART_COMMITTED`, `RESULT_COMMITTED outcome=failed reason=source_changed`; `note_written` only for the successful epoch.

### AC-10 · Every key and reason the module emits is known to the host, and a dropped line is counted

- **Verified by:** `uv run --locked pytest` (static scan and the session-wide runtime collector against `host_vocabulary.json`); `pnpm test` (every listed key relayed with a sample value of its form; every listed reason accepted; a line with an unregistered key dropped and counted); the live run of AC-1.
- **Passes when:** both module collectors find only listed keys, values in their forms and listed reasons; the host test passes; a line with one unregistered key is not relayed and a `RELAY_DROPPED dropped_lines=1` follows; in the live run the host log has `TEXT_NORMALIZED` with `raw_bytes` and `frontmatter_unclosed` for each TXT conversion, and no `RELAY_DROPPED`.
- **Trace:** `TEXT_NORMALIZED raw_bytes=… frontmatter_unclosed=0`; `RELAY_DROPPED dropped_lines block`.

### AC-11 · Module failure reasons keep their names in the host

- **Verified by:** `pnpm test`: snapshots with `invalid_model_config`, `invalid_language`, `unexpected`, `attempts_exhausted`, `model_request_invalid`, `step_not_supported`, `epoch_not_final`, `base_unavailable`, and an unknown reason.
- **Passes when:** each listed reason appears unchanged in the host's `OUTCOME`; the unknown reason gives `invalid_response` (SPEC-013's closed sets).
- **Trace:** `OUTCOME ok=false reason=invalid_model_config`.

### AC-12 · A line or paragraph separator in a quoted passage does not reject a discovery answer

- **Verified by:** `uv run --locked pytest` with a scripted model on invented text, for claim and fact quotes and for mention, concept, passage and signal quotes: one source holding `a<U+2028>b`, one holding `a b`, one holding neither word.
- **Passes when:** a window answer whose quotes hold U+2028 or U+2029 is accepted at the first attempt (no retry, no split) in all three sources; a claim or fact quote `a<U+2028>b` is grounded in the first and the second source, with exact byte offsets of the source's own text, and dropped and counted in the third; a mention, concept, passage or signal quote `a<U+2028>b` is grounded in the first source only and dropped and counted in the second and third; in every case the rest of the answer is kept; a quote with another control character (U+0007) still rejects the answer.
- **Trace:** no `DISCOVERY_REJECTED` for the separator cases; the existing drop counters for the unfound quote.

### AC-13 · The smaller defects end in a stated outcome, not an exception

- **Verified by:** `uv run --locked pytest`.
- **Passes when:** a fact whose evidence starts before the first owner is dropped and counted in `fact_without_evidence`, and the description continues; a describe-only restart of an item removed meanwhile is dropped `base_unavailable`; a PDF changed after its last model call fails its description `source_changed` and keeps the base note; a transport request that cannot be parsed, or names an endpoint without host, returns `model_request_invalid`, and the description fails with it after exactly one call; a dispatcher failure and a foreign client error carry `error_class`.
- **Trace:** `FRAGMENT_EVIDENCE_OMITTED fact_without_evidence=1`, `DROPPED reason=base_unavailable`, `DESCRIPTION_FAILED reason=source_changed`, `DESCRIPTION_FAILED reason=model_request_invalid`, `FAILED error_class`.

### AC-14 · The service says where the key goes

- **Verified by:** `uv run --locked pytest`, roles configured to the OpenAI base URL, a loopback endpoint and another `https` endpoint.
- **Passes when:** one `MODEL_ROLE_CONFIGURED` per configured role with `recipient` `openai`, `loopback` or `other` and `key_sent` true only for `https`; the event carries no host name or key; `MOD/AGENTS.md` states the unrestricted behaviour.

### AC-15 · No test or driver gives a started service the developer's key or model settings

- **Verified by:** `OPENAI_API_KEY=sentinel MEMORY_OS_TEXT_MODEL=probe MEMORY_OS_TEXT_ENDPOINT=http://127.0.0.1:<counting stub>/v1 uv run --locked pytest`, with a counting stub listening; and a test that finds every `subprocess` start of the service or host in `tests/` and `scenarios/` and requires the helper.
- **Passes when:** the whole suite passes and the stub receives 0 requests; the scan finds no start that passes `os.environ` through.

### AC-16 · The window comparison runs in a normal test run

- **Verified by:** `uv run --locked pytest -rs`.
- **Passes when:** the line-cut window comparison runs and passes against its frozen fixture without `MDFY_REFERENCE_SRC`; the only skip is the SPEC-020 reference comparison, whose reason names T-026.

### AC-17 · The docs say what the pipeline needs and claim no delivery

- **Verified by:** the review reads `docs/development.md`, `docs/architecture.md`, `MOD/AGENTS.md`, `MOD/docs/architecture/MAP.md`, the SPEC-003 pointer and the rewritten T-003 scenario steps.
- **Passes when:** development.md names the requirements of H and what happens without them, with no machine path, and says a pipeline check uses a new data directory; no doc says the note is delivered to, shown in or readable through Knowledge OS; restart and reconciliation are described; `MEMORY_OS_FAULT` is documented as a test setting; the map's Data and Boundaries match the code; the T-003 scenario steps named above describe the new behaviour.

## Scope of change

May change:
- host: `apps/server/src/FolderWatch.ts` (the hand-off call only), `apps/server/src/main.ts` (providing `WatchedFolders` to the pipeline layer, which reconciliation needs), `Pipeline.ts`, `PipelineQueue.ts`, `PipelineProcess.ts`, `PipelineClient.ts`, `PipelineResult.ts` (shared reason set additions, `previous_note` tolerated), their tests, and new host test files for the dispatcher, the process and the vocabulary;
- module: `door.py`, `door_store.py` (schema 5), `door_steps.py`, `door_http.py`, `cli.py`, `model_transport.py`, `model_roles.py` (startup event only), `section_evidence.py` (`text_fault` only), `text_fragments.py` (line 481 only), new tests and fixtures under `MOD/tests/` (`host_vocabulary.json`, the session-wide collector in `conftest.py`, the frozen window listing), `tests/test_line_cuts.py`, `tests/test_header_facts.py` (the skip reason only);
- scenarios: the environment helper; every `scenarios/check_*.py` that starts a service or a host (environment only); `scenarios/check_host_pipeline.py` cases `startup`, `drain`, `exit` and `recovery`, and in its cases `versions` and `failures` the three assertions named above; the new `scenarios/slow_model_stub.py`; the steps of `scenarios/T-003-run-the-first-pdf-through-knowledge-os.md` named above, by the accepting Verifier;
- docs named in H; one pointer line under the title of SPEC-003.

Must not change:
- the T-026 / SPEC-020 work: `facts.py`, `literal.py`, header rendering, prompts, `_find_quote` and the other matching code of `section_evidence.py`, and `_exact_link` and `_occurrences` in `text_fragments.py` with their callers in `text_source_review.py`;
- SPEC-013's text, and its closed-set rules (above);
- the event feed's change names and the meaning of every existing reply field; the HTTP contract name stays `memory-os-door/2` (the new fields are additive); SPEC-002's wait reply;
- the Lake's operations and schema, `WatchedFiles.ts`, and the folder watch's pass logic other than the hand-off call;
- the diagnostics channels used by the scenario drivers (`knowledge-os.pipeline.driver`, `.before-submit`, `.result`) keep their payloads.

Has to keep working: every existing host and module test; the recorded scenarios T-002, T-003 (outside the replaced steps), T-011 interruption and T-013 describe-only; speech resume after interruption; `pnpm check` with no Effect language-service error or warning.

## Out of scope

- Delivering the note to the person or to Knowledge OS (review H1, roadmap R-05); only the docs that claim it are corrected here.
- Retrying a provider's server errors (review M2): [T-031](../../tasks/backlog/T-031-tell-a-refusal-from-a-server-error-and-retry-the-error.md). If T-031 lands first, the slow stub's 503 may be retried; the live checks then set the stub's delay so the run still fits (the count of calls is not judged).
- Rewriting the host adapter in Effect's style — `ChildProcessSpawner`, `HttpClient`, `Schema` parsing, the Effect logger, `PipelineHandoff` as a service without a default (review M6) — and removing the duplicated readers and dead host paths (review M7). Follow-up tasks; new code here follows the repository's Effect guidance where it is Effect code (the reconciliation fiber, the hand-off call) and otherwise matches the adapter around it.
- The private-data findings of the reviews (rule "What the repository holds"); the orchestrator handles them separately.
- `compact_index.guide_records`' loop that cannot advance on one over-long reference: unreachable with the current limits, so it breaks nothing today.
- `tests/test_speech_recognizer_reply.py:250-253` asserting on source text: a test-quality point, not a failure.
- Folders that are no longer watched: their versions are not reconciled (DEC-024).
- The diagnostics `recover` keeps its own media rule (submit without lookup); only reconciliation looks a media digest up first.

## Open questions

- [non-blocking] `MEMORY_OS_FAULT` stays, with its importance-10 `FAULT_ARMED` line at startup (Orchestrator's decision, 2026-11-24).
- [non-blocking] Reconciliation costs one loopback lookup per current version at each worker start, media included (a lookup never hashes). For a Lake of 10,000 watched files that is expected to take seconds; the Verifier records `elapsed_ms` from `RECONCILED`. A batch lookup is the remedy if it does not (DEC-024, Consequences).

### Reading (Verifier, Claude Opus 5.5, 2026-11-24)

Read once as a draft and corrected by 16 findings, 6 of them blocking. After the live acceptance (AC-7 and AC-12 not met), the changed lines were read again against the code, the T-032 scenario record and DEC-024: the reporting rule for found-final versions (C, AC-7), the two matchers (G, AC-12, "Must not change"), the three `check_host_pipeline.py` assertions and `main.ts` in scope. No blocking finding. The two earlier non-blocking points are closed: the built relay counts only lines in the trace format, logs the first drop at once and later ones at most once a minute, which F's words allow (`PipelineProcess.ts:158-167`); the T-003 AC-1 step 3 clause is rewritten to the intake's shutdown trace. Left for the Implementer:

- [non-blocking] The rule's clause (ii) needs two values the host's decoders strip today: `stages.convert.at` and `stages.describe.at` (the stage schema has no `at`, `PipelineResult.ts:21-25`; excess keys are dropped) and `started_at` of `/v1/status` (not in the status decoder). Keeping `at` in `stages` also enters the `isDeepStrictEqual` comparison of two snapshots (`PipelineClient.ts:251`), which stays true for a final epoch. C's "an earlier run's log reported it" overstates: DEC-024 (Consequences) says a version final in an earlier run whose observer had not reached it is not reported again; the text of C follows DEC-024.
- [non-blocking] G and AC-12 list mentions, concepts, passages and signals as exactly matched; time cues and the quoted qualifiers of a signal go through the same `_exact_link` (`text_fragments.py:283-311`, `signal_{field}_quote`) and behave the same way.

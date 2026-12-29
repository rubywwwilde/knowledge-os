---
id: SPEC-114
title: A failed or capped Enrich can be run again from the stored base, from the Note panel and over MCP, without a new conversion
roadmap: R-05
status: ready
created: 2026-12-15
updated: 2026-12-15
---

The owner's decision of 2026-12-15 (translated): "Yes, build it". It asks for an "Enrich again" button in the Note
panel. The button is shown when Enrich ended in failure or hit its spend cap, and it repeats only the description from
the stored base, with no new conversion. This closes R-05's open "reprocess button" for that case.

His answers of the same day to the questions this specification raised (translated, relayed by the product session):
- While a capped note is described again, the person sees "the plain base".
- The full scope is wanted: the capped case is in.
- The schema number goes to whichever change lands first, and that is this one.
- The MCP tool is wanted "MCP too, with a cap": a daily spend limit per workspace, off by default and turned on by the
  instance's owner.

The task for this work is made once this specification is ready.

It amends:
- [SPEC-011](SPEC-011-readable-timed-speech-guide.md): a describe-only request is no longer for `media` alone (its
  "Refused before an epoch opens" list);
- [SPEC-022](SPEC-022-connect-the-new-formats-to-the-watched-folder-directly.md): the AC that refuses the describe-only
  request for every kind but media;
- [SPEC-031](SPEC-031-a-status-screen-sees-every-item-queue-and-log.md): its AC where `"describe"` on a text item is
  refused, and the reason `reprocess` gives when the service does not acknowledge in time;
- [SPEC-050](SPEC-050-show-processing-and-the-note-in-the-web-app.md): the Note panel gains a control;
- [SPEC-061](SPEC-061-agents-read-processing-and-the-note-over-mcp.md): the pipeline's tools gain one that acts;
- [SPEC-064](SPEC-064-one-models-file-per-instance-with-keys-by-reference-and-declared-egress.md): `harness_generate`
  gains two keys.

## The current state

- `POST /v1/notes/{sha256}/again` takes `step` `full` or `describe` (`door_http.py`, `Door.again`).
  - `describe` is refused `422 step_not_supported` for every kind but `media` (`Door._check_describe_only`).
  - For media, `reopen_for_description` opens a new epoch. The epoch keeps the current note and moves the provenance to
    itself.
- `_describe_harness` (`door_steps.py`) reads the base from `items.note`. For a non-media kind that is not enough:
  - A published description, `described_capped` included, overwrites `items.note`. The base's Markdown is kept
    nowhere.
  - The text check (`_verified_text_body`) needs the provenance to be exactly `{epoch, note_sha256}`. The Docling
    receipt readers bind the receipt to `(epoch, unit)`, and the receipt's file is `<digest>.<epoch>.json`. A new
    epoch finds neither.
- `PipelineView.reprocess(contentId, step)` (SPEC-031) admits an `again` through the queue and answers at the service's
  acknowledgement.
  - Nothing calls it.
  - It waits at most `REPROCESS_ACK_MS` (20 s). It then answers `pipeline_unavailable`, while the request stays
    admitted and still runs.
  - The queue refuses a second explicit request for a digest it still follows (`digest_busy`) until that request's
    `OUTCOME`.
- Each workspace is its own stack (SPEC-102): its own Lake, blob store, pipeline child, `door.sqlite3` and `models.toml`.
  `ProcessingRoutes.ts` checks no workspace; the stack it runs in is the scope.
- The day's ceiling `MEMORY_OS_DSH_PILOT_CAP_USD` is counted in the service's memory (`harness_worker.py`). It starts
  again at every start of the service, separately in each workspace's child.
- The store is at schema 8. [SPEC-112](SPEC-112-forget-a-file.md) ("Forget a file", not built) planned schema 9 for its
  `high_water`. The owner's word above gives 9 to this specification.

## What we build

### P1 · The service describes again any kind that has a stored base

`again` with `"step": "describe"` is accepted for every kind except `unknown`. The kind is checked first, even when a
restart of the item is pending. After that, a request that finds a restart pending joins it, as today; a pending
`full` stays `full`. Otherwise, before an epoch opens, it is refused in this order:

1. `422 step_not_supported`: the item's kind is `unknown`, so nothing was converted.
2. `409 epoch_not_final`: the current epoch is not final.
3. `409 base_unavailable`: any of
   - the conversion did not end `done`;
   - the provenance has no `note_sha256`;
   - for a non-media item, the base is neither the current note (its digest equals the provenance's `note_sha256`)
     nor a kept base (below).
4. `409` with the reason the description's route and authorization give now, nothing sent:
   - media: as today;
   - non-media: `model_not_configured` when the text route is not the Harness's; otherwise the refusal of
     `harness_enrich.authorize(…, "text")`, which is `egress_not_allowed` or `model_not_configured`.

   The pre-check does not run `preflight`. A missing ceiling or an unverified sandbox is then found at run time and ends
   `skipped / model_not_configured`, which is not offered again (S1).

**The kept base.** When a non-media description is published `described_capped` over the base, the store keeps the base
note (its JSON, as `items.note` held it) in a new column `base_note`.
- It is cleared when the base becomes the current note again (below).
- It is cleared by `_restart`, which opens every converting epoch: a `full` again and a new conversion.
- No other outcome keeps it, so a ready note costs no extra storage.

**Schema 9.** This specification takes `SCHEMA_VERSION = 9`. The migration 8→9 adds the column and changes no row; the
version gate (`door_store.py`, the set of versions it migrates from) gains 8, so a store at 8 is migrated, not refused
`unsupported schema version`. `memory-os migrate` (`cli.py`) needs no change, and its test gains the 8→9 case. The order of
the schema is set by the product session and the "Forget file" line: 9 is this specification, 10 is the specification of the table
of file names (number 113, reserved; not in this working copy yet), 11 is SPEC-112 (`high_water`), so the migrations step 8→9→10→11. Each later specification records its
own number in its own record; this specification changes neither.

**The epoch.** Taking the request opens a describe-only epoch in one transaction, as for media:
- a `restarted` event with `step: describe`;
- a convert unit of its own that ends `done` with route `reused` and a `note_written`;
- the description left waiting.

For a non-media item:
- The base becomes the current note. It comes from `base_note` when one is kept, and `base_note` is then cleared.
- The provenance moves to the new epoch with `base_epoch`: the epoch of the conversion that wrote the base. Later
  describe-only epochs carry it over unchanged; `_restart` drops the whole provenance, as today.
- The describe step reads the base from the current note. It reads the Docling receipt and the per-epoch assets of
  `base_epoch` with the provenance's `unit`. The receipt readers (`docling_comparison.py`, `docling_image_trial.py`)
  check `(base_epoch, unit)`, and `_describe_harness`'s epoch check and `_verified_text_body` accept `base_epoch`.
- Nothing is converted: no `CONVERT_ROUTE_SELECTED` and no converter runs for the item in that epoch. The text kind's
  own source check, which every description of text runs today, still runs.
- A failed or skipped description leaves the base as the current note, with no `describe.model`, as for any failed
  description of these kinds.
- Receipts are pruned only after a conversion, as today, so the receipt of `base_epoch` stays until the next
  conversion.

Media keep SPEC-011's epoch: the current note stays, and a failed description keeps it and its model.

**Test setting `cap`.** `MEMORY_OS_FAULT` gains the mode `cap:<sha256>:describe`. `cap` with `convert` refuses the start
(`invalid_fault_config`).
- `Door._inject` ignores the mode `cap`, so nothing fires at the unit's start.
- `Door` passes `fault_cap=True` to `door_steps.describe` for that digest. It goes through `harness_enrich.run` to
  `harness_passes.run`.
- When pass 1 ends, the loop sets `stop = "description_cap"` and logs `FAULT_FIRED` (10) with `sha256`, `step=describe`,
  `mode=cap`. A kept draft is then published `described_capped`; with none, the description fails `description_cap`.
- It sends one pass and nothing more.
- It exists so a live check can reach the capped path for the price of one pass. A cheaper honest way does not exist:
  the day's ceiling publishes plain `described`, a file large enough for the real cap costs more than a check may, and
  the checker must not write the store.
- The module's `AGENTS.md` "Test setting" says that this mode fires after the first pass, not at the unit's start.

**Log** (service):
- `again` `QUEUED`, `JOINED` and `REFUSED`, as today, now for every kind (`step=describe`, `reason`).
- `take` `BASE_REUSED` (9) for a non-media describe-only epoch: `item_id`, `sha256`, `epoch`, `unit`, `from_epoch`,
  `base_epoch`, `note_sha256` (the note current before) and `base_note_sha256` (the base made current). Media keep
  `SPEECH_BASE_REUSED`.
- `take` `BASE_DROPPED` (8) when `_restart` clears a kept base: `item_id`, `sha256`, `epoch` (the new one) and
  `base_note_sha256`.
- `take` `DROPPED reason=base_unavailable`, as today.
- `RESULT_COMMITTED` of a describe unit gains `base_kept`: 1 when a base was kept, else 0.
- `FAULT_ARMED` with `mode=cap`, and `FAULT_FIRED` as above.
- `MIGRATION_STARTED` and `MIGRATION_FINISHED` with `to_version=9`.

The new blocks and keys (`BASE_REUSED`, `BASE_DROPPED`, `base_epoch`, `base_kept`) are added to the host's vocabulary
(`tests/fixtures/host_vocabulary.json`, `PipelineProcess.ts`), so the host relays them.

A finished description keeps the number of its method and the digest of its prompts and class rules (`describe_method`,
`describe_rules`). The digest is information; only the number says that a description should be made again.

### S1 · Which versions may be enriched again

`processingOf` (`ProcessingState.ts`) adds `enrichAgain: true` to a version's processing exactly when the version is
final, not running, and in one of these rows:

| State and reason | Why it is offered |
|---|---|
| `ready_base` with `why` one of `model_refused`, `model_key_refused`, `model_allowance`, `description_cap`, `model_answer_invalid`, `model_answer_truncated`, `model_timeout`, `model_unreachable`, `model_budget`, `attempts_exhausted`, `unexpected` | The description failed on the model's side, on its time, on its spend or on an error of ours. A repeat can succeed: a key fixed and the service restarted, an allowance or the ceiling renewed, a passing fault |
| `ready` with `why = described_capped` | The spend cap cut the reviews short. The owner asked for this case |

A repeat of a capped file faces the same USD 0.50 cap on the same file. It may cost up to USD 0.50 and end capped again.
The words say so (S4).

Not offered, with the reason:
- `ready_base` failed with `section_map_invalid`, `local_document_note_invalid`, `source_changed`, `source_missing`,
  `source_unreadable` or any reason not listed. The stored base or the file itself is what failed, so a repeat ends the
  same way. Only a new conversion can help, and this button does not convert.
- `ready_base` skipped: `model_not_configured`, `not_described`, `egress_not_allowed`, `no_eligible_text`,
  `section_map_unavailable` (an earlier reader's base), `speech_text_not_authorized`, `description_not_built`. These are
  not failures. Their answer stays the same until the setup changes or the file is converted again.
- `ready` with `described` or `described_language_remark`, and every other state: nothing failed. A description cut by
  the day's ceiling after its draft is published as plain `described` (`harness_passes.py`), so it is not offered
  either.
- A non-media note capped before this build has no kept base, and its request is refused `base_unavailable`. The host
  cannot tell such a note from one with a kept base without a new field in the service's item answer. That field would
  cross the service, `PipelineResult.ts`, `PipelineView.ts` and `PipelineViewLive.ts`, for notes that only an instance
  described before this build can hold. So the button stays, and an instance with such notes gets the refusal, which
  says why.

The flag appears wherever `processingOf`'s result is served: `POST /processing`, `GET /notes`' `processing` and MCP
`processing`. The request (S2) refuses what the flag does not offer, so a stale page or an agent cannot spend on any
other version. `processingWords.ts` adds `model_budget` to `enrichmentFailed`, with its words: "the day's model budget or
the description's time ran out".

### S2 · The request, shared by the web app and MCP

A new service `EnrichAgain` (`EnrichAgain.ts`, a `Context.Service`) is built in each workspace's stack over that
workspace's `LakeStore`, `PipelineView`, data directory and models check. It has one operation, `ask(origin, fileId,
contentId)`, where `origin` is `web` or `mcp`.
- The route lives in its own `EnrichAgainRoutes.ts`, under `LocalOnly.layer`, registered in `Workspaces.ts` beside
  `ProcessingRoutes`. `ProcessingRoutes.ts` is not changed.
- The default workspace serves it at `POST /processing/enrich-again`; another workspace at
  `/w/<id>/processing/enrich-again`.
- The route needs `Content-Type: application/json`, else `415`. A browser then sends a preflight for a cross-origin page,
  which this server never grants, as `GraphRunRoutes.ts` says.
- Its body is at most 1 KiB and exactly `{ "fileId", "contentId" }`: `fileId` at most 64 characters, `contentId` of the
  form `sha256:` and 64 lowercase hex digits.

`ask` checks in this order. Each refusal is `{ "reason", "message" }`, the message in plain words for the person. Every
answer carries `Cache-Control: no-store` and `X-Operation-Id`.

| Step | Status | `reason` | Meaning of the message |
|---|---|---|---|
| 1 | 400 | `malformed_body`, `invalid_content_id` | what to send |
| 2 (MCP only) | 409 | `mcp_enrich_again_off` | agents may not start a description in this workspace. When the models check was read and the setting is off: its owner can turn it on in the models file. When no check has been read yet (the pipeline not started, or its check failed): the setting can't be known now, so it counts as off; try again once the pipeline is ready |
| 3 | 404 | `unknown_file` | no file with this ID in this workspace (no object, or an object that is not a file) |
| 4 | 409 | `file_trashed` | the file is in the trash (`fileInTrash` of `FileTrash.ts`) |
| 5 | 409 | `not_current` | this is not the file's current version; the page shows another |
| 6 | 503 | `pipeline_unavailable` | the pipeline is not ready; try again shortly (`view.availability` is not `ready`) |
| 7 | 409 | `digest_busy` | it is already being processed or asked; wait for that to end (the version's state is `queued`, `converting` or `enriching`, or it is running) |
| 8 | 409 | `not_allowed` (with `state` and `why`) | it is not enriched again: for a final version, its last enrichment neither failed nor hit the cap (not offered by S1); for any other version that is not final (`not_watched`, `unavailable`, `not_handed_over`, …), nothing is processing it and its state says why |
| 9 (MCP only) | 409 | `mcp_daily_limit` (with `limitUsd`, `spentUsd`) | today's limit for agents in this workspace is used up; it starts again tomorrow; nothing was started |
| 10 | — | — | `view.reprocess(contentId, "describe")`, once |

Steps 7 and 8 read `view.states([{ fileId, contentId }])` mapped by `processingOf`. The answers of step 10:
- Acknowledged: `202 { "contentId", "epoch", "acknowledged": true }`, where `epoch` is the new epoch, or `null` while
  the service has the request queued.
- Not acknowledged within the host's 20 s: `202 { "contentId", "epoch": null, "acknowledged": false }`, with a message
  that it was asked and that the state will show it. The queue's late answer gets its own reason, `not_acknowledged`
  (retryable), in place of today's `pipeline_unavailable` (`PipelineQueue.ts`; SPEC-031 amended). The request stays
  admitted and runs.
- `digest_busy` or `epoch_not_final` from the view: `409` with that reason and step 7's meaning.
- `base_unavailable`: `409`. The converted note to describe again is not kept: it is a note capped before this feature.
  Only a full processing could describe it, and that is not offered here.
- `model_not_configured`, `egress_not_allowed` or `speech_text_not_authorized`: `409`. Enrichment is not set up on this
  server, or not allowed for this file.
- `pipeline_unavailable` (the availability changed meanwhile): `503`.
- Any other code: `502`, with that code.

Once SPEC-112 A1 adds "forgotten" to `FileTrash.ts`, step 4 refuses a forgotten file with SPEC-112's reason
(`file_forgotten`) and status.

If the file gets a new version between steps 5 and 10, the description runs on the content that was asked for, which
is no longer current. This is accepted: the note of that content is described, and the new version is processed as
usual.

**Log** (server, function `EnrichAgain`):
- `ENRICH_AGAIN_ACCEPTED` (9): `operation_id`, `origin`, `file_id`, `digest`, `baseline`, `epoch` (or `-`),
  `acknowledged`, and for MCP `counted_usd` and `day_total_usd`.
- A failure inside the server, such as a ledger that cannot be opened or written, answers `500` with the reason
  `ledger_unavailable` (or `internal_error` for any other), and nothing is started.
- `ENRICH_AGAIN_REFUSED`: importance 9 for the refusals above, 10 for a 502 or a 500, with
  `error_class`. Fields: `operation_id`, `origin`, `file_id` and `digest` (`-` when not given or malformed), `reason`,
  `status`; `state` and `why` for `not_allowed`; `limit_usd` and `day_total_usd` for `mcp_daily_limit`.
- No file name, path or note text.
- The queue's `OFFER`, `SUBMITTED` and `OUTCOME` and the client's `RESTART_ACKNOWLEDGED` carry their own operation.
  They are joined to the request by `digest` and `baseline`.

### S3 · The MCP tool `enrich_again`, and its daily limit

**The setting.** Agents may start a description only in a workspace whose own `models.toml` turns it on. It is off when
the key is absent, so the repository holds nothing of any one instance. The job `harness_generate` takes two more
optional keys (`model_config.py`):
- `mcp_enrich_again`: a boolean, default `false`.
- `mcp_spend_per_day`: USD from 0.50 to 10, default 2.00. A value outside that range, or the key given without
  `mcp_enrich_again = true`, is `field_type_invalid`.
- The default of 2.00 is a default, not a figure the owner set for any instance.

`config check --json` carries both in that job's row: `mcp_enrich_again` (boolean) and `mcp_spend_per_day` (a number,
or `null` when off). Like `app_spend_cap`, they travel in the row whatever the job's state, so an `off` or
`not_configured` `harness_generate` still carries them; the tool is then on, and each accepted call ends as the
description's route decides (S2's `model_not_configured`).
- The server reads them from the check of the pipeline's last start, apart from the other codes, as it reads
  `app_spend_cap` (`ModelConfigCheck.ts`). It provides them to `EnrichAgain` through `Pipeline.ts`.
- A change takes effect at the pipeline's next start, as every edit of the file does.
- With no check read (the pipeline not started yet, or its check failed), the setting is off; the refusal says so
  without naming the models file as the cause (S2, step 2).
- The file belongs to the instance's owner: it must be owned by the user running the service and not writable by others
  (`config_file_unsafe`).
- The server logs `ENRICH_AGAIN_MCP_SETTING` (9: `enabled`, `limit_usd`) once at each check it reads.

**The count.** The day's spend for agents is a ledger, `enrich-again-mcp.sqlite3`, in the workspace's data directory. It
works like search's answer ledger (`spend.py`):
- The day is the server's local date at the reservation.
- Step 9 reserves USD 0.50 (the description's cap, the most one call can spend) in one `BEGIN IMMEDIATE` transaction
  that also reads the day's total. It refuses when the total plus 0.50 would pass the limit.
- A refusal at step 10 removes its row; `ENRICH_AGAIN_REFUSED` then carries `released_usd=0.5`. An accepted call keeps
  its 0.50 whatever the description later costs.
- The ledger never reads the real cost.
- It survives restarts. Deleting it starts the day's count again; that is the owner's own act.
- It stores only the day, the amount, the time and the operation ID.
- With the default, four calls a day are accepted.

**Clicks in the web app are not counted.** A click is a person's decision for that one run. The limit exists for runs
that no person asked for. Clicks stay
bounded by the description's cap and the ceiling of each start (see "Spend").

**The tool.** On the workspace's `/mcp`, with strict input `{ fileId, contentId }` and the hints `readOnly: false`,
`destructive: false`, `idempotent: false` and `openWorld: true`. Its description says:
- it starts one description of the file's current version from its stored base;
- it may spend up to USD 0.50, counted against the workspace's daily limit for agents;
- it is off unless the workspace's models file turns it on;
- it is accepted only when `processing` shows `enrichAgain: true`;
- the outcome is read with `processing`.

Its answer is `{ operationId, fileId, contentId, epoch, acknowledged }`. A refusal is an error result (`isError: true`)
whose text carries the operation ID and S2's `reason` and message.

`processing`'s `VersionAnswer` gains `enrichAgain` (boolean, optional, present only when true). `docs/mcp-schema.md`
documents the tool, the flag and the setting; `docs/models.example.toml` shows the two keys, commented out.

### S4 · The button in the Note panel

- `ProcessingAnswer` (`processingWords.ts`) decodes `enrichAgain`, and the panel's `ProcessingText` (`noteSource.ts`)
  carries it.
- The Note panel (`notePanel.tsx`) shows a button "Enrich again" in its head, beside the title, whenever the version it
  shows has `enrichAgain: true`, whether the note is shown or not. The panel always shows the file's current version.
- The button's tooltip says that a repeat may cost up to USD 0.50 and may end the same way. For a `ready` capped
  version of every kind but a recording (whose capped note stays current, SPEC-011) it also says:
  - the partial description is replaced by the plain base while the new one runs;
  - a repeat that fails leaves the plain base.

A click sends S2's request to `api("/processing/enrich-again")` (the page's workspace) with the panel's file and
content. The button cannot be pressed again while the request runs (at most 25 s, above the host's 20 s) and until the
version's next answer arrives. Then:
- **Accepted** (`acknowledged` true or false): the processing store asks about that version at once, and then as for any
  version in progress. This uses a new method of the store in `processing.ts`. The answer is no longer final, so the
  button goes. Until the service opens the new epoch (another description may be ahead of it in the one worker's
  queue), the version is `queued` and the panel says it waits to be enriched again, over the note that is current
  until then. Once the epoch opens, the panel shows the state's sentence: "Enriching; this is the note before
  enrichment." with the base. The new outcome and its words follow. The status sentences sit under the panel's head.
- **Refused:** a status line under the head shows the server's message. The button stays as the state says.
- **No answer within 25 s, or a network failure:** a status line says that the server did not answer and that the
  processing state will show whether the enrichment started.

The "Processing" column's files (`fileRows.tsx`, `processingColumn.tsx`) do not change. It gains no column, label or
tone; a version waiting for its accepted "Enrich again" reads "Queued" with the tooltip "Waiting to be enriched again."
from `processingWords.ts`.

### Spend and repeated clicks

- One accepted request starts at most one description on the Harness passes route. Its passes stop at the description's
  cap of USD 0.50 and within `MEMORY_OS_DSH_PILOT_CAP_USD`.
- That ceiling is counted in the service's memory. It starts again at every start of the service, and each workspace's
  child has its own. It bounds the spend between two starts of one workspace's service, not a day.
- A second request for the same content:
  - gets `digest_busy` while the version is `queued`, `converting` or `enriching` (step 7), or while the host still
    follows the first request (until its `OUTCOME`, at most 55 minutes);
  - joins the first in the service if it gets past both checks.
- The button is hidden whenever the version is not final.
- After the outcome, another click is another description. What bounds a person who keeps clicking is the description's
  cap per click and the ceiling of each start.
- Agents are bounded by S3's daily limit, which survives restarts, and by the same ceiling.
- A content held by several files has one note. Describing it again changes the note every holder shows.
- Describing a capped note again publishes the plain base at once, as the epoch's `note_written`. Search then indexes
  the base in place of the partial description until the new one lands. A repeat that fails leaves the base, and the
  paid partial description is gone. The owner chose this ("the plain base"), and the tooltip says it.

## Acceptance criteria

### AC-1 · The service describes a non-media item again from its stored base, with no conversion

- **Verified by:** pipeline tests with the Harness run replaced by the tests' fake. They use a Docling-converted DOCX
  and a text item whose description failed (`model_unreachable`), then send `again` with `step: describe`.
- **Passes when:**
  - The answer has `again.step: describe`. Today it is `422 step_not_supported`.
  - The feed shows `restarted` with `step: describe`, a convert unit `reused`, then a describe unit.
  - The describe step received the stored base. For the DOCX it also received the receipt of `base_epoch`, the earlier
    epoch.
  - The note is published, and `stages.describe` is `done`.
  - No conversion ran: no `CONVERT_ROUTE_SELECTED` for the new epoch.
  - With the fake failing, the base stays the current note and `describe.model` is absent.
  - Media's existing describe-only tests pass unchanged.
- **Trace:** `again QUEUED step=describe`, `take BASE_REUSED` with `base_epoch`, the describe unit's lines,
  `RESULT_COMMITTED`.

### AC-2 · A capped note keeps its base, and the base comes back for the next description

- **Verified by:** pipeline tests on:
  - a DOCX and a text item published `described_capped` by the fake, then `again describe`;
  - a store at schema 8 holding a non-media `described_capped` row;
  - a `full` again of a capped item.
- **Passes when:**
  - After the capped publication, `base_note` holds the base (its digest equals the provenance's `note_sha256`), and
    `RESULT_COMMITTED` has `base_kept=1`.
  - In the describe-only epoch, the current note is that base and `base_note` is empty.
  - The schema-8 row, once migrated, is refused `409 base_unavailable` with no new epoch.
  - The `full` again clears `base_note` and logs `BASE_DROPPED`.
  - A `described` publication keeps nothing.
  - Today the column does not exist.

### AC-3 · The service refuses in its order and joins a pending request

- **Verified by:** pipeline tests of `again describe` on:
  - an `unknown` item, with and without a restart pending;
  - an item that is not final;
  - an item whose conversion failed;
  - a text item under a service whose text route is not the Harness's;
  - an item whose authorization refuses `egress_not_allowed`;
  - an item with a request already pending.
- **Passes when:**
  - The refusals are `422 step_not_supported` (in both `unknown` cases), `409 epoch_not_final`, `409 base_unavailable`,
    `409 model_not_configured` and `409 egress_not_allowed`.
  - Each refusal opens no epoch and logs `again REFUSED` with its reason.
  - The pending case answers `JOINED`, and one epoch opens.

### AC-4 · The cap test setting reaches the capped path after one pass

- **Verified by:** pipeline tests of `parse_fault`, of `Door._inject`, and of the passes loop with the fake.
- **Passes when:**
  - `cap:<digest>:describe` is armed and logs `FAULT_ARMED mode=cap`.
  - `cap:<digest>:convert` refuses the start.
  - `_inject` does not fire at the unit's start.
  - That digest's description runs exactly one pass. It is published `described_capped`, or fails `description_cap`
    when the pass kept nothing. `FAULT_FIRED mode=cap` is logged after pass 1.
  - Another digest is unaffected.

### AC-5 · `enrichAgain` is offered exactly for S1's outcomes

- **Verified by:** tests of the processing state over every reason S1 names, final and not final, running and not.
- **Passes when:**
  - `enrichAgain: true` appears exactly on the final, not running `ready_base` versions with the listed failed reasons,
    and on final `ready / described_capped`.
  - It is absent on every other row, including each skipped reason, `section_map_invalid` and `ready / described`.

### AC-6 · The request acts only on the current version of a file of its own workspace, and only when offered

- **Verified by:** server tests of the route over a fake `PipelineView` and a Lake, and a test of two workspaces built
  as the server builds them.
- **Passes when:**
  - `text/plain` gets `415`, and malformed bodies get `400`.
  - An unknown file gets `404 unknown_file`; a file in the trash `409 file_trashed`; an older content
    `409 not_current`.
  - A pipeline that is not ready gets `503`.
  - An `enriching` version gets `409 digest_busy`. A final `ready / described` version, and a `not_watched` version
    (not final), each get `409 not_allowed` with its state and `why`.
  - In each of these cases `reprocess` is not called.
  - An offered version calls `reprocess(contentId, "describe")` once and gets `202` with `acknowledged: true`.
  - A late acknowledgement (`not_acknowledged`) gets `202` with `acknowledged: false`.
  - The view's `digest_busy`, `epoch_not_final`, `base_unavailable` and `model_not_configured` give `409` with that
    reason. An unknown code gives `502`.
  - A request to the second workspace naming the first workspace's file gets `404`, and neither workspace's view is
    called.
  - Every answer carries `X-Operation-Id` and `no-store`.
  - The log has one `ENRICH_AGAIN_ACCEPTED` or `ENRICH_AGAIN_REFUSED` per request, with no path or text.

### AC-7 · The host verifies a non-media describe-only epoch and records its outcome

- **Verified by:** host tests of describe-only epochs for a DOCX and a text item that end `described`,
  `described_capped` and `failed`.
- **Passes when:**
  - Each is `RESULT_VERIFIED`, with an `OUTCOME` of `ok: true` for the new epoch.
  - Its note is the base (failed) or the new note.
  - A describe-only epoch whose `note_written` is not the base is refused as today, and so is a failed one with
    `describe.model`.

### AC-8 · Agents discover `enrich_again`, and it acts only when turned on

- **Verified by:** server tests of the MCP endpoint: `tools/list`, calls and `processing`.
- **Passes when:**
  - The tool is listed with its hints and description.
  - With the setting off, a call is refused `mcp_enrich_again_off`, and neither the view nor the ledger is touched.
  - With it on, an offered version is accepted with `epoch` and `acknowledged`.
  - With it on and a ledger that cannot be written, a call is refused `ledger_unavailable` (the route's `500`), and
    `reprocess` is not called.
  - S2's refusals come back as error results with the same reasons and the operation ID.
  - An unknown field is `-32602`.
  - `processing` carries `enrichAgain: true` exactly where AC-5 says.

### AC-9 · The button is shown when offered, sends once, and says what happened

- **Verified by:** web tests of the note source, the Note panel and the processing store.
- **Passes when:**
  - The button is present exactly when the version's answer has `enrichAgain: true`.
  - Its tooltip carries S4's cost sentence, and for `ready / described_capped` also the two sentences about the base.
  - A click sends one `POST` to the workspace's `api` path, with the panel's file and content and
    `Content-Type: application/json`.
  - A second click before the next answer sends nothing.
  - On `202` the store asks about the version within one floor.
  - A `409` shows the server's message.
  - A request with no answer within 25 s shows the "did not answer" line.
  - The existing tests of the panel and the words pass unchanged.

### AC-10 · Live: failed and capped files enriched again in a real browser and over MCP, refusals, the limit and the wall between workspaces

- **Verified by:** an agent that did not write the change, on the stand of this line.
- **The stand:**
  - a new data directory and two workspaces: the default and one made through `POST /workspaces`;
  - invented files of the persona Dauren Alzhanov in a watched folder of the default workspace;
  - the Harness profile with the stand's Flash route on the synthetic layer;
  - the Docling route on (`MEMORY_OS_DOCLING_PYTHON` and `MEMORY_OS_DOCLING_TOKENIZER` set, `DOCLING_RUNTIME_CHECKED`
    in the log);
  - `MEMORY_OS_DSH_PILOT_CAP_USD=0.20` at every start;
  - in the default workspace's `models.toml`, `harness_generate` with `mcp_enrich_again = true` and
    `mcp_spend_per_day = 0.50`;
  - nothing set for MCP in the second workspace.
- **Spend:**
  - Each file has under 2 KB of text.
  - The estimate is USD 0.03 to 0.08, about seven passes.
  - The stand's `models.toml` has no `read_pages` job, so no picture or page is sent to a page model during
    conversion.
  - The worst case is USD 0.40: only starts 3 and 4 send anything, and each has the ceiling of 0.20.
  - The checker reads each workspace's `door.sqlite3` and the server's log itself, read-only.
- **Steps:**
  1. Start with `MEMORY_OS_FAULT=raise:<A>:describe`. Place A (a DOCX) and C (a picture with no text). A ends
     `ready_base` with an offered reason and no pass sent. C ends final with an outcome the button does not offer (in
     the live check of 2026-12-15 it ended `ready / described`: the Docling base of a blank picture holds the notice
     that the picture was not read, which is eligible text; three passes, USD 0.0064).
  2. Restart with `MEMORY_OS_FAULT=raise:<D>:describe`. Place D (a TXT). D ends `ready_base`. A and C are final and are
     not described again.
  3. Restart with `MEMORY_OS_FAULT=cap:<B>:describe`. Place B (a TXT). B ends `ready / described_capped` after one
     pass.
  4. Restart with no fault, then:
     - **MCP in the default workspace:**
       - `processing` shows `enrichAgain` on A, B and D only;
       - `enrich_again` on C is refused `not_allowed`;
       - `enrich_again` on D is accepted, with `epoch` a number or `null` (still queued in the service), and D is
         followed with `processing` until it is final;
       - while D runs, `enrich_again` on A is refused `mcp_daily_limit`, and A gets no epoch from it.
     - **MCP in the second workspace:** `enrich_again` naming A is refused `mcp_enrich_again_off`.
     - **In a real browser:**
       - A's file page shows the button. Click it; the panel moves to "Enriching", then shows the enriched note.
       - B's page shows the button with the capped tooltip. Click it; the panel shows the base while enriching, then
         the new note.
       - C's page shows no button.
       - While A's description runs, a second request for A from the page (a `fetch` to the same path) gets
         `409 digest_busy`.
       - A request to `/w/<second>/processing/enrich-again` with A's file and content gets `404 unknown_file`.
- **Passes when:**
  - A, B and D each have exactly one new epoch. Each opened with `restarted step=describe` and a convert unit
    `reused`, with no `CONVERT_ROUTE_SELECTED`.
  - B's `BASE_REUSED` has `base_note_sha256` equal to B's provenance `note_sha256` before the click.
  - A, B and D end `described`, with `RESULT_VERIFIED` and an `OUTCOME` of `ok: true` for the new epoch.
  - The ledger holds one row of 0.50 for D. The button's clicks on A and B added none.
  - C, the refused requests and the second workspace add no epoch anywhere. The second workspace's store has no item
    of A.
  - The summed `settled_usd` of every `HARNESS_PASSES_DECIDED` is at most 0.10.
  - If a description ends `model_budget`, the check stops and is reported as not run, not as passed.
- **Trace:** `ENRICH_AGAIN_MCP_SETTING`, `ENRICH_AGAIN_ACCEPTED` and `ENRICH_AGAIN_REFUSED`, `again QUEUED
  step=describe`, `BASE_REUSED`, the Harness pass lines, `RESULT_COMMITTED`, `RESULT_VERIFIED`, `OUTCOME`,
  `FAULT_FIRED`.

### AC-11 · The setting is read from the models file, and the ledger counts days across restarts

- **Verified by:** tests of `model_config.py` and `config check --json`; server tests of `EnrichAgain` over a temporary
  data directory.
- **Passes when:**
  - Without the keys, the row has `mcp_enrich_again: false` and `mcp_spend_per_day: null`.
  - With `mcp_enrich_again = true`, the row has 2.0; with `mcp_spend_per_day = 1.5`, it has 1.5.
  - 0.4, 11, `true`, or a limit given without the switch are refused `field_type_invalid`.
  - With a limit of 2.00, four calls are accepted and the fifth is refused `mcp_daily_limit`.
  - The service rebuilt over the same directory still refuses the fifth call that day. A call on the next day (a test
    clock) is accepted.
  - A call refused at step 10 leaves no row.
  - Calls from `web` write no row.

### AC-12 · The store migrates from 8 to 9 and from 9 as current

- **Verified by:** store and `migrate` tests over stores at schema 8, with media and non-media rows, and at 9.
- **Passes when:**
  - Schema 8 becomes 9, with every row unchanged and `base_note` empty, and logs `MIGRATION_FINISHED to_version=9`.
  - A store at 9 is current: `memory-os migrate` logs `MIGRATION_NOT_NEEDED` and exits 0, and `serve` opens it with no
    migration event.
  - A store above 9 is refused as today.

## Scope of change

- **May change:**
  - The service: its `again` path, store and describe step for describe-only epochs; the `cap` test setting; schema 9;
    the receipt readers' epoch; two keys of `harness_generate` in the models file.
  - The host: `ProcessingState.ts`; the new `EnrichAgain.ts`, `EnrichAgainRoutes.ts` and MCP tool and their
    registration; `processing`'s one field; the queue's late reason; the reading of the setting from the models check;
    the log vocabulary.
  - The web app: the words for `model_budget`, the flag's decoding, the Note panel's button and the processing store's
    recheck.
  - The docs and the amended specifications named above.
  - Visible effects the owner accepted: while a capped note is described again, search and every holder show the plain
    base; a repeat that fails leaves the base.
- **Must not change:**
  - a `full` again and every conversion;
  - media's describe-only epoch (SPEC-011);
  - how a description runs, what it may send, and its cap and ceiling;
  - the "Processing" column and its words, except `model_budget` and the tooltip of the waiting state (S4);
  - the shapes of existing routes and tools, except the new optional fields and the queue's `not_acknowledged`;
  - `ProcessingRoutes.ts` and `fileRows.tsx`, which this change does not touch.
- **Has to keep working:**
  - every existing describe-only (media) and `full` again test;
  - SPEC-031's `reprocess` and its status checks;
  - the trash rule of SPEC-094;
  - the host's verification of every other epoch;
  - migrations from every earlier schema;
  - the Models page, whose rows gain two fields it does not show.

**Coordination with "Forget file"** (SPEC-112: T-130, T-133 to T-139). This change touches neither
`ProcessingRoutes.ts` nor `fileRows.tsx`. The files both lines touch, to be exchanged before each slice:
- `door.py` `_take`: SPEC-112 rewrites how the head of the queue is taken; this change adds `BASE_REUSED` and
  `BASE_DROPPED` in the same block;
- `door_store.py`: schema 9 here, then 10 (the file names table) and 11 (SPEC-112), and `_restart`;
- `cli.py` `migrate`: tests only here;
- `PipelineProcess.ts` and `tests/fixtures/host_vocabulary.json`: new keys;
- `processing.ts`: a recheck here, `forgotten` there;
- `McpPipeline.ts`: one optional field of `VersionAnswer`, and its copy in `versionAnswer`;
- `Workspaces.ts`: one service and one route in the stack;
- `Mcp.ts`: one handler layer;
- `docs/mcp-schema.md`, `MAP.md` and the module's `AGENTS.md`.

The route asks `FileTrash.ts`'s file check, so SPEC-112's "forgotten" reaches it once A1 lands. SPEC-112's erase of a
pipeline item removes `base_note` with its row.

## Open questions

- [non-blocking] The ledger counts every accepted MCP call at USD 0.50, the most it can spend. It does not count the
  real cost: the host does not read a description's settled cost today. Counting the real cost would need that cost
  in the service's item answer.
- [non-blocking] Skipped descriptions after a setup fix (for example `model_not_configured` once the models file is
  fixed) are left to a later "enrich all again" decision. This button works one file at a time.
- [non-blocking] The estimate of the live check's spend is not measured: no per-pass cost on small files is recorded.
  The pass condition (at most USD 0.10 summed) and the per-start ceiling bound it.
- [non-blocking] The daily limit counts MCP calls only. The web route counts nothing, since a click is a person's
  decision; a program on the same machine that can reach the app can send the route's request itself and is not
  counted. A check of `Origin` or another header would not stop it. The owner's answer of 2026-12-15 (translated):
  "Name the limit": clicks stay outside the limit, and this is a known limit, as in "Forget file", lifted once the app
  has sign-in.
- [non-blocking] The host remembers an accepted "Enrich again" by the service's own facts: it ends when the request
  has a result or a refusal other than a lost reply, when the new epoch opens, when the service's row is final at the epoch of the ask
  after the service answered (the service dropped it), or when the pipeline child the request went to is gone. A watch
  that ends in a retryable way keeps it, since the service still holds the request. If the service never answers, the
  version reads "Waiting to be enriched again" until one of these happens; further asks are refused `digest_busy`
  meanwhile, so nothing more is spent.

## History

- 2026-12-15, reading 1 (an Opus Verifier): not ready, with 6 blocking and 10 non-blocking findings. All are resolved in
  this text:
  - **B1, the schema:** this specification takes 9, by the owner's word; the later specifications take 10 (the file names table) and 11 (SPEC-112) in their own records; the
    shared files are listed; AC-12 was added.
  - **B2, the route's order:** a version that is not final is answered `digest_busy` (step 7); `not_allowed` is for
    final versions only.
  - **B3, the client's limit:** it is now 25 s; a late acknowledgement is its own outcome (`not_acknowledged`, `202`
    with `acknowledged: false`); availability is checked before the state.
  - **B4, the live check:** each file is placed after the start that is meant to process it; the ceiling is per start
    (0.20), with a worst case of 0.40; the Docling variables are named.
  - **B5, the MCP accept path:** it is now in the live check (D), with the limit and the off refusal.
  - **B6, the `cap` fault:** it is specified (`_inject` ignores it, `fault_cap` is passed down to the loop, the loop
    stops after pass 1, `FAULT_FIRED` is logged then, and `AGENTS.md` is updated).
  - **N1, a smaller design:** not taken, by the owner's word (the full scope).
  - **N2:** `source_not_authorized` was dropped; `preflight` is not part of the pre-check.
  - **N3:** the check is named `fileInTrash`; "forgotten" gets `file_forgotten`.
  - **N4:** `BASE_DROPPED` was added; correlation is by `digest` and `baseline`; the MCP refusals carry the operation
    ID.
  - **N5:** the side effects are in "May change" and in the tooltip, and the owner chose "the plain base".
  - **N6:** `unknown` is refused before joining a pending request.
  - **N7:** the race is accepted, and the spec says so.
  - **N8:** the button is not hidden for old capped notes: hiding them needs a field across four files.
  - **N9:** the criteria name behaviour, not test files.
  - **N10:** the expected result of a repeat is in S1 and in the tooltip, and the ceiling's plain `described` is
    noted.
  - **The owner's MCP word:** the setting in the models file (off unless set, default USD 2.00 a day) and the ledger
    were added (S3, AC-11).
- 2026-12-15, reading 2 (an Opus Verifier): 1 blocking and 6 non-blocking findings, resolved in this text:
  - **R2-B1:** `digest_busy` only for `queued`, `converting`, `enriching` or running; any other version that is not
    final gets `not_allowed` with its state and `why` (S2 steps 7 and 8, "Spend", AC-6).
  - **R2-N1:** the version gate gains 8 as a version to migrate from; `MIGRATION_NOT_NEEDED` is `migrate`'s only (AC-12).
  - **R2-N3:** the live check's stand has no `read_pages` job.
  - **R2-N4:** facts about one instance and one person's setup removed; the general version kept.
  - **R2-N5:** the two keys travel whatever the job's state; with no check read the setting is off, and its refusal
    does not blame the models file.
  - **R2-N6:** AC-10's `epoch` may be `null`.
  - **R2-N7:** `500 ledger_unavailable`, and `released_usd` on a refusal after step 10.
  - R2-N2 (SPEC-112 still says schema 9) is a records action for the "Forget file" line, not a change here.
  - The schema order set afterwards by the product session and the "Forget file" line: 9 this specification, 10
    the file names table, 11 SPEC-112 (P1 "Schema 9", Coordination, the B1 line above).

- 2026-12-15, after the build's reviews and live check: S4 names the recording exception of the tooltip and the
  `queued` sentence while a request waits for the service's one worker (the live check saw the old capped note with no
  sentence for about 2 minutes); AC-10 step 1 records what C actually ends as; open questions gain the limit of the
  web route.

## Files to touch

- `apps/mdfy-pipeline/src/memory_os/door.py`: `again` and `_check_describe_only` for every kind; `cap` in `parse_fault`
  and `_inject`, and `fault_cap` passed to describe; the model kept only for media; `BASE_REUSED` and `BASE_DROPPED`.
- `apps/mdfy-pipeline/src/memory_os/door_store.py`: schema 9 with `base_note`; the non-media `reopen_for_description`;
  keeping the base, and clearing it in `_restart`.
- `apps/mdfy-pipeline/src/memory_os/door_steps.py`: describe from the current base with `base_epoch`; the text check
  accepts it; `fault_cap` passed on.
- `apps/mdfy-pipeline/src/memory_os/harness_enrich.py`: `run` passes `fault_cap` to the passes.
- `apps/mdfy-pipeline/src/memory_os/harness_passes.py`: stop after pass 1 under `fault_cap`, and `FAULT_FIRED`.
- `apps/mdfy-pipeline/src/memory_os/harness_structured.py`: read the receipt of `base_epoch`.
- `apps/mdfy-pipeline/src/memory_os/converters/docling_comparison.py` and `docling_image_trial.py`: receipt readers bound
  to `(base_epoch, unit)`.
- `apps/mdfy-pipeline/src/memory_os/model_config.py`: `mcp_enrich_again` and `mcp_spend_per_day` on `harness_generate`,
  and in the check's row.
- `apps/mdfy-pipeline/tests/` (door, store, describe, fault, passes, migration, `migrate` and models-file tests): AC-1 to
  AC-4, AC-11 and AC-12.
- `apps/mdfy-pipeline/tests/fixtures/host_vocabulary.json`: `BASE_REUSED`, `BASE_DROPPED`, `base_epoch`, `base_kept`,
  `mode=cap`.
- `apps/server/src/PipelineProcess.ts`: relay the new keys.
- `apps/server/src/PipelineQueue.ts`: the late acknowledgement answers `not_acknowledged`.
- `apps/server/src/ProcessingState.ts`: the `enrichAgain` flag.
- `apps/server/src/ModelConfigCheck.ts`: read the two keys of the `harness_generate` row.
- `apps/server/src/Pipeline.ts`: provide the setting from the latest check.
- `apps/server/src/EnrichAgain.ts` (new): the shared checks, the request, the ledger and its log.
- `apps/server/src/EnrichAgainRoutes.ts` (new): `POST /processing/enrich-again`.
- `apps/server/src/Workspaces.ts`: build the service and register the route in each stack.
- `apps/server/src/McpPipeline.ts`: `enrichAgain` on `VersionAnswer`.
- `apps/server/src/McpEnrichAgain.ts` (new): the `enrich_again` tool.
- `apps/server/src/Mcp.ts`: register the tool's handlers.
- `apps/server/src/*.test.ts`:
  - `ProcessingState.test.ts`, `EnrichAgainRoutes.test.ts` (new), `EnrichAgain.test.ts` (new) and
    `McpPipeline.test.ts`;
  - `PipelineDescribe.test.ts`, `PipelineQueue.test.ts`, `PipelineView.test.ts`, `WorkspacesWiring.test.ts`,
    `ModelConfigCheck` tests and `PipelineVocabulary.test.ts`;
  - together they cover AC-5 to AC-8 and AC-11.
- `apps/web/src/processingWords.ts`: decode `enrichAgain`, and the words for `model_budget`.
- `apps/web/src/noteSource.ts`: carry the flag to the panel.
- `apps/web/src/notePanel.tsx`: the button, its tooltip, its request and its status line.
- `apps/web/src/processing.ts`: the store's recheck of one version.
- `apps/web/src/noteSource.test.ts`, `processing.test.ts` and `processingWords.test.ts`: AC-9.
- `docs/models.example.toml`: the two keys, commented out.
- `docs/mcp-schema.md`: the tool, the flag and the setting.
- `docs/architecture.md`: the route, the service and the ledger.
- `apps/mdfy-pipeline/AGENTS.md`: `step: describe` for every kind; the `cap` mode in "Test setting"; the two keys in
  "The models file"; schema 9.
- `apps/mdfy-pipeline/docs/architecture/MAP.md`: `EnrichAgain.ts`, the kept base and the ledger.
- `apps/mdfy-pipeline/docs/specs/SPEC-011-*.md`, `SPEC-022-*.md`, `SPEC-031-*.md`, `SPEC-050-*.md`, `SPEC-061-*.md` and
  `SPEC-064-*.md`: an amendment note each.
- `apps/mdfy-pipeline/scenarios/SPEC-114-enrich-again.md` (new): AC-10's recorded scenario.

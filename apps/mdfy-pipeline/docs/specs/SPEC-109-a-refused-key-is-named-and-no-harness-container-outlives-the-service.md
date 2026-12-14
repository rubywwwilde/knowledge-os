---
id: SPEC-109
title: A refused model key is named as such, and no Harness container or volume outlives the service that made it
roadmap: R-04
status: ready
created: 2026-12-14
updated: 2026-12-14
---

Two defects the independent acceptance of revision `edc0298` found in the Harness describe route
(acceptance record `scenarios/acceptance-enrich-harness.md` on the acceptance branch): a key the provider
refuses ends the item `failed / model_answer_invalid` after 18 requests, and a hard kill of the service leaves the
running pass's broker container behind. Tasks [T-123](../../tasks/done/T-123-a-refused-key-is-reported-as-a-refused-key.md)
and [T-124](../../tasks/done/T-124-no-harness-container-outlives-the-service.md).

## The causes

1. **Key.** The broker (`harness_broker.py`) turns every upstream status other than 200, 403 and 429 into
   `denied reason=upstream permanent=false` and a 502 to the worker. A 401 is therefore a temporary upstream fault:
   the Harness retries it (6 requests a pass), the pass ends `no_output / harness_upstream`, the route runs all three
   passes, and the passes route ends every run without a description as `model_answer_invalid`
   (`harness_passes.run`, `HarnessFailure("model_answer_invalid", "harness_no_description")`), whatever stopped the
   passes.
2. **Containers.** The host starts each `docker run -i` client in a new session (`start_new_session=True`) and closes
   its stdin as soon as the control line or the prompt is written. When the service process dies without running its
   `finally` blocks (SIGKILL, a crash of the interpreter), nothing tells the broker: it serves the worker until its own
   deadline (up to 720 s), and the worker can go on sending model requests that no meter of the host books. The named
   volumes (`-input`, holding the source text, and `-socket`) are never removed, and no start of the service looks for
   what an earlier process left.

## What we build

### K · A refused key

- **K1 · The broker.** An upstream **401**, on every recipient (the OpenRouter pin included: a 401 is not a fault of
  the route), is written `denied reason=key_refused status=401 permanent=true` with `cause` read as for a 403 (E4 of
  SPEC-099), and latched exactly as `provider_refused` is: the worker gets 401 `key_refused` (`authentication_error`),
  and every later request of the attempt is refused the same way before its reservation, not forwarded, not charged.
  The 401 request itself settles at USD 0 on every route (the provider charges nothing for a refused key; on the pin
  a non-200 otherwise books the ceiling). This amends SPEC-099 E4's row "Upstream pin true … Unchanged" for status 401
  only; on the pin a 403 and a 429 stay `upstream` as before.
- **K2 · The worker.** `key_refused` joins `BROKER_CAUSES` and the latched causes: the first permanent `key_refused`
  row ends the attempt `harness_key_refused` whatever the worker's exit status.
- **K3 · The description.** `harness_key_refused` is an epoch stop: the description ends at once, no further pass,
  nothing published, `failed / model_key_refused`, `harness_reason=harness_key_refused`.
- **K4 · Upstream failures are not an invalid answer.** When no pass produced a description and every pass that ran
  ended without output for `harness_upstream` or `harness_upstream_stream`, and at least one pass ran, the description
  ends `failed / model_unreachable` (`harness_reason=harness_no_description`). An upstream fault (`upstream`,
  `upstream_stream`, `rate_limited`) followed in the same attempt by a finished answer (the broker's outcome row carries
  `complete`) is not what ended the attempt; a stream that broke mid-answer still is (its outcome row is a 200 with
  `complete: false`), and so is a ceiling or a refusal of the request (`budget`, `requests`, `tools`). Any other run without a description keeps
  `model_answer_invalid`. The worker maps a short `rate_limited` to `harness_upstream` too, so three rate-limited passes
  also end `model_unreachable` ("the model could not be reached"): intended, since in both cases the model's answer was
  never seen and trying again later is the remedy.
- **K5 · The host.** `model_key_refused` is a known reason of the host (`PipelineResult.ts`), and the web app says it
  in words ("the model provider did not accept the key") as a failed enrichment, like `model_refused`.

### C · Containers and volumes

- **C1 · The broker ends with its host.** The host keeps the broker client's stdin open after the control line and
  closes it only when the call ends. The broker reads its stdin after the control line and stops serving when it
  reaches end of file. When the service process dies in any way, the kernel closes that pipe, the Docker client
  passes the end of file to the container (measured: a `docker run -i` container whose client is killed gets end of
  file on its stdin and exits), and the broker exits; the worker then has no route to any model.
  The worker's stdin carries the prompt and is closed after it, so the worker gets no such signal: its `dsh` runs under
  `timeout -k 5 S`, where `S` (the variable `KOS_WORKER_SECONDS`) is the call's remaining seconds plus one, so the
  worker container ends by its own clock (at most `MAX_ATTEMPT_SECONDS` + 6 s) whether or not the service lives.
  The call's normal end is unchanged (the host removes the broker container, then drains it).
- **C2 · Everything a call creates is labelled.** Every container (`setup`, `broker`, worker) and both volumes of a
  Harness call carry two labels: `knowledge-os.harness.instance`, the first 16 hex digits of SHA-256 of the
  service's resolved instance directory (never the path), and `knowledge-os.harness.start`, a random 16-hex value
  made once per service process. The door sets both at its start (`harness_worker.configure_labels(instance)`); a
  caller without the door (the CLI, tests) sets none, and then its containers carry no label and no sweep runs.
- **C3 · The start sweeps what an earlier process left.** At each start, when `MEMORY_OS_DSH_PROFILE` is set, a
  background thread first verifies the sandbox exactly as a call does (`sandbox_checked`: the local Docker context and
  the pinned image; every `docker` child is pinned to that verified endpoint), then lists the containers and then the
  volumes with this instance's label and removes (`rm --force`, `volume rm --force`) each one whose start label is not
  this process's and whose name has the Harness form. Containers of another instance, of this process, and without the
  label are never touched. Each Docker command has the 4-second bound of the call's own cleanup (`_cleanup`). The
  service's start is never delayed or refused by the sweep.
- **C4 · The log.** `HARNESS_LEFTOVERS_SWEPT` (importance 8, function `start`) once per start with the profile:
  `containers`, `volumes` (removed), `failed` (removals and listings that did not succeed) and `reason`: `-`, the
  sandbox check's own code when it refuses (for example `context_not_local`, `image_missing`), or `docker_unavailable`
  when no `docker` command answered. No name, label value or path is logged. The keys are in the host's relay list.

## Acceptance criteria

### AC-1 · A 401 is latched and named

- **Verified by:** the broker unit tests with a scripted upstream; the worker and passes tests with broker rows.
- **Passes when:** a 401 gives one `denied reason=key_refused status=401 permanent=True` row, a 401 reply, an `outcome`
  row settled at 0, and the next request of the attempt is refused before any `request` row; on the OpenRouter pin too. The attempt ends
  `harness_key_refused` with exit status 0 or 1; the description ends `failed / model_key_refused` after one pass.
- **Trace:** `HARNESS_MODEL_REFUSED reason=key_refused permanent=true status=401`, `HARNESS_PASS_ENDED`,
  `HARNESS_NOT_PUBLISHED reason=model_key_refused harness_reason=harness_key_refused`.

### AC-2 · Three passes of upstream faults are not an invalid answer

- **Verified by:** a passes-route test whose three passes end `harness_upstream`.
- **Passes when:** the description ends `failed / model_unreachable`; a run whose passes end on an invalid proposal
  still ends `model_answer_invalid`.

### AC-3 · Live: a wrong key on the stand

- **Verified by:** the stand of this line (invented files, persona Dauren Alzhanov) with the Harness jobs' key
  replaced by a wrong value of the same form, one text file placed in the watched folder.
- **Passes when:** the file's row in the web app says the enrichment failed because the provider did not accept the
  key; `GET /v1/notes/{sha256}` says `describe` `failed / model_key_refused`; the log shows one upstream request
  answered 401 for the description (not 18); the key appears in no log line.

### AC-4 · The broker exits when its host's pipe closes

- **Verified by:** a test that starts `harness_broker.py generation` as a process with a test socket path, writes the
  control line, keeps stdin open, then closes it; and a test that the host's broker pipe keeps stdin open after the
  control line.
- **Passes when:** the broker serves while stdin is open and exits within 2 s of its end of file, well before its
  deadline. Without C1 it serves until the deadline.

### AC-5 · The start removes this instance's leftovers and nothing else

- **Verified by:** a test with a fake `docker` that lists containers and volumes of this instance (an earlier start
  and this one), of another instance, and unlabelled ones.
- **Passes when:** only this instance's items of another start are removed, containers before volumes; one
  `HARNESS_LEFTOVERS_SWEPT` line with the counts; with no `docker`, a refusing sandbox check's code (or
  `docker_unavailable`) and the start goes on;
  without the profile, no Docker command runs.

### AC-6 · Live: a hard kill leaves nothing behind

- **Verified by:** the stand with the Harness profile; a text file placed; while its first pass runs, the service
  process tree is killed with SIGKILL (the stand server stopped by the preview tool's stop, as the acceptance did,
  or the pipeline child killed); then `docker ps -a` and `docker volume ls` with this instance's label; then the stand
  started again.
- **Passes when:** within 30 s of the kill no broker container of the killed call runs, and the worker container ends
  by its own clock (at most `MAX_ATTEMPT_SECONDS` + 6 s); after the next start no container
  or volume with this instance's label and an earlier start label is left, and the log has
  `HARNESS_LEFTOVERS_SWEPT` with the counts; the file is described on the new start.

## Scope of change

- May change: `harness_broker.py`, `harness_worker.py`, `harness_passes.py`, `door.py` (start), the host's
  `PipelineResult.ts` and `PipelineProcess.ts` (the relay list), the web app's `processingWords.ts`, the module's host vocabulary fixture, tests, and the
  records (`AGENTS.md` paragraph on the passes route, this spec, tasks, decision, scenario).
- Must keep working: every E4 row of SPEC-099 other than the new 401 row; a normal stop (`SIGTERM`), which removes
  the run's containers as before; the graph module's own broker, which this spec does not change.

## Open questions

- [non-blocking] The graph module's Harness broker (`apps/graph`) is started the same way and is likely to have the
  same gap; it is a separate module and a separate task.
- [non-blocking] Containers and volumes made by a service before this change carry no label and are not swept; they
  end by their own deadline (containers) or stay (volumes) until removed by hand.

## Reading

Read on 2026-12-14 by a Verifier (Opus) against `3ca40fe`; corrected by 6 findings: the sweep's sandbox check and
its reason codes (C3, C4), the worker's own clock (C1, AC-6), the 4-second bound, the rate-limited case and the
one-pass minimum (K4), the 401's settlement and the SPEC-099 E4 amendment (K1), and how the labels reach `generate`
(C2).

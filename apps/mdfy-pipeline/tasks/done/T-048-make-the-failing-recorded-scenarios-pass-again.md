---
id: T-048
title: Make the failing recorded scenarios pass again
status: done
roadmap: R-05
created: 2026-11-24
updated: 2026-11-26
---

## Goal

Five recorded scenarios of this module failed when replayed on the published baseline `1659baf`, independently of the format converters' work: a recovery of watched text versions, two cases of the standalone HTTP service, an interrupted long recording and a failure case of the text acceptance. Each is diagnosed to its root cause and fixed in the product or, where the product is right and the scenario is stale, in the scenario, with the reason recorded.

## Acceptance criteria

- [x] `scenarios/check_text_host_versions.py --only recovery` passes.
- [x] `scenarios/check_http_service.py` case `one` passes.
- [x] `scenarios/check_http_service.py` case `three` passes.
- [x] `scenarios/check_watched_speech.py <recording> interrupt --after-core 72` passes.
- [x] `scenarios/check_text_acceptance.py --only failure` passes.
- [x] For each: the cause is written in the Work log, and a change of a scenario says why the product is right.

## Evidence

All five corrected commands returned success. The [reliability replay](#2026-11-26--reliability-replay) records each cause, the expected behavior from the relevant specification, and the independent checks of caller output, traces and stored state. The published change contains the four corrected drivers.

## Work log

- 2026-11-24 · Orchestrator. Opened from the format converters' session, whose Verifier found these five failures on the published base and confirmed they fail identically without its change. Not started: these sessions were wound down by the owner the same day. Which base they ran on is not recorded here; rerun each on the current `main` first, since T-040 since changed the store's statements and the host's start steps.

### 2026-11-26 · Reliability replay

Fetched `origin/main` and recorded `1659baf4694924ff320dfdf3001c8eba03508bbd` as the
base of `codex/t048-reliability`. All five commands failed on that base and passed after
driver corrections. The failures below follow from the documented behavior of the
current service and host. The patch changes four scenario drivers.

Run the commands from the module with locked dependencies installed, Python 3.14, Node
24 for the host, and a new `$WORK` outside version control for each invocation. The
drivers use fictional fixtures, independent loopback ports and clean data and blob
directories. For speech, generate `$FIXTURES` with
`.venv/bin/python -B scenarios/speech_fixtures.py "$FIXTURES"`, use the pinned Whisper
weights with `MEMORY_OS_WHISPER_MODEL` and set `MEMORY_OS_WHISPER_GPU=1` on the
accelerated stand. The interrupt replay uses the real text role configured by its
driver and the provider key in the process environment. The log paths below are
relative to the local evidence directory linked from the session report. The per-case
before and after command logs name the expanded arguments.

| Replay command | Baseline and cause | Corrected run | Command logs before and after |
|---|---|---|---|
| `.venv/bin/python -B scenarios/check_text_host_versions.py "$WORK" --only recovery` | Exit 1, timed out waiting for a failed watched outcome. [SPEC-021 B and C](../../docs/specs/SPEC-021-the-hand-off-loses-no-version-and-never-blocks-the-folder.md) suspend observation on child exit and re-offer current versions after the replacement starts. The host logged both suspensions and re-offers on the baseline. | Exit 0. Killed the worker with two acknowledged submissions and no receipt in the feed or SQLite. Both watched files finished in epoch 0 with one receipt each after automatic recovery. Host, Door and SQLite returned the same notes. A separate explicit digest-only recovery of an unreceipted blob still produces one unknown item without a note per [SPEC-007](../../docs/specs/SPEC-007-watched-text-and-markdown.md) and [SPEC-022](../../docs/specs/SPEC-022-connect-the-new-formats-to-the-watched-folder-directly.md). | `before-recovery/check_text_host_versions-recovery.log`, `after-verified/check_text_host_versions-recovery.log` |
| `.venv/bin/python -B scenarios/check_http_service.py "$WORK" --only one` | Exit 1. The barrier held the new PDF describe unit as well as conversion, so the positive wait returned a non-final item. Releasing both units exposed the old SQL audit. It classified five schema ALTER statements as unexpected and used counts that predated attempt rows and the new description unit. | Exit 0, AC-1. [SPEC-031 A and AC-2](../../docs/specs/SPEC-031-a-status-screen-sees-every-item-queue-and-log.md) require the describe skip and schema 6. The driver releases both starts and checks startup statements separately from the exact runtime writes. The original-file and database-only write checks still run. | `before/check_http_service-one.log`, `http/boundary-one.log`, `after-final/check_http_service-one.log` |
| `.venv/bin/python -B scenarios/check_http_service.py "$WORK" --only three` | Exit 1 at the same PDF describe barrier. After release, the queued `again` reply included the effective `step`, missing from the expected object. | Exit 0, AC-3. [SPEC-011](../../docs/specs/SPEC-011-readable-timed-speech-guide.md) requires the effective `step: "full"` by default. The driver checks both the queued and completed envelopes, crash recovery in the same epoch, preservation of the prior note and prompt shutdown during a positive wait. | `before/check_http_service-three.log`, `http/boundary-three.log`, `after-final/check_http_service-three.log` |
| `.venv/bin/python -B scenarios/check_watched_speech.py "$WORK" "$FIXTURES/survey.wav" interrupt --after-core 72` | Exit 1. The replacement was ready and had already attached an observer to the durable epoch. The redundant explicit recover returned `digest_busy`, as required by [SPEC-021 A and C](../../docs/specs/SPEC-021-the-hand-off-loses-no-version-and-never-blocks-the-folder.md). | Exit 0. The observed result retained the item ID and epoch 0, restored 83 of 148 cores in a new unit and finished conversion and real-model description. The driver compared the final Markdown to the host and SQLite, then verified empty staging. Four observed descendants of the killed worker exited. The timeline oracle matched all 16 cues under [SPEC-010 AC-2](../../docs/specs/SPEC-010-watched-speech-to-timed-markdown.md). | `before/check_watched_speech-72.log`, `after/check_watched_speech-72.log`, `related/speech-oracle.log` |
| `.venv/bin/python -B scenarios/check_text_acceptance.py "$WORK" --only failure` | Exit 1 at fixture 5. The provider stub had only one invalid answer. [SPEC-017](../../docs/specs/SPEC-017-absorb-a-rejected-discovery-answer.md) retries the single candidate once, and the exhausted stub raised `StopIteration` and reset the connection. The resulting reason was `model_unreachable`. Fixture 6 had the same incomplete plan. | Exit 0. Both fixtures provide two invalid replies, exercise the intended `section_map_invalid` result and keep the exact base note. The remaining refusal, budget, size, recovery and reprocess probes ran. | `before/check_text_acceptance-failure.log`, `text-failure/iteration-1/check_text_acceptance-failure.log` |

Related checks passed. The full command `.venv/bin/python -B scenarios/check_http_service.py "$WORK"`
passed (`http/final.log`), as did a separate `--only two` replay
(`after-final/check_http_service-two.log`).
Watched text `versions`, `intake` and `legacy` passed. The related `intake` replay
first exposed a stale 404 assertion for the original digest when bytes were replaced
before the host POST. [SPEC-022](../../docs/specs/SPEC-022-connect-the-new-formats-to-the-watched-folder-directly.md)
defers document digest verification until worker take-in, so both replacement probes now
check the queued acknowledgment, the 409 refusal under the original digest, and the
absence of both receipts in SQLite. The command logs are `after/check_text_host_versions-versions.log`
and `after-final/check_text_host_versions-{intake,legacy}.log`. Speech `corrupt`
invalidated the altered row, recomputed the base with the same digest as the interrupt
run's conversion note and left staging empty (`related/check_watched_speech-72.log`).
The default sandbox denied loopback bind and writes to the shared uv cache. The corrected
runs used approved local execution with locked dependencies and isolated data. One setup
attempt passed a directory beneath a Git root to the watched text driver. The clean baseline
replay used a new directory outside all Git roots as the driver requires. The raw host
traces are saved at `before-recovery/watched-text-host.stderr` and
`after-verified/watched-text-host.stderr`.

A read-only independent Verifier (GPT-6.2 Astra) accepted the five replay results.
The Verifier reran the full HTTP driver, text recovery and text failure, then ran the
speech timing oracle and compared the host output, event feed and read-only SQLite to
the export. See `independent/http.log`, `independent/recovery-final.log`,
`independent/failure.log`, `independent/state-checks.json`,
`independent/speech-oracle.json` and `independent/speech-state.json`. The branch holds
the working patch and this journal for integration review.

`uv run --locked pytest -q` reported 2,605 passed, 2 skipped and 1 deselected in
`related/pytest.log`. After that summary, zsh rejected the wrapper's assignment to its
read-only `status` variable, so the wrapper could not append a separate exit line.
`git diff --check` passed. `python3 methodology/gm.py check .` reported zero errors and
two existing notes.

- 2026-11-26 · Publication and reconciliation. The four corrected scenario drivers were published in `origin/main` as [`0a9bb65`](https://github.com/rubywwwilde/knowledge-os/commit/0a9bb655a7289630eff3916fbb2fcb357eefc38d). The archived independent acceptance and recorded causes support all six criteria. The corrected replays used `1659baf` with the driver patch applied. The later published revision [`0c56327`](https://github.com/rubywwwilde/knowledge-os/commit/0c56327cebe12b643b3cfb45d17c9ea62aecaa98) includes that commit and passed [GitHub Actions CI](https://github.com/rubywwwilde/knowledge-os/actions/runs/45857627435) on its first attempt.

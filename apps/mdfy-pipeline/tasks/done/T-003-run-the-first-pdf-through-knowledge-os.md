---
id: T-003
title: Run the first PDF through Knowledge OS
status: done
roadmap: R-01
spec: SPEC-001
created: 2026-11-20
updated: 2026-11-20
---

## Goal

Connect the host version path and the bundled Python service. Verify that a caller in the running host receives Markdown from a real watched PDF version and that the child shuts down with the host.

## Acceptance criteria

- [x] AC-2 of [the first PDF specification](../../docs/specs/SPEC-001-first-pdf-from-the-host.md). At milestone close, cite T-002's independent evidence for the [standalone HTTP service](../../docs/specs/SPEC-002-observe-and-restart-a-pdf-over-http.md) at the revision used by the host. Recheck affected behavior if integration changed it.
- [x] AC-3 of [the first PDF specification](../../docs/specs/SPEC-001-first-pdf-from-the-host.md). Accept this milestone criterion when the five checks in the [host integration specification](../../docs/specs/SPEC-003-run-the-pipeline-from-knowledge-os.md) pass:
  - [x] SPEC-003/AC-1 — start and stop the owned service through the normal host command.
  - [x] SPEC-003/AC-2 — submit two watched versions and verify the Markdown for each one.
  - [x] SPEC-003/AC-3 — explicitly reprocess the first version after both have been consumed.
  - [x] SPEC-003/AC-4 — preserve registration and host availability on failure or queue saturation.
  - [x] SPEC-003/AC-5 — recover confirmed lost requests through the production client.

## Plan

Begin after independent acceptance of T-002. Connect startup and the watched-file registration path. Use the host client to observe each submitted version and consume its verified response. Run the five scenarios against an isolated host and real child process, retaining correlated logs and independent Lake, blob and event readbacks.

## Evidence

Independent acceptance passed on 2026-11-20 on the integrated working tree based on `197aabd`. The [host acceptance scenario](../../scenarios/T-003-run-the-first-pdf-through-knowledge-os.md) records reproducible commands, actual process and correlation identifiers, the application replies and independently read Lake, blob and pipeline state.

- SPEC-001/AC-2 uses the [accepted standalone T-002 service](../done/T-002-observe-and-restart-one-pdf-over-http.md). The host integration probe used that service through the actual bundled command.
- SPEC-003/AC-1 passed ordinary and conflicting startup, host availability without the child, and graceful active-request shutdown.
- SPEC-003/AC-2 and AC-3 passed two exact versions under one Lake file ID, second submission while the first conversion was held, archived source preservation, and explicit reprocessing of the first in a fresh epoch. The tested no-op branches made no offers.
- SPEC-003/AC-4 passed digest mismatch, malformed PDF, subsequent successful work, saturated watch suspension and resume, and retryable results after child SIGKILL. The verifier independently reconstructed one success and one failure from the correlated host and child traces.
- SPEC-003/AC-5 passed confirmation and recovery of the two lost RAM-only requests through the production client. The restored host replayed neither earlier registration. It recovered only after lookup and preserved the old result and version history.

Root `pnpm check` and `pnpm test` passed. The latter reported 166 server, 116 Lake, 28 web unit and 57 browser tests.

## Work log

- 2026-11-20 — Orchestrator: Closes R-01 only after the host round trip passes. No code or acceptance evidence yet.
- 2026-11-20 — Linked the milestone's service criterion to the evidence T-002 will produce. The new work in this task remains the host round trip.
- 2026-11-20 — Detailed the host round trip in SPEC-003 and mapped its acceptance checks to the milestone. T-002 remains the implementation prerequisite.
- 2026-11-20 — Entered development after independent acceptance of all three service criteria.
- 2026-11-20 — Implemented exact watch registration outcomes, bounded host admission, and scoped Python startup and shutdown. A developer smoke probe authenticated the real worker, distinguished its PID from uv, and checked that both processes and the listener stopped. Full host verification is pending.
- 2026-11-20 — Developer verification through root `pnpm start`: registered an extensionless fictional PDF through `POST /folders`, compared the downloaded blob with the original bytes, and matched the production result to the expected Markdown body digest. The host trace connected the child reader and conversion operation. SIGTERM stopped both uv and Python and removed the child listener. Targeted tests covered the guarded Record and NewVersion no-ops and rejection of unsafe launcher log lines. Independent acceptance remains pending.
  Deviations: none.

- 2026-11-20 — Verifier: Accepted SPEC-003/AC-1 through AC-5 after independently driving root startup and comparing real host and service answers with logs, Lake events, archived source bytes and the service feed. The active transport failure retryability defect was reproduced, repaired and rerun. Linked the standalone service evidence for SPEC-001/AC-2.
- 2026-11-20 — Orchestrator: closed the host task after independent acceptance. Updated the prerequisite link in SPEC-003 to point to the completed service evidence.

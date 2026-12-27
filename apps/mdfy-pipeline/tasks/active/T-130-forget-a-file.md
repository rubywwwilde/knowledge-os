---
id: T-130
title: Forget a file, part A1 - the server plans a forget and no path serves or makes again what it erases
status: active
roadmap: R-05
spec: SPEC-112
created: 2026-12-15
updated: 2026-12-15
---

## Goal

A file removed from its watched folder is only marked gone: its blob, its note, the search index's passages, words and
vectors, and the graph's facts and drafts all stay, and a search over all versions still returns its text. The owner
decided on 2026-12-15 ([Q-067](../../docs/archive/OWNER.md#q-067--decision--closed--what-removing-a-watched-file-erases)) that "gone"
stays history and a separate, confirmed, irreversible "Forget file" erases what was made of the file's bytes that no one
else holds, then cleans the stores. [SPEC-112](../../docs/specs/SPEC-112-forget-a-file.md) specifies it in parts: this
task is part A1, the server's plan of a forget, its record, and the read paths that from the first step serve nothing of
an erased content and make nothing of it again. The steps are T-133, the stores T-134 to T-136, the sweep of every store
T-137, and the person's way in, the web app and MCP, T-138; the graph's Lake objects go to the trash in T-139. The build
is held by the owner's freeze of new functions of 2026-12-15 until the volume run (one run of the pipeline over hundreds
of files), which starts now that T-117 is on `main`; the owner lifts the hold; the parts T-130 and T-133 to T-139 wait
for it. A1 touches `Search.ts` and `GraphInbox.ts`, which the parallel lines also change.

## Acceptance criteria

- [ ] AC-1 · The plan erases a content only when no other file holds it, over every version this machine knows
- [ ] AC-2 · A watched file still in its folder is refused, the others can be forgotten, and only the operation or the
  armed test route starts a forget
- [ ] AC-4 · From step 1 on, no path serves what was made of an erased content, and none fails on its missing blob
- [ ] AC-5 · Nothing on this machine makes an erased content again

## Evidence

## Work log

- 2026-12-15, Orchestrator: recon on a stand with no model spend and in the code and records (the shared notes'
  `T-130-recon.md`): nothing derived is erased today, as the records ask. Owner's answer recorded as Q-067. SPEC-112
  and DEC-100 assigned to the Architect (Opus).
- 2026-12-15, Orchestrator: SPEC-112 marked `ready` after three Verifier readings (Opus). The owner's answers to the
  graph part of its open question 1 and to question 2 recorded as Q-068; the rest of question 1 stays open, and
  questions 3 to 8 stand as known limits. SPEC-112 edited after reading 3 to record them (its "Edits after reading 3"),
  read by the records' two reviewers; a Verifier reads Part B's new text before T-138 starts. Split into T-130 (A1) and
  T-133 to T-138; the graph's Lake objects go to the trash in T-139. Stopping point: the build waits for lines 1 and 2
  on `main`.
- 2026-12-15, Orchestrator: the owner froze new functions until the volume run (the owner's decision of
  2026-12-15, "Freeze after current"); this task and T-133 to T-139 wait for it, though the parallel lines they
  waited for are on `main`. Stopping point: held by the freeze.

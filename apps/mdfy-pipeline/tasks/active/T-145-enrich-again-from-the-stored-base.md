---
id: T-145
title: A failed or capped Enrich can be run again from the stored base, from the Note panel and over MCP
status: active
roadmap: R-05
spec: SPEC-114
created: 2026-12-15
updated: 2026-12-15
---

## Goal

The owner's decision of 2026-12-15 (translated): "Yes, build it". A person sees an "Enrich again" button in the Note
panel when Enrich ended in failure or hit its spend cap; a click repeats only the description from the stored base,
with no new conversion. Agents get the same operation over MCP, off by default and under a daily spend limit per
workspace. What is built and how it is accepted: [SPEC-114](../../docs/specs/SPEC-114-enrich-again-from-the-stored-base.md).

## Acceptance criteria

- [ ] AC-1: the service describes a non-media item again from its stored base, with no conversion
- [ ] AC-2: a capped note keeps its base, and the base comes back for the next description
- [ ] AC-3: the service refuses in its order and joins a pending request
- [ ] AC-4: the cap test setting reaches the capped path after one pass
- [ ] AC-5: `enrichAgain` is offered exactly for the outcomes SPEC-114 lists
- [ ] AC-6: the request acts only on the current version of a file of its own workspace, and only when offered
- [ ] AC-7: the host verifies a non-media describe-only epoch and records its outcome
- [ ] AC-8: agents discover `enrich_again`, and it acts only when turned on
- [ ] AC-9: the button is shown when offered, sends once, and says what happened
- [ ] AC-10: live, in a real browser and over MCP on invented data, with the spend recorded
- [ ] AC-11: the setting is read from the models file, and the ledger counts days across restarts
- [ ] AC-12: the store migrates from 8 to 9 and opens 9 as current
- [ ] Two reviews (Opus and Sonnet) pass; `pnpm check`, `pnpm test` and the pipeline's tests pass

## Evidence

## Work log

- 2026-12-15: SPEC-114 written by an Architect (Opus), read three times by a Verifier (Opus), set `ready`. Owner's
  answers recorded in it: the plain base is shown while a capped note is described again; MCP stays, off by default,
  with a daily limit per workspace whose default is USD 2; full scope. Schema order agreed with the other lines: 9 this
  task, 10 the table of file names, 11 "Forget file". Build not started.

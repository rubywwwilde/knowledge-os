---
id: T-138
title: A person forgets a file in the web app and answers an agent's request
status: backlog
roadmap: R-05
spec: SPEC-112
created: 2026-12-15
updated: 2026-12-15
---

## Goal

Part B of [SPEC-112](../../docs/specs/SPEC-112-forget-a-file.md): the file's page offers "Forget file" with a confirm
step; an agent over MCP can only file a request (`forget_file`), which a person confirms or declines in the web app. The
request page names the limit the owner accepted in
[Q-068](../../docs/archive/OWNER.md#q-068--decision--closed--what-a-forget-leaves-in-the-lake-and-who-confirms-it): the app has no
sign-in yet, so a program with a shell on this computer could confirm. Starts once T-137 is accepted. Before it starts,
a Verifier reads SPEC-112's Part B text changed after reading 3 (its "Edits after reading 3"). The build is held by the
owner's freeze of new functions of 2026-12-15 until the volume run (one run of the pipeline over hundreds of files),
which starts now that T-117 is on `main`; the owner lifts the hold.

## Acceptance criteria

- [ ] AC-13 · Over MCP an agent can only ask, and asking erases nothing
- [ ] AC-14 · The person confirms or declines through the app's routes, and a stale plan or request is refused
- [ ] AC-15 · The web app says what a forgotten file is
- [ ] AC-16 · In the web app, a person forgets a file on its page and answers an agent's request

## Evidence

## Work log

- 2026-12-15, Orchestrator: cut from SPEC-112 (ready after three Verifier readings) at the product session's word.

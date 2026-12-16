# galaxica-m

Keep five answers recoverable from [project records](02-artifacts.md) without chat.

- **Goal** — What matters now, to whom and why? See vision, [roadmap](02-artifacts.md#docsroadmapmd), decisions and agreed criteria.
- **State** — What works where, and what is uncertain? Check STATE, the map and actual behaviour.
- **Authority** — Who may do what, where and until when? Check the [latest grant](05-owner.md) in `OWNER.md`, project instructions and assignment.
- **Work** — Who owns each open commitment, what blocks it and what comes next? See active tasks, [deferred work](03-workflows.md#deferred-work), specifications, work logs and STATE.
- **Evidence** — What did independent checks establish under which conditions? See task Evidence, scenarios and how to recheck.

## Starting a session

1. Read `AGENTS.md`, this file, `docs/STATE.md` and every file in `tasks/active/`, in order.
   Before touching code, read the [map](09-orientation.md) at `docs/architecture/MAP.md`.
2. Compare records with `git status`, `git log -10` and a run of the project's tests.
3. Run `python3 methodology/gm.py check .` and address errors and notes.
   Act on answered requests in `OWNER.md`, record results and close each entry.
4. Resolve discrepancies before work under [principle 3](01-principles.md).

## From outcome to evidence

Choose an authorised step that closes an important gap, unblocks work or
supplies missing evidence. Inspect an unverified capability before rebuilding it.
Stop unrelated work and refocus on the goal. Raise [material objections](05-owner.md)
before dependent work. For actions costly to repeat, plan how to
[check the effect after interruption](03-workflows.md#recovering-after-interruption)
before dispatch.

The Orchestrator [assigns work](03-workflows.md) to [separate agents](04-roles.md).
The Architect investigates before drafting a [behaviour specification](08-specification.md).
A Verifier must mark it `ready` before implementation. The Implementer builds
[logging](07-ldd.md) and [Model Context Protocol (MCP) access](10-verification.md#the-agent-interface)
alongside native backend and frontend workflows. An independent Verifier checks
[actual behaviour](10-verification.md) through each interface separately, using
correlated logs, independently read state and real model calls where applicable.

## Ending a session

1. In each touched task append the date, role and stopping point to the
   [Work log](02-artifacts.md#tasks). Refresh `updated`. No recap needed.
2. Move tasks with every criterion accepted and evidenced to `tasks/done/`.
   Set `status` to `done`.
3. Record lasting choices in `docs/decisions/`, design changes in the map,
   pitfalls in `docs/LESSONS.md` and owner requests in `OWNER.md`.
4. Rewrite `docs/STATE.md` with current facts and the next permitted step.
5. Run `python3 methodology/gm.py check .` with no errors.
6. Commit with task identifiers in the message.

## Reference

[Templates](templates/) · [Version](VERSION) · [Update copies only via `gm.py sync`](06-adoption.md)
· [Local MCP tools](06-adoption.md#local-mcp-tools)

Optional skills for [record reconciliation and Python inventory](skills/galaxica-m-drift-sync/SKILL.md)
and [versioned handoff on request](skills/galaxica-m-context-compression/SKILL.md)
ship with the copy. For local discovery install each chosen folder intact
in the environment's skills directory.

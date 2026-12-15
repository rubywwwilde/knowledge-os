# Roles

The Orchestrator launches distinct agents for architecture, implementation
and verification. Each agent holds one role. If the environment cannot
launch agents, use separate sessions, one role each.

| Role | Responsibility | Limit |
|---|---|---|
| Orchestrator | Creates, orders and moves tasks. Assigns work, checks results and conducts [drift audits](03-workflows.md#drift-audit). Writes AGENTS, OWNER, STATE and roadmap. May draft the owner's vision. Records [owner acceptance](03-workflows.md#acceptance-by-the-owner) and returns a [changed specification](08-specification.md#changing-a-ready-specification) to draft when required. | Writes no specification text or product code and makes no acceptance verdict. |
| Architect | [Investigates intent, code and options](08-specification.md#before-writing), writes the specification and related decisions and answers review findings. | Cannot implement the specification or mark it ready. |
| Implementer | Builds the task, including code, tests, affected map entries and the work log. | Cannot tick criteria or close own work. |
| Verifier | Reviews the draft and sets it ready. [Checks the result independently](10-verification.md), records scenarios and Evidence and ticks accepted criteria. | Cannot repair findings or have seen the Implementer's session. |

Any agent may append to `docs/LESSONS.md`.

## Handing out work

Give each agent the task, required outcome, exact writable paths and what
to read first. Make the assignment usable without prior conversation.
Agents report owner needs to the Orchestrator for entry in `OWNER.md`.

The Orchestrator inspects the returned task file and actual tree changes
without having to supervise every step.
`git status` shows most changes. To include ignored paths, compare
[snapshots](06-adoption.md) from before and after the assignment. Investigate
unexpected writes. Never silently revert them. Another session may be active
in the same tree.

## Parallel work

Keep concurrent writes on disjoint paths except for append-only logs.
The Orchestrator updates shared documents after agents return.

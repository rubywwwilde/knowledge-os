# Workflows

Follow the [session checks](README.md) and [role boundaries](04-roles.md).
Within [owner checkpoints](05-owner.md), the agent environment chooses models,
tools, launchers, task breakdown, scheduling, waits, search and coordination.
Prefer native planning and delegation. Scale work to risk, uncertainty,
reversibility and cost. Drop optional work that cannot inform a decision,
address risk or supply missing proof. Routine delivery needs no process
measurements or reader studies.

## From vision to tasks

1. The Orchestrator can draft the vision from the owner's words. For software,
   include agents as users and what they need to do. Seek approval in `OWNER.md`.
2. The Orchestrator proposes outcomes in Now, Next and Later, including agent
   use through MCP from the first product outcome. The owner approves the roadmap.
3. For a behaviour change in Now, the Architect [investigates](08-specification.md#before-writing)
   and drafts a specification. A Verifier reviews it once and sets it `ready`
   after blocking findings are resolved. Refer [reserved choices](08-specification.md#from-draft-to-ready)
   and work beyond the approved scope to the owner.
4. The Orchestrator divides ready work into tasks small enough to complete and
   accept in one session. Behaviour-preserving work may omit a specification.

## Executing a task

1. The Orchestrator moves authorised work in Now to `tasks/active/` and
   [assigns it](04-roles.md#handing-out-work). Split oversized tasks.
2. The Implementer handles all code changes within assigned paths, following
   the task and any [ready specification](08-specification.md#from-specification-to-code).
   [Log running code](07-ldd.md) and build, use and ship
   [MCP access](10-verification.md#the-agent-interface) with each capability.
3. The independent Verifier applies the [acceptance rules](10-verification.md)
   to every criterion. For features and fixes exercise MCP and each affected
   native interface separately.
4. Return rejections with reproduction steps. The Implementer traces the
   cause in the log and submits the fix for [retesting](10-verification.md#the-pass).
   After two unsuccessful rounds assign another Implementer. Open and
   log a separate task for causes outside scope.
5. The Orchestrator keeps [nonblocking findings](#deferred-work) in their
   existing backlog tasks and groups new ones in one standing backlog task
   per roadmap item. After acceptance check the map, decisions and lessons
   and move the accepted task to `tasks/done/`.

Before dependent work or handoff, [record](02-artifacts.md) material changes
to decisions, commitments, blockers or results. Identify who acts next and
what they may do. Refresh STATE when the position or next step changes.

## Deferred work

In the backlog task, record or link why each finding can wait and which
roadmap item or code change should prompt review. Deferring a finding
leaves the backlog task open.

At review, check what still matters and reconcile obsolete criteria with
[current requirements](01-principles.md#3-a-document-is-checked-against-reality).
Never mark unperformed work as passed. The trigger grants no authority.
After [delivery](02-artifacts.md#docsroadmapmd), resume only under an
authorised Now item with a link back to the original item, or obtain
owner approval to reopen it and work within the [current grant](05-owner.md).

## Recovering after interruption

For actions costly to repeat, decide how to recognise the effect.
Save any intent or operation identifier needed for recovery in the existing
record **before dispatch**. After a lost reply, check a receipt or actual
state attributable to that operation. If a receipt ties a creation request
to a committed ID, inspect that record. Intent or a matching title alone
cannot prove success.

Preserve failures before retrying. Weigh the costs and risks of repetition,
omission and delay. Avoid duplicating confirmed effects. Retry only when safe
and authorised. If unresolved, record the unknown effect and how to recheck
it. Refer choices beyond the current grant to the [owner](05-owner.md)
and continue independent work.

## Acceptance by the owner

For criteria requiring human judgement, first verify and record everything
agents can establish. The Verifier prepares a scenario. The Orchestrator
[requests acceptance](05-owner.md) and marks the active task `blocked_by`.
The owner runs the scenario. On “Accepted” the Orchestrator ticks the criterion
and cites the request in Evidence. Track remarks as defects or new tasks.

## Deployment

Keep deployment and rollback steps in `docs/runbooks/`. Completion requires a
successful live check on the target, including ordinary MCP access for changed
workflows within authority. Update task Evidence and STATE. For deployed changes
held back by flags give each flag's state in every environment in STATE.

## Drift audit

Audit after every five closed tasks, before approving a new roadmap and
after a serious discrepancy at session start. Use a dedicated Orchestrator
session, preferably with an agent new to recent work. Run what STATE says
works, check the map against code and look for Now items without tasks,
stale tasks and obsolete owner requests. Correct descriptions, open a task
for each breakage and set `audited` in STATE.

## Lessons

Append pitfalls and useful techniques to `docs/LESSONS.md` in the same
session. For missing, obstructive or disproportionately costly rules also
open a task in the methodology repository. Change rules there and
[update project copies](06-adoption.md).

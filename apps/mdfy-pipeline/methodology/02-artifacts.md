# Project documents

## Who writes what

| Record | Purpose | Writer |
|---|---|---|
| `AGENTS.md` | Commands, logs, interfaces and constraints | Orchestrator |
| `OWNER.md` | Requests, grants and answers | Orchestrator records requests and conversational answers. The owner may answer directly. |
| `docs/VISION.md` | Purpose, users and limits | Owner, optionally drafted by Orchestrator |
| `docs/ROADMAP.md` | Ordered outcomes | Orchestrator proposes, owner approves |
| `docs/STATE.md` | Current position and next action | Orchestrator |
| `docs/architecture/` | Current design and map | Whoever changes the code |
| `docs/decisions/` | Reasons for lasting choices | Decision maker, including Architect for specification choices |
| `docs/specs/` | Behaviour, acceptance and scope | Architect drafts before code, Verifier reviews and sets `ready` |
| `docs/LESSONS.md` | Pitfalls and techniques | Any agent may append |
| `docs/runbooks/` | Operational steps and access | Whoever sets them up |
| `tasks/` | Goal, criteria, evidence and progress | Orchestrator creates and moves tasks. Each agent logs its work. See [acceptance below](#tasks). |
| Scenarios where `AGENTS.md` specifies | Demonstrated behaviour | Verifier |
| `methodology/` | Rules and [session procedure](README.md) | Update copies only by [sync](06-adoption.md) |

## Composition

Every project starts with these files and folders.

```
AGENTS.md
OWNER.md
docs/VISION.md
docs/ROADMAP.md
docs/STATE.md
docs/LESSONS.md
docs/architecture/MAP.md
docs/decisions/
tasks/backlog/  tasks/active/  tasks/done/
methodology/
```

The skeleton includes `CLAUDE.md` for environments with another entry point.
Create `docs/specs/`, individual design files alongside the map and
`docs/runbooks/` only as content appears.

## Identifiers

| Kind | Format | Location |
|---|---|---|
| Task | `T-NNN` | `tasks/<status>/T-NNN-slug.md` |
| Decision | `DEC-NNN` | `docs/decisions/DEC-NNN-slug.md` |
| Specification | `SPEC-NNN` | `docs/specs/SPEC-NNN-slug.md` |
| Roadmap item | `R-NN` | heading in `docs/ROADMAP.md` |
| Owner request | `Q-NNN` | heading in `OWNER.md` |

Never reuse a number. Use lowercase Latin letters, digits and hyphens in
slugs. Cite documents by identifier and include related task IDs in commits.
`gm.py check` reports duplicate IDs, header IDs inconsistent with filenames
and references to unknown IDs in project records.

## Document header

Start stateful documents with simple `key: value` lines between two `---`
lines. Use unquoted values without nesting and dates in `YYYY-MM-DD` form.

## Links, encoding and placeholders

In `AGENTS.md`, `OWNER.md` and Markdown files under `docs/` and `tasks/`, the
check requires UTF-8 and reports two consecutive opening braces anywhere,
including code. Describe placeholders in words. `gm.py init` fills names
between double braces in the skeleton.

The check reports broken relative file links outside code in those same
files, the root `README.md` and Markdown under `methodology/`.

## Language

Write all project files, comments and tool messages in English. Converse
with the owner in any language. Quote English verbatim and mark faithful
English translations of other languages.

## AGENTS.md

Start by directing readers to `methodology/README.md`. Limit the rest to
project specifics. Give a one- or two-line product description with a vision
link, the map link, stack, build, test and run commands and local constraints.
Keep `AGENTS.md` to at most 150 lines. The check requires the entry reference
and issues a note if the file exceeds this limit.

For running code include these sections.

- **Logs** — [event encoding](07-ldd.md), operation ID field, destination,
  how to enable importance 1–3 if present, lines from libraries and commands
  showing logs for tests and the running application.
- **Agent interface** — how to start, connect and authenticate over MCP,
  select a client or workspace and discover operations. Name verification-only
  tools, scenario locations and commands to run automated scenarios.
- **Trust** — whom and what the product trusts and where outside input enters.
  Silence invokes the [default trust boundary](10-verification.md#what-the-pass-is-bounded-by).

Any alternate entry file such as `CLAUDE.md` contains only links to `AGENTS.md`
and `methodology/README.md`.

## docs/VISION.md

Vision and roadmap headers contain `status` and `approved_in`. Keep `draft`
until the owner approves the text in `OWNER.md`. The check notes drafts
and requires `approved` documents to cite the closed request `Q-NNN` in
`approved_in`. Changing an approved vision requires a new owner request.

Use sections Problem, Audience, What the product does, Non-goals and Signs of success.

## docs/ROADMAP.md

Use the vision header and sections Now, Next and Later. Add Done after them
on first delivery. Each `### R-NN · outcome` gets one to three lines on what
changes for users and how they will see it. Put work in linked tasks.
Keep the approved outcome and its conditions visible even in Done.
Get [owner approval](05-owner.md) to change the commitment or to add,
remove, reprioritise or reopen an item.

Delivery requires [independent verification](10-verification.md) of the
visible outcome. Run the product for claims about its behaviour. For human
judgement require [owner acceptance](03-workflows.md#acceptance-by-the-owner)
recorded in `OWNER.md`.
The Orchestrator reviews outstanding work and contrary evidence with the
Verifier. Keep the item open for any unmet condition, unfinished delivery
work, missing or unreliable proof or unresolved impact. Task labels and
a clean check cannot settle these questions.

With proof and [justified deferrals](03-workflows.md#deferred-work), the
Orchestrator moves the item to Done without further approval and cites the
tasks holding proof. Retain delivered items.

## docs/STATE.md

Set `updated` to the last edit date, at least as recent as every task.
Set `audited` to the last [drift audit](03-workflows.md#drift-audit) date
if any. The check reminds after five task closures since that date.

- **What works** — include only results verified by running them. Cite the
  task with evidence for each.
- **What is broken or missing** — keep known gaps and breakages until closed.
  For deferrals give or link the [reason and return trigger](03-workflows.md#deferred-work).
- **In progress** — one line per active task with its ID.
- **Next step** — one concrete permitted action for the next session.

Keep STATE to one screen. Link to details. Rewrite at session close.
STATE and task work logs together provide the handoff.
The check requires all four sections, every active ID in “In progress”,
a nonempty “Next step” and a current `updated` date. It notes over 80 lines.

## tasks/

Use one [file per task](templates/task.md). Include `id`, `title`, `status`
(matching the folder), `roadmap` (item served), `created` and `updated`.
Optional fields are `spec` and `blocked_by` (the required owner answer's
`Q-NNN`). The check notes closed blockers and done tasks with blockers.

- **Goal** — describe the change in two or three lines.
- **Acceptance criteria** — one checkbox per criterion verifiable by command
  or action. Refer to specification criteria as `- [ ] AC-N` without copying
  them. Add task criteria as needed.
- **Plan** — optional, before Evidence.
- **Evidence** — verdict and [proof by criterion and interface](10-verification.md#what-stays-behind).
- **Work log** — always last. Append dated entries by role for material
  changes in progress, remaining commitments, owners or blockers. Skip
  routine steps. At close the dated entry can point to current records.
  For specified work the Implementer ends with `Deviations: none` or
  `Deviations:` followed by differences and reasons.

Keep only this or next session's work and tasks awaiting the owner with
`blocked_by` in `tasks/active/`. The check requires a checkbox for active
and done tasks, matching status and folder, and `updated` on or after `created`.

The independent Verifier ticks accepted criteria. The only exception is a
criterion requiring [human judgement](03-workflows.md#acceptance-by-the-owner).
The Orchestrator ticks it only after the owner's “Accepted” and cites the
request in Evidence.
Move to `tasks/done/` only after acceptance with all criteria ticked and
evidence recorded. Never edit closed tasks. Open a linked task for errors.

## docs/decisions/

Use one [file per decision](templates/decision.md) with `id`, `title`,
`status` (`accepted` or `superseded`), `date` and `decided_by` (`owner`
or agent role).

Record choices affecting future work, including repairs that change the
architecture. Write selection criteria before comparing options. Preserve
rationale, material assumptions, reasons for rejecting alternatives and
conditions for reconsideration where future decisions depend on them.
Link to existing records.

Correct a decision freely until committed. Thereafter only the author of
a new decision changes the old header. Preserve the original text.

- **Full replacement** — name the replaced decision in the new one. Mark
  the old one `superseded` with the new ID in `superseded_by`.
- **Partial replacement** — quote the statements being replaced in the new
  decision. Leave the rest in force. Keep the old decision `accepted` with
  the new ID in `amended_by`.

## docs/specs/

Use one [file per specification](templates/spec.md). Follow the
[specification rules](08-specification.md) for headers, behaviour,
acceptance, scope, review, changes and checks. Cite `### AC-N · statement`
as `AC-N` within the specification and its tasks, `SPEC-NNN/AC-N` elsewhere.

## docs/architecture/

Describe current parts, connections and data locations. Update design
in the task changing it. Link to decisions for reasons. The required
[map](09-orientation.md) at `docs/architecture/MAP.md` locates each part
and its responsibility. The check compares it with code folders.

## docs/runbooks/

Give step-by-step deployment, rollback and recovery instructions, credential
locations and who grants access. Follow the [secrets rule](05-owner.md#secrets).

## docs/LESSONS.md

Append the date, incident, cost and advice. Also take transferable lessons
to the [methodology repository](03-workflows.md#lessons).

## OWNER.md

Follow the [owner rules](05-owner.md). The check notes open requests and
answers awaiting action.

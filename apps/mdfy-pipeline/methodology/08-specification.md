# Specification

Before coding a behaviour change, [specify](templates/spec.md) its effects
and how to accept them. Keep it as short as the change allows. Work that
preserves behaviour may proceed without a specification.

## Before writing

The Architect checks the intended outcome for people and agents against
actual constraints. Where interpretations lead to different actions or
consequences, find a case that separates them. Check what each user knows
then. For example, choosing between two tasks with the same title may
require an identifier. Resolve material differences with evidence or raise
the remaining question before committing to the behaviour.

Where responsibility or order matters, preserve who acts and when
in the acceptance case. Treat a different path as a separate claim.

Start at the [map](09-orientation.md). Trace affected MCP and native paths,
callers, reads, writes, tests and recorded scenarios. Separate facts from
assumptions. In a large codebase the Architect assigns relevant areas to
other agents and uses their findings. The Orchestrator launches them if needed.

Compare alternatives and record costs before choosing. Record
[lasting choices](02-artifacts.md#docsdecisions) once. Refer reserved
decisions to the owner through [OWNER.md](05-owner.md).

## What it holds

Use header fields `id`, `title`, `roadmap`, `status` (`draft` or `ready`),
`created` and `updated`. Include these four sections.

- **What we build** describes external behaviour including inputs, outputs,
  errors and defaults.
- **Acceptance criteria** gives each criterion a heading in the exact form
  `### AC-N · statement`. Under each, give the real [calls or actions](10-verification.md)
  under `**Verified by:**`, observable results with applicable numbers under
  `**Passes when:**`, and expected [log events](07-ldd.md) under `**Trace:**` for
  running code.
- **Scope of change** identifies what may change, what must remain untouched
  and what must keep working.
- **Open questions** holds the dated review and questions, each prefixed
  `[blocking]` if the answer could change code or `[non-blocking]` otherwise.

Add details on current code, design, data, exclusions or assumptions only
as needed.

Each criterion must be true or false. Define observable behaviour, including
failures and prohibited effects. Avoid subjective labels, test counts or
test names. For human-readable text specify the meaning without prescribing
wording. Use `SPEC-NNN/AC-N` externally and `AC-N` within the specification
and its tasks. Never reuse a number.

For each affected workflow cover MCP discovery, inputs, results, identifiers,
errors, access controls, confirmations and relevant client state. Describe
separate checks of each affected native interface, including human actions
in the actual UI, and an independent read of affected state.

Give explicit criteria for changes involving stored data, permissions,
money, other people's accounts, new external dependencies, irreversible
actions or interfaces others rely on. Check effects directly, for example
by reading data back, verifying refusals or checking what must survive.

For each protection name the accident or untrusted caller it covers.
Limit guarantees to the trust boundary in `AGENTS.md`.

## From draft to ready

1. Start with `status: draft`. Build nothing from a draft.
2. One or more Verifiers independently read the whole draft once for gaps,
   contradictions, unanswered implementation questions and anything that
   cannot be built or checked. Record findings in “Open questions”. Mark
   issues that could change code as `[blocking]`. Missing MCP coverage or
   a missing way to verify it blocks readiness.
3. The Architect resolves every blocking finding in the text.
4. One of the reviewing Verifiers checks only corrected lines, removes
   answered findings, records the review date and number of findings
   corrected, then sets `status: ready`.

Create tasks from a specification only once ready. Use `- [ ] AC-N` and
cover every criterion across its tasks.

Specifications need no routine owner approval. Ask the owner before going
beyond the roadmap item or choosing an option that costs money, locks in a
vendor, risks loss of data or users on reversal or changes what the owner sees.

## From specification to code

The Implementer follows the specification. Report gaps and stop dependent
work when an interpretation would decide what is stored, who may call or
what a criterion covers. Elsewhere, if code or a rule gives one obvious
reading of an omission, use it and record it.

For every specified task, end the Implementer's “Work log” entry with
`Deviations:` followed by `none` or the interpretation or difference and why.

## Changing a ready specification

Preserve the original criteria and the reason for any change in project
history. A wording fix, stale reference or confirmed reading requiring no
change to anything built can be corrected in place. Note it in the current
task's “Work log”.

For any other change, the Orchestrator restores `status: draft`. Open tasks
from it wait and the check flags them. The Architect revises the text and
a Verifier reviews the changes to restore readiness. Repeat acceptance only
for what changed or was affected.

## What the check script checks

- **Every specification.** `gm.py check` checks the header fields above,
  matching ID, existing roadmap item, allowed status, format of headings
  starting with `### AC` and duplicate criterion numbers.
- **Ready specifications.** It requires all four sections, at least one
  criterion, `**Verified by:**` and `**Passes when:**` in each criterion, and no
  `[blocking]` line in “Open questions”.
- **Tasks.** A task referencing criteria must name their specification.
  Each reference must exist. Backlog and active tasks may name only ready
  specifications. Once any task names a ready specification, the tasks naming
  it must cover all its criteria. A done task with a specification must
  have a `Deviations:` line in “Work log”.

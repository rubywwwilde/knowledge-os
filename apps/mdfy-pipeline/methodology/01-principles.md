# Principles

Every rule of the methodology follows from these principles. If a rule gets in the way, it is
changed in the methodology repository, not worked around in the project.

## 1. Permanent memory is local files

Everything needed to continue the work lies in the project's repository. An outside system — a
tracker, a wiki, a chat — may mirror it for people; the agent does not rely on it.

**Why.** A file is always at hand, needs no network and no access, and is versioned with the code.

## 2. Every fact has one home

A fact is recorded in one place. Other documents link to it and do not retell it.

**Why.** A fact that lives in two places is updated in one.

## 3. A document is checked against reality; which side gives way depends on the document

At the start of a session the documents are checked against the code, and a discrepancy is
dealt with at once:

- A document that **describes** — `docs/STATE.md`, the map, a runbook, `AGENTS.md` — is
  corrected to match reality.
- A document that **prescribes** — the vision, the roadmap, a `ready` specification, a decision,
  the recorded scenarios — is not corrected to match the code. Code that departs from it is a
  defect and gets a task. If it is the document that is wrong, it is changed by its own
  procedure: the owner's approval, a change of the specification, a new decision.
- A **record** of what happened — a closed task, evidence, a work log, a lesson, an answered
  request — is not rewritten. A wrong record is answered by a new entry or a new task.

**Why.** The previous session may have been cut off or mistaken; and a rule rewritten to match
the code makes a defect lawful without anyone having decided it.

## 4. Current state is separate from history

`docs/STATE.md` and the map say how it is now and are rewritten. History lives in git, in
`docs/decisions/` and in `tasks/done/`, and is only appended to.

**Why.** A document that mixes "now" with "was" has to be reread in full to learn what is
still true.

## 5. "Done" is evidence

A task is closed when its file records by which command or action each criterion was checked
and what came out. For code that runs, the evidence includes the log the code itself wrote.
The words "done" and "verified" without output are not evidence, and neither are the tests of
the author alone.

**Why.** The next agent and the owner cannot tell "I checked" from "I am sure it works".

## 6. The author does not accept their own work

The specification is written by one agent, the code by another, and the criteria are checked
by a third — on the running application, not by reading the author's report. The
Orchestrator, which runs the project, does none of the three.

**Why.** The author checks what they intended, not what the criteria say.

## 7. A shared file has one writer

A document that is rewritten has one writer at a time. Agents that work at the same time
write to paths that do not overlap; logs that are only appended to may be shared.

**Why.** Parallel agents overwrite each other's edits, and then the document cannot be trusted.

## 8. The start is small, depth is by link

`AGENTS.md`, `methodology/README.md` and `docs/STATE.md` together are read in a minute.
Everything else is opened when the task needs it.

**Why.** An agent's context is limited: the more mandatory reading, the less is left for the
work.

## 9. The owner is a narrow interface

The owner sets the vision, approves the roadmap, grants access and accepts the result. Every
request to the owner goes through `OWNER.md`, phrased so that one short answer closes it. Work
that does not depend on the answer goes on.

**Why.** The owner's time is the project's most expensive resource.

## 10. A rule earns its place

Whatever a script can verify is verified by `gm.py check`. A rule held only by words is kept
while it is worth its cost: a new rule names the failure it prevents and what following it
costs, and a rule that costs more than it prevents is removed.

**Why.** Rules only accumulate unless something removes them, and each one is paid for in
every task.

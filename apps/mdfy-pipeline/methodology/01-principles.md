# Principles

Compare the agreed goal with what works today. [Choose the next step](README.md#from-outcome-to-evidence)
to close the gap that matters most. Within [the current grant](05-owner.md)
and [role boundaries](04-roles.md), the [agent environment](03-workflows.md)
chooses how to plan, search and coordinate the work.

Change obstructive rules in the methodology repository. Projects follow
the rules in their [installed copy](06-adoption.md).

## 1. Permanent memory is local files

Keep everything needed to resume in the repository, versioned with the work.
External trackers, wikis and chats can mirror it. Recovery must work offline.

## 2. Every fact has one home

Update the [record that owns the fact](02-artifacts.md) when it changes.
Link to it elsewhere so later corrections reach every reader.

## 3. A document is checked against reality

Resolve discrepancies at session start according to the claim involved.

- **Descriptions** such as STATE, the map, runbooks and project instructions
  must match observed reality. Correct them immediately.
- **Requirements** in the vision, roadmap, ready specifications, decisions
  and recorded scenarios govern the work. Open a defect task for code that
  departs from them. Keep the original criteria in force until changed
  through the applicable owner approval, specification review or decision.
  Preserve the original commitment, who changed it and why.
- **History** in closed tasks, evidence, work logs, lessons and answered
  requests stands. Correct mistakes with a new entry or task.

## 4. Current state is separate from history

Rewrite STATE and the map for the next decision. Preserve history in git,
decisions and closed tasks.

## 5. "Done" is evidence

Record or link [local proof](10-verification.md#what-stays-behind) per
criterion and interface, including actions, results and the running code's logs.
Claims and author tests alone cannot prove acceptance. Keep technical
acceptance within the [scope checked](10-verification.md#what-the-pass-is-bounded-by).
[User benefit](10-verification.md#the-pass) needs its own evidence.

In a summary, keep any limit that could change the next decision
beside the claim it qualifies. Link to the details.

## 6. The author does not accept their own work

Separate [specification, implementation, verification and orchestration](04-roles.md).
The Verifier checks the result independently against the criteria.

## 7. A shared file has one writer

Give concurrent writers disjoint paths. Only append-only logs may be shared.

## 8. The start is small, depth is by link

Keep `AGENTS.md`, `methodology/README.md` and `docs/STATE.md` together readable
in a minute. Beyond [session checks](README.md), follow links as needed.

## 9. The owner is a narrow interface

Keep [owner decisions](05-owner.md) in `OWNER.md`. Ask questions a short answer
can settle. Continue independent work while waiting.

## 10. A rule earns its place

Automate every scriptable check in `gm.py check`. For each new rule name
the failure it prevents and the cost of following it. Remove rules that
cost more than the failures they prevent.

## 11. A delivered outcome can have open follow-ups

The [roadmap](02-artifacts.md#docsroadmapmd) shows which agreed goals the
team has achieved. The [backlog](03-workflows.md#deferred-work) keeps known
opportunities for improvement. An open finding matters for delivery when
it calls the agreed outcome or its proof into question.

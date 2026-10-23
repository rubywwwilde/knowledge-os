---
name: actual-issues
description: Report the current state of Knowledge OS issues in Linear, checked against git, as a dependency tree and a recommended order of work (a roadmap). Use when someone asks what is open, what got done, what blocks what, or what to work on next.
---

# Current issues, their dependencies and the order of work

The reader should not have to open Linear or old threads. The report answers four questions: what changed, what is wrong with the issue statuses, what depends on what, and in which order to work.

**Write the report in English**, whatever language the user writes in, like the issues themselves.

This skill only reads. It never changes an issue in Linear without the user's approval (step 6).

## 1. Make sure the code is current

Follow step 1 of [../glossary-check/SKILL.md](../glossary-check/SKILL.md): fetch the source remote, compare `HEAD` with `main`, fast-forward only when clean, and put the result at the top of the report.

## 2. Read the issues

Issues live in Linear, workspace `marguland`, team Marguland (`MAR`), project KnowledgeOS. Use the Linear MCP server, not the `linear` CLI (AGENTS.md).

- If the Linear MCP server isn't available, say so and stop. Don't rebuild the state from old threads: it goes stale within a day. If the user still wants it, label every item with the date it was read.
- List every issue in the project, including Done and Canceled ones updated in the period. The default period is since the last version tag (`git describe --tags --abbrev=0`), or 14 days if there is none. Ask for `status`, `projectMilestone`, `priority`, `parentId`, `updatedAt`, `completedAt`.
- For each open issue, read the full description, its relations (`get_issue` with `includeRelations`) and its comments. A comment can record a decision or a rejected proposal from an earlier run.
- Dependencies are recorded in two places. Use both, and report where they disagree:
  - Linear relations: `blocks`, `blockedBy`, `relatedTo`, parent and sub-issues.
  - The **Order** section of the description, in phrases such as "Blocked by MAR-103", "Blocks MAR-114", "Can start now", "Can land before or after MAR-111", "runs last".
- Read milestone descriptions too. A milestone's **Demo** or the issue that runs it is the end of that milestone's chain.

## 3. Check the statuses against git

Commits name their issue (`MAR-103: Define properties ...`). Run `git log --format='%h %cs %s' -E --grep='MAR-[0-9]+'` on `main` and match commits to issues. Report each case:

- A commit exists, but the issue isn't Done. Say whether the commit covers the issue's **Done when** list or only part of it. A title such as "(server and MCP)" hints at a part.
- The issue is Done, but no commit names it. That's fine for issues that change no code, such as decisions and canceled work. Say which kind it is.
- In Progress with no commit for more than 7 days.
- A blocked issue that is In Progress while its blocker is open.

Claim only what you checked. "Covers the Done when list" needs each item checked; otherwise write "partly, unverified".

## 4. Build the dependency graph

- Nodes are open issues. A Done blocker counts as satisfied: draw it only if it explains why something is ready now.
- Edges:
  - **hard**: A must land before B (`blocks`, "Blocked by");
  - **soft**: order is free but the two touch each other (`relatedTo`, "Related to", "Can land before or after").
- Look for cycles among hard edges. A cycle is a planning error: report it at the top and don't order those issues.
- Classify every open issue:
  - **ready**: every hard blocker is Done;
  - **blocked**: it names the open blockers;
  - **in progress**;
  - **unplaced**: no milestone and no edges.
- Find the critical path: the longest chain of hard edges that ends at each milestone's last issue, such as the demo run. Work on it delays the milestone; work off it can run alongside.

## 5. Recommend an order

Sort the open issues into waves. A wave holds issues whose hard blockers are all in earlier waves, so issues in one wave can run in parallel. Within a wave, order by:

1. In progress first: finish before starting.
2. On the critical path.
3. Unblocks the most other issues.
4. Earlier milestone, then higher Linear priority.

Give each issue one line saying why it sits there. Where a soft edge matters, say which order is cheaper and why. For example: if MAR-115 lands first, MAR-113's inline field shows the warning; otherwise MAR-115 has to add it. The order is a recommendation: Ruby decides it.

## 6. Report format

````markdown
## Issues, <date> (code at <short hash>)

Code: <up to date | fast-forwarded | could not verify: reason>. Linear: read <N> issues.

### Changed since <period start>
- Done: MAR-x title (commit abc1234), ...
- New: ...
- Canceled: MAR-x, with the reason from the issue.

### Status problems
1. MAR-103 is In Progress, but 8367786 "MAR-103: ... (server and MCP)" is on main. The web part is not built (apps/web/src/library.tsx:192). Proposal: keep In Progress, or split the web part into its own issue.

### Dependencies
```mermaid
flowchart TD
  subgraph core["Knowledge Lake core"]
    A103["MAR-103 Properties (in progress)"] --> A104["MAR-104 Objects (blocked)"]
    A104 --> A114["MAR-114 Name lookup (blocked)"]
    A111["MAR-111 Change parent (ready)"] -.- A104
  end
```
Solid arrow: must land first. Dotted line: related, order free.

The same as a tree, for reading without the diagram. An issue with several blockers is drawn once, under its last blocker, with "also needs":
```text
MAR-103 Define properties [in progress]
└── MAR-104 Create objects [blocked]
    ├── MAR-114 Look up objects by name [blocked]
    └── MAR-105 Link objects [blocked] (also needs ...)
```

### Recommended order
**Wave 1** (can start now, in parallel)
1. MAR-103: in progress and on the critical path; unblocks 4 issues.
2. MAR-115: ready; landing it before MAR-113 saves rework.

**Wave 2** ...

Critical path: MAR-103 → MAR-104 → ... → MAR-116 (demo).

### Questions for Ruby
- Relations in Linear and the Order section disagree for MAR-x: ...

### Proposed changes in Linear
1. Add relation: MAR-104 blocks MAR-105 (stated in the Order text, missing in Linear).
2. ...
Reply "approve 1, 3; reject 2" to apply.
````

Diagram rules: `flowchart TD` (tall, not wide), one `subgraph` per milestone plus one for issues without a milestone, the status in the node label, no colours or `classDef`. Quote every label. Leave Done issues out unless they explain a ready issue. With more than about 25 open issues, draw one diagram per milestone.

## 7. Apply what the user approves

- Apply only the approved numbers through the Linear MCP server: statuses, relations, or a comment on the issue. Then read each issue back and report its new state.
- Never edit an issue's **Fixed** section: it records Ruby's decisions.
- This skill keeps no state between runs, so a rejected proposal comes back next time if its evidence is still there. If the user wants a rejection to stick, offer to record it as a comment on the issue, which the next run reads.

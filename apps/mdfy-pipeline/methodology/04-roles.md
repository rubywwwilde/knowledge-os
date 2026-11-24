# Roles

There are four roles. The Orchestrator runs the project and keeps its memory. For each piece
of work it launches a separate agent in one of the other three roles: the Architect writes
the specification, the Implementer builds the code from it, the Verifier checks. One agent
holds one role: for one piece of work the Architect, the Implementer and the Verifier are
three different agents, and none of them is the Orchestrator. Where an environment cannot
launch another agent, the role is taken by a separate session, and a session holds one role.

| Role | Does | Does not |
|---|---|---|
| Orchestrator | Runs the project: the order of tasks, the state, the roadmap, the requests to the owner, handing out work and checking what comes back. Writes `AGENTS.md`, `OWNER.md`, `docs/STATE.md`, `docs/ROADMAP.md`; creates and moves tasks | Writes no specification and no product code; accepts nothing |
| Architect | Before a specification studies the code as it is and lays out the options ([08-specification.md](08-specification.md), "Before writing"); writes the specification and the decision records it needs; answers what the reading of the draft found | Does not build the code of its specification and does not set it `ready` |
| Implementer | Builds a task: the code and its tests, the map when the change touches it, the "Work log" of its task | Does not tick criteria and does not close its own task |
| Verifier | Reads a draft specification and sets it `ready`. Accepts a task: checks the criteria on the running application, writes "Evidence", ticks the criteria, keeps the recorded scenarios | Does not repair what it finds |

Any agent may append an entry to `docs/LESSONS.md`.

## Handing out work

When the Orchestrator gives work to another agent, the assignment says which task it is, what
has to be true when the work is done, which paths may be written, and what to read first. The
agent knows nothing but that text and what it reads by it; it does not need to read the whole
project. A Verifier is an agent that has not seen the Implementer's session.

The Orchestrator does not take a report on trust: it looks at what changed in the tree and at
the task file. `git status` shows most of it; `gm.py snapshot` before the launch and
`gm.py compare` after it also show what git ignores ([06-adoption.md](06-adoption.md)). A write
outside the given paths is looked into, not silently reverted: another session may be working
in the same tree. What an agent needs from the owner it writes in its report, and the
Orchestrator creates the request in `OWNER.md`.

## Parallel work

Several agents write at the same time only when their paths do not overlap. The shared
documents are changed by the Orchestrator after they return.

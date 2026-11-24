# galaxica-m — a project's permanent memory and a short way of working

The version is in the file [VERSION](VERSION). In a project this folder is a copy from the
methodology repository: it is not edited there, it is updated with `gm.py sync` (see
[06-adoption.md](06-adoption.md)).

Agents run the whole project: documents, code, tests, deployment. The human owner sets the
vision, approves the roadmap, grants access and accepts the result.

The methodology exists for one thing. The project's permanent memory is the files in its
repository, and from them alone the next agent — or the owner — can see why the product
exists, what is planned, what is being done now, what works, what was decided and why, and
which pitfalls were already hit. Around that memory stands a short way of working. The rest
is left to the judgement of the agents: the rules say what has to be true afterwards, not
every step on the way.

This file is read in every session. The chapters are short and are read by link.

## The memory

| File | Question it answers | Who writes |
|---|---|---|
| `AGENTS.md` | What is special about this project: its commands, its logs, its interface | Orchestrator |
| `OWNER.md` | What is needed from the owner | Orchestrator — the request, owner — the answer |
| `docs/VISION.md` | Why the product exists, for whom, what we do not do | Owner; an agent prepares only a draft |
| `docs/ROADMAP.md` | What is now, what is next, what is later, what is done | Orchestrator proposes, owner approves |
| `docs/STATE.md` | What works, what is broken, what is in progress, the next step | Orchestrator; rewritten at the end of every session |
| `docs/architecture/` | How the system is built now: the map `MAP.md` — which part answers for what — and, where a part needs it, a file of its own | Whoever changes the code |
| `docs/decisions/` | Why we chose this | Whoever decided — for a specification, its Architect; not rewritten, only superseded |
| `docs/specs/` | What exactly we build and how we accept it | The Architect, before the code; a Verifier reads the draft and sets `ready` |
| `docs/LESSONS.md` | Which pitfalls were already hit | Any agent; entries are only appended |
| `docs/runbooks/` | How to deploy, how to roll back, where the access is | Whoever sets it up |
| `tasks/` | What we do, by which criteria, what is proven | The Orchestrator creates and moves it; the agent doing it keeps its "Work log"; a criterion is ticked by the one who accepted it |
| The recorded scenarios, in the folder `AGENTS.md` names | What the product is proven to do | Verifier |
| `methodology/` | These rules | In a project — nobody |

The formats are in [02-artifacts.md](02-artifacts.md).

## Starting a session

1. Read, in this order: `AGENTS.md`, this file, `docs/STATE.md`, the files in
   `tasks/active/`; before touching the code, the map `docs/architecture/MAP.md`.
2. Check them against reality: `git status`, `git log -10`, a run of the project's tests.
3. Run `python3 methodology/gm.py check .` and work through the errors and notes. It also
   shows the `OWNER.md` entries the owner has answered: act on them, record the result, close
   the entry.
4. Deal with a discrepancy before the work. A document that describes — the state, the map,
   `AGENTS.md` — is corrected to match reality. Code that departs from what was decided — the
   vision, the roadmap, a ready specification, a decision — is a defect and gets a task. A
   record of what happened — a closed task, a decision, a lesson, an answered request — is
   not rewritten ([01-principles.md](01-principles.md), principle 3).

## Ending a session

A session is not finished until this is done.

1. In the file of every task touched: append to "Work log" what was done, what remains and
   where work stopped, and update `updated`.
2. Move a task whose criteria are all accepted, with evidence, to `tasks/done/`, and change
   its `status`.
3. Put new knowledge in its place: a decision in `docs/decisions/`, a change of the design
   in the map, a lesson in `docs/LESSONS.md`, a request to the owner in `OWNER.md`.
4. Rewrite `docs/STATE.md` to match the new state of affairs. Rewrite it, do not append.
5. Run `python3 methodology/gm.py check .` — there must be no errors.
6. Commit with the task identifiers in the message.

## The way of working

The Orchestrator runs the project and gives each piece of work to a separate agent: an
Architect, an Implementer, a Verifier ([04-roles.md](04-roles.md)).

1. Work comes from the roadmap. A task states a goal and criteria that can be checked
   ([03-workflows.md](03-workflows.md)).
2. A change of behaviour gets a short specification from the Architect before the code: what
   is built, by which criteria it is accepted, what may change. As written it is a draft;
   after one reading by a Verifier, it is ready to build from
   ([08-specification.md](08-specification.md)).
3. Code that runs reports what it does in its log ([07-ldd.md](07-ldd.md)) and can be driven
   by an agent through an interface ([10-verification.md](10-verification.md)).
4. After a feature or bug fix, an independent Verifier acts as a user on the actual
   application, with real LLM requests when model behavior is involved. Answers, correlated
   logs and independently read state must meet the requirements. Retain the human-readable
   scenario and result; automated tests are auxiliary, not proof alone
   ([10-verification.md](10-verification.md)).
5. What only the owner can decide, give or accept is a request in `OWNER.md`; the work does
   not stop meanwhile ([05-owner.md](05-owner.md)).
6. A choice that further work will live with is a decision record; a pitfall is a lesson.

## Chapters

- [01-principles.md](01-principles.md) — the principles and why each is needed.
- [02-artifacts.md](02-artifacts.md) — the format of each document and what the check verifies.
- [03-workflows.md](03-workflows.md) — from the vision to a closed task; acceptance by the
  owner, deployment, the drift audit, lessons.
- [04-roles.md](04-roles.md) — who does what, and handing work to another agent.
- [05-owner.md](05-owner.md) — what the owner does and how to approach the owner.
- [06-adoption.md](06-adoption.md) — how to connect a project and how to update the methodology.
- [07-ldd.md](07-ldd.md) — the log: how code reports what it does.
- [08-specification.md](08-specification.md) — the specification.
- [09-orientation.md](09-orientation.md) — the map of the code.
- [10-verification.md](10-verification.md) — acceptance: the agent interface, the pass, the
  evidence, recorded scenarios.
- [templates/](templates/) — templates for a task, a decision, a specification, a map and an
  entry for the owner.

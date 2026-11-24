# Project documents

Who writes which document is in the table in [README.md](README.md). Here are the format and
rules of each, and what `gm.py check` verifies.

## Composition

The mandatory minimum exists in every project from day one:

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

The skeleton also places `CLAUDE.md` — for an execution environment that reads it instead of
`AGENTS.md`.

Extensions are created when their content appears, not in advance:

```
docs/specs/          specifications
docs/architecture/   the design of single parts, next to the map
docs/runbooks/       deployment, rollback, access
```

## Identifiers

| Kind | Format | Where it lives |
|---|---|---|
| Task | `T-NNN` | `tasks/<status>/T-NNN-slug.md` |
| Decision | `DEC-NNN` | `docs/decisions/DEC-NNN-slug.md` |
| Specification | `SPEC-NNN` | `docs/specs/SPEC-NNN-slug.md` |
| Roadmap item | `R-NN` | heading in `docs/ROADMAP.md` |
| Owner request | `Q-NNN` | heading in `OWNER.md` |

A number is issued once and is never reused. The `slug` in a file name is lowercase Latin letters,
digits and hyphens. A document is referred to by its identifier. The check catches a repeated
identifier, an `id` in a header that does not match the file name, and a mention, in the
project's documents, of an identifier that does not exist. A
commit message contains the identifiers of the tasks it relates to.

## Document header

Documents that carry state begin with a header: `key: value` lines between two `---` lines. The
values are simple, with no nesting and no quotes. Dates are in the format `YYYY-MM-DD`.

## Links, encoding and placeholders

The check reports three things that do not depend on the kind of document; each line names the
files it covers:

- **A link that leads nowhere.** A relative link to another file has to lead to a file that
  exists. This covers `AGENTS.md`, `OWNER.md`, the root `README.md` and every file in `docs/`,
  `tasks/` and `methodology/`. A link inside code is not read.
- **A file that is not UTF-8** — in `AGENTS.md`, `OWNER.md`, `docs/` and `tasks/`.
- **An unfilled placeholder.** The skeleton marks what `gm.py init` fills in with two opening
  braces, a name and two closing braces. Two opening braces left anywhere in `AGENTS.md`,
  `OWNER.md`, `docs/` or `tasks/` are an error — inside code as well, so a document that has to
  speak of the placeholder describes it in words.

## Language

Every file in the project is written in English: documents, templates, code comments and tool
messages. The conversation between the owner and the agents may be in any language. The owner's
words are quoted verbatim when they are in English, and otherwise as a faithful English
translation, marked as a translation.

## AGENTS.md

The entry point. At the very beginning it sends the reader to `methodology/README.md`. After that,
only what distinguishes this project: what the product is (one or two lines and a link to the
vision), build, test and run commands, the stack, local constraints. No more than 150 lines: above
that, the check issues a note.

A project with code that runs fills in the "Logs" section: the encoding of log events, the field
that holds the operation identifier, where the log goes, how to switch on importance 1–3 if the
code has such events, the lines that libraries write into the log, and the commands that show
it for a test run and for the running application (see [07-ldd.md](07-ldd.md)). It also fills in the "Agent
interface" section: how to start the application, how an agent connects to its interface, which
tools exist only for checking, where the recorded scenarios lie and which command runs them
(see [10-verification.md](10-verification.md)). Under "Trust" it says whom and what the
product trusts and where input arrives from outside that trust; a project that says nothing
takes the default of that chapter.

If the execution environment reads another file (`CLAUDE.md` and the like), that file consists of
links to `AGENTS.md` and `methodology/README.md` and has no content of its own.

## docs/VISION.md

Header: `status` (`draft` or `approved`), `approved_in` (the identifier of the closed request
`Q-NNN` in which the owner approved the text).

Sections: Problem, Audience, What the product does, Non-goals, Signs of success.

An agent may prepare a draft from the owner's words, but the status `approved` is set only after
the owner's answer in `OWNER.md`. While the status is `draft`, the check issues a note. Changing an approved vision is a new owner request.

## docs/ROADMAP.md

The header is the same as for the vision. Three sections: Now, Next, Later; a fourth, Done, is
added after them when the first item is delivered. An item is a heading of the form
`### R-NN · outcome`, with one to three lines under it: what will change for the user and how it
will be visible.

An item describes an outcome, not work. The work is in the tasks that link to the item. Moving
items between Now, Next and Later, adding them and removing them — all through an owner request.

An item is delivered when its visible sign has been verified — by running it, or, where a person
has to judge, by an acceptance recorded in `OWNER.md` — and every task that names it is done, or
is the task that verifies the sign. The Orchestrator moves a delivered item
to "Done" and names under it the tasks that hold the proof. The move states a fact and changes
no priority, so it needs no owner request; sending an item back from "Done" does. A delivered
item is not removed: tasks and documents name it, and the check reports a name that leads
nowhere.

## docs/STATE.md

Header: `updated` (the date of the last edit), `audited` (the date of the last drift audit, if
there was one). When five tasks were closed after that date, the check issues a reminder.

Sections:

- **What works** — only what has been verified by running it, each with the identifier of the
  task that has the evidence.
- **What is broken or missing** — known breakages and gaps. A gap that was knowingly put off
  stands here with its reason and the condition of its return — the roadmap item or the part
  of the code that brings it back — and leaves the list only when it is closed.
- **In progress** — the identifiers of the active tasks, one line for each.
- **Next step** — one concrete action with which the next session will begin.

The document is rewritten at the end of every session and fits on one screen: above 80
lines the check issues a note. The check also requires all four sections, a non-empty "Next step",
a mention of every active task in the "In progress" section, and an `updated` date that is not
older than the `updated` of any task. There is no separate "handoff"
document: handing over the work is a fresh `STATE.md` and the "Work log" in the task files.

## tasks/

One task is one file following the template [templates/task.md](templates/task.md). A task's
status is the folder the file lies in; the `status` field in the header repeats it, and the check
watches that they match.

Header: `id`, `title`, `status`, `roadmap` (the item the task serves), `created`, `updated`.
Optional: `spec`, `blocked_by` (an owner request `Q-NNN`, without the answer to which the task
does not move; the check issues a note when that request is closed, and when a done task
still names one).

Sections:

- **Goal** — what will change when the task is done. Two or three lines.
- **Acceptance criteria** — a list with checkboxes. Each criterion is verifiable by a command or
  an action. A task cut from a specification does not copy its criteria: it refers to them as
  `- [ ] AC-N` and may add criteria of its own.
- **Evidence** — for each criterion: how it was checked and what the outcome was (command and
  output). For a task that changes code that runs: the scenario run through the agent
  interface, the answer, the trace and the state read back
  ([10-verification.md](10-verification.md)). A defect and the verdict are recorded here too.
- **Work log** — dated entries, each naming the role of its writer: what was done, what remains,
  where work stopped. In a task with a specification the last entry of the Implementer is the
  line `Deviations:` — `none`, or what was built differently from the specification and why.

The "Work log" is the last section of the file, so that what an agent adds at the end of the
file lands in it. An optional **Plan** section stands before "Evidence" when the task needs
one. A criterion's checkbox is ticked by the agent that accepted it — for a criterion only
the owner can judge, by the Orchestrator after the owner's "Accepted", with the request named
in "Evidence" — and never by the author of the work.

Rules:

- `tasks/active/` holds only what is being worked on in this or the next session, and the
  tasks that wait for the owner with `blocked_by`.
- A task in `tasks/active/` or `tasks/done/` has at least one criterion with a checkbox. In
  every folder, a task's `updated` is not earlier than its `created`. The check reports both.
- A task goes to `tasks/done/` when all criteria are ticked, the evidence is filled in and
  its acceptance did not end in a rejection ([10-verification.md](10-verification.md)).
- A closed task is not edited. If an error is found, a new task is created with a link to the old
  one.

## docs/decisions/

One decision is one file following the template [templates/decision.md](templates/decision.md).
Header: `id`, `title`, `status` (`accepted` or `superseded`), `date`, `decided_by` (`owner` or an
agent role). A superseded decision gets `superseded_by` added; a decision that another one
changes in part gets `amended_by`.

An entry is made when a choice was made between options and the choice will affect further work;
a repair that changes how the system is put together is such a choice.

A decision may be corrected until it is committed. From then on its text is not rewritten,
and only its header changes, by the author of the new decision:

- **Replaced as a whole.** A new decision says which one it replaces; the old one gets the
  status `superseded` and the field `superseded_by` with the identifier of the new one.
- **Changed in part.** A new decision quotes the statements of the old one that it replaces and
  leaves the rest standing; the old one stays `accepted` and gets the field `amended_by` with
  the identifier of the new one, so that its reader is sent on.

The criteria for choosing are written before the options are compared.

## docs/specs/

One specification is one file following the template [templates/spec.md](templates/spec.md).
Header: `id`, `title`, `roadmap`, `status` (`draft` or `ready`), `created`, `updated`. A
specification says what is built and how it is accepted; how it is written and changed, and
what the check verifies in it, is in [08-specification.md](08-specification.md). Its criteria are headings
`### AC-N · statement`, referred to as `AC-N` inside the specification and in the tasks cut from
it, and as `SPEC-NNN/AC-N` anywhere else.

## docs/architecture/

A description of the system "as it is now": what it consists of, how the parts are connected,
where the data is. It is changed in the same task that changes the design. Why it is built this
way is in the decisions; here there is only a link.

The entry file is the map, `docs/architecture/MAP.md`: which part answers for what and where it
lies. It is required, `AGENTS.md` refers to it, and the check compares it with the folders of the
code. Its form and its rules are in [09-orientation.md](09-orientation.md). Other files in the folder describe single parts and are
written only when a part needs it.

## docs/runbooks/

Step-by-step instructions: deployment, rollback, recovery, where the access credentials are and
who grants them. There are no secrets in the repository: only variable names, `.env.example` and
the place of storage.

## docs/LESSONS.md

The pitfalls and techniques of this project. An entry: date, what happened, what it cost, what to
do now. Entries are only appended. A lesson that is useful beyond the project additionally goes to
the methodology repository (see [03-workflows.md](03-workflows.md)).

## OWNER.md

The format and rules are in [05-owner.md](05-owner.md). The check lists in a note the
requests that wait for the owner, and those the owner has answered and nobody has acted on.

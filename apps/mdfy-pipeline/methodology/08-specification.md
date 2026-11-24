# Specification

A specification says what will be built and how it will be accepted, before the code is
written. It is as short as the change allows: for a small change, half a page.

Every change of behaviour has one. A change that alters no behaviour — a rename, a document, a
setting — may go without. The template is [templates/spec.md](templates/spec.md).

## Before writing

- **Find out what is there.** The Architect learns what the code is now, starting from the
  map ([09-orientation.md](09-orientation.md)) and only for what the change touches: how the
  behaviour is reached, who calls the code that will change, what it reads and writes, which
  tests and recorded scenarios guard it today. In a large codebase other agents are sent to
  look — by the Architect where it can launch them, otherwise by the Orchestrator for it —
  and the Architect takes back their conclusions. What the specification says of the
  existing code is what was checked; what was not checked is said to be so.
- **Lay out the choices.** Where there is more than one real way to build it — a library, a
  storage, a protocol, a structure of the data — the Architect writes down two or three
  options and what each costs before choosing. A choice the code will have to live with is a
  decision record in `docs/decisions/`; a choice that belongs to the owner is a request in
  `OWNER.md` with the options and a recommendation ([05-owner.md](05-owner.md)).

## What it holds

Header: `id`, `title`, `roadmap`, `status` (`draft` or `ready`), `created`, `updated`.

- **What we build** — the behaviour as seen from outside: inputs, outputs, errors, defaults.
  What happens, not how the code does it.
- **Acceptance criteria** — each a heading of the exact form `### AC-N · statement`, with:
  - **Verified by** — the call through the agent interface of the application, or the real
    command ([10-verification.md](10-verification.md));
  - **Passes when** — what is observed, with numbers wherever there are numbers;
  - **Trace** — for code that runs, the log events expected ([07-ldd.md](07-ldd.md)).
- **Scope of change** — what may change, what must not be touched, and what has to keep
  working.
- **Open questions** — each question starts with `[blocking]` or `[non-blocking]`. A blocking
  question is one whose answer could change the code. The dated line of the reading stands
  here too ("From draft to ready").

Anything else — the current state of the code, the design, the data, what is out of scope, the
assumptions — is written when the change needs it, not by default.

Rules for criteria:

- A criterion is true or false. "Fast", "simple", "robust" are not criteria until they have a
  number or an observable result.
- A criterion states behaviour. It does not fix how many tests there are or what they are
  called, and a text that only a person reads is stated by what it has to tell, not by its
  wording.
- Failures have criteria too, and so do the things that must not happen.
- A criterion is identified as `SPEC-NNN/AC-N`; inside its own specification and in the tasks
  cut from it, as `AC-N`. A number is never reused.

A change that touches stored data, who may call, money or other people's accounts, a new
outside dependency, an action that cannot be undone, or an interface that others already
depend on has a criterion for exactly that: what is stored is read back, the caller that is
kept out is refused, what has to survive is still there.

A protection says what it protects against: an accident, or a caller outside the trust the
project states in `AGENTS.md`. A promise wider than that — "never", "under any conditions" —
is not made.

## From draft to ready

1. **A draft.** As first written, a specification is a `draft`. Nothing is built from it.
2. **One independent reading.** A Verifier — or several, each on its own — reads it whole,
   once, looking for what is missing, contradictory or cannot be built or checked: what an
   Implementer would still have to ask, what a Verifier could not verify. It writes what it
   found into "Open questions", marking `[blocking]` what could change the code.
3. **Correction.** The Architect answers every blocking line in the text.
4. **Ready.** The Verifier — one of them, when several read — looks at the corrected lines
   only, removes the lines that are answered, leaves a dated line saying that the
   specification was read and by how many findings it was corrected, and sets
   `status: ready`. This is one reading and its confirmation, not rounds of review.

Tasks are cut only from a `ready` specification; they refer to its criteria as `- [ ] AC-N`,
and every criterion is in some task.

The owner is not asked to approve a specification. The owner is asked when it would go beyond
the roadmap item, or when a choice costs money, ties the project to a vendor, cannot be
undone without losing data or users, or changes what the owner will see.

## From specification to code

The Implementer builds what is written. Where the specification is silent and the code or a
stated rule gives one obvious reading, the Implementer takes it and writes it into the
`Deviations:` line. Where the reading would decide what is stored, who may call or what a
criterion speaks of, the work that depends on it stops and the gap is reported.

In a task that has a specification the Implementer's entry in the "Work log" ends with the
line `Deviations:` — `none`, or what was built differently and why.

## Changing a ready specification

- A correction after which nothing built has to change — a wording, a stale reference, a
  reading that held — is made in place and named in the "Work log" of the task at hand.
- Any other change: the Orchestrator sets `status: draft`, the Architect corrects the text, and
  it becomes `ready` again by a reading of what changed. Open tasks cut from it wait
  meanwhile — the check reports them — and only what the change touches is accepted again.

## What the check script checks

`gm.py check` verifies, for every specification, the header — `id`, `title`, a `roadmap` item
that exists, `status` that is `draft` or `ready`, `created`, `updated` — and the criterion
headings: a heading that starts with `### AC` and is not of the form `### AC-N · statement`
is an error, and so is a number used twice.

For a `ready` specification it also verifies that the sections "What we build", "Acceptance
criteria", "Scope of change" and "Open questions" are present, that there is at least one
criterion, that every criterion has "Verified by" and "Passes when", and that "Open
questions" has no `[blocking]` line.

For tasks it verifies that a task in `tasks/backlog/` or `tasks/active/` names only a `ready`
specification; that every `AC-N` a task refers to exists in the specification it names, and a
task that refers to criteria names a specification; that once any task names a `ready`
specification, every criterion of it is referred to by some task that names it; and that a
done task that names a specification has its `Deviations:` line.

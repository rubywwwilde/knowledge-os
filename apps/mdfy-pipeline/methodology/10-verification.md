# Acceptance

A result is accepted when an agent who did not build it has set four things against each other
and found that they agree: the specification, the application driven through its interface,
the log and the stored state of that run, and the change itself. Together they answer one
question: is what the specification says built?

After a feature or bug fix, the independent Verifier acts as a user: follows a declared
human-readable scenario on the actual application through HTTP, MCP or UI and judges its
answers against the requirements, correlated logs and independently read stored state. When
LLM behavior is part of the requirement, this uses actual model requests, not scripted answers.
An isolated stand with synthetic user data is suitable if the real entry point and relevant
application behavior remain intact. Mocks show the substitute, not the real dependency.

Author-written tests and automated regressions are auxiliary guards, never acceptance proof
on their own. A document-only task is accepted by reading and its named commands; a CLI or
library uses its own interface. No model call is needed where model behavior is not involved.
For a task with no specification, its criteria stand in the specification's place.

## The agent interface

Every application has an interface through which an agent can call each of its functions and
see what came of it. It is built together with the function, so that nothing has to be
accepted by reading code alone.

- **An application that keeps running** — a service, a backend, a worker — exposes a server
  of the Model Context Protocol (MCP) by default; its tools are the interface. An application
  that already has a programmatic interface an agent can list and call may use that instead,
  by a decision record of the project.
- **A command-line program** is its own interface: its commands, its output, its exit code.
- **A library** is reached through a small program kept in the repository that calls its
  public functions.
- **An application with a screen** is driven through what the screen exposes to automation,
  and the service behind it through that service's own interface. How the screen looks is for
  a person.

A tool reaches the product through the same entry point that a user's request takes and holds
no logic of its own. Tools that exist only for checking — they put data in place, reset the
state, read what is stored — are switched off outside development and test. Where the
interface runs in production, it stands behind the same control of access as the product.
`AGENTS.md` says how to start the application, how an agent connects to its interface and how
to get the log of a run.

## The pass

1. **The requirement.** Read the specification and the criteria of the task. For each
   criterion write the user scenario that exercises it: ordinary user inputs and actions,
   expected answers, trace and state. Write it before reading the change, so that it tests
   the requirement rather than the author's implementation. Reuse valid prior evidence
   where the relevant behavior and conditions are unchanged; focus new runs on the change
   and affected regressions.
2. **The run.** Use a known, authorized starting state and run the required scenarios through
   the actual interface as a user would. Lightweight startup or observation glue is allowed;
   it must not supply successful answers or decide acceptance. For each, all must agree: the
   answer; the trace — the events of that very call, found by its identifier
   ([07-ldd.md](07-ldd.md)); the state, read where it is stored by a means the change did not
   add. The Verifier reads the log itself. An answer "done" with no trace of the work, or
   with a state that did not change, is a defect. What a run showed is saved before a rerun
   or a rebuild can overwrite it.
3. **The change.** Read what was changed against the specification: it stays inside the
   scope, the `Deviations:` line is true, nothing added for debugging is left, the map and
   `AGENTS.md` still tell the truth. Check affected regressions. A new automated harness or
   full SDK campaign is not required merely to accept a user scenario; use one when the
   change makes it relevant.
4. **The verdict.** Accepted or rejected, written into "Evidence" with what was run and what
   was seen for each criterion. A criterion is ticked when its scenario passed and its
   evidence is written.

Use applicable owner-granted access and budget without asking for the same approval again.
Time takes priority over saving calls: do not substitute mocks or defer the real run merely
to reduce cost. Missing access, authority or budget leaves the behavior explicitly unverified,
not passed. This rule grants neither unlimited spending nor production or external effects.

## What the pass is bounded by

The pass is not a search for every defect the code could have.

- **The specification.** Scenarios come from its criteria and the rules it states. What it
  does not state is not attacked; a case it should have named is a finding.
- **Trust.** `AGENTS.md` says, under "Trust", whom and what the product trusts and where
  input arrives from outside that trust. Where it says nothing, the product trusts the
  account it runs under and whatever that account can already write, and does not trust what
  arrives through an entry point. A failure that needs a trusted party to act against the
  product is neither a scenario nor a finding. An accident inside the trust — a moved folder,
  an interrupted write, a file where a folder was expected — is.
- **The verdict.** A task is rejected when a criterion does not hold or a rule the
  specification states is broken, or when the run showed data lost or damaged, or a failure
  that passed silently. Anything else found is a finding: it is numbered in "Evidence" and
  the task is accepted. The Orchestrator adds the findings to one standing task in
  `tasks/backlog/` for the roadmap item, where they wait.

## What stays behind

- **Evidence**, in the task file: for each criterion the scenario, the answer, the trace and
  the state read back; which state of the code was checked — the commit, or the base
  revision when the work is not committed; the findings; the verdict.
- **Recorded scenarios.** The Verifier saves the human-readable scenario and actual result
  in the repository: user inputs and actions, expected and observed answers, correlated
  events and state. `AGENTS.md` names their location and, for automated scenarios, how to
  run them. Automate useful regressions; an agent-free runner is not a condition of
  acceptance. Expected behavior changes only with the requirement that authorizes it,
  never merely to make a scenario pass.
- **A defect report**, in "Evidence": the criterion or the rule that is broken; the exact
  calls, from a known starting state; what was expected and what was observed; the first
  failure event in the log, or the event that is missing. The Verifier does not repair what
  it finds.

## What a person has to see

Some things the interface cannot show: how a screen looks and feels, a real device, an action
with money or with other people's accounts. For these the Verifier prepares the scenario and
the owner runs it ([03-workflows.md](03-workflows.md), "Acceptance by the owner").

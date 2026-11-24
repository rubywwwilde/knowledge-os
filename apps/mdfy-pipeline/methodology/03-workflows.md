# Workflows

Starting and ending a session are in [README.md](README.md). Here is the rest of the way of
working. It says what has to be true at each step; how to get there is the agent's judgement.

## From vision to tasks

1. **Vision.** The owner tells what is wanted and why. The agent prepares a draft of
   `docs/VISION.md` and sends it for approval with a request in `OWNER.md`.
2. **Roadmap.** The Orchestrator breaks the vision into outcomes and proposes an order: Now,
   Next, Later. The owner approves.
3. **Specification.** For a change of behaviour in an item from "Now" the Architect writes a
   short specification before the code: a draft, read once by a Verifier, then `ready`
   ([08-specification.md](08-specification.md)). A change that alters no behaviour — a
   rename, a document, a setting — goes without one.
4. **Tasks.** The Orchestrator cuts the work into tasks. A task is suitable if it can be done
   and accepted within one session.

The owner's approval is needed at steps 1 and 2. Specifications and tasks are the agents' own
within the approved roadmap; what goes beyond it is an owner request.

## Executing a task

1. **Selection.** The Orchestrator takes a task that belongs to "Now" and moves it to
   `tasks/active/`.
2. **Implementation.** The Implementer builds what the task and its specification say, in the
   paths it was given, and keeps the "Work log". Code that runs reports what it does
   ([07-ldd.md](07-ldd.md)) and can be reached through the agent interface
   ([10-verification.md](10-verification.md)). Useful regression tests guard against later
   changes; they do not establish acceptance. In a task that has a specification the Implementer's entry in the
   "Work log" ends with the line `Deviations:` — `none`, or what was built differently and
   why. A task that touches code goes to an Implementer even when it changes no behaviour;
   the Orchestrator writes only its own documents.
3. **Acceptance.** After a feature or bug fix, a Verifier who did not write it follows the
   declared user scenario on the actual application through its real interface. Actual LLM
   requests are required when model behavior is involved. Answers, correlated logs and
   independently read stored state must meet the requirements; the scenario and result
   are retained ([10-verification.md](10-verification.md)).
4. **Correction.** A rejected task goes back to the Implementer with the way to reproduce the
   defect. Find the cause from the log, then rerun the actual failed scenario and affected
   regressions ([07-ldd.md](07-ldd.md)); author tests alone cannot close it. A defect that
   two rounds did not close goes to another Implementer.
5. **Closing.** The Orchestrator sees that the map, the decisions and the lessons are up to
   date and moves the task to `tasks/done/`.

Rules of the cycle:

- An error is fixed at its cause, not at its symptom. If the cause lies outside the task, a
  separate task is created and the "Work log" says so.
- A task that turns out larger than one session is cut up, not stretched.
- What acceptance found beyond the criteria and did not reject starts no work by itself: the
  Orchestrator adds the findings to one standing task in `tasks/backlog/` for the roadmap
  item, where they wait for a reason to take them up.

The methodology does not prescribe what to launch agents with or which models to use.

## Acceptance by the owner

Needed when a criterion cannot be checked without a human: the feel of an interface, a real
device, an action involving money or other people's accounts.

1. The agents close everything they can check themselves and record the evidence.
2. The Orchestrator creates in `OWNER.md` a request of type `acceptance` with a step-by-step
   scenario: what to open, what to do, what should result.
3. The task stays in `tasks/active/` with the `blocked_by` field. Work goes on with other tasks.
4. The owner's answer is recorded in the request. "Accepted" closes the criterion: the
   Orchestrator ticks it and names the request in "Evidence". A remark turns into a defect or
   into a new task.

## Deployment

If the project is deployed anywhere, the steps and the rollback are described in
`docs/runbooks/`. A deployment counts as done after a check on the target environment; its
result is recorded in the task's "Evidence", and the new state of affairs in `docs/STATE.md`.
A change that is deployed but switched off by a flag is listed in `STATE.md` with the flag's
state on each environment.

## Drift audit

A check that the memory has not drifted from reality: after every five closed tasks (the check
gives a reminder), before a new roadmap is approved, and when the start of a session revealed a
serious discrepancy. It is done as the Orchestrator of a session of its own, best by an agent
that did not run the last few sessions. It runs what `docs/STATE.md` says works, reads the map
against the code, looks for roadmap items in "Now" without tasks, for tasks long untouched and
for owner requests that lost their meaning; it corrects the documents that describe, creates a
task for each breakage, and sets `audited` in the header of `STATE.md`.

## Lessons

1. An agent hits a pitfall or finds a technique — an entry in `docs/LESSONS.md` in the same
   session.
2. A lesson about the methodology itself — a rule is missing, a rule gets in the way, a rule
   costs more than the failure it prevents — also becomes a task in the methodology
   repository.
3. The methodology is changed only there. A project receives the change by updating its copy.

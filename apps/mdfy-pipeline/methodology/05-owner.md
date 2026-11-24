# Owner

The owner is the human who owns the product. The owner does four things:

1. Sets and changes the vision.
2. Approves the roadmap and changes to it.
3. Provides what an agent cannot obtain itself: access, keys, payment, actions in the owner's
   name.
4. Accepts the result where a human is needed.

Everything else the agents decide themselves within what has been approved. Technical questions
that can be answered from the code, the documents or a sensible default are not brought to the
owner.

## OWNER.md

The only file the owner is obliged to read. Each request is a section with the heading:

```
## Q-NNN · type · status · short summary
```

**Type:**

- `decision` — a choice or approval is needed;
- `access` — access, a key, payment, an action in the owner's name is needed;
- `acceptance` — acceptance by a human is needed.

**Status:**

- `open` — waiting for the owner;
- `answered` — the owner has answered, the agent has not yet acted on it;
- `closed` — acted on.

The template for the body is [templates/owner-entry.md](templates/owner-entry.md).

## How to phrase a request

A request must be readable without the session's context and closable with one short answer.

A request has the fields of the template. For writing it:

- **What is needed** — one sentence.
- **Options** — for `decision`: two or three options and one line on the cost of each. For
  `acceptance`: the scenario — what to open, what to do, what should result. For `access`: the
  variable name and the place of storage, not the value.
- **Recommendation** — which option the agent would choose itself and why.
- **Blocks** — the identifiers of the tasks that are waiting for the answer, or
  "nothing".

One request is one question. Two decisions are two requests.

## How the owner answers

The owner writes the answer in the "Owner's answer" field and sets the status `answered`. If the
owner answered in conversation with an agent, the Orchestrator transfers the answer into the
request with the date: verbatim, or as a marked translation if the owner did not
answer in English.

When the answer has been acted on, the Orchestrator appends what was done and sets `closed`.
Closed requests are not deleted: the vision, the roadmap and the decisions refer to them.

## While there is no answer

Work does not stop. A task that is waiting for an answer gets `blocked_by` and stays in
`tasks/active/`; the Orchestrator takes the next independent one. If no independent tasks remain,
this is recorded in "Next step" in `docs/STATE.md`.

## Secrets

The values of keys and passwords go neither into the repository, nor into `OWNER.md`, nor into
task files. In the repository there are only variable names, `.env.example` and a description of
the place of storage in `docs/runbooks/`.

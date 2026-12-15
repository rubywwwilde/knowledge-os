# Owner

The owner sets the vision and checkpoints, approves the roadmap and changes,
provides access, keys, payment and actions in their name, and accepts results
requiring human judgement. Within authority, agents settle routine questions
from code, records or sensible defaults.

Use the latest applicable grant together with project instructions and the
assignment. Preserve who may act, workspace, permitted effects, limits and
stop conditions in `OWNER.md`, including later restrictions and revocations.
A priority alone grants no permission. Honour existing approval within scope.
Stop affected work when authority ends or is unclear.

Challenge a proposal only over concrete conflicts with goals or constraints,
significant risks, unjustified complexity or a materially better alternative.
Raise these before dependent work. Explain the consequence and recommend a
course. Respect the owner's informed choice within the grant.

## OWNER.md

This is the only file the owner must read. Give each request a heading
of the form `## Q-NNN · type · status · short summary`.

- `decision` asks for a choice or approval.
- `access` requests access, a key, payment or action in the owner's name.
- `acceptance` asks for human judgement.

## How to phrase a request

Use the [template](templates/owner-entry.md). Open one self-contained question
per request with status `open`. Make a short answer sufficient.

- **What is needed** — one sentence.
- **Options** — viable choices and costs for a decision. For acceptance,
  say what to open, do and expect. For access, give only the variable name
  and storage location.
- **Recommendation** — the agent's preferred option and why.
- **Blocks** — waiting task identifiers or “nothing”.

## How the owner answers

The owner fills “Owner's answer” and marks the request `answered`.
For a conversational answer the Orchestrator does this with the date,
verbatim in English or as a marked English translation. After acting on
the answer, append the result and mark it `closed`. Retain closed requests.

## While there is no answer

Keep dependent tasks in `tasks/active/` with `blocked_by` naming the request.
The Orchestrator continues independent work. If none remains, explain the
wait in “Next step” in `docs/STATE.md`.

## Secrets

Keep keys and passwords out of all project records. Use only variable names,
`.env.example` and storage locations in `docs/runbooks/`.

---
id: DEC-012
title: An instruction spoken to others in a recording is shown as an instruction, not as a task
status: accepted
date: 2026-11-23
decided_by: owner
---

## Context

In the invented meeting a speaker tells the others what to do, and nobody accepts the work or is named. Both live descriptions under [SPEC-011](../specs/SPEC-011-readable-timed-speech-guide.md) published each of the four directives as an `action` outcome with no actor. Together with the two first-person promises that made six actions, and in one run they left no Brief room for the conditional proposal. The shared native prompt already keeps manual and recipe instructions out of actions unless a concrete follow-up is documented, but the speech route did not apply that rule to directives spoken in a conversation.

## Options

- **(a)** Describe such an instruction in the Brief and Contents as an instruction. A task appears only when someone accepts the work or it is assigned to a named person or role as work after the moment. Notes made from text already follow this rule.
- **(b)** Keep listing every spoken instruction as a task. It is simpler for the model, but "task" stops meaning work somebody owns, and the Brief fills with directives.

## Decision

Option (a), the Architect's recommendation. The owner was asked on 2026-11-23 (OWNER.md Q-012): "Show an instruction spoken in a recording as an instruction, not as a task?" The owner answered (translated): "Yes, as an instruction."

## Consequences

- The speech instruction tells the model this rule.
- A first-person promise, conditional or not, remains an `action` with a null actor.
- Acceptance forbids an `action` outcome for an unaccepted instruction to unnamed others.

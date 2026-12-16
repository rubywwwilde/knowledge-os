---
id: T-169
title: A stop between a Lake retype and its ledger row is not read as the owner's
status: backlog
roadmap: R-07
created: 2026-12-16
updated: 2026-12-16
---

## Goal

[T-131](../done/T-131-the-graph-reads-the-owners-type-change-back-into-its-store.md) made every graph command that reads the
Lake read an owner's type change back into the store as an owner row
([SPEC-122](../../docs/specs/SPEC-122-the-graph-reads-the-owners-type-change-back-into-its-store.md)). The graph's own type
changes write the Lake first and the store's record of the change second, so a stop between them leaves the Lake changed with
nothing in the store to say the code made the change. The next command then reads it back as the owner's, and the type is held for good.
SPEC-122's Known limits name both windows:

- between a rule's `set_type` and its ledger row (`enter._retype`): the rule's type is held as the owner's;
- between `retype undo`'s `set_type` and its store write (`ledger_commands.py`): the undo's type is held as the owner's, and
  the rule row stays not undone. This window also holds the undo's withdrawals (`widening.withdraw`, whose `set_status` writes
  the Lake before the store), so a stop inside it can leave some memberships and links withdrawn as well.

The task starts with a design step, written in its own spec: the graph records the change it is about to make before the Lake
write (for example an intent row), and a Lake type that differs from the index with no such record is the owner's.

After this task a stop in either window is recognised as the code's own unfinished change at the next command, which finishes
or records it as the code's, and no owner row is written for it.

## Acceptance criteria

- [ ] The task's spec, read by a Verifier before code, says how a stop is told from an owner's change (the record written
      before the Lake write) and what the next command does with an undo stopped among its withdrawals.
- [ ] A stop in either window, made by the fake Lake's stop after an event, is followed by one command that writes no owner
      row and leaves the ledger, the memberships and the links as the completed change would have (a rule row, or the rule
      row undone with its withdrawals).
- [ ] A Lake type that differs from the index and has no record of the graph's own change is still read back as the owner's,
      also when the owner changes it inside a window.
- [ ] The test that today pins the first window as a known limit is changed to this behaviour, and a test covers the second.

## Evidence

## Work log

- 2026-12-16, Orchestrator: created at the product session's word, when T-131 closed (its Finding 3, SPEC-122's Known limits).
  Why it can wait: both windows open only when the graph process stops between its Lake write and the store's record of
  the change (for the undo, with its withdrawals in between); nothing is lost (the Lake holds a type the code had decided, and the owner can change it in the app); the fix
  needs a record of the change before the Lake write, a design step beyond T-131's fix under the owner's freeze of new
  functions of 2026-12-15. Return trigger: an `OWNER_RETYPE_READ` seen in a log after a stopped or failed graph command, the
  next change to `enter._retype` or `retype undo`, or the end of the freeze.

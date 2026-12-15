---
id: DEC-091
title: Publication takes over the books typed Work (option b), chosen by SPEC-104's measurement; a Publication needs a publisher, or an author and a citation
status: accepted
date: 2026-12-15
decided_by: architect, by the rule SPEC-104 B6 fixed before the run; the product session for the middle Publication rule
---

## Context

A graph that already holds books typed them Work, and the released Publication type narrowed only Product, so it reached none of
them: on the acceptance's lantern note 0 of 2 books became Publications. SPEC-104 part B laid down two ways to mend it and a
measurement to choose between them, with its bars and its rule stated before it was run (B6):

- P1 gold publications typed Publication (at least 4 of 5, both lantern books);
- P2 gold links on the Lake (at least 10 of 15, and at least 6 of the lantern note's 9);
- P3 no duplicates; P4 no wrong types (the decoys); P5 the phase-3 books; P6 no `type_conflict` and claims on the two notes.

An option passes when P1 to P6 all hold; when exactly one passes, it is chosen. AC-19 measured both options first; both failed P4 on
the same planned work, which led to B9 (a Publication needs support from links). AC-26 then measured both again with B9 to B12, and
the product session replaced the stricter support rule with the middle one (B9.1) before the result below.

## Options

- (a) SPEC-104 B1: Product's definition says it includes a published book until Publication is released, so a book is typed Product
  and Publication's narrowing of Product retypes it. Not chosen: it fell short of P2's bar on the lantern note, and it changes a
  definition every model reads on every store without the pack.
- (b) SPEC-104 B2: Publication takes over objects of exactly the types it narrows, Work among them, and narrowing becomes exact, so it
  never reaches a Task, Project, Meeting or a subtype. Chosen.

What each risks and what each leaves on a store that already holds books as Work is weighed in SPEC-104 B7.

## Decision

Option (b), by B6's rule: (b) passes P1 to P6, and (a) fails P2 on the lantern note (5 of 9, below the bar of 6). Exactly one option
passes, so the tie rule was not used.

| Option | P1 | P2 | Lantern P2 | Other bars |
|---|---|---|---|---|
| (b), run 2 (tree `a55fd001`) | 5 of 5, lantern 2 of 2 | 13 of 15 | 7 of 9 | P3 to P6 hold: lantern claims 22, reading-list claims 17, `type_conflict` 0 |
| (a), recounted under the middle rule from its drafts | 5 of 5 | 11 of 15 | 5 of 9 (bar 6) | P3 to P6 hold in the record; `publisher-plans.md` not read |

- (b) missed two lantern links: `developed_by` Lantern School → Oren, and `part_of` Threefold Listening → Lantern School.
- (b) typed "Lamps on the Quay" a Publication. That is the middle rule's known limit (a planned book whose publisher is named),
  counted on its own line, not as a P4 fault.
- Of (a)'s four missing lantern links, the backfill never proposed three, and one was dropped `out_of_range`.
- Spend: USD 0.631, against a cap of USD 0.70 for both options. The product session raised it from AC-26's USD 0.55, as the planning session's record shows, once the stricter-rule figures showed that both options would come to about 0.60.

**How far these figures go.** Each option was judged on a single run, and the model's answers vary from run to run (B6, "One run
decides"). (a)'s figures are not from a run under the middle rule: they are a recount, from (a)'s own drafts of its run under the
stricter rule, that counts its 3 lantern links held as `publication_held` as written. (a) was not re-run on a build with the middle
rule. (a)'s run never read `publisher-plans.md`, the note with the decoy "Lamps on the Quay", since that note was added after it,
so the known limit was measured on (b) alone. (b)'s figures are from a fresh run on that build.

**A void run.** (b)'s first run was set aside for a procedure error: the model offered four object types that name concepts, and
only Teaching was merged into the pack's entry, where B6's order merges each such type. P2 came out 10 of 15 on that run. Run 2 was
made fresh on a new stand, and its figures are the ones above.

**The middle Publication rule**, chosen by the product session: a Publication needs, from the same run, a publisher, or an author who
is not the owner together with a citation to or from a supported publication. Its reason, in its words: "stricter lost gold books on a
single model miss, and middle admits everything stricter admits". Its known limit, accepted: a planned work whose
publisher is named becomes a Publication, the owner's own included. The rule, its reason, its evidence and its limit are set out in
SPEC-104 B9.1.

## Consequences

- Only (b) is committed. (a)'s working copy is discarded, and B1 stays in SPEC-104 as history, marked not chosen.
- A book typed Work by an earlier run can now become a Publication when a later run supports it, and a narrowing reaches only the
  types Publication names, never a Task, Project or Meeting.
- The next task of this line builds the inbox entry "Publication also takes over Work" for a workspace where Publication is already
  released (SPEC-104 B8) on top of (b), which already makes narrowing exact.
- A planned book with a named publisher can be typed Publication. Publication's definition, which the model reads, is what keeps it
  out; the decoy "Lamps on the Quay" measures it on every run of the material. What the owner can do depends on how the object came to
  be a Publication. One made new as a Publication, as "Lamps on the Quay" was on (b)'s run, has no retype for `retype undo` to act
  on, and no `kos-graph` command or inbox action changes its type: the owner changes it on the object's page in the app, with its
  type select (or the app's MCP tool `set_type`, which calls the same `Objects.setType`). Code then leaves it: a later retype by code runs only while the object's Lake types are exactly those code expects,
  and otherwise is skipped `type_changed`. One that a run retyped to Publication is listed by `retype list` and set back, and kept
  back, by `retype undo`.
- Known limit, open as T-131: the graph's own store does not read the owner's change back. After the owner sets such a book to Work
  or Product in the app, the Lake is right (the object keeps its ID, its values and links, and the event log records the change),
  but the next run that names the book still tells the model it is a Publication, matches and joins by that type, and judges a link
  that names the book by ref against Publication's range. This holds for every type the owner changes in the app. T-131 comes before
  any graph run on the owner's real workspace, so that the owner's corrections there hold.
- The margin is one run wide. If a later run of (b) falls below a bar, the bar and the run are compared again before anything else
  is concluded.

---
id: DEC-090
title: A recording the Harness described goes to the graph's Harness route by the transcripts rule, not refused
status: accepted
date: 2026-12-14
decided_by: owner
---

## Context

A recording that Enrich describes on the Harness route becomes a note whose header says `kind: media`. The graph read such a note as
`text`, so a transcript went to the graph's model under the text rules, without the rule naming `transcripts` that every transcript
needs, and was stored as text. SPEC-104 part A reads it as a transcript from now on. The graph's Harness route then meets a
transcript, and SPEC-089 had chosen that "the first profile sends text only": the Harness route refused every note that was not
text (`harness_material_refused`), while the direct route asked the egress question with its material and ran when a rule allowed it.

## Options

- (A) Keep SPEC-089's refusal. A described recording is never sent on the graph's Harness route; it is read only on the direct route,
  by the transcripts rule. Lost: with the Harness route as the app's route for the graph, recordings would never enter the graph there
  even when the owner's rule allows them, and the two routes would differ on the same note for a reason that is not the owner's rule.
- (B) The Harness route asks the egress question with material `transcripts`, for its job and for the direct job when the two name
  another provider or model, and runs when a rule allows it, as Harness Enrich does for a recording. Chosen.

## Decision

The owner answered on 2026-12-14: "B: yes, by the rule". The graph's Harness route treats a recording as the direct route does: the
models file's rule that names `transcripts` for the provider and model decides, and without it the note ends `skipped`
`transcripts_not_allowed` with nothing sent. `harness_material_refused` remains only for a material that is neither text nor
transcripts. This amends SPEC-089's choice "the first profile sends text only" (SPEC-104 part A3).

## Consequences

- Whether a recording reaches the graph is one setting the owner already keeps, the same for Enrich, the graph's direct route and its
  Harness route: no second switch to learn or to forget.
- A workspace whose rule names `transcripts` for the graph's provider and model sees no change for recordings. One whose rule does not
  name them stops sending recordings to the graph, and their names are withheld from other notes' known-object blocks; objects already
  made are not changed (SPEC-104 A5).
- A recording sent on the Harness route goes as a text note goes: its eligible text as `SOURCE.md` in the pinned sandbox, under the
  same pass bounds of time and money.

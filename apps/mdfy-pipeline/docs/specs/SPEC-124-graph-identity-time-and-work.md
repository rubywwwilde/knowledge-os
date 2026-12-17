---
id: SPEC-124
title: Keep explicit person aliases together, distinguish replacement dates and avoid redundant conflict checks
roadmap: R-07
status: ready
created: 2026-12-17
updated: 2026-12-17
---

## What we build

An agent reading a fresh graph should find a person's roles under an explicitly documented
nickname and the effective day of a rescheduled event with its prior day preserved.
The observed split spans sources. The snapshot cannot tell whether extraction omitted an
alias or matching refused it. The existing matching guards distinguish hints from strong
forms. Recover a missing explicit binding during extraction, before it becomes a second
identity. Leave existing Lake identities alone.

The ordinary single-value rule treats different values asserted for overlapping spans as
contradictions. The observed date pair has one correction quote and one assertion day.
Represent the transition before projection using existing end and start semantics.
Changing the general winner tie-break would also hide unrelated disagreements.
Separately, rules.contradiction_pairs visits every pair even when all values agree.

## Acceptance criteria

### AC-1 · An explicit nickname carries roles across notes without guessing identity

- **Verified by:** Run kos-graph process with controlled extraction responses and an
  isolated test Lake. Supply a note explicitly introducing a full name and nickname
  in the same passage (including a direct “also known as” form), then a note naming
  only that nickname. Omit the alias from the first returned object, retain the
  full name and verified passage. Repeat with the nickname already indexed first
  and the full introduction second. Check export, history --all --json with an
  as-of day, independent index, source claims and Lake values.
- **Passes when:** With one unambiguous eligible identity, either order yields one
  person reachable by both names, both roles attached to it and each quote attributable
  to its own source. Replaying unchanged input adds no duplicate. Explicit evidence
  must bind both forms locally. Mere proximity, a shared job, a bare handle, an
  ungrounded model suggestion, conflicting candidates, hint alone or two established
  identities cannot authorize a new automatic join. Preserve owner, script, type,
  weak-form, second-look, trash and egress safeguards. Use unseen names and roles.
- **Trace:** Correlate NOTE_RUN_STARTED, DRAFT_STORED and NOTE_RUN_FINISHED with
  a count or decision reason for explicit bindings and abstentions, without names.

### AC-2 · A dated correction retains the old date and projects its replacement

- **Verified by:** Process two different day values for the same single-valued event
  date backed by a common verified passage explicitly moving the event from one day
  to another on a known correction day. Supply overlapping point assertions.
  Reverse the item order, move both earlier and later in separate cases, and exercise
  a Russian and an English construction with independently chosen dates. Compare
  history on and after the change, graph export, stored statuses and Lake projection.
- **Passes when:** The old day ends at the change and is superseded, the replacement
  is current and projected, both keep their provenance, and the pair creates no
  contradiction. The correction day differs from both scheduled days. No fabricated
  earlier knowledge. With no explicit direction, unclear dates, an unrelated deadline,
  different subjects, a negated move or missing change day, retain ordinary rules.
  An independent overlapping disagreement remains visible. Restart and replay
  preserve the result.
- **Trace:** Record the transition count by run. Compare STATUS_CHANGED when changed,
  PROJECTION_WRITTEN or PROJECTION_UNCHANGED and CONTRADICTION_FOUND for real conflicts.

### AC-3 · Equal values do not incur quadratic conflict work

- **Verified by:** Count inspected pairs for groups of 500 and 1,000 equal assertions
  with distinct keys, then interleave other values and explicit boundary dates.
  Compare with an independent exhaustive reference on mixed small groups and observe
  production projection and history on repeated source support.
- **Passes when:** No traversal of equal-value pairs in the uniform case. Work there
  grows linearly, including preparation. Exact conflict pairs, deterministic ordering,
  support, statuses, history and projection match the reference after AC-2 normalization.
  Do not discard distinct provenance. Report work counts separately from wall time.
- **Trace:** Correlate the instrumented comparison count with group size in the
  verification record and check projection events as in AC-2.

## Scope of change

Graph extraction, matching, group computation and checks. No automatic historical repair,
schema migration, change of default graph use, new tools, broadened access or altered
Harness retry, idle, settlement or spend rules. The module's stdio MCP exposes inbox
operations separately. Discover tools and check an unaffected inbox read alongside CLI
verification. Where the app is available check the resulting object in the graph UI
and the existing agent read path separately. Record missing integration checks.
Controlled drafts prove deterministic behavior only. Real extraction, paid latency
and answer gains require separate authorized measurements. The conflict work check
makes no claim about reducing model passes.

## Open questions

2026-12-17 · Independent Verifier. No blocking findings, zero corrections. Checked matching guards and time rules. Verify history before the correction as well as on its day, since an unbounded end assertion can imply earlier knowledge.

# Verify text fragments, chapters and whole-source synthesis

Run from the module directory in the locked Python environment. Each command
needs a new workspace outside the repository. The live runner uses the actual
Knowledge OS start command, a watched folder, the local Door and the configured
text role. Set `MEMORY_OS_TEXT_MODEL=gpt-6.1-terra` and
`MEMORY_OS_TEXT_ENDPOINT=https://api.openai.com/v1` in the process environment,
load the provider key through the authorized local launcher, and leave the
page role disabled.

```sh
.venv/bin/python -B scenarios/check_semantic_text.py NEW_LIVE_WORKSPACE
.venv/bin/python -B scenarios/check_semantic_text.py NEW_GROUPED_WORKSPACE --only return.md --qa-group-records 4
.venv/bin/python -B scenarios/check_semantic_text.py NEW_LITERAL_WORKSPACE --mode controlled
.venv/bin/python -B scenarios/check_semantic_text.py NEW_RESTRICTION_WORKSPACE --mode restricted
.venv/bin/python -B scenarios/check_semantic_text.py NEW_FALLBACK_WORKSPACE --mode fallback
.venv/bin/python -B scenarios/check_semantic_text.py NEW_HISTORY_WORKSPACE --mode historical --history-data V1_TEXT_DB V1_PDF_DB FAILED_TEXT_DB
.venv/bin/python -B scenarios/check_text_private_rehearsal.py NEW_REHEARSAL_WORKSPACE
```

The three historical databases are existing fictional instances. The history
probe works on new local SQLite backups and compares their persisted note rows
before and after authenticated HTTP reads. The grouped probe sets a fan-in of
four on top of the normal size grouping to exercise multiple real synthesis
calls with a stable, relatively short fixture. Its discovery windows, model
requests, reduction validation and publication use the real implementation.

The gold topics, passages, outcomes and exclusions live with the [fixtures](semantic_text_fixtures.py).
The source and semantic comparisons were set before inspecting the model notes.
The only fixture adjustment during the run assigned the blank line following a
source metadata block to the eligible range. Its bytes and gold stayed fixed.

The independent runner compares normalized source bytes with every marked
fragment and computes the unmarked digest. It parses the Markdown with
Markdown-it, checks every chapter row against its fragment anchors and verifies
every native coordinate against the source. It compares the note and rendered
body digests with the Host, Door, SQLite, publication events and result trace.
The historical transport observer `semantic_text_audit.py` was available in this directory at
revision `eb873f8` and retired in `1ee59a0`. Before live dispatch, it checked the
recipient, role, local metadata exclusion, complete ordered discovery text,
synthesis fragment ranges, and the origin of compact evidence references. It
writes aggregate counts, leaving the transport packet and credentials in memory.
Use `--capture-replies` to keep model responses to these fictional fixtures in
the isolated workspace for diagnosis.

## Short synthetic watch results

| Source | Fragments | Chapters | Outcomes | Native evidence checks | Host verification, 2026-11-20 UTC |
| --- | ---: | ---: | ---: | ---: | --- |
| Interview | 2 | 2 | 0 | 27 | 21:08:23.283 |
| Disagreement | 3 | 3 | 6 | 50 | 21:17:43.930 |
| Lecture and Q&A | 2 | 1 | 0 | 27 | 21:11:52.799 |
| Planning | 1 | 2 | 6 | 42 | 21:18:22.884 |
| Sparse observation | 2 | 2 | 0 | 9 | 21:10:39.586 |

Each completed attempt sent one discovery and one final synthesis request. The
interview retained the conditional order of ventilation and watering and the
final untreated control-bed finding, with evidence for both. The disagreement
kept the paper-card accord separate from the contested scanning proposal and
left the sensor suggestion unaccepted pending inspection. It recorded the
later adoption of the sign-out ledger trial, limited to the trial, and left
checkout replacement unresolved. Both parties' statements support the adoption.

The lecture retained the inlet's effect on response speed and the falling tide
reversal that distinguishes lag from constant bias. The two explanations shared
one chapter and retained their separate evidence in the synthesis. The title,
byline and date had grounded credits. The authored fence and link stayed in
the body. The planning note preserved the dry-week target as a goal and
the condition barring connection of the vault. It reported the meter
calibration with its owner and due date, the alarm test with its owner and no
due date, and the assigned hatch inspection with unknown speaker, owner and
date. Wrench clearance remained open. The sparse note had two explanatory
chapters and no outcome block, concepts or mentions.

The controlled success used two fragments and published one substantive local
concept and one literal person mention. The sparse fragment contributed neither.
An authored marker lookalike forced the generated anchors to use a different
prefix. Model strings bearing a heading, a link, a remote image and a script
appeared as literal text. The Markdown token stream contained only the renderer's
expected headings, marker comments and local links. The describe trace recorded
two fragments, one chapter, one overview statement and one outcome. The describe
unit committed the same digest that the host verified and the change feed
reported.

## Compatibility and dispatch rehearsal

Two new watches of identical fictional bytes verified the exact same base note
under `model_not_configured` and `section_map_invalid`. The absent role skipped
description. The malformed reply produced one discovery request, reached
model response parsing, then failed before synthesis. Both describe units left
the original conversion as the only note write. Host, Door, SQLite, the
durable events and the correlated conversion digest agreed.

An independent rerun of `check_text_acceptance.py` passed the full controlled
matrix, including 61,012 eligible bytes across 13 discovery windows. It
verified invalid schema, required evidence, chapter references, and an
absorbed marker, as well as deadline exhaustion and output size rejection.
Interruption recovered the same epoch. Explicit restart advanced the epoch
and retained earlier history. Missing and changed source files triggered no
model dispatch.

The historical probe reopened one v1 text note, one v1 PDF note and one failed
text attempt. Authenticated reads and the event feed agreed with SQLite.
Reopening left the persisted notes and events unchanged. The standalone controlled PDF
evidence scenario and interruption/restart scenario passed. The real watched
mixed PDF retained version 1, one section, one native claim and one page-model
claim. Its egress was one image call, one discovery and one synthesis. The last
two requests contained no visual text.

The wrong digest, wrong model, wrong recipient and digest-matched PDF under
text-only scope generated zero provider requests. The diagnostic rehearsal
verified one locally successful note, one refused watch source, one unsettled
source and one fallback. None of its fictional sentinels appeared in the 101
vetted trace records or the aggregate export.

The first real interview and lecture reached Door publication but the Host
rejected YAML aliases in the final note. Replays passed after the serializer
stopped writing aliases. The first lecture replays surfaced the missing printed
credits and a chapter based on literal source syntax. The corrected lecture
appears in the table. The planning recheck used neutral link labels so the
date of one task never labels a different undated task. An early long-source
attempt encountered `model_unreachable` after conversion, during its fourth
discovery request. The failed describe unit had no note write and the readable
note retained the conversion digest.

## First long-source grouped run

The 168,861 eligible bytes reached 12 discovery windows. Six intermediate
calls reduced 19 physical fragments before one final synthesis spanning all
19 fragments. The Host and Door published the same rendered-note digest.
Independent Markdown and byte checks verified 63 native evidence links.
One chapter linked both coil passages from different discovery windows and
the final distinct finding reached an anchored chapter and overview.

This run did not meet the semantic gold. The five intervening technical
mechanisms appeared in fragment descriptions but repeated evidence excerpts
were ambiguous and omitted. Discovery counted 111 omitted evidence items in
this attempt. Uniquely located station-log comparisons then
took their place as a generic chapter. The note also treated a procedure
instruction as a committed action and printed its procedural prerequisite
as a due phrase. The grouped semantic condition remains pending until a
real replay verifies all seven themes and excludes that outcome.

## Candidate-coordinate and synthesis replay

The complete replay published 19 fragments and five chapters with 34
independently checked evidence links. All 12 discovery windows, six
intermediate responses and the final synthesis completed without a transport
retry. The coil chapter linked both distant passages and the final ceramic
float appeared with evidence. The replay restored the supported cedar screen,
settling tray and cork isolation mechanisms. It omitted the incidental station
log chapter and the unsupported assigned action.

The reader-facing semantic score was five of seven required themes. The lane
lantern and map cabinet mechanisms appeared in fragment descriptions. The
provider selected incidental station-log excerpts for those fragments, leaving
the reduction without evidence for the cutoff and glare or buffered humidity
and ink protection. The criterion remained pending.

## Accepted long-source replay

Bounded same-paragraph context recovered the overlooked mechanisms without
claiming an ambiguous narrow quotation. An offline replay of 12 retained
fictional discovery answers yielded 38 exact contextual passages, including
both mechanisms missing in the earlier note. It reproduced the captured
discovery stream and window ends.

The final independent watch used 12 discovery requests, six intermediate
synthesis requests across two levels, and one final synthesis request.
All 168,861 eligible bytes and all 19 physical fragments participated.
The host, Door, SQLite, event feed and independently rendered note agreed
on the publication. The verifier checked 58 native evidence coordinates.

All seven gold themes appear in both Contents and overview. One coil
chapter joins the opening and returning passages in discovery windows 1
and 12. The final chapter explains why the raised ceramic float cannot
certify an open gate. The intervening chapters each retain their supported
mechanism, including low lantern cutoff without upstairs glare and buffered
sleeves and shade protecting the map cabinet. The note has zero filler
chapters and no outcome block. The referenced safety precaution remains
an explanation in the synthesis.

## Default grouping replay

The unchanged fictional source passed the normal grouping path at
21:39:53.916 UTC on 2026-11-20. All 12 discovery prompts matched the earlier
independent reconstruction by canonical payload digest. Each went to the
real provider. The 19 physical fragment records fit one 35,758-character
final synthesis request. This replay used zero intermediate calls and zero
transport retries. The separate grouped replay above exercised reduction
across levels.

The seven chapters retained distinct supported themes. The coil chapter
linked both its opening and returning passages. All seven
themes also appeared in the overview, including the grounded final finding.
The note contained 59 checked native evidence links and no outcomes. The
overview added one grounded aside about repeated station comparisons. This
aside occupied no Contents row.

## Editorial final and restricted evidence

The full watched editorial run used the unchanged long fictional source and
five forced groups. The first live attempts dispatched the discovery,
intermediate and editorial calls. The first published all seven chapters
with no outcomes. Another published the coil safety precaution as an action
after accepting an ambiguous intermediate candidate. This contradicted the
gold expectation of explanation without an assigned follow-up.

For the corrected run, the normal Host replayed 12 discovery and five
intermediate answers only when the canonical request fingerprints exactly
matched earlier real dispatches. It sent one fresh editorial request to
the provider. The audit verified five covered rows with 11 chapter candidates,
11 overview candidates and one action candidate. The action carried one exact
quote from verified intermediate references. The 11 concept-support quotes
matched the verified references of their own chapter candidates. The editorial
wire carried no native offsets or ordinary quote ledgers.

The provider rejected the routine action candidate and retained all seven
gold chapters. Six overview entries covered the seven topic areas, with one
entry combining the lantern and cabinet observations. The chapters preserved
their separate mechanisms. The coil chapter still joins the opening and
returning fragments, and the final float finding remains anchored. The note
has 11 grounded chapter concepts, zero outcomes and 67 independently checked
native evidence coordinates. The Host confirmed the publication at
21:53:34.847 UTC on 2026-11-20. The final trace recorded fragments 1–19 and
the editorial candidate counts.

Run this final-only variant with `--qa-group-records 4 --reuse-discovery
DISCOVERY_WORKSPACE --reuse-intermediate INTERMEDIATE_WORKSPACE` against
previous fictional workspaces created with `--capture-replies`. The audit
records replays separately and always dispatches the final request.

## Private acceptance

The isolated watch produced a version 2 note. All 139,065 original bytes were recovered. The verifier checked 728 nested native evidence ranges and 104 visible navigation or synthesis links. The exported note matched the host and SQLite. No source identifiers or model payloads are retained here.

The baseline exposed 108 Contents entries. The new note has 20 themes over 49 physical fragments, five overview statements and 13 structured outcomes. All 11 discovery requests and eight intermediate reductions reused actual earlier provider responses after matching the complete request digest and the approved source. The final editorial request went to the approved provider. The six frozen probes were used exclusively for independent evaluation.

The reader now finds a previously buried attributed follow-up in the visible synthesis. The three sampled baseline filler labels went from four occurrences to zero. The baseline passed none of the frozen questions fully. The final note passed some fully and the rest partially. One qualified target in the visible synthesis acquired a broader due field in a structured action. Private acceptance remains open. The summary can omit a participant’s responsibility or ascribe assent to one of two competing means. A material distinction can appear in a chapter and still be absent from its local concept map. The private comparison identifies the affected passages, fields and consequences.

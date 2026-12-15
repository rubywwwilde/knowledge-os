---
id: SPEC-097
title: The Harness note format v2 — one section map with gists, topics only across sections, points by size, mentions, quote byte ranges on every item, and no Contents
roadmap: R-04
status: ready
created: 2026-12-09
updated: 2026-12-15
---

> Amendment of 2026-12-15 ([SPEC-113](SPEC-113-the-describing-model-reads-the-files-names-beside-its-text.md)): format
> 2's header may carry `summary_from: name` right after `summary`; readers accept only that value and refuse any other
> (`harness_summary_from`); the format version does not change.

Written by the module's Architect on the owner's product decisions (the product records, `docs/decisions/` at the
product level): product decision 376 (format v2, its table, and its section of 2026-12-09 "The format's limits are
enforced by code as remarks"), product decision 374 (no Contents; navigation from the header; an Obsidian check),
product decision 346 (the universal core; `mentions` typed by the graph's registry), product decision 375 (literal and
language checks as remarks), product decisions 370 and 373 (the passes route; the task and the format only; no size
refusal). Evidence: the format audit (kept outside the repository), as its verifier `VERIFY.md`
corrects it (the verifier wins where they differ), its scripts and its 19 invented sample notes. Nothing was run but
throwaway counts on those samples and on the SPEC-096 live stand's log (invented data, counts only), in
the evidence kept outside the repository. No model was called. Line numbers are the working copy's (`apps/`),
read on 2026-12-09 while SPEC-095 part I, SPEC-010 Amendment 4 and SPEC-096 (f) were being built in it; the Implementer
re-reads them after those merges. Reading 4 re-read every line reference, function, file and log block at `e5d55e3`
(2026-12-10) and re-pointed the ones that moved.

Status: ready (re-read 2026-12-10, READING-4). Accepted 2026-12-09 after reading 2, the evidence kept outside the repository, with its edits
E1 and E2 and its small items taken; part S0's amendment and the rule S31 accepted after reading 3, `READING-3.md`,
R3-B1/B2 taken). The build starts only after SPEC-095 part I, SPEC-010 Amendment 4 and SPEC-096 (f) are accepted and
merged in the working copy; only AC-1 and part S0 may run before.
**2026-12-10 (reading 4, `READING-4.md`): the condition holds.** SPEC-095 part I, SPEC-010 Amendment 4 and SPEC-096 (f)
are merged on the integration branch (`ccf91f8`, `a0bcc71`, `edd67da`), which takes only accepted changes (product
decision 381); both working copies are at `e5d55e3`. SPEC-099 (`08ea554`) then removed
the checked route, the earlier text Enrich and the direct summary. Part S0 is built, reviewed and merged (`edd67da`,
`build-S0/REVIEW-1-round4.md` and `REVIEW-2-round4.md`; `CUT_VERSION` 11). Parts R, P and W may start; AC-1 still gates part R.

Revised after reading 1 (2026-12-09; Verifier, the evidence kept outside the repository). The changes:

- B1: code enforces exactly the four limits the owner named (points by size; topics across two or more sections, 8 at most;
  outcomes by class; gists only on long sections). Mentions over M(C), a gist or keyword quoted outside its section, a fourth
  section keyword and the 24 outcomes are now prompt-only: S23 looks for gist and keyword quotes in the whole file, S26 has
  no count, R6 no keyword count, AC-2 no outcome count; the remark `quote_outside_section` is gone. Open question 1 is
  closed by the owner's answer, and part 3 says that for format 2 it replaces SPEC-095 part 5's "code does not check counts
  or the outcome rule".
- B2: S24 counts a byte in the last kept section that starts at or before it; AC-3 has the nested case.
- B3: `navigation` is required only when marks exist and `sections` is not empty (R7); AC-5 has the case.
- B4: the new log key is `format_reason`; `note_format` and `format_reason` are written only when the variable is present.
- B5: AC-14's kept/proposed bar counts only the quote-check reasons; format drops are reported apart (part 12, S29).
- B6: AC-1 gates part R; part R is tested on notes from the base generator; AC-10 and AC-11 run again after part P.
- Non-blocking: `navigation` rows are double-quoted YAML strings; `harness_passes` writes its own `NOTE_HEADER_WRITTEN`
  with `header_bytes` defined; part W lists its TypeScript checks; `CUT_VERSION` is "the current value + 1" and the two search
  tests that hard-code 9 change; S0-3 says where a last heading-only fragment's cards go; AC-15's format-1 side is cut after
  S0 and the report is per question; S2's allowed keys gain `mentions`; AC-4 matches whole words; AC-2 tests the band edges;
  part 7 has "none" rows for the other readers; AC-1 names its three notes and records whether a mark shows as text; the
  recording prompt drops the topics line; a miss on AC-14's thin margins goes to the owner (estimate 39.5% against 40%); the
  places in S2-4 stay untyped until the registry has a type for them; the Architect's figures are listed for the owner.
- Reading 2: E1 (part 3 names the shape bounds code keeps), E2 (the figures table gains outcomes, section keywords, search's
  borrowed context and AC-14's bars); part 11 counts three type-file reasons plus `-`; AC-5 and AC-8 run again after part
  P; for recordings on format 2 the answer shape has no `topics` group and the media review's missed-items line ends with
  mentions; the route log is cited by its trace call, not a line number that moves.
- After part S0's build reviews (2026-12-09; reviews kept outside the repository,
  `REVIEW-2.md`): F1, S0-1 uses the header's section path only where the header knows the fragment's governing literal
  heading, else the literal path; the cause, a model map that stops early, gets the writer's rule S31 and an AC-3 case.
  F2, a heading-only fragment is dropped only when its titles reach the next kept unit (never the last fragment). F3, a
  moved card that repeats its entry on the target unit is dropped, else it takes the target's anchor in its id. F4,
  heading-only is judged from markdown-it's heading line maps (setext counts; code blocks never do). F5, it is judged on
  the whole fragment, not on `eligible_runs`. Sonnet M1, `NOTE_INDEXED` gains `dropped_units` and `moved_cards`, so
  `Search.ts` lists them and moves to "May change". AC-9 is rewritten with the tests the reviews asked for.
- Reading 3 (2026-12-09, the evidence kept outside the repository): R3-B1, S31's L is taken over every kept
  section but the first and the end is tested after the last kept section, so it fires on the long log's map (and, on
  the samples, on it only); AC-3 gains the long log's shape. R3-B2, S31's fallback keeps the headings of literal level L
  or less, cut to 64 in `harness_passes`. N1 `server.py` in "May change"; N2 S0-1 counts rows of level 1 or 2; N3 S0-3
  parses as `semantic.heading_paths`; N4 S31's remark is `kept: false` and `HARNESS_SECTIONS_CHECKED` counts it; N5 AC-9
  states the dropped set and `CUT_VERSION` is raised once more; N6 S0-4's wording; N7 moved cards decided with order not
  mattering, and their id form on format 2.
- After S0's round-2 build reviews (2026-12-09, `build-S0/REVIEW-1-round2.md` N1, N2): AC-9 gains the front-matter
  case (a title row whose fragment starts at byte 0, before front matter and `# Title`, must give the model title), and
  its sample test freezes the pre-S0 unit text digests. The S0-1 rule written then is superseded (last line below).
- After the Implementer's round 3 (2026-12-09): neither plain bytes nor plain fragment index passes both of AC-9's cases.
  By bytes, the front-matter case fails: the title row's fragment starts at byte 0, before `# Title`. By index, the long
  log fails: the heading `2026-08-10` that governs f62 lies inside f61, the fragment s61 is anchored at, so f62–f64 got
  July's stale path again. The rule written then is superseded (next line).
- After the round-3 build review (2026-12-09, `build-S0/REVIEW-1-round3.md` R3-1, R3-2): a row placed at the first
  heading anywhere in its fragment claims a heading it never mapped when its fragment opens with a paragraph (P3: a stale
  "July wrap-up" row gave August's text "July wrap-up"; P8 likewise "Weekly notes" over `## Budget`). S0-1 now places a
  row at the first content byte of its anchor fragment, after a source-authored front matter and blank lines; AC-9 gains
  the probes P2, P3 and P8. The reviewer's prototype of this rule cuts the 19 samples as round 3 did.
- After SPEC-095 part I gained I-9 (2026-12-09): S31's fallback, when one literal level alone has more than 64 headings,
  falls to the size cut, as SPEC-095 part I I-9, in place of keeping that level's first 64 rows.
- Reading 4 (2026-12-10, delta against `e5d55e3`; the evidence kept outside the repository), mechanical only.
  SPEC-095 and SPEC-081 are superseded by SPEC-099, which restates S1–S20 with the same numbers (its A4) and the format-1
  note (its A6); a citation of a SPEC-095 part below stands as history, and where SPEC-099 differs SPEC-099 wins. The
  checked route is gone: part 1's `route_checked`, AC-7's checked-route case, AC-18's and "Must not change"'s checked
  route are dropped; the cleanup of the variable no longer waits on SPEC-095 part 9 (SPEC-099 did it).
  `header_items.written_event` is gone (part 11). Re-pointed: `door.py:1195` → 1200–1206, `semantic.py:251–273` →
  266–292, `rank.py:120` → 104, `store.py:120–132` → 110–131, `pipelineFields` 238–266 → 245–275, `harness/inputs.py:167`
  named. Part S0 is built (`CUT_VERSION` 11): part 8, part 13 and "May change" say S2 raises it to 12 and which three tests
  change. Part 7 gains `search` `answer.py` and `scenarios/check_docling_comparison.py` (both "none"). AC-4's word list
  gains `reads` (the test's). Part 4 names the media `EVIDENCE` form; S31 says an unparsed body has no literal headings.
  Findings that changed acceptance went to the owner (`READING-4.md` F1–F3), who answered on 2026-12-10
  (product decision 376, its addendum of 2026-12-10; translated: "Up to $2.50"): F1, a fresh format-1 "before" of the 19 sources on a local stand (part 12, AC-14,
  open question 4 closed); F2, AC-16 with the Harness at `--spend-cap 1.00` and the direct route, at most USD 1.05,
  judged on the notes each run completes against the same route on format 1; F3, the live stops sum to at most
  USD 2.50 (Build order, item 6). Reading edit N1: the review's `MISSED` keeps the clause "or a section that starts
  where the work does not divide" (part 4).

## What we build

The note the passes route (`MEMORY_OS_DSH_ENRICH_ROUTE=passes`, SPEC-095) writes gets a second format,
`enrich_format_version: 2`, selected by one launch variable. Every reader of format 1 keeps reading it; every reader
accepts format 2. Stored notes keep their bytes; `again` (`POST /v1/notes/{sha256}/again`) on an instance with the
variable set writes format 2.

| Key or part | Format 1 (today) | Format 2 |
|---|---|---|
| Contents in the body | `<!--Pguide-->## Contents … <!--Pguide-end-->` | none (product decision 374) |
| `sections` | structure only, one flow line | the one map: a long section carries a `gist` and keywords; block style |
| `topics` | mirror the chapters (prompt rule) | only themes whose quotes lie in at least two sections, 8 at most (code) |
| `summary_points` | up to 24 on any text | at most P(C): 2, 6, 12 or 24 by the text's size (code) |
| `summary` | under 400 asked, 800 cut | under 300 asked, 400 cut |
| `mentions` | never produced | name, optional registry type, quote ranges (product decision 346) |
| item references | `anchors` (fragments) | `anchors` plus `at`: the exact source byte ranges of the item's kept quotes |
| `outcomes` | prompt-only class rule | kept only under meeting_notes, correspondence, note, document (code); the plan judgement stays the review's |
| Obsidian navigation | Contents links (Markdown links) | `navigation` list of block links, only if the live check passes (part 5) |

C is the number of characters of the view, the `{CHARS}` the prompt states.

### Figures chosen by the Architect

No decision names these; the owner is shown them. Each is reported by AC-14 where it dropped or bounded something.

| Figure | Value | Enforced by |
|---|---|---|
| P(C), summary points by size | C ≤ 2,000 → 2; ≤ 8,000 → 6; ≤ 30,000 → 12; else 24 | code (S22), on the owner's word that points follow size |
| Undivided work sectioned by subject | only when longer than 4,000 characters | prompt |
| Gist length | one line, at most 200 characters | code (shape, S23) |
| Summary | under 300 characters asked; cut at 400 | prompt; code cut (S21) |
| M(C), mentions by size | C ≤ 2,000 → 8; ≤ 8,000 → 16; ≤ 30,000 → 32; else 48 | prompt |
| Also: a long section | extent over 2,000 characters (one search unit, `kos_search.cut.LIMIT`), the owner's "about one search unit" | code (S23) |
| Also: claims in all | 200 (format 1: 120) | code (S27) |
| Also: a mention's name | one line, at most 120 characters | code (shape, S26) |
| Also: outcomes | at most 24 (new: today's outcomes line has no count) | prompt |
| Also: section keywords | up to 3 | prompt |
| Also: search's borrowed context | at most 2 topic titles and 3 keywords in a unit's context | code (S0-2, S2-3) |
| Also: AC-14's bars | header share ≤ 40%; one-fragment headers ≤ 0.65× by median; each long log ≤ 30%; cost ≤ 1.10× | acceptance (part 12) |

### 1 · The version and its switch

- `MEMORY_OS_HARNESS_NOTE_FORMAT`: absent → 1; exactly `2` → 2; anything else → 1. `harness_enrich.run` reads it beside
  its check of the retired `ROUTE_VARIABLE` (`MEMORY_OS_DSH_ENRICH_ROUTE`, ignored since SPEC-099 B3). The passes route is
  the only Enrich (SPEC-099), so the variable applies to every Harness description, recordings included.
- When the variable is present (any value), `HARNESS_ROUTE_SELECTED` (the `trace(8, "HARNESS_ROUTE_SELECTED", …)` call in
  `harness_enrich.run`, today `mode=passes` and `reason`, `-` or `route_variable_ignored`)
  gains `note_format` (a counter, 1 or 2) and `format_reason`: `-` for format 2, `format_invalid` for a value other than
  `2`. When it is absent, the line is today's.
- With the variable absent, every byte the passes route writes, every prompt and every log line are today's (AC-7).
- The release (a local stand first, then the deployed instance) is the owner's word after AC-14 to AC-16. The cleanup that
  removes the variable is a later task (SPEC-095's part 9, which it once waited on, was done by SPEC-099).

### 2 · The header, key by key

Order of a format-2 header: the conversion envelope (`kind`, `media_type`, `sha256`, `size_bytes`, `converter`),
`enriched_by`, `enrich_format_version: 2`, `source_sha256`, `source_bytes`, `eligible_runs`, `credit_ranges`, `doc_type`,
`title`, `author`, `date`, `summary`, `section_map`, `sections`, `summary_points`, `topics`, `outcomes`, `mentions`,
`navigation`. A key with nothing is left out, as today. The check rules S1–S20 are SPEC-095's (parts 5, C, I); S21–S31 are
new, part 3.

| Key | Written by | Code checks (format 2) | Bound by size |
|---|---|---|---|
| envelope, `enriched_by`, `source_sha256`, `source_bytes`, `eligible_runs`, `credit_ranges` | code, as today | the reader, as today | — |
| `enrich_format_version` | code: `2` | the reader: 1 or 2 | — |
| `doc_type` | model | S6, kept without a quote (product decision 370) | — |
| `title`, `date` | the front matter (code, `credit_keys`) or model | S10; a model value: S5 and S19 (literal in a found quote) | one value |
| `author` | model | S5, S19 | one value |
| `summary` | model | S7 with 400 in place of 800 (S21); kept without a quote | prompt: under 300 characters; code cut 400 |
| `section_map`, `sections` | model (the Harness, SPEC-095 part C), else the headings map by code | S13–S18, S31; gist and keywords S23 | ≤ 64 rows (S18); gist and keywords only on a section whose extent is over 2,000 characters (code); prompt: up to 3 keywords |
| `summary_points` | model | S5, S22 | code: at most P(C) |
| `topics` | model | S5, S9, S24 | code: ≤ 8, and only with quotes in two kept sections at least |
| `outcomes` | model | S5, S6 (`kind`), S19 (`actor`, `due`), S25 (class) | prompt: ≤ 24 |
| `mentions` | model | S26 | prompt: at most M(C) |
| `at` on every row of `summary_points`, `topics`, `outcomes`, `mentions` | code, from the found quotes | S28; the reader R4–R5 | — |
| `anchors` on those rows | code, as today | as today; in format 2 it must equal the fragments `at` touches (R5) | — |
| `navigation` | code, from `sections` | the reader R7 | one per section; only with block marks and sections (part 5) |

All claims together stay within S27's 200.

**Amendment 2026-12-10 (round 3).** Text values are written as JSON strings in block rows (`_entry_lines`), and a top-level text value holding U+0085, U+2028 or U+2029 is written as a JSON string too (the same rule as SPEC-099's amendment of this date), so every format-2 value restores byte for byte.

**Extent and place.** The extent of a section (for S23's "long") is from its start to the start of the next kept section
of the same or a higher level (smaller or equal `level`), else the end of the source. The place of a byte (for S24) is the
last kept section, of any level, whose start is at or before it; bytes before the first section have no place. A section
whose extent is at most 2,000 characters is at most one search unit (`kos_search.cut.LIMIT`), so its title is its whole
map.

**Exact forms.** Rows are block style. Inside a row, `anchors`, `at` and `keywords` are written in flow form by
`harness_validation._flow`'s rules (JSON, `ensure_ascii=False`, U+007F–U+009F escaped). `sections` leaves `FLOW_KEYS` and is
block style. A `sections` row has `id`, `level`, `title`, `anchor`, `title_from`, `title_range` (for `line` and `lead`, as
today), then `gist` and `keywords` when kept. `at` is `[[a, b], …]`: half-open byte ranges of the source (the restored
body, `source_bytes` long), each the first occurrence of one kept quote (SPEC-095 part 6), sorted, without repeats.
`navigation` is a block list whose every item is a double-quoted YAML string written by `_flow`'s JSON rule (unquoted,
`[[…]]` would be a flow sequence): `- "[[#^mdfy-v3-0-f2|Март]]"`. An invented example of a short chat (C = 913):

```yaml
eligible_runs: [[185, 1645]]
credit_ranges: {"title": [46, 79], "date": [27, 37]}
doc_type: correspondence
title: 'Telegram: Арман Есенов'
date: '2026-11-07'
summary: Арман и Даурен договариваются встретиться 18 ноября в Дубае и посмотреть прототип до занятия 19-го.
summary_points:
- id: b1
  anchors: ["mdfy-v3-0-f1"]
  at: [[402, 497]]
  statement: Арман покажет прототип группе на занятии 19-го.
outcomes:
- id: o1
  anchors: ["mdfy-v3-0-f1"]
  at: [[1290, 1361]]
  kind: promise
  statement: Даурен скинет точное время и место встречи 18-го ближе к делу.
  actor: Даурен
mentions:
- id: m1
  anchors: ["mdfy-v3-0-f1"]
  at: [[201, 214]]
  name: Арман
  type: person
```

**`mentions` types.** `MEMORY_OS_MENTION_TYPES_FILE` names a UTF-8 JSON file: the output of `kos-graph registry show
--json` for the instance's graph store, unchanged. The pipeline reads, once per describe, the `key` and `name` of every
object in `roots` and of every object in each root's `subtypes` (all extractable types, `registry.roots()` and
`subtypes()`). Absent, unreadable or without a valid key: no list, and every mention is untyped. The file is read, never
written. A stale file only leaves newer kinds untyped; the graph types them as today (product decision 339).

### 3 · The check, format 2 (S21–S31)

Applied by `harness_passes.check` (and `place_sections`) only when the pass renders format 2. Each failure drops the
named value or row and writes one remark (a `REMARKS.json` row and a `HARNESS_CLAIM_REMARK` line), as S1–S20 do. **None
refuses the note.** Counts are taken in answer order after the earlier rules.

S22, S23's long-section rule, S24 and S25 are the four limits of the owner's answer (product decision 376, its section
"The format's limits are enforced by code as remarks"; translated: "Code enforces, as remarks"). For format 2 that answer
replaces SPEC-095 part 5's "code does not check the counts the prompt asks for or the outcome rule". Every other count
and rule of the prompt stays prompt-only, as product decision 370 sets it, apart from the shape bounds the reader needs:
S21's 400, S23's one line of at most 200, S26's one line of at most 120 and unique names, and S27's 200. S31 is a check of
the map's structure, which product decision 370 leaves to code (as S13–S18): it is the cause of the stale section path
S0-1 now guards against (a model map of 61 rows that ends at 24 July in a log that runs to November, `build-S0/REVIEW-1.md`
F1). It falls back to the headings map, not to a mix of the two, because one note gets one map whose levels and titles
come from one source, and the headings map covers the text by construction; it keeps only the levels the model's own map
used (L or less), so a long log keeps its title and months (10 rows) and not its 106 days, as the prompt's "only its
larger ones" asks and S18's 64 requires. The gists of the model map are lost with it, and AC-14 counts such notes.

| # | Rule | On failure |
|---|---|---|
| S21 | The summary is cut by S7's rule at 400 characters (the `…` case at 399). | remark `summary_cut`, `kept: true` |
| S22 | At most P(C) summary points are kept. | the rest dropped `over_limit` |
| S23 | A section row may add `gist` (a claim) and `keywords` (a list of claims). Their quotes are looked for in the whole file, as S5 does. A gist is one line (no CR, LF, U+2028, U+2029) of at most 200 characters; a keyword is one line. On a section whose extent is at most 2,000 characters, or with `section_map` other than `model`, neither is kept. | `quote_not_found`, `no_quote`, `claim_shape`, `gist_not_needed` (a short section, or the map fell back); the section itself stays |
| S24 | A topic is kept only when the found ranges of its kept claims have bytes placed (part 2) in at least two kept sections of the pass plan. At most 8 topics. | `single_section` (all its claims dropped, as S8 drops a row), `over_limit` |
| S25 | `outcomes` stay only when the published `doc_type` is `meeting_notes`, `correspondence`, `note` or `document`. Whether a note or document is itself a plan stays the review's judgement (product decisions 346 and 370). | every outcome claim dropped `outcome_class` |
| S26 | A mention is `{"name": claim, "type": string}`, `type` optional. `name`: one line, at most 120 characters, S19's literal rule (N of the name is a substring of N of a found quote). Names are unique after case folding and collapsing spaces; the first stays. `type` is one key of the type list. | `name`: `claim_shape`, `quote_not_found`, `no_quote`, `value_not_in_quote`, `duplicate_mention` (row dropped). `type`: removed, the mention kept untyped, remark `type_not_registered`, `kept: true` |
| S27 | S11's bound becomes 200 claims (`MAX_FIELDS_V2`) over the core, points, topics, outcomes and mentions, in the order `CORE`, `summary_points`, `topics`, `outcomes`, `mentions`. Section rows, gists and keywords count apart (S18 and S23). | `over_limit` |
| S28 | A kept row's `at` is the sorted, distinct ranges of the found quotes of its kept claims; its `anchors` are the fragments those ranges touch (today's `anchors_of`). | — (by construction) |
| S29 | `proposed` and `kept` count gists, section keywords and mention names as claims. A mention's `type` has no quote and is not a claim: it is neither proposed nor kept, and its removal is told only by `type_not_registered`. | — |
| S30 | Recordings (the `whisper` base) get no sections (SPEC-095 B4), so no gists, and S24 leaves them no topics: a recording's header has summary points, outcomes and mentions. | — |
| S31 | A model map reaches the end of the work. Literal headings are those markdown-it finds in the eligible view (`heading_open`, ATX and setext, as `harness_validation` finds fragment starts); a body SPEC-095 part I-1b leaves unparsed
(`parse_skip` other than `-`) has none and is not parsed for S31, so S31 does not apply to it. L is the smallest literal level among the headings at which a kept section other than the first starts (S15's start lies on the heading's line); with no such section, S31 does not apply. The map stops early when a literal heading of level L or less starts after the start of the last kept section and no kept section starts at it. | remark `sections_incomplete`, `kept: false`, `published` the first such heading's text cut to 60 characters, so the next review extends the map. The pass's plan takes the headings map (`section_map: headings`, as when no model row is kept), keeping only the rows whose heading is of literal level L or less; if more than 64 remain, the deepest literal level is dropped until 64 or fewer remain (one level alone over 64: the pass falls to the size cut, as SPEC-095 part I I-9). The cut is made in `harness_passes`; `harness_sections.py` does not change |

SPEC-095's S2 allows `mentions` among the `fields` keys on format 2. S19 (product decision 375) also covers a mention's
`name`. S20's language check also joins the kept gists to the text it reads; mention names, keywords and section titles
stay out of it.

### 4 · The prompts

The task and the format only (product decision 373): no word on reading, bytes, offsets, chunks, blocks or windows, as
AC-16 of SPEC-095 checks today. The class contract, `ATTRIBUTION` and `class_contract_sha256` do not change. On format 2,
`FIELD_LIST` (draft and review) becomes, line for line, with `{POINTS}` and `{MENTIONS}` the figures P(C) and M(C):

```text
- doc_type: the class of the work itself, by the class contract above.
- summary: one or two sentences, under 300 characters, that say what the work is and what it covers.
- summary_points: the facts that matter most, one fact a point: who did what, the names, dates and figures as the file writes them, and the status of each. Keep a later correction in the point it corrects. A fact a section's gist already states needs no point. At most {POINTS}.
- sections: the work's own divisions, in the file's order, where each begins: its parts or, without parts, its chapters at level 1, and the divisions directly inside them at level 2. A work with no divisions of its own, such as a transcript or a thread, is divided where its subject changes, and only when it is longer than 4,000 characters. Each section has a level, 1 or 2 (the first is 1), a title of at most 60 characters on one line in the language of the section, in plain words with no markup or numbering, and start: the first words of the section, copied word for word from the file, long enough to be found there. A section longer than 2,000 characters, counted to the next section of its level or a higher one, also has a gist: one sentence under 200 characters of what it says, and up to 3 keywords, each quoted from inside the section. The note's anchors are placed where the sections start. At most 64, and they reach the end of the file: a work with more divisions than that gets only its larger ones.
- topics: only themes that run through several sections, each with a title, a description and up to 3 keywords, quoted from at least two sections. A work with fewer than two sections has none. At most 8.
- outcomes: only when doc_type is meeting_notes or correspondence, or note or document and the work is itself a plan. Each agreement, decision, action, promise, proposal or open_question, with its actor and due date where the file states them, copied as the file writes them. A request alone is not an agreement. A work that only reports a meeting or its decisions has no outcomes; put what it reports in summary_points. At most 24.
- mentions: the people, organisations, places and other named things the work names, each once: name, copied word for word as the file writes it, and type, one key of the type list below where one fits; leave type out otherwise. At most {MENTIONS}.
- title, author, date: only where the file states them as the credits of this work itself, copied as the file writes them.
```

- After the list, the line `TYPES. <key (Name)>; …` with the registry's types, or, with no list, `TYPES. None: write no
  type.`
- `{SHAPE}` gains, inside each `sections` row, `"gist": {"value": "<one sentence>", "evidence": ["<quote>"]}, "keywords":
  [{"value": "<keyword>", "evidence": ["<quote>"]}]`, and after `outcomes` the group `"mentions": [{"name": {"value":
  "<name as the file writes it>", "evidence": ["<quote>"]}, "type": "<type key>"}]`.
- `EVIDENCE` begins "Every value except a section's level, title and start and a mention's type is an object", and its
  media form (`EVIDENCE_MEDIA`, today made by replacing that opening) begins "Every value except a mention's type is an
  object". Part I's literal sentence names `name` beside title, author, date, actor and due.
- The review's REMARKS paragraph changes two clauses (`over_limit (more than 200 values in all, more summary points than
  the format allows, or more than 8 topics)`, `summary_cut (longer than 400 characters; …)`) and gains, in the form of
  today's list, `single_section (a topic whose quotes lie in fewer than two sections)`, `outcome_class (outcomes under a
  class that has none)`, `gist_not_needed (a gist or keywords on a section of 2,000 characters or fewer)`,
  `duplicate_mention (a name already given)`, `value_not_in_quote` covering `name`, and among the kept rows
  `sections_incomplete (the sections stop before the end of the work, so the host used the file's headings; "published"
  is the first heading they miss)`, and
  `type_not_registered (a type not in the list; the mention is kept without it)`. The review's first TASK item ends
  "…chapters and divisions that have no section or a section that starts where the work does not divide, long sections
  that have no gist, and named things that have no mention." in place of today's whole `MISSED` ("…chapters that have no
  topic, and divisions that have no section or a section that starts where the work does not divide."; reading 4, N1).
- Recordings (the media prompt) get the mentions line, and the section and topics lines are left out of it; on format 2
  the media `{SHAPE}` has no `topics` group, and the review's `MISSED_MEDIA` ends "…and named things that have no mention."
  in place of "…chapters that have no topic".
- The prompt text has one digest per format in the pass's `attempt.json` (`prompt_sha256`); format 1's prompts stay
  byte for byte.

### 5 · The body, the restore, and Obsidian

- **Notation.** P is the note's namespace `mdfy-v3-N-` (trailing dash included) and K a fragment number, so
  `<!--Popen-fK-->` is `<!--mdfy-v3-0-open-f3-->`.
- **No Contents.** After the header's `---\n\n` comes the first fragment's opening marker directly. The namespace
  `mdfy-v3-N-` is chosen as today (the smallest N whose prefix the source does not hold).
- **Fragments and anchors** are today's: `<!--Popen-fK-->` lines, `<a id="PfK"></a>`, the payload, `<!--Pclose-fK-->`;
  cut at the pass plan's required starts (SPEC-095 parts 7, C, E). `read_note` restores the source byte for byte from the
  payloads and checks `source_sha256`, as today. No trailing index (the compact `render_wire` one) is written.
- **Block marks for Obsidian: a gate, then a fixed form.** Before the reader is built, a live check (AC-1) opens invented
  format-2 notes in a real Obsidian and tries, in this order:
  - **A:** the opening line ends ` ^PfK`: `<!--Popen-fK--><a id="PfK"></a> ^PfK\n`.
  - **B:** the opening line as today, then the line `^PfK` and one empty line: `…</a>\n^PfK\n\n`.

  With each, a note with sections carries `navigation`: one string per section, `[[#^<anchor>|<title>]]`, where the title
  is the section's title when it holds none of `[`, `]`, `|`, `#`, `^`, `"`, `\`, else `§K` (K the fragment number). The
  first form whose link clicks from the Properties view to the section, in Reading view and in Live Preview, for a level-1
  and a level-2 section, without the mark showing as text and with the payload rendered as before, is the format-2 form.
  If neither does, format 2 writes no marks and no `navigation`, which product decision 374's consequences accept (the
  app's panel, part W, navigates anyway). The chosen form (A, B or none) is recorded in the scenario of AC-1 and in
  `docs/architecture/MAP.md`; the reader accepts exactly that form. Marks are written on every fragment of every format-2
  note, sections or not; `navigation` only when `sections` is not empty.

### 6 · The reader (`harness_note_reader.py` and its byte-identical twin in `scenarios/`)

`read_note` dispatches on the version; format 1's path does not change in any byte of behaviour. On format 2:

- R1. `enrich_format_version` is 2; summary ≤ 400 characters, one line, as `_header` checks it.
- R2. No guide: the body begins with `<!--(mdfy-v3-N-)open-f1-->`; the prefix is taken from it (`harness_guide_open`
  is not raised). A `<!--Pguide-->` line is refused `harness_guide_present`.
- R3. Fragments as today, with the opening line in AC-1's chosen form; all or no fragments carry a mark (with form
  "none", no fragment does).
- R4. `at` on a row: a nonempty list of `[a, b]` integer pairs (not booleans), 0 ≤ a < b ≤ `source_bytes`, both on UTF-8
  boundaries, each inside one eligible run when `eligible_runs` is present, sorted, distinct. Refusal `harness_item_ranges`.
- R5. A row's `anchors` equal the fragments its `at` ranges touch, in fragment order. Refusal `harness_item_anchors`.
- R6. Row ids are `b1…`, `t1…`, `o1…`, `m1…` in order; a mention has a one-line `name` of at most 120 characters and an
  optional `type` matching `[a-z][a-z0-9_]{0,63}`; a section row may hold `gist` (one line, at most 200 characters) and
  `keywords` (a nonempty list of one-line strings), beside today's section rules. Refusal `harness_header_entries` or
  `harness_sections`.
- R7. `navigation` is present exactly when the marks are present and `sections` is not empty, and then equals the strings
  rebuilt from `sections` (part 5). Refusal `harness_navigation`.
- The result gains `"version"` (1 or 2); everything else it returns is as today.

The writer's `_render` keeps its own guard: it re-reads the note with `read_note` and requires the restored source and
the header to equal what it wrote (`harness_restore_mismatch`).

### 7 · Every consumer, and what changes in it

| Consumer | Change |
|---|---|
| `mdfy-pipeline` `harness_note_reader.py` + `scenarios/` twin | part 6 |
| `mdfy-pipeline` `harness_validation.py` | `_render`/`render_note` take the format; format 2: no guide, the header order and forms of part 2, marks and `navigation` by part 5. Format 1 unchanged |
| `mdfy-pipeline` `harness_passes.py`, `harness_enrich.py` | parts 1, 3, 4, 11 |
| `mdfy-pipeline` `door.py:1200–1206` → `door_store.finish_accepted_harness_description` → `fragment_metadata.prepare_accepted_harness_description` | none: they use `read_note`'s `header`, `source` and `fragments`, whose keys stay |
| `mdfy-pipeline` `scenarios/check_docling_default.py` | none (through `read_note`) |
| `mdfy-pipeline` `scenarios/check_docling_comparison.py` (`check_out`, its own `OUT_MARKER` parse of the fragment lines) | none: its instances run under `service_env.clean_environment`, which removes every `MEMORY_OS_*` variable, so they write format 1; it would refuse a format-2 note with marks |
| `server/src/PipelineResult.ts:326` | `enrich_format_version === 1 \|\| === 2` takes the Harness branch; a v2 note today fails `Schema.decodeUnknownSync(header)` as `invalid_note_header` (fail-before) |
| `server/src/PipelineView.ts` | none (contract only; the note is passed as bytes) |
| `server/src/McpPipeline.ts` | `read_note` serves the bytes unchanged; its description gains one sentence: "In a note whose header says enrich_format_version 2, an item's at lists the byte ranges of its quotes in the source, and its anchors name the fragments that hold them." |
| `search` `cut.py`, `semantic.py`, `store.py` | part 8 |
| `search` `readers.py` (loads the `scenarios/` twin), `cut._versioned_harness` (tests the key only) | none |
| `search` `answer.py` (SPEC-091) | none in code: it sends the answer model each passage's unit `context` (cut at `CONTEXT_CHARS`, 200) and its quote check accepts a quote found there, so on format 2 that context is S2-3's (with the gist), as today it carries topic titles and keywords |
| `graph` `extraction/note.py`, `extraction/run.py:155`, `harness/inputs.py` (`header_draft`, line 167), `harness/passes.py` | part 9 |
| `graph` `note.py:287` (tests the key only), `inbox/backfill.py`, `extraction/commands.py` (through `note.read_note_bytes`) | none |
| `web` `noteContents.ts`, `noteContentsView.tsx`, `notePanel.tsx` | part 10 |
| `PipelineProcess.ts`, `tests/fixtures/host_vocabulary.json` | part 11 |
| `server/src/Search.ts` | `searchCounters` gains `dropped_units` and `moved_cards` (S0-6) |
| `GraphRun.ts` | none (part 11) |
| `web` `graphView/` (SPEC-098) | none: it reads the Lake, not notes |
| `compact_wire.py`, `header_items.py`, speech and PDF readers | none: format 2 is the Harness family's only |

Today a format-2 note is refused at the reader: search falls back to headings, the graph skips it `reader_not_supported`.

### 8 · Search

**Part S0, separable: needs no format 2, and may land before everything else** (product decision 376). In
`cut_semantic`, for format-1 and format-2 notes alike:

- S0-1. The unit context's heading part is the **section path** from the header's `sections` (the titles of the enclosing
  level-1 and level-2 sections, model titles included; a `title_from: none` title `§K` is left out), **where the header
  knows the fragment's governing literal heading** G: the last literal heading at or before the fragment's first content
  byte (`heading_starts[at]`, `cut.py`). A row's position is the first content byte of its anchor fragment, after a
  source-authored front matter (matched as `semantic.headings()` matches it, its end exposed by `semantic`, not copied)
  and blank lines. The header knows G when a section row of level 1 or 2 is anchored at a fragment no later than this one
  and its position is at or after G's start, or when there is no G. So a title row whose fragment begins with front
  matter knows the `# Title` after it, and a row whose fragment begins with a paragraph does not know a heading later in
  that fragment (in the long log, s61 at f61 does not know `2026-08-10`, which governs f62). Otherwise (the map stops before G, or no row is anchored at or before this fragment), and
  without `sections`, the heading part is the literal
  heading path as today. The fallback is the literal path, not the literal titles appended to the section path: appended,
  the stale section's titles (in the long log, "July 2026 · 2026-07-24" on units about August to November) would stay
  in the words and vectors beside the right ones, while the literal path is the source's own text and was the cut's
  behaviour before S0. Where a fragment is governed by a deeper literal heading the model did not map, this also gives
  the literal path, which holds that heading and its parents.
- S0-2. Borrowed text is bounded: at most 2 topic titles and at most 3 keywords in a unit's context, in header order;
  `rerankContext` takes the same section path in place of `headingPath`. The fragment `metadata` returned to callers is
  unchanged.
- S0-3. **Heading-only.** A fragment is heading-only when every non-blank line of it lies inside the line map of a
  heading that `semantic.heading_paths` reads (`semantic.headings()` and `heading_paths`, `semantic.py:266–292`: markdown-it `heading_open` tokens at nesting level
  0, after the front matter; ATX and setext). One parse serves S0-1, S0-3 and S0-4. A line of a fenced or indented code
  block, a quote or a list is never such a heading, so `# comment` lines inside a fence keep their unit. It is judged on the whole fragment, not on
  `eligible_runs`: a first fragment of front matter and `# Title` keeps its unit, since its title and date are authored
  text a search should find.
- S0-4. **A heading-only fragment yields no unit only when its titles reach the next kept unit.** Fragments are decided
  from the last one backward, so the next kept unit is known for each. A heading-only fragment yields no unit when a
  later fragment keeps a unit and the next kept unit's heading part, as S0-1 gives it, holds its titles: under the
  section path, the fragment has exactly one heading line and the level-1 or level-2 section row anchored at it is in
  that path; under the literal path, every literal heading of the fragment is in that path. Otherwise it keeps its unit
  as today: when a section row of its level follows, when its row is of level 3 or 4, when it has no row or two heading
  lines under the section path, and always for the last fragment. Keeping the unit was chosen over carrying the title forward in later contexts because it loses no title, adds
  no borrowed text and needs no rule for how far a title carries.
- S0-5. **Cards of a dropped fragment** move to the first unit of the next kept fragment. Of one entry's cards that land
  on one unit, moved or not, one is kept: its id is `<entry id>.<anchor of the target fragment>`, so the result does not
  depend on the order the cards are made, and `rank.repeated_semantic_cards` (`rank.py:104`, which links a card to its
  entry by the anchor in its id) treats it as the entry's card on that unit. No card id names a dropped anchor. On format
  2, S2-1's cards are made per unit already: a range whose start lies in a dropped fragment counts for the next kept unit,
  and its card takes S2-1's id `<item id>.<unit id>`.
- S0-6. **Log.** `NOTE_INDEXED` gains `dropped_units` (fragments that yielded no unit) and `moved_cards` (cards of those
  fragments, moved or dropped as repeats), both counters. `server/src/Search.ts` lists both in `searchCounters`; otherwise
  the relay drops the whole line.
- `store.CUT_VERSION` becomes the current value + 1 (9 in today's uncommitted tree, 4 at HEAD), so every index re-cuts once
  (`store.py:110–131`, `INDEX_PREPARED action=emptied reason=cut_version`; part 13).
  `tests/test_cut_parts.py::test_the_cut_version_is_nine` and `tests/test_http.py` (`(2, 9)`) change with it, and
  `search/AGENTS.md`'s stale "`CUT_VERSION` (`store.py`, 4)" is corrected. The amended S0 raises it once more over its
  first build's value (10 → 11), whether or not that build reached an index: a re-cut is about 104 s and USD 0.002 for
  1,056 documents (part 13).

**Part S2, format 2 only:**

- S2-1. Cards target the unit of each quote: for every point, topic and outcome, one card per distinct unit that holds
  the start byte of one of its `at` ranges (a fragment that yields no unit: as S0-5 says), id `<item id>.<unit id>` (so
  `rank._semantic_card_ref` and `repeated_semantic_cards` read it as today). Format-1 notes keep today's cards.
- S2-2. A `section` card (an existing `via`, `rank.VIA_ORDER`) for each section with a gist: `title · gist · keywords`,
  targeting the first unit at or after the section's start.
- S2-3. A unit's context: note title · section path · the gist of the innermost enclosing section that has one · that
  section's keywords (≤ 3) · the titles of at most 2 topics with an `at` range in this unit. No other borrowed keyword.
- S2-4. `mentions` whose `type` is `person`, `organization` or `place` (case folded) give the note's `terms` as
  `linked_entries` gives them today; untyped mentions give none. The base registry (`apps/graph/registry/base.toml`) has
  no `place`, so places stay untyped until a type is added.
- `store.CUT_VERSION` + 1 again: 11 → 12 (S0 is built and merged at 11, 2026-12-10). With it change
  `tests/test_cut_parts.py::test_the_cut_version_is_eleven`, `tests/test_http.py` (`(2, 11)`), `tests/test_cut_s0.py`
  (`store.CUT_VERSION == 10 + 1`, line 116, which S2 would otherwise break) and `search/AGENTS.md`'s "(`store.py`, 11)".

### 9 · The graph

- `extraction/note.py`: format 2 is read by the harness reader (`has_version`, unchanged). `_harness_note`: typed mentions
  are seeds as today; a mention's literal check uses its `at` ranges in place of whole fragments; untyped mentions fill a
  new `Seeds.untyped` list, rendered by `render_seeds` as the line `Named, without a type: <names>` after the typed lines,
  and used by nothing else (candidate lookup stays on typed mentions). Format 1 renders as today.
- `extraction/run.py:155`: the content-ID check applies to `enrich_format_version` 1 and 2.
- `harness/inputs.py`: `header_draft` takes format 2 by its own rows (`from: format_2`). A row of a point, topic, outcome or
  mention gets `ranges` = `merged(chars_of_bytes(…))` of its `at` ranges, quote-level; a mention row's `fields` are
  `name` and, when typed, `type`; a section row's `fields` add `gist` and `keywords`. Format 1 keeps fragment ranges.
- `harness/passes.py` `DRAFT`: "its class, title, date, summary, facts, topics, outcomes and named mentions, each row with
  \"ranges\", the character ranges of SOURCE.md it came from" becomes "its class, title, date, summary, summary points,
  sections, topics, outcomes and named mentions, each row with \"ranges\", the character ranges of SOURCE.md its quotes
  came from (in an older note, the whole passage)". This removes the "facts" the format never had (audit §7.4); the pass
  digest changes and the recorded digests are updated.

### 10 · The app's note panel (part W, separable, after part 6)

The web cannot call the Python reader, so `noteContents` makes its own checks, as it does for compact notes, and shows no
rows (`[]`, today's result) when any fails: the note's framing (`---\n` … `\n---\n\n`); a YAML header with
`enrich_format_version` 1 or 2 and a `sections` list; the prefix from the guide (format 1) or the first opening marker
(format 2); every fragment's opening and closing markers in order, in the chosen form; each section's `anchor` naming a
fragment present; and the restored body's SHA-256 (Web Crypto) equal to `source_sha256`. When they hold, `noteContents`
returns one row per section, indented by level, each linking to its fragment's opening in the shown text; then one row per
topic, linking to its first anchor. Today it returns `[]` for these notes (`noteContents.ts:647`, fail-before). The panel
shows the rows above the note text; a click scrolls the text to the fragment. Nothing changes for compact, PDF, speech or
office notes.

### 11 · Logs

- `HARNESS_ROUTE_SELECTED` gains `note_format` (counter) and `format_reason` (code), only when the variable is present
  (part 1).
- `HARNESS_MENTION_TYPES` (new block, once per format-2 describe): `types` (counter), `reason` (`-`, `file_absent`,
  `file_unreadable`, `file_invalid`: three reasons plus `-`).
- `NOTE_HEADER_WRITTEN`, once per published format-2 note, written by `harness_passes` itself (`header_items.written_event`
  was removed by SPEC-099; `header_items.header_text` stays and does not change) with exactly these fields: `family=harness`, `version=2`, the counts
  `summary_points`, `topics`, `outcomes`, `mentions`, `sections`, `anchors` (fragments), `gists`, `ranges` (all `at`
  pairs), `mentions_typed`, and `header_bytes` (UTF-8 bytes from the note's start through the `---\n\n` that closes the
  header, as `header_items.header_text` takes it), `header_lines` (its line count), `note_bytes` (the whole note).
- `HARNESS_SECTIONS_CHECKED` gains, on format 2, `incomplete` (the headings S31 found after the last kept section; 0 when
  it passed or did not apply) and `rows_cut` (headings-map rows its cut left out; a counter the relay already lists).
- New remark reasons on `HARNESS_CLAIM_REMARK`: `single_section`, `outcome_class`, `gist_not_needed`, `duplicate_mention`,
  `type_not_registered`, `sections_incomplete`.
- Every new key (`note_format`, `format_reason`, `types`, `gists`, `ranges`, `mentions_typed`, `note_bytes`, `incomplete`) goes into
  `apps/server/src/PipelineProcess.ts` (`counters` or `codes`) and the fixture's `keys`; every new reason value
  (`format_invalid`, the three type-file reasons, the six remark reasons) into the fixture's
  `trace_only_reasons`. Otherwise the relay drops the whole line (`pipelineFields`, lines 245–275). Search's `NOTE_INDEXED` gains
  `dropped_units` and `moved_cards` (S0-6), listed in `Search.ts`'s `searchCounters`.
  The graph's new value `format_2` of `header_from` is a code already listed in `GraphRun.ts` (`codeKeys`).

### 12 · Measurement (acceptance AC-14 to AC-16)

The "before" is a fresh format-1 description of the same 19 sources on a local stand at the build's tip, with the variable
absent (`again` on each), the same models file (product decision 376, its addendum of 2026-12-10; reading 4, F1). The recorded run predates SPEC-095 part I and used
the structure call SPEC-099 removed, so it no longer measures format 1 as built; it is reported beside the fresh one. Its
figures, counted by the Architect and recounted by the reader (counts only), are the 19 invented notes of the audit
(`samples/`) and the log of the run that wrote them (the evidence kept outside the repository): header
204,157 of 419,541 note bytes (48.7%, `VERIFY.md` §1); 19 descriptions, 699 model outcomes, 394,925 output tokens, USD
0.4728 settled (the evidence kept outside the repository). The bars below are taken against the fresh
run: where a row names a recorded figure, the fresh run's figure replaces it. The "after" is the same 19 sources
described again with format 2 on the same stand (`again`), same models file.

| Measure | Target or bar |
|---|---|
| Header share of all note bytes, 19 notes | ≤ 40% (from 48.7%) |
| Header bytes of the 10 one-fragment notes (format 1: 93,022 B) | median per note ≤ 0.65 × the same source's format-1 header |
| Header share of each of the two long logs (23.6%, 19.9%) | ≤ 30% each |
| Output tokens, all passes, 19 descriptions | ≤ 394,925 (no regression) |
| Cost of a description | total ≤ 1.10 × USD 0.4728; none reaches the USD 0.50 cap |
| Kept / proposed per description | product decision 370's bar, ≥ 85% on average and ≥ 60% each, of claims that survive the quote check: kept = proposed minus the claims dropped `quote_not_found`, `value_not_in_quote`, `no_quote` or `claim_shape`. The format's drops (`over_limit`, `single_section`, `outcome_class`, `gist_not_needed`, `duplicate_mention`, and the rest) are reported by reason beside it and do not count against it |
| Search recall (part 8; AC-15) | no regression; card coverage improves |
| Graph (AC-16) | product decision 346's bar, ≥ 40 of 45 core objects, on the notes each run completes, with no more wrong merges and duplicate persons than the same route on format 1 (product decision 376, its addendum of 2026-12-10; reading 4, F2) |

The estimate from the format-1 samples (the evidence kept outside the repository with S23's gist rule and
M(C), as the reader reran it) is a header share of 39.5%, long logs 28.9% and 24.1%, and a median of 0.50 on one-fragment
notes. The margins are thin (0.5 and 1.1 points). The bars are measured, not assumed (product decision 376); a miss on any
of them is reported to the owner with its figures, and he decides on the release. No bar is relaxed without his word.

**No search check set exists on Harness notes.** `apps/search` has none (its `tests/fixtures/rank_5d67fce.json` is a
ranking stub). The module's recall driver `scenarios/check_search_recall.py` and its sets
(the evidence kept outside the repository) cover the 43-file compact stand of SPEC-063, not these sources. So this build adds
`scenarios/spec097_questions.toml`: 30 invented questions over the 19 sources, in the driver's `anchor` form (a literal
string of the source that a right unit's text must hold), at least 8 of them on the two long logs and 8 on chats. It is
written by an agent that has not seen a format-2 note, read by the Verifier, and frozen by its SHA-256 before the first
format-2 description.

### 13 · Migration

- Stored notes keep their bytes and are read by format 1's rules everywhere. A note becomes format 2 only by `again`
  or a new version of its file, on an instance with the variable set.
- One-time costs: each search index re-cuts and re-embeds every note once per `CUT_VERSION` raise (S0's raise to 11 is
  deployed since 2026-12-10; S2 raises it once more, to 12); on SPEC-063's stand 1,056 documents took 104 s and USD 0.0020 (T-081 AC-17), so an index of a few
  hundred notes costs cents and minutes. Describing the owner's stored notes again is his separate choice, with its own
  figure (product decision 376, consequences); nothing in this build does it.
- A note described again has a new content ID; the graph treats it as a new note version, as it does today.

## Acceptance criteria

The offline criteria use invented bases and, for part R, format-2 notes written by a base generator (a scenario script
that renders invented sources by parts 2 and 5 directly, independent of the writer); the shared stub of the Harness tests
(a fake `generate` returning a given answer and cost) and the real `prepare`, check, render and readers.

### AC-1 · The Obsidian check picks the block-mark form, or none (gates part R)

- **Verified by:** a Verifier with a live Obsidian (installed; it needs computer-use access to the app, asked of the
  owner) on a throwaway vault outside the repository, holding three hand-written invented format-2 notes, no model: `long-a.md` and
  `long-b.md` (the same text: one level-1 section with two level-2 sections, a list and a table in the payloads, with
  `navigation`; forms A and B) and `chat-a.md` (one fragment, no sections, form A, no `navigation`). Screenshots of the
  Properties view, Reading view and Live Preview before and after a click.
- **Passes when:** the scenario records, per form, whether a `navigation` link scrolls to its section in both views for
  both levels, whether the mark shows as text, and whether the payload renders as it does without marks; and names the
  chosen form (the first that passes all three, else none). Runs before part R's code.

### AC-2 · A format-2 header is written key by key as part 2 says

- **Verified by:** tests on invented bases of C = 900, 2,000, 2,001, 4,000, 8,000, 8,001, 20,000, 30,000, 30,001 and
  60,000 characters, with stub answers holding every key, over-full groups and a registry file.
- **Passes when:** the key order and forms are part 2's; `enrich_format_version: 2`; no `## Contents`; `sections` block
  style with gists and keywords only on sections whose extent is over 2,000 characters; points ≤ P(C) at each band edge
  (2 at 2,000, 6 at 2,001 and 8,000, 12 at 8,001 and 30,000, 24 at 30,001); topics ≤ 8; mentions and outcomes over M(C) and
  24 kept (bounded only by S27); every row of points, topics, outcomes and mentions has `at` equal to its kept quotes'
  first occurrences and `anchors` equal to the fragments they touch; marks and `navigation` per AC-1's form and R7.
- **Trace:** `NOTE_HEADER_WRITTEN family=harness version=2` with exactly the fields of part 11.

### AC-3 · The format-2 rules drop with a remark and never refuse the note

- **Verified by:** one stub answer per rule S21–S26 and S31, and one with all of them, on a base with three level-1
  sections, on a nested base with one level-1 section holding two level-2 sections, on a base with five `##` chapters
  whose model map stops after the third, and on the long log's shape: a `#` title and five `##` chapters, each with
  `###` days, the title mapped at level 1 and the chapters at level 2, the map stopping after the third chapter.
- **Passes when:** each case publishes a note; the dropped value and its remark are exactly part 3's. A topic quoted from
  one section, outcomes under `article`, a gist on a 1,500-character section, a gist under a fallback map, a repeated name,
  a name not in its quote and an unknown type behave by the table; a gist quoted from another section is kept. On the
  nested base, a topic quoted only inside one level-2 section is dropped `single_section`, and one quoted inside both is
  kept. With no type file every mention is untyped. On both five-chapter bases the draft's map gets `sections_incomplete`
  (`kept: false`) naming the fourth chapter; a review that extends the map publishes it with `section_map: model`, and
  one that does not publishes the headings map of the title and the chapters only (no `###` row); a base whose cut
  headings map would exceed 64 rows publishes 64 or fewer. **Fail-before:** on today's code the topic quoted from one section is published, the
  outcomes under `article` too, and the map that stops after the third chapter.
- **Trace:** `HARNESS_CLAIM_REMARK` with the reasons of part 11; `HARNESS_SECTIONS_CHECKED map=headings incomplete=2
  rows_cut=…` on a pass S31 sent to the headings map.

### AC-4 · The prompts give the task and the format, with the figures by size

- **Verified by:** the draft and review prompts for C = 900, 4,000, 20,000, 60,000, with and without a type file, and for a
  recording.
- **Passes when:** the field lines are part 4's text with P(C) and M(C) filled; `TYPES.` lists the file's keys or says
  none; no prompt holds, as a whole word and case-insensitively (SPEC-095's test, `WORDS` in `tests/test_harness_spec095_size.py`), `read`, `reading`, `reads`, `byte`, `bytes`,
  `offset`, `offsets`, `chunk`, `chunks`, `block`, `blocks`, `window` or `windows`; the class contract and
  `class_contract_sha256` are unchanged; a recording's prompt has no section, gist or topics line.

### AC-5 · `read_note` restores every format-2 source byte for byte

- **Verified by:** the reader on the base generator's notes and hand-broken copies (part R); again after part P on the
  AC-2 notes and on the 19 format-2 notes of AC-14.
- **Passes when:** the restored source equals the source and its SHA-256 `source_sha256` on every note; a one-fragment
  note with marks and no sections and no `navigation` is accepted; each broken copy (a Contents block, a range out of its
  run, anchors unlike the ranges, a wrong `navigation` row, `navigation` on a note without sections, mixed marks) is refused
  with R1–R7's reason. **Fail-before:** today's reader refuses a format-2 note `harness_version_unsupported`.

### AC-6 · Format 1 reads and writes as before

- **Verified by:** the reader, search's cut, the graph's readers and the server's `verifyNote` on the 19 audit samples and
  the existing fixtures; the test suites of the four modules.
- **Passes when:** every result for a format-1 note equals today's, apart from part S0's units and contexts; all tests
  pass.

### AC-7 · The switch: absent writes format 1 byte for byte

- **Verified by:** the passes route under the stub with the variable absent, `2`, and `3`.
- **Passes when:** absent writes notes, prompts and log lines byte-identical to today's code; `3` writes the same notes and
  prompts, and its `HARNESS_ROUTE_SELECTED` adds only `note_format=1 format_reason=format_invalid`; `2` writes format 2
  with `note_format=2 format_reason=-`. (The checked-route case was dropped in reading 4: SPEC-099 removed that route.)
- **Trace:** `HARNESS_ROUTE_SELECTED`.

### AC-8 · The server and MCP take format 2

- **Verified by:** `PipelineResult` tests with a base generator's format-2 note (part R); again after part P on a local stand,
  `read_note` over MCP of a format-2 note the writer wrote.
- **Passes when:** `verifyNote` accepts it with today's kind and digest checks; MCP returns its bytes and the new sentence.
  **Fail-before:** today `verifyNote` throws `invalid_note_header` on it.

### AC-9 · Search part S0, alone

- **Verified by:** `cut_note` on the 19 format-1 samples before and after S0 (`cutrun.py` of the audit); the module's
  tests, including invented cases of: section titles that differ from the literal headings (a level-1 section closing the
  level-2 before it); a map that stops before later literal headings; a setext heading-only fragment; `# comment` lines in a
  fence; front matter with `# Title`; a heading-only fragment followed by a sibling of its level; a level-3 heading-only
  section; a heading-only last fragment and a run of them at the end; a dropped first fragment with cards; an entry
  anchored on a dropped fragment and the fragment after it; a level-3 row ignored in the path; front matter, then
  `# Title` whose row has a model title, then a body fragment with no row of its own; the round-3 review's probes P2
  (blank lines, then `# Title` with a model title, in f1 and a window after it in f2), P3 (a stale model row "July
  wrap-up" anchored at a fragment `Late July wrap-up.` then `## August`, and a later fragment of August text) and P8 (a
  lead row "Weekly notes" whose fragment opens with `Notes.` then `## Budget`, and the window fragment after it). `Search.test.ts` with a
  `NOTE_INDEXED` line holding both new counters. The sample test freezes the pre-S0 text digest of every unit of the 19
  samples.
- **Passes when:**
  - no unit context holds more than 2 topic titles or 3 borrowed keywords;
  - a unit carries the section path exactly where the header knows its governing literal heading, else the literal path;
    in the long log (`01a25aa7-f670`) the units of f62–f64 carry their own literal path (August to November), as before S0;
    in the front-matter case and in P2 the fragment after the title shows the model title, not the literal `Title`; in P3
    the August fragment's path is "Log · August" (literal), not "July wrap-up"; in P8 the window's path is
    "Log · Budget", not "Weekly notes";
  - a fragment yields no unit exactly when S0-3 and S0-4 hold: the tests assert the dropped set; on the long log it is
    {f14, f26, f38, f50}, and f2 "March 2026" (followed by level-2 sections of its own level) keeps its unit; every other
    unit's text digest equals the frozen pre-S0 digest, asserted by the sample test;
  - no card id names a dropped anchor; no entry has two cards on one unit; a moved card is linked to its entry by
    `repeated_semantic_cards`;
  - `NOTE_INDEXED` carries `dropped_units` and `moved_cards`, and the server relays the line;
  - `CUT_VERSION` is 11 (S0's first build's 10, + 1) and both tests assert it; `search/AGENTS.md` names the current value.

### AC-10 · Search part S2: a card lands on its quote's unit

- **Verified by:** `cut_note` on the base generator's notes (part R); again after part P on the AC-2 notes and on the 19
  format-2 notes of AC-14.
- **Passes when:** every card of a point, topic or outcome targets a unit holding the start of one of its ranges (or S0-5's
  unit); every unit that holds a range start has a card; section cards exist for each gisted section; mention terms follow
  S2-4. Reported beside the format-1 figure of uncarded units (8, 45 and 11, `VERIFY.md` §5).

### AC-11 · The graph reads format 2 with quote-level ranges and typed seeds

- **Verified by:** the graph's tests on the base generator's notes (part R); again after part P on the AC-2 notes;
  `HEADER_DRAFT.json` of one AC-16 run.
- **Passes when:** point, topic, outcome and mention rows have `ranges` from `at` (none wider than its quotes);
  `from: format_2`; typed mentions are seeds and untyped ones render the new line; format-1 drafts are unchanged; the
  `DRAFT` text no longer says "facts".

### AC-12 · The note panel shows the header's sections (part W)

- **Verified by:** a real browser on a local stand with a format-1 and a format-2 Harness note and a broken copy of each, per
  the app repository's rule; the web tests of part 10's checks.
- **Passes when:** both notes show section rows by level and topic rows; a click scrolls to the fragment; each broken copy
  shows no rows and its text as today; compact and PDF notes show what they show today.

### AC-13 · Every new log line reaches the host

- **Verified by:** `PipelineProcess.test.ts` and the fixture test with one line of each new block, key and reason.
- **Passes when:** none is dropped; a line with an unlisted key would be (the existing negative case).

### AC-14 · Live: the 19 sources described with format 2 meet the size, token and cost bars

- **Verified by:** a local stand seeded with a copy of the SPEC-096 live stand's data; first, with the variable absent,
  `again` on each of the 19 notes (the fresh format-1 "before", part 12; spend ≤ USD 0.60); then the variable set to `2`,
  a type file from that stand's graph, `again` on each of the 19 notes; a separate Verifier recounts from the notes and the
  log.
- **Passes when:** all 19 are described; part 12's header, token, cost and kept/proposed bars hold (a miss goes to the
  owner, part 12); the report lists the format's drops by reason, each Architect's figure that dropped something, and the notes S31 sent to
  the headings map; every
  note passes AC-5; no published description is in another language than its source without the `language_remark` mark.
  Spend ≤ USD 0.80.

### AC-15 · Search recall does not regress

- **Verified by:** the frozen `spec097_questions.toml`, (a) offline: a script that indexes the cut notes and asks through
  `kos_search.rank.search` with no jobs (words and exact engines; no network), the 19 format-1 notes cut with S0 in place
  against the 19 format-2 notes; (b) live: `check_search_recall.py` on a local stand (S0 deployed) before and after AC-14's
  `again`.
- **Passes when:** in both, format 2's MRR ≥ format 1's − 0.02 and its @8 ≥ format 1's; the report lists each question's
  place in both, with a written reading of every question whose place is worse.

### AC-16 · The graph's bar holds with mentions as seeds

- **Verified by:** SPEC-096 AC-11's recipe on the 17 persona notes of AC-14 (format 2): the Harness route once with
  `--spend-cap 1.00` and the direct route once; the scorer `xt.py` (product decision 376, its addendum of 2026-12-10; reading 4, F2).
- **Passes when:** each run finds ≥ 40 of 45 core objects on the notes it completes, with no more wrong merges and
  duplicate persons than the same route on the format-1 notes (SPEC-096 AC-11, the evidence kept outside the repository:
  Harness 42 of 45, 1 wrong merge, 0 duplicate persons on 13 notes; direct 41 of 45, 0, 0 on 17); the report names the
  notes each run completed and adds the share of `HEADER_DRAFT` rows whose ranges are narrower than their fragments.
  Spend ≤ USD 1.05.

### AC-17 · Stored notes stay; `again` writes format 2

- **Verified by:** the stand of AC-14 before `again`.
- **Passes when:** every stored note's bytes and content ID are unchanged after the build is deployed; the index re-cuts
  once per `CUT_VERSION` raise and logs it (`reason=cut_version`); only notes described again are format 2.

### AC-18 · Nothing outside the scope changes

- **Verified by:** `git diff --stat` against the tree after the in-flight merges; the four modules' suites.
- **Passes when:** only the files of "May change" differ; with the variable absent the passes route's outputs are
  byte-identical (AC-7).

## Scope of change

**Build order.** The three builds in flight write the same files: SPEC-095 part I (`harness_passes.py`,
`harness_validation.py`, `harness_enrich.py`, `door_store.py`, `harness_broker.py`, the fixture, `PipelineResult.ts`,
`ProcessingState.ts`, `processingWords.ts`, `PipelineProcess.ts`); SPEC-010 Amendment 4 (`speech/`, `PipelineProcess.ts`,
the fixture, `speech_v2/trace_events.txt`); SPEC-096 (f) (`apps/graph/src/kos_graph/harness/` including `inputs.py` and
`passes.py`, graph tests). Parts R, P and W start after all three are accepted and merged in the working copy, and keep their
changes. **2026-12-10 (reading 4): all three are merged (`ccf91f8`, `a0bcc71`, `edd67da`), SPEC-099 is merged on top
(`08ea554`), and the working copy is at `e5d55e3`; items 1 and 3 to 6 remain, item 2 is done.**

1. AC-1 (no code), any time; its chosen form gates part R.
2. Part S0 (`apps/search` and S0-6's two counters in `server/src/Search.ts`, which none of the three touches): any time,
   keeping the uncommitted search work in the tree. *Done: built, reviewed and merged in `edd67da` (2026-12-10),
   `CUT_VERSION` 11, deployed (product `docs/STATE.md`).*
3. Part R, the readers: the reader and its twin, the server, MCP, graph, search S2; tested on the base generator's notes
   (AC-5, AC-8, AC-10, AC-11).
4. Part P, the writer, behind the variable (AC-2 to AC-4, AC-7, AC-13); then AC-10 and AC-11 again on its notes.
5. Part W, the panel (AC-12).
6. AC-14 to AC-17 on the stand, with AC-14's fresh format-1 "before", stops summing to at most USD 2.50, within the
   project's USD 3 a task (product decision 376, its addendum of 2026-12-10; reading 4, F3).

**May change** (in `apps/`; the main copy gets the same files on merge):

- `mdfy-pipeline/src/memory_os/harness_note_reader.py` and `scenarios/harness_note_reader.py` (byte-identical): part 6.
- `mdfy-pipeline/src/memory_os/harness_validation.py`: `_render`, `render_note`, `_front`/`FLOW_KEYS` for format 2, the
  marks and `navigation`; `MAX_FIELDS_V2`. Format 1's paths unchanged.
- `mdfy-pipeline/src/memory_os/harness_passes.py`: the format-2 prompts (part 4), `check`/`place_sections` S21–S31 and
  S2's keys, `at`, mentions, the type list, the log of part 11.
- `mdfy-pipeline/src/memory_os/harness_enrich.py`: the variable, the type file, passing both to `harness_passes.run`.
- `mdfy-pipeline/tests/` (new tests of AC-2 to AC-7, AC-13), `tests/fixtures/host_vocabulary.json`; `scenarios/`: the
  AC-1 and AC-14 to AC-17 records, `spec097_questions.toml`, the offline recall script, the base generator.
- `server/src/PipelineResult.ts` (line 326), `server/src/McpPipeline.ts` (the description), `server/src/PipelineProcess.ts`,
  `server/src/Search.ts` (two counters, S0-6), and their tests.
- `search/src/kos_search/cut.py`, `semantic.py` (the section path), `store.py` (`CUT_VERSION`), `server.py` (S0-6's
  counts on `NOTE_INDEXED` and through `_intake`), search tests including
  `test_cut_parts.py`, `test_http.py` and `test_cut_s0.py` (S2's raise to 12); `cut.py`, `semantic.py`, `server.py` and
  `Search.ts` were changed by S0 already, and S2 changes `cut.py` and `store.py` again.
- `graph/src/kos_graph/extraction/note.py`, `extraction/run.py` (line 155), `harness/inputs.py` (line 167), `harness/passes.py` (the
  `DRAFT` sentence), graph tests and recorded digests.
- `web/src/noteContents.ts`, `noteContentsView.tsx`, `notePanel.tsx` and their tests (part W).
- `mdfy-pipeline/AGENTS.md`, `docs/architecture/MAP.md`, `search/AGENTS.md`, `graph/AGENTS.md`: one paragraph each.

**Must not change:** everything SPEC-095 part I lists as unchanged and SPEC-099's B7 (what must keep working); format 1 as written with the
variable absent; `CLASS_CONTRACT`, `ATTRIBUTION`, `class_contract_sha256`; S1–S20 for format 1; `harness_sections.py`;
`compact_wire.py`, `header_items.py`, the speech, PDF, compact and office readers; `MAX_HEADER_BYTES`; the broker, the
worker, the caps (USD 0.50 a description, the day's ceiling); `door.py`, `door_steps.py`, `door_store.py`,
`fragment_metadata.py`; `graph/extraction/prompt.py` and the direct prompt digests; the graph's matching, `draft.py`,
`stages.py`, `backfill.py`, `commands.py`; `rank.py`, search `readers.py`; `GraphRun.ts`; anything in `Search.ts` beyond S0-6's two counters; the models-file
schema; SPEC-010's files.

**Size.** About 700 lines of code and 900 of tests over four modules; two or three implementer sessions (S0, R+P, W),
then the stand day.

## Open questions

- [closed] **1. Code enforces format 2's own limits.** The owner answered (translated): "Code enforces, as remarks"
  (product decision 376, its section "The format's limits are enforced by code as remarks"). The four limits he named are
  S22, S23's long-section rule, S24 and S25; for format 2 the answer replaces SPEC-095 part 5's "code does not check counts
  or the outcome rule". Everything else stays prompt-only (B1).
- [non-blocking] **2. Where Enrich gets the types.** Default: the instance's `kos-graph registry show --json` file named by
  `MEMORY_OS_MENTION_TYPES_FILE`; absent → untyped. Alternative: a free type word that the graph resolves by name and alias.
- [non-blocking] **3. The search set.** Default: 30 new invented questions on the 19 sources. Alternative: the existing
  t053 sets with their 43 sources described by Harness twice (about USD 2.5 more, over the task's USD 3).
- [closed] **4. The "before".** The owner took the alternative on 2026-12-10 (product decision 376, its addendum of 2026-12-10; translated: "Up to $2.50"): a fresh
  format-1 run of the 19 sources on a local stand (about USD 0.47, stop USD 0.60), since the recorded run predates SPEC-095
  part I and SPEC-099 (reading 4, F1).
- [non-blocking] **5. Recordings get no sections, so no gists and no topics:** their header has summary points, outcomes
  and mentions only (as SPEC-095's open question 10). Default: as is; the owner is told.
- [non-blocking] **6. No `at` on `title`, `author`, `date`.** Default: none (`credit_ranges` covers the front matter; the
  graph finds literal credits itself). Alternative: an `at` map for the core.
- [non-blocking] **7. Untyped mentions stay out of the graph's candidate lookup.** Default: yes, they reach only the draft
  and the seed text.
- [non-blocking] **8. The panel also builds navigation for format-1 Harness notes** (same header keys). Default: yes.
- [non-blocking] **9. The Architect's figures** (the list "Figures chosen by the Architect"). Default: as written; AC-14
  reports where each one dropped or bounded something.
- [non-blocking] **10. Product decision 346's open point** ("whether `summary_points` fold into `topics`"): not folded;
  points are bounded by size and topics narrowed to cross-section themes.

---
id: SPEC-074
title: New object and link types come through the owner's inbox of proposals and are filled from the draft and a targeted backfill; extraction runs in stages over a two-level registry
roadmap: R-07
status: ready
created: 2026-12-03
updated: 2026-12-10
---

Changed in part by [SPEC-096](SPEC-096-object-extraction-is-a-harness-draft-from-the-enrich-header-then-review-passes.md) Amendment 2026-12-09 (c): on both routes, a backfill drops as `type_conflict` an item that names a known object of another root (see that amendment). *[Amendment 6]* Not when the item's type narrows that root: such an item may retype the known object (Amendment 6).

*[2026-12-11]* [SPEC-101](SPEC-101-the-inbox-of-proposed-types-is-a-page-of-the-app-and-tools-of-its-mcp.md) (ready) relays the inbox's tools on the app's `/mcp` and adds, read-only, `merged_into` to a listed entry and `--route` with a `spend` block (not in the digest) to `types preview`; the tool `types_preview` gains `route`.

*[2026-12-11]* [SPEC-101 Amendment (a)](SPEC-101-the-inbox-of-proposed-types-is-a-page-of-the-app-and-tools-of-its-mcp.md#amendment-a-2026-12-11) changes "Do not propose" (the app's built-in types lead the object levels' block; "Types proposed earlier" leaves out entries of their names), step 8R and "Proposals reach the inbox" (a proposal of a built-in name is `builtin`, not placed, and its items are dropped as `reserved_type`), and adds `notes_ever`, `instances_ever`, `builtin` to a listed entry.

*[2026-12-16]* [SPEC-122](SPEC-122-the-graph-reads-the-owners-type-change-back-into-its-store.md) (T-131) changes Amendment 6's retype ledger in part: each graph command that reads the Lake reads the objects' types back at its start, and an owner's change becomes an owner row in the ledger (`decided_by: owner`) that holds the type as an undone row does, so the index follows it and no rule retypes the object again; `retype undo` refuses such a row (`owner_set`).

Product task `T-317` (roadmap item `R-63` of the product records), product decision `DEC-339` (the owner's, 2026-12-03).
It builds on [SPEC-069](SPEC-069-the-graph-module-extracts-matches-and-writes-objects-into-a-test-lake.md) (with its
amendments 1 to 26 *[amendments 25–26, reading]*) and [SPEC-070](SPEC-070-assertions-and-the-projection-of-current-links-and-values.md) (with its
amendments 1 to 16), and on the product decisions `DEC-321` (the draft), `DEC-322` (matching in layers), `DEC-326`
(the registry; its point 3.3 in the deployed instance and its point 4 are changed by `DEC-339`; its point 1, "a method
is a subtype of Work", stands), `DEC-327` (the content node), `DEC-332` (assertions) and `DEC-333` (Terra with the type
list; the bar of 40 of 45). Where this text and one of the two earlier specifications differ, this text wins for what
it names; the lines it changes are listed in "Amendments to SPEC-069 and SPEC-070", and the orchestrator marks the
earlier texts. Module decisions written with it:
[DEC-076](../decisions/DEC-076-the-inbox-tools-are-served-by-the-modules-own-stdio-mcp-server-under-one-contract-the-app-relays-later.md)
(where the MCP tools live) and
[DEC-077](../decisions/DEC-077-an-instances-registry-is-the-base-file-plus-releases-kept-in-its-store-and-coverage-per-note-and-type-decides-the-backfill.md)
(the instance's registry, its versions and the coverage that decides a backfill).

Why: the first extraction on the owner's own data (one article) gave 17 objects of 4 types and 3 links, and 0
proposals. The article's concepts, the links of a concept to its author and the books it cites were lost, because
registry 0.1 had no type for them and a proposal needed an existing parent (`DEC-326` 3.1). Only these counts are known
here.

## Current state (checked in the code of the working copy on 2026-12-03)

The module `apps/graph/` is uncommitted work on base `fbc04d2`; what follows was read in its files.

- **The registry** (`registry.py`) loads the base file `registry/base.toml` (version `0.1`) and the files of
  `--registry`, with keys unique across all files (`duplicate_key`), versions compared as tuples of integers, the
  highest file version taken as the registry's. A file cannot change an entry another file holds: a link class's
  `subject_types` and `object_types` are fixed by the one file that names it. The registry has no field for a
  definition; the one-line definitions the model sees are module text (`extraction/registry_view.py`, `DEFINITIONS`;
  SPEC-069 amendment 15). SPEC-069 amendment 29 rewrites the `task` definition (a commitment, open or already kept) and
  the `meeting` definition (also one named only in passing) there, shown to the single and the roots pass alike
  *[SPEC-069 amendment 29]*. The file's types directly under `thing`: `person`, `organization`, `product`, `work` and
  `content` (made by code, so not a root in this specification's sense); under `work`: `project`, `task`, `meeting`,
  `system_work`; under `content`: `meeting_recording`; system types beside them.
- **Ensuring the registry on a Lake** (`registry.Ensure.run`) creates a missing type under its parent's Lake type,
  creates a missing property on a class's first subject type with the expected type when the class has exactly one
  object type, and then, for every subject type the class names, calls `add_property` when that type does not show the
  property yet. A property already mapped keeps the expected type it was created with. A registry whose version is lower
  than a version already ensured on the Lake is refused `registry_older_than_lake`.
- **The note run** (`extraction/run.py`) makes one model request (two with a schema retry; a timeout, 429 or 5xx is
  retried inside the same request, SPEC-069 step 8) with `extraction/prompt.py`'s `PROMPT`: the measurement's t1 prompt
  (digest `9cb84a9b…`) filled by SPEC-069 amendment 17's rule; the slot text's own digest, recorded on every run, is
  `0f770346…` (with SPEC-069 amendment 29 a new digest, set by the build) *[SPEC-069 amendment 29]*. The system line is SPEC-069 amendment 13's. The prompt shows every object type, link type and value
  class at once. It allows a `type_proposal` only "under one existing parent"; an object under a proposal takes the
  parent's type and carries `candidate`. The schema check (`extraction/draft.py`) refuses a proposal whose `parent` is
  neither an object type nor a link type of the registry (`unknown_type`), and an answer `id` starting `K-` or `M-`
  (`id_invalid`). Proposals are only counted (`MATCHES_DECIDED proposals`, `DRAFT_STORED type_proposal`) and stay in
  the draft; nothing reads them later.
- **The shortcut** (SPEC-069 step 4, `run.process_note`) treats a content as `unchanged` only when the latest `done` run
  has the same note content ID, extractor version (`EXTRACTOR_VERSION = "2"`, in `extraction/__init__.py`), prompt
  digest **and registry version**. So a new registry version today makes `process --all` extract every note again.
- **Each run records the registry version** it was read with: `run_runs.registry_version` and the draft's
  `registry_version`. A run's batch is `complete: true` (`batch.build`), so a later complete batch of the same file
  withdraws what it no longer claims (SPEC-070 "Withdrawal").
- **The store** is at version 2 (`store.MIGRATIONS`: `0001_store_and_assertions`, `0002_extraction`). `draft_blocks`
  has a `CHECK` on its five block names and `draft_calls` is keyed by `(run, attempt)`. A read-only open does not
  migrate.
- **The module has no server and no MCP server of its own.** It is a command-line program; SPEC-069's child (`serve`,
  slice 6, week 51) is not built, and the app's `/mcp` has no tool that reaches the module. It speaks to the app's `/mcp`
  only as a client (`lake.py`).
- **The fault table** (`fault.py`) holds `exit:after_object:<n>`, `exit:after_value:<n>` and `malformed_first`; a fired
  `exit:` fault ends the process with status 70.
- **The reader** gives `fragments` with `id`, `start`, `end` and `anchor` (the rendered fragment anchor), `spans`,
  `guide`, `eligible_runs` or `eligible_start` (`mdfy-pipeline/scenarios/compact_note_reader.py`). The module's units
  are `fragment:<id>`; the fragment's `anchor` is not kept today.
- **The candidate line** (`matching._line`) is `<label> | <type key> | <name>` and ` | aliases: <a>; <b>` when the object
  has aliases.

Not checked: the deployed instance beyond the counts above; the app's web page for objects of a type created by a
release (the Objects tab is week 51).

## What we build

### Words

- A **root** is an object type directly under `thing` that the model extracts (not system, not made by code). A
  **subtype** is such a type whose parent is a root. The **subtree** of a root is the root and its subtypes. Two types
  are **compatible** when they are equal or one is the other's ancestor (SPEC-069 amendment 2). The registry has **two
  levels**: no extractable type is deeper than a subtype.
- A **pass root** is a type the roots pass shows as a type of its own: every root, and, under the root Work, its
  subtypes Project, Task and Meeting (the owner's answer of 2026-12-03 in `DEC-339`, as in the measured t1). In the Lake
  Project, Task and Meeting stay under Work. A **hidden subtype** of a pass root is an extractable subtype under it that
  is not itself a pass root; with the base registry there is none. *[Amendment 2]*
- **Made by code**: the object types `content`, `meeting_recording`, `assertion` and the link types `records`,
  `mentioned_in`, `same_as`, `possibly_same_as` (SPEC-069 amendment 15 and step 13); in staged runs and backfills also
  `system_work`, whose objects are the module's own runs (`DEC-324`), so it is neither a pass root nor a hidden
  subtype and an item typed so is kept `reserved_type` *[Amendment 2]*.
- A **pass** is one kind of model request inside a note run: **roots**, **subtypes** (one per root), **links**,
  **backfill**. A **staged run** is a note run of passes roots, subtypes and links. A **single run** is SPEC-069's run of
  one request.
- A **proposal** is a `type_proposal` item of an answer. An **instance** is an item whose type is a proposal of its
  answer or the name of an open entry (below): an `object` item for an object type, a `link` item for a link type. A
  **root-level instance** is an `object` instance of a level-`root` proposal or entry; a **subtype-level instance** is one
  of level `subtype`.
- An **entry** is one line of the inbox (`P-0001`, `P-0002`, …): a candidate type with the proposals and instances that
  name it across notes. Its **status** is `pending`, `deferred`, `accepted`, `merged`, `rejected` or `applied`. An
  **open** entry is `pending`, `deferred` or `accepted`.
- A **release** is the set of entries applied together; it raises the registry's version once. The **open release** is
  what is `accepted` or `merged` and not yet applied.
- A **full run** is a staged or single run started by `process` (trigger `cli`, later `feed`). A **fill run** makes
  objects and links from a full run's draft with no model. A **backfill run** reads a note again with a narrow request
  for types that did not exist when its full run read it.
- A type (object type or link class, never a widening) is **new for a note** when its `since` is higher than the
  registry version of the note's latest `done` full run (versions compared as SPEC-070 compares them). A note is
  **covered** for a type when the type is not new for it, or a fill or backfill of the same note (the same note content
  ID) recorded it. A type new for a note and not covered is **missing** for it. A type new for a note is **unread** for
  it while no backfill run of that note has read for it: it is missing for the note, or it was born in the latest
  applied release and has only a row of how `draft` *[Amendment 1]* *[Amendment 2]*. For one backfill run, "the latest
  applied release" is **the release the run belongs to**: the newest release among the births of the types missing for
  its note when the run is planned. So a backfill of release 1 finished only after release 2 was applied belongs to
  release 2 when the note also misses a release-2 type, and to release 1 otherwise; the one case left (a note missing
  types of both releases) shows the classes of its missing release-1 types, since they are missing, and not those of
  its release-1 types covered by its draft alone *[Amendment 2, reading]*.

### The registry in two levels, with releases

1. **Composition.** The registry of a store is the files (SPEC-070's base file and the store's **recorded file set**,
   item 7, loaded as today) followed by the store's **applied releases**, in release order. A release holds entries of four kinds:
   `object_type` (key, name, parent `thing` or a root key, aliases, definition), `link_class` (key, name, subject types,
   object types, `single_valued = false`, aliases, definition), `type_alias` (a type or link class key and one alias) and
   `widen` (a link class key, subject types added, object types added, and optionally a new definition). Every command
   that loads a registry composes it this way: SPEC-069's `process`, `show`, `export`; SPEC-070's `schema ensure`,
   `enter`, `project`, `history`; and this specification's commands. Composition logs `REGISTRY_COMPOSED`.
2. **The version.** With F the files' version (as SPEC-070 takes it) and N the number of applied releases, the version
   is `F` when N is 0, else `F.N` (`0.1`, then `0.1.1`, `0.1.2`, …). N never goes back, so versions only rise. Each
   release entry's `since` is the version of its release. A release records the version F it was made on.
3. **Refusals of a composed registry** (exit 6, `REGISTRY_REFUSED`, nothing written): SPEC-070's reasons on the composed
   set (a release entry naming a type that no file or earlier release now holds is `unknown_type` or `unknown_parent`:
   the recorded file set must keep the file its releases rest on), `registry_file_missing` and `registry_file_changed`
   (item 7), and `too_deep` (an extractable object type
   whose parent is not `thing` and whose parent's parent is not `thing`), `widen_unknown` (a `widen` of a key that is not
   a link class), `widen_adds_nothing` (a `widen` whose subject and object types are all already the class's),
   `alias_taken` (a `type_alias` that is the name or alias of another type of the same kind), `release_conflict` (a
   release key that a file now also holds with another kind or parent). When a file later holds a release key **with
   the same kind and parent**, the file's entry wins and the release's entry is skipped (`REGISTRY_COMPOSED shadowed=n`);
   the key keeps its Lake mapping and the release's `since`, so notes that were covered for it stay covered. Above 15 roots, `REGISTRY_COMPOSED` carries `roots_over=1`, a notice only; type
   packs are not built here.
4. **Definitions.** The model sees each type's definition: file types from `registry_view.DEFINITIONS`, release types
   from their entries, a widened class from its last `widen` entry's definition when one gives it.
5. **Code widens its own classes.** For each new root of a release, the release also holds, made by code (`by_code`),
   `widen` entries adding the root to the subject types of `mentioned_in`, `same_as` and `possibly_same_as`.
6. **On the Lake** a release is ensured as SPEC-070 ensures a registry, with no change to that code: a new type is
   created under its parent's Lake type, a new class's property on its first subject type, and a widened class's
   property is added to each new subject type (`add_property`). A widened class keeps the expected type it was created
   with; a value of a new object type then logs SPEC-070's `TYPE_UNEXPECTED` and is entered (expected types refuse
   nothing).
7. **The recorded file set.** The store records which extension files the instance uses: each file's path and
   SHA-256, under a file ID (`F-1`, `F-2`, …) (table `reg_files`). The base file is not in the set: it ships with the
   code, and its version is part of F. Every command and tool that composes a registry uses the recorded set, and only
   it: `process`, `show`, `export`, `schema ensure`, `enter`, `project`, `history`, `types preview`, `types apply`,
   `registry show`, the inbox's accept and add checks (`key_taken`, `name_taken`, the domain, range and widen checks),
   and the tools `types_preview`, `registry_show`, `inbox_accept` and `inbox_add`. A **writing** command given
   `--registry FILE…` sets the recorded set to exactly those files (their absolute paths and digests): it composes in
   memory with the new set first, and records the set in the same transaction as its first write only after the
   composition passes, so a refused composition leaves the recorded set as it was;
   `--registry-none` empties it; without either the set stays as recorded. A read-only command (`show`, `export`,
   `history`, `registry show`) given `--registry` refuses `registry_files_differ` (exit 6) unless the files given are
   the recorded set. `types preview --registry FILE… | --registry-none` instead computes with the set given, records
   nothing, and puts that set in its digest; `types apply` given the same set then records it and matches the digest,
   so a new set needs no `schema ensure` first. Without the option, the preview uses the recorded set *[Amendment 3]*. A recorded file that no longer exists is refused `registry_file_missing`, one whose
   SHA-256 has changed `registry_file_changed` (both exit 6, `REGISTRY_REFUSED` with the file ID, before any write and
   before the Lake is opened); a person who changed a file on purpose gives it again with `--registry` on a writing
   command. A change of the set logs `REGISTRY_FILES_RECORDED` with the file IDs and the first 16 hex digits of each
   digest, never a path. The recorded set (file IDs and digests) and F are part of the preview's digest, so a set
   recorded anew between `types preview` and `types apply` is `preview_stale`, and a file changed in place is
   `registry_file_changed`.
8. `kos-graph registry show --data DIR [--json] [--toml]` prints the composed registry, with the recorded file set (IDs
   and digests): version, releases (number,
   version, date, entries), roots with their subtrees, the pass roots, link classes with domain (subject types) and
   range (object types) and their `since`, each widening with its own `since` (its release's version) and what it
   added *[Amendment 2]*, value classes, definitions. `--toml` prints it in the registry file format with definitions as comments. It
   reads only.

### The store: steps `0003_types_and_stages` (version 3) and `0004_proposal_stem_keys` (version 4) *[Amendment 1]*

Appended to `store.MIGRATIONS`; the rows of steps 1 and 2 are not changed. Step 3 makes the tables below. Step 4
(Amendment 1, item 2) recomputes the `stem_key` column of `inbox_entries` and `inbox_forms` from their stored names and
forms, and changes no other column or table; the code's last step is then 4. *[Amendment 1]*

| Table or column | One row per | Holds |
|---|---|---|
| `reg_releases` | applied release | `release` (1, 2, …), `version`, `files_version`, `applied_at`, the command run, the preview digest |
| `reg_entries` | entry of a release | `release`, order, kind (`object_type`, `link_class`, `type_alias`, `widen`), key, the entry as canonical JSON, the decision it comes from (or `by_code`) |
| `inbox_entries` | entry | `entry_id` (`P-nnnn`), kind (`object_type`, `link_type`), level (`root`, `subtype`, `link`), parent (subtype only), name, normalised, Latin and stem keys, definition, origin (`model`, `owner`, `pack`), suggested fields (canonical JSON, from a pack), `widens`, status, `merged_into` (an entry ID or a registry key), `release`, created run and time |
| `inbox_forms` | name under which an entry was proposed or added | entry, form, normalised, Latin and stem keys, run |
| `inbox_proposals` | proposal item | entry (or none), run, draft, stored item ID, content ID, outcome (`new`, `joined`, `suppressed`, `existing_type`), the type or class it resolved to |
| `inbox_instances` | instance item | entry, run, draft, stored item ID, content ID, note content ID, kind (`object`, `link`), level, `written` (true for a subtype-level instance), name, quote, `quote_found`, unit, byte range, anchor |
| `inbox_decisions` | decision | `decision_id`, entry, action (`add`, `accept`, `merge`, `defer`, `reject`, `reopen`), `by`, `basis`, the fields as canonical JSON, time, command run |
| `reg_coverage` | (content, note content ID, type key) covered by a fill or a backfill | how (`draft`, `backfill`; a backfill run sets `backfill` on a `draft` row it read for *[Amendment 1]*), run, release |
| `reg_files` | file of the recorded set | file ID (`F-n`), absolute path, SHA-256, recorded time and command run; a set replaced is kept with `replaced_at` |
| `draft_stage_blocks` | data block of a pass | run, stage (`roots`, `subtypes:<root key>`, `links`, `backfill`), block, text, SHA-256 |
| `run_runs` + `mode`, `registry_release`, `from_run`, `stages_json` | note run | `mode` (`single`, `staged`, `fill`, `backfill`; empty reads as `single`), the number of applied releases at the run (empty reads as 0), the full run a fill or backfill rests on, per-pass requests, tokens and seconds |
| `draft_calls` + `stage` | model request | the pass of the request; `attempt` is numbered across the run (1, 2, …), so the key `(run, attempt)` holds |
| `draft_items` + `stage`, `entry` | item | the pass that gave the item; the entry of a proposal or an instance |

The **registry version per note** (`DEC-339`) is `run_runs.registry_version` and `registry_release` of its runs; the
draft repeats both. **Fill and backfill drafts** (`draft_drafts`) take the source content ID, note content ID, epoch and
eligible digest of their full run, the staged run's extractor version of the build (`3.3` with SPEC-069 amendment
25) *[amendment 25]*, `3.6` with SPEC-069 amendment 29 *[SPEC-069 amendment 29]*, `draft_version` 3, the registry version of their own run, and
`prompt_digest` `-` (fill) or the backfill prompt's digest (backfill); `status` as SPEC-069 says. `store info` adds the
counts of entries by status, releases and coverage rows.

A read-only command (`inbox list`, `inbox show`, `types preview`, `registry show`, the MCP server's reading tools) on a
store below version 3 answers as if the new tables were empty and puts `store_version` in its answer; on a version-3
store it answers from the stored keys as they are (the old stem keys) with `store_version: 3` *[Amendment 1]*; a writing command
migrates first (`STORE_MIGRATED`), as SPEC-070 says.

### One staged run

`process` takes `--passes staged|single` (default `staged`). `single` is SPEC-069's run as written (prompt, system
line, retry, draft version 2) with two changes of its policy only, the owner's guard and the dropped owner aliases of
step 11; for them its extractor version rises from `2` to `2.1`, and to `2.2` with Amendment 3's guard *[Amendment 3]*, and to `2.3` with SPEC-069 amendment 25 *[amendment 25]*, so the shortcut runs each single-read note once
again; it is kept for measurement and as a fallback; its proposals stay in its draft and never reach the inbox. A staged
run has extractor version `3.1` (the build of Amendment 2; `3` before it) *[Amendment 2, reading]*, `3.2` with
Amendment 3's guard and rule layer *[Amendment 3]*, and `3.3` with SPEC-069 amendment 25 *[amendment 25]* *[amendments 25–26, reading]*, and `3.4` with SPEC-069 amendment 28, whose merge guard also judges the backfill's picks (step 11 (b) of the owner's guard is its exemption (b)) *[SPEC-069 amendment 28]*; `3.4` (and the single run's `2.4`) also cover its revision 2, the second look: a pick the guard refuses goes to one more request per note run (`second_look`), in staged, single and backfill runs, and is taken only on a "same" with a quote found in the note; so step 11 (b) and the targeted backfill's "honours the model's pick" are narrowed further, and every injected run asks the egress question as a real one does *[SPEC-069 amendment 28, revision 2, reading]*. It is `3.5` (and the single run's `2.5`) with that amendment's revision 4, an alias as a hint: a form stored only by a second look admits no merge by code in staged, single, fill and backfill runs, and a match through it goes to the second look again *[SPEC-069 amendment 28, revision 4]*. It is `3.6` (and the single run's `2.6`) with SPEC-069 amendment 29: the roots and single prompts ask for names from the note's own words and for the note's subject as one object, the `task` and `meeting` definitions change, a pick is exempt by key only when its name's words are in the note, and a looping answer's repeats are set aside in staged, single and backfill runs (the fill skips them); fill and backfill drafts take `3.6` *[SPEC-069 amendment 29]*. It is `3.9` (and the single run's `2.9`), after `3.7` and `3.8` with that amendment's later revisions, with SPEC-069 amendment 33: a one-word form carries a pick or a rule hit by code only when a fuller strong name of the same object holds its word, or the object was made by the same source content; fill and backfill drafts take `3.9` *[SPEC-069 amendment 33]*. It is `3.10` (and the single run's `2.10`) with SPEC-069 amendment 29's revision 4: the second look takes a proper name of a product, service or organisation as one individual in every note; fill and backfill drafts take `3.10` *[SPEC-069 amendment 29, revision 4]*. It is `3.11` (and the single run's `2.11`) with SPEC-069 amendment 35: the `task` definition asks for a definite doer and excludes a text's calls to all its readers, and the content's object is named by its file; fill and backfill drafts take `3.11` *[SPEC-069 amendment 35]*. Steps 1 to 7 and 12 to 14 of SPEC-069 hold
with the changes named here; steps 8 to 11 run in this order:

1. **8R** the roots request and its schema check (with its one retry);
2. code's subtype decisions, then **8S** one subtypes request per root that needs one, each with its schema check;
3. **8L** the links request and its schema check;
4. **step 10**, quotes, for the items of all passes;
5. the range check of links (proposals are resolved to existing types within each pass's check, and placed in the
   inbox at step 12);
6. **step 11**, the policy, once, on the final types;
7. step 12 (draft and index rows in one transaction) and on.

A schema failure twice in any pass, or `model_unavailable`, ends the run `not_done` with SPEC-069's reason; the draft
is kept with `failures` naming the pass; nothing is written.

**Items, labels and stored IDs.** Every answer's `id`s follow SPEC-069's rule and also must not start with `C-` (with
`K-` and `M-`: `id_invalid`) and must not equal a label listed to that pass (`id_repeated`). Items are stored under
`<stage>.<id>`: `r.<id>` for the roots pass, `s.<root key>.<id>` for a subtypes pass, `l.<id>` for the links pass,
`b.<id>` for a backfill, `f.<n>` for a fill. The draft keeps the `id` as given beside the stored ID. A later pass names a
roots item by the roots `id` as listed; code resolves it to `r.<id>`.

**Which items later passes see.** Every `object` item of the roots answer except one of a type made by code (kept
`reserved_type`) is listed to the links pass, whatever its quote (quotes are found at step 10; an item whose quote is
not found is not written, and a link to it then has `endpoint_unknown`). An item matched to a candidate label is listed
with ` | same as <label>`; a link may name either label, and both resolve to the same object.

**8R. The roots pass.** Blocks: SPEC-069's five in `draft_blocks` (the `registry` block being the roots view), and
`pending` and `do_not_propose` in `draft_stage_blocks`. Renderings, one line each:

- `registry`: `- <Name>: <definition>` for each pass root, in registry order; Work's line reads `- Work: Anything
  done or carried out that is not a project, a task or a meeting.` *[Amendment 2]*
- `pending`: `- <name>: <definition>` for each open entry of level `root`, at most 40 (most notes first, then entry
  ID); `(none)` when there are none. When the note's allowance has `scope: listed`, this block and `do_not_propose`
  (in every pass) are filtered as SPEC-069 amendment 27 says *[amendment 27, second look]*.
- `do_not_propose`: `- <name>` and its other forms after `; ` for each `rejected` entry of level `root`, at most 100
  (latest decision first); of one entry, its name and at most 4 other forms, the latest first by the run that added
  them, then by the latest row of `inbox_forms` (a form with no run counts as the oldest) *[Amendment 1]* *[Amendment 2]*; `(none)` when there are none.
- `candidates`: SPEC-069's line with the type written as the name of the object's own type, exactly as the
  `registry` block (or, for a hidden subtype, the subtypes pass) names it, never with its parent (`K-0003 | Task | …`) *[Amendment 2]*.
- `seeds`, `recorded_meeting`, `eligible_text`: as SPEC-069.

The answer `{"items": [...]}` has two kinds:

| Kind | Fields |
|---|---|
| `object` | `id`, `kind`, `type`, `name`, `aliases`, `match` (`new`, a candidate label, `M-REC`), `quote` |
| `type_proposal` | `id`, `kind`, `level` (`root`), `name`, `definition`, `quote` |

An object's `type` is resolved in this order: a pass root by key, name or alias; a hidden subtype by key, name or alias
(taken as its pass root, with the subtype as a hint); a value of the form `<X> (<Y>)` whose `<Y>` resolves by these
rules, as `<Y>` (else `<X>` when it resolves) *[Amendment 2]*; a type made by code (`reserved_type`, SPEC-069 amendment 15); the `id` of a
`type_proposal` of this answer; a form of an open entry of level `root` (an instance of that entry; a form of an entry
`merged` into another entry is that entry's, one merged into a type is that type). Anything else is `unknown_type` for
that item only: the item is dropped, kept in the draft with its reason, and not listed to later passes *[Amendment 2, reading]*. The
`<X> (<Y>)` form is accepted the same way by every object `type` of every pass, the subtypes pass's and the backfill's
included *[Amendment 2, reading]*.
An object instance's `match` is kept as given and not used.

**Code's subtype decisions**, for each object item of a pass root that has hidden subtypes *[Amendment 2]*, in this order,
recorded as `type_by`:
`meeting` (its match is `M-REC`: type `meeting`); `match` (its match is a candidate label whose object's type is in
the root's subtree: that type; the root itself when the object is of the root); `hint` (the roots pass named a
subtype); `rule` (exactly one rule hit, by SPEC-069 step 7's keys, among the index's objects of the root's subtree:
that object's type). Root-level instances are not refined. The rest go to the model.

**8S. The subtypes pass**, once for each pass root with hidden subtypes (in registry order) with at least one item
left; with the base registry and the first release it never runs *[Amendment 2]*. Blocks (stage
`subtypes:<root key>`): `subtree` (`- <Root>: <definition>`, then `- <Subtype>: <definition>` for each extractable
subtype under it, pass roots among them *[Amendment 2]*; Work's line is the roots block's, and no line names a type made
by code *[Amendment 2, reading]*),
`objects` (`<id> | <name> | "<quote>"` for each item left), `pending` and `do_not_propose` (entries of level `subtype`
under this root, rendered and bounded as above), `eligible_text`. The answer:

| Kind | Fields |
|---|---|
| `subtype` | `id`, `kind`, `object` (a listed `id`), `type` (a type of the subtree by key, name or alias, the root itself included; the `id` of a `type_proposal` of this answer; or a form of an open entry of level `subtype` under this root) |
| `type_proposal` | `id`, `kind`, `level` (`subtype`), `parent` (this root, by key, name or alias), `name`, `definition`, `quote` |

Every listed object should get exactly one `subtype` item. An object left without one keeps its pass root's type
(`type_by: kept`); a second `subtype` item for one object is dropped (`subtype_repeated`) *[Amendment 2]*. An object given a proposed
or pending subtype keeps the root as its type, is written as the root (`DEC-326` 3.1 at this level), and is a
subtype-level instance.

**8L. The links pass**, in every staged run (the owner is always a candidate, so the list is never empty). Blocks
(stage `links`):

- `objects`: `<label> | <type> | <name>` for each roots item listed (its type the final type, or `proposed: <name>`
  for a root-level instance; ` | same as <label>` when matched), each candidate label with its type, `M-REC | meeting |
  <its name>` when the note records a meeting, and `C-NOTE | content | this note`.
- `link_types`: `- <Name> (<domain names> -> <range names>): <definition>` for each link class not made by code whose
  subject types hold a type of a listed object (by compatibility) and whose object types hold a type of a listed object
  (`content` counts for `C-NOTE`); then the value classes whose subject types hold a listed type, rendered as
  `registry_view` renders them.
- `pending` and `do_not_propose` for level `link`; `eligible_text`.

The answer has SPEC-069's kinds `link`, `value` and `date` (`from`, `to` and `about` naming a listed label or an `id` of
this answer as SPEC-069 allows) and `type_proposal` with `level` (`link`), `name`, `definition`, `quote`. A link's
`type` is resolved in this order: a link class (any class, shown or not, by key, name or alias); the `id` of a
`type_proposal` of this answer; a form of an open entry of level `link`. Anything else is `unknown_type` for that item
only (dropped, kept in the draft, with the dates about it) *[Amendment 2, reading]*.

**Proposals that name an existing type.** At the pass, before the answer is stored, a proposal whose normalised, Latin
or proposal stem key (below) equals the name or an alias of a registry type of its kind (an object type for levels `root` and
`subtype`, a link class for level `link`) is resolved to that type: its instances become items of that type (an object
of a root, a subtype taken as a hint, a link of that class), and the proposal is kept with outcome `existing_type` and
the type it resolved to. Its links go through the range check like any link.

**The range check** (after step 10): a `link` of a class made by code is kept as SPEC-069 says (`reserved_type`, or
`same_as` kept); a link whose `from` object's type is not compatible with one of the class's subject types, or whose
`to` object's type is not compatible with one of its object types, is `range: out_of_range` and makes no claim; an
endpoint that is a root-level instance is out of range for every registry class; a link instance (of a proposal or an
open entry) is `range: proposed` and makes no claim; an endpoint that resolves to no written object is
`endpoint_unknown`. `C-NOTE` stands for the content (type `content` or `meeting_recording`) and resolves to the
content's `{ref}` or `{lake_id}`. Every other link is `range: ok`.

**9. The schema check, per pass.** SPEC-069's check and reasons applied to the pass's kinds and fields (`unknown_kind`
for another kind), with `level_invalid` (a proposal's `level` is not the pass's) and `parent_invalid` (a subtypes
proposal whose `parent` is not this root) added. *[Amendment 2]* In the subtypes, links and backfill passes:
- **References by name.** An `object` (subtypes), a `from`, `to` or `about` (links, backfill) that is not a label of the
  list and not an `id` of the answer, but whose normalised form (SPEC-069 amendment 7) equals the normalised name of
  exactly one listed object, resolves to that object's label (`ref_by: name`, the value kept as given). Objects are
  counted after `same as` is resolved: a roots item shown `| same as <label>` and that label are one object *[Amendment 2, reading]*.
- **One item dropped, not the answer.** A reference that is still unknown, or that names two or more listed objects, is
  `unknown_reference` for that item only: the item is dropped, kept in the draft with its reason, and so is every
  `date` item about it; the rest of the answer is taken. `unknown_type` is dropped the same way in every pass (see
  each pass's type resolution) *[Amendment 2, reading]*. A whole answer is still refused for every other reason.
- **The retry carries the reason.** When a staged or backfill answer is refused, the second request is the first
  request's body with one more message appended after the user message, a user message of exactly this text:
  `Your previous answer was refused: <reason> at <where>. Write the whole JSON object again and follow the rules
  above.` Here `<reason>` is the schema code, and `<where>` is the JSON path of the item or field refused
  (`items[3].type`), or `$` when the reason is about the whole answer (`not_json`, `not_an_object`, `items_missing`,
  `field_unknown` or `field_type` of the answer itself, `too_many_items`) *[Amendment 2, reading]*, and `answer_truncated`, an answer the model ended at the length cap (`$`) *[SPEC-069 amendment 31]*. Its digest therefore differs from the
  first request's. A single run's retry stays SPEC-069's (the same request).

**10. Quotes** as SPEC-069 step 10; every found item also gets `anchor`, the reader's `anchor` of its unit's fragment.

**11. The policy** as SPEC-069 step 11 (amendments 2, 3, 21, 22, 23), on the final types, for the object items that are
not root-level instances, with **the owner's guard** *[Amendment 2]*: a model pick of the owner's label `K-0000` is
taken only when **(a)** the item's **name** is one of the owner's forms (its name, aliases and recorded pronoun) by
SPEC-069's normalised or Latin key, or meets one of them by amendment 21's stem rule, or is a first-person word of the
closed list `я меня мне мной мой моя моё мои мен маған мені менің i me my myself`; or **(b)** one of its **aliases** is
one of the owner's forms by the same keys and is not a word of that list, and the item's name has no rule hit on
another known object (counted over compatible types in a staged run, as the rule layer below counts them) *[Amendment 3, reading]*. In (a) and (b) the owner's forms are his strong forms: a form of his stored only by a second look (a hint row) admits no pick, so such an item is unsure with a pair to him, while (b)'s rule hits count every form of the other object and the alias rule below every form of his, hint rows included *[SPEC-069 amendment 28, revision 4]*. An alias
that is a first-person word never admits the pick (an item `Сауле Ким` with the alias
`я` is not the owner) *[Amendment 3]*; otherwise the item is
**unsure**: it is decided as if its `match` were `new` (so a single rule hit on another known object enriches that
object), and when no rule hit enriches it, it is a new object of its type with a `possibly_same_as` to the owner (layer
`owner_guard`, counted `owner_guard` in `MATCHES_DECIDED`) *[Amendment 2, reading]*. **The owner's forms are never another object's
aliases:** from every object item not matched to the owner *[Amendment 3]* (an item is matched to the owner when its
decided object is the owner, by a pick or by the rule layer) *[Amendment 3, reading]*, each alias that is a word of that first-person list or one
of the owner's forms (by normalised or Latin key) is removed from the item's `aliases` in the stored draft and kept
beside it as `aliases_dropped`, counted `owner_aliases_dropped` in `MATCHES_DECIDED` and `NOTE_RUN_FINISHED`; so
neither the Lake nor the exported draft gives another person the owner's forms *[Amendment 2, reading]*. The guard and the alias
rule hold in every note run: single, staged and backfill. **Rule hits across a pass root's subtree** *[Amendment 3]*: in a
staged run, step 11's rule layer ("exactly one rule hit of the same type"; "two or more rule hits") counts the known
objects of every type compatible with the item's final type, so a Work item named exactly like a known Task is
enriched into that Task by the rule (the Task keeps its type), as round 1's subtype rule did, and two such hits make it
unsure with a pair to each. The reverse holds too: a Task item named exactly like a known Work object is enriched into
it, and that object keeps the type `work` *[Amendment 3, reading]*. A Project item and a known Task of one name are siblings, not
compatible, and stay apart. Since a short form of the owner that is not recorded (`Ержан` for `Ержан Тестов`) is not one
of his forms, the owner records his short forms with `kos-graph owner --alias`; otherwise such an item is unsure with a
pair to him *[Amendment 3, reading]*.
Fill and backfill already count compatible types. **Cross-script aliases** follow SPEC-069 amendment 25 in every staged
pass, fill and backfill: an alias the model declares (an instance's in a fill included) or an enriching item's name, in
another script than the object's name, is added only when its variant words meet a form of the object; else it is kept
as `alias_refused` (`script_mismatch`), and a model pick that fails it is unsure *[amendment 25]*. A root-level instance gets `decision: proposed`, is not matched, makes no object and no claim.

**The system lines** (SPEC-069 amendment 13's body otherwise): roots "You extract objects from one note. Reply with JSON
only."; subtypes "You refine object types in one note. Reply with JSON only."; links "You extract links, values and
dates from one note. Reply with JSON only."; backfill "You extract objects and links of new types from one note. Reply
with JSON only."

**The prompts**, verbatim. Placeholders are written here as `<NAME>`; in `prompt.py` each is the same name between two
braces on each side, as the slot's are. Each prompt has its own digest; a staged run records `prompt_digest` as the
SHA-256 of the roots, subtypes and links digests joined by line feeds, and the draft records each.

The roots prompt:

```text
You read one note and find the objects it names. Reply with one JSON object and nothing else.

# Object types (registry <REGISTRY_VERSION>, first level)

Use only these types. A narrower type is chosen in a later step; you may already name it when you are sure.

<REGISTRY>

# Types proposed earlier

<PENDING>

# Do not propose

<DO_NOT_PROPOSE>

If the note names a thing that matters and fits none of the types above, do not force it into a type and do not leave it out. If a type proposed earlier fits it, give that proposed name exactly as its `type`. Otherwise propose a new first-level type with a `type_proposal` item, where `name` is a short singular noun and `definition` is one sentence, and give each such thing as an `object` item whose `type` is the `id` of that `type_proposal` item. Never propose a type listed under "Do not propose".

# Known objects

Objects already known, each under a label. The owner of the notes is always K-0000 ("я" in a note means K-0000).

<CANDIDATES>

For each object that you find, give `"match": "K-0000"` style (the ID of a known object) when it is the same individual as that known object, even if it is spelled differently or declined, or `"match": "new"` when it is not any known object. When unsure, give "new".

# Hints from the note's header

A script read these without a model; they may be incomplete or wrong. Check them against the text.

<SEEDS>

# What to return

{"items": [ ... ]} where each item has a unique `id` within this answer and one `kind`:

- `object`: {"id","kind":"object","type","name","aliases":[...],"match","quote"}. `name` and `aliases` as below.
- `type_proposal`: {"id","kind":"type_proposal","level":"root","name","definition","quote"}.

Names. `name` is the name the note gives the object, in the note's own words, the fullest one when it gives several. When the passage names the object only by a common word that would fit any object of its kind, build the name from the words of the note that tell which one, its title and headings included: a note titled "Acme — memo" that speaks of "the deal" gives the name "Acme deal". A word may be put in its dictionary form; add no word the note does not hold. `aliases` are other names of this same object that the note writes: never the name of another object, and never a common word alone.

The note's subject. When the note's title (the `Title` hint above, usually also the note's first heading) names a thing the note is about, that thing is an object of this note: give it once, named as the title names it without the words that only say what kind of note this is, and quote the heading or another passage of the note text that names it. When that thing is the meeting this note records (M-REC below), its item is that meeting's, with `"match": "M-REC"`, not a second object. A note titled "Acme website — journal" gives the object "Acme website". A title that names only the kind of note or a date gives no object.

Links, dates and values are asked for in a later step; do not give them now.

If the note records a meeting (the section "The meeting this note records" below), that meeting is the label M-REC: never create it; give `"match": "M-REC"` on the object item that is that meeting.

Every item has a `quote`: one short passage copied letter for letter from the note text below that supports the item (no more than 25 words, no changes, no "…"). Extract only what the text states. Do not use the front matter. Do not invent people or events.

# The meeting this note records

<RECORDED_MEETING>

# The note text

<NOTE>
```

The subtypes prompt:

```text
You refine the types of objects found in one note. Reply with one JSON object and nothing else.

# Types under <ROOT> (registry <REGISTRY_VERSION>)

<SUBTREE>

# Objects to refine

Each object below was found in the note as <ROOT>. Its label is the first thing on its line.

<OBJECTS>

# Types proposed earlier under <ROOT>

<PENDING>

# Do not propose

<DO_NOT_PROPOSE>

# What to return

{"items": [ ... ]} where each item has a unique `id` within this answer, different from every label above, and one `kind`:

- `subtype`: {"id","kind":"subtype","object","type"}. `object` is the label of one object above. `type` is the name of one type above, "<ROOT>" itself when no narrower type fits, a type proposed earlier under <ROOT> written exactly, or the `id` of a `type_proposal` item of this answer.
- `type_proposal`: {"id","kind":"type_proposal","level":"subtype","parent":"<ROOT>","name","definition","quote"}, for a narrower type under <ROOT> that neither the types above nor the types proposed earlier name. `name` is a short singular noun and `definition` is one sentence. Never propose a type listed under "Do not propose".

Give exactly one `subtype` item for each object above.

Every `type_proposal` has a `quote`: one short passage copied letter for letter from the note text below that supports it (no more than 25 words, no changes, no "…"). Do not use the front matter.

# The note text

<NOTE>
```

The links prompt:

```text
You read one note and give the links between the objects found in it, the values of their properties, and the dates. Reply with one JSON object and nothing else.

# Objects of this note

Each line starts with a label. The owner of the notes is K-0000 ("я" in a note means K-0000). M-REC is the meeting this note records. C-NOTE is this note itself, as a source. An object marked "same as" a known label is that known object; either label may be used.

<OBJECTS>

# Link types and value classes (registry <REGISTRY_VERSION>)

A link goes from an object of a type left of the arrow to an object of a type right of it.

<LINK_TYPES>

# Link types proposed earlier

<PENDING>

# Do not propose

<DO_NOT_PROPOSE>

# What to return

{"items": [ ... ]} where each item has a unique `id` within this answer, different from every label above, and one `kind`:

- `link`: {"id","kind":"link","type","from","to","quote"}. `from` and `to` are labels from the list above. `type` is the name of a link type above, a link type proposed earlier written exactly, or the `id` of a `type_proposal` item of this answer.
- `value`: {"id","kind":"value","about","class","value","quote"}. `about` is a label from the list above. `class` is one of the value classes above. `value` is, for a class with members (State), the name of one of its members exactly as listed; for Due date the date exactly as the text writes it; for Role the words as written.
- `date`: {"id","kind":"date","about","as_written","date_kind","quote"}. `about` is the `id` of a `link` or `value` item of this answer, or a label from the list above. `as_written` is the date or time exactly as the text writes it, for example "26 ноября" or "до 14-го"; never convert it to another form. `date_kind` is one of "starts", "ends", "holds at".
- `type_proposal`: {"id","kind":"type_proposal","level":"link","name","definition","quote"}, for a way two objects are linked that neither the link types above nor the link types proposed earlier name. `name` is a short phrase and `definition` is one sentence. Never propose a link type listed under "Do not propose".

Every item has a `quote`: one short passage copied letter for letter from the note text below that supports the item (no more than 25 words, no changes, no "…"). Extract only what the text states. Do not use the front matter.

# The note text

<NOTE>
```

The backfill prompt:

```text
You read one note again to find things of new types only. Reply with one JSON object and nothing else.

# New types (registry <REGISTRY_VERSION>)

Give only objects of these object types and only links of these link types; nothing else. A link goes from an object of a type left of the arrow to an object of a type right of it.

<NEW_TYPES>

# Known objects

Objects already known, each under a label. The owner of the notes is K-0000 ("я" in a note means K-0000). M-REC is the meeting this note records. C-NOTE is this note itself, as a source.

<KNOWN>

For each object of a new type that you find, give `"match"` the label of a known object of the same type when it is the same individual, even if it is spelled differently or declined, or `"match": "new"` when it is not any known object. When unsure, give "new".

# What to return

{"items": [ ... ]} where each item has a unique `id` within this answer, different from every label above, and one `kind`:

- `object`: {"id","kind":"object","type","name","aliases":[...],"match","quote"}. `type` is one of the new object types above; `name` as written in the note.
- `link`: {"id","kind":"link","type","from","to","quote"}. `type` is one of the link types above; `from` and `to` are the `id` of an object item of this answer or a label from the list above.
- `date`: {"id","kind":"date","about","as_written","date_kind","quote"}. `about` is the `id` of a `link` item of this answer. `as_written` is the date or time exactly as the text writes it; never convert it to another form. `date_kind` is one of "starts", "ends", "holds at".

Every item has a `quote`: one short passage copied letter for letter from the note text below that supports the item (no more than 25 words, no changes, no "…"). Extract only what the text states. Do not use the front matter.

# The note text

<NOTE>
```

SPEC-069 amendment 29 changes the roots prompt above: its `object` line ("`name` and `aliases` as below.") and the two paragraphs
"Names." and "The note's subject." before the line on links, dates and values; so the roots digest and the staged run's
`prompt_digest` change, set by the build, while the subtypes, links and backfill prompts and their digests do not
*[SPEC-069 amendment 29]*.

The prompts hold no name of the invented persona, no machine name and no path; the Implementer records each digest in
the task's work log.

**Checking runs.** With `KOS_GRAPH_CHECKING=1`, `process --answer-file STAGE:FILE` (repeatable; `STAGE` is `roots`,
`subtypes:<root key>` or `links`; the first file of a stage is attempt 1, the second attempt 2) puts the files in the
place of that pass's answers, only with exactly one `--content-id` (else exit 2, misuse); a pass whose answer is needed
and not given has an empty answer (`not_json`). A file without a prefix is SPEC-069's single run. `types apply
--answer-dir DIR` does the same for backfill runs, with files named `<content hex>.backfill.<attempt>.json`. Since SPEC-069 amendment 28 revision 2 an injected run needs `KOS_MODELS_CONFIG` naming a models file with the `extract_graph` job and asks the egress question as a real run does; without it the run is refused (`model_not_configured`) *[SPEC-069 amendment 28, revision 2, second reading]*.

**The draft** of a staged run is `draft_version: 3`: SPEC-069's stored draft with `mode`, `registry_release`,
`prompt_digests`, `given.c_note: true`, `proposals` (one row per proposal item: stored ID, entry, outcome, resolved
type) and `failures` naming the pass; items gain `key` (the stored ID) and `stage`; object items gain `root`, `type_by`
and, for an instance, `entry` (and `type: null` for a root-level instance); `subtype` items are kept as given; links gain
`range` (`ok`, `out_of_range`, `proposed`, `endpoint_unknown`, `outside_backfill`); proposals gain `entry` and
`outcome`. `export` writes `draft_version: 1` from it as SPEC-069 says, leaving out `subtype` and `type_proposal` items,
root-level instances, links whose `range` is not `ok`, and the dates about what it left out.

**The shortcut** (SPEC-069 step 4) compares the note content ID, the extractor version and the prompt digest of the
latest `done` full run; the registry version is no longer part of it. A new release therefore leaves a read note
`unchanged`; its new types reach it by the fill or the backfill. Fill and backfill runs are never a full run.

### Proposals reach the inbox

At step 12 (the draft and the index in one transaction) every proposal and instance of a staged run is placed, in item
order. Proposals resolved to an existing type are only recorded (`existing_type`). For each other proposal:

1. Its **keys** are SPEC-069's normalised key of its name, its Latin key with the rule kept from before (a final `s`
   is dropped from a Latin word of more than 3 letters), and the **proposal stem key** of Amendment 1, which replaces
   amendment 21's stem key for proposals only. *[Amendment 1]*
2. When a key equals a form of a `rejected` entry of the same kind: `suppressed`; its instances stay in the draft,
   marked, and are not entered.
3. Else when it equals a form of an entry of the same kind and level (and, for a subtype, the same parent) that is open:
   `joined`. A form of an entry `merged` into another entry joins that entry (following `merged_into`); a form of an
   entry merged into a registry type is resolved to that type as above.
4. Else a new entry, origin `model`, status `pending`, with the proposal's name and definition: `new`.

The proposal's form is added to `inbox_forms` when new to its entry, for the outcomes `new` and `joined` and also for
`suppressed` (the rejected entry gains the form, so its "Do not propose" line names the variants the model used). *[Amendment 1]* Each instance whose quote was found is entered in
`inbox_instances` with its level and `written` (true for a subtype-level instance, which is written as its root). An
instance typed by an open entry's name joins that entry without a proposal item. An entry's **notes** and **instances**
count only the latest `done` full run of each content (earlier runs' rows are kept). A run that ends `not_done` places
nothing.

**The run summary names them.** `process`'s output line gains `proposals`, one record per entry touched by the command:
`entry`, `name`, `kind`, `level`, `parent`, `status`, `new` (true when this command made it), `instances` and `notes`
of this command, `notes_total`; and the counts `proposals_suppressed` and `proposals_existing_type`.
`NOTE_RUN_FINISHED` gains `proposals`, `instances`, `suppressed`.

### The inbox

Commands, each taking `--data DIR` and printing one JSON line (or words without `--json` for `list` and `show`):

| Command | Writes | What it does |
|---|---|---|
| `inbox list [--status S]… [--json]` | nothing | entries of the given statuses (default `pending` and `accepted`), each with ID, kind, level, parent, name, forms, definition, origin, status, notes, instances, first and last run, release |
| `inbox show --entry P [--examples N] [--json]` | nothing | the entry, its definitions as proposed (up to 5 distinct), its notes (content IDs), up to `N` (default 5, at most 10) examples with name, quote, content ID, note content ID, unit, byte range and anchor (one per note first, then by note order), for a link entry each example's endpoints with their types, and up to 3 **similar types** (below) |
| `inbox accept --entry P [--by WHO] [--basis TEXT] [--name] [--key] [--parent root\|KEY] [--definition] [--alias A]… [--domain KEY]… [--range KEY]…` | the store | → `accepted`; joins the open release |
| `inbox merge --entry P --into KEY\|P-nnnn [--inverse] [--by] [--basis]` | the store | → `merged`: into a registry type of the same kind (its name and forms become that type's aliases in the open release, and its root-level instances are filled as that type), or into another open entry of the same kind (its forms and instances join that entry for good). With `--inverse` *[Amendment 4]*, for a link entry whose instances run opposite to the target class ("Introduced", person → concept, into `developed_by`, concept → person): the entry is recorded `inverse`, its forms are **not** added as aliases (they name the reverse relation), and its link instances are filled with `from` and `to` swapped, through the usual range check |
| `inbox defer --entry P [--by] [--basis]` | the store | → `deferred`: left out of the default list; still gathers instances and is still shown to the model as proposed earlier |
| `inbox reject --entry P [--by] [--basis]` | the store | → `rejected`: shown to the model as "Do not propose", and suppressed by code. *[Amendment 6, after round 2 of the reading]* For an entry of `origin: code` (a widening a retype proposed), the command also needs `--mcp URL --test-lake`, and it writes the Lake (Amendment 6, item 8) |
| `inbox reopen --entry P [--by] [--basis]` | the store | back to `pending` (table below) |
| `inbox add --kind object_type\|link_type --name N --definition D [--level root\|subtype] [--parent KEY] [--domain]… [--range]… [--widens KEY] [--key K] [--alias A]… [--by] [--basis]`, or `inbox add --from FILE [--by] [--basis]` | the store | a type of the owner's own: a `pending` entry of origin `owner` (or `pack` from a file), which then follows the same path; when an open entry of the same kind has the given name or an alias as a form, the options are recorded on it as its suggested fields (origin `owner`, answer `joined`), as a pack's are *[Amendment 2]* |

`--by` and `--basis` are optional to the parser and required by the command: without them it refuses with exit 6
(`by_missing`, `basis_missing`).

**Status changes** (any other action on a status is refused `entry_not_open`; nothing changes an `applied` entry):

| From | accept | merge | defer | reject | reopen |
|---|---|---|---|---|---|
| `pending` | `accepted` | `merged` | `deferred` | `rejected` | — |
| `deferred` | `accepted` | `merged` | — | `rejected` | `pending` |
| `accepted` | — | — | — | — | `pending` |
| `merged` into a type, not applied | — | — | — | — | `pending` |
| `merged` into an entry | — | — | — | — | — |
| `rejected` | — | — | — | — | `pending` |

A `reopen` of an entry that an accepted link entry names in its domain or range is refused `entry_in_use` (naming that
entry). A merge with `--inverse` follows the `merge` column of the table; an entry merged with `--inverse` into a type
and not yet applied may be reopened, as any merge into a type *[Amendment 4]*.

- **An inverse merge** is taken only for a link entry into a link class of the registry, by its key (else
  `inverse_not_link`; an open entry is no target, so a class born in a release is a target only after its apply, and
  flags never chain) *[Amendment 4, reading]*, and only when the swap fits: the types of the entry's instances' `to` endpoints all fall
  in the target's subject types and those of their `from` endpoints in its object types, by compatibility, with the
  target's domain and range as the composed registry with the open release gives them (else `inverse_does_not_fit`,
  naming the first instance that does not fit). For the fit, an endpoint that is a root-level instance counts as its
  entry's key when that entry is accepted or applied, and as the type it was merged into when it was merged into a
  type; an endpoint whose entry is neither does not fit. So Concept and Publication are accepted or applied before an
  inverse merge whose endpoints are theirs *[Amendment 4, reading]*. Later proposals of a form of an entry merged with
  `--inverse` resolve at the pass to the target class with the link's endpoints swapped (`inverse: true` on the item),
  so the range check sees the link in the class's direction *[Amendment 4]*.

- **Fields of an accept**, each taken from the option, else from the entry's suggested fields (a pack's), else from the
  entry: `name`; `key` (default: the Latin key of the name, its spaces and hyphens as `_`; it must match SPEC-070's key
  form and be new to the registry and the open release); `parent` (`root` for level `root`, the proposal's root for
  level `subtype`; a given `KEY` must be a root); `definition` (required, at most 400 characters); `aliases` (default:
  the entry's forms other than the name, less any form that is a name or alias of another type of the same kind); for
  a link type, `domain` and `range` (default: the types of the endpoints of the entry's instances in the latest drafts,
  an endpoint that is a root-level instance counting as its entry's key when that entry is accepted or applied).
- **A widen entry** (one with `widens`): its key is the widened class's key, and the key and name checks are skipped.
  What is checked is that the class exists (`widens_unknown`) and that each added domain and range type is in the
  registry or an accepted entry (`domain_unknown`, `range_unknown`); a widen that adds nothing the class does not
  already hold is refused `widen_adds_nothing`. Its accept puts a `widen` entry in the open release.
- **A pack file** (`--from`) is TOML: `format = "kos-graph.inbox-pack/1"` and `[[entry]]` tables with `kind`, `level`,
  `name`, `key`, `definition`, optional `parent`, `aliases`, `domain`, `range`, `widens`. For each pack entry: when an
  open entry of the same kind has its name or one of its aliases as a form, the pack's fields are recorded on that entry
  as its suggested fields and its origin becomes `pack` (answer `joined`); else a new `pending` entry of origin `pack`
  (answer `new`). An entry joined by a pack entry keeps its instances as the model gave them, direction included: an
  instance running opposite to the pack's domain and range stays `out_of_range` at the fill, gives no coverage, and its
  link is recovered by the backfill *[Amendment 4, reading]*. The answer lists each pack entry with its outcome and entry ID.
- **Similar types** of an entry, by code: the registry types of the same kind, less system types and types made by
  code *[Amendment 2]*, ranked first by how many of the entry's
  instances have a rule hit (SPEC-069 step 7) on a known object of that type, then by the trigram similarity of the
  entry's name and forms to the type's name and aliases; at most 3, each with its two numbers.
- **Every decision** records `by` and `basis` (each 1 to 200 characters, stored, never logged) and the fields it used in
  `inbox_decisions`. No path makes an entry `accepted` or `merged` but these commands and their tools: no count of
  notes, default or model answer does (`DEC-339`, replacing `DEC-326` 3.3). The count of notes is a hint on the card
  (`inbox show`). The module does not know whose instance it serves (the inbox reads no models file); in a deployed
  instance an agent acts only on his recorded word, and `basis` names where it is.
- **Refusals** (exit 6, `INBOX_REFUSED` with `entry` and `reason`, nothing written): `entry_unknown`, `entry_not_open`,
  `entry_in_use`, `by_missing`, `basis_missing`, `name_missing`, `definition_missing`, `definition_too_long`, `bad_key`,
  `key_taken`, `name_taken` (the name is a name or alias of another type of the same kind), `parent_unknown`,
  `parent_not_root`, `domain_unknown`, `range_unknown`, `widens_unknown`, `widen_adds_nothing`,
  `merge_target_unknown`, `merge_kind_mismatch`, `merge_into_itself`, `inverse_not_link`, `inverse_does_not_fit` *[Amendment 4]*, `bad_pack` (with the pack entry's place). A command
  that writes while another holds the store exits 3 (`STORE_REFUSED reason=in_use`).
- No inbox command opens the Lake or calls a model; `list`, `show` and `registry show` take no lock.

### The MCP server of the module

`kos-graph mcp --data DIR [--log-level N]` serves the inbox to an agent over MCP's standard input and output transport
([DEC-076](../decisions/DEC-076-the-inbox-tools-are-served-by-the-modules-own-stdio-mcp-server-under-one-contract-the-app-relays-later.md)):
JSON-RPC 2.0, one message per line; `initialize` (protocol versions `2025-06-18` and `2025-03-26`; the server answers
with the client's when it is one of them, else `2025-06-18`; `serverInfo {name: "kos-graph", version}`, capabilities
`{tools: {}}`), `notifications/initialized`, `ping`, `tools/list` and `tools/call`. Standard output carries only
protocol messages; the log goes to standard error. A malformed line is answered with JSON-RPC error `-32700`, an
unknown method with `-32601`, a `tools/call` of an unknown tool with `-32602`; end of input ends the server with exit 0.

Each tool's result is `{content: [{type: "text", text: <the JSON>}], structuredContent: <the command's output object>}`.
Arguments that do not match the input schema (a wrong JSON type, an unknown property) give `isError: true` with
`structuredContent {reason: "invalid_arguments", field}`; a refusal gives `isError: true` with `structuredContent
{reason, entry}`. Each call is one command run (`RUN_STARTED command=mcp:<tool>`) through the same function as the
command; a writing tool takes the store's lock for that call only (`in_use` when another holds it). The server reads no
environment variable but `KOS_GRAPH_FAULT`, opens no network connection, never opens the Lake and never calls a model.
`types apply` and `process` are not tools here (they write the Lake and call the model; in week 51 they become jobs of
the graph child, DEC-076).

The tools and their input schemas (JSON Schema objects, `additionalProperties: false`; `string[]` an array of strings;
none of `by` and `basis` is required by the schema, both are by the function):

| Tool | Properties (required marked *) | Output (`structuredContent`) |
|---|---|---|
| `inbox_list` | `status`: array of `pending`, `deferred`, `accepted`, `merged`, `rejected`, `applied` | `{run_id, store_version, entries: [{entry, kind, level, parent, name, forms, definition, origin, status, notes, instances, first_run, last_run, release}]}` |
| `inbox_show` | `entry`*: string; `examples`: integer 1–10 | `{run_id, store_version, entry: {…as in list}, definitions, notes, examples: [{name, quote, content_id, note_content_id, unit, byte_range, anchor, endpoints?}], similar: [{key, rule_hits, similarity}]}` |
| `inbox_accept` | `entry`*, `by`, `basis`, `name`, `key`, `parent`, `definition`: string; `aliases`, `domain`, `range`: `string[]` | `{run_id, entry, status, fields, open_release: [entry IDs]}` |
| `inbox_merge` | `entry`*, `into`*, `by`, `basis`: string; `inverse`: boolean *[Amendment 4]* | `{run_id, entry, status, merged_into, inverse, open_release}` |
| `inbox_defer`, `inbox_reject`, `inbox_reopen` | `entry`*, `by`, `basis`: string | `{run_id, entry, status}`. *[Amendment 6, after round 2 of the reading]* `inbox_reject` on an entry of `origin: code` is refused `lake_needed` (`isError`, nothing written), and its message names the command `kos-graph inbox reject --entry P --mcp URL --test-lake --by WHO --basis TEXT` |
| `inbox_add` | `by`, `basis`, `pack` (the pack's TOML text), `kind` (`object_type`, `link_type`), `level` (`root`, `subtype`), `name`, `definition`, `parent`, `widens`, `key`: string; `aliases`, `domain`, `range`: `string[]` — either `pack` or `kind`, `name` and `definition` | `{run_id, added: [{place, outcome, entry}]}` |
| `types_preview` | `price_in`, `price_out`: number (US dollars per million tokens; both or neither) | the preview's object (below), composed with the recorded file set |
| `registry_show` | `format`: `json` | the composed registry as `registry show --json` gives it, with the recorded file set |

The contract is defined once in the module (`kos_graph/inbox/tools.py`) and listed in `apps/graph/AGENTS.md`.

### The preview and the apply

`kos-graph types preview --data DIR [--json] [--price-in USD --price-out USD] [--registry FILE… | --registry-none]` *[Amendment 3, reading]*
reads the store only and answers (the MCP tool `types_preview` always previews the recorded set):

- `release`: the number and version the open release will have, and its entries: object types, link classes,
  `widen`s, `type_alias`es, and the widenings code adds; `null` when nothing is open.
- `from_draft`: for each content whose latest full draft holds root-level instances of an entry of the release, or
  links that the release brings into range, in the apply's order (below), the instances, links and dates the fill
  would use; and, marked `coverage_only`, each content whose draft holds only subtype-level instances of an entry of
  the release (its fill makes no object and no claim and only records coverage). The totals `objects_new`, `objects_unsure`, `objects_matched` are what the fills will give: the fill policy
  is run, content after content in the apply's order, against an in-memory copy of the index to which each simulated
  fill's new objects are added; `links` (of them `links_inverse`, the swapped links that pass the range check
  *[Amendment 4]* *[Amendment 4, reading]*), `dates`; **0 model calls**. The release lists each `--inverse` merge with its target *[Amendment 4]*.
- `backfill`: for each content with a missing type, its missing types; the totals `notes`, `calls` (one per note),
  `minutes` (calls times the mean seconds of this store's last 20 backfill requests, else of its last 20 real requests
  of any pass, else 30 s; the method named), `tokens_in` (per note: its eligible characters divided by 3, plus 1,500)
  and `tokens_out` (the mean output tokens of this store's last 20 backfill answers; when there is none, the mean of
  its last 20 real requests of any pass, else 1,500, and the preview then names `tokens_out` an upper bound, since a
  full pass answers at more length than a backfill) *[Amendment 4]*, and `cost` only when both prices are given: the module
  holds no price list. *[SPEC-069 amendment 28, revision 2, reading]* The estimate also gives `second_look` (`calls_max`, `tokens_in`, `tokens_out`, `cost`):
  at most one second-look request a note, as SPEC-069 amendment 28, revision 2, "Requests and estimates" says; `calls`
  and `--max-calls` keep counting the backfill requests.
- After an apply that did not finish: `release: null` and what of the earlier releases' fills and backfills remains.
- `digest`: the SHA-256 hex of the canonical JSON of F, the recorded file set (file IDs and SHA-256), the release
  entries (each merge with its `inverse` flag, so a reopen followed by a plain merge changes the digest *[Amendment 4, reading]*), the fill plan (content ID → stored item IDs; an empty list for a coverage-only fill) and the backfill plan
  (content ID → note content ID → type keys).
- `registry_files`: the recorded set (file IDs and digests).

`kos-graph types apply --data DIR --mcp URL --test-lake --preview DIGEST [--by WHO] [--basis TEXT] [--no-backfill]
[--max-calls N] [--today YYYY-MM-DD] [--registry FILE… | --registry-none]`:

1. The store's lock; the owner (`owner_missing`, exit 2, as SPEC-069 amendment 6); `by` and `basis` (exit 6); the
   recorded file set (set first when `--registry` or `--registry-none` is given, then checked) and the registry composed
   with the open release as if applied, with every composition refusal (exit 6); the preview computed
   again: a different digest is refused `preview_stale`, calls above `--max-calls` `backfill_over_limit` (exit 6). All
   of this before any write and before the Lake is opened.
2. SPEC-070's guard (exit 4 on refusal, before any write). When a release is open: in one transaction the release row,
   its entries (from the decisions and code's widenings), each decided entry's status `applied` with its release; then
   the composed registry is ensured on the Lake (`RELEASE_APPLIED`). The registry's version rises once. An ensure that
   fails after this transaction is completed by the next writing command, which ensures the registry first (SPEC-070).
3. The fill runs, one per content of `from_draft`, in SPEC-069's `--all` order as its amendment 25 sets it: by day (the
   resolved document date from the draft, else the UTC date of its weak date, neither last), a document date first
   within a day, then content ID *[amendment 25]*.
4. Unless `--no-backfill`: SPEC-069 step 1's configuration (a refusal ends every backfill run `not_done` with its
   reason; the release and the fills stand), then the backfill runs in the same order.
5. The output line: `release`, `version`, `fills` (`runs`, `new`, `unsure`, `enriched`, `links`, `claims`; `new`,
   `unsure`, `enriched` equal the preview's `objects_new`, `objects_unsure`, `objects_matched`), `backfills` (with
   `cost_usd` and `cost_unknown` *[amendments 25–26, reading]*; `done`,
   `skipped`, `not_done`, `requests`, `tokens_in`, `tokens_out`, `seconds`), `claims_refused`, `lake_calls`, `lake_ms`.
   Exit 0; 1 with refused claims; 7 when a fill or backfill run ended `not_done`; 4, 5, 6 as above.

An apply stopped between runs leaves the release applied and every finished run recorded; `types preview` then lists
what remains and `types apply` with its digest finishes it. A second apply with nothing left exits 0 with zero counts,
no model call and no Lake write.

### Filling from the draft

A **fill run** (trigger and mode `fill`, model `none`, 0 calls, `from_run` the full run) for one content, from its
latest full draft:

- **Objects**: the root-level instances of the release's entries whose quote was found, typed by the entry's key (or
  the type it was merged into). Subtype-level instances are never filled: they were written as their root, and a known
  object keeps its type (open question 10). The policy is SPEC-069 step 11's with no model layer, with candidates
  among the index's objects of a compatible type: exactly one rule hit → enriched by the rule; two or more → unsure (a
  new object with a `possibly_same_as` to each); none, and a stem match (amendment 21, "after the call", with an empty
  candidate block) → unsure with that pair; none, and near candidates of trigram similarity at least 0.6 (SPEC-069 step
  7, the shared-word rule not used here) → unsure with a pair to each, at most 3 (no model saw them, so `DEC-322`'s
  "when unsure, possibly same as" applies); else new. Two instances of one draft naming one new object are one object
  (amendment 3). An enriched object that existed before this apply gains no alias: the forms stay in the fill's draft,
  counted `aliases_not_added`. So objects already in the Lake are not touched.
- **Links**: the full draft's links whose `range` was `proposed` (now of an applied link class: an instance of an entry
  merged into another entry is that entry's, and the class of an entry with `widens` is the widened class *[Amendment 2]*) or
  `out_of_range` (now in range of the composed registry), whose endpoints all resolve (instances to their new objects, items to the object
  IDs the full draft recorded, labels by the draft's labels, `M-REC` to the recorded meeting, `C-NOTE` to the content),
  with the dates about them as SPEC-069 step 13 hands them.
- **Claims**: SPEC-069 step 13's rows for these items: each new or enriched object's `mentioned_in` (to the recorded
  meeting, else the content), the links, the dates, the unsure pairs.
- **The batch**: the full run's `file`, content ID, epoch, note content ID and reference dates, and `complete: false`:
  it only adds and withdraws nothing (SPEC-070 "Withdrawal"). Handed with `enter_batches(…, run)`, the fill run as the
  Run. SPEC-069 step 12 holds: the draft and the new objects' index rows are stored in one transaction before the
  hand-off, so a stopped fill reuses its refs when done again.
- **Its draft** (mode `fill`, each item with `from_item`) is kept; at `done`, coverage rows (how `draft`) for every
  object type of the release that the full draft held instances of (root- or subtype-level), and for every link class
  of which this fill **wrote** at least one link in range (after an inverse swap where the entry was merged with
  `--inverse`) **and** left none of the full draft's instances of that class `out_of_range`, for that content and note
  *[Amendment 4]* *[Amendment 4, reading]*. "Wrote" means the link's claim was handed and SPEC-070 answered it `recorded` or `unchanged`; a
  refused claim covers nothing *[Amendment 4, reading]*. So a note with one link of a class in each direction is not covered for it, and the
  backfill reads it; a link the fill already wrote is then answered `unchanged` *[Amendment 4, reading]*.
- **A coverage-only fill** (a content whose draft holds only subtype-level instances of the release's entries): a fill
  run with 0 calls, no object, no claim and no batch handed; its draft is kept and it records the coverage rows above.

### The targeted backfill

**Which notes.** For each content whose latest full run is `done`, its missing types (see "Words"). A content with at
least one missing type gets one backfill run. A note whose full draft held instances of an object type, or whose fill
wrote links of a link class in range and left none of that class `out_of_range`, is covered for it by the fill and is not
read again for it *[Amendment 4]* *[Amendment 4, reading]*. A `widen` is never a missing type: the new links of a widened class come
through the fill of `out_of_range` links and through the link classes a backfill shows (below). A widening that adds
only types already old or read for every note brings no backfill *[Amendment 1]*; its links come with the next full run of a
note.

**The request.** One request (two with a schema retry), with the backfill prompt and system line, and blocks (stage
`backfill`):

- `new_types`: `Object types:` then `- <Name> [under <Root>]: <definition>` for each missing object type; `Link types:`
  then `- <Name> (<domain names> -> <range names>): <definition>` for each link class shown, which is every missing
  link class and every link class (not made by code) whose subject or object types hold an object type unread for this
  note (Amendment 1's link rule). *[Amendment 1]*
- `known`: `<label> | <type> | <name>` (and ` | aliases: …`) for the objects the note's full run and its fills and
  backfills wrote or matched (from their drafts, each once, with its type; for a missing subtype, the note's objects of
  its root are among them), the owner `K-0000`, `M-REC` when the note records a meeting, `C-NOTE | content | this
  note`, and then **every** index object of a type compatible with a missing object type or with a type that a shown
  link class's subject or object types hold *[Amendment 4]*, in this order: the objects of the missing object types
  (those whose keys or stems occur in the note's eligible text first, SPEC-069 step 7's rules, then the rest newest
  first), then the objects of the other types (in the same order) *[Amendment 4, reading]*, up to 60 objects (the content line not counted) *[Amendment 4, round 6]*. Objects past the limit
  are left out and counted (`known_cut` in `STAGE_STARTED`, and its sum in `BACKFILL_SELECTED`, computed when the
  backfill is selected by building each note's block then) *[Amendment 4, reading]*; for them only amendment
  21's rule after the call stands (a new object whose stems meet one of them is unsure with a pair), so a duplicate of
  an object cut from the block and not met by stems remains possible. Persona matching (SPEC-069 step 7 in full runs)
  is unchanged *[Amendment 4]*.
- `eligible_text`.

**The answer.** Kinds `object`, `link` and `date` as the prompt says; another kind is `unknown_kind` (the answer is
refused and retried as any pass). Items outside the request are dropped one by one, kept in the draft with their
reason, and refuse nothing: an `object` whose type is not a missing object type (`type_not_new`), a `link` whose class
is neither shown nor resolvable (`link_type_not_shown`). A link to a dropped object, or to a label that resolves to no
written object, is `endpoint_unknown`.

**What it writes.** Quotes as step 10; objects by SPEC-069 step 11's policy against the shown labels, with candidates of
a compatible type (a missing subtype's object that is the same individual as a known object of its root is enriched:
the known object keeps its type and gains nothing; one that names a known object of a sibling subtype is `unsure`: a
new object with a `possibly_same_as` to it *[Amendment 1]*); no alias is added to an object that existed before this apply
(`aliases_not_added`); a link only when its class is missing for this note or one of its endpoints is of an object type
unread for this note (else `range: outside_backfill`), and only in range *[Amendment 1]*; the claims, batch (`complete: false`),
Run and draft as for a fill run (mode `backfill`, `from_run`). At `done`, coverage rows (how `backfill`) for every
missing type of the run, also for a type the answer found nothing of: the note was read for it; and every unread object
type whose link classes the run showed has its `draft` row set to `backfill`. *[Amendment 1]*

**The egress rule per note** *[amendment 27]*: before its request, a backfill run asks `extract_graph_allows` for its
note's source as SPEC-069 amendment 27 says; when the answer is no it ends `not_done` `egress_not_allowed` with no
request, and `types apply` goes on to the next backfill and exits 7. When the answer's scope is `listed`, its `known`
block shows only allowed forms, as that amendment says for every block *[amendment 27, reading]*. A fill makes no call and is not asked.

**What it does not do.** It is not `--again`: it reads no note that is covered, it never makes an object of a type that
was not missing, it never renames, retypes or adds an alias to an object that existed before the apply, and it
withdraws nothing. A note whose current final note differs from its full run's (another note content ID) is skipped
`note_changed`: the next `process` gives it a full run at the current registry. Assertions are never written twice: a
claim already entered has a known key (SPEC-070) and is answered `unchanged`.

### Types added by files

A type that a file added to the recorded set, or a later base file, adds has its `since` above the registry version of
notes read before it, so it is new and missing for them by the same rule, and `types preview` and `types apply` backfill them for
it with no open release (the fill has no draft instances for it). Its Lake type is ensured by any writing command.

### The guard for every release

`DEC-339`: each registry release is measured against the gold with the same harness. The scenario, kept in
`apps/graph/scenarios/types-through-the-inbox.md`: on a fresh stand, the release's pack (or its decisions) is added,
accepted and applied on the empty store; then `process --passes staged` over the persona's 17 frozen notes; the
persona harness, selecting each content's latest `done` **full** run (mode `staged` or `single`, or empty), scores it:
at least 40 of 45 found, 0 wrong merges, 0 duplicate persons. Each new set of types also gets a small gold of invented
data, as AC-12's articles are for Concept and Publication.

### The first types: Concept and Publication

The module ships a pack, `apps/graph/registry/proposals/concept-and-publication.toml`, of generic definitions only. It
passes the inbox like any type (`inbox add --from`, then `accept` on the owner's word in the deployed instance, then `types
preview` and `types apply`); the definitions are the proposed defaults of open question 3.

| Kind | Key | Name | Domain → range | Definition |
|---|---|---|---|---|
| root | `concept` | Concept | — | An idea, teaching or doctrine, principle or term that the text names and explains, such as a coined, foreign or technical word, a model or a school of thought. Only when the text names it as a term and explains it in the quoted sentence or uses it as a term in two or more places; not a common word, a call to the reader, a section's theme, a person, an organization, a product or a written work. Aliases: Понятие, Концепция, Идея, Concepts *[Amendment 5]* |
| root | `publication` | Publication | — | A written or recorded work that exists apart from this note and can be cited: a book, article, paper, report, chapter, thesis, published talk or post, usually with an author, a title, perhaps a publisher or a year; not the activity of writing it (that is Work) and not this note itself. Aliases: Публикация, Книга, Статья, Book, Article |
| link | `developed_by` | Developed by | Concept → Person, Organization | The person or organization that created, coined or developed the concept. |
| widen | `about` | About | adds Publication → Concept | A piece of work or a publication concerns a product or a concept. |
| widen | `part_of` | Part of | adds Concept → Concept | A piece of work belongs to a project; a concept is a part or a component of a larger concept. |
| link | `authored_by` | Authored by | Publication → Person, Organization | The person or organization that wrote or authored the publication. |
| link | `published_by` | Published by | Publication → Organization | The organization that published or issued the publication. |
| link | `cites` | Cites | Publication, Content → Publication | A publication, or this note's own source (`C-NOTE`), refers to or quotes another publication. |

With the two roots, code widens `mentioned_in`, `same_as` and `possibly_same_as` to them. After the apply the roots
pass sees six roots; no subtypes pass runs for Concept or Publication (they have no subtypes).

*[Amendment 5]* **Concept's bar, checked by code** *[Amendment 5, round 3]*. An object item of `concept`, or of a type
under it, whose quote was found is written only when:

- (a) **explained**: one sentence of its quote holds the term (its name or an alias) in a *defining position* and has at
  least three words more than the term. A defining position is the start of the sentence after at most one article
  (`the`, `a`, `an`); or directly before a dash, a colon, an opening parenthesis, or a comma and an article (an
  apposition); or set off in quotation marks or Markdown emphasis. A quote that lies only in a heading line explains
  nothing;
- or (b) **used**: at least two units of the note hold the term *as a term*: in a defining position, set off, capitalised
  in the middle of a sentence, or foreign by its form (a script other than its sentence's, Latin letters with diacritics,
  or a transliteration mark inside the word). Heading lines are not counted.

A word of the text matches a word of the form by the keys of `extraction/normalize.py` (normalised key, Latin key or
stem). There are no word lists. The units are the reader's fragments inside the eligible text; a fill, which reads no
note, takes the paragraphs of the stored eligible text. An item that meets neither stays in the draft with `decision:
candidate`, `dropped: concept_bar` and `bar: {basis: null, units}`, and makes no object, alias, pair or link; one that
meets it keeps `bar: {basis: "explained" | "used", units}`. The check runs on every route (single, staged and Harness,
after the quotes are found), in the fill and in the backfill, and does nothing while the registry has no `concept`. **Product** (SPEC-069 amendment 36) gains
"not an idea, teaching, principle or term that a text names or explains", and *[Amendment 6]* (SPEC-069 amendment 37) ", nor a
written work such as a book, article or essay".

*[Amendment 6]* **Narrowing.** Concept and Publication each carry `narrows = ["product"]` in the pack. An object of Product
that a claim of either type names is retyped in place, by the rule of Amendment 6.

### Exit codes, refusals, drops and faults

SPEC-070's shared tables and SPEC-069's rows hold; this specification adds:

- **Exit 6** also for an inbox refusal and for `types apply`'s `by_missing`, `basis_missing`, `preview_stale`,
  `backfill_over_limit` and composition refusals.
- **Exit 7** also when a fill or backfill run ends `not_done`.
- **Exit 8**, the model account has no credit *[Amendment 3]*: an answer of HTTP 429 whose error `type` is
  `insufficient_quota`, or whose error `code` is `insufficient_quota`, `billing_hard_limit_reached` or
  `credit_balance_exhausted` (the provider's answer seen on 2026-12-03 was `type: insufficient_quota`, `code:
  credit_balance_exhausted`) *[Amendment 3, live answer]*, or OpenRouter's HTTP 402 (SPEC-069 amendment 26, which
  names its one retried exception) *[amendment 26]*, is not a passing rate limit. It is not retried and not waited
  for (SPEC-069 step 8's retries do not apply); the note run ends `not_done` with reason `quota_exhausted`; the command
  starts no further note run (in `process --all` or `--content-id …`, and in `types apply`'s backfill, whose release
  and fills stand and whose remaining backfills `types preview` lists); it logs `MODEL_QUOTA_EXHAUSTED` once, ends
  with `RUN_FINISHED outcome=not_done reason=quota_exhausted`, prints in its output line `stopped:
  "quota_exhausted"` and `not_started` (the number of notes left), carries the sentence `The model provider reports
  that this account has no credit; no further note was read.` as the `message` field of `MODEL_QUOTA_EXHAUSTED` in
  SPEC-070's line form (no free line on standard error) *[Amendment 3, reading]*, and exits 8, which takes precedence over 7 and 1.
- **Results of fill and backfill runs**: `done`; `skipped` (`note_changed`, and SPEC-069's `no_note`, `not_final`,
  `not_enriched`); `not_done` (SPEC-069's reasons).
- **`REGISTRY_REFUSED`** adds `too_deep`, `widen_unknown`, `widen_adds_nothing`, `release_conflict`, `alias_taken`,
  `registry_file_missing`, `registry_file_changed`, `registry_files_differ` (with `file`, the file ID, where one is
  named). For a key born in a release, `REGISTRY_REFUSED` carries `release` and `entry` (the decided entry's ID) in
  place of SPEC-070's `key`; a key of a file keeps `key` *[Amendment 2]*. For a widening code made (`by_code`), `entry`
  is the entry of the new root that caused it, and the event also carries `by_code=1` *[Amendment 2, reading]*.
- **`INBOX_REFUSED`**: the reasons of "The inbox"; **`TYPES_REFUSED`**: `by_missing`, `basis_missing`,
  `preview_stale`, `backfill_over_limit`.
- **Schema reasons added**: `level_invalid`, `parent_invalid`; item drops `unknown_reference` and `subtype_repeated`
  in the subtypes, links and backfill passes, and `unknown_type` in every pass *[Amendment 2, reading]* (no `subtype_missing`: such an object keeps its pass root) *[Amendment 2]*; `id_invalid` also
  for an `id` starting `C-`; `id_repeated` also for an `id` equal to a listed label.
- **Items kept in the draft and not written** (not refusals): `range` `out_of_range`, `proposed`, `endpoint_unknown`,
  `outside_backfill`; a backfill's `type_not_new` and `link_type_not_shown`; `decision: proposed` for root-level
  instances; `decision: candidate`, dropped `concept_bar`, for a Concept below its bar *[Amendment 5]*; `decision: retyped`,
with `object_id` and `retyped_from`, for an item that retypes a known object (written, as an enriched item is) *[Amendment 6]*.
- **Faults** (`KOS_GRAPH_FAULT`): `malformed_stage:<stage>` (`roots`, `subtypes`, `links`, `backfill`: the first real
  answer of that pass in each note run counts as malformed, `FAULT_FIRED`); `exit:after_fill:<n>` (the process exits
  with status 70 right after the n-th fill run's draft is stored, before its hand-off); `quota_at:<n>` (the n-th model
  request of the command, real or injected, is not sent and is answered as HTTP 429 with error code
  `insufficient_quota`) *[Amendment 3]*. `malformed_first` stays and, in a staged run, fires on the roots pass.

### Log

SPEC-070's log contract and SPEC-069's events hold. New functions: `stage`, `inbox`, `types`, `fill`, `backfill`,
`mcp`. `NOTE_RUN_STARTED` gains `mode` and the `trigger` values `fill` and `backfill`. No event holds a type's or an
entry's name or key, a form, a definition, a `by` or a `basis`, a quote or any other text named in SPEC-069's rule:
entries are named by `entry` (`P-nnnn`), releases by `release`, passes by `stage` (`roots`, `subtypes`, `links`,
`backfill`) and a subtypes pass's root by `root` (its place among the roots, from 1).

| Event | Imp. | Fields besides `run_id` (and `run` where marked •) |
|---|---|---|
| `REGISTRY_COMPOSED` | 8 | `files_version`, `files` (file IDs), `releases`, `version`, `roots`, `subtypes`, `link_classes`, `shadowed`, `roots_over` |
| `REGISTRY_FILES_RECORDED` | 8 | `files` (file IDs), `sha256` (the first 16 hex digits of each, in the same order), `replaced` (count) |
| `STAGE_STARTED` • | 6 | `stage`, `root`, `blocks` (count), `attempt`, `known_cut` (backfill) *[Amendment 4]* |
| `STAGE_FINISHED` • | 7 | `stage`, `root`, `requests`, `items`, `dropped`, `by_name`, `tokens_in`, `tokens_out`, `ms` *[Amendment 2]* |
| `SUBTYPES_DECIDED` • | 8 | `root`, `by_meeting`, `by_match`, `by_hint`, `by_rule`, `by_model`, `kept`, `proposed` *[Amendment 2]* |
| `LINKS_CHECKED` • | 7 | `links`, `ok`, `out_of_range`, `proposed`, `endpoint_unknown`, `outside_backfill` |
| `PROPOSALS_FOUND` • | 8 | `proposals`, `instances`, `new`, `joined`, `suppressed`, `existing_type` |
| `INBOX_DECIDED` | 9 | `entry`, `action`, `status`, `open_release` (count) |
| `INBOX_REFUSED` | 9 | `entry`, `reason` |
| `RELEASE_PREVIEWED` | 8 | `release`, `object_types`, `link_classes`, `widens`, `aliases`, `objects_new`, `objects_unsure`, `objects_matched`, `backfill_notes`, `calls`, `minutes`, `digest` (16 hex), `narrows`, `retype_pool` *[Amendment 6]* |
| `TYPES_REFUSED` | 9 | `reason` |
| `RELEASE_APPLIED` | 9 | `release`, `version`, `entries`, `ms` |
| `FILL_DECIDED` • | 8 | `objects`, `new`, `enriched`, `unsure`, `aliases_not_added`, `links`, `dates`, `retyped` *[Amendment 6]* |
| `BACKFILL_SELECTED` | 8 | `notes`, `object_types` (count), `link_classes` (count), `skipped`, `known_cut` (sum) *[Amendment 4]* |
| `BACKFILL_DROPPED` • | 8 | `type_not_new`, `link_type_not_shown`, `endpoint_unknown`, `type_conflict` (SPEC-096 Amendment (c); listed here by Amendment 6) |
| `CONCEPT_BAR_CHECKED` • | 7 | `concepts` (items held to the bar), `explained`, `used`, `candidates`; function `match`; only when `concepts` is above 0 *[Amendment 5]* |
| `OBJECT_RETYPED` • | 8 | function `enter`; `lake_id`, `release`, `entry` (the new type's entry); never a type's key or name *[Amendment 6]* |
| `RETYPE_SKIPPED` • | 8 | function `enter`; `lake_id`, `reason` (`type_changed`) *[Amendment 6]* |
| `RETYPE_LINK_OUT_OF_RANGE` • | 7 | function `enter`; `lake_id`, `links` (current link assertions the new type does not fit), `entries` (the widening entries proposed or joined) *[Amendment 6]*. *[Amendment 6, clarified 2026-12-10]* `entries` is their number, not their IDs: the server's relay (`apps/server/src/GraphRun.ts` `graphFields`) passes integer fields on, and the IDs are read with `inbox list` |
| `RETYPE_UNDONE` | 9 | `lake_id`, `withdrawn` (membership assertions set withdrawn) *[Amendment 6]*, `links_withdrawn` (the new type's own links set withdrawn) *[Amendment 6, after round 3 of the reading]* |
| `MCP_SERVER_READY` | 8 | `protocol`, `tools` |
| `MCP_TOOL_CALLED` | 7 | `tool`, `outcome` (`done`, `refused`, `failed`), `ms` |
| `MCP_PROTOCOL_ERROR` | 9 | `code` |
| `MODEL_QUOTA_EXHAUSTED` | 10 | logged by the command after the stopped run's `NOTE_RUN_FINISHED`, so it carries no `run` *[Amendment 3, round 3]*; `attempt`, `status` (429, or 402 at OpenRouter *[amendments 25–26, reading]*), `code` (the provider's error code, or its error type when it has no code of the list; OpenRouter's numeric `402` *[amendments 25–26, reading]*) *[Amendment 3, live answer]*, `not_started`, `message` (the fixed sentence of exit 8) *[Amendment 3, reading]*, `reason=quota_exhausted`, `error_class` *[Amendment 3]* |

Each note run's events lie between its `NOTE_RUN_STARTED` and `NOTE_RUN_FINISHED`, its passes in the order roots,
subtypes, links. `apps/graph/AGENTS.md` lists these events and commands.

## Amendments to SPEC-069 and SPEC-070

Stated here; the earlier texts are marked by the orchestrator. "Line" numbers are those of the files as read on
2026-12-03.

**SPEC-069.**

- Amendment 13 (lines 56–58, the request body and its one system line): holds for single runs; a staged and a backfill
  request use this specification's system lines, with the same body otherwise.
- "The module" (lines 229–232): the store gains SPEC-074's steps `0003_types_and_stages` (version 3) and
  `0004_proposal_stem_keys` (version 4) *[Amendment 1]*.
- The `run_runs`, `draft_calls`, `draft_items` rows of the table (lines 236–241) gain the columns of "The store" above;
  `draft_drafts` holds `draft_version` 2 (single) or 3 (staged, fill, backfill); staged blocks beyond the five are in
  `draft_stage_blocks`.
- Commands (lines 270–276): `process` gains `--passes staged|single` (default `staged`); `--answer-file` takes
  `STAGE:FILE` in a staged run (lines 286–292 read with that).
- `show` (lines 277–280): it also prints each item's `stage`, stored ID, `range` and entry, the run's proposals with
  their outcomes and entries, and the fill and backfill runs made after the full run (their run IDs and counts).
- The table of results (lines 312–313): `skipped` (line 312) gains `note_changed` for fill and backfill runs;
  `schema_failed` and `model_unavailable` (line 313) may come from any pass.
- Step 4 (lines 351–356): the shortcut no longer compares the registry version, and it looks only at full runs.
- Step 8 (lines 394–400) and step 9 (lines 401–403): in a staged run, replaced by "One staged run"; in a single run, as
  written.
- Step 7's candidate line and step 11 (lines 384–393, 407–418): a staged run's candidate line names the object's own
  type only; every note run, the single run included, applies the owner's guard of "One staged run", step 11 *[Amendment 2]*.
- Step 11 (lines 416–418, "a `type_proposal` stays in the draft, and an object under it is written with the parent's
  type"): in a staged run, a root-level instance is not written and a subtype-level instance is written with its root's
  type; proposals enter the inbox. In a single run, as written, and nothing enters the inbox.
- Step 12 (lines 419–422): holds for fill and backfill runs too.
- Step 13 (lines 423–465): a link whose `range` is not `ok` makes no claim; `complete: true` (line 459) holds for full
  runs only, fill and backfill batches being `complete: false`.
- "The draft" (lines 505–547): a staged run's draft is version 3 as above; `type_proposal` gains `level` and needs
  `parent` only at level `subtype`; `export` writes version 1 from both.
- "The prompt slot" (lines 549–569) and amendment 17 (lines 66–70): the t1 slot (its text's digest `0f770346…`; with SPEC-069
  amendment 29 a new digest, set by the build *[SPEC-069 amendment 29]*) is the single run's; the staged and backfill prompts are this specification's.
- Amendment 15 (lines 61–64): definitions also come from releases.
- Log (lines 600–643): `NOTE_RUN_STARTED` gains `mode` and two triggers; `NOTE_RUN_FINISHED` gains `proposals`,
  `instances`, `suppressed`; `MATCHES_DECIDED proposals` counts the proposal items of the run.
- AC-1 (line 684): the store is created at the version of the code's last step (4 with this specification and its
  Amendment 1) *[Amendment 1]*.
- AC-3 (lines 701–712, "on a real run, the request's digest equals the rendering of these blocks through the filled
  prompt"): for a staged run, each request's digest equals the rendering of that pass's blocks through that pass's
  prompt (this specification's AC-3).
- AC-5 (lines 735–739): `malformed_first` fires on the roots pass in a staged run; there the second request carries
  the refusal's hint, so its digest differs from the first's (a single run's two requests keep one digest) *[Amendment 2]*.
- AC-14 (line 860, "the calls are one a note (two where a retry is counted)"): for single runs; a staged run's requests
  follow this specification's AC-14.

**SPEC-070.**

- "The store" (lines 55–62): step 3 is SPEC-074's; its prefixes are `reg_` and `inbox_`, and `draft_stage_blocks`.
- "The registry" (lines 108–149): every command composes the base file and the store's recorded file set with the
  store's applied releases (`--registry` on a writing command sets the recorded set; on a read-only one it must equal
  it); the version rule
  and the refusals of "The registry in two levels, with releases" are added; a release may widen a link class's subject
  and object types, which a file still cannot.
- "Choices made" 6 (line 46): the registry of an instance is the files plus releases in its store (DEC-077).
- "Shared tables" (lines 355–440): exit 6 and 7 as above; `REGISTRY_REFUSED` reasons added; `INBOX_REFUSED` and
  `TYPES_REFUSED` added; the fault rows added; the functions added.
- AC-2 (line 493): the version of the code's last step is 4 *[Amendment 1]*.

## Acceptance criteria

**The stands.** Servers of this change started from the launch configuration outside the repository, each on its own
port with a new empty data directory and blob store outside the repository, as SPEC-069's stand: the pipeline instance
seeded before the first start from the one product task `T-314` froze (the persona's notes with their bytes and
epochs); the Lake marked test while new and empty; the owner recorded; a watched folder of copies of the 17 corpus files
with their modification times set; layer `synthetic`, the text job and `extract_graph` on `openai/gpt-6.1-terra` through
OpenRouter, pinned to the provider `openai` with no fallbacks (`DEC-341` as revised, SPEC-069 amendment 26) *[amendment 26, revised]* (earlier: `gpt-6.1-terra` in the rounds before 2026-12-03, whose notes were
enriched then), the key by reference *[amendments 25–26, reading]*. Stand A also holds the two invented articles below, enriched by its own pipeline. Stand B and stand C hold
the 17 only; one more server's Lake is never marked; AC-16 runs on a copy of stand A's state on its own port. The
machine facts (ports, launch entries, folders, the articles' text, the gold file) are in the stand note outside the
repository. Invented data only; real calls of the model the stand's models file names (SPEC-069 amendment 26, rev 2) *[amendment 26, rev 2]*,
`openai/gpt-6.1-terra` through OpenRouter from this round on *[amendment 26, revised]* (`gpt-6.1-terra` in the earlier rounds) *[amendment 26]*. The Verifier drives `kos-graph` from a shell and an
MCP client of its own over standard input and output, reads `graph.sqlite` and the server's `sync.sqlite` read-only,
calls `/mcp` as an agent does, and reads the logs. Recorded scenario: `apps/graph/scenarios/types-through-the-inbox.md`,
with counts, IDs and keys only.

**The persona harness** is product task `T-315`'s (`score_build.py` with the measurement's scorer and gold, and `persons.py`), copied
beside the stand with its stand paths changed and one change of selection: each content's latest `done` **full** run
(`mode` empty, `single` or `staged`). `subtype` items (no quote) raise its `quotes_not_found`, which is not part of the
bar.

**Order on stand A**: the 17 persona notes staged, scored at once by the harness (AC-13's scored pass, before any
`--again`); the rejection of AC-8's real half and its `--again` on at most two of the notes it came from; then
`persons.py`'s baseline for AC-13's after-apply comparison *[amendments 25–26, second look]*; article B with injected answers that hold Persons only and no
proposal (as the owner's run had none); article A staged, real; the inbox and the pack; the apply; the second release.
**Stand B**, only when the budget allows (AC-13): the pack accepted and applied with `--no-backfill` on the empty
store, then `process --passes staged` on the 17 at `0.1.1`. **Stand C**, only when the budget allows: the 17 with
`--passes single`, the same day *[amendments 25–26, reading]*.

**The invented articles and their gold.** Article A, a reading note of about 330 words in Russian dated 2026-11-12,
names six concepts with their authors, five publications with their authors and publishers, three persons and three
organizations, and says which publication cites which and which two publications the note itself cites. Article B, a
short note dated 2026-11-20, names three concepts of A, one publication of A, one person of A, and one new concept with
its author and the concept it is part of. Their full text is in the stand note; every gold form below occurs in them.
The gold (`gold-articles.toml` beside the stand note, written before any run, its SHA-256 recorded in the evidence):

| Key | Type | Name (forms besides, in the gold file) |
|---|---|---|
| `c_slow` | Concept | медленный институт |
| `c_ring` | Concept | кольцо доверия |
| `c_horizons` | Concept | правило трёх горизонтов |
| `c_care` | Concept | горизонт заботы |
| `c_garden` | Concept | сад-сеть |
| `c_council` | Concept | тихий совет |
| `c_bench` | Concept | длинная скамья (article B only) |
| `p_slow` | Publication | Время медленных институтов |
| `p_trust` | Publication | Доверие в малых кругах |
| `p_horizons` | Publication | Три горизонта решения |
| `p_garden` | Publication | Сад и сеть |
| `p_numbers` | Publication | Малые числа |
| `vesnina` | Person | Ирина Веснина |
| `ergard` | Person | Томас Эргард |
| `nurlanov` | Person | Айбек Нурланов |
| `o_lab` | Organization | Лаборатория малых сообществ |
| `o_yurt` | Organization | Белая юрта |
| `o_talgar` | Organization | Талгарский институт управления |

Links of article A (23 of the six new types): developed by — `c_slow`→`vesnina`, `c_ring`→`ergard`, `c_ring`→`o_lab`,
`c_horizons`→`nurlanov`, `c_garden`→`vesnina`; authored by — `p_slow`→`vesnina`, `p_trust`→`ergard`,
`p_horizons`→`nurlanov`, `p_garden`→`vesnina`, `p_numbers`→`ergard`; published by — `p_slow`→`o_yurt`,
`p_horizons`→`o_talgar`, `p_garden`→`o_yurt`; cites — `p_numbers`→`p_slow`, `p_garden`→`p_trust`, the note→`p_slow`,
the note→`p_trust`; about — `p_slow`→`c_slow`, `p_trust`→`c_ring`, `p_horizons`→`c_horizons`, `p_garden`→`c_garden`;
part of — `c_council`→`c_slow`, `c_care`→`c_horizons`. Also, of the base class member of: `ergard`→`o_lab`,
`nurlanov`→`o_talgar`. Links of article B: developed by `c_bench`→`vesnina`; part of `c_bench`→`c_slow`.

**Scoring the articles** (the Verifier's own script, outside the repository): a gold key is **found** when a Lake
object of its type has a name or alias whose normalised form (NFC, case folded, `ё` as `е`, quotation marks dropped,
spaces collapsed) equals one of the key's forms; a **wrong merge** is a Lake object found for two keys; a **duplicate**
is two Lake objects found for one key; a gold link is **found** when the subject's object shows the object's object as
a current value of the link's property (the note's links from the Content object of article A's content ID).

**Slices.** Slices 1 to 6 are accepted on injected answers and the fake Lake (the injected halves named in each
criterion, on an invented note set the Verifier prepares, read back through the store with SQL where a command comes in
a later slice); slice 7 runs them again with real calls on the stands. AC-17 grows with each slice.

| Slice | What | Accepted by (injected) | Real, in slice 7 |
|---|---|---|---|
| 1 | Store steps 3 and 4 *[Amendment 2]*; registry composition, two levels, releases, versions; the version per run; the shortcut; `registry show` | AC-1, AC-2 (copies) | AC-2 |
| 2 | Staged passes: blocks, prompts, schema per pass, labels and stored IDs, subtype decisions, range check, `C-NOTE`, resolution to existing types, draft v3, export, checking per pass, faults; single kept | AC-3 (injected half), AC-4, AC-5 | AC-3 |
| 3 | Proposals into the inbox: keys, clustering, suppression, open-entry names, the summary | AC-6 and AC-8 injected halves (store read with SQL) | AC-6, AC-8 |
| 4 | The inbox commands and status table, the pack file, the MCP server | AC-7 | — |
| 5 | Preview, apply, fill from the draft | AC-9, AC-10, AC-16 on a stand prepared with injected answers | AC-9, AC-10 |
| 6 | The targeted backfill, types added by files | AC-11 injected half (`--answer-dir`) | AC-11 |
| 7 | Real runs on stands A, B, C | — | AC-12, AC-13, AC-14, AC-15 |

### AC-1 · The store gains steps 3 and 4 once and keeps every earlier row *[Amendment 1]*

- **Verified by:** `prepare` on a new folder; on a copy of a version-2 store from SPEC-069's stand; on a copy whose
  version the Verifier raised to 5; `inbox list` and `registry show` on another version-2 copy. For step 4: a copy of a
  version-3 store holding entries whose forms include `Ритуал`, `ритуалы` (two entries, made under the old key),
  `Метод` and a rejected entry that shares no key with them; `inbox list --json` on it before any writing command; then
  `prepare`; then an injected run proposing `ритуалов` (only the new stem key meets both `Ритуал` entries)
  *[Amendment 1]* *[Amendment 2]*.
- **Passes when:** the new store is at version 4 with the tables and columns of "The store"; the version-2 copy migrates
  (`STORE_MIGRATED from=2 to=4`) with every row of every earlier table identical over its earlier columns (a digest per
  table before and after), its runs read as mode `single` and release 0; the raised copy exits 5 (`too_new`) with its
  SHA-256 unchanged; the read-only commands on the version-2 copy answer an empty inbox with `store_version: 2` and leave
  its SHA-256 unchanged. The version-3 copy: `inbox list` answers with `store_version: 3` and the stored keys, and leaves
  its SHA-256 unchanged; `prepare` migrates it `from=3 to=4`; `stem_key` in `inbox_entries` and `inbox_forms` equals the
  proposal stem key the Verifier computes from each stored name and form; every other column of those two tables and
  every other table are identical by digest; the two `Ритуал` entries are still two (no merge by code); the later
  proposal joins the one with the lower entry ID. *[Amendment 1]*
- **Trace:** `STORE_OPENED`, `STORE_MIGRATED from=3 to=4` *[Amendment 1]*, `STORE_REFUSED`.

### AC-2 · The registry is the files plus the applied releases, in two levels, with one rising version every command uses

- **Verified by:** `registry show --json` on stand A's store before and after the first apply; then `schema ensure`,
  `history` on one object and `process` on one note; store copies into which the Verifier writes a release entry three
  levels deep, a `widen` of an unknown key, a `widen` that adds nothing, a `type_alias` already another type's, and a
  release key that an extension file given with `--registry` also holds with another parent; and one more copy where
  the extension holds a release key with the same kind and parent. Then, on the AC-16 copy after AC-16 (its own store and
  Lake): `schema ensure --registry` an invented extension file of one root type with a version above the notes' (outside
  the repository); `registry show` and `types preview`
  with no option, and `registry_show` over MCP; the file changed by one byte, then `types preview` and `process`; the
  file moved away, then `registry show`; `history --registry` another file.
- **Passes when:** before: version `0.1`, roots `person`, `organization`, `product`, `work`, the subtypes of `work` its
  four; after: version `0.1.1`, roots also `concept` and `publication` (both directly under `thing`), link classes also
  `developed_by`, `authored_by`, `published_by`, `cites` with the pack's domain and range, `about` with domain `work`,
  `publication` and range `product`, `concept`, `part_of` with domain `work`, `concept` and range `project`, `concept`,
  and `mentioned_in`, `same_as`, `possibly_same_as` with both new roots among their subject types; each new entry's
  `since` is `0.1.1`; every command after the apply logs version `0.1.1`; the faulty copies exit 6 with `too_deep`,
  `widen_unknown`, `widen_adds_nothing`, `alias_taken` and `release_conflict`, adding 0 Lake events; the same-kind copy
  composes with `shadowed=1`, and the shadowed key's `since` is still the release's; after `schema ensure --registry`
  the store records the file (one `reg_files` row), `registry show`, `types preview` and `registry_show` name its file
  ID and digest and its type, and the preview lists every read note to backfill for it; the changed file gives
  `registry_file_changed` and the moved one `registry_file_missing`, each exit 6 before any write (0 Lake events, no run
  row); `history` with another file gives `registry_files_differ`; no log line holds the file's path.
- **Trace:** `REGISTRY_FILES_RECORDED`, `REGISTRY_COMPOSED`, `REGISTRY_REFUSED reason=…`.

### AC-3 · Extraction runs in stages, and each pass sees only its part of the registry

- **Verified by:** injected staged runs on invented notes (slice 2), one of them whose links answer reuses an `id` of
  the roots answer; on real runs, stand A's 17 persona notes, article A before the apply and three persona notes with
  `--again` after it; one real run with `KOS_GRAPH_FAULT=malformed_stage:links`; the Verifier reads `draft_calls`,
  `draft_blocks`, `draft_stage_blocks`, `draft_items` and the stored request bodies.
- **Passes when:** every staged note run has exactly one `roots` request (two with a schema retry), no `subtypes`
  request (the base registry and the first release have no hidden subtype), and exactly one `links` request (two with a
  schema retry); no other request; the roots block names exactly the pass roots Person, Organization, Product, Work,
  Project, Task and Meeting, never System work, and each candidate line names one type with no parent *[Amendment 2]*; the links
  block only link classes not made by code whose domain and range each
  hold a type of the listed objects (the Verifier computes this from the objects block); after the apply the roots
  block also names Concept and Publication; each request body's system line is its pass's, its SHA-256 equals its logged
  `request_sha256`, and its user message equals that pass's prompt rendered with the run's stored blocks; the reused
  `id` is refused `id_repeated` and the retry taken; stored item IDs carry their stage prefix and are unique; each run's
  `registry_version` and `registry_release` and its draft's are the registry's at the run; the draft is version 3 with
  each item's `stage`; the fault run makes two `links` requests, the second's body being the first's with the hint
  message of step 9 appended (its digest differs), and ends `done` *[Amendment 2]*; every staged run of these ends `done` or
  `not_done` only for `model_unavailable`.
- **Trace:** `STAGE_STARTED`, `STAGE_FINISHED` per pass, `MODEL_CALL_SENT` with the same `run`, `FAULT_FIRED`.

### AC-4 · Where a pass root has hidden subtypes, code decides what it can and the subtypes pass the rest; a reference by name resolves, and a bad one drops one item *[Amendment 2]*

- **Verified by:** with checking on, on a stand whose store has a release adding the subtype `milestone` under Work
  (the Verifier's own `inbox add --kind object_type --level subtype --parent work`, accepted and applied), one invented
  meeting note and injected answers: a roots answer with a Work item `match: M-REC`; a Work item matching a known
  Task's label; an item typed `Milestone`; a Work item whose name has one rule hit on a known Project; three other Work
  items X, Y, Z; an item typed `Work (Task)`; then a subtypes answer that names X by its name as `Milestone`, gives Y a
  proposed subtype, and names Z by a name no listed object has. A second note whose roots answer has no Work item.
- **Passes when:** `SUBTYPES_DECIDED root=4 by_meeting=1 by_match=1 by_hint=1 by_rule=1 by_model=2 kept=1 proposed=1`;
  the subtypes block lists exactly X, Y and Z and names Work, Project, Task, Meeting and Milestone; the answer is taken
  on the first request; X is resolved by name (`ref_by: name`), Z's item is dropped `unknown_reference` and Z keeps the
  type Work (`type_by: kept`); the final types in `draft_items` are `meeting`, `task`, `milestone`, `project`,
  `milestone`, `work`, `work` and, for `Work (Task)`, `task`; Y is a subtype-level instance written as Work with its
  entry in the draft; the second note makes no subtypes request.
- **Trace:** `SUBTYPES_DECIDED`, `STAGE_FINISHED stage=subtypes dropped=1 by_name=1`.

### AC-5 · A link outside its type's domain or range, of a proposed type, or to an unknown endpoint makes no claim and stays in the draft

- **Verified by:** with checking on, an injected links answer with: Member of from a Person to a Project; Member of from
  `C-NOTE`; a link whose type is a proposal of the answer; a link from a root-level instance; a Member of to an object
  item whose quote is not in the note; a link of a class the `link_types` block did not show, in range; a proposal named
  "Member of" with one link instance from a Person to an Organization; one valid Member of; then `show`.
- **Passes when:** `LINKS_CHECKED links=8 ok=3 out_of_range=3 proposed=1 endpoint_unknown=1`; the not-shown class's
  link and the "Member of" proposal's instance (resolved to `member_of`, outcome `existing_type`) are among the three
  `ok`; the batch holds exactly those three link claims; the other five are in the draft with their `range`; `show`
  prints each with its stage, stored ID and range.
- **Trace:** `LINKS_CHECKED`, `PROPOSALS_FOUND existing_type=1`, `BATCH_BUILT`.

### AC-6 · A finding that fits no type is kept with every instance, quote and anchor, gathered across notes, and the run's summary names it

- **Verified by:** stand A's real runs of the 17 persona notes and of article A (before the pack); `inbox list --json`,
  `inbox show` on the entries holding article A's concepts and publications; the drafts; and, with checking on, two
  invented notes whose injected answers propose `Понятия` and `понятие`, one note proposing `Concepts` and another
  `Concept`, two pairs of notes proposing `Ритуал` and `ритуалы`, `Метод` and `методы` *[Amendment 1]*, and one note whose object's `type` is the name of a pending entry with no proposal item.
- **Passes when:** the root-level instances (quote found) of article A cover at least 4 of the 6 gold concepts and at
  least 3 of the 5 gold publications (by the gold's forms), and no instance is a gold person or organization; every
  instance found carries `unit`, a byte range whose bytes in the unmarked body equal its quote (or `quote_at_range`) and
  the `anchor` of its fragment as the reader gives it; no Lake object or Lake type exists for any root-level instance or
  proposal (no `OBJECT_CREATED` names one; `list_types` shows none); `process`'s output lists each entry touched with
  its `instances` and `notes` equal to the store's; the injected Cyrillic pair forms one entry with two notes, the Latin
  pair one entry with two notes, the pairs `Ритуал`/`ритуалы` and `Метод`/`методы` each one entry with two notes *[Amendment 1]*,
  and the instance typed by a pending name joins that entry.
- **Trace:** `PROPOSALS_FOUND`, `DRAFT_STORED type_proposal=…`, `NOTE_RUN_FINISHED proposals=… instances=…`.

### AC-7 · The inbox lists, shows, accepts with a new name, parent and definition, merges, defers, rejects, reopens and adds, by command and over MCP, with the same answers

- **Verified by:** on stand A's store, each action once by command on one entry and once over MCP on another (the
  Verifier's own MCP client over standard input and output; entries it defers, rejects or reopens are persona entries or
  its own added ones, never one holding article A's concepts or publications, and each such entry is back in its
  status, or rejected for good, before the apply); `inbox list`, `inbox show`, `types preview` and `registry
  show` by both on the same state; `inbox add` by options (an object type of the Verifier's own) and `--from` the pack
  file (it joins any open entry named like a pack entry); a merge of a model entry into a pack entry, then a proposal of
  the merged entry's name in an injected run (it joins the pack entry); the accept of the pack's `about` and `part_of`
  widen entries; the refusals: an unknown entry, an applied entry, each forbidden cell of the status table, no `by`, no
  `basis`, a key taken, a name that is another type's, a parent that is a subtype, a link domain naming an entry not
  accepted, a widen adding nothing, a merge into an unknown target, a merge of an object-type entry into a link type, a
  reopen of an entry an accepted link entry names; one writing call while a `process` holds the store; over MCP also an
  unknown tool and a call with a wrong argument type.
- **Passes when:** each action changes only its entry's status as the status table says and adds one decision row with
  its `by`, `basis` and fields; an accept with `--name`, `--parent` and `--definition` records those; the widen accepts
  pass; the command's output and the tool's `structuredContent` are equal for the same state (but `run_id`) for list,
  show, preview and registry; `inbox show` gives definitions, notes, up to 5 examples one per note first, and up to 3
  similar types with their two numbers; a deferred entry is out of the default list and in `--status deferred`; each
  refusal exits 6 (the tool: `isError` with the reason) and leaves the store's inbox and registry tables unchanged
  (digest); the busy store gives exit 3 and `in_use`; the unknown tool gives `-32602`, the wrong type `invalid_arguments`;
  no inbox action adds a Lake event or a model call; the MCP server answers `initialize`, `tools/list` (the 10 tools
  with the input schemas of "The MCP server of the module"), a malformed line with `-32700`, and exits 0 at end of
  input.
- **Trace:** `INBOX_DECIDED`, `INBOX_REFUSED reason=…`, `MCP_SERVER_READY`, `MCP_TOOL_CALLED`, `MCP_PROTOCOL_ERROR`.

### AC-8 · A rejected type is not proposed again, across runs

- **Verified by:** on stand A, after its scored persona pass and before article A is read *[amendments 25–26, reading]*: the Verifier rejects
  one model entry of level `root` from the persona notes (one seen in two notes when there is one; never one whose name
  or forms equal a pack type's name or alias, so that its later proposals are `suppressed`, not resolved
  `existing_type`); then `process --again`, as a separate command with real calls, on at most two of the notes it came
  from *[amendments 25–26, reading]*; then, with
  checking on, an injected answer that proposes it again in another case and in the plural; also, injected, the
  entries `Ритуал` and `Метод` rejected and then proposed as `ритуалы` and `методы` *[Amendment 1]*. When the persona gives
  no root proposal, or the budget does not allow the `--again`, only the injected half runs and the real half is
  reported unverified *[amendments 25–26, reading]*.
- **Passes when:** the later runs' `do_not_propose` block holds its name and forms; no new entry has its keys; every
  proposal item in the later drafts whose key equals it is `suppressed` and its instances are not in `inbox_instances`;
  the entry stays `rejected` with its decision and gains each suppressed form among its forms *[Amendment 1]*; `ритуалы` and
  `методы` are `suppressed` by `Ритуал` and `Метод` *[Amendment 1]*; the summary counts `proposals_suppressed` as the drafts do.
- **Trace:** `PROPOSALS_FOUND suppressed=…`.

### AC-9 · The preview names what the apply will do, and the apply does exactly that or refuses before any write

- **Verified by:** after the pack's eight entries are accepted on stand A (AC-12): `types preview --json`, once with
  `--price-in` and `--price-out`, set against the Verifier's own computation from the store; `types apply` with another
  digest, with `--max-calls` below the estimate, without `--basis`, without `--test-lake`, at the never-marked Lake;
  then with the preview's digest.
- **Passes when:** the preview's release holds the eight entries and code's six widenings (three classes for each
  root); its `from_draft` contents and `backfill` notes with their missing types equal the Verifier's (the latest full
  drafts' root-level instances and links brought into range; the contents read before the types and without instances,
  and article A for each link class of the release its fill wrote no link of in range or left an instance of
  `out_of_range`, if any) *[Amendment 4, reading]*; `calls` equals the backfill notes; minutes
  and tokens are given with their method, and `cost` equals the tokens times the prices; the refusals are
  `preview_stale`, `backfill_over_limit`, `basis_missing` (exit 6), `flag_missing` and `no_marker` (exit 4), each adding
  0 Lake events, no release and no run; the apply adds one release (version `0.1.1`), the Lake gains the types Concept
  and Publication under `#thing` and the properties of AC-12; its `fills` `new`, `unsure`, `enriched` and `links` equal
  the preview's, and its backfill requests equal the backfill runs plus their schema retries.
- **Trace:** `RELEASE_PREVIEWED`, `TYPES_REFUSED reason=…`, `TEST_LAKE_REFUSED`, `RELEASE_APPLIED`, `SCHEMA_ENSURED`.

### AC-10 · The objects of an approved type come from the draft with no model call, through the usual matching, and only add

- **Verified by:** the fill runs of AC-9's apply; with checking on beforehand, four invented notes whose injected
  answers give root-level instances of one proposal: the same form in two notes, an inflected form sharing its stems in
  a third, and in a fourth a form of trigram similarity at least 0.6 to the first and no stem match; `get_object` on the
  new objects and their `mentioned_in` assertions; `sync.sqlite`.
- **Passes when:** every fill run has 0 requests and no `MODEL_CALL_SENT`; the same form in two notes is one object (the
  second fill enriches it by the rule), the stemmed form a new object with one `possibly_same_as` to it, the near form a
  new object with one `possibly_same_as` to it; each new object has a `mentioned_in` assertion whose source names the
  content, epoch, unit and quote of an instance; the batches are `complete: false` and no fill run's events hold
  `WITHDRAWN`; links of the draft whose classes are now known and whose endpoints are in range are written (for article
  A, every draft link of the six classes that the Verifier counts in range); among the events whose `run` is a fill run,
  no `rename`, `set_type`, `replace_value` or `remove_value` on, and no `ALIAS_ADDED` for, an object that existed before
  the apply.
- **Trace:** `NOTE_RUN_STARTED trigger=fill`, `FILL_DECIDED`, `BATCH_BUILT complete=false`, `CLAIMS_HANDED`.

### AC-11 · The backfill reads only the notes for which a type is missing, with a narrow request, adds only the new types, and is never repeated

- **Verified by:** the backfill runs of AC-9's apply; per run, its `OBJECT_CREATED` events by type and its claims; the
  stored blocks and requests; with checking on beforehand (slice 6), an injected backfill answer holding a Person object
  and a link to it, and one holding an object of a new subtype that names a known object of its root; then `types
  preview` and `types apply` again; then `process --again` on article B (real); then a second release: the Verifier adds
  and accepts a root type of its own (`Place`, with a one-line definition) and applies it.
- **Passes when:** backfill runs are exactly the Verifier's set (article B, the 17 persona notes, and article A for each
  link class of the release its fill wrote no link of in range or left an instance of `out_of_range`, if any) *[Amendment 4, reading]*, each with one request (two with a schema retry), each
  `new_types` block naming only that note's missing types and the link classes the rule shows; B's backfill run creates
  exactly one Concept (`c_bench`), no Publication, Person or Organization, and the links developed by `c_bench`→`vesnina`
  and part of `c_bench`→`c_slow` are current; the 17 persona backfill runs create no Person, Organization, Product or
  Work; among the events whose `run` is a fill or backfill run, no `ALIAS_ADDED` for, `rename`, `set_type`,
  `replace_value` or `remove_value` on an object made before the apply, and no `WITHDRAWN` or `STATUS_CHANGED`; the
  injected Person is dropped `type_not_new` and its link `endpoint_unknown`, the run `done`; the subtype object enriches
  the known object, whose type stays its root; coverage rows hold every backfilled (content, note, type); the second
  preview shows 0 objects from the draft and 0 notes; the second apply makes 0 requests and adds 0 Lake events; `process
  --again` on article B leaves the Concept and Publication counts unchanged and answers `unchanged` for each claim of B's
  backfill batch that it makes again; the second release backfills each note for `place` alone (its block's object
  types name Place alone, and its link classes are only those touching Place, article A's included) *[Amendment 1]* *[Amendment 2]*,
  writes no link of a class that touches no Place object, and makes no request for Concept or Publication.
- **Trace:** `BACKFILL_SELECTED`, `NOTE_RUN_STARTED trigger=backfill`, `STAGE_STARTED stage=backfill`,
  `BACKFILL_DROPPED`, `CLAIMS_HANDED`.

### AC-12 · Concept and Publication with their six links pass the inbox as new roots and meet their gold on the invented articles

*[Amendment 4]* **The re-check after Amendment 4** of AC-12's real half and AC-11's points on article B is minimal: a
fresh stand with articles A and B only (no persona notes); B with injected answers holding Persons only, A staged with
real calls on `openai/gpt-6.1-terra` through OpenRouter; the pack, the merges the Verifier needs, the accepts, the preview, the apply and its
backfill, once each. `--inverse` is not expected there: article A's links that the model gave opposite to a pack class
stay `out_of_range`, leave the class missing for A, and come back through A's backfill *[Amendment 4, reading]*. Estimate: about $0.15 (Enrich of the two articles in the pipeline, which records no cost, about $0.08; A's staged
run about $0.03; two or three backfills about $0.03), budgeted at $0.30. The persona's part of AC-11 and AC-13 is
carried by round 3, since Amendment 4 leaves persona matching unchanged. It passes when AC-12's bar holds (at least 5
of 6 concepts, 4 of 5 publications, 15 of 23 links, 0 wrong merges, 0 duplicates) and B's backfill creates exactly one
Concept (`c_bench`), with "медленного института" matched to `c_slow`.

- **Verified by:** `inbox add --from` the module's pack file; the merges the Verifier needs of article A's model entries
  into the pack's entries; `accept` of the eight entries (`--by verifier --basis SPEC-074/AC-12`); preview; apply (AC-9);
  the article scoring over the Lake; SPEC-069 AC-11's reading on 5 links of the new classes the Verifier picks.
- **Passes when:** the Lake has Concept and Publication directly under `#thing`, Developed by on Concept, Authored by,
  Published by and Cites on Publication, Cites also on Content, About on Publication, Part of on Concept, Mentioned in,
  Same as and Possibly same as on both; on article A at least 5 of 6 concepts, 4 of 5 publications, 3 of 3 persons and
  2 of 3 organizations found, at least 15 of the 23 links of the six classes found, and over both articles 0 wrong
  merges and 0 duplicates among the 18 gold keys; article B as AC-11 says; each of the 5 links read names its source
  content, epoch, unit and the quote at its byte range. A note with any instance of an object type is covered for it (for
  link classes see "Its draft" under "Filling from the draft") *[Amendment 4, reading]*, so article A's concepts and publications come from its draft alone (the 5 of 6 and 4 of 5 rest on AC-6's proposals); its
  backfill, when a link class is missing for it, shows the missing classes and every class touching its unread Concept
  and Publication (Developed by and Authored by among them, even with instances in its draft: a link already written is
  answered `unchanged`) *[Amendment 1]*; this is `DEC-339`'s rule.
- **Trace:** `RELEASE_APPLIED`, `OBJECT_CREATED` for the new objects, `CLAIMS_HANDED`.

### AC-13 · The persona keeps the bar with the staged passes and the same harness, before and after the release

- **Verified by:** *[amendment 26]* On `openai/gpt-6.1-terra` through OpenRouter *[amendment 26, revised]* (SPEC-069 amendment 26, `DEC-341`: modest
  checks, $3 a task): **one** scored pass with real calls, `process --passes staged` on the 17 frozen notes at `0.1` in
  the measurement's order on stand A (before the articles), scored by the persona harness; article A, the inbox, the
  apply and the backfill once each on stand A (AC-9 to AC-12), then `persons.py` again. Pass 3 at `0.1.1` on stand B
  and AC-14's single pass on stand C run only when the round's spend so far and their estimate stay within the
  budget; otherwise they are reported not run. Estimate at $1.00 and $5.00 per million tokens *[amendment 26, revised]*: the staged pass
  about $0.39, article A about $0.023, the backfill of release 1 (about 18k tokens in and 8k out in the earlier
  round) about $0.058, pass 3 about $0.39, the single pass about $0.26; the round about $0.47 without the two optional
  runs and about $1.12 with them, budgeted at twice that within `DEC-341`'s $3 a task. *[SPEC-069 amendment 28, revision 2, reading]* With SPEC-069
  amendment 28's second look (about $0.005 a call on Terra, one a note with a refused pick): the staged pass and
  pass 3 about $0.04 more each, the single pass about $0.06, the backfill about $0.005; the round about $0.52 without
  the two optional runs and about $1.27 with them. Earlier rounds'
  three passes were Terra's.
- **Passes when:** run again after Amendment 2 is built (the first real run did not pass), with the persona
  harness unchanged (each content's latest `done` full run) *[Amendment 2]*: in each pass run 17 runs `done` *[amendment 26]*, found at least 40 of the
  45 core objects, 0 wrong merges, 0 duplicate persons (the owner included); after stand A's apply and backfill, the Lake's Persons are the same in number and
  grouping (no gold person with two Lake persons).
- **Trace:** `NOTE_RUN_FINISHED result=done` ×17 per pass.

### AC-14 · The staged passes are measured against the single pass, requests and seconds per note

- **Verified by:** the staged pass or passes of AC-13 that ran and, when it ran, one `process --passes single` over the
  same 17 notes on stand C the same day *[amendments 25–26, reading]*; the stores' `run_runs` (`calls`, tokens, `seconds`, `stages_json`) and `draft_calls`; the Verifier's own
  sums.
- **Passes when:** the evidence holds, per mode, requests per note (mean, max), requests by pass, tokens in, out and
  reasoning per note, and seconds per note (mean, median, max), equal to the Verifier's sums, and each run's `cost` and the passes' `cost_usd`; when the single pass did not run, the
  staged figures stand beside the earlier rounds' recorded single figures, named as Terra's *[amendments 25–26, reading]*; every staged run has at
  most 2 requests (roots and links) plus one schema retry per pass, 3 when a pass root with hidden subtypes has an item
  left (a transport retry inside a request, SPEC-069 step 8, is not a request) *[Amendment 2]*, plus at most one `second_look` request in a note run that holds refused picks, reported apart by its own pass in `stages_json` *[SPEC-069 amendment 28, revision 2, reading]*; the single runs' extraction requests carry SPEC-069 amendment 13's system line (the second look carries its own) *[SPEC-069 amendment 28, revision 2, reading]*, they record the slot's prompt digest
  `0f770346…` (with SPEC-069 amendment 29 the new slot digest, set by the build *[SPEC-069 amendment 29]*), their drafts are version 2 and they put no row in the inbox; the single pass's bar is recorded beside. No
  bound on seconds is a condition (the owner's answer to open question 7: measured, no bound) *[Amendment 2]*.
- **Trace:** `STAGE_FINISHED` per pass; `MODEL_CALL_SENT` per request.

### AC-15 · The log tells every pass, decision, release, fill and backfill, and holds no name, key of a new type, form, definition, basis, quote or path

- **Verified by:** the logs of AC-3 and AC-6 to AC-12; a search in them for every gold form, every proposal name and
  definition in the drafts, the keys of the accepted entries (`concept`, `publication`, `developed_by`, `authored_by`,
  `published_by`, `cites`, `place`), every `by` and `basis` given, the first 20 characters of every quote of the
  articles, and the store's and the pack's paths.
- **Passes when:** every line has SPEC-070's form and its `run_id`; each note run's events lie between its start and
  finish with its passes in order; every inbox decision is logged by entry ID and every release by its number; the
  search finds nothing in this specification's events (SPEC-070's own events keep their fields).
- **Trace:** the events of "Log".

### AC-16 · An apply stopped between fill runs is finished by the next apply, with nothing made twice

- **Verified by:** on a copy of stand A's data taken before its apply, served on its own port while stand A is stopped
  (both share one Lake marker and never run together): `KOS_GRAPH_FAULT=exit:after_fill:2 types apply --no-backfill`,
  then `types preview` and `types apply --no-backfill` with its digest.
- **Passes when:** the first apply ends with status 70 after the second fill's draft; the release is applied once; the
  preview lists the remaining fills, the interrupted content among them; the second apply finishes; no object is created
  twice (each declared ref has one Lake object), and the counts by type equal those of stand A's uninterrupted fills.
- **Trace:** `FAULT_ARMED`, `FAULT_FIRED`, `RELEASE_APPLIED` once, `NOTE_RUN_STARTED trigger=fill`.

### AC-17 · The rules are automated regressions from the first slice

- **Verified by:** the module's tests under the interpreter of SPEC-070's "The module", without a server, on the fake
  Lake and invented text.
- **Passes when:** they pass and cover: composition, versions, shadowing and the new refusals, `roots_over` above 15
  roots; each pass's schema and reasons, stored IDs and labels; subtype decisions by code; the range check, `C-NOTE`,
  resolution to existing types and open-entry names; proposal keys, clustering, suppression and joins through a merge;
  each inbox action, each cell of the status table and each refusal; the pack's join and the widen checks; the preview's
  digest stable for the same store and its simulated counts equal to the fills'; the fill policy (rule, unsure, stems,
  near, no alias to an earlier object, no fill of a subtype-level instance, the coverage-only fill); the recorded file
  set (set, kept, emptied, missing, changed, refused on a read-only command when it differs, part of the preview's
  digest); missing types by `since`, the backfill's
  drops and coverage; the unread rule (what a backfill shows and writes, and the `draft` row set to `backfill`), the
  proposal stem key on each example of Amendment 1 and its gaps, a suppressed form added to the rejected entry and the
  5-form bound, step 4 (recomputed stem keys only, no merge, the lowest entry ID joined) *[Amendment 1]*; a second apply doing
  nothing; read-only commands on a version-2 and a version-3 store; the MCP framing
  (initialize, list, call, refusal, unknown tool, invalid arguments, malformed line, end of input); each fault value; the
  single run's request unchanged; the owner's guard's cases (a) and (b) and the first-person alias that admits nothing;
  rule hits across a pass root's subtree; a quota answer stopping a batch; `types preview --registry` recording
  nothing *[Amendment 3]*.
- **Trace:** none.

### AC-18 · An account with no credit stops the command at the first answer saying so *[Amendment 3]*

- **Verified by:** with checking on, `KOS_GRAPH_FAULT=quota_at:3` and `process` (staged, 2 requests a note, so the
  third request is the second note's roots request) on three contents with injected answers *[Amendment 3, reading]*; then a stand prepared to a release with three notes to backfill, and `types apply` with `quota_at:1` and
  answer files; then `types preview`; the store and the log.
- **Passes when:** the first `process` note run is `done`, the second `not_done` `quota_exhausted` after exactly one
  request (no retry, no wait), the third has no run row; the command exits 8, its output line holds `stopped:
  "quota_exhausted"` and `not_started: 1`, and the log holds one `MODEL_QUOTA_EXHAUSTED` carrying the no-credit
  sentence in its `message` field (every stderr line in SPEC-070's form) *[Amendment 3, reading]*, and no `MODEL_CALL_FAILED retry=yes`. The apply keeps its release and fills, ends its first
  backfill run `not_done` `quota_exhausted`, starts no other, exits 8; the preview then lists the three backfills as
  remaining.
- **Trace:** `FAULT_ARMED fault=quota_at:3` *[Amendment 3, reading]*, `FAULT_FIRED`, `MODEL_QUOTA_EXHAUSTED`, `RUN_FINISHED outcome=not_done
  reason=quota_exhausted`.

### AC-19 · The cross-script guard holds in the staged passes, the fill and the backfill *[amendment 25]* *[amendments 25–26, reading]*

- **Verified by:** with checking on, SPEC-069 AC-18's notes A to D run staged (`--passes staged`) with injected answers
  named `roots:` (the same objects as AC-18's answers) and `links:` (`{"items": []}`); then a root-level proposal entry
  "Клиент" whose two instances, in two notes, are "Ерлан Сатбаев" with the alias "Erlan Satpaev" and "Динара
  Омарова", a person no note named before, with the alias "Dinara Omarova" *[AC-19, orchestrator 2026-12-03]*, merged into the type `person` and applied (the fill makes Persons);
  then a release of a new Person subtype and an injected backfill answer whose object of that subtype picks a known
  Person whose name is in the other script and does not pass the guard, and has no rule hit.
- **Passes when:** the staged runs give the same Persons, pairs and counts as SPEC-069 AC-18 (i) and (ii); the fill
  makes the new Person Динара Омарова with the alias "Dinara Omarova", and keeps "Erlan Satpaev" under `alias_refused` with no
  form added to Ерлан Сатбаев (a fill adds no alias to an object that existed before the apply, so the legitimate
  cross-script alias is shown on a new Person) *[AC-19, orchestrator 2026-12-03]*; the backfill's pick is not taken and the item
  is unsure (a new object with one pair to the refused pick), and no form is added to the picked Person; the fills and
  backfills run in the order of SPEC-069 amendment 25.
- **Trace:** `MATCHES_DECIDED aliases_script_refused=…`, `FILL_DECIDED`, `NOTE_RUN_STARTED trigger=fill|backfill` in
  that order.

### AC-20 · An inverted link entry is filled in its class's direction, and an out-of-range instance covers nothing *[Amendment 4]* *[Amendment 4, reading]*

- **Verified by:** with checking on, three invented notes whose injected links answers propose, with instances: note 1
  "Wrote" (person → publication), note 2 "Coined" (person → concept), note 3 one link `developed_by`-like in each
  direction under the name "Developed by" (one in range, one opposite); forms no pack entry joins except note 3's.
  Then the pack added and accepted, and release 1 applied with `--no-backfill`; then `inbox merge --entry <Wrote>
  --into authored_by --inverse` by command and over MCP, and `inbox merge --entry <Coined> --into developed_by` without
  `--inverse`; the refusals: `--inverse` for an object-type entry, `--inverse` into an entry ID, and `--inverse` of a
  link entry whose swapped endpoints do not fit; preview; release 2 applied with injected backfill answers.
- **Passes when:** the "Wrote" merge is recorded with `inverse`, adds no alias, and the preview lists it and counts
  its links in `links_inverse`; release 2's fill writes them publication → person, in range, and a coverage row holds
  `authored_by` for note 1, which is not backfilled for it; note 2's "Coined" instances stay `out_of_range`, give no
  coverage row for `developed_by`, and note 2 is backfilled for it; note 3, with one link in range and one
  `out_of_range` of `developed_by`, gets no coverage row for it and is backfilled for it, its in-range link answered
  `unchanged` if found again; the refusals are `inverse_not_link` (twice) and `inverse_does_not_fit` (exit 6, tool
  `isError`), with the store unchanged; a later injected proposal of the form "Wrote" resolves to `authored_by` with
  `inverse: true`.
- **Trace:** `INBOX_DECIDED action=merge`, `RELEASE_PREVIEWED`, `FILL_DECIDED`, `BACKFILL_SELECTED`.

### AC-21 · Concept takes the owner's wording and Product leaves ideas out *[Amendment 5]*

- **Verified by:** reading the pack file and the definitions every route shows (the single block, the roots block, the
  Harness `REGISTRY.md`).
- **Passes when:** the pack's Concept definition begins "An idea, teaching or doctrine, principle or term that the text
  names and explains", holds the bar in one sentence and the exclusions of common words, calls to the reader and section
  themes, is at most 400 characters, and has no Term or Teaching among its aliases; Concept is one root; Product's line
  ends ~~"not an idea, teaching, principle or term that a text names or explains"~~ "not an idea, teaching, principle or
  term that a text names or explains, nor a written work such as a book, article or essay" on every route *[Amendment 6]*
  (SPEC-069 amendment 37); the pack's Concept and Publication each carry `narrows = ["product"]` *[Amendment 6]*.
- **Trace:** none (definitions).

### AC-22 · A note run writes only the Concepts that meet the bar, on every route *[Amendment 5]*

- **Verified by:** with checking on and a registry holding Concept (and a type under it), an invented note whose
  injected answer gives one Concept explained in its quote, one whose quote is only its name but which two paragraphs
  use capitalised, and one section theme whose quote is the theme itself; on the staged route and on the Harness route.
  Offline, on the gold of AC-24 and a second invented set *[Amendment 5, round 3]*: each gold concept with a sentence
  that explains it, each common word with every sentence that holds it, each call and theme quoted as itself; a term
  used capitalised in three paragraphs with no definition, and a common word in five.
- **Passes when:** the first two are objects (with `bar.basis` `explained` and `used`); the third makes no object and
  nothing in the Lake, and its draft item is `candidate`, dropped `concept_bar`, with `bar: {basis: null, units: 1}`;
  `CONCEPT_BAR_CHECKED` counts them; an item of a type outside Concept, or any item while the registry has no Concept, is
  not touched. Offline: 6 of 6 gold concepts pass and none of the common words, calls and themes does; the term of the
  second set passes `used` with 3 units and the common word is a candidate with 0; a Russian and a Kazakh "X — …"
  sentence explains *[Amendment 5, round 3]*.
- **Trace:** `QUOTES_FOUND`, `CONCEPT_BAR_CHECKED`, `MATCHES_DECIDED`.

### AC-23 · The release's fill and backfill hold Concepts to the same bar *[Amendment 5]*

- **Verified by:** an invented note run before the release whose draft holds three instances of a proposed Concept as
  in AC-22; the pack added and accepted; preview; apply with `--no-backfill`. Then a second stand where the release finds
  the note uncovered, and its backfill's injected answer gives one Concept explained and one whose quote does not name it.
- **Passes when:** the preview's `objects_new` and the fill write the two that meet the bar; the fill's draft keeps the
  third as `candidate` with its `bar`; the backfill writes only the explained one; `claims_refused` is 0 in both.
- **Trace:** `FILL_DECIDED`, `CONCEPT_BAR_CHECKED`, `BACKFILL_DROPPED`.

### AC-24 · The release meets its gold on an invented philosophical note *[Amendment 5]*

- **Verified by:** the recorded scenario `apps/graph/scenarios/concept-release.md`, part 1, with real calls on a fresh
  stand of invented data: the note `scenarios/concept-gold/lantern-school.md`, run before the release; the pack added and
  accepted; preview with prices; apply with `--max-calls`; the Lake and the drafts read and scored against
  `scenarios/concept-gold/expected.json`.
- **Passes when:** at least 5 of the 6 gold concepts are Concept objects, each with a `bar` basis; at least 80% of the
  Concept objects meet the rule on the Verifier's reading, and none of the listed non-concepts is one; both gold
  publications and at least 6 of the 9 gold links are written; 0 Task and 0 Product objects, 0 wrong merges, 0
  duplicates; the persona bar (40 of 45, 0, 0) holds on the same build, from SPEC-069 amendment 35's run. The scenario
  stops at USD 0.40. *[Amendment 6]* In this order the books the note's first run typed Product are retyped by the backfill
  (AC-27); before Amendment 6 this order failed on the publications, the links and the Product count. *[Amendment 6,
  reading N-4]* The persona line is judged by SPEC-069 AC-32's live criterion.
- **Trace:** `RELEASE_APPLIED`, `FILL_DECIDED`, `CONCEPT_BAR_CHECKED`, `BACKFILL_SELECTED`.

### AC-25 · A narrowing release retypes, in place, the known object that a claim of its new type names, and only that object *[Amendment 6]*

- **Verified by:** injected answers and command tests on invented data (`apps/graph/tests/test_amendment6_retype.py`),
  with a stub Lake that records each write and answers `set_type` as the app's tool does. One fixture: a note run before
  the release made the Product objects "The Lantern Notebooks" and "Letters on Quietwork", a Person, a Task and a Work
  `about` one book. Then the pack is added, accepted and applied.
- **Passes when:**
  - (i) The pack's Concept and Publication show `narrows = ["product"]` in `inbox list` and in the preview. The preview
    gives `narrows` 2 and `retype_pool` 2. An entry whose `narrows` names an unknown key, a subtype, its own key or a type
    made by code is refused `narrows_invalid` (exit 6).
  - (ii) A backfill item of Publication whose `match` is the label of the Product "Letters on Quietwork" is `retyped`:
    - the same Lake ID, with Lake types exactly [Publication];
    - one `set_type` write;
    - one membership assertion of Publication, whose Quote and Source are the item's;
    - one `asrt_retypes` row (from `product`, to `publication`, the release, the entry, the run, the content ID, the
      assertion key, `decided_by` `rule`);
    - `idx_objects` and `asrt_refs` give `publication`;
    - the item's `authored_by` link is written;
    - `OBJECT_RETYPED` once.
  - (iii) A backfill item `"match": "new"` named "Lantern Notebooks" (no article) is `retyped` onto "The Lantern Notebooks"
    by its strong rule hit (D5's bare form).
  - (iv) These are still dropped `type_conflict`:
    - a Publication item whose label is the Person;
    - a Publication item whose label is a Product, when the entry carries no `narrows`;
    - a Concept item with a strong hit on the Task.
  - (v) These are decided as today and retype nothing:
    - a Publication item with strong hits on two Products is `unsure`, with a pair to each;
    - a hit through hint forms alone is asked;
    - a pick whose quote names no form of the Product is the merge guard's refusal (SPEC-069 amendment 28);
    - a Concept item below its bar is a `candidate`.
  - (vi) A full run on the staged route and on the Harness route:
    - a `"match": "new"` Publication item named exactly as a known Product is `retyped`: no new object is made, and the
      file's next complete batch withdraws nothing of that object's;
    - a Concept item that picks a Product's label is `retyped`.
  - (vii) A fill instance with one strong hit on a Product is `retyped` (`FILL_DECIDED retyped=1`).
  - (viii) When the stub Lake answers the Product's type as Organization (changed in the app), there is no `set_type`,
    `RETYPE_SKIPPED reason=type_changed`, and the aliases are added and the claims entered.
  - (ix) The owner and a Content object are never retyped. *[Amendment 6, after the reading]* A Publication item that
    names an object whose retype was undone is `enriched` onto it: no `set_type`, no membership claim, no new object and
    no pair, the Lake type stays Product, and the draft item has `retype_held: undone`. This holds on a full run, a
    backfill and a fill.
  - (x) The same note again commits no Lake event (AC-12). A later note's Product item named as the retyped object is
    `enriched` onto it, and its type stays Publication.
  - (xi) The backfill prompt's match sentence ends with Amendment 6's exception on both routes. The known block and
    `KNOWN.tsv` mark each Product `may be: Concept, Publication` when the request asks for both. With a registry with no
    `narrows`, the decisions of the module's existing matching tests are unchanged.
  - (xii) *[Amendment 6, reading S-3]* The index follows the ledger:
    - when the stub fails the hand-off after a retype's entry, the next run's index gives `publication` for that object
      before its first match;
    - when K already has type T, the hand-off reports it, and the index gives `publication`.
  - (xiii) *[Amendment 6, reading S-2]* A backfill item that retypes an object which amendment 37 trashed makes one
    `restore` write and then one `set_type` write, in that order. `retype undo` on an object in the trash is refused
    `in_trash` (exit 6, no write).
- **Trace:** `MATCHES_DECIDED retyped`, `FILL_DECIDED retyped`, `OBJECT_RETYPED`, `RETYPE_SKIPPED`, `BACKFILL_DROPPED`.

### AC-26 · Links that the new type does not fit are kept and offered as widenings, and a retype is listed, undone and read in history *[Amendment 6]*

- **Verified by:** the fixture of AC-25 after its retype (ii), and command tests.
- **Passes when:**
  - (i) The Work's `about` link to the retyped book (Work → Product, which does not admit Publication):
    - its assertion keeps its status, and the Lake value stays;
    - `RETYPE_LINK_OUT_OF_RANGE links=1`;
    - one inbox entry of kind `link_type`, `origin: code`, widens `about` by adding Publication as a range, with one
      instance carrying its quote;
    - a second such link from another note joins that entry;
    - *[Amendment 6, after the reading B-1]* **a later full run keeps the link:** the note's next complete run
      (`process --again`) claims the `about` link again, and the assertion stays `current` with the Lake value in
      place. On the press way, the same complete batch that retypes the book claims the link, and nothing of it is
      withdrawn. A backfill and a fill do the same;
    - `inbox defer` changes nothing of the above;
    - *[Amendment 6, after the reading B-1]* **an accept widens:** after `inbox accept` and the next release, `about`
      admits Publication, and the link is in range with no new assertion;
    - *[Amendment 6, after the reading B-1]* **a reject withdraws, with history:**
      - `inbox reject --entry P --by WHO --basis TEXT` without `--mcp URL --test-lake` is refused `lake_needed` (exit 6),
        and the entry and the assertion are unchanged. The MCP tool `inbox_reject` refuses it the same way and names
        the command *[after round 2 of the reading R2-B1]*;
      - `inbox reject --entry P --mcp URL --test-lake --by WHO --basis TEXT` sets the entry `rejected` and the link
        assertion `withdrawn` (`WITHDRAWN`). The status change is recorded in `asrt_status_changes` with `reason:
        widening_rejected`, `entry` P and `basis` TEXT, and the Lake value is removed in the same run;
      - `history --object ID --json` shows the assertion's status change with that reason;
      - the note's next run gives the link item as `out_of_range` and claims nothing;
      - a later retype makes no new entry for `about`, the range side and Publication;
    - `mentioned_in`, `same_as` and `possibly_same_as` never make an entry.
  - (ii) `retype list --json` gives the row with the object's name and its membership assertion's quote. No event holds
    a name, a quote or a type key.
  - (iii) `retype undo --object ID --by WHO --basis TEXT`:
    - one `set_type` back to Product, and the membership assertion `withdrawn`;
    - the row's undo fields are set, `idx_objects` and `asrt_refs` give `product`, and `RETYPE_UNDONE` is logged;
    - *[Amendment 6, after the reading]* the note's next full run, and a backfill, attach its Publication item to the
      same object as `enriched`: no `set_type`, no new object and no pair, and the Lake type stays Product;
    - *[Amendment 6, after round 2 of the reading R2-S4]* the book's `authored_by` link (Publication → Person) is set
      `withdrawn` by the undo, with `reason: retype_undone`, and its Lake value is gone after the undo. The undo's output
      line gives `links_withdrawn: 1` and the link's class and the Person's name, and `RETYPE_UNDONE` gives
      `links_withdrawn=1` with no name. In the note's
      next run, the held item's `authored_by` item is `out_of_range` in the draft, and nothing is claimed or proposed;
    - a second undo is refused `already_undone`, and an undo after the type was changed in the app is refused
      `type_changed` (both exit 6, no write);
    - an undo without `--by` or `--basis` is refused.
  - (iv) `history --object ID --as-of <today> --json` gives `type_changes` with the row's from, to, run, content ID and
    assertion, and gives the membership assertion with its source.
- **Trace:** `RETYPE_LINK_OUT_OF_RANGE`, `INBOX_DECIDED`, `RETYPE_UNDONE`, `WITHDRAWN`.
- **Note** *[Amendment 6, reading B-1]*. Case (i)'s first lines alone passed while the defect stood; the later-run, press
  and reject lines are what prove answer 1 of the later section.

### AC-27 · Live: the release meets its gold in the scenario's own order, by retyping the books, on both ways *[Amendment 6]*

- **Verified by:** the recorded scenario `apps/graph/scenarios/concept-release.md`, part 1, with real calls on a fresh
  stand of invented data, in its own order *[Amendment 6, reading B-2 and S-4]*:
  1. **The seed.** The note `scenarios/concept-gold/lantern-school.md` and the decoy note
     `scenarios/concept-gold/quiet-ledger.md` run first on the control build (`3.10`). This build
     typed both books Product in the recorded result. The decoy is an invented note about an app named "Quiet Ledger",
     made and sold, with a book-like name. Gold: one Product object; the Implementer writes the note.
     - If that run types fewer than both books Product, an invented claims file that declares the two books as
       Product (`kos-graph enter`) seeds them instead, and the scenario records which seed it used.
  2. **The release.** The stand is copied twice, and the new build is used on both copies. The pack is added and
     accepted, and the preview is read.
     - Copy B (way (b)): `types apply --max-calls N`, the backfill.
     - The other copy (way (a)): `types apply --no-backfill`, then `process --all`, the press.
- **Passes when:**
  - **On each copy:**
    - `asrt_retypes` holds at least 2 rows. A copy with 0 rows is recorded "not exercised", never PASS, and so is
      the criterion;
    - both gold publications are Publication objects with the Lake IDs the seed gave them as Products;
    - `history` of each book shows its type change with its quote;
    - "Quiet Ledger" keeps its Lake ID and stays Product, with 0 rows of `asrt_retypes`. A retype of it is a wrong
      retype and fails the criterion;
    - AC-24's concept and link lines hold. The `about` link of a retyped book is current (item 8) and has a widening
      entry;
    - 0 Task objects, 0 Product objects besides the decoy, 0 duplicates and 0 wrong merges.
  - **On the other copy,** after the press, a second `process --again` of the note keeps the same links current (AC-26, B-1).
  - **The persona line** of AC-24 (40 of 45, 0, 0) is judged by SPEC-069 AC-32's live criterion on the same build
    (duplicate persons 0 in at least 3 of 4 runs, 0 wrong merges). Until AC-32 passes, AC-27 is recorded "held on
    AC-32", not PASS.
  - The release-first order of the same part gives no retype and keeps its 6 of 9 links.
- **Spend:** inside the scenario's stop of USD 0.40. The second copy and the decoy add about USD 0.01.
- **Trace:** `OBJECT_RETYPED`, `RETYPE_LINK_OUT_OF_RANGE`, `BACKFILL_DROPPED`, `RELEASE_APPLIED`.

## Scope of change

- **May change:** `apps/graph/` — `src/kos_graph/` (`store.py` appends the step; `registry.py` composes and checks;
  `cli.py` gains the commands; `fault.py` the values; `log.py` the functions; `extraction/` the passes, prompts, schema,
  draft v3, quotes' anchor, matching on final types, batches with `complete: false`, the range check; a new
  `kos_graph/inbox/` for entries, decisions, the pack, the tools' contract, the preview, the apply, fill and backfill,
  and `kos_graph/mcp_server.py`), `registry/proposals/concept-and-publication.toml`, `tests/` (invented text only),
  `AGENTS.md` (commands, tools, events, faults), the recorded scenario `scenarios/types-through-the-inbox.md` (with the
  guard for every release); the paragraph on `apps/graph` in this module's map.
- **Tests that change with the behaviour:** `tests/test_store.py` (version 4 *[Amendment 1]*, the new tables);
  `tests/test_extraction_run.py` (the shortcut without the registry version; staged by default);
  `tests/test_extraction_cli.py` (`--passes`, `STAGE:FILE`); `tests/test_extraction_model.py` (requests per pass,
  attempts numbered across the run, system lines); `tests/test_staged_run.py` (the `stages_json` shape `{passes, total}`, the old shape still read) *[amendments 25–26, second look]*;
  `tests/test_extraction_draft.py` (version 3 per pass, version 2 kept
  for single, export from both); `tests/test_fault_process.py` (the new values); `tests/test_registry.py`
  (composition); any test that asserts schema version 2 or one request a note for the default `process`. Each such change
  is named in the Implementer's `Deviations:` line when it goes beyond this list.
- **Behaviour that changes:** `process` makes up to three requests a note by default; a new registry version no longer
  re-extracts read notes; proposals reach the inbox.
- **Must not be touched:** `registry/base.toml` (it stays `0.1`: the new types come through the inbox, not the base);
  `model_config.py` and the models file (the passes and the backfill use the same `extract_graph` job); the pipeline,
  its reader and its lock; `apps/search`; the app (`apps/server`, `apps/web`, `packages/`), its MCP tools and their
  inputs; SPEC-070's entry, projection and withdrawal code (their contracts are used as they are); no lock file is added;
  any Lake that is not a stand's.
- **Must keep working:** SPEC-070's criteria; SPEC-069's criteria as amended; the single run exactly; the test-Lake
  guard before any read or write; quotes found by code before anything is written; only the model and provider the
  models file names, under its egress rule for the layer (`DEC-318`, `DEC-341`; SPEC-069 amendment 26, rev 2), with
  `https` to the host of `base_url` only *[amendment 26, rev 2]*, the key only by the models file's
  reference; `pnpm check` and `pnpm test` (nothing of the app changes).
- **The repository's rules:** no machine names, paths or people of this machine in code, docs, tests or commits; the
  pack holds generic definitions only; a commit only on a human's word, after two reviewers and the check.
- *[Amendment 5]* **May change:** `extraction/conceptbar.py` (new), its calls in `extraction/run.py` (after the quotes),
  `inbox/fill.py` (the fill and the preview's simulation) and `inbox/backfill.py` (after the drops); `extraction/draft.py`
  (the export leaves `candidate` out); `extraction/registry_view.py` (Product's line); the pack's Concept definition;
  `tests/test_amendment36.py` (new), `tests/test_amendment29.py` (the block digests), `tests/test_amendment4.py` (its
  concept is one the quote names), `tests/test_inbox_commands.py` (the definition's opening); `AGENTS.md`; the scenario
  `scenarios/concept-release.md` and `scenarios/concept-gold/`. **Must not be touched:** `registry/base.toml`, the
  type-conflict rule of SPEC-096 Amendment (c), the matching policy, the app.
- *[Amendment 6]* **May change:**
  - `inbox/service.py`, the pack and the entries (`narrows`, `origin: code`); `registry.py` (`narrows`,
    `match_compatible`, the composition's check);
  - `extraction/matching.py`, `extraction/index.py`, `inbox/memindex.py` and `inbox/fillpolicy.py` (the compatibility
    test, the `retyped` decision);
  - `inbox/backfill.py` (`_type_conflicts`, the known block's selection and mark) and `inbox/fill.py`;
  - `extraction/prompt.py` and `harness/passes.py` (the backfill's match sentence, the mark in `KNOWN.tsv`);
  - `extraction/batch.py` (the declaration with `retype_from`, the membership claim) and `extraction/draft.py`
    (`retyped`, the export);
  - SPEC-070's code: `claims.py` (`type` with `retype_from`), `enter.py` (identity's retype, the out-of-range links),
    `project.py` (the membership reason), `lake.py` (`LakeWriter.set_type`), `history.py` (`type_changes`) and
    `store.py` (one step: `asrt_retypes`, `inbox_entries.narrows`, `origin` with `code`, and *[after round 2 of the
    reading]* `asrt_status_changes.reason`, `.entry` and `.basis`). *[Amendment 6, reading
    S-7]* `inbox_entries` is created with `CHECK (origin IN ('model','owner','pack'))` (`inbox/types_schema.py`).
    SQLite cannot alter a check, so the step rebuilds the table: it creates the new table, copies the rows, drops the
    old one and renames the new one, in one transaction. `types_schema.py` may change for this;
  - *[Amendment 6, reading S-7]* `harness/inputs.py` (the mark in `KNOWN.tsv`), `inbox/release.py` (`narrows` in
    `entry_json`), `extraction/run.py` (the index after the hand-off, and the reconciliation from the ledger), and
    `inbox/service.py` and `inbox/commands.py` (the reject's withdrawal of item 8, with `--mcp` and `--test-lake`
    for an entry of `origin: code`), `mcp_server.py` (`inbox_reject`'s `lake_needed`);
  - `cli.py` (`retype list`, `retype undo`);
  - the pack file (`narrows`);
  - `tests/test_amendment6_retype.py` (new), the pinned digests in `tests/test_amendment29.py`, and the tests that assert
    `type_conflict` for a Product pick (`tests/test_backfill_type_conflict.py` keeps its cases with packs that carry no
    `narrows`);
  - `AGENTS.md`, the scenario `scenarios/concept-release.md`, and *[Amendment 6, reading S-4]* the decoy note
    `scenarios/concept-gold/quiet-ledger.md` with its gold.

  **Must not be touched:** `registry/base.toml`; the app and its tools; D3 for pairs that are not narrowing pairs; the
  bar; the merge guard, the second look and the owner's and script guards. This departs from Amendment 5's list, as its
  item 13 states.

## Overlap with the note header's specification (another session)

`SPEC-073` changes the note's header and body for new notes (compact version 6) and keeps the compact reader's result
shape. This specification reads the note only through that reader, as SPEC-069 does, and depends on:

- **The seeds** (SPEC-069 step 5): the header's `doc_type` (the recorded meeting, `M-REC`, the content's type), the
  catalog lists `people` and `organizations` (seed mentions), and the reader's `guide` entries: identity `title`, `date`
  and `party` with `role` (the recorded meeting, its participants, the document date that orders `--all`, the fill and
  the backfill), event and requirement `date` (dated seeds), outcome `kind`, `statement`, `actor`, `due`. `SPEC-073`
  keeps these fields in `guide` built from its header items, so the seeds keep working; its new `dates` and `topics` are
  not read here.
- **Quotes, units and anchors**: the reader's `eligible_runs` or `eligible_start`, its `fragments` (`id`, `start`,
  `end`, `anchor`) and `spans` (identity passages). Units stay `fragment:<id>`; the instance's `anchor` is the
  fragment's anchor, which `SPEC-073` keeps (`mdfy-v3-N-fK`, the same rule in its decision on anchors). Generated Brief
  and Outcomes were never eligible text, so their leaving the body changes no quote. *[SPEC-069 amendment 34]* A
  speech note (guide version 5) is read by the pipeline's speech reader instead: its eligible text is the transcript,
  its units are `segment:<n>` (the transcript row holding the quote's start, the byte range in the transcript) and an
  instance's `anchor` is that row's `speech-s<n>`; the staged passes read it as SPEC-069 step 3 gives it and change in
  nothing else, and a speech note whose transcript the models file does not allow ends `skipped`
  `transcripts_not_allowed`, in a staged run and a backfill alike.
- **What to watch**: the module loads the reader from its own working copy; the persona's bar (AC-13) and the articles
  run on notes of the version this working copy writes. Notes of version 6 need `SPEC-073`'s reader in this working copy
  and a run of AC-13 again before the staged passes are taken as default on them. Nothing here writes in `SPEC-073`'s
  working copy.

## Not in this specification

- The cross-script alias and the `--all` order of a note without a document date (the finding of 2026-12-03 on the
  meetings stand): this design does not change how aliases are declared or how notes are ordered; fill and backfill use
  the same order, so that fix will apply to them too. A separate task.
- Type packs chosen by the header and by meaning when roots exceed about 15 (`DEC-339`): only the notice
  `roots_over`.
- The inbox in the Objects tab and the MCP tools on the app's `/mcp` (week 51, through the graph child; DEC-076).
- `types apply` and `process` as MCP tools (week 51, as jobs of the child).
- Moving an object to a new subtype, merging synonyms in the background, moving a type under another parent.
  *[Amendment 6]* A root that a release declares it `narrows` is the one exception: its objects that a claim of the new
  type names are retyped (Amendment 6).
- Using the index's fragment concepts or `SPEC-073`'s `topics` as seeds of proposals.
- The deployed instance run. Product task `T-317` carries that criterion: after this specification's acceptance,
  Concept and Publication pass his inbox on his word and the deployed instance gets the targeted backfill; its evidence keeps
  counts only.

## Open questions for the owner

Each has a default the build uses; the build does not wait. The orchestrator takes them to the owner through the
product session.

- **Answered by the owner on 2026-12-03 (`DEC-339`):** Project, Task and Meeting are pass roots, in the Lake still
  under Work; about 2 requests a note *[Amendment 2]*. The question as it was put: **1. Which of today's types are roots.** Default, as `DEC-339` lists: Person, Organization, Product,
  Work are roots; Project, Task, Meeting and System work are subtypes of Work. Then almost every persona note costs a
  subtypes request (3 a note). Otherwise Project, Task and Meeting could be shown as roots to the passes while the Lake
  keeps them under Work: 2 requests a note, seven roots, and the model chooses among them in one step as it does today.
- [non-blocking] **2. Approval anywhere automatic.** Default: nowhere; on stands the Verifier decides through the same
  commands with `--by` and `--basis`. Otherwise a stand could accept by a count of notes, which `DEC-326` 3.3 allowed
  outside the deployed instance; it would test less of the path he uses.
- **Answered by the owner on 2026-12-03 (`DEC-339`): accepted as is** *[Amendment 2]*. **3. The definitions of Concept and
  Publication and their six links** in the pack table. Default: that text. A change is a change of the pack file before the apply.
- **Answered by the owner on 2026-12-03 (`DEC-339`): widened, as the default says** *[Amendment 2]*. **4. About and Part of
  for concepts.** Default: widen the existing classes (one About and one Part of in
  the app; their expected types stay Product and Project, so a Concept value logs `TYPE_UNEXPECTED` and is entered).
  Otherwise new classes with other names, clean expected types, and two similar properties for a person to tell apart.
- [non-blocking] **5. Cost limits of a backfill.** Default: no fixed limit; every apply shows the preview and needs its
  digest; `--max-calls` refuses above a number given; money is shown only when prices are given, since no price list is
  kept. Otherwise a standing limit per apply in the deployed instance.
- [non-blocking] **6. Which notes a backfill reads.** Default (`DEC-339`): every note for which a type is missing. Otherwise
  only notes where code finds a form of a known instance or of the type's aliases: fewer requests, and a concept named in
  no earlier note is missed.
- **Answered by the owner on 2026-12-03 (`DEC-339`): measure, no bound** *[Amendment 2]*. **7. A bound on seconds a note for
  the staged passes.** Default: measured and reported (AC-14), no
  bound. Otherwise, for example, at most twice the single pass's mean; above it the staged passes would not become the
  default.
- **Answered by the owner on 2026-12-03 (`DEC-339`): "Yes, fits"** *[Amendment 2]*. **8. The bar for new types on the
  invented articles** (AC-12): default at least 5 of 6 concepts, 4 of 5
  publications, 15 of 23 links, 0 wrong merges and 0 duplicates.
- [non-blocking] **9. A backfill and endpoints of old types.** Default: a backfill makes objects of the missing types only;
  a link to a person not yet known is kept in the draft (`endpoint_unknown`) until a full run of that note. Otherwise the
  backfill may make objects of any type as link endpoints, with a risk of duplicates the matching then has to catch.
- [non-blocking] **10. A new subtype and objects already written.** Default: a known object keeps its type; a new
  subtype applies to objects found after it, and subtype-level instances already written are not filled. Otherwise a
  membership assertion "is a <subtype>" could be written for known objects (kept in history; the app cannot yet add a
  second type to an object).
- [non-blocking] **11. Deferred entries shown to the model.** Default: yes, as proposed earlier (at most 40 entries),
  so instances keep gathering under one name. Otherwise deferred entries are hidden from the model, and new proposals of
  the same kind may come under other names.

## Amendment 1 (2026-12-03, after the injected acceptance)

The injected acceptance of slices 1 to 6 found two contradictions and two open readings in this text (its findings
D-2, F-1, F-2, F-4). The lines changed in place carry the mark *[Amendment 1]*: "Words" (the word **unread**),
"The store" (`reg_coverage`), "Proposals reach the inbox" rule 1 and the paragraph on forms, "The targeted backfill"
(`new_types` and "What it writes"), AC-6, AC-8 and AC-11. The code is changed by a later Implementer, after the
real-stand acceptance now running on the same code; until then the code follows the text before this amendment.
The acceptance's D-1 and D-3 are defects of the code against the text and change no line here. After the reading of
this amendment (blocking B-1 and B-2, non-blocking N-1 to N-6) these lines changed too, with the same mark: the store's
heading and its read-only paragraph, the `do_not_propose` rendering, "Which notes" (old or read), the SPEC-069 and
SPEC-070 amendment lines on the store's version, AC-1 (steps 3 and 4), AC-12's clause on article A, AC-17, the tests'
line, and items 1 to 3 below.

1. **The link rule of a backfill (D-2).** Lines 722–724 and 741–742 said "a type new for this note"; a type stays new
   for ever (its `since` is above the note's version), so a second release's backfill showed and could write the link
   classes of the first release again, against AC-11. One rule now serves both places, by coverage:
   - A type new for a note is **unread** for it while no backfill run of that note (the same note content ID) has read
     for it: it has no coverage row, or only a row of how `draft`.
   - A backfill run shows every missing link class, and every link class not made by code whose subject or object
     types hold an object type unread for the note; it writes a link only when its class is missing for the note or
     one of its endpoints is of an object type unread for it.
   - At `done` the run writes a row of how `backfill` for each missing type, and sets to `backfill` the `draft` row of
     each unread object type whose classes it showed, with that row's `run` and `release` set to this run and the
     release it read at. *[Amendment 1]*
   - An unread object type that no link class touches (a subtype with no class of its own) is never shown and so stays
     unread; this is harmless: it brings no class into a block and admits no link. *[Amendment 1]*
   So a note whose first release's types were covered by its draft still gets, in its first backfill, the links
   touching them (article A's About, Part of and Cites), and a later release's backfill shows only the classes
   touching its own types. ~~A note that the first release covered by its draft alone and never backfilled keeps those
   types unread until a backfill reads it.~~ *[Superseded by Amendment 2, item 4: a type of an earlier release is never
   unread again.]*
2. **The proposal stem key (F-1).** Amendment 21's stem cuts one suffix from a closed list that mixes Russian and
   Kazakh endings and needs 3 letters left, so a singular and its plural part (`Ритуал` → `риту`, `ритуалы` →
   `ритуал`; `Метод` → `метод`, `методы` → `мето`; `Труды` → `тру`). For proposals only, the **proposal stem key** is:
   - normalise as SPEC-069 does (amendment 7), split into words, drop amendment 21's stop words;
   - in each removal below, the ending removed is the longest of its list that leaves at least 3 letters (a shorter one
     is tried when a longer one would leave fewer), and each removal happens at most once;
   - a word holding a Kazakh letter (`ә ғ қ ң ө ұ ү һ і`) is Kazakh: remove a case ending among `ның нің дың дің тың
     тің дан ден тан тен нан нен ға ге қа ке да де та те ды ді ты ті ны ні`, then a plural ending among `лар лер дар
     дер тар тер`;
   - another Cyrillic word is Russian: remove an ending among `иями ями ами иях ах ях ией ием ий ия ии ие ью ья ье ьи
     ей ой ом ем ам ям ов ев ых их ым им ый ая яя ое ее ую юю ые а я о е и ы у ю ь й`;
   - a Latin word is English: `ies` → `y`; else `es` removed after `s`, `x`, `z`, `ch`, `sh`; else a final `s` removed
     when the word does not end in `ss`;
   - digits and other scripts are kept as they are; the key is the stems sorted, without repeats, joined by one
     space, as amendment 21's stems are. *[Amendment 1]*
   It joins `Ритуал`/`ритуалы` (`ритуал`), `Метод`/`методы` (`метод`), `Труд`/`Труды` (`труд`), `Привычка`/`привычки`/
   `ПРИВЫЧКУ` (`привычк`), `Понятие`/`понятия` (`понят`), `Concept`/`Concepts`, `Theory`/`Theories`, `Class`/`Classes`,
   and keeps apart words that differ before their ending (`метод`/`метр`, `труд`/`труба`). Two words that differ only
   in their ending can meet (`место`, `месть` → `мест`); the owner sees the forms on the card and can reopen or merge.
   Known gaps, accepted: a genitive plural with a fleeting vowel (`Привычек` → `привычек`, not `привычк`), adjective
   case endings outside the list (`медленного` → `медленног`), a Kazakh plural with no Kazakh-only letter read as
   Russian (`балалар`), and English words such as `analysis`/`analyses`; the owner merges such entries on the card. *[Amendment 1]*
   Amendment 21's stems for object candidates (SPEC-069 steps 7 and 11) do not change. The Latin key keeps its rule on
   a final `s`, so a Latin plural still meets a Cyrillic entry through the Latin key (`Rituals` and `Ритуал` both give
   `ritual`), as before; step 4 recomputes stem keys only, so stored and new Latin keys agree. *[Amendment 1]* **Keys that change:** the stem
   keys stored in `inbox_entries` and `inbox_forms`. A migration step `0004_proposal_stem_keys` (version 4) recomputes
   them from the stored names and forms; nothing else changes. Entries that now share a key stay separate (none is
   merged by code); a later proposal with that key joins the one with the lowest entry ID.
3. **A suppressed proposal's form (F-2).** It is added to the rejected entry's forms, as the line on forms now says, so
   the "Do not propose" line names the variants the model used; that line shows the entry's name and at most 4 other
   forms, the latest first by the run that added them (UUIDv7, so ordered by time). *[Amendment 1]* The code adds forms only for `new` and `joined` today; the Implementer adds `suppressed`.
4. **A new subtype that names a known object of a sibling subtype (F-4).** Recommended and now written: `unsure` (a new
   object of the new subtype with a `possibly_same_as` to the known one), as SPEC-069 amendment 2 decides a pick of
   another type in a full run; a wrong merge costs more than a duplicate (`DEC-322`), and a sibling type says the model
   saw another kind of thing. A known object of the root itself is enriched and keeps its type, as before. This is
   what the code does today.

## Amendment 2 (2026-12-03, after the real acceptance)

The real-stand acceptance of slice 7 was not accepted: about half of the staged runs ended `not_done` (its D-1, D-2),
two points of AC-10 and AC-11 failed (D-3, D-4), and the owner answered four of the open questions (`DEC-339`, "The
owner's answers for the build"). The lines changed in place carry the mark *[Amendment 2]*: "Words" (pass root, hidden
subtype, `system_work` made by code, unread), `registry show`, the roots and candidates blocks, type resolution,
code's subtype decisions, 8S, step 9, the proposals' keys (S-3), step 11 (the owner's guard), the fill's links, similar
types, `inbox add`, the refusals and log tables, the SPEC-069 amendment lines on steps 7, 11 and AC-5, the slice
table, AC-1, AC-3, AC-4 (rewritten), AC-11, AC-13, AC-14 and the owner's questions 1, 3, 4, 7, 8 (answered). The code is
changed by a later Implementer; AC-3, AC-4, AC-10, AC-11 and AC-13 are run again on real calls after it.

1. **The owner's roots.** The roots pass shows the **pass roots**: every root and, under Work, Project, Task and
   Meeting, as the measured t1 showed them; in the Lake they stay under Work. A subtypes pass runs only for a pass root
   with **hidden subtypes** (an extractable subtype under it that is not a pass root). System work is made by code in
   staged runs and backfills (its objects are the module's own runs, `DEC-324`): it is not shown, and an item typed so
   is kept `reserved_type`. With the base registry and the first release no subtypes pass runs, so a staged run makes 2
   requests (roots, links), plus at most one schema retry each. A subtype accepted later under Work (AC-4's Milestone)
   brings the subtypes pass back for Work items, with the whole subtree shown. A model proposal of a subtype now comes
   only from a subtypes pass; a root proposal may still be accepted with `--parent work`.
2. **References by name and one item dropped (D-1).** In the subtypes, links and backfill passes, a reference given as
   the name of exactly one listed object (after SPEC-069's normalisation) resolves to its label; an unknown or
   ambiguous reference drops that item only (and the dates about it), kept in the draft with `unknown_reference`. An
   object of the subtypes pass that ends with no `subtype` item keeps its pass root's type (`kept`), so
   `subtype_missing` is gone. This is safe: a dropped link makes no claim, and an object kept at its pass root is what
   a full run of t1 would have typed when unsure. A refused answer's retry carries the reason, its path and the value
   given, in one appended user message of fixed text (step 9); the single run keeps SPEC-069's retry, so its
   measurement is unchanged.
3. **The `<root> (<subtype>)` form (D-2).** Both: the candidates block now names only the object's own type (it no
   longer shows the form), and type resolution still accepts `<X> (<Y>)` as `<Y>`, since the model may also write it
   from habit or from an older note's block.
4. **D-4.** Amendment 1's unread rule was meant to cover it, but the real run shows it does not alone: article A had no
   backfill in release 1 (its draft held instances of all six types), so its Concept and Publication stayed unread and
   release 2's backfill would read their classes again and write the same facts with other valid times (the
   acceptance's two `published_by` assertions, keys `a1:dd1201…` and `a1:c3e6ef…`). The word **unread** is narrowed:
   a missing type, or a type born in the latest applied release that has only a `draft` row. A type of an earlier
   release is never unread again. The real AC-11 now checks: release 2's `new_types` blocks name Place and only the
   classes touching Place, article A's block included, and no link of a class touching no Place object is written by
   those runs (`reg_coverage` and the runs' claims read back).
5. **D-3** is a code defect against the text; the fill's line on links now also says outright that an entry merged
   into a widen entry fills the widened class.
6. **N-1:** `inbox add` by options joins an open entry with the same name or form, as a pack does (it never makes a
   second open entry of one name).
7. **N-2:** for a key born in a release, `REGISTRY_REFUSED` carries `release` and `entry`, never the key.
8. **N-3:** the similar types leave out system types and types made by code.
9. **N-4:** `registry show` gives each class's `since` and each widening's own `since`.
10. **N-5, the owner's guard.** A model pick of `K-0000` is taken only for a form of the owner (normalised, Latin or
    stem match) or a first-person word of a closed list; otherwise the item is decided as if new (a single rule hit
    enriches that object) and, with no rule hit, made a new object with a `possibly_same_as` to the owner. Weighed
    against `DEC-322`: a wrong merge into the owner attaches another person's facts to him, which nothing undoes, while
    a duplicate with a pair is visible and can be merged. *Corrected after the reading:* the guard does not make the
    duplicate count safe by itself: a pick of the owner for another known person reached only by near candidates now
    makes a duplicate of that person (with a pair), the trade `DEC-322` prefers. The real case behind the finding was
    not a pick but the alias "я" given to a correctly matched person; the rule that the owner's forms are never
    another object's aliases (step 11) now removes such aliases from the stored and exported draft, counted. It applies
    to every note run, the single run included, which raises the single run's extractor version to `2.1`. *[Amendment 2, reading]*
11. **S-1:** AC-1's step-4 case proposes `ритуалов` and its rejected entry shares no key. **S-2:** forms of one run are
    ordered by their row, a form with no run is the oldest. **S-3:** the slice table and the proposals' keys line.
12. **AC-13** is run again in full, with the same harness (full runs only), after the build: three scored passes, 17
    runs `done` each, at least 40 of 45, 0 wrong merges, 0 duplicate persons.
13. **After the reading of Amendment 2** (B-1, N-A1 to N-A8), with the mark *[Amendment 2, reading]*: the retry's
    `<where>` is `$` for a whole-answer reason (step 9); `unknown_type` drops one item in every pass; references by name
    count objects after `same as`; the `<X> (<Y>)` form is accepted by every object `type`; the subtree block uses the
    roots block's Work line and names no type made by code; the owner's forms are removed from other objects' aliases;
    the single run's extractor version is `2.1` and the staged run's `3.1`; "the latest applied release" is the release
    a backfill run belongs to; `REGISTRY_REFUSED`'s `entry` for a code widening; Amendment 1's last sentence of item 1
    is marked superseded.

## Amendment 3 (2026-12-03, after round 2)

Round 2 accepted the injected halves; the two persona passes that completed on real calls held the bar (17/17 done,
40/45 and 42/45, 0 wrong merges, 0 duplicate persons, 0 subtypes requests); the rest stopped when the account's
credit ran out. The lines changed in place carry *[Amendment 3]*: step 11 (the guard, the alias rule's wording, rule
hits across a subtree), the extractor versions, item 7 of the registry (`types preview --registry`), the exit codes,
faults and log tables, AC-17 and the new AC-18.

1. **R2-F1, the guard.** A pick of `K-0000` is taken by (a) the item's name (an owner form, a stem match or a
   first-person word), or (b) an alias that is an owner form and not a first-person word, when the name has no rule hit
   on another known object. A first-person alias alone never admits it, so `Сауле Ким` with the alias `я` becomes
   unsure (new, with a pair to the owner) and her `я` is then dropped from her aliases by the alias rule.
2. **R2-F2, a Work item named like a known Task.** Chosen: the rule layer counts compatible types (the item's type, its
   ancestors and descendants) in a staged run, so it enriches as before. Weighed against `DEC-322`: a rule hit is an
   equal normalised or Latin key within one subtree, the same evidence round 1's subtype rule and the fill already
   trusted, and two such hits still make it unsure; siblings (Project and Task) stay apart, so no merge across kinds of
   work is added. The single run is unchanged here (it shows every type in one request).
3. **N-R1:** the alias rule applies to every item not matched to the owner.
4. **N-R2, no credit:** a 429 with error type `insufficient_quota`, or code `insufficient_quota`, `billing_hard_limit_reached` or `credit_balance_exhausted` *[Amendment 3, live answer]*, is `quota_exhausted`: no
   retry, the batch stops at once, exit 8, event `MODEL_QUOTA_EXHAUSTED`, a plain message on standard error; fault
   `quota_at:<n>` and AC-18 check it with injected answers.
5. **R2-O1:** `types preview --registry FILE… | --registry-none` computes with the given set without recording it, and
   `types apply` with the same set records it and matches the digest; `schema ensure` is no longer needed first.
6. The single run's extractor version becomes `2.2` and the staged run's `3.2`, so each note is read once more by the
   shortcut after the build.
7. **After the reading of Amendment 3** (mark *[Amendment 3, reading]*): AC-18 uses `quota_at:3`; the no-credit
   sentence is the `message` of `MODEL_QUOTA_EXHAUSTED`, with no free stderr line; the preview's signature names
   `--registry`, and the MCP tool previews the recorded set; "matched to the owner" includes the rule layer; rule (b)'s
   hits are counted over compatible types; the reverse case of the rule layer is stated; the owner records his short
   forms.

## Amendment 4 (2026-12-03, after the real round 3)

The real round 3 on `openai/gpt-6.1-terra` through OpenRouter held the persona bar (42 of 45, 0, 0, twice) and found two
defects; AC-12 (links 11 of 23, one duplicate) and AC-11 (the same duplicate) failed. The lines changed carry
*[Amendment 4]*: the inbox's merge row, the paragraph after the status table, the refusals, the `inbox_merge` tool,
the preview's `from_draft` and `tokens_out`, the fill's coverage rows, "Which notes", the backfill's `known` block,
AC-12's re-check paragraph and the new AC-20. Persona matching (SPEC-069 step 7 and amendment 21) is not changed, so the
persona bar needs no rerun.

1. **R3-D1, an inverted link entry.** A note is covered for a link class only by links its fill wrote in range; an
   instance left `out_of_range` gives no coverage, so the backfill reads the note for that class. `inbox merge
   --inverse` (command and tool) merges a link entry whose instances run opposite to a class: no alias is added, its
   instances are filled with swapped endpoints through the range check, later proposals of its forms resolve swapped,
   and it is refused `inverse_not_link` or `inverse_does_not_fit` otherwise. The status table's `merge` column applies.
2. **R3-D2, a duplicate from an inflected adjective.** The object stems stay as they are. A backfill's `known` block
   now lists every index object of the types its request concerns (the missing object types and the types its shown
   link classes touch), stem and in-text hits first, up to 60 lines; past the limit objects are cut and counted
   (`known_cut`), and only amendment 21's after-call stem rule covers them.
3. **The preview's backfill output** is estimated from backfill answers when there are some, and named an upper bound
   otherwise (round 3: $0.236 estimated against $0.092 spent).
4. **Enrich's cost** is not recorded by the pipeline, which is outside this module; a round's total is this module's
   recorded cost plus an estimate for Enrich.
5. **The re-check:** articles A and B on a fresh stand, about $0.15 (AC-12's paragraph).
6. **After the reading of Amendment 4** (mark *[Amendment 4, reading]*): a fill covers a link class only when it wrote a
   link of it in range and left none of its instances `out_of_range` ("wrote" = recorded or unchanged); AC-9 and AC-11's
   backfill sets follow that rule, and AC-12's sentence is about object types; AC-20 uses "Wrote" and "Coined" and an
   entry joined by a pack keeps its direction; `--inverse` targets registry link classes only, with the fit rules for
   endpoints; the `known` block lists the missing types' objects first; `links_inverse` counts in-range swaps and the
   digest carries the flag; `known_cut` is computed at selection; the re-check expects A's lost links from its backfill,
   not from `--inverse`.

## Amendment 5 (2026-12-10, Concept released as the owner decided)

**Status: ready** (2026-12-10: read by a Verifier, CHANGES for B-1 and B-2, corrected in round 3 and confirmed on its corrected lines and tests by the same Verifier; draft before); the rest of the specification stays `ready`.

Product decision `DEC-384` ("Concept decided after the research") gives the owner's three answers: one Concept root now
(Term and Teaching may come later as subtypes through his inbox; names follow SKOS, one main name and aliases per
language and script); a Concept is written only when the text names it as a term and either explains it in a quoted
sentence or uses it as a term in two or more units, checked by code, and common words, calls to the reader and section
themes are not concepts; the whole pack is released with Publication. This amendment is SPEC-074's, not SPEC-069's,
because the pack, the inbox, the release, the fill, the backfill and the Concept gold are this specification's; SPEC-069
amendment 36 records the one line it changes there (Product) and points here. The lines changed carry *[Amendment 5]*:
the first types' table and the paragraph after it, the items kept in the draft, the log table, AC-21 to AC-24 and the
scope of change.

1. **The definition.** The pack's Concept takes `DEC-384`'s wording with "teaching or doctrine" and the bar in one
   sentence (the table). Its aliases stay as they were; Term and Teaching are not added, so that they stay free as the
   owner's later subtypes.
2. **The bar in code** (`extraction/conceptbar.py`, the paragraph after the table). Condition (a) rests on the quote
   check and the defining position; condition (b) counts only the units that use the term as a term by its form (the
   paragraph after the table) *[Amendment 5, round 3]*. An item that meets neither is a `candidate`. Measured offline on
   the gold: 6 of 6 concepts pass, and none of its three common words (in every sentence that holds them), three calls
   and two themes does. Known limits: a term explained in the middle of a sentence without punctuation passes only by
   (b); a common word that opens a sentence with three more words passes (a); a capitalised proper name (a town, a
   person) passes (b), so keeping names out rests on the definition; in a language that capitalises every noun, (b)
   counts every noun; an English plural is another key ("quietworks" is not "quietwork").
3. **Product** leaves out ideas, teachings, principles and terms (SPEC-069 amendment 36). Objects already typed Product
   keep their type until their note is read again (`DEC-384`, scope).
4. **The BORO reading, a stated departure.** In the app's ontology a Lake object is a sign that stands for something; a
   Concept object is a sign whose referent is usually a class (for a teaching, a body of propositions). We type the
   record, as Product already does, and do not model the referent's category. This departs from the app's design of
   reading a resource's concepts as types of their own. *Purpose:* types need the owner's approval one by one (`DEC-339`),
   cannot be extracted at a book's scale, and the app keeps no class of classes (`DEC-326`). *Way back:* if the app later
   builds resource spaces, a Concept object maps one to one onto a type of that space by its key.
5. **The versions.** The rise of SPEC-069 amendment 35 (`2.11`, `3.11`, `3.11.5`) carries this amendment too: Product's
   line changes the blocks a model is shown, so it needs a rise, and one rise suffices while amendments 35 and 36 and this
   one are committed together, before any run under `3.11`. If amendment 35 is committed alone first, this amendment
   raises to `2.12`, `3.12` and `3.12.5`. The block digests pinned in `tests/test_amendment29.py` are pinned again.
6. **The release** follows the scenario `apps/graph/scenarios/concept-release.md`, part 2 *[Amendment 5, round 3]*:
   `inbox add --from` the pack, `inbox accept` of the eight entries on the owner's word, then `types preview` with
   prices. The owner is shown two costs before any apply (`DEC-384`): the backfill's (the preview's calls and cost) and the
   press's (the notes not yet run under `3.11` times the instance's recorded mean cost of a full note run). The rise
   of item 5 makes the next press read every note once in any case, so **where the notes have not run under `3.11`**,
   `types apply --no-backfill` writes the release and the fill (no call), and the press then reads each note once with
   the new types; a backfill there would read every note twice. **Where they already ran under `3.11`**, `types apply
   --max-calls N` runs the backfill.
7. **Terms already written as Product** *[Amendment 5, round 3]*. *[Amendment 6]* This item is superseded for a release
   whose entry `narrows` Product: a claim of the new type retypes the Product object in place, and D3 does not drop it
   (Amendment 6, items 3 and 4). It still holds for a release with no `narrows`. Nothing retypes an object by itself. A full run (the
   press, or `process --again`) makes such a term a new Concept: `unsure` with a `possibly_same_as` link to the Product
   object when the model picks that object, else with no pair, since code matches only within compatible types and
   Concept and Product are separate roots; a fill's Concept is the same. In a backfill, SPEC-096 Amendment (c) drops a
   Concept item that names a known Product object as `type_conflict`: no Concept and no pair, and the Product object
   stays. That rule is kept (it prevents a second object of one thing); those notes are named by `BACKFILL_DROPPED
   type_conflict` and the drafts' dropped items, and may be run again with `process --again` on the owner's word, one
   full note run each. Either way the owner reviews the Product objects of the notes that gained Concepts (on the
   backfill way, those the drop list names) and trashes in the app those that are terms.
8. **AC-12** is not run again for this amendment: the bar acts only on Concept items, and AC-24 is the owner's measure
   for the release (open question below).

## Amendment 6 (2026-12-10, a release that narrows a type retypes the objects its claims name)

**Status: ready (read 2026-12-10, READING.md round 4)** (draft before; read in four rounds by one Verifier, the reading kept with the session's notes). The rest of the specification stays `ready`.

Product decision `DEC-384`, its section "Retype and empty objects", records the owner's four answers of 2026-12-10.
This amendment carries answer 1 (retype by rule, with a list and an undo, shipped with the types) and answer 4 (links
that do not fit are kept, logged and offered as widenings). SPEC-069 amendment 37 carries answer 2 (empty objects go to
the trash) and answer 3 (Product leaves out written works). *[Amendment 6, after the reading]* The section "Retype details
and duplicate persons (2026-12-10, later)" of `DEC-384` records the owner's answers to the reading's open points: a link
that does not fit stays until he decides on its widening (item 8), and an undo fixes the type (items 3 and 9). The
reading is kept with the session's notes; the findings it names are marked "reading" below. The options memo and its check are kept outside the
repository with the session's notes. The lines this amendment changes elsewhere in this text carry *[Amendment 6]*.

**What was found.** AC-24's live run used invented data and the scenario's own order: the note first, then the
release.
- The note's full run, before the release, typed both books Product.
- The backfill gave one book as Publication. SPEC-096 Amendment (c), D3, dropped it as `type_conflict`.
- The backfill never gave the other book. The backfill prompt's match sentence tells the model never to give a known
  object of another type as an object of a new type.
- Links fell to 2 of 9. In the other order, release first, both books became Publication and 6 of 9 links were written.
- A full run, the press, does not drop such an item. It duplicates the object. A pick of a known object of another root
  is `unsure` and gets a new object (`matching.decide`). A `match: new` with the known object's exact name finds no rule
  hit, because `rule_hits` looks only within compatible types. So the item becomes a new object, while the old Product
  object loses its assertions to withdrawal and stays.
- The module has no write that changes a type. The app's MCP has `set_type`, which keeps the object's values, and the
  Lake keeps the change in its history.

1. **A narrowing in the pack.** An `object_type` entry of level `root` may carry `narrows = [KEY, ...]`. Each key names a
   root type of the composed registry whose objects the new type may take.
   - The pack's Concept and Publication each carry `narrows = ["product"]`.
   - Each key must be a root that the model extracts. It may not be the entry's own key, a subtype, or a type made by
     code. Otherwise `inbox add` refuses the entry `narrows_invalid` (`INBOX_REFUSED`), and the composition refuses it
     with `REGISTRY_REFUSED` and the same reason.
   - Only an entry added by `inbox add` (from a pack or by the owner) can carry the field. A model's proposal never
     does.
   - The store keeps it in a new column of `inbox_entries`, `narrows` (a JSON list or null), and the release keeps it in
     the entry's `entry_json`.
   - `inbox list` and `types preview` show it, and `inbox accept` takes it as it stands.
   - The composed registry answers `narrows(T)`. A registry with no narrowing behaves exactly as before.
2. **Matching across a narrowing.** One predicate decides whether an item of type T may join a known object K:
   `registry.match_compatible(T, K)`. It is true in any of three cases:
   - `compatible(T, K's type)`, as today;
   - K's root is a key of `narrows(T)` (a *narrowing pair*);
   - K was retyped from a type compatible with T, by a row of `asrt_retypes` that is not undone (item 7);
   - *[Amendment 6, after the reading]* K's retype to a type compatible with T was undone (a row with its undo fields
     set): the item joins K with K's type kept (item 3).

   It replaces `compatible` wherever matching asks whether an item may join a known object:
   - `matching.rule_hits` (also on the single route's same-type lookup), `matching._compatible` and `_cut_matches`;
   - amendment 29's shared-word rule (`index.shares`, `MemIndex.compatible`);
   - `inbox/fillpolicy.py`;
   - the selection of the backfill's known block (Amendment 4: index objects of a compatible type).

   A link's range check keeps `compatible`: a narrowing pair widens no link class. Every layer is otherwise unchanged:
   - only a strong rule hit enriches;
   - a pick passes the merge guard and the second look (SPEC-069 amendments 28 and 29), and the owner's guard and the
     script guard;
   - a hit through hint forms alone is asked;
   - two or more hits make an `unsure` object with its pairs.
3. **The decision `retyped`.** An object item of type T whose decision would be `enriched` on a known object K of a type
   that T narrows is decided `retyped`. It enriches K as an enriched item does (aliases, links, values and dates), and K
   takes type T.
   - **When code decides it as before.** Code decides as if K's type were not compatible (a full run's pick is
     `unsure`, and D3 drops a backfill's item) when either of these holds:
     - K is the owner;
     - K was made by code (content, meeting recording, system work, assertion).
   - **An undo fixes the type** *[Amendment 6, after the reading; `DEC-384`, answer 2 of the later section]*. When K has
     a row of `asrt_retypes` that is undone, the item is decided `enriched` on K, and K keeps its type:
     - no `set_type` and no membership claim of T;
     - no second object and no pair;
     - the draft item records `retype_held: undone`.

     A later claim of T thus attaches to the object the owner returned to its old type.
   - **An `unsure` item never retypes.** It makes a T object with its pairs, as today.
   - **The bar first.** Concept's bar (Amendment 5) runs before matching, so a Concept below the bar is a `candidate`
     and retypes nothing.
   - **The draft.** It keeps `decision: retyped` with `object_id` K and `retyped_from` (K's type before). The draft's
     version is unchanged, and `export_v1` gives a `retyped` item as it gives an `enriched` one.
4. **D3 is narrowed.** In a backfill, `_type_conflicts` (`inbox/backfill.py`) no longer treats a pick or a strong hit
   on a known object of a root that T narrows as another root's, so such an item goes on to the policy. Every other
   cross-root pick or hit is still dropped `type_conflict`. This changes SPEC-096 Amendment (c), D3, for narrowing pairs
   only; the orchestrator marks that text.
5. **The prompts.**
   - **The sentence.** In the backfill prompt's match paragraph (`extraction/prompt.py`, which the Harness backfill takes
     through `harness/passes.py` `BACKFILL_MATCH`), the last sentence becomes:

     `Never give an object the known list holds under another type (not a new type and not the parent of one) as an
     object of a new type; name it by its label only in a link. The one exception is a known object whose line says
     "may be" a new type: when the text shows it is one, give it as an object of that type, with its label as "match".`

   - **The mark.** The backfill's known block, and `KNOWN.tsv` on the Harness route, add one mark to the line or row of
     each known object of a type that a type of the request narrows: `may be: <names>`, the names of the requested
     types that narrow it.
   - **Full runs.** Their prompts do not change: a full run reaches K through item 2, by a strong rule hit on K's exact
     name or by a model's pick.
6. **Writing.**
   - **The batch.**
     - A `retyped` item declares `{lake_id: K, type: T, retype_from: OLD, aliases}`, OLD being K's type as the store
       holds it.
     - It claims T's membership with the item's passage:
       `{origin: "model", subject: {lake_id: K}, relation: T, unit, byte_range, quote}`.
     - An item decided `enriched` on an object that a run of the same file retyped to T (a row not undone) claims
       the same membership, so the note's next run makes the same assertion key again and writes nothing (AC-12).
   - **SPEC-070's claim format.** A `lake_id` declaration may carry `type` and `retype_from` together. One without the
     other is refused `bad_shape`, and a `type` the registry does not hold is refused `unknown_type`. The orchestrator
     marks SPEC-070's "Objects" bullet.
   - **Entry, step 1 (identity).** Before the aliases, `enter` reads K once (`get_object`):
     - **K's types are exactly OLD's Lake type.** One `set_type` write gives K the Lake type of T. Then:
       - `asrt_refs.type_key` becomes T where K has a ref;
       - a row is appended to `asrt_retypes`;
       - `OBJECT_RETYPED` is logged.
     - **K already has T.** Nothing is written.
     - **Any other type** (the owner or another writer changed it):
       - no write, and `RETYPE_SKIPPED reason=type_changed`;
       - the declaration's aliases are still added, and its claims still entered.
     - **K in the trash by code** (a row of SPEC-069 amendment 37's `asrt_emptied` not restored) *[Amendment 6,
       reading S-2]*. The restore comes first, then the retype above. The order for one declaration is: restore, then
       retype, then amendment 35's guarded rename, then the aliases.
     - **K not found, or in the trash by another hand.** As today (`object_not_found`).
   - **The index** *[Amendment 6, reading S-3]*. The hand-off reports each object retyped and each one found already of
     type T, and the run sets `idx_objects.type_key` of both. Each run also reconciles the index from the ledger before
     its first match. A row not undone sets `to_type`, an undone row sets `from_type`, and the row taken is the latest
     for the object. So a crash between the entry and the hand-off leaves the index right at the next run.
   - **A known limit** *[Amendment 6, reading N-1]*. `enter` reads K and then calls `set_type`, which replaces every type
     and takes no expected type. An owner's change in the app between the two calls, a gap of milliseconds, is
     overwritten. `retype undo` has the same gap. The app's tool is not changed for this.
   - **The tool.** `LakeWriter` gains `set_type`; the app's tool is used as it is.
   - **The membership projection.** It stays unwritten. SPEC-070's `PROJECTION_SKIPPED` reason for a membership becomes
     `type_set_by_identity`, since the type is written only by the retype above.
7. **History.** Each retype leaves three records, each with its source:
   - **The Lake's `set_type` event**, with its time and the client `kos-graph/<run ID>`.
   - **The membership assertion of T**, with its quote, content, epoch, unit, byte range, Run and Recorded on.
     `history --object K` shows it under T.
   - **`asrt_retypes`**, append-only, added by a store step. Its columns are `retype_id`, `lake_marker`, `lake_id`,
     `from_type`, `to_type`, `release` (the release whose entry gave the narrowing), `entry`, `run`, `content_id`,
     `assertion_key`, `decided_by` (`rule`), `at`, and the undo fields `undone_at`, `undone_by`, `undone_basis`,
     `undo_run`. The undo fields are set once, and nothing else in a row is ever changed.

   `history --json` gains `type_changes: [{from, to, at, run, content_id, assertion, decided_by, undone_at}]` from the
   ledger.
8. **Links that do not fit the new type are kept.** After a retype, a current link assertion fits no longer when K is
   its subject and no subject type of its class is compatible with T, or K is its object and no object type is.
   - **Nothing is removed.** The assertion keeps its status, and the projected value stays (the Lake checks no range).
   - **The log.** `RETYPE_LINK_OUT_OF_RANGE` counts these links for K.
   - **The widening proposal.** For each such class and side, code proposes in the inbox one entry of kind
     `link_type`:
     - it `widens` the class by adding T to that side, with `origin: code` (the `origin` check of `inbox_entries`
       gains `code`) and the class's definition;
     - its instances are those assertions, each with its quote and content;
     - an open entry with the same class, side and type is joined, with one more instance;
     - one that the owner rejected is not proposed again for that class, side and type.
   - **Classes code widens itself** *[Amendment 6, reading N-6]*. `mentioned_in`, `same_as` and `possibly_same_as`
     are widened by code for each new root (`inbox/release.py`), so they never reach this rule.
   - **Later runs keep claiming the link** *[Amendment 6, after the reading B-1; `DEC-384`, answer 1 of the later
     section]*. This covers a full run, the press, a backfill and a fill. A link item is claimed although its class
     does not admit T on its side when all of these hold:
     - its endpoint on that side is K, retyped by a row of `asrt_retypes` that is not undone, or an item of the same
       answer decided `retyped`;
     - the class admits the endpoint's former type (the row's `from_type`, or the item's `retyped_from`) on that side;
     - the widening for that class, side and T is not rejected: it is open, deferred, or proposed by this run.

     Such a link is claimed as it would be in range. Its instance joins the widening entry, or proposes it, and it is
     counted in `RETYPE_LINK_OUT_OF_RANGE`. So the complete batch that retypes K (the press) and every later complete
     batch of the note keep the link current, and withdrawal never removes it while the owner has not decided. Every
     other link item whose endpoint is K is range-checked against T, as every link item is (`out_of_range`, kept in the
     draft).
   - **The owner's decision.** He accepts, defers or rejects the entry as any other.
     - **Accept.** The next release widens the class. The links stay, and from then on they are in range.
     - **Defer.** Nothing changes: the links stay and are claimed.
     - **Reject** *[Amendment 6, after round 2 of the reading R2-B1]*. The withdrawal happens at once, with history.
       - **The command.** `inbox reject` of an entry of `origin: code` needs `--mcp URL --test-lake` and passes the
         test-Lake guard and the store's lock, as `enter` does. Without them it is refused `lake_needed` (exit 6), and
         nothing is written, the entry's status included. The inbox's MCP tool `inbox_reject` refuses such an entry
         `lake_needed` and names the command. Every other entry is rejected as before, with no Lake.
       - **The write.** In one run, the command does three things:
         - it sets the entry `rejected`;
         - it sets each current link assertion of the entry's instances `withdrawn`, a status write in the Lake
           (`WITHDRAWN`);
         - it brings those groups' projection up to date (SPEC-070 step 4), so the Lake value is removed in the same
           run.
       - **The history.** Each status change is recorded in `asrt_status_changes` with `reason: widening_rejected`,
         `entry` and `basis`. These three columns are new, added by this amendment's store step, and null for every
         other change. `history` shows each assertion with its status change and that reason.
       - **Later runs.** Later link items of that class, side and T are `out_of_range` and are not claimed.
       - **Why not deferred.** The other design, a reject that only records the decision while the next writing run
         withdraws, was weighed. It would leave the owner's "no" without effect in the Lake until some later run, and
         its history would carry another run's ID. The command already takes `--by` and `--basis`, so asking for the
         Lake too costs the owner one option.
9. **The list and the undo.**
   - **`kos-graph retype list --data D [--json] [--object LAKE_ID]`** reads the store only. It prints each row of
     `asrt_retypes`, with the object's name from the index and the quote of its membership assertion. These are the
     owner's command output, never the log.
   - **`kos-graph retype undo --data D --mcp URL --test-lake --object LAKE_ID --by WHO --basis TEXT`** first passes the
     guard. Then, while K's Lake type is exactly the row's `to_type`:
     - `set_type` back to `from_type`;
     - every current membership assertion of `to_type` on K is set `withdrawn` (a status write, `WITHDRAWN`);
     - `idx_objects` and `asrt_refs` go back;
     - the row's undo fields are set, and `RETYPE_UNDONE` is logged.
   - **Refusals.** `by_missing`, `basis_missing`, `object_unknown` (no row), `already_undone`, `type_changed` (K has
     another type now) and *[Amendment 6, reading S-2]* `in_trash` (K is in the Lake's trash) exit 6 and write nothing.
   - **After an undo** *[Amendment 6, after the reading; `DEC-384`, answer 2 of the later section]*.
     - A claim never retypes the object again. A later item of T joins K as `enriched`, and K keeps its type (item 3):
       no second object is made.
     - The compatibility "retyped from" of item 2 ends, and the undone row's compatibility begins.
     - No later batch claims the membership (item 6).
     - The links that item 8 kept because of the retype are judged by K's old type again, and they are in range.
     - *[Amendment 6, after round 2 of the reading R2-S4]* **T's own links.** Some current link assertions name K on a
       side whose class admits T but not `from_type`, such as `authored_by` or `cites` of a Publication. The undo sets
       them `withdrawn`, in the same run, with `reason: retype_undone` and the undo's `--basis` in
       `asrt_status_changes`. Their Lake values are removed by the projection of that run. Later, a held item
       (`retype_held: undone`) has its link items range-checked against K's kept type: such a link is `out_of_range`,
       kept in the draft, not claimed, and proposes no widening. The owner chose the old type.
     - *[Amendment 6, after round 3 of the reading R3-N1]* **The owner sees it.** The undo's output line gives
       `links_withdrawn`, the count, and `links`: each withdrawn link's class and the other object's name. Without
       `--json` it says, in words, that these links were withdrawn with the undo. It also says that if he later sets
       the type back in the app, the note's next run claims them again. The log gets the count only.
   - **The owner's own changes.** The owner's change of a type in the app is never overwritten (item 6). A retype he
     wants after an undo is his to make in the app.
10. **The preview and the counts.**
    - **The preview.** `types preview` (its JSON and `RELEASE_PREVIEWED`) gains `narrows` (the number of narrowing
      pairs) and `retype_pool`: the index's objects of a narrowed type, without the owner and without objects whose
      retype was undone. Neither figure predicts how many objects retype: the claims decide that.
    - **The runs.** A note run, a fill and a backfill count `retyped` in `MATCHES_DECIDED`, `FILL_DECIDED`,
      `NOTE_RUN_FINISHED` and the command's output line.
    - **`enter`.** Its output line and summary gain `objects_retyped` and `retypes_skipped`.
    - **The Library page.** It relays the output line as today and shows no new field; the app is not changed.
11. **The versions: no new rise.**
    - **What changes the digests.** The sentence and the mark of item 5 change the backfill's prompt digest on both
      routes. Product's line (SPEC-069 amendment 37) changes the registry blocks of every route.
    - **The fold.** Like Amendment 5, this amendment rides amendment 35's rise (`2.11`, `3.11`, `3.11.5`). The
      condition: it is committed together with SPEC-069 amendments 35 to 37 and Amendment 5, before any run under
      `3.11` on a kept store. The stands of the live checks so far were copies made for them, and are dropped. If it is
      committed later, it raises to `2.12`, `3.12` and `3.12.5`. *[Amendment 6, reading S-9]* The check is mechanical,
      as SPEC-069 amendment 37 states it: one commit for all of them, or, before any part is committed alone, a read of
      `run_runs.extractor_version` in every kept store, with a rise to `3.12` if any holds `3.11*`. The reading's
      changes add no prompt and no block, so they force no rise.
    - **What else.** The digests pinned in `tests/test_amendment29.py` and the backfill prompt's digest are pinned
      again. The draft's version and `registry/base.toml` (`0.1`) stay.
12. **The release** keeps part 2 of `scenarios/concept-release.md`. On way (a) the press retypes; on way (b) the
    backfill does. Part 2's step 6 now expects retypes and widenings, not drops. Part 1 runs in its own order (note
    first, then the release) and expects the retype. *[Amendment 6, reading B-2]* Part 1 seeds the books as Product by
    the control build's first run, and runs both ways, each on its own copy of the stand (AC-27).
13. **A stated departure.**
    - **What it touches.** This amendment touches what Amendment 5's scope kept apart: the type-conflict rule of SPEC-096
      Amendment (c) (for narrowing pairs only), the matching policy's compatibility test, and SPEC-070's claim format
      and identity step. Amendment 35 extended SPEC-070 the same way for its `rename_from`.
    - **Purpose.** A release that narrows a type must not leave the owner's objects in the old type with their correct
      new claims dropped or duplicated (`DEC-384`).
    - **Way back.** `retype undo` for every row. A registry with no `narrows` decides exactly as before.
14. **What must not change.**
    - D3 for every pair that is not a narrowing pair;
    - Concept's bar;
    - the merge guard, the second look, the owner's guard and the script guard;
    - SPEC-070's assertions, statuses, withdrawal and link projection;
    - `registry/base.toml`;
    - the app and its MCP tools (`set_type` is used as it is);
    - any move of an object to a new subtype (still "Not in this specification").
15. AC-25 to AC-27 check it.

## Open questions

- [non-blocking] The inbox's writes take the store's lock for one call; a long `process` keeps a decision waiting
  (exit 3, `in_use`). Holding the inbox in a store of its own would lift that; not needed while one person decides.
- [non-blocking] A notice to the app's author (DEC-076): the inbox's tools on the app's `/mcp` relayed to the graph
  child in week 51, with the same names and schemas.
- [non-blocking] A note longer than 48,000 characters is still `note_too_long`, for every pass and the backfill
  (SPEC-069 step 3).
- Read on 2026-12-03 by a Verifier: 35 findings (12 blocking, 23 non-blocking); the blocking ones and 22 non-blocking
  ones answered in the text (N-19 is the orchestrator's, with the owner questions); to be confirmed.
- [non-blocking] *[Amendment 5]* AC-12's articles were measured before the bar. Their terms of art are used many times
  and should all meet it; the next run of AC-12, if one is made, records how many of its concepts became candidates.
- [non-blocking] *[Amendment 6]* **A retype and the membership's later withdrawal.** When a later complete batch of
  the same file no longer claims the membership, the assertion is withdrawn, as any assertion is, and the type stays.
  The ledger and the Lake's history still show the change. A rule that undoes a retype when its last supporting claim is
  withdrawn was not chosen: it would make a type flip with the model's run-to-run variation.
- [non-blocking] *[Amendment 6]* **Editing `narrows` on accept.** `inbox accept` takes an entry's `narrows` as it stands.
  An owner who wants another list rejects the entry and adds his own. No option edits it, until he asks for one.
- [non-blocking] *[Amendment 5, round 3]* Condition (a) checks the defining position, not the meaning: a common word
  that opens a sentence passes it, and a term explained mid-sentence without punctuation does not. A copula list per
  language would be stricter; it is left until a gold shows it is needed.

# New types through the owner's inbox, the fill and the targeted backfill

Recorded acceptance scenario for [SPEC-074](../../mdfy-pipeline/docs/specs/SPEC-074-new-types-through-the-owners-inbox-and-extraction-in-stages.md)
(AC-6 to AC-16). This file is the script an independent Verifier runs and records into: it holds counts, IDs and keys only,
never a note's text, a quote or a name from the invented material. Slices 1 to 6 are accepted on injected answers and the fake
Lake (the module's tests); slice 7 runs the same steps with real calls on the stands below and fills the result columns.

`KG` is `PYTHONPATH=apps/graph/src apps/mdfy-pipeline/.venv/bin/python -B -m kos_graph`, run from the repository root. Every
`process` and `types apply` runs with `--test-lake`; the Lake is marked while new and empty; the owner is recorded.

## The stands

| Stand | Holds | Used by |
|---|---|---|
| A | the 17 persona notes and the two invented articles (A before B), the Lake marked test | AC-6, AC-7, AC-9 to AC-12, AC-13 pass 1 |
| A copy | a copy of A's data before its apply, on its own port while A is stopped | AC-16 |
| B | the 17 persona notes only, fresh | AC-8, AC-13 passes 2 and 3 |
| C | the 17 with `--passes single`, the same day | AC-14 |

## Steps on stand A

1. `KG process --passes staged ...` over the 17 notes, then article B with injected answers that hold persons only, then article A
   (real). Record `proposals` of each output line.
2. `KG inbox add --data D --by WHO --basis TEXT --from apps/graph/registry/proposals/concept-and-publication.toml`; merge the
   model entries that name the pack's concepts and publications; `KG inbox accept` each of the eight entries.
3. `KG types preview --data D --json` (once with `--price-in` and `--price-out`). Record: the release's entries (8 and code's
   6 widenings), `from_draft` contents and totals, `backfill` notes with their missing types, `calls`, `minutes` and its method,
   `tokens_in`, `tokens_out`, `cost`, the `digest`.
4. Refusals, each adding 0 Lake events, no release and no run: a wrong digest (`preview_stale`), `--max-calls` below `calls`
   (`backfill_over_limit`), no `--basis` (`basis_missing`), no `--test-lake` (`flag_missing`, exit 4), the never-marked Lake
   (`no_marker`, exit 4).
5. `KG types apply --data D --mcp URL --test-lake --preview DIGEST --by WHO --basis TEXT`. Record: `release` 1 and `version`
   `0.1.1`; `fills` (`new`, `unsure`, `enriched`, `links` equal to the preview's totals); `backfills` (`requests` equal to the
   backfill runs plus their schema retries); `claims_refused`; the types and properties now on the Lake (AC-12).
6. Read `graph.sqlite` read-only: the `run_runs` of mode `fill` (0 requests, model `none`) and `backfill` (one request each); for
   each backfill run its `draft_stage_blocks` of stage `backfill` (its `new_types` names only the note's missing types and the
   link classes the rule shows); the `OBJECT_CREATED` events of each run by type; `reg_coverage` rows (one for each backfilled
   (content, note, type)); in the events whose `run` is a fill or backfill run, no `ALIAS_ADDED` for, `rename`, `set_type`,
   `replace_value` or `remove_value` on an object made before the apply, and no `WITHDRAWN` or `STATUS_CHANGED`.
7. `KG types preview` again: 0 objects from the draft, 0 notes. `KG types apply` again with that digest: 0 requests, 0 Lake events.
8. `KG process --again` on article B (real): the Concept and Publication counts stay; each claim of B's backfill batch that it
   makes again is `unchanged`.
9. The second release: add and accept a root type of the Verifier's own (`Place`, one-line definition), preview, apply. Each note
   is backfilled for `place` alone: its `new_types` block names Place and only the link classes that touch Place (none, for a
   Place with no class of its own), article A's block included, so the six classes of release 1 are not shown again; no link of a
   class that touches no Place object is written by those runs (read `reg_coverage` and the runs' claims back); no request is made
   for Concept or Publication. A type of release 1 is never unread again, whether its coverage row says `draft` or `backfill`.
   Also read `reg_coverage` after step 5: a note whose backfill showed an unread type's classes has that type's `draft` row set to
   `backfill`, with the backfill's run and the release it read at.

## What the amendments of 2026-12-03 add to these steps

Run steps 1 to 9 again after the build of Amendment 2 (the first real run did not pass). In addition, record:

- **AC-3.** Every staged note run of stand A and B has one `roots` request and one `links` request (a schema retry adds one), no
  `subtypes` request; the roots block names the pass roots Person, Organization, Product, Work, Project, Task and Meeting (after the
  apply Concept and Publication too), never System work; each candidate line names one type with no parent. One run with
  `KOS_GRAPH_FAULT=malformed_stage:links`: two `links` requests, the second's body the first's with the one hint message appended
  (`Your previous answer was refused: not_json at $. ...`), its digest different, the run `done`.
- **AC-4** (checking on, a store with a release adding the subtype `milestone` under Work): `SUBTYPES_DECIDED root=4 by_meeting=1
  by_match=1 by_hint=1 by_rule=1 by_model=2 kept=1 proposed=1`; `STAGE_FINISHED stage=subtypes dropped=1 by_name=1`; the final
  types `meeting`, `task`, `milestone`, `project`, `milestone`, `work`, `work`, `task` (the last typed `Work (Task)`); a second note
  with no Work item makes no subtypes request.
- **Owner's guard.** In each run's `MATCHES_DECIDED` and `NOTE_RUN_FINISHED`: `owner_guard` (items whose pick of `K-0000` was not
  taken) and `owner_aliases_dropped`; read the drafts: no object other than the owner has "я" or another first-person word among its
  aliases, and each `owner_guard` item is a new object with one `possibly_same_as` to the owner.
- **AC-1, step 4.** A copy of a version-3 store with entries `Ритуал`, `ритуалы`, `Метод` and a rejected entry: `inbox list --json`
  answers `store_version: 3` and leaves the file's SHA-256; `prepare` logs `STORE_MIGRATED from=3 to=4`; only `stem_key` changed;
  the two `Ритуал` entries are still two; an injected proposal `ритуалов` joins the lower entry ID; a rejected `Ритуал` suppresses
  `ритуалы` and gains it as a form.
- **AC-2.** A refusal of a composed registry for a key born in a release names `release` and `entry` and no key; `registry show`
  gives each class's `since`, each widening's own `since` and the pass roots.

## What Amendment 3 adds

- **AC-18** (checking on): `KOS_GRAPH_FAULT=quota_at:3 KG process --passes staged` on three contents with the same `STAGE:FILE` answers (`--answer-file` serves every note when `quota_at` is armed): note 1 `done`; note 2 `not_done` `quota_exhausted` after one request; note 3 has no run row; exit 8; the output line holds `stopped: "quota_exhausted"` and `not_started: 1`; one `MODEL_QUOTA_EXHAUSTED` with the sentence in `message`; no `MODEL_CALL_FAILED retry=yes`. Then a stand prepared to a release with notes to backfill: `KG types apply` with `quota_at:1` keeps its release and fills, ends its first backfill run `not_done` `quota_exhausted`, starts no other, exits 8; `KG types preview` lists the backfills as remaining.
- **Owner's guard and rule layer:** in `MATCHES_DECIDED`, `owner_guard`; an item with a first-person alias alone is a new object with a pair to the owner and its `я` dropped from its aliases; a Work item named like a known Task enriches that Task.
- **`types preview --registry FILE`** records nothing (`reg_files` unchanged) and its digest differs from the plain preview's; `types apply --registry FILE --preview DIGEST` with the same file matches and records it. Extractor versions: `2.3` single, `3.3` staged (SPEC-069 amendment 25).

## What SPEC-069 amendments 25 and 26 add

- **SPEC-069 AC-18 and AC-19 here** (checking on, invented notes in the shape of the meetings stand, a stand of its own): notes A (a meeting with the client "Ерлан Сатпаев", no date in its text or title, its file's modification time 2026-11-24), B (dated 1 December 2026: the client "Erlan Satpaev", the accountant "Ерлан Сатбаев", "Асель Кенжебаева"), C (2 December, "Сатпаев") and D (later). (i) `KG process --passes staged` on B, A, C in that order with `roots:` and `links:` answers: B's draft keeps "Erlan Satpaev" under `alias_refused` (`script_mismatch`), `aliases_script_refused=1`, and the other Latin forms are added; two Persons, no pair; C enriches A's person. (ii) D's item "Erlan Satpaev" picks Сатбаев's label: the pick is not taken, the item enriches Ерлан Сатпаев by the rule, no pair, no form on Сатбаев. (iii) A new stand with A, B, C and no `extract_graph` job: `KG process --all` ends every run `not_done` `model_not_configured` and `NOTE_RUN_STARTED` runs A (its file's day), then B, then C. (iv) `KG index check --data COPY` after the Verifier wrote the alias "Erlan Satpaev" on Сатбаев with SQL: one JSON line lists that alias, exit 0, the copy's SHA-256 unchanged. Then a root-level proposal "Клиент" with instances "Ерлан Сатбаев" (alias "Erlan Satpaev") and "Асель Кенжебаева" (alias "Asel Kenzhebaeva"), merged into `person` and applied: the refused form stays in the fill's draft; a backfill answer whose object picks a known Person across scripts without passing the guard is unsure with one pair and no form added.
- **Models through OpenRouter** (the real half, a modest budget): the stand's models file names `z-ai/glm-5.3` at `https://openrouter.ai/api/v1` (key by reference); `KG process` gives `cost_usd` in its output line, `cost` in `MODEL_CALL_ANSWERED` and `NOTE_RUN_FINISHED`, and `stages_json` as `{passes, total}`; `KG export` names the model in `run.json`. The crossed pairs (`z-ai/glm-5.3` at OpenAI, `gpt-6.1-terra` at OpenRouter) end every run `not_done` `model_not_allowed` with no call.

## AC-16 on the copy

`KOS_GRAPH_FAULT=exit:after_fill:2 KG types apply ... --no-backfill` (status 70 after the second fill's draft, the release applied
once); `KG types preview` (the remaining fills, the interrupted content among them); `KG types apply ... --no-backfill` with its
digest (finishes). Record that no object is created twice (each declared ref has one Lake object) and that the counts by type equal
stand A's uninterrupted fills.

## Types added by a file

On a stand with read notes: `KG schema ensure --registry FILE` with an invented extension file of one root type whose version is
above the notes'. `KG registry show` and `KG types preview` name its file ID and digest and its type, and the preview lists every
read note to backfill for it with no open release. A file changed by one byte gives `registry_file_changed`, one moved away
`registry_file_missing` (each exit 6, before any write); `KG history --registry OTHER` gives `registry_files_differ`.

## The guard for every release

`DEC-339`: each registry release is measured against the gold with the same harness. On a fresh stand, the release's pack (or its
decisions) is added, accepted and applied on the empty store; then `KG process --passes staged` over the persona's 17 frozen
notes; the persona harness, selecting each content's latest `done` **full** run (mode `staged` or `single`, or empty), scores it.
The release passes when it finds at least 40 of the 45 core objects, makes 0 wrong merges and 0 duplicate persons. Each new set of
types also gets a small gold of invented data, as the two articles are for Concept and Publication, with its SHA-256 recorded
before any run.

## Results

| Step | Observed | Verdict |
|---|---|---|
| 1 | | |
| 2 | | |
| 3 | | |
| 4 | | |
| 5 | | |
| 6 | | |
| 7 | | |
| 8 | | |
| 9 | | |
| AC-16 | | |
| Types added by a file | | |
| Guard (persona, 17 notes) | | |
| Amendments: AC-3, AC-4, owner's guard, AC-1 step 4, AC-2 | | |
| SPEC-069 AC-18 and SPEC-074 AC-19 (cross-script guard, order by day, `index check`) | | |
| Models through OpenRouter (cost, `stages_json`, export model) | | |

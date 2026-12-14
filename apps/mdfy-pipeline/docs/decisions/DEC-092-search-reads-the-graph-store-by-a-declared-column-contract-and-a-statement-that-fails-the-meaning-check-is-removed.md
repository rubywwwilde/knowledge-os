---
id: DEC-092
title: Search reads the graph store by its own queries against a declared column contract, and a statement that fails the meaning check, or could not be checked, is removed
status: accepted
date: 2026-12-14
decided_by: architect
---

## Context

[SPEC-105](../specs/SPEC-105-a-question-is-answered-from-the-notes-and-the-graph-together.md) makes the search child's
`POST /v1/answer` read the graph module's store (`graph.sqlite`) and check the answer's decisions, commitments, dates, sums,
assignees and attributions against the cited passages by a second call of the `answer` job. The owner's words for the line
(2026-12-11 and 2026-12-14, marked translation): "a question is answered from the notes and the graph together", and
"proposed" must never become "approved". Two choices of that specification are ones the code will live with for as long as
search and the graph are separate modules, so they are recorded here.

What the code is, read on 2026-12-14 at `edc0298`:
- `kos_graph.store.Store.open(write=False)` opens the store read-only, but refuses a store whose migrations are newer than the
  importing code's list (`too_new`, `apps/graph/src/kos_graph/store.py:147-150`) and logs `STORE_OPENED` through the graph's
  own log (`:151`), whose keys the server's search relay does not carry.
- `kos_graph.store` imports `kos_graph.log`, `errors`, `extraction.schema`, `types_schema` and `inbox.keys`; the name keys
  (`normalise`, `latin_key`, `stem_word`, `STOP_WORDS`) live in `kos_graph/extraction/normalize.py`, which imports only `re`
  and `unicodedata`.
- The graph's migrations only append steps and add columns (`store.py:50`, `:112`).
- The search child already loads pipeline modules by their path beside its package and copies nothing (`readers.py`,
  `models.py`).
- SPEC-091's citation check already removes a statement the passages do not support; nothing in an answer is shown "marked".

## Options

### A. How search reads the graph store

Judged by: whether search keeps answering when the graph module ships a new migration; whether a change of the graph's columns
is caught before it reaches a person; whether the graph's name keys and search's stay the same; what the search child's log
carries.

- **Import `kos_graph` and use `Store.open(write=False)`.** One source of the queries. But search stops reading the graph at
  every graph release that adds a migration until search is rebuilt with it (`too_new`), the graph's log lines are dropped by
  the relay, and the search child's environment gains the graph package and its imports. Lost: it couples every search
  answer to every graph release.
- **Copy `normalize.py` and the queries into search.** No coupling at run time. Lost: two copies of the name keys drift, and a
  question's words would stop matching the graph's stored keys without any test failing.
- **Write the few queries again in search's own `graph.py`, against a declared column contract checked by `PRAGMA
  table_info` at each read, and load only `normalize.py` by its path.** A newer store reads as before while the contract holds;
  a store without a column the reader needs says so by name (`schema_mismatch`) and the answer goes on from the notes; the
  name keys are the graph's own code. A contract test builds a store with the graph's real migrations, so a change of the
  graph's columns fails a test in search before it fails a reader. Cost: the queries exist in two places (the graph's own and
  search's), held together by that test.

### B. What happens to a statement that fails the meaning check, or cannot be checked

Judged by: the owner's words ("proposed" must never become "approved"); what a hurried reader and an agent reading
`statements` take from the answer; what a wrong verdict costs.

- **Keep it and mark it** ("the sources say otherwise", "not checked"). Shows more. Lost: a mark beside a shown statement is
  missed by a hurried reader, and an agent that reads `statements` gets the statement's text either way; an unchecked
  "approved" would stand as said.
- **Remove it, count it by reason, never edit the model's words; when the check cannot run, remove every checkable statement
  (fail closed) and keep the others.** Same as SPEC-091 does for a statement its passages do not support. Cost: a statement
  wrongly judged is missing from the answer, while its passage stays in the results under it; when the check is down, an
  answer about a decision, a date, a sum, a person or a speaker says less.
- **Rewrite it** to the passages' wording. Lost: the model's words would be edited by a second model, which nothing checks.

## Decision

A. The third option. `apps/search/src/kos_search/graph.py` writes its own read-only queries against the column contract that
SPEC-105 lists ("The graph reader"), opens the store `mode=ro` with `PRAGMA query_only`, never imports `kos_graph`, and loads
`apps/graph/src/kos_graph/extraction/normalize.py` by its path beside the search package, using only `normalise`,
`latin_key`, `stem_word` and `STOP_WORDS`. Any schema version is accepted while the contract holds. The contract is guarded by
a test in `apps/search` that builds a store with the graph's own `MIGRATIONS` (with `apps/graph/src` on `sys.path` in that
test only).

B. The second option. A checkable statement is shown only with the verdict `supported`; `overstated`, `contradicted`,
`unsupported` and no verdict remove it, counted by reason; when the check call is not made or gives no valid answer, every
checkable statement is removed as `meaning_unchecked` and the others stay. The model's words are never edited. A failed check
call does not shut the answer job for its cool-down; a key refusal, a `401`/`403` or a `429` still latches the job as an
answer call's would (SPEC-105, "The meaning check").

## Consequences

- A graph release that only adds steps or columns needs nothing from search. A release that renames or drops a column of the
  contract fails search's contract test; until search follows, answers state `graph.state: "schema_mismatch"` and are written
  from the notes alone.
- `normalize.py` becomes an interface of the graph module that search relies on by path: a rename or move of the file, or of
  the four names, is a change for both modules (`reason=normalizer_unloadable` otherwise).
- The queries of `graph.py` are a second reader of the graph's tables; a change of the meaning of a column (not its name) is
  not caught by the contract test and is a change for both modules.
- The search child may leave an empty `graph.sqlite-wal` and a `graph.sqlite-shm` beside a store the graph's writer closed,
  as any reader of a WAL database does; it never changes `graph.sqlite`.
- An answer can say less than the passages hold: a faithful statement judged wrongly, and every checkable statement while the
  check is down, are missing. The page says how many were removed and why; the passages stay in the results.
- Showing a failed statement marked, or a switch for the check alone, is a later decision with the owner (SPEC-105, its
  open questions 2 and 3).

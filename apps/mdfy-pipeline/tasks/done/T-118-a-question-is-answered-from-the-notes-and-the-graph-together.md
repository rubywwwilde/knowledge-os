---
id: T-118
title: A question is answered from the notes and the graph together
status: done
roadmap: R-07
spec: SPEC-105
created: 2026-12-14
updated: 2026-12-14
---

## Goal

`POST /v1/answer`, `POST /notes/answer` and the MCP tool `answer` also use the graph: the objects and current links attached to
the found passages, each read from a passage the answer returns, so a question that goes from object to object gets one answer.
Decisions, commitments, dates, sums, assignees and who said what in the answer are checked against the cited passages for
meaning by a second call, and a statement that fails is removed. A switch and a runner measure search alone against search with
the graph on the 40 questions of the control set.

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3
- [x] AC-4
- [x] AC-5
- [x] AC-6
- [x] AC-7
- [x] AC-8
- [x] AC-9
- [x] AC-10
- [x] AC-11
- [x] AC-12
- [x] AC-13
- [x] AC-14

## Evidence

Live check of 2026-12-14 (evening), by the line's planning session, on its stands, with invented data only (persona Dauren
Alzhanov). The tree was this branch's after review rounds 8–10, with `CUT_VERSION` 13 and the web app rebuilt.

- Acceptance defect 1, one press gives one request (months stand): 5 presses gave 5 `POST /notes/answer` in the browser's
  network log. Back and Forward gave 0. Question B, left by Back, gave 0.
- Acceptance defect 2, a described recording's text (first stand): after the re-cut, unit `mdfy-v3-0-f1` has no `<a id=`,
  `](#speech-`, `&#` or `<!--`, its `decoding` is `entities`, and its note range 2681–3303 and source range 0–622 are
  unchanged. The same holds over MCP `search`.
- AC-1 (test stand with the stub; all three cases): with no `GRAPH_DATA_DIR`, the store in `<DATA_DIR>/graph` gives
  `GRAPH_CONFIGURED graph=configured schema_version=7`. A configured store is used. A store that isn't there gives `absent`,
  and the answer is written without links. No path of the stand is in the log.
- AC-2, AC-4, AC-14: the suites, which build the graph store with the graph's own migrations. On the final tree: apps/search
  521 passed, 5 skipped; apps/server 912 passed; apps/web unit 304 passed; web e2e `search.spec.ts` 11 passed; `pnpm check`
  clean.
- AC-3 (live half) and AC-5 (months stand):
  - over MCP, questions C1, C2, C3, M12 and M13 all had `graph.state used`, with 28 to 40 facts each;
  - 3 of the 5 kept a statement whose fact cites 2 or more notes;
  - the search results were identical with `graph: false`, and every answer took 12 s or less;
  - in the browser: the marks, "and N links of the graph", "1 statement removed: their sources say otherwise", and `[n]`
    links to the note and its range.
- AC-6 (the months stand's models): 6 of 6 drifted pairs caught, 6 of 6 faithful pairs kept, USD 0.0007.
- AC-7, AC-8, AC-9, AC-10, AC-11 (test stand with the stub): passed. The report is kept beside the stand, outside the
  repository (a Sonnet verifier). For AC-9, "the search entry is byte-identical" can't be compared live; `McpSearch.ts` has no
  diff against `main`.
- AC-12, 40 questions, graph off against graph on (months stand; one run per mode):
  - pass rate 0.525 (21/40) against 0.500 (20/40);
  - mean recall 0.783 against 0.734; mean precision 0.895 against 0.875;
  - pairwise: the graph is better on 3, worse on 5, the same on 32;
  - facts sent 1,521, cited 105; statements using a fact 49;
  - the meaning check removed 3 statements against 4;
  - median and maximum time 4.9/7.1 s against 5.0/9.2 s;
  - `trapsUntagged` empty in both modes;
  - spend: product calls USD 0.080, the judge USD 2.244 at list price.
  On this corpus the graph's links do not raise the answer's quality: a difference of one or two questions is within one run's
  variation. The raw records are kept beside the stand, outside the repository.
- AC-13 (test stand with the stub): the text-leak parts passed. The recording's passage and facts were withheld from the local
  answer model, and no request body held recording text. The name-withhold part is covered by the suites (`test_graph.py`,
  `test_answer_graph.py`).

## Work log

### 2026-12-14 · Orchestrator

Opened for the product's roadmap item "a question is answered from the notes and the graph together" (line 2 of the four
parallel lines the owner started on 2026-12-14). Built in its own working copy on a branch of its own, cut from `edc0298`; merged
into `main` only on the product session's order. The live criteria (AC-3 live half, AC-5, AC-6, AC-12) run on the line's stand,
with invented data only; the measurement's spend is agreed before it runs.

### 2026-12-14 · Orchestrator, the specification

SPEC-105 was written by an Architect (Opus) and read once by an independent Verifier (Opus): 24 findings, 9 of them blocking
(the roadmap item, a failed check call latching the answer job, the check's outcome table, the files SQLite makes beside a closed
store, the empty values on every path, a fact's quote beyond the sent text, the join counters, which assertions are values, the
measurement's inputs outside the repository). The Architect answered all of them in the text and wrote DEC-092; the Verifier
confirmed and set `ready`.

### 2026-12-14 · Implementers (Sonnet, three parts with disjoint files)

- Part A, the search child: `graph.py` (reader, join, seeds, walk, links block), `answer.py` (prompt `a3`, the meaning check
  `c1`), `jobs.py`, `server.py`, `cli.py`, `store.py` (read methods), `meaning_check_probe.py`, tests with an invented graph store
  made by the graph's own migrations.
- Part B, the runner `scenarios/graph_compare.py` and its test on invented stand-ins of the pilot's files.
- Part C, `Search.ts` (the three places), `McpAnswer.ts`, the web page, `docs/mcp-schema.md`, their tests.

Deviations:
- Part A: the links block and its rules stand in the prompt only when at least one fact was sent (the spec said "graph on");
  a `kinds` value outside the six words is `bad_answer`; a fact's `origin` is `code` for the store's `code`, else `model` (the
  store also has `owner` and `pack`); `GRAPH_READ` is logged on every read state, zero counters included; `check()` takes
  `facts` and `meaning` as optional arguments; `ANSWER_OVER_CAP` is logged once, after the check, on the answer's whole cost;
  the 60-object cap skips a link whose far end would be the 61st object; a graph passage's `objects` come from the facts sent
  through it; with no index reader the graph state is `unreadable` (`no_index`, tests only).
- Part B: the trap prompt is Russian when the judge's `SYSTEM` holds Cyrillic, else English; the spend stop is "spent so far plus
  the mean per question so far would pass `--max-spend`", the first question always runs; a question counts toward the exit-6
  streak when neither mode got a 200; product spend is the answers' logged cost only; records carry `statementsWithFacts`,
  `expect` and `http` besides the listed fields.
- Part C: `SearchFake.ts` gained a `/v1/answer` handler (default 404) for the server tests; `facts_cited`, `facts_uncited` and
  `graph_passages_cited` are added to `searchCounters`, which the spec's list in "The server" omits though "Log" has
  `ANSWER_WRITTEN` carry them (without them the line would be dropped whole); the web reader takes `author` and `links` as
  null or anything; the page's "removed" line shows the citation check's removals and the meaning check has its own line;
  `graph=0` stays in the page's address.

### 2026-12-14 · Orchestrator, review (round 1)

Two independent reviewers, Opus and Sonnet, given the spec and the owner's words. Blocking, all fixed by a Sonnet fixer with a
test each: a schema-mismatch reason with a dot (`asrt_assertions.quote`), which the server relay drops whole (now
`asrt_assertions-quote`); the read-only open not escaping the path, so a `#` or `?` in a folder name lost `mode=ro` and created a
stray file (now URL-quoted); the runner reading cost as `key=value` text from a log whose lines are JSON. Also fixed: a stray code
fence in `docs/child-interface.md`; the walk's caps had no test, and two assertions could not fail; `objects` on passages when
the state is not `used`; `owner_seed` true when the owner fell past the seed cap; no deadline check in three loops; control
characters in object names entering link lines. Scope: `apps/server/src/SearchFake.ts` (a test double) changed beyond the
spec's list; accepted.

Both reviewers found that a statement the model leaves untagged ("the pilot was postponed", from "proposed to postpone") was
shown unchecked. The line's planning session decided it is a defect against the owner's requirement: SPEC-105 Amendment 1
(Architect, Opus; one Verifier reading of the change, Opus, 0 blocking, one non-blocking left open) has code tag `decision`,
`commitment` and `attribution` by English and Russian word cues; built by a Sonnet implementer (`answer.py`, two counters
`kinds_by_code`, `checkable_by_code`, the runner's `notNeeded`, `checkableByCode`, `trapsUntagged`). Deviations: the stub's
default statement and one date-test example were reworded because the new cues fire on them; `trapsUntagged` is
`{"ids": [...], "count": n}`.

### 2026-12-14 · Orchestrator, review (round 2, the fixes and Amendment 1 together)

Both reviewers again (Opus, Sonnet), on the delta: no blocking finding; every round-1 finding fixed except the open notes below.
Left as notes, not defects against the spec:
- An `assignee` statement has no word cue ("X answers for the parser" stays unchecked when the model leaves it untagged); the
  measurement's `trapsUntagged` shows whether it matters; a line to the owner with the result.
- A name read from a recording can reach a provider without transcripts consent inside a link line whose own passage is text;
  a spec question for the owner.
- Tests: the 12,000-byte cap has no test of its own (the 6-passage cap binds first); the code-tag counters test relies on the
  stub's default verdicts; AC-7 case 1 keeps its earlier example texts (the counters are asserted); `moment()` does not collapse
  control characters in dates; the runner reads only bare JSON lines (a prefixed log, as `pnpm dev` may write, gives no costs);
  "The measurement" still words the log as `key=value`.

### 2026-12-14 · Orchestrator, Amendment 1 second part and review rounds 3–7

The line's planning session took two round-2 notes as defects against the owner's rules: an assignee had no word cue, and a name
read from a recording could reach a provider without transcripts consent. SPEC-105 Amendment 1, second part (Architect, Opus;
Verifier, Opus: two blocking findings, per-digest recordings and recordings in the trash, answered) adds the `assignee` cues, the
rule that a name read only from a recording goes only when the sent passage holds it, the counters `facts_name_withheld` and
`objects_name_withheld`, the stand's stub `scenarios/answer_stub.py`, and small corrections. Built by a Sonnet implementer.
Review rounds 3 to 7 (Opus and Sonnet each round) found and had fixed: names matched as substrings ("Ana" in "analyst"; now whole
words); AC-7's statement (3) in Russian, so the case could not pass in either language (now English, with an English question);
a recording note's text value (rule and counter `facts_value_withheld`), tested first as cut and then whole, since the cut let
untested text reach the line and the answer (the Verifier's finding 35 closed so); a recording note's validity dates (left out
and counted `facts_moment_withheld`; a half-withheld range shows no date in the line); a flaky stub test; missing deadline checks
around the recordings read; a lenient port parser. Round 7: no finding.
Deviations: an absent stub script list records `step: null`; a leading zero in the stub's port is accepted; withheld objects are
counted past the 12-object cap, as the spec counts every candidate.
Suites on this tree: apps/search 506 passed, 5 skipped; apps/server 912 passed; apps/web unit 304 passed; `pnpm check` clean;
`gm.py check` 0 errors. Not run: the web's playwright suite (it runs once before the merge).

### 2026-12-14 · Orchestrator, Amendment 2 and review rounds 8–10

The acceptance line found two defects on `edc0298` that this build still had:
- one press of "Write an answer" sent two answer requests, 2 of 5 live presses were paid twice;
- the units of a recording the Harness described carried the raw transcript Markdown.
Fixing the second showed a third: such a recording's passages and graph facts reached the answer's model when transcripts may
not go. SPEC-105 Amendment 2 (Orchestrator) records all three. Built by two Sonnet implementers:
- the page follows `q` by a memo, and the switches' effect acts only on the answer shown for the address's question;
- the cut cleans a described recording's units, keeps their raw ranges, and sets `CUT_VERSION` 13;
- `passages_of` and graph step 7 withhold a recording's units and facts.

Round 8 (Opus, Sonnet) found what was fixed in round 9:
- detection read the source's front matter, which the pipeline strips;
- graph step 7 still sent the recording's unit;
- a Back onto another question sent a request for the wrong question;
- a mid-reference split, empty fragments decided after the heading-only rule, the moved counter, and format 2's section cards.

Round 9 found:
- the press test counted only requests that reached the route;
- a test that proved nothing new;
- one blocking consent finding whose root is in the graph module (line 1): a run over a described recording is recorded as
  material `text`. So the reader knows the recording only while the index holds it, and the graph module likely sends its
  transcript under the `text` rules. It was reported to the orchestrator for the graph's line, and Amendment 2 records the
  window as a known limit.

Round 10: no finding of weight. Mutation runs confirmed that each new test fails without its fix.

Deviations: the value and date rules of "Names read from a recording" stay as a second guard behind step 7 and are tested
directly; in a read their counters are 0. `test_graph.py` was rebuilt from the round-8 tree after an implementer's script cut it
short. The second `sentOf` length check in the press test is a harmless repeat. A Back during a write still leaves the server
running the aborted request (a follow-up, with the server-side stop).

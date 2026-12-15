---
id: DEC-093
title: The answer uses the graph when asked or when an open-weight router says so, through one decision point, and sends at most 12 facts of the objects the question names, chosen by a reranker with code as the fallback; code names the question's script to the model
status: accepted
date: 2026-12-14
decided_by: architect
---

## Context

[SPEC-105](../specs/SPEC-105-a-question-is-answered-from-the-notes-and-the-graph-together.md) made search's answer read the
graph store by default and send up to 40 facts found by a two-link walk from the question's names, the owner on any
first-person word, and the objects of every found passage. Its measurement of 2026-12-14 on 40 invented questions gave a pass
rate of 0.500 with the graph against 0.525 without (T-118's evidence). Read from that run's records outside the repository:
the block was broad (a median of 110 facts found, 60 objects visited on 25 questions, 18 answers citing no fact, the owner a
seed on 22), it helped multi-hop questions (0.40 → 0.60) and provenance (0.00 → 0.50), and hurt history (0.67 → 0.00) and
the current value (0.60 → 0.40).

The owner decided on 2026-12-14, relayed by the product session: "Off by default, narrow, re-measure". Later the same day the
owner added that the decision models must be open-weight, not a vendor's closed decision service, and then: "Да, добавляй и
поднимай потолок до $8" ("Yes, add it and raise the cap to $8"): a model decides per question whether the graph is used, a
model selects the facts, and the line's spend ceiling is USD 8.

Facts the planning session measured for the router: DeepSeek V4.1 Flash with reasoning on and `max_tokens: 1` returns no
content; with reasoning off it answers. Token log-probabilities are refused outright by one provider (a 400, "not supported")
and silently dropped by another, even when parameters are required.

The same live check found English questions over Russian notes refused (`wrong_language`): the prompt left the language to
the model, which twice wrote the passages' language, and the check then discarded the whole answer. A Verifier's reading
then showed that the script rule counted names: a Russian question naming two Latin-script people was read as Latin.

[SPEC-106](../specs/SPEC-106-the-answer-speaks-the-questions-language-a-picture-reads-as-text-and-the-graph-is-asked-for.md)
builds these. Criteria: the owner's words; an answer is never worse for a question the graph cannot help; every fact still
traceable to a passage; every model call booked and capped like the answer; everything able to run on the customer's machine.

## Options

**The default.**
1. Off unless a request asks, or a configured router decides, chosen: the owner's decisions; with no router an answer is
   what the 40-question set scored best on.
2. On, with the narrowed block: lost; no measurement of it exists.
3. On for some kinds by a rule of code: lost; the kinds come from the set's labels, which a real question does not carry.

**Where the decision lives.** One function `graph_wanted(query, requested, context) -> (bool, decided_by)`, called once in
the answer after the spend reservation, chosen: a request's explicit value wins; else the router when its job is configured;
else false. Being after the reservation, a router call is booked and capped like the meaning check. Lost: before the day cap
(a model call nobody pays for), in the server (the child owns the answer, the cache and the ledger), a default per entry.

**The router.** A job `route_question` of the models file, an open-weight chat model asked for one word, `graph` or `search`,
with reasoning off, chosen. Its reading is the strict format; anything else, an error, a timeout, a refusal, the cap or no
time is search alone, named in `graph_decided_by`. Token log-probabilities are left out: the providers in use refuse or drop
them, so no threshold can be measured; a provider that declares them can be added later by a job key, never by trying and
catching an error on each call. Lost: a closed vendor decision service (the owner's word); a rule of code (it would read the
set's labels).

**The selection.** `select_facts(candidates, query, seeds, context)`, called by the answer outside the graph read's 1.5 s
deadline, scores the sendable candidates with search's own `rerank` job (an open-weight reranker), keeps those scoring at
least 0.5, at most 12; the round robin of code over the seeds is the fallback, named in `facts_selected_by`. Lost: a chat
model choosing facts (slower, dearer, a second format to check); code alone (it cannot tell which of a hub's links the
question is about).

**The seeds.** The objects the question names, and the owner only when a first-person question also holds a cue of one of the
owner's relations, taking only those relations; no passage seeds; chosen. The breadth came from the passage seeds and from the
owner as a hub. Lost: passage seeds capped lower (nothing shows they help); objects found by a model (no measured gain yet).

**The block.** One step of candidates touching the seeds, a seed's own values first, then the selection; facts no longer
current are sent marked, chosen: history questions lost when only current values were sent. Lost: two hops within 12 (depth
2 does not touch what the question names).

**The answer's language.** One rule `script_of` for the question, the prompt and the answer: it counts words, leaving out
capitalised words and quoted fragments while other words remain; code names the script in the prompt, chosen. Lost: counting
letters (names outweigh short words); rejecting only a script absent from the question (it lets a Russian question's
Latin-name-heavy answer in English pass); a retry (a call per such answer before the cheap fix is measured).

**On the customer's machine.** Both models run on a local loopback provider: the router as a local chat job, the reranker as
a local `rerank` job, which the search child now runs, with a rule naming `transcripts` because facts and passages may come
from recordings. Chosen over leaving the selection to code there: the owner asked that nothing be tied to a cloud service.

## Decision

The answer uses the graph when a request says `graph: true`, or when the request says nothing and the instance's
`route_question` job, an open-weight model, answers `graph`; otherwise it is written from the passages alone. The web page
asks with `graph=1`; `graph=0` is retired. The decision is made in one place, `graph_wanted`, after the spend reservation.
When the graph is used, the read returns the sendable candidates touching the objects the question names (or the owner, for
the relations the question's words name) and the seeds; `select_facts` then chooses at most 12 by search's reranker, with the
code round robin as the fallback; the read then makes the block and logs it. Each fact carries its dates and whether it is
current. Every router and reranker call is booked in the answer's ledger under its caps. The prompt names the question's
script by `script_of`. The owner's words are carried out as relayed; the narrowing, the language rule, the reading of the
router and the threshold are the Architect's.

## Consequences

- With no router configured, answers are written from the passages alone; the graph's cost and time are spent only when
  asked. With one, each answer without an explicit `graph` pays one short call.
- `graph_decided_by` and `facts_selected_by` say in the log who decided and who selected; the runner reads them to split the
  spend into router, answer, check and selection.
- A multi-hop question whose middle object it does not name gets that join only from the passages; AC-14 measures it.
- The selection's threshold 0.5 and the router's prompt are starting points; AC-14's figures tell whether to move them, and
  the owner decides on them whether the router stays on.
- A configured local `rerank` job now also ranks search's own candidates. A selection call never changes the `rerank`
  job's state except on a refused key, so a slow or malformed one cannot stop search's reranking; a router timeout counts
  in a row like a query's.
- A call to a provider declared `local` books 0, as the local Harness route does; a cloud call with no cost figure still
  books the per-answer cap. A fully local install is not stopped by the day cap while spending nothing.
- `graph.seeds.passages` is always 0 and stays in the shape; `graph.facts[].current` is added.
- The owner's relation cues are a word list in English and Russian; a question about them in other words gets no owner seed.
- A wrong-language answer is still refused whole; the page says so and offers "Try again".

Amended 2026-12-15 by [SPEC-106 Amendment 5](../specs/SPEC-106-the-answer-speaks-the-questions-language-a-picture-reads-as-text-and-the-graph-is-asked-for.md#amendment-5-2026-12-15--a-capital-that-opens-a-sentence-is-grammar-not-a-name) (task T-141): on the question's side, "leaving out capitalised words" no longer leaves out a word that opens a sentence, since that capital is grammar, not a name; the answer's side still leaves out every capitalised word.

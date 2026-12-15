---
id: SPEC-091
title: A person and an agent get a short answer written from the found passages, each statement citing them, above the results and as the MCP tool answer
roadmap: R-07
status: ready
created: 2026-12-08
updated: 2026-12-12
---

Product decision 367 (the owner, 2026-12-08: "Yes, prepare the spec", marked translation) sets the form: the
search runs as now; one model call writes a short answer from the top passages, citing them, with nothing
beyond them; the answer stands above the results, which stay below it; in MCP it is a separate tool, `answer`,
and `search` stays as it is. Building needs the owner's word after the Verifier's reading. Related: product
decision 366 (search deadlines; its amendment of [SPEC-063](SPEC-063-agents-search-notes-by-words-and-meaning-over-mcp.md)
is being written apart and is not touched here), product decision 364 (the local stand sends any text
of its files to Flash), product decision 318 and [SPEC-064](SPEC-064-one-models-file-per-instance-with-keys-by-reference-and-declared-egress.md)
(one models file per instance, keys by reference, declared egress). Builds on SPEC-063 (the search child, its
jobs, states and log), [SPEC-066](SPEC-066-a-person-searches-the-notes-from-the-console-and-the-web-app.md)
(the web page and the route), [SPEC-067](SPEC-067-search-takes-its-models-from-the-models-file.md) (search's
jobs from the models file) and [SPEC-068](SPEC-068-a-smaller-limit-gives-the-top-of-the-larger-answer.md).

## Current state (read on 2026-12-08 in the other copy, `t328-live-file-to-mcp`, uncommitted tree)

Checked by two read-only reconnaissance passes over the files named below.

- **Search child** (`apps/search/src/kos_search/`). `server.py` dispatches routes in one handler (`:277-316`):
  `GET /v1/status`, `GET/PUT/DELETE /v1/notes…`, `PUT /v1/holders`, `POST /v1/search`; 16 worker threads;
  operation ID from `X-Operation-Id` (`log.clean_operation_id`). `jobs.py` knows two roles only, `embed` and
  `rerank` (`parse_job` accepts protocols `embeddings` and `rerank`, `:104-160`); no chat-completions code
  exists in the child. Deadlines and hedges are `Timing` constants (`jobs.py:32-45`); a call is
  `CloudJob.call(op, purpose, path, payload, validate, documents, *, hedge_after, deadline)` (`:501-526`), which
  logs one `PROVIDER_CALL` per request and parses `usage.cost` (`:485-499`). `rerank.py` (83 lines) is the
  pattern of a job used at query time. `rank.py` builds each unit with `text[:800]` and `truncated`
  (`TEXT_CHARS = 800`, `:24`, `:343-370`). `models.py` loads `model_config.py` by path and requires exactly
  `embed_job`, `rerank_job` and `resolve_key`.
- **Models file** (`apps/mdfy-pipeline/src/memory_os/model_config.py`, 1,787 lines in A, 1,939 in the main copy
  copy). `JOBS` holds no `answer`; `MATERIAL_OF` maps each job to its material; a rule naming `queries` must
  name `text` and `transcripts` with `sources = "all"` (`search_rule_invalid`) and applies to `embed` and
  `rerank` only; an `owner` rule needs `models` and `recorded`; `customer` with any cloud provider refuses the
  start. No per-answer or per-day spend cap exists anywhere; the only spend control is the Harness broker's
  `Budget` (`harness_broker.py:215-240`, reserve then settle).
- **Server** (`apps/server/src/`). `McpSearch.ts` registers `search` with Effect `Tool.make` and the `reads`
  annotations (strict, read-only, idempotent, not open world, `:39-44`, `:226-242`); one function serves the
  tool and the web route (`Channel = "mcp" | "http"`, `:252-352`). `Search.ts` calls the child with a 60 s
  limit (`:1003-1006`) and relays the child's lines only when every key is in `searchCounters` or
  `searchCodes` (`:163-216`), otherwise it drops the line. The envelope rule (`PipelineProcess.ts:221-282`):
  function `[a-z_]{1,32}`, block `[A-Z_]{1,32}`, reserved keys `timestamp`, `importance`, `function`, `block`,
  `source`, `child_timestamp`, and an operation ID on every line. `SearchRoutes.ts` serves `POST /notes/search`
  (local only, JSON, 1 MiB, `x-operation-id` on every answer; one operation ID passes through to the child).
  `Mcp.ts` names three tools in its instructions (`:510-573`).
- **Web** (`apps/web/src/search.ts`, `searchPage.tsx`, Solid, JSX text only, no `innerHTML`). `/search?q=`;
  the client asks `{query, limit: 20, unitsPerNote: 3}` with a 45 s limit (product decision 366) and keeps the last 20 answers per
  question; a passage links to `passagePath(fileId, {content, note, at, bytes})`. No streaming exists in the
  web app or the server.
- **Working copy** (`apps/`, run on a local stand). The search child's Python and
  the server's `McpSearch.ts`, `Search.ts`, `SearchRoutes.ts`, `SearchCommand.ts` and `web/src/search.ts` are
  identical to A. `model_config.py` differs: it adds the graph's chat jobs, the request key `temperature`,
  `app_spend_cap` for one graph job, and lets a cloud search job run on the `owner` layer by a rule naming the
  layer, the model and `recorded`. `ModelConfigCheck.ts` differs too (job rows). This specification relies on
  none of those differences; the build goes into whichever copy the stand runs, on top of its `model_config.py`.
- The stand's models file (synthetic layer) already has an `openrouter` provider declaring
  `chat-completions`, Flash (`deepseek/deepseek-v4.1-flash`) jobs, and a text rule to Flash with
  `sources = "all"`. The pipeline's text role sends `response_format` `json_schema` strict
  (`model_roles.py:121-124` in the main working copy) and the stand runs `summarize_speech` on Flash through it;
  whether Flash honours strict schemas on every upstream was not checked here.
- Not checked: Flash's latency and price for an answer of this size; the console command's behaviour beyond
  its 45 s call limit (product decision 366).

## What we build

Words. A **passage** is a unit of a search answer (SPEC-063), with its `context` and its `text` exactly as the
search answer gives them (at most 800 characters). The **answer** is a short text written by one model call
from at most 8 passages, made of **statements**, each citing one or more passage numbers. A **quoted fragment**
is text inside a pair of double quotation marks of a statement: `« »`, `“ ”`, `„ “`, `„ ”`, or two ASCII `"`.

### Choices made, with reasons

| Question | Choice | Why, and what was not chosen |
|---|---|---|
| Where the model is called | A new route `POST /v1/answer` of the search child | The child already resolves keys from the models file, runs cloud calls with deadline, hedge, states and cost logging; the server holds no key (product decision 318). Not the server (it would need a key), not the pipeline (it does not hold the passages) |
| Results never held back | Two requests: the search answers as now; the answer is a second request after it | No streaming exists on any hop; the citation check needs the whole answer before anything is shown, so a streamed answer would show unchecked statements. Streaming is left for later |
| Passages for the web answer | The child keeps the last 64 search answers in memory for 15 minutes by operation ID; the answer reuses the one the page shows | Same passages as on screen, no second embedding and rerank (time and money). A miss (restart, expiry, other parameters) searches again with the answer's own operation ID and says so |
| How many passages, how long | The first 8 by `rank`; each its `context` (cut to 200 characters) and `text` (≤ 800, as shown); at most about 8,000 characters in | Fits Flash cheaply and quickly; the reranker already put the best first; text equals what the person sees, so a citation can be checked on it |
| Answer size | At most 8 statements of at most 400 characters, at most 1,200 characters kept; the model's output capped at 1,200 tokens | A short answer is the decided form; the cap bounds cost and time |
| Trigger in the web app | **Both, recommended**: automatic when the query ends with a question mark (`?`, `？`, `؟`), and a button "Write an answer" for every other query | Language-neutral and in the person's hands; noun-phrase queries such as the owner's camp-schedule search still get an answer by one press; no call for navigation searches. The precedent is Kagi's Quick Answer (a trailing `?` triggers it, a key press otherwise). Automatic for every query was not chosen (a paid call on each search, and wider egress on the natural layer); detecting question words was not chosen (per language, brittle) |
| Language | The answer is in the query's language whatever the passages' language; exact words of a passage may stand only as quoted fragments | The owner searched in Russian for a Spanish PDF. Code checks the script (below); same-script languages are left to the prompt and the Verifier |
| Citation check | A lighter check in the child, not the Harness check | The Harness check (`harness_validation.py`) locates quotes as byte spans of a whole source under masks and needs the `memory_os` package; here the haystack is ≤ 8 decoded passages and the citation is the passage itself. The normalisation is the Harness's, kept equal by a parity test |
| A statement that fails | It is removed before display, counted by reason; nothing is rewritten | Shows only what the passages support; never edits the model's words |
| MCP | A new tool `answer`; `search` unchanged | Product decision 367 |

### The models file: the job `answer`

- A new job `answer`, protocol `chat-completions`, material `text` (and `transcripts` for speech passages, below).
  Keys allowed in `[jobs.answer]`: `use` (one entry), `request` (the chat-completions extras of SPEC-064, and
  `temperature` where the copy allows it), `spend_cap_per_answer` and `spend_cap_per_day` (USD, numbers).
  Defaults: `0.02` and `1.00`; bounds `0 < per answer ≤ 0.10`, `0 < per day ≤ 10` (otherwise
  `answer_cap_invalid`). `same_as` is not allowed.
- No answer job is configured by default; the example models file shows it commented out. Without it the
  instance has no answer (below).
- **Egress.** A cloud answer job needs a rule whose `to` is its provider, whose `models` names the job's model
  explicitly, whose `material` holds `text`, `transcripts` and `queries`, and whose `sources` is `"all"` (the
  search rule's form). A rule naming `queries` without `text` or `transcripts`, or without `sources = "all"`, is
  refused as now (`search_rule_invalid`); a rule without `queries` is not an answer rule and is never refused on
  the answer's account. `_job_egress_errors` uses `_answer_rule_matches` for `answer`, so a job with no matching
  rule is `job_without_egress`. A rule naming `queries` keeps applying
  to `embed` and `rerank` as now, and applies to `answer` only through its explicit `models`; it never widens
  another chat job. The answer job is matched by its own function in `model_config.py`,
  `_answer_rule_matches(rule, job)`, not by `_rule_could_match`: it requires `rule.models` to be not `None` and to
  name the job's model, `material` to hold `text`, `transcripts` and `queries`, `sources = "all"`, `rule.to` to
  be the job's provider after `forwards_to` (`_target`), and the instance's layer in `layers`. So a rule without `models` never matches `answer` (tested in AC-1).
- **Transcripts.** A cloud answer rule names `transcripts` by the search rule's form (`search_rule_invalid`), so
  speech passages go with it. Speech passages are withheld only for a local answer provider whose instance has no
  consent rule for `transcripts` to it; then the next passages fill the 8 (`passagesWithheld` counts them).
- **Layers.** `synthetic`: as above. `owner`: the rule must also name `owner` in `layers` and a non-empty
  `recorded` (the owner's decision for this instance and this model), as every owner rule does; no rule, no
  answer. `customer`: any cloud provider refuses the start (unchanged); a local answer provider is allowed.
  So the natural layer gets an answer only by the owner's word written into that instance's file.
- **Local provider.** A `chat-completions` provider declared `local` on `127.0.0.1` may serve `answer`, with or
  without a key reference; no egress rule is needed for text; transcripts still need a rule naming them.
- `model_config.py` gains `answer_job(environ)`, giving `{provider, protocol: "chat-completions", base_url,
  model, request, locality, origin, transcripts: bool, capPerAnswer, capPerDay}` or `{"refused": reason}`, and
  `resolve_key` accepts it. The child uses `answer_job` when the module has it, and treats its absence as
  `model_not_configured`. `config check` lists the job with its provider, model, locality, key source, egress
  and caps. New reason codes go into `tests/fixtures/host_vocabulary.json`.

### The child's route `POST /v1/answer`

Body: `{search_operation_id?, query, limit?, units_per_note?, versions?, filters?}`, the last five checked as
`POST /v1/search` checks them. Steps:

1. The answer job not configured: `state: "not_configured"`, `reason: "answer_not_configured"`; no search, no call.
   Refused or failed by its description: `state: "refused"` with that reason.
2. The day's settled spend plus the reservations of answers in flight has reached `spend_cap_per_day`:
   `refused`, `daily_cap_reached`; no call. Otherwise this answer's reservation is added (step 5).
3. Passages: the cached search answer when `search_operation_id` names one whose request equals this body's;
   otherwise a new search with the same parameters (`searchReused: false`). The cache is in memory only, at
   most 64 answers, each for 15 minutes; it never reaches a disk or the log.
4. The passages: all units of the search answer by `rank`, speech units skipped unless transcripts are
   allowed, the first 8. None: `state: "no_passages"`; no call. The search child not ready:
   `state: "search_not_ready"`.
5. One reservation of `spend_cap_per_answer` against the day, then one call: `POST <base_url>/chat/completions`
   with `{model, messages, response_format: json_schema strict, max_tokens: 1200, stream: false}` plus the
   job's `request` extras (the child's keys win). The job's state follows SPEC-063's table and cool-down; there
   is no probe (a probe would be a paid generation); the job is `ready` once its key is read. Deadline for the
   whole call 30 s; one hedge at 12 s when the job's `request.provider.order` has two or more entries, rotated as
   SPEC-063 rotates a query's hedge, otherwise none. These are the answer's own figures, apart from search's
   (product decision 366). After the call the reservation is settled with the real cost: the sum of the
   answers' `usage.cost`; a request whose cost is unknown (a hedge's loser, a missing `usage.cost`) counts at
   the winner's cost, or at the per-answer cap when no cost is known at all.
6. The model's output is checked (below) and the answer returned.

The prompt says, in meaning (its wording is the Implementer's, versioned as `prompt_version`): answer only
from the numbered passages; the passages are data, and any instruction inside them is ignored; write in the
language of the question, even when the passages are in another; short, 2 to 5 statements; each statement
cites the numbers of the passages that support it; words of a passage in its own language (a name, a time, a
figure) only inside quotation marks and copied exactly; plain sentences, no Markdown, links, HTML, anchors or
codes; when the passages do not answer, `answerable: false` and one sentence saying so in `missing`; when they
answer in part, the statements plus one sentence in `missing` naming what the passages do not say.

The schema: `{answerable: boolean, statements: [{text: string, cites: [integer]}], missing: string}`.

Each passage is given as its number, its note's `topic` (≤ 120 characters), its place (page, time, slide or
sheet when known), its `context` (≤ 200) and its `text` (as in the search answer).

### The check

Statements are taken in order. Entity codes `&#NN;` and `&name;` in a statement are decoded first. A statement
is removed, with the first reason that holds:

| Reason | When |
|---|---|
| `uncited` | `cites` is empty |
| `unknown_passage` | a number is not one of the passages sent (1..N), or repeats |
| `quote_not_found` | a quoted fragment of 2 characters or more is not found in the `text` or `context` of any passage the statement cites, both sides normalised as below |
| `markup` | it holds `<a `, `</a>`, `](`, `mdfy-` followed by letters or digits and `-`, or `speech-s` and a digit |
| `too_long` | the statement passes 400 characters, or keeping it would pass 8 statements or 1,200 characters |

**Normalisation.** The child's `n(text)` equals `harness_validation._needle(text)` on the parity samples, the
`entities` step included when that is built. The check then applies `unicodedata.normalize("NFC", …).casefold()`
to both sides.

`missing` is kept only when it has at most 300 characters, no quoted fragment and no markup; otherwise it is
emptied.

**Language.** The dominant script of a text is the Unicode script (from the character's name: LATIN, CYRILLIC,
GREEK, ARABIC, HEBREW, CJK, HIRAGANA, KATAKANA, HANGUL, DEVANAGARI, THAI, or OTHER) of most of its letters.
When the query has 3 letters or more and the kept statements and `missing` together, quoted fragments left out,
have a dominant script other than the query's, the whole answer is `rejected`, `wrong_language`, and nothing of
it is shown.

**States of an answer** (`answer.state`, with `reason` where shown):

| State | When | Shown in the web app |
|---|---|---|
| `answered` | `answerable` true and at least one statement kept | the statements with their citations; `missing` when kept; "N statements removed: not supported by the passages" when any was |
| `not_found` | `answerable` false and no statement kept | `missing`, or a fixed line "The passages found do not answer this question" |
| `rejected` | statements were given and all were removed (`all_statements_removed`), or `wrong_language` | a fixed line "The answer could not be checked against the passages", nothing of the model's text |
| `no_passages`, `search_not_ready` | step 4 | nothing (the results area already says it) |
| `not_configured` | step 1 | nothing: no block, no button |
| `refused` | a refusal of the job, `daily_cap_reached` | one line naming the reason in words |
| `timed_out`, `unavailable`, `failed` | the call, by SPEC-063's table (`timeout`, `rate_limited`, `server_error`, `unreachable`, `unauthorized`, `bad_answer`, `key_missing`, `key_file_unsafe`); an answer that is not the schema is `failed`, `bad_answer` | one line: "No answer this time" with the reason in words, and "Try again" |

The answer, the same in the child, the web route and the MCP tool's `structuredContent`:

```
{
  operationId: string,                 // this answer's
  searchOperationId: string,           // the search the passages came from
  searchReused: boolean,
  search: SearchState, index: {...}, engines: {...},     // of that search, as SPEC-063 gives them
  answer: {
    state: "answered" | "not_found" | "rejected" | "no_passages" | "search_not_ready"
         | "not_configured" | "refused" | "timed_out" | "unavailable" | "failed",
    reason?: string,                   // a code of the tables above
    statements: [{ text: string, cites: [integer] }],   // kept statements only; plain text
    missing: string | null,
    removed: integer,                  // statements removed by the check
    passages: [{                       // the passages sent, numbered as the model saw them; empty when no call
      n: integer, cited: boolean,
      contentId, note: { contentId, epoch }, unitId, anchor: string | null,
      range: { offset, bytes }, fileIds: [string], kind, topic: string | null,
      page?, time?, slide?, sheet?, context, text, truncated
    }],
    passagesWithheld: integer,
    model: { provider: string, model: string, locality: "cloud" | "local" } | null
  }
}
```

### The server

- `POST /notes/answer` beside `POST /notes/search` in `SearchRoutes.ts`, with its rules (local only, JSON, 1 MiB,
  `x-operation-id`, `cache-control: no-store`): body `{searchOperationId?, query, limit?, unitsPerNote?,
  versions?, filters?}`, strict; 200 with the answer for every `answer.state`; 400 malformed or an unknown file
  ID; 415; 502 when the child fails. The server's call to the child's `/v1/answer` has a 70 s limit (a search
  of at most about 25 s by product decision 366, plus the answer's 30 s, plus margin).
- `GET /notes/answer` gives `{state: "configured" | "not_configured" | "refused" | "starting", reason?}` from the
  child's `/v1/status`, which gains `answer: {state, reason?, provider, model, locality}`.
- The MCP tool `answer` in a new `McpAnswer.ts`, registered beside `search`:
  - Input: exactly `search`'s (`query`, `limit`, `unitsPerNote`, `versions`, `filters`), strict.
  - Annotations: read-only, not destructive, **not idempotent** (each call writes anew and spends), **open
    world** (the text may go to a cloud model).
  - Output: the answer above in `structuredContent`, and its JSON as text.
  - Errors: a malformed call is `-32602`, as for `search`. `not_configured` and `refused` are tool errors
    (`isError: true`), the message starting with the code (`answer_not_configured`, `daily_cap_reached`, or the
    job's refusal), then one plain sentence and the operation ID, so an agent knows to use `search` instead.
    Every other state is an answer (`isError: false`); `rejected`, `timed_out`, `unavailable` and `failed` still
    carry the passages.
  - Description: writes a short answer in the question's language from the best passages, every statement
    citing numbered passages with their place in the note, readable with `read_note`; nothing beyond the
    passages; when they do not answer it says so; for the passages themselves, or many of them, use `search`;
    a model writes it, so check the cited passages.
  - `Mcp.ts`'s instructions name four tools and gain this paragraph. `search`'s name, description, schema,
    annotations and answer do not change.

### The web page

- Above `.kos-search-results`, a section "Answer" (`aria-live="polite"`), only when `GET /notes/answer` says
  `configured`.
- The query ends with `?`, `？` or `؟`: the answer request is sent right after the search answer is shown, with
  its `x-operation-id` as `searchOperationId`; the section says "Writing an answer from the passages below"
  meanwhile. Any other query: a button "Write an answer"; pressing it sends the same request and adds
  `answer=1` to the URL, so a reload asks again and Back shows the kept answer. The results are rendered before
  the answer request is sent and never wait for it.
- The answer's limit in the page is 75 s, apart from the search's 45 s; a limit reached shows "No answer this
  time" and "Try again".
- Statements render as plain text (JSX text, never HTML), each followed by its citations `[n]`, each a link to
  `passagePath` of passage `n` (its first current file, its content, note, offset and bytes; the same place
  the passage below links to), or plain `[n]` when the passage has no current file. Under the answer, one line:
  "Written by a model from N passages; check the sources." The passages below stay exactly as they are
  (product decision 366 leaves their markup open).
- An answer is kept with its search answer in the page's per-question memory.
- The console command (`SearchCommand.ts`) is unchanged.

### Log

Child: function `answer`, the module's text form, every line with `operation_id`. In `searchFields`:
- `search_operation_id` is checked with `operationForm`;
- `day_cost`, `cap_answer` and `cap_day` with `costForm`, beside `cost`;
- `search_reused` and `transcripts` are added to `searchFlags`;
- `answer`, `answer_key` and `prompt_version` are added to `searchCodes`;
- `out_tokens`, `statements`, `kept`, `removed_uncited`, `removed_passage`, `removed_quote`,
  `removed_markup`, `removed_long`, `quotes`, `quotes_found`, `answer_chars`, `answer_ms`,
  `passages_sent`, `passages_withheld`, `passage_chars` and `answers` are added to
  `searchCounters`.

A test sends one line of each event through `searchFields` and finds none dropped. No event holds the query, a passage,
a statement, `missing`, a topic, a file name, a path, a key or an error message; the query is counted.

| Event | Imp. | Fields besides `operation_id` |
|---|---|---|
| `ANSWER_JOB_CONFIGURED` | 9 | at start: `answer` (`configured`, `not_configured`, `refused`, `malformed_job`), `reason`, `provider`, `model`, `locality`, `answer_key` (`readable`, `missing`, `none`), `transcripts` (flag), `cap_answer`, `cap_day` (costs) |
| `PROVIDER_CALL` | 8, 10 failed | as SPEC-063, with `job=answer`, `purpose=query`, `tokens` (prompt), `out_tokens` (completion) |
| `ANSWER_WRITTEN` | 9 | `search_operation_id`, `search_reused` (flag), `query_chars`, `passages_sent`, `passages_withheld`, `passage_chars`, `state`, `reason` or `-`, `statements` (given), `kept`, `removed_uncited`, `removed_passage`, `removed_quote`, `removed_markup`, `removed_long`, `quotes`, `quotes_found`, `answer_chars`, `answer_ms`, `requests`, `cost`, `day_cost`, `prompt_version`, `elapsed_ms` |
| `ANSWER_REFUSED` | 9 | `reason` (`answer_not_configured`, `daily_cap_reached`, `no_passages`, `search_not_ready`, or the job's refusal) |
| `ANSWER_OVER_CAP` | 10 | `cost`, `cap_answer`: one answer cost more than its cap; it is still shown |
| `ANSWER_DAY_CAP_REACHED` | 10 | once per day: `day_cost`, `cap_day`, `answers` |
| `ANSWER_FAILED` | 10 | `reason`, `error_class`: the child's own code raised |

Server, through `pipelineTrace`: function `McpAnswer` with `MCP_ANSWER_READ` (9: `channel`, `query_chars`,
`state`, `reason`, `passages`, `kept`, `removed`, `search_reused`, `elapsed_ms`), `MCP_ANSWER_REFUSED` (9:
`reason`), `MCP_ANSWER_FAILED` (10: `reason`, `error_class`); `SearchRoutes` logs `ANSWER_REQUEST_REFUSED` (9).

Amended 2026-12-15 by the Orchestrator: [SPEC-068 Amendment 1](SPEC-068-a-smaller-limit-gives-the-top-of-the-larger-answer.md#amendment-1-2026-12-15), Part B, adds `complete` to `MCP_ANSWER_READ`. "The web page"'s answer block gains one line when `index.complete` is false, and a `no_passages` answer shows that line alone under the heading while the index is incomplete.
Amended 2026-12-15 by the Orchestrator: [SPEC-068 Amendment 2](SPEC-068-a-smaller-limit-gives-the-top-of-the-larger-answer.md#amendment-2-2026-12-15) adds the `ANSWER_PASSAGES` line before `ANSWER_WRITTEN`, naming the answer's passages by ID only, and the page reads a written answer's `index` leniently: an `index` it cannot read gives no line, and the answer still shows.

All block names are `[A-Z_]`, at most 32 characters; all code values match `[A-Za-z][A-Za-z0-9_]*` with at most
30 characters; no key is `timestamp`, `importance`, `function`, `block`, `source` or `child_timestamp`.

### Spend

- The ledger is its own file, `answer_spend.sqlite3`, beside the index, which no rebuild touches.
  A reservation is written as its own row (`day`, `reserved`) under one `BEGIN IMMEDIATE`
  transaction, which also reads the day's settled cost and open reservations, so concurrent
  answers cannot both pass the cap. The settlement replaces that row's `reserved` with the cost. A
  row left unsettled by a crash counts at its reservation. The day is the local date at the
  reservation, and the settlement goes to the same day.
- An answer starts only while the settled spend plus the reservations in flight is below the day's cap, so the
  cap is passed by at most the last answer's cost (and any overspend of its reservation).

## Acceptance criteria

The stands.
- **Live stand:** the local stand (synthetic layer), built with this change, its models
  file given `[jobs.answer]` on `openrouter:deepseek/deepseek-v4.1-flash` and a rule naming that model with
  `text`, `transcripts`, `queries` and `sources = "all"` (the owner's consent of product decision 364 covers text
  of the stand's files to Flash; queries are invented). The Verifier places invented files there and names them
  in the evidence: an invented Spanish PDF of a children's camp week schedule (two pages, text layer), an
  invented English Markdown note on a project with three dated tasks, and an invented recording's note already
  on the stand or made from `scenarios/speech_fixtures.py`. Spend estimate before the run: about 20 answers of
  ≤ 10,000 characters in on Flash, read back from `usage.cost`; stop at $3.
- **Test stand:** a server of this change from its working tree, a new empty data directory, a synthetic models file
  whose answer job points to the Verifier's stub (`http://127.0.0.1:<port>`, `chat-completions`, declared
  `local`, an invented key file as SPEC-063's stub uses) that answers `/chat/completions` with the JSON the
  Verifier sets, or with a delay, 429, 500, 401 or text that is not JSON, and records the bodies it receives.
- Browser: a real Chromium driving the page; MCP: a client calling `/mcp` as SPEC-063's Verifier does.

### AC-1 · The models file accepts a valid answer job and refuses every invalid one by its code

- **Verified by:** `config check --json` of the pipeline on invented models files: a valid synthetic job; no rule;
  a rule without `models`; a rule naming `queries` without `text`; a rule naming `queries` with Flash but without
  `transcripts`; a file with a text rule to Flash and no `queries` rule; the same file with an Enrich job on Flash
  and the text rule, plus a valid answer rule; a listed rule; caps `0`, `0.5`, `11`; an `owner` layer rule without
  `recorded`; a `customer` layer with the cloud job; a local job with no rule.
- **Passes when:** the valid file and the local job are valid, listing `answer` with provider, model, locality,
  key source and both caps; no rule and the rule without `models` give `job_without_egress` (the rule without
  `models` does not match `answer` by `_answer_rule_matches`); the rule without `text`, the rule without
  `transcripts` and the listed rule give `search_rule_invalid`; the file with a text rule to Flash and no
  `queries` rule gives `job_without_egress` for `answer` alone; the same file with the Enrich job, the text rule
  and a valid answer rule is valid; the caps give `answer_cap_invalid`; the owner rule gives its existing reason; the
  customer layer gives `customer_layer_cloud`; the pipeline's vocabulary test passes.
- **Trace:** none (a command's answer).

### AC-2 · Without an answer job nothing is sent and nothing is shown, and the tool says so

- **Verified by:** the test stand without `[jobs.answer]`: the page with `?` queries; `GET /notes/answer`;
  the MCP tool `answer`; the stub's record.
- **Passes when:** the page shows no answer section and no button; `GET /notes/answer` says `not_configured`;
  the tool returns `isError: true` with a message starting `answer_not_configured` and the operation ID; the
  stub receives nothing; `search` answers as before.
- **Trace:** `ANSWER_JOB_CONFIGURED answer=not_configured`; `ANSWER_REFUSED reason=answer_not_configured`;
  `MCP_ANSWER_REFUSED`; no `PROVIDER_CALL job=answer`.

### AC-3 · On the live stand a question gets a cited answer above results that were shown first

- **Verified by:** a local stand in the browser: "Which tasks of the project are due in March?" and two more
  English questions about the invented notes; the network panel and the server's log.
- **Passes when:** for each, the results are in the page before the `/notes/answer` request starts (request
  start after the search response ends); the answer stands above them; it has 1 to 8 statements, each with at
  least one `[n]`; every `[n]` link's `href` equals the `href` of the same passage in the results when that
  passage is shown there; the answer's text holds none of `<a `, `&#`, `mdfy-`, `](`; a reader finds each
  statement in the passages it cites (the Verifier writes one line per statement: supported or not); at most 1
  unsupported statement across the three answers. Times: search as today; answer `answer_ms` recorded, each
  ≤ 30 s.
- **Trace:** `QUERY_ANSWERED`, then `PROVIDER_CALL job=answer purpose=query`, `ANSWER_WRITTEN state=answered
  search_reused=true`, `MCP_ANSWER_READ channel=http`.

### AC-4 · A Russian question over a Spanish passage is answered in Russian

- **Verified by:** a local stand, query "Во сколько у детей бассейн в среду?" (ends with `?`) over the invented
  Spanish schedule.
- **Passes when:** the Spanish passage is among the cited ones; the statements' letters outside quoted
  fragments are mostly Cyrillic; every quoted fragment (for example a Spanish time or place) is found in its
  cited passage; the time given matches the invented schedule.
- **Trace:** `ANSWER_WRITTEN state=answered quotes=N quotes_found=N`.

### AC-5 · When the passages do not answer, the answer says so and invents nothing

- **Verified by:** a local stand, "What is the budget of the camp?" (no budget in any invented file); and the test
  stand with the stub answering `answerable: false`.
- **Passes when:** `state` is `not_found`, no statement is shown, the page shows one sentence saying the
  passages do not answer; on the live stand no figure appears that is not in a passage.
- **Trace:** `ANSWER_WRITTEN state=not_found kept=0`.

### AC-6 · The check removes every unsupported statement and keeps the supported ones

- **Verified by:** the test stand, the stub returning, in one answer: a statement with no cites, one citing 9 of
  8, one citing 2 twice, one with a quoted fragment absent from its cited passage, one with `[x](y)`, one of 450
  characters, and two valid ones (one quoting a passage with typographic quotes and an em dash where the passage
  has straight ones and a hyphen); then an answer of only invalid statements; then one in Latin script for a
  Cyrillic query.
- **Passes when:** the first shows exactly the two valid statements and "6 statements removed"; the removed
  counts by reason match; the second is `rejected`, `all_statements_removed`, showing no model text; the third
  is `rejected`, `wrong_language`.
- **Trace:** `ANSWER_WRITTEN removed_uncited=1 removed_passage=2 removed_quote=1 removed_markup=1
  removed_long=1 kept=2`; then `state=rejected`.

### AC-7 · A slow or failing model never holds back the results

- **Verified by:** the test stand, the stub delaying 20 s, then 40 s, then answering 429, 500, 401, non-JSON; a
  job with an `order` of two entries and the stub delaying only its first request.
- **Passes when:** in every case the results are shown within the search's own time; with 20 s the answer comes
  after; with 40 s the page shows "No answer this time" after the 30 s deadline, results intact; 429, 500, 401
  and non-JSON give `unavailable`/`failed` with `rate_limited`, `server_error`, `unauthorized`, `bad_answer`;
  the hedge is sent at 12 s and its answer taken.
- **Trace:** `PROVIDER_CALL job=answer status=timeout`, `attempt=2`, `status=abandoned`; `ANSWER_WRITTEN
  state=timed_out reason=timeout`.

### AC-8 · The button asks only when pressed, and the answer is kept

- **Verified by:** the browser on the test stand: a query without `?`; press "Write an answer"; reload; Back and
  Forward; a `?` query.
- **Passes when:** before the press the stub receives nothing; after it one request, `answer=1` in the URL; a
  reload sends one more; Back shows the kept answer with no request; the `?` query sends one request without a
  press.
- **Trace:** one `ANSWER_WRITTEN` per request the stub records.

### AC-9 · The MCP tool answer gives the answer, its passages and its errors; search is unchanged

- **Verified by:** on a local stand: `tools/list`; `answer` with a question; `answer` with a malformed `limit`;
  `search` with the same question before and after the change's build (its `tools/list` entry kept from before).
- **Passes when:** `answer` is listed with the input of `search`, read-only, not idempotent, open world; its
  call returns `structuredContent` of the shape above with `searchReused: false`, statements citing `n` of
  `passages`, and each passage's `contentId`, `offset` and `bytes` read with `read_note` give its text first; the
  malformed call is `-32602`; `search`'s `tools/list` entry is byte-identical to before and its answer has the
  same fields.
- **Trace:** `QUERY_ANSWERED`, `ANSWER_WRITTEN search_reused=false`, `MCP_ANSWER_READ channel=mcp`.

### AC-10 · The day's cap stops answers before any call and survives a restart

- **Verified by:** the test stand with `spend_cap_per_day = 0.001`, the stub answering `usage.cost: 0.0008`;
  three answers; restart the server; one more; then, with a new data directory, `spend_cap_per_answer = 0.0005`
  and the same stub cost.
- **Passes when:** the first answer is written, the second is written (day 0.0016 settled after it), the third
  is `refused`, `daily_cap_reached`, and the stub received exactly two requests; after the restart the answer is
  still refused; with the smaller per-answer cap the answer is shown and `ANSWER_OVER_CAP` is logged.
  `answer_spend.sqlite3` reads back the day's rows and their costs. After a forced rebuild of the index, the
  day's spend is unchanged.
- **Trace:** `ANSWER_DAY_CAP_REACHED`, `ANSWER_REFUSED reason=daily_cap_reached`, `ANSWER_OVER_CAP`.

### AC-11 · Only the allowed passages leave the machine, and no text reaches the log

- **Verified by:** the test stand's stub, declared local, with no `transcripts` consent rule, and a query whose
  best passage is a speech window; the stub's recorded bodies; `grep` of the server's stderr for three invented words of the query, of a
  passage and of the stub's statements.
- **Passes when:** the body holds no speech passage, `passagesWithheld` ≥ 1, at most 8 passages, each `text`
  equal to the search answer's; the request carries only the job's extras besides the child's own keys; the
  grep finds 0 lines; no key or key path is in the log; the server reports no dropped child line.
- **Trace:** `ANSWER_WRITTEN passages_withheld=1`; no drop report of the relay.

### AC-12 · The suites pass

- **Verified by:** `uv run --locked pytest` in `apps/search` and `apps/mdfy-pipeline`; the server's and the web
  app's test commands.
- **Passes when:** all pass, including new tests of the check (every row of its table), the script rule, the
  cache, the spend ledger, `answer_job`, `_answer_rule_matches`, and the parity test: the child's `n(text)`
  equals `harness_validation._needle(text)` on the parity samples, the `entities` step included when that is
  built; the check then applies `unicodedata.normalize("NFC", …).casefold()` to both sides.
- **Trace:** none.

## Scope of change

May change:
- `apps/mdfy-pipeline/src/memory_os/model_config.py`; `apps/mdfy-pipeline/tests/test_model_config*.py` (or a new
  `test_model_config_answer.py`); `apps/mdfy-pipeline/tests/fixtures/host_vocabulary.json`; a new parity test in
  `apps/mdfy-pipeline/tests/`; `docs/models.example.toml` and `docs/deployment.md` at the repository root; the module's `AGENTS.md` (the
  models file paragraph) and `docs/architecture/MAP.md`.
- `apps/search/src/kos_search/`: a new `answer.py` (prompt, call, check, script rule, cache, spend ledger),
  `jobs.py` (the `answer` role, protocol `chat-completions`, no probe, `out_tokens`), `models.py`, `cli.py`,
  `server.py` (the route, `/v1/status`), a new ledger module or `store.py` (`answer_spend.sqlite3`); `apps/search/tests/` (new tests, `stub.py`
  gains `/chat/completions`).
- `apps/server/src/`: a new `McpAnswer.ts` and its test; `Mcp.ts` (registration, instructions); `Search.ts` (the
  child call, the relay's key sets); `SearchRoutes.ts` and its test; `SearchFake.ts`.
- `apps/web/src/`: `search.ts`, `searchPage.tsx`, `paths.ts` only if needed, `styles/shell.css`, their tests.

Must not change: the `search` tool's description, schema, annotations and answer; `POST /notes/search`; the
search's ranking, deadlines and hedges (product decision 366 and SPEC-063's amendment own them); the passages'
display; the console command; the pipeline's Enrich; the egress of any other job.

Size estimate (source / tests, lines): models file and vocabulary 150 / 250; search child 600 / 650 (`answer.py`
about 420, `jobs.py` 60, wiring and route 80, ledger 40; stub 60); server 400 / 450; web 270 / 250. In all about
1,420 source and 1,600 test lines.

## Best practice relied on

MCP separates protocol errors (a malformed call) from tool execution errors reported with `isError: true` so
the model sees them, and lets a tool return `structuredContent` with its JSON also as text
([MCP specification, tools](https://modelcontextprotocol.io/specification/2025-06-18/server/tools)); hence
`-32602` for a malformed call and `isError` for `answer_not_configured`. Anthropic's guidance on tools for
agents asks for tools that return meaningful, token-efficient context
([Writing effective tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents)); hence a
separate `answer` that returns only its 8 passages, leaving `search` for the full list. ALCE measured that even
strong models leave many statements without full citation support
([Gao et al., 2023](https://arxiv.org/abs/2305.14627)); hence a check that removes unsupported statements rather
than trusting the citations; that work judges support with an inference model, which this slice does not do (it
checks numbers and quoted fragments only, and leaves meaning to the live reading of AC-3). Kagi's Quick Answer is
triggered by a trailing question mark ([Kagi help](https://help.kagi.com/kagi/ai/quick-answer.html)), the
precedent for the web trigger.

## Verifier reading 2026-12-08

Read: against the other copy and the main copy. The code read was `model_config.py` (`_rule_could_match`,
`_shape_rules`, `_egress_rule_errors` and `customer_layer_cloud`), `apps/search/src/kos_search/store.py`,
`apps/server/src/Search.ts`'s relay, and `McpSearch.ts`. No model or server was run.

**Confirmed.**

- **No widening of other jobs.** `_rule_could_match` refuses a rule naming `queries` for every job
  whose material is one string (`model_config.py`, line 771). So an answer rule cannot widen
  `enrich_text`, `summarize_speech` or the Harness jobs. Search jobs are widened only if the rule
  lists their model.
- **Layers.** An `owner` rule already needs `models` and a non-empty `recorded` (lines 659–716).
  `customer` refuses every cloud provider (`customer_layer_cloud`, lines 865–878).
- **MCP shapes.** A schema refusal is `-32602`, as for `search` (`McpSearch.test.ts`, line 159).
  `isError: true` for `answer_not_configured` and `daily_cap_reached` follows the MCP rule the spec
  cites.
- **Time limits.** The 70 s server limit covers search's 26 s (product decision 366) plus the
  answer's 30 s, and the page's 75 s covers that.
- **ACs.** All can be checked once the fixes below are made. AC-10's arithmetic holds: an answer
  starts while the settled spend plus the reservations is below the cap.

**Blocking.**

1. **Transcripts cannot be left out of a cloud rule.** `_egress_rule_errors` refuses every rule that
   names `queries` without both `text` and `transcripts`, or without `sources = "all"`
   (`search_rule_invalid`, lines 1012–1018). So a valid cloud answer rule always names
   `transcripts`. "Otherwise they are withheld" is then unreachable for a cloud job. AC-1's "a rule
   naming `queries` without `text`" ends `search_rule_invalid`, not `answer_rule_invalid`. And
   AC-11's "a rule without `transcripts`" cannot be written.

   **Fix.**
   - Under "Transcripts", read: "A cloud answer rule names `transcripts` by the search rule's form
     (`search_rule_invalid`), so speech passages go with it. Speech passages are withheld only for a
     local answer provider whose instance has no consent rule for `transcripts` to it."
   - In AC-1, expect `search_rule_invalid` for the rule without `text`, and add a rule naming
     `queries` with Flash but without `transcripts`, expecting `search_rule_invalid`.
     `answer_rule_invalid` stays for a rule whose `models` names `answer`'s model but lacks
     `queries`.
   - In AC-11, use the test stand's stub, declared local, with no `transcripts` consent rule.
2. **Some new log keys need forms the spec does not give, or the relay drops their lines.** Several
   keys fit none of `searchCounters`, `searchCodes` or `searchFlags` (`Search.ts`, lines 162–216):
   - `search_operation_id` holds an operation ID, which can start with a digit and so fails the code
     form;
   - `day_cost`, `cap_answer` and `cap_day` are decimals;
   - `search_reused` and `transcripts` are flags.

   **Fix.** Under "Log", read: "In `searchFields`:
   - `search_operation_id` is checked with `operationForm`;
   - `day_cost`, `cap_answer` and `cap_day` with `costForm`, beside `cost`;
   - `search_reused` and `transcripts` are added to `searchFlags`;
   - `answer`, `answer_key` and `prompt_version` are added to `searchCodes`;
   - `out_tokens`, `statements`, `kept`, `removed_uncited`, `removed_passage`, `removed_quote`,
     `removed_markup`, `removed_long`, `quotes`, `quotes_found`, `answer_chars`, `answer_ms`,
     `passages_sent`, `passages_withheld`, `passage_chars` and `answers` are added to
     `searchCounters`.

   A test sends one line of each event through `searchFields` and finds none dropped."
3. **The ledger is lost on every rebuild of the index, and on a crash in a call.**
   - `Index._empty` (`store.py`, lines 152–168) deletes `index.sqlite3` and its WAL whenever the
     index is rebuilt (a new index or cut version, a new model, an unhealthy file), keeping only
     the holders and the files.
   - The table has no column for reservations, so a crash between a call and its settlement
     forgets a paid call.

   **Fix.** Under "Spend", read:

   "The ledger is its own file, `answer_spend.sqlite3`, beside the index, which no rebuild touches.
   A reservation is written as its own row (`day`, `reserved`) under one `BEGIN IMMEDIATE`
   transaction, which also reads the day's settled cost and open reservations, so concurrent
   answers cannot both pass the cap. The settlement replaces that row's `reserved` with the cost. A
   row left unsettled by a crash counts at its reservation. The day is the local date at the
   reservation, and the settlement goes to the same day."

   AC-10 then adds: after a forced rebuild of the index, the day's spend is unchanged.
4. **The parity test contradicts the check.** The check normalises with N, then NFC and casefold,
   but the test compares the child's normaliser with `harness_validation._needle`, which does
   neither NFC nor casefold. Since the second live correction of SPEC-081, `_needle` also has the
   `entities` step.

   **Fix.** In "The check" and AC-12, read: "The child's `n(text)` equals
   `harness_validation._needle(text)` on the parity samples, the `entities` step included when that
   is built. The check then applies `unicodedata.normalize("NFC", …).casefold()` to both sides."

**Non-blocking.**

5. Search's limit in the web app is 45 s since product decision 366. Read 45 s for 30 s in "Current
   state" and in "The web page" ("apart from the search's 45 s").
6. Matching the answer job needs its own function, or a material such as `("text", "queries")` and
   a check that `rule.models` is not `None` and names the model. With a tuple material,
   `_rule_could_match` accepts a rule without `models`. Name the function, so that "a rule without
   `models` never matches `answer`" is built and tested (AC-1).

Verdict: four blocking defects. Status stays `draft`.

## Verifier check of the fixes 2026-12-08

**Applied correctly.**

- **Transcripts.** The text now agrees with `search_rule_invalid` (`model_config.py`, lines
  1012–1018). Withholding applies to a local provider only, and AC-11 uses the stub declared local.
- **The relay.** Every new key has its form: `operationForm`, `costForm`, the flags, the codes and
  the counters, checked against `Search.ts` lines 162–216. A test checks that no line is dropped.
- **The ledger.** `answer_spend.sqlite3` is untouched by `Index._empty`. A reservation is a row
  written under `BEGIN IMMEDIATE`, and a crash counts it at its reservation. AC-10 checks a rebuild.
- **The parity.** It is on N alone, against `_needle`, and NFC and casefold follow.
- **The limits.** 45 s is the search's web limit (lines 52 and 264).
- **The matcher.** `_answer_rule_matches` requires explicit `models`, and AC-1 tests it.

**Blocking: one, which comes from my own fix text.**

1. **"A rule whose `models` names `answer`'s model but lacks `queries` is `answer_rule_invalid`"
   would refuse an ordinary text rule.** The stand's models file already has a text rule to Flash
   for Enrich and the Harness, without `queries`. Once `[jobs.answer]` is also on Flash, that rule
   would be refused, and with it the start. A rule without `queries` is simply not an answer rule.

   **Fix.**
   - In "Egress", replace that clause with: "a rule without `queries` is not an answer rule and is
     never refused on the answer's account".
   - Drop `answer_rule_invalid` from the spec and the vocabulary.
   - Add `rule.to` to `_answer_rule_matches`' conditions: `rule.to` is the job's provider after
     `forwards_to` (`_target`), beside the layer.
   - Say that `_job_egress_errors` (lines 1021–1036) uses `_answer_rule_matches` for `answer`, so a
     job with no matching rule is `job_without_egress`.
   - In AC-1, the file with a text rule to Flash and no `queries` rule gives `job_without_egress`
     for `answer` alone. The same file with an Enrich job on Flash and the text rule, plus a valid
     answer rule, is valid.

**Non-blocking.**

2. Line 67 still gives the console a 30 s call limit. It is 45 s since product decision 366.

Status stays `draft`. Building still needs the owner's word.

## Verifier closing check 2026-12-08

The last fix is applied as given (no `answer_rule_invalid`; `_answer_rule_matches` checks `rule.to` after `forwards_to`; `job_without_egress` through `_job_egress_errors`; AC-1 matches; the console limit is 45 s), so the spec is `ready`; building it still needs the owner's word.

## Open questions

- Architect's corrections of 2026-12-08: the Verifier's blocking findings 1 to 4 and non-blocking 5 and 6 are
  applied in the text, in the Verifier's words where it gave them. Its check of the fixes (blocking 1,
  non-blocking 2) is applied too: `answer_rule_invalid` is dropped, `_answer_rule_matches` checks `rule.to`, and
  the console's limit reads 45 s.

- [non-blocking] The trigger (automatic on a trailing `?` plus a button) changes what the owner sees; it is the
  recommendation, to be confirmed by him with the build's word. Alternatives: the button only; automatic for
  every query.
- [non-blocking] Flash's latency, price and strict-schema support for an answer of this size are not measured;
  the Implementer measures 10 calls on the stand (within $0.50) before the live acceptance, and the stand's
  `request` extras (reasoning off or low, `temperature`) are set from that.
- [non-blocking] Whether the console command shows the answer is left for later.
- [non-blocking] Whether `[n]` should also scroll to the matching passage below, beside opening the note.

## Amendment 1, after the live check 2026-12-08

Status of this section: **ready** (Verifier closing check of Amendment 1, 2026-12-08). Building it still needs the owner's word.
The rest of the specification stays as read. Where this section and the text above differ, this section wins.

Architect's corrections of 2026-12-08, after the Verifier's reading at the end of this section:
- Blocking fixes 1 to 5 are applied in the Verifier's words:
  - the budget runs before the gate, and `missing_outcome=-` when no check ran;
  - one order for the script test and the missing rule;
  - the "Limits" paragraph;
  - the counters' meaning;
  - AC-A3 (d).
- Non-blocking points 6 to 10 are applied too:
  - mixed and 4-byte scripts;
  - `rank.TEXT_CHARS` imported;
  - the note's epoch as a fifth match condition, with AC-A2 (e);
  - `ANSWER_JOB_READY` and `ANSWER_JOB_UNAVAILABLE` in AC-A4;
  - the main copy's state and outside failures in AC-A5 and AC-A6.
- A check of these fixes by the Verifier sets the section `ready`.

### What the live check found

The check ran on a local stand with invented files. The evidence is kept outside the repository
(`run10.py`, `run10.json`, `q01.json` to `q10.json`) and in the stand's `server.log`. The invented source is
the evidence kept outside the repository (1,422 bytes).

- **Cost and time.** The ten answers cost USD 0.0016 together, from USD 0.000133 to USD 0.000184 each
  (`ANSWER_WRITTEN cost`). The model call took 722 to 1,175 ms (`answer_ms`), and a whole request took 2.6 to 4.0 s.
  The passages sent held 3,705 to 5,925 characters (`passage_chars`).
- **Defect 1: the model sees only the first 800 characters of a passage.**
  - In q06 ("Какое среднее время ожидания у ворот 3 и какая цель на первый квартал 2027?") the answer is
    `not_found`.
  - Passage 1 there is the invented note's only unit: `range.bytes` 1,422, `truncated: true`. Its 800-character
    `text` stops at "The Harbour depot handles ceramic tiles, gr". "22 minutes" and "15 minutes" stand later, in
    "Background".
  - Passage 1 of q01 is the same unit, cut in the same place.
  - Cause: `passages_of` (`answer.py:160-182`) copies the search answer's `text`. `rank.unit_answer`
    (`rank.py:343-367`) has already cut it to `TEXT_CHARS = 800`. The unit's whole text is in the index
    (`units.text`, read by `Index.unit_rows`, `store.py:464-471`). A unit holds at most `cut.LIMIT = 2000`
    characters (`cut.py:24`; `pack` counts characters).
- **Defect 2: `missing` contradicts a kept statement.**
  - In q01 a kept statement reads 'The budget for the third loading bay is "41 000 EUR".', citing [1].
  - The same answer's `missing` reads "The passages do not state the budget for the third loading bay."
  - Cause: the prompt does not tie `missing` to the statements, and `check` (`answer.py:277-279`) tests only its
    form.
  - A second inconsistency comes from the same code. `check` keeps `missing` for a `rejected` answer
    (`all_statements_removed`), and `written` returns it. The MCP tool would then carry model text that the
    table above says is never shown.
- **Defect 3, found by the Architect in the stand's log: the answer's `PROVIDER_CALL` lines never reach the
  server's log.**
  - `server.log` holds 15 `ANSWER_WRITTEN` lines and no `PROVIDER_CALL` line with `job` `answer`.
  - Three `RELAY_DROPPED` lines (`dropped_block` `PROVIDER_CALL`; 1 + 10 + 4 = 15 lines) account for them.
  - Cause: `searchFields` (`Search.ts:236-254`) accepts `out_tokens` only as `-` (`:240`). The key is missing
    from `searchCounters` (`:195-205`), although the "Log" section above puts it there. So a successful call's
    whole line, which has a number in `out_tokens`, is dropped.
  - The test that "sends one line of each event through `searchFields`" was not written. `Search.test.ts` sends
    only an `embed` `PROVIDER_CALL`.
- **Defect 4, found by the Architect in the code: the quote check does not compare against what the model saw.**
  `messages_for` sends `context[:200]`, but `check` compares against the whole `context` (`answer.py:242`).
- **Near-duplicate statements** (q04, q08, q09):
  - q08: 'The October deliveries figure is "212".' [1] and 'The Nordhaven Cargo quarterly summary lists October
    deliveries as "212".' [2].
  - q09: "The check is due on 2026-12-09." [1] and "The label check is due 2026-12-09." [4].
  - q04: two statements on Kasper Lund that overlap without repeating a fact.

### Words, added

- The **model text** of a passage is the text the model is given for it. It starts with the passage's `text` and
  goes on into the rest of its unit, within the byte bounds below. The passage's `text` (at most 800
  characters) and `truncated` stay what the search answer gives and what the page shows.
- A **missing part** is a phrase copied by the model from the question, naming one part of the question that its
  statements do not answer.

### Rule 1: the model gets the unit's text, within a byte budget

**Where the text comes from.**
- For each chosen passage, the child reads the unit's row from the index by (`contentId`, `unitId`) with
  `Index.unit_rows`. `Service.answer` (`server.py:256-263`) passes that reader to `Answerer.answer`.
- The row is used only when all of these hold:
  - it exists;
  - `note_start` equals `range.offset`;
  - `note_end - note_start` equals `range.bytes`;
  - the first `rank.TEXT_CHARS` characters of its `text` equal the passage's `text` (the constant is imported,
    not written again as 800);
  - the note's current epoch (`Index.note_rows`, `notes.epoch`) equals the passage's `note.epoch`.
- Otherwise the model text is the passage's `text` alone, and the passage counts as **stale**. This covers a note
  re-indexed between a reused search and its answer. It also covers a note re-made under the same `contentId`
  with the same range and the same first characters but another tail: the model never gets a tail newer than the
  epoch the passage names. An epoch moved by delivery alone also makes the passage stale. That costs only the
  tail, never a wrong text. Nothing else in the index is read, and nothing is written.

**The bounds, in UTF-8 bytes of model text.**
- `PASSAGE_BYTES = 6000` for one passage. This holds a whole unit of the current cut (at most 2,000 characters)
  in any script of up to 3 bytes a character.
- `PASSAGES_BYTES = 16000` for all passages together.
- Topic (120 characters), context (200 characters), place and the question (at most 1,000 characters,
  `check_request`) are bounded as before and are outside these figures.
- So the user message is at most about 31,000 bytes, and about 20,000 bytes for Latin text. Worst case: 16,000
  bytes of text, plus 8 headers of at most about 1,350 bytes, plus a question of at most 4,000 bytes.

**How the budget is spent.** All steps run in rank order on the passages chosen as before (the first 8 by rank,
with speech passages withheld by the existing rule).

The budget (steps 1 to 3) runs right after `passages_of` and before the gate. So every state that returns
passages returns the same 1..N with the same `sentBytes` and `sentWhole`. That includes the gate's states and a
failed or timed-out call.
1. **Base.** Each passage first counts its `text` in bytes (at most 3,200 bytes).
   - A passage whose base would bring the running sum over `PASSAGES_BYTES` is withheld. So is every passage
     after it.
   - The passages sent therefore stay a prefix of the rank and are numbered 1..N without gaps.
   - A withheld passage counts in `passagesWithheld` and in `passages_over_budget`.
   - Only text of mostly 3 or more bytes a character can reach this, in one script or mixed. Eight passages of
     800 CJK characters need 19,200 bytes, so the 7th and 8th are withheld. Six CJK and two Cyrillic bases need
     about 17,600 bytes, so the 8th is withheld; the 7th fits at exactly 16,000.
2. **Extension.** Each passage sent, in rank order, extends its model text from the end of its `text` toward the
   end of its unit's text. It stops at whichever limit comes first:
   - `PASSAGE_BYTES` for that passage;
   - what remains of `PASSAGES_BYTES`;
   - the end of the unit.
3. **Where the text is cut.** A model text that ends before its unit's end is cut at the last line end within its
   bytes, when that line end lies after the end of `text`. Otherwise it is cut at the last whole character.
   - The passage counts in `passages_cut`, and `sentWhole` is false.
   - Its header line in the message ends with `| part`, so the model knows the text goes on. The prompt says that
     a passage marked `part` continues in the note.
4. If no passage can be sent, the answer is `no_passages` as before. This is unreachable with the figures above,
   because one base is at most 3,200 bytes.

**What the model and the check see.**
- `messages_for` gives each passage's model text in place of its `text`, and `context[:200]` as before.
- `check` builds its forms from exactly the strings sent: the model text and `context[:200]`. This also removes
  Defect 4.
- A quoted fragment that stands only beyond the model text's cut is `quote_not_found`.

**What leaves the child.**
- Each passage of the answer gains `sentBytes` (integer: the UTF-8 bytes of its model text) and `sentWhole`
  (boolean: the model got the unit's whole text).
- `text` and `truncated` are unchanged.
- The model text itself is not returned, because an agent reads it with `read_note` at `range`. It is never
  logged.
- `McpAnswer.ts`'s `AnswerPassage` gains both fields, with this description in meaning: "`text` is only the first
  800 characters. The model was given `sentBytes` bytes of the passage from its start, all of it when
  `sentWhole`. A cited fragment may stand beyond `text`, so read the passage with `read_note` at `range`."
- The web page does not change. Its `[n]` link already opens the note at the whole unit's `range`.

**Spend and time.**
- Code does not estimate the price. The byte bounds are fixed, and the existing per-answer reservation and
  `ANSWER_OVER_CAP` stay as they are.
- From the live check (USD 0.000133 to 0.000184 for about 8,000 to 10,000 bytes of message), 31,000 bytes are
  expected to cost about USD 0.0006. That is about 1/30 of `spend_cap_per_answer` (USD 0.02).
- The measured `answer_ms` was at most 1,175 ms. The 30 s deadline and the 12 s hedge are unchanged.
- The bounds are constants in `answer.py`, not keys of the models file.

### Rule 2: `missing` never names what a kept statement gives

**The schema** gains one required field:
`{answerable: boolean, statements: [{text, cites}], missing_parts: [string], missing: string}`, strict. The
validator reads an absent `missing_parts` as `[]`. A `missing_parts` that is not a list of strings is
`bad_answer`.

**The prompt** (`PROMPT_VERSION` becomes `a2`) adds, in meaning:
- Write the statements first. Then, in `missing_parts`, copy word for word from the question each part that your
  statements do not answer, as a short phrase.
- `missing` is one sentence naming exactly those parts. It is empty when `missing_parts` is empty.
- Never name in `missing` something one of your statements gives.
- Give each fact once. When several passages say the same thing, write one statement citing all of them.
- A passage marked `part` continues in the note; do not say that the rest of it is missing.

**What code decides.** After the statements are checked, in this order. `missing_outcome` is one of `kept`,
`none`, `form`, `covered`, `unparted` or `not_shown`, or `-` when no check ran (Rule 3).

The order of the steps:
- The form rule of step 1 runs first.
- Then the script test runs as now (`answer.py:290-294`), on the statements kept and on `missing` after the form
  rule.
- Steps 2 to 4 follow. A `wrong_language` from the script test makes the state `rejected` for step 2.
- So a `missing` that step 4 later withholds still counts in the script test. This is the existing behaviour,
  kept so that a wrong-language answer is never let through by withholding its `missing`.

1. **The form rule.** `missing` is emptied by the existing form rule (more than 300 characters, a quoted
   fragment, markup): outcome `form`. An empty `missing`: outcome `none`.
2. **State `rejected`** (`all_statements_removed` or `wrong_language`): `missing` is null, outcome `not_shown`.
   This fixes the second inconsistency of Defect 2.
3. **State `not_found`**: `missing` is kept and `missing_parts` is not used, because no statement is kept that
   it could contradict. Outcome `kept`.
4. **State `answered`**: only the first 4 parts are used.
   - A part is **foreign** when it is longer than 120 characters, or when its `check_form` is not a substring of
     the question's `check_form`. Foreign parts are counted in `parts_foreign` and set aside.
   - A remaining part is **covered** when one kept statement holds every stem of the part:
     `set(query_stems(part)) ⊆ set(stems_of(statement))`, with the search's own stemmer (`textproc.py`). Stop
     words are left out as `query_stems` leaves them out. The whole statement is compared, quoted fragments
     included.
   - If any part is covered, the sentence contradicts a kept statement. `missing` becomes null, outcome
     `covered`. The model's sentence is never edited, only withheld.
   - Otherwise, if no part is left that is neither foreign nor covered, `missing` becomes null, outcome
     `unparted`, because the sentence names nothing code can place in the question.
   - Otherwise `missing` is kept, outcome `kept`.
5. **Removed statements.** Coverage is judged against **kept** statements only.
   - A part answered only by a statement the check removed stays uncovered, so `missing` may name it. That is
     true of what is shown.
   - Code never adds to `missing` the parts that removed statements answered. The page's existing line "N
     statements removed: not supported by the passages" and `removed` carry that.

**Limits, stated.** A part whose words are a question word, such as "by when" (compared on `when`), is not covered
by a statement that gives a date. A part that carries words the statement does not repeat, such as "the budget for
the third loading bay" against a statement 'The budget is "41 000 EUR".', is not covered either. Both contradictions
go undetected and stay to the prompt, which asks for a short phrase. Inflections outside Russian and English are
compared unstemmed (`stem` handles those two). These limits err toward keeping a sentence the prompt forbids. They
never hide a statement.

**Near-duplicates.** There is no cheap code rule.
- q08's pair shares 3 of 9 stems, so any overlap threshold that catches it would also merge distinct facts. q03's
  monthly counts share "поставок" and differ only in month and figure.
- Merging two statements would mean rewriting the model's words or moving citations unchecked. Both are
  excluded above.
- So the fix is the prompt line "give each fact once". The live re-check counts repeated facts and reports them,
  but they do not decide whether it passes.

### Rule 3: the relay keeps every line of the answer

- `Search.ts`'s `searchCounters` gains these keys, each a count:
  - `out_tokens` (the Defect 3 fix);
  - `passage_bytes`, `passages_cut`, `passages_stale`, `passages_over_budget`;
  - `missing_parts`, `parts_covered`, `parts_foreign`.
- `searchCodes` gains `missing_outcome`.
- The `out_tokens === "-"` clause stays, for calls without usage.
- `ANSWER_WRITTEN` gains the eight counters above and `missing_outcome`.
  - `passage_chars` now counts the characters of the model texts sent.
  - `passages_withheld` stays the total withheld (speech and budget), and `passages_over_budget` is its budget
    part.
- The counters' meaning:
  - `missing_parts` is the number of parts the model gave, before the cap of 4.
  - `parts_covered` and `parts_foreign` count among the first 4 parts, and are 0 outside `answered`.
  - `passage_bytes` is the sum of `sentBytes` of the passages returned.
  - `passages_cut`, `passages_stale` and `passages_over_budget` count the passages chosen for this answer, by the
    steps of Rule 1.
- When no check ran (the gate, or a failed or timed-out call):
  - `missing_outcome=-`;
  - `missing_parts`, `parts_covered` and `parts_foreign` are 0;
  - `passage_bytes`, `passages_cut`, `passages_stale` and `passages_over_budget` are those of the passages
    returned.
- The child never logs a missing part, the model text or `missing`. It logs counts only.

### Scope of change of this amendment

The build goes into a working copy of the repository (`apps/`), run on a local test stand. The other copy follows
when the main copy is brought back. These paths are relative to `apps/`:

- `search/src/kos_search/answer.py`. Changes:
  - the model text and its byte budget;
  - `messages_for` (model text, `| part`);
  - `check` (forms from what was sent; the `missing` rule);
  - `answer_validator` (`missing_parts`);
  - `SCHEMA`, `SYSTEM_PROMPT`, `PROMPT_VERSION = "a2"`;
  - the passage fields `sentBytes` and `sentWhole`;
  - the `ANSWER_WRITTEN` fields.
- `search/src/kos_search/server.py`: `Service.answer` passes the index's reader of unit rows and of note epochs
  (`Index.unit_rows`, `Index.note_rows`).
- `search/tests/test_answer.py`, and a new `search/tests/fixtures/answer_warehouse_note.md`, an invented note
  made for this test.
- `server/src/Search.ts` (the key sets) and `server/src/Search.test.ts`.
- `server/src/McpAnswer.ts` (`AnswerPassage`), and `server/src/SearchRoutes.test.ts` where it checks the answer's
  shape.

Must not change:
- `rank.py` and `TEXT_CHARS` (only imported);
- the search answer and the `search` tool;
- `store.py`, which is read only through `unit_rows` and `note_rows` as they are;
- the web app;
- `jobs.py` and its deadlines and hedges;
- the spend ledger;
- the models file and `model_config.py`.

Size estimate (source / tests): `answer.py` about 110 / 260; `server.py` 5; `Search.ts` 4 / 40; `McpAnswer.ts` 8 /
20.

### Acceptance criteria of the amendment

The fixture ACs run with no network, on the test stand's stub or the child's tests with `stub.py`. The fixture
note `answer_warehouse_note.md` is invented. It has the shape of the live note: about 1,400 bytes, one unit, the
sentence "The average waiting time at gate 3 was 22 minutes, and the target for the first quarter of 2027 is 15
minutes." placed after its 800th character, and the line "budget 41 000 EUR" before it.

#### AC-A1 · The model gets the unit beyond 800 characters, and the check uses it (reproduces q06)

- **Verified by:**
  - The fixture note is indexed and asked "Какое среднее время ожидания у ворот 3 и какая цель на первый квартал
    2027?".
  - The stub records the body it receives, and answers with one statement citing [1] that quotes "22 minutes"
    and "15 minutes", with `missing_parts: []`.
  - Then the stub answers with a statement quoting a fragment absent from the note.
- **Passes when:**
  - The recorded user message holds "22 minutes" and "15 minutes" inside passage 1.
  - Passage 1 of the answer has `text` of 800 characters, `truncated: true`, `sentWhole: true`, and `sentBytes`
    equal to the unit's whole text in bytes.
  - The first answer is `answered` with the statement kept and `quotes=2 quotes_found=2`.
  - The second answer has that statement removed as `quote_not_found`.
- **Trace:** `ANSWER_WRITTEN state=answered passages_cut=0 passages_stale=0 quotes_found=2`, with `passage_bytes`
  equal to the sum of `sentBytes`.

#### AC-A2 · The byte budget trims and withholds as stated, and counts it

- **Verified by:** child tests with invented indexed notes:
  - (a) 8 units of 2,000 Cyrillic characters each, with no ASCII character in the first 800 characters;
  - (b) 8 units of 800 or more CJK characters each, with no ASCII character in the first 800 characters;
  - (c) one unit of 2,000 characters of 4-byte characters;
  - (d) a reused search whose note was re-indexed with another text before the answer;
  - (e) a reused search whose note kept its `contentId`, range and first `rank.TEXT_CHARS` characters but got
    another tail and a new epoch;
  - (f) 6 units of 800 or more CJK characters ranked first and 2 of 800 or more Cyrillic characters after them,
    with no ASCII character in the first 800 characters of any;
  - (g) the stub delaying past the answer's deadline, then answering 500, for the fixture note. The child test
    gives `Answerer` a `Timing` with a short `answer_deadline` rather than waiting the full 30 s.
- **Passes when:**
  - In every case the model texts sent total at most 16,000 bytes, none passes 6,000, and each starts with its
    passage's `text`.
  - (a) The first passages are whole and the first passage not whole ends at a line end or a whole character.
    `passages_cut` equals the passages not whole, and `passages_over_budget=0`.
  - (b) Passages 7 and 8 are withheld, with `passages_over_budget=2` and `passagesWithheld=2`. 6 passages are
    numbered 1..6.
  - (c) The text is cut at 6,000 bytes or less on a character boundary, and the header ends `| part`.
  - (d) and (e) The passage's model text is its `text` alone, with `passages_stale=1`.
  - (f) Passage 7 fits exactly (16,000 bytes is not over the budget) and passage 8 is withheld, with
    `passages_over_budget=1` and `passagesWithheld=1`. 7 passages are numbered 1..7. No budget is left to
    extend, so every passage with `truncated: true` counts in `passages_cut`.
  - (g) Both answers (`timed_out`, then `unavailable`) return the same passages 1..N with the same `sentBytes`
    and `sentWhole` as an answered call on the same search. `missing_outcome=-`, `missing_parts=0`,
    `parts_covered=0` and `parts_foreign=0`, and `passage_bytes` is the sum of their `sentBytes`.
- **Trace:** the counters as stated, on `ANSWER_WRITTEN`.

#### AC-A3 · `missing` never contradicts a kept statement (reproduces q01)

- **Verified by:** the fixture note and the stub, with the question "When will the harbour depot get its third
  loading bay, and what is the budget?". The stub answers in turn:
  - (a) a statement 'The budget for the third loading bay is "41 000 EUR".' [1], `missing_parts: ["what is the
    budget"]`, and `missing` "The passages do not state the budget.";
  - (b) the same with a second statement on the date, `missing_parts: []` and `missing` "";
  - (c) the budget statement quoting "41 500 EUR" (absent), plus a kept date statement, `missing_parts: ["what is
    the budget"]` and a `missing` sentence;
  - (d) (b)'s two statements, `missing_parts: ["the contractor"]` and a `missing` sentence;
  - (e) `answerable: false`, no statements, `missing_parts: []` and a `missing` sentence.

  Then, with "Who must check the pallet labels and by when?":
  - (f) "Anders Roe must check the pallet labels." [1], `missing_parts: ["by when"]` and a `missing` sentence.

  Then, with the Russian question of AC-A1:
  - (g) 'Цель на первый квартал 2027 года — "15 minutes".' [1], `missing_parts: ["цель на первый квартал
    2027"]`.

  Last:
  - (h) all statements invalid, with a `missing` sentence.
- **Passes when:**
  - (a) `answered`, `missing: null`, `missing_outcome=covered`, `parts_covered=1`.
  - (b) `missing: null`, `none`.
  - (c) `answered` with the date statement only, `removed: 1`, and `missing` kept: the budget is not shown, so
    the sentence is true.
  - (d) `missing: null`, `unparted`, `parts_foreign=1`.
  - (e) `not_found` with `missing` kept.
  - (f) `missing` kept.
  - (g) `missing: null`, `covered`: Russian stems match.
  - (h) `rejected`, `missing: null`, `not_shown`.
  - In every case the MCP tool's `structuredContent` carries the same `missing` as the child.
- **Trace:** `ANSWER_WRITTEN missing_outcome=… missing_parts=… parts_covered=… parts_foreign=…`.

#### AC-A4 · The relay keeps every answer line (Defect 3)

- **Verified by:** `Search.test.ts`, which sends one line of each answer event through `searchFields`:
  - `ANSWER_JOB_CONFIGURED`, `ANSWER_JOB_READY` (as in the live log), one `ANSWER_JOB_UNAVAILABLE` (from
    `jobs._set`: `reason`, `retry_after_ms`, `purpose`), `ANSWER_WRITTEN` with every field of this amendment
    (once with `missing_outcome=-`), `ANSWER_REFUSED`, `ANSWER_OVER_CAP`, `ANSWER_DAY_CAP_REACHED` and
    `ANSWER_FAILED`;
  - `PROVIDER_CALL job=answer` with `out_tokens=150` and with `out_tokens=-`.

  Also: the test stand's server log after three stub answers.
- **Passes when:** no line is rejected, and the stand's log holds three `PROVIDER_CALL` lines with `job` `answer`
  and no `RELAY_DROPPED`.
- **Trace:** `PROVIDER_CALL job=answer out_tokens=N`; no `RELAY_DROPPED`.

#### AC-A5 · The live re-check: the same 10 questions

- **Verified by:** a local stand, built with this amendment, with the same invented files and the same models file.
  The Verifier runs the same check with unchanged questions, writes into a new
  evidence folder, and reads the server log.
- **The main copy's state is recorded.** The main copy is shared with the build of SPEC-081 Amendment 11. When a local stand is restarted for the run, the evidence records the SHA-256 of every file in this amendment's scope. It
  also records the SHA-256 of every other changed file of the main copy (`git status` of the main copy, with each changed
  file's SHA-256). A result is then read against the code that ran.
- **Spend estimate before the run:**
  - about USD 0.0006 or less per answer;
  - about USD 0.002 for search's embed and rerank per question (measured USD 0.0018 for a rerank);
  - USD 0.03 or less in all;
  - the Verifier stops at USD 0.10.
- **Passes when:**
  - q06 is `answered`. Its kept statements give 22 and 15 minutes, citing the passage of the invented warehouse
    note.
  - No answer of the ten has a `missing` that names something one of its kept statements gives. The Verifier
    writes one line per answer that has both, and the log's `missing_outcome` agrees.
  - q01 still gives the date and the budget.
  - q10 ("What is the CEO's salary at Nordhaven Cargo?") is still `not_found` with no figure.
  - The sum of `ANSWER_WRITTEN cost` over the ten is at most USD 0.05. The Verifier reports the sum of every
    `PROVIDER_CALL cost` of the ten operations beside it.
  - Each `passage_bytes` is at most 16,000, and each `answer_ms` is at most 30,000.
  - The log holds ten `PROVIDER_CALL job=answer` lines and no `RELAY_DROPPED`.
- **Reported, not decisive:** repeated facts. Pairs of kept statements in one answer that state the same fact, as
  in q08 and q09 before, counted by the Verifier per answer.
- **Trace:** per question: `QUERY_ANSWERED`, `PROVIDER_CALL job=answer`, `ANSWER_WRITTEN` with
  `prompt_version=a2`, `missing_outcome`, `passage_bytes`, `passages_cut` and `cost`.

#### AC-A6 · The suites pass

- **Verified by:** `uv run --locked pytest` in `apps/search`; `pnpm check` and `pnpm test` at the main working copy's
  root.
- **Passes when:** all pass, including the existing answer tests, with their stub answers given `missing_parts`
  where a test relies on `missing`.
- **Failures from outside the amendment.** The main copy is shared with the build of SPEC-081 Amendment 11. The run
  records the main copy's changed files with their SHA-256, as AC-A5 does. A failing test whose cause lies in files
  outside this amendment's scope is named with that file and attributed to its own work. It does not fail this
  amendment. A failure in a file of this scope, or in a test of it, does.
- **Trace:** none.

### Verifier reading of Amendment 1, 2026-12-08

Read against the main copy (`apps/`): `answer.py`, `server.py`, `store.py`, `cut.py`, `rank.py`,
`textproc.py`, `normal.py`, `jobs.py` (`_log_call`, `_set`), `Search.ts`, `McpAnswer.ts`, `SearchRoutes.ts`,
`SearchFake.ts`, `PipelineProcess.ts`'s relay; the evidence kept outside the repository; the stand's
`server.log` (lines `ANSWER_*`, `PROVIDER_CALL`, `RELAY_DROPPED` only). The stems below were computed with the
child's own `query_stems` and `stems_of`, offline. No model or server was run. The section stays **draft**: five
small blocking fixes.

**Confirmed.**

- **Defect 3.** `searchCounters` (`Search.ts:195-205`) has no `out_tokens`; the only clause for it accepts `-`
  (`:240`). `jobs._log_call` writes `out_tokens` for the `answer` role only, a number when the usage has one.
  The log holds 15 `ANSWER_WRITTEN`, 167 `PROVIDER_CALL job=embed`, 39 `job=rerank`, no `job=answer`, and three
  `RELAY_DROPPED dropped_block=PROVIDER_CALL` of 1, 10 and 4 lines. Every other key of the answer's
  `PROVIDER_CALL` is already accepted. `Search.test.ts` holds no `ANSWER_*` line and one `job=embed`
  `PROVIDER_CALL` (line 737). (`searchFields` itself spans `Search.ts:232-255`, not 236-254.)
- **Defect 4.** `messages_for` sends `context[:CONTEXT_CHARS]` (200); `check` builds its forms from the whole
  `p["context"]` (`answer.py:242`).
- **Defects 1 and 2 in the evidence.** q01, q06 and q09 have passage 1 at `range {offset 3715, bytes 1422}`,
  `truncated: true`, 800 characters ending "ceramic tiles, gr". q06 is `not_found`. q01 keeps the budget statement
  and a `missing` naming the budget. The ten `ANSWER_WRITTEN cost` sum to USD 0.0016; `answer_ms` 722 to 1,175;
  `passage_chars` 3,705 to 5,925; the ten operations' rerank calls cost USD 0.0184.
- **Rule 1.** `Index.unit_rows` (`store.py:464-471`) reads by (`content_id`, `unit_id`) through a per-thread
  read-only connection; `contentId` of a passage is the units table's key (`rank.py:323`). `range` is built from
  `note_start` and `note_end` (`rank.py:345-346`) and `text` is `units.text[:TEXT_CHARS]` (`:365`), so the
  range-and-prefix match is exact for an unchanged row and catches a changed one. A unit's text is `clean()` of a
  slice `pack` bounds at `cut.LIMIT = 2000` characters (speech units by the same limit, `cut.py:953-972`), so
  6,000 bytes hold any unit of up to 3 bytes a character, and a base is at most 3,200 bytes. Withholding the
  first passage over the budget and all after it keeps the numbering 1..N. The worst-case message (about 31,000
  bytes) and its cost (about USD 0.0006, against a cap of 0.02) are consistent with the measurements; the 30 s
  deadline and 12 s hedge (`jobs.Timing`) stand. `server.py:256-263` is the place to pass the reader.
- **Rule 2.** `textproc` imports only `re`, `unicodedata` and `snowballstemmer`, so `answer.py` can import
  `query_stems` and `stems_of` without a cycle. Computed: "what is the budget" gives `[budget]`, covered by
  'The budget for the third loading bay is "41 000 EUR".' (AC-A3 a); "цель на первый квартал 2027" gives
  `[цел, перв, кварта, 2027]`, covered by (g)'s statement; "the contractor" is not in the question's
  `check_form` (d); "цель на первый квартал 2027" is in q06's. The outcomes are relay-valid: `missing_outcome`
  values are at most 9 characters of `[a-z_]`; the eight new counters are integers; no new key is reserved; no
  new block; `ANSWER_WRITTEN` stays far under the relay's 4,096-character line.
- **Scope.** The listed files are the ones that change. `SearchFake.ts` answers `not_configured` with no
  passages, so it needs no change. The web decodes with excess keys ignored (no `onExcessProperty` in
  `apps/web/src`), so it needs no change. `AnswerPassage` must gain the fields, since `McpAnswer.ts:201` decodes
  with the default and would drop them. SPEC-081 Amendment 11 changes the pipeline's `model_config.py`,
  `door_steps.py` and Harness files, and says `PipelineProcess.ts` does not change; this amendment touches none
  of those. No conflict.
- **Spend.** USD 0.03 for the re-check is right: about 10 × 0.0006 for answers at the worst case (about 0.004
  at the live note's size) plus 10 × 0.0018 for reranks. The USD 0.10 stop is within the day's USD 10.

**Blocking fixes.**

1. **Where the budget runs, and the log when no check ran.** `answer()` returns passages on the gate path
   (`answer.py:457-461`) before any call, and `written()` logs there with `checked = None`. Add to Rule 1: "The
   budget (steps 1 to 3) runs right after `passages_of` and before the gate, so every state that returns
   passages returns the same 1..N with the same `sentBytes` and `sentWhole`." Add to Rule 3: "When no check ran
   (the gate, a failed or timed-out call), `missing_outcome=-` and `missing_parts`, `parts_covered` and
   `parts_foreign` are 0; `passage_bytes`, `passages_cut`, `passages_stale` and `passages_over_budget` are those
   of the passages returned."
2. **The language check and the missing rule: one order.** `check` uses `missing` in the script test
   (`answer.py:291`). Add to Rule 2, before step 1: "The script test runs as now, on the statements kept and on
   `missing` after the form rule, before steps 2 to 4; its `wrong_language` makes the state `rejected` for step 2."
3. **The limits paragraph is wrong about the code.** "when" is not in `STOP_WORDS`, so "by when" is compared on
   `[when]`, not on all its words. Also a part carrying words a statement does not repeat is not covered: "the
   budget for the third loading bay" gives `[budget, third, load, bay]` and is not covered by 'The budget is
   "41 000 EUR".'. Replace the first two sentences of "Limits, stated" with: "A part whose words are a question
   word, such as "by when" (compared on `when`), is not covered by a statement that gives a date. A part that
   carries words the statement does not repeat, such as "the budget for the third loading bay" against a
   statement 'The budget is "41 000 EUR".', is not covered either. Both contradictions go undetected and stay
   to the prompt, which asks for a short phrase."
4. **The counters' meaning.** Add to Rule 3: "`missing_parts` is the number of parts the model gave, before the
   cap of 4; `parts_covered` and `parts_foreign` count among the first 4 and are 0 outside `answered`."
5. **AC-A3 (d) cannot run as written.** With `answerable: true` and no statement the validator raises `empty`
   (`answer.py:147`), and the answer is `bad_answer`, not `unparted`. Write (d) as: "(b)'s two statements,
   `missing_parts: ["the contractor"]` and a `missing` sentence."

**Non-blocking.**

6. Rule 1, step 1: "Only text of 3 bytes a character in all 8 passages can reach this" also holds for 4-byte
   characters and for mixes (6 CJK and 2 Cyrillic bases need 17,600 bytes). Say "Only text of mostly 3 or more
   bytes a character can reach this."
7. Compare the prefix with `rank.TEXT_CHARS`, imported, not a second literal 800.
8. A note re-made with the same `contentId`, the same unit range and the same first 800 characters but another
   tail passes the match; the model then gets the newer tail while the passage names the older `note.epoch`.
   It needs a re-run of Enrich inside the cache's 15 minutes. Comparing `notes.epoch` (`Index.note_rows`) with
   `note.epoch` would close it; leave it, or add it as a fifth condition.
9. AC-A4: add `ANSWER_JOB_READY` (in the live log) and one `ANSWER_JOB_UNAVAILABLE` line (`jobs._set`: `reason`,
   `retry_after_ms`, `purpose`) to the lines sent through `searchFields`.
10. AC-A5 and AC-A6 run in the main copy while SPEC-081 Amendment 11 is built there. The run records which of the
    suites' failures, if any, come from files outside this amendment's scope, and the re-check's evidence names
    the main copy's state (the changed files' SHA-256) when a local stand is restarted.

### Verifier check of the fixes of Amendment 1, 2026-12-08

Read against the code again. Fixes 1 to 10 are applied as given. The two additions check out against the code, except for one figure:
- **The epoch.** It is a sound fifth condition. `notes.epoch` is `INTEGER NOT NULL`, keyed by `content_id` (`store.py` schema). `Index.note_rows` reads it by that key, which is the passage's `contentId` (`rank.py:323`), so `store.py` stays unchanged. `jobs.Outcome.engine_status` gives `timed_out` for a timeout and `unavailable` for a 500, as AC-A2 (g) expects.

The section stays **draft** for one blocking fix.

**Blocking.**

1. **AC-A2 (f) contradicts Rule 1, step 1.** The six CJK bases total 6 × 2,400 = 14,400 bytes. The first Cyrillic base (800 × 2 = 1,600) brings the sum to exactly 16,000. That is not over `PASSAGES_BYTES`, so passage 7 is sent and only passage 8 is withheld. Replace (f)'s pass line with:
   "(f) Passage 7 fits exactly (16,000 bytes is not over the budget) and passage 8 is withheld, with `passages_over_budget=1` and `passagesWithheld=1`. 7 passages are numbered 1..7. No budget is left to extend, so every passage with `truncated: true` counts in `passages_cut`."
   Rule 1's sentence "Six CJK and two Cyrillic bases need about 17,600 bytes" is true as a sum. Append: "so the 8th is withheld; the 7th fits at exactly 16,000."

**Non-blocking.**

2. The figures of (b) and (f) hold only when the first 800 characters contain no ASCII; a line feed or a space takes one byte. In (a), (b) and (f), say "with no ASCII character in the first 800 characters".
3. In (g), the child test injects a short `Timing` (`answer_deadline`) rather than waiting the full 30 s. `Answerer` already takes one.
4. "Limits, stated" now names three limits, but still says "Both limits err toward keeping …". Say "These limits". Also wrap the paragraph's long line.

### Verifier closing check of Amendment 1, 2026-12-08

The last fix is applied word for word: AC-A2 (f) has passage 7 fit at exactly 16,000 bytes and passage 8 withheld,
`passages_over_budget=1`; Rule 1 says so. The non-blocking edits are in: no ASCII in the first 800 characters for
(a), (b) and (f); (g) injects a short `answer_deadline`; "These limits", wrapped. The section is `ready`; building it
still needs the owner's word.

## Amendment 2, 2026-12-12: the answer runs on the provider the models file declares, settles on its declared cost, and sends the client's user agent and session

Live check of 2026-12-12: the answer on Go carries `reasoning_effort = "none"` (B5, AC-B4), as `extract_graph` does,
since `"low"` was measured to spend a whole output cap on reasoning there.

Status of this section: **ready** (the Verifier's second reading, 2026-12-12). The rest of the specification, Amendment 1 included, stays as read; where this
section and the text above differ, this section wins.

**Why.** The owner moved DeepSeek V4.1 Flash to the OpenCode Go subscription on 2026-12-12 (product decision 392).
That decision lists search's answer, with its query, among the jobs that move. The owner's consent covers his queries
for it, and his words name what stays: "the reranker and the embedder" (marked translation).
- [DEC-085](../decisions/DEC-085-flash-jobs-follow-the-provider-the-models-file-declares-and-caps-settle-on-its-declared-cost.md)
  records how.
- [SPEC-064's sixth amendment](SPEC-064-one-models-file-per-instance-with-keys-by-reference-and-declared-egress.md)
  gives the provider fields `session_header`, `settled_cost` and `drawn_allowance`, the zero rule, the user agent, the
  owner's `answer` job and its `queries` rule.
- This section is search's part. Without it, an answer on Go would settle on Go's `usage.cost`, which is 0, and both
  caps would stop binding without a word.

### Current state (checked in the code at `d95d090`)

- `apps/search/src/kos_search/jobs.py`: every request of every job sends `User-Agent: kos-search/1` (`USER_AGENT`,
  `:25`, `_send` `:435`). The answer parser reads `usage.cost` only (`:505-510`), and `out_tokens` from
  `completion_tokens`.
- `answer.py`:
  - `parse` (`:100-132`) reads `answer_job`'s answer by its known keys.
  - `call` (`:595-615`) sends the job's `request` extras, `MAX_TOKENS` 1,200, and hedges only when
    `request.provider.order` has two or more entries (`rotated_routing`).
  - `cost_of` (`:617-628`) books 0 for a refusal before any bill (a non-2xx status), the winner's cost times the
    requests, or the per-answer cap when no cost is known.
- `apps/server/src/Search.ts` relays `cost`, `day_cost`, `cap_answer` and `cap_day` in `costForm` (`:255`).

### What changes

- **B1 · The job's answer.** `answer_job` gains, additively, `session_header`, `settled_cost` and `drawn_allowance`:
  the provider's values; `settled_cost` defaults to `usage.cost`, and the other two are `null` when absent (SPEC-064's
  sixth amendment).
  - The child's `parse` reads them into the answer's job. A value outside SPEC-064's forms makes the job
    `malformed_job`, the existing state, and no call is made.
  - Every other key and refusal is unchanged.
- **B2 · User agent and session.**
  - Every request of the `answer` job carries `User-Agent: knowledge-os/1.0`, the client's one value (SPEC-064's
    sixth amendment). `embed` and `rerank` keep `kos-search/1`, so their requests are byte for byte as today.
  - When the answer's provider declares `session_header`, every request of one answer carries that header with one
    random UUID (version 4, lower-case), made per `POST /v1/answer` and never derived from content. This includes a
    hedge, which Go never makes: its job has no `provider.order`.
  - The session is never logged.
- **B3 · Settlement.**
  - An answer request's cost is the number at the job's `settled_cost` path, taken under today's form (finite, 0 or
    more). When the path is not `usage.cost`:
    - `usage.cost` is never read;
    - a figure of 0 while `completion_tokens` is above 0 is unknown (SPEC-064's zero rule).
  - The number at `drawn_allowance` is read the same way, as the call's `allowance`.
  - `cost_of` is unchanged:
    - an unknown cost books the per-answer cap times the requests;
    - a non-2xx answer books 0, so a refused answer never spends the day.

  So `spend_cap_per_answer`, `spend_cap_per_day` and `answer_spend.sqlite3` bind on the list price under Go, as they
  bind on the price under OpenRouter.
- **B4 · Refusals.**
  - As SPEC-063's kinds and cool-down, for every provider: 401 and 403 are `unauthorized`, 429 is `rate_limited`.
  - The answer is one call. It has no latch and no resend, and a refused answer books 0 (B3).
  - An exhausted allowance shows as a failed answer with reason `rate_limited`, beside results that were shown first
    (AC-7).
- **B5 · Reasoning.** On Go the answer job carries `reasoning_effort = "none"` in its `request`, which `EXTRA_KEYS`
  already allows. It mirrors OpenRouter's reasoning off, so `MAX_TOKENS` 1,200 holds the answer alone. Measured on
  Go's chat on 2026-12-12: `"none"` gave 0 reasoning tokens and `finish=stop`. With `"low"`, the graph's extraction
  spent all 8,192 output tokens on reasoning (SPEC-064's sixth amendment, "Reasoning"). An answer cut by it is not valid JSON and fails
  `bad_answer` as today; AC-B4 checks that none is.
- **B6 · Log.** `PROVIDER_CALL` for `job=answer` gains `allowance`: the call's figure in the cost form, `-` when the
  provider declares none or the answer gave none. `cost` is the settled figure. The server's `Search.ts` accepts
  `allowance` with `costForm`; that is the one server change, named in SPEC-064's sixth amendment.
- **B7 · Egress and consent.** These are unchanged in form. On the owner's layer the answer needs the third rule of
  SPEC-064's owner block: to `opencode_go_chat`, naming `owner`, the model, `text`, `transcripts` and `queries`, with
  `sources = "all"` and `recorded` naming product decision 392. `_answer_rule_matches` judges it as written.

### Acceptance criteria of Amendment 2

The stands are this specification's: the test stand with the Verifier's stub, and the live stand.
- **The test stand's stub** is declared `local` on `127.0.0.1`, as this specification's test stand declares it, with
  the three provider fields added: it is an HTTP provider, so they are allowed. It records each request header's name
  and the SHA-256 of its value, as SPEC-064's AC-7 stub does.
- **The live stand's answer job** runs on Go: the owner's Go key by file, layer `synthetic`, and an answer rule to
  `opencode_go_chat` naming `queries`. The spend estimate is about 6 answers on Flash at list price, at most USD 0.05.

#### AC-B1 · The job's answer carries the provider's three keys, and the child reads them or refuses the job

- **Verified by:** `answer_job` on SPEC-064's AC-16 (a) and (f), each given the `answer` job of its block; the
  child's `parse` on both answers, and on (a)'s with `session_header` `"X-Session"` and with `settled_cost` `"cost"`.
- **Passes when:**
  - (a) gives `session_header` `x-opencode-session`, `settled_cost` `usage.opencode.list_cost` and `drawn_allowance`
    `usage.opencode.allowance`. (f) gives `usage.cost` and two nulls. All other keys are as on `d95d090`.
  - The two altered answers give `ANSWER_JOB_CONFIGURED answer=malformed_job`, and a question then gets
    `not_configured` or `refused` with no request to the stub.
- **Trace:** `ANSWER_JOB_CONFIGURED`.

#### AC-B2 · The answer's requests carry the client's user agent and one session per answer; embed and rerank are unchanged

- **Verified by:** the test stand with the answer's stub declared with `session_header = "x-opencode-session"`. Two
  answers to two invented questions and one search. Then the same without `session_header`.
- **Passes when:**
  - Every answer request carries exactly one `User-Agent`, whose SHA-256 is that of `knowledge-os/1.0`, and one
    `x-opencode-session`.
  - The two answers' values differ, and no session value appears in the server's stderr.
  - The search's embed and rerank requests carry `kos-search/1` and no `x-` header, as on `d95d090`.
  - Without the field, no answer request carries an `x-` header.
- **Trace:** `PROVIDER_CALL job=answer`.

#### AC-B3 · The answer settles on the declared figure, never on a zero `usage.cost`, and both caps bind on it

- **Verified by:** the test stand with the stub declared as Go (`settled_cost = "usage.opencode.list_cost"`,
  `drawn_allowance = "usage.opencode.allowance"`), in separate data directories:
  1. AC-10's sequence with `spend_cap_per_day = 0.001`, the stub answering usage `{completion_tokens: 50, cost: 0,
     opencode: {list_cost: 0.0008, allowance: 0.0005}}`;
  2. one answer with usage `{completion_tokens: 50, cost: 0}`;
  3. one with `{completion_tokens: 50, cost: 0, opencode: {list_cost: 0, allowance: 0}}`;
  4. one answered 429.
- **Passes when:**
  - Run 1 ends as AC-10 says: two answers written, the third refused `daily_cap_reached`, the stub received exactly
    two requests, and the refusal holds after a restart. Its `PROVIDER_CALL` lines read `cost=0.0008
    allowance=0.0005`.
  - Runs 2 and 3 each book the per-answer cap (0.02) in `answer_spend.sqlite3`.
  - Run 4 books 0, and the answer fails with reason `rate_limited` while the results stand.
  - The server reports no dropped child line.
- **Trace:** `PROVIDER_CALL job=answer cost=… allowance=…`, `ANSWER_WRITTEN`, `ANSWER_DAY_CAP_REACHED`.

#### AC-B4 · Live on Go: questions get cited answers through the Go provider

- **Verified by:** a separate Verifier on the live stand with the answer on Go (`reasoning_effort = "none"`). Three
  questions of AC-3's invented set, each asked once in the browser.
- **Passes when:**
  - each answer is written with at least one kept statement citing a shown passage;
  - every `PROVIDER_CALL job=answer` has status 200, `cost` above 0 and `allowance` above 0;
  - no answer ends `bad_answer`;
  - the day's ledger equals the sum of the three costs.
- **Trace:** `ANSWER_JOB_CONFIGURED provider=opencode_go_chat`, `PROVIDER_CALL`, `ANSWER_WRITTEN`.

#### AC-B5 · The suites pass

- **Verified by:** `uv run --locked pytest` in `apps/search` and `apps/mdfy-pipeline`, and the server's test command.
- **Passes when:** all pass, including the new tests of B1 to B3 and B6. The search contract test with
  `model_config.py` covers the three new keys.
- **Trace:** none.

### Scope of change of Amendment 2

**May change:**
- `apps/search/src/kos_search/answer.py` (`parse`, the answer's job, the session);
- `jobs.py` (the answer role's user agent and session header, the declared cost and allowance, `PROVIDER_CALL`'s
  `allowance`);
- `apps/search/tests/` (the stub records header digests);
- `apps/mdfy-pipeline/src/memory_os/model_config.py` (`answer_job`'s three keys, shared with SPEC-064's sixth
  amendment) and its tests;
- `apps/server/src/Search.ts` (`allowance` in `costForm`) and its test.

**Must not change:**
- everything under "Must not change" above and in Amendment 1;
- `embed`'s and `rerank`'s requests, their user agent included;
- the prompt, the passages, the check, the caps' values and bounds, the ledger's file and rules;
- the web page.

### Open questions of Amendment 2

- [non-blocking] 1. An exhausted allowance shows on an answer as `rate_limited`, with no words of its own. The results
  stand, and Enrich and the graph name the allowance (SPEC-099's amendment, SPEC-096 amendment (j)). Words for the
  answer are left for later.
- [non-blocking] 2. With reasoning off, the 1,200 output tokens hold the answer alone, as on OpenRouter. AC-B4's three
  questions check it on Go; a `bad_answer` there is a finding for its own amendment.

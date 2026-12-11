---
id: SPEC-101
title: The inbox of proposed types is a page of the app and tools of its MCP, and its release is applied at a price shown first
roadmap: R-07
status: ready
created: 2026-12-11
updated: 2026-12-11
---

**Status: ready (read 2026-12-11, READING.md round 1).** Built on [SPEC-074](SPEC-074-new-types-through-the-owners-inbox-and-extraction-in-stages.md)
(the inbox, the release, the fill and the backfill) and [SPEC-069](SPEC-069-the-graph-module-extracts-matches-and-writes-objects-into-a-test-lake.md)
(the graph module, the test-Lake guard, the server's "Update graph" button of its amendment 32). It carries out the second
half of [DEC-076](../decisions/DEC-076-the-inbox-tools-are-served-by-the-modules-own-stdio-mcp-server-under-one-contract-the-app-relays-later.md):
the app's `/mcp` relays the inbox's tools under the module's names and schemas. Sized for a build of about four hours: no
model call, no new table, no change to matching, extraction, prompts or extractor versions.

*[2026-12-11]* [Amendment (a)](#amendment-a-2026-12-11) (ready, read 2026-12-11) adds the earlier readings' counts of an
entry at zero, the "after Apply" line of an accepted entry, and the app's built-in types as seen by the prompts, the placement
and the card (the owner's decision of 2026-12-11 on one list of types).

## Why

The owner, 2026-12-11 (marked translation): "We should make the inbox more understandable for the user. As I understand it,
it lies on the backend and an agent can read it through MCP, right? But a person does not see this inbox in the UI yet,
right?" Asked when, he answered "today", for this week's build, and agreed this scope:

- a page **Inbox** next to Graph, with the count of pending entries in the sidebar;
- each entry a card: name, definition, how many times it was seen, and 2–3 quotes from the notes where the model saw it;
- the actions **Accept**, **This is the same as…** (merge into a type or another entry), **Reject** and **Later**;
- at the bottom, **Apply**, with the price of re-reading notes under the new types shown first; money is spent only after
  a confirmation;
- the same actions in the app's own MCP, so a person's agent manages the inbox over the connection it already uses for the
  Lake.

## What the code is today (read at `e65ee9b`, 2026-12-11)

- **The inbox** is the graph store's (`apps/graph/src/kos_graph/inbox/`). `service.py` holds one function per action;
  the commands (`commands.py`) and the tools (`tools.py`) call the same functions. Statuses: `pending`, `deferred`,
  `accepted`, `merged`, `rejected`, `applied`. Every decision needs `by` and `basis` (1 to 200 characters, stored in
  `inbox_decisions`, never logged).
- **Quotes are already stored.** `inbox_show` returns up to 10 `examples` (one per note first), each with `quote` (the
  instance's quote from the note), `name`, `content_id`, `note_content_id`, `byte_range`, and for a link entry the
  `endpoints` (`from`, `to`: name and type). It also returns up to 3 `similar` registry types. No model is called.
- **`inbox_list`** gives each entry's `notes` and `instances` (counted on the latest done full run of each content), forms,
  definition, origin, status and `release`. It does **not** give `merged_into`, so a list alone cannot tell an entry merged
  into a registry type (waiting for the release) from one merged into another entry (gone for good).
- **The module's MCP server** (`kos-graph mcp --data D`, `mcp_server.py`) speaks JSON-RPC 2.0 on standard input and output,
  one message per line, and serves `inbox_list`, `inbox_show`, `inbox_accept`, `inbox_merge`, `inbox_defer`,
  `inbox_reject`, `inbox_reopen`, `inbox_add`, `types_preview`, `registry_show`. A result is
  `{content, structuredContent}`; a refusal is `isError` with `{reason, entry, ...}`. Each call opens the store itself: the
  reading tools take no lock (the store is SQLite in WAL mode); a writing tool takes the store's lock and is refused
  `in_use` while another holder has it. No client is connected to it.
- **`types apply`** exists only as a command: `--data --mcp URL --test-lake --preview DIGEST --by --basis` with
  `--no-backfill` or `--max-calls N`, and `--route harness --spend-cap X` on the Harness route. It takes the lock, refuses
  `preview_stale` when the digest no longer matches and `backfill_over_limit` when the backfill has more notes than
  `--max-calls`, then runs the guard and writes the Lake. Its output line holds `release`, `version`, `fills`, `backfills`
  (with `requests` and `cost_usd`), `claims_refused`, and `stopped`/`not_started` when it stopped early.
- **`types preview`** gives the release, the fill from the draft (0 model calls), the backfill (`notes`, `calls`,
  `minutes`, tokens; `cost` only when `--price-in` and `--price-out` are given) and the `digest`. No price per token is
  configured for the graph's job in the instance's models file, so the preview has no dollar figure today. The store does
  record what each run cost (`run_runs.stages_json`, `total.cost`; on the Harness route `run_harness_attempts.cost`).
- **The next "Update graph" press** reads a note again, although it is unchanged, only when the note's latest done full
  run was made under another extractor version or prompt digest (`extraction/run.py`, step 4, "the shortcut"); a release
  alone does not make it read a note again. So way (a) below covers the new types only for those notes.
- **The server** starts the graph only through `GraphRun.ts`: one run at a time (a `Ref` of `idle`, `running`,
  `closing`), `uv run --locked --no-sync --no-env-file python -B -m kos_graph process …` in the pipeline module's folder,
  a small environment (`graphEnvironment`), the child's stderr relayed through `pipelineStderr` with the classifier
  `graphFields` (a value of a form it does not accept drops the whole line), and the outcome from the exit status and the
  one output line (`readOutputLine`). `GraphRunRoutes.ts` serves `GET`/`POST /graph/run`. The graph data directory is
  `GRAPH_DATA_DIR`, by default `<DATA_DIR>/graph`. The route (`direct` or `harness`) and the Harness spend cap come from the
  pipeline's models check.
- **The app's MCP** (`Mcp.ts`) is Effect's `McpServer.layerHttp` over toolkits (`LakeTools`, `PipelineTools`,
  `SearchTools`, `AnswerTools`); a write tool reads the client's name from `McpRequestContext` (`clientInfo.name`).
  `docs/mcp-schema.md` describes the tools.
- **The web app** is Solid. Routes in `apps/web/src/App.tsx`, paths in `paths.ts`, the sidebar in `Layout.tsx` (Search,
  Library, Models, Graph). The "Update graph" panel (`graphRunPanel.tsx`) is on the Library page and stays there. Its store
  `graphRun.ts` polls `GET /graph/run` and presses `POST /graph/run`.

Not checked: how long one `inbox_show` takes on a store of hundreds of entries (AC-9 measures it on the stand).

## Choices

**How the server reaches the inbox.** Three ways:

- *The command with `--json`, one process per action.* `list`, `show` and `preview` print an answer; a writing command
  prints a summary line in another shape, with the refusal in `reason` and the exit status. The server would map
  arguments to options (repeated `--alias`, `--domain`) and two output shapes. A page of 30 cards would start 31 processes.
- *The module's MCP server, one short-lived child per request* (chosen). The server starts `kos_graph mcp`, sends
  `initialize` and one or more `tools/call` lines, closes standard input and reads the answers. One input shape (the
  tool's schema, checked by the module), one answer shape, one refusal shape (`{reason, entry}`); a page of 30 cards is one
  child and 32 calls. The app's MCP tools then relay the very same tools, as DEC-076 decided. No long-lived child: nothing
  to restart, no ordering of concurrent requests on one pipe, and the lock is taken per call as today.
- *One long-lived child.* Saves the start (about a second) but needs supervision, a queue and restarts. Not worth it here.

`types apply` stays a command (DEC-076: it writes the Lake and may call the model) and runs through `GraphRun`, sharing
its one slot with the "Update graph" press.

**Which way Apply takes.** The person picks; nothing is preselected (concept-release scenario, part 2, step 4):

- **(a) Apply without re-reading** — `types apply --no-backfill`. Writes the release and fills from what was already read,
  with no model call. The notes that miss the new types keep their old reading unless the next "Update graph" reads them
  again (only those under an older extractor version or prompt).
- **(b) Apply and re-read** — `types apply --max-calls N`, `N` the preview's backfill calls. Reads each note that misses a
  new type once.

**The price.** The module estimates dollars from what this store already spent (no price table to configure, no model
call): a small read-only `spend` block in `types preview` (below). The tokens-and-prices estimate stays as it is.

**Who decides.** The app has one person, its owner, and no accounts. The decisions record a fixed `by`, written by the
server, never taken from the request: `owner (Inbox page)` from the page, `owner's agent (MCP: <client name>)` from the
app's MCP (the client's name as it gave it in `initialize`, `unnamed client` when absent, the whole cut to 200 characters).
`basis` is the person's words when given (an optional "Why" field), else a fixed sentence per action
(`Accepted on the Inbox page`, `Merged into <target> on the Inbox page`, `Deferred …`, `Rejected …`, `Reopened …`,
`Applied on the Inbox page without re-reading`, `Applied on the Inbox page with re-reading`). An agent must give `basis`.

## What we build

### 1. The graph module (three small read-only additions)

1. **`merged_into` in a listed entry.** `service.public` adds `merged_into` (the registry key or `P-nnnn`, or `null`). It
   is in every answer that carries an entry (`inbox list`, `inbox show`). Nothing else of the list changes.
2. **`types preview --route direct|harness`** (default `direct`; the tool's schema gains `route` with the same enum) and a
   **`spend` block** in its answer. It is not part of the digest. All figures come from the store, read-only:
   - `spend.route`: the route given.
   - `spend.backfill`: `notes` and `calls` (as `backfill`), `cost_usd` = `notes` × the mean recorded cost of this store's
     last 20 done backfill runs on that route (`from: "last_backfill_runs"`), else of its last 20 done full runs on that
     route (`from: "last_full_runs"`, an upper bound), else `null` (`from: "none"`); `minutes` as `backfill.minutes`.
     A run's recorded cost: `stages_json` `total.cost` on the direct route, the sum of its `run_harness_attempts.cost` on
     the Harness route. `sample` is the number of runs the mean is of.
   - `spend.press`: `notes` = the contents whose latest done full run (`persist.latest_done`) has an `extractor_version`
     or `prompt_digest` other than what `process --passes staged` on that route would use now
     (`extractor_version(True, route)`; `prompt.staged_digest()` or, on the Harness route, `passes.passes_digest()`):
     the notes the next press reads again although unchanged. `covers` = how many of them are among the backfill's notes.
     `cost_usd`, `minutes`, `from`, `sample` from the last 20 done full runs on that route, as above (`minutes` = notes ×
     the mean `seconds` / 60, rounded to 2 places).
   - `types preview` (words) adds one line per block. `RELEASE_PREVIEWED` adds `press_notes` and `press_covers`.
3. **A recorded sample for the server's tests.** A test of the module (`tests/test_inbox_relay_sample.py`, beside
   `test_graph_run_lines.py`) runs `kos-graph mcp` on an invented store with pending, deferred, accepted and merged
   entries and with recorded runs, and, with `KOS_GRAPH_SAMPLE_OUT` set, writes
   `apps/server/src/fixtures/graph-inbox.jsonl`: the `tools/list` answer, then one `{call, answer, stderr}` per call
   (`inbox_list`, `inbox_show`, `registry_show`, `types_preview` with each route, each writing tool once done and once
   refused, `in_use` while the test holds the lock). The same test records one `types apply` run of each way, on the fake
   Lake with an answer folder, into `graph-runs.jsonl`. Invented names only.

`apps/graph/AGENTS.md` gets these three in its commands table and its inbox section. Nothing else in the module changes.

### 2. The server: `GraphInbox` (new, `apps/server/src/GraphInbox.ts`)

A service with one operation, `session(calls, operationId)`: it starts
`uv run --locked --no-sync --no-env-file python -B -m kos_graph mcp --data <graph dir> --log-level 6 --operation-id <id>`
with `GraphRun`'s launch (same folder, same `PYTHONPATH`, `graphEnvironment` with no key: the server reads none), sends
`initialize` (protocol `2025-06-18`) and the calls, closes standard input, and reads one answer per call. Its stderr is
relayed through `pipelineStderr` with `graphFields`, as a run's is.

- **At most one session at a time** (a semaphore of one), so two clicks never race for the store's lock.
- **Limit:** 20 s per session; then the child's group gets `SIGTERM`, and `SIGKILL` 2 s later; the answer is
  `graph_timeout`. A child that cannot start, exits before answering every call, or writes a line that is not a protocol
  message is `graph_failed`. Standard output is read up to 4 MiB; past it, `graph_failed`.
- **Availability** (judged without spawning, first that fails): `module_missing`, `graph_data_dir_not_absolute`,
  `graph_not_set_up` (no `graph.sqlite`). No model or pipeline state is needed to read or decide.
- **While a graph run is in hand** (`GraphRun.status` has `running`), a writing call is refused `graph_busy` before any
  child starts; a writing call answered `in_use` (a command typed in a shell holds the lock) is `graph_busy` too. Reading
  calls go on: they take no lock.
- **The pending count** for the sidebar is kept in memory with its time. It is fresh for 30 s; a decision made through
  the server and the end of any graph run make it stale at once.
- `by` is set here (see "Who decides"); a request never carries it.

### 3. The server's routes (`apps/server/src/GraphInboxRoutes.ts`, new)

Under `LocalOnly.layer`, like every route. A `POST` needs `Content-Type: application/json` (else `415`) and a body of at
most 4 KiB (else `400`); a body that does not fit its schema exactly (unknown field, field of another action, wrong type,
text too long) is `400 {message, field}`. Every answer says `Cache-Control: no-store` and carries `X-Operation-Id`.
`GraphRun`'s routes are unchanged but for the apply route below and `job` in their answer.

| Route | Body | Answer |
|---|---|---|
| `GET /graph/inbox` | — | `200` the inbox view (below), or `200 {available: false, reason}`; `502 {reason: graph_failed \| graph_timeout}` |
| `GET /graph/inbox/summary` | — | `200 {available: true, pending}` or `{available: false, reason}`; from the kept count when fresh |
| `GET /graph/inbox/entries/:entry` | — | `200` one entry of the view with its quotes and similar types; `404 {reason: entry_unknown}` |
| `POST /graph/inbox/decision` | `{entry, action, basis?, name?, definition?, into?}` | `200 {entry, status, openRelease}`; `409 {reason, entry?, usedBy?}`; `502` as above |
| `GET /graph/types/preview` | — | `200` the price view (below) or `{available: false, reason}`; `502` as above |
| `POST /graph/types/apply` | `{preview, way, maxCalls?, basis?}` | `202 {operationId}`; `409 {reason, operationId?}` |

**The inbox view** (one session: `inbox_list` with every status but `rejected` and `applied`, `registry_show`, then
`inbox_show` with 3 examples for the first 30 pending entries, most notes first, then by entry ID):

```
{ available: true,
  counts: { pending, deferred, accepted, mergedIntoType },
  entries: [ { entry, kind, level, parent, name, definition, forms, origin, status, notes, instances, mergedInto,
               quotes: [ { text, name, endpoints?: { from: {name, type}, to: {name, type} } } ] | null,
               similar: [ { key, name, similarity, ruleHits } ] | null } ],
  registry: { version, objectTypes: [ {key, name, parent} ], linkClasses: [ {key, name, domain, range} ] },
  running: "process" | "apply" | null }
```

`entries` holds the pending, deferred and accepted entries and those merged into a registry type with no release yet;
an entry merged into another entry is left out (it is part of that entry now). `quotes` are the examples' `quote`, at
most 3, each cut to 400 characters with `…`; `null` past the first 30 pending (the page asks
`/graph/inbox/entries/:entry` for them). `objectTypes` are the roots and subtypes of `registry_show` without its
`made_by_code`. Names, definitions, quotes and forms are in the answer (the owner's own page); they are never logged.

**A decision.** `action` is `accept` (optional `name` 1–200, `definition` 1–400), `merge` (`into` required: a registry
key or `P-nnnn`), `defer`, `reject` or `reopen`. The server calls the tool of that name with `entry`, the fields, `by` and
`basis`. Refusals are the module's reasons as it gives them (`entry_unknown`, `entry_not_open`, `entry_in_use` with
`usedBy`, `name_taken`, `key_taken`, `definition_missing`, `definition_too_long`, `domain_unknown`, `range_unknown`,
`parent_unknown`, `merge_target_unknown`, `merge_kind_mismatch`, `merge_into_itself`, `lake_needed`, …), plus
`graph_busy` and the availability reasons.

**The price view** (one session: `types_preview` with `route` = the route `GraphRun` reports; when it reports none, `auto`: the route of the store's latest done full run, `direct` when there is none):

```
{ available: true, digest, route, spendCap?,
  release: null | { number, version, objectTypes, linkClasses, widens, aliases, byCode, entries: [ {kind, key, name?, alias?} ] },
  fill: { contents, objectsNew, objectsUnsure, objectsMatched, links, dates },
  backfill: { notes, calls, minutes, costUsd: number | null, costFrom },
  press: { notes, covers, minutes, costUsd: number | null, costFrom },
  retypePool, nothingToApply }
```

`nothingToApply` is true when there is no release, no fill content and no backfill note.

**Apply.** `preview` is the 64-hex digest the page showed; `way` is `no_backfill` or `backfill`; `maxCalls` (an integer
from 1) is required with `backfill` and refused with `no_backfill`. Before starting, the server runs the preview again in
one session and refuses `preview_stale` when the digest differs, `backfill_over_limit` when `maxCalls` is below the
backfill's calls, and `nothing_to_apply`. Then `GraphRun.start` with the job `apply`: `409 already_running` (with the
run's `operationId`), `host_shutdown`, or the button's availability reasons, as `POST /graph/run`. The run's end shows in
`GET /graph/run` (`last.job: "apply"`).

### 4. The server: `GraphRun` runs one of two jobs

`start(operationId, job)`; `job` is `{kind: "process"}` (the button, unchanged) or
`{kind: "apply", preview, way, maxCalls?, by, basis}`. The apply's command line is
`… -m kos_graph types apply --data <graph dir> --mcp <loopback>/mcp --test-lake --preview <digest> --by <by> --basis <basis>`
then `--no-backfill` or `--max-calls N`, then `--operation-id <id> --log-level 6`, and on the Harness route
`--route harness --spend-cap <cap>`. Same slot, availability, environment, relay, limits and stop as a press.

- `RunningRun` and `LastRun` gain `job: "process" | "apply"`; an apply's `phase` goes `starting`, `checking`, `applying`
  (at `RELEASE_APPLIED` or the first fill run), `backfilling` (at `BACKFILL_SELECTED`).
- `readOutputLine` also keeps, from an apply's line: `release`, `fills.runs`, `fills.new`, `fills.links`,
  `backfills.done`, `backfills.not_done`, `backfills.requests`, `backfills.cost_usd`, `claims_refused`, `stopped`,
  `not_started`; `version` is not kept. Exit statuses map as for a press (0, 1, 7, 8, 3, 2/4/6, 5).
- When any run ends, `GraphInbox`'s kept count goes stale.
- `graphFields` changes only if a line recorded in `graph-runs.jsonl` or `graph-inbox.jsonl` would be dropped.

### 5. The app's MCP: the inbox's tools (`apps/server/src/McpInbox.ts`, new)

One toolkit beside the others in `McpRoutes`. Each tool calls `GraphInbox` (or `GraphRun`) and answers the module's
`structuredContent` as it is (its `run_id` included); a refusal is the tool's failure with `{reason, entry?, field?}`.

| Tool | Parameters | Relays | Hints |
|---|---|---|---|
| `inbox_list` | `status?` (statuses, as the module's) | `inbox_list` | read |
| `inbox_show` | `entry`, `examples?` (1–10) | `inbox_show` | read |
| `inbox_accept` | `entry`, `basis`, `name?`, `key?`, `parent?`, `definition?`, `aliases?`, `domain?`, `range?` | `inbox_accept` | write |
| `inbox_merge` | `entry`, `into`, `basis`, `inverse?` | `inbox_merge` | write |
| `inbox_defer`, `inbox_reject`, `inbox_reopen` | `entry`, `basis` | the same | write |
| `registry_show` | — | `registry_show` | read |
| `types_preview` | — | `types_preview` with the server's route | read |
| `types_apply` | `preview`, `way` (`no_backfill` \| `backfill`), `maxCalls?`, `basis` | `POST /graph/types/apply`'s checks, then `GraphRun` | destructive, open world |
| `graph_run_status` | — | `GraphRun.status` | read |

- The parameter names and types are the module's (`tools.py`) but for `by`, which the server sets, and `price_in`,
  `price_out` and `route`, which the server does not take from an agent. `inbox_add` is not relayed.
- `basis` is required (1–200 characters) on every writing tool. `types_apply`'s description says it may spend money,
  that `types_preview`'s `spend` gives the price, and that the server itself asks the person (MCP elicitation) before either way starts, with a fresh price in the question; the digest guards the content of the apply, not its price. A client that did not declare the elicitation capability, or whose request fails, is refused `person_not_asked`, and a decline or cancel `person_declined`; nothing starts. On the Harness route, `way: backfill` with a cap below the preview's `spend.min_left_usd` is refused `cap_too_small` before the person is asked (no note could be read, so there is nothing to agree to); `no_backfill` is unaffected. On the page the re-read way is then disabled, with the "too small" line under it, and only the apply without re-reading can be chosen.
- `instructions` (in `Mcp.ts`) gets one paragraph: what the inbox is, `inbox_list` then `inbox_show` before deciding,
  `registry_show` for merge targets, `types_preview` before `types_apply`, and that decisions wait while a graph run is in
  hand (`graph_busy`). `docs/mcp-schema.md` gets the tools.

### 6. The web app

- **Sidebar.** An item **Inbox** right after **Graph**, with an inbox icon and, when the count is above 0, a badge with the
  pending count. The count comes from `GET /graph/inbox/summary`: on load, every 60 s while the document is visible, once
  when it becomes visible, and right after each decision or apply made on the page. When unavailable, no badge.
- **The page** `/inbox` (`INBOX_PATH` in `paths.ts`; breadcrumb "Inbox"). Sections, top to bottom:
  1. **A line about the graph run** when one is in hand (from `graphRun.ts`): "The graph is being updated. Decisions wait
     until it ends." Every action button is disabled meanwhile; reading stays.
  2. **To decide** — the pending cards, most notes first.
  3. **Ready to apply** — the accepted entries and those merged into a type, each with **Undo** (`reopen`).
  4. **Later** — the deferred entries, collapsed, each with **Back to the inbox** (`reopen`).
  5. **Apply…** at the bottom (below).
  An empty inbox says so in one sentence; an unavailable one says why in words (`graphRunWords.ts` style).
- **A card.** The name; the kind in words ("type of thing", "subtype of <parent's name>", "link between things"); the
  definition; "Seen N times in M notes"; up to 3 quotes (for a link, "<from> → <to>" above its quote); the origin when it
  is not the model ("from a pack", "added by you", "proposed by the graph: a link that no longer fits its type"). Quotes
  past the first 30 cards load when the card scrolls into view (or on "Show quotes"). Buttons:
  - **Accept** — accepts at once with the suggested fields. **Edit** opens two fields, name and definition, and an
    Accept that sends them. A refusal opens them with the reason in words (`name_taken`: "A type with this name exists:
    rename it, or say it is the same as that type"; `definition_missing`: "Give it a definition"; `domain_unknown`:
    "The examples don't say yet what this link connects. Decide later, or accept the types it connects first").
  - **This is the same as…** — the merge picker: the card's `similar` types first (by name, with "similar"), then a
    filterable list of every registry type of the entry's kind (object types for a type entry, link classes for a link
    entry) and the other open entries of that kind (marked "in the inbox"). Choosing one asks once: "Merge <name> into
    <target>?"; **Merge** sends it.
  - **Reject** — sends at once; a notice "Rejected. The model won't propose it again." with **Undo** (`reopen`) for
    10 s. For an entry of origin `code` the button is disabled with "Rejecting this needs the command line for now".
  - **Later** — sends at once; the card moves to Later.
  - An optional **Why** field (one line, at most 200 characters) under the buttons; its text is the `basis`.
  After each answer the page reads `GET /graph/inbox` again. A `graph_busy` shows the run line; any other refusal shows
  its words on the card; a `502` shows "The graph didn't answer. Try again."
- **Apply…** fetches `GET /graph/types/preview` and opens a dialog. Nothing is spent before its last button:
  - **What the release adds**: new types and link types by name, aliases from merges, widenings made by code; and the
    fill from what was already read ("N new objects, M matched, L links, no model calls, free").
  - **Two ways, neither preselected**:
    - (a) **Apply without re-reading** — "Free now." When `press.notes` > 0: "The next Update graph reads P notes again
      anyway (about $Y, about m min); C of the N notes that miss the new types are among them." When `N − C` > 0: "N − C
      notes keep their old reading until they change."
    - (b) **Apply and re-read N notes** — "K model calls, about $X, about m min, estimated from this graph's earlier
      runs." On the Harness route: "At most $cap for this apply." (the cap is the whole apply's, all notes together, not a note's),
      and, from `spend.min_left_usd` (the least that must be left of the cap for a Harness pass to start: the module's `MIN_PASS_USD`
      plus its margin, read from the pins, not copied): when the cap is below it, "The limit ($cap) is too small to read any note
      again."; when the cap is above it but the estimate is above the cap less that least, "The limit ($cap) may stop the apply
      before all N notes are read again."; otherwise no warning. A cap under one cent reads "less than $0.01". With the cap below
      the estimate the confirming button names the cap ("Apply and spend at most $cap"), not the estimate.
      When `covers` > 0: "C of them will be read again by the next Update
      graph anyway."
    - A `costUsd` of `null` reads "price unknown: this graph has no earlier run to estimate from"; calls and minutes still
      show.
  - The **Why** field, then the button, disabled until a way is chosen, naming the price: "Apply (free)" or "Apply and
    spend about $X". This button is the confirmation.
  - After `202` the dialog follows `GET /graph/run` (phase, then the result: release number, fills, notes re-read and not
    done, cost). `409 preview_stale` or a finished run refused `preview_stale`: "Something changed since these prices
    were shown" and **Show the new prices**. After way (a) is done and `press.notes` > 0: a button **Update graph now
    (about $Y)**, which presses `POST /graph/run`.
  - `nothingToApply`: "Nothing to apply" and no way to choose.

### 7. Logs

In the server's log form (`pipelineTrace`); every event carries `operation_id`; `channel` is `web` or `mcp`. No event
holds a name, form, definition, quote, `by`, `basis`, client name or path.

| Event | Importance | Fields |
|---|---|---|
| `GRAPH_INBOX_SESSION_STARTED` (`GraphInbox`) | 6 | `calls`, `channel`, `launcher_pid` |
| `GRAPH_INBOX_CALLED` (`GraphInbox`) | 7 | `tool`, `outcome` (`done`, `refused`), `reason`, `entry`, `ms` |
| `GRAPH_INBOX_DECIDED` (`GraphInbox`) | 9 | `entry`, `action`, `status`, `open_release` |
| `GRAPH_INBOX_REFUSED` (`GraphInbox`) | 9 | `tool`, `reason`, `entry` (`graph_busy` included) |
| `GRAPH_INBOX_SESSION_FINISHED` (`GraphInbox`) | 8 | `outcome`, `calls_answered`, `exit_code`, `ms` |
| `GRAPH_INBOX_FAILED` (`GraphInbox`) | 10 | `reason` (`spawn_failed`, `graph_timeout`, `protocol`, `exited`, `output_too_large`), `exit_code`, `error_class` |
| `GRAPH_INBOX_REQUEST_REFUSED` (`GraphInboxRoutes`) | 9 | `status`, `field` |
| `GRAPH_TYPES_PREVIEWED` (`GraphInboxRoutes`) | 8 | `release`, `backfill_notes`, `calls`, `press_notes`, `digest` (16 hex) |
| `GRAPH_TYPES_APPLY_REFUSED` (`GraphInboxRoutes`) | 9 | `reason`, `way` |
| `GRAPH_RUN_STARTED`, `GRAPH_RUN_FINISHED` (`GraphRun`) | as today | plus `job`; an apply's plus `way`, `max_calls`, `release`, `fills`, `backfill_requests`, `cost_usd` |

The child's own events (`RUN_STARTED command=mcp:<tool>`, `INBOX_DECIDED`, `INBOX_REFUSED`, `MCP_TOOL_CALLED`,
`RELEASE_PREVIEWED`, `RELEASE_APPLIED`, `BACKFILL_SELECTED`, …) are relayed as a run's are.

### Out of scope

- `inbox add` (a type of the owner's own, a pack) on the page and on the app's MCP; the module's command and server keep it.
- Rejecting an entry of origin `code` (it withdraws Lake links: `inbox reject --mcp --test-lake`); the app's MCP answers
  `lake_needed`.
- On the page: a merge with `inverse`, and editing key, parent, aliases, domain or range (the app's MCP passes them).
- The rejected entries' list, `retype list/undo`, `emptied list/restore`.
- Opening a note at a quote's place.
- Moving the "Update graph" panel off the Library page.
- Any model call, new table, change to matching, extraction, prompts, extractor versions or the digest of a preview.
- Accounts or a wider trust than `LocalOnly`.

## Acceptance criteria

### AC-1 · The module lists `merged_into` and prices both ways from its own records, with no model call

- **Verified by:** the module's tests (`uv run pytest apps/graph/tests` with the pipeline's environment, as
  `apps/graph/AGENTS.md` says), on invented stores.
- **Passes when:** (i) `inbox list --json` and `inbox_list` give `merged_into` for each entry: a registry key for one
  merged into a type, `P-nnnn` for one merged into an entry, `null` otherwise; (ii) on a store with 3 recorded backfill runs
  of costs 0.01, 0.02 and 0.03 and 2 notes to backfill, `spend.backfill.cost_usd` is 0.04 with `from:
  "last_backfill_runs"` and `sample` 3; with no backfill run but full runs, `from: "last_full_runs"`; with none, `null`
  and `"none"`; (iii) a content whose latest full run is under an older extractor version is counted in `spend.press.notes`,
  one under the current version and digest is not, and `covers` counts the overlap with the backfill; with `route:
  "harness"` the Harness version and digest are compared; (iv) the `digest` is the same with and without `--route` and
  equals what `types apply` checks; (v) the store's `draft_calls` and `run_runs` counts are unchanged by `types preview`.
- **Trace:** `RELEASE_PREVIEWED … press_notes press_covers`.

### AC-2 · The inbox reads as cards with quotes, in one child, with no model call

- **Verified by:** the server's tests with a stub child (`fixtures/graph-inbox-stub.mjs`) replaying
  `fixtures/graph-inbox.jsonl`; live in AC-9.
- **Passes when:** `GET /graph/inbox` starts exactly one child, which receives `initialize`, `inbox_list`,
  `registry_show` and one `inbox_show` (3 examples) per pending entry up to 30; the answer has the view's shape, at most 3
  quotes per entry, each at most 400 characters; entries merged into another entry, rejected and applied ones are absent;
  past 30 pending entries `quotes` is `null` and `GET /graph/inbox/entries/:entry` gives them; an unknown entry is `404
  entry_unknown`. With a fixture of 45 pending entries, the child receives 32 calls.
- **Trace:** `GRAPH_INBOX_SESSION_STARTED calls=…`, `GRAPH_INBOX_CALLED` per call, `GRAPH_INBOX_SESSION_FINISHED
  outcome=done`.

### AC-3 · A decision goes through the module's tool, records the server's `by` and the person's or the fixed `basis`

- **Verified by:** server tests (the stub records the arguments it received); live in AC-9 by reading `inbox_decisions`
  read-only on the stand's copy.
- **Passes when:** each of `accept`, `merge`, `defer`, `reject`, `reopen` calls the tool of that name with the request's
  fields; `by` is `owner (Inbox page)` from the routes and `owner's agent (MCP: <client>)` from the MCP; a body with `by`
  is `400 field=by`; an empty `basis` sends the action's fixed sentence; `200` carries the new status and the open
  release's size.
- **Trace:** `GRAPH_INBOX_DECIDED entry action status open_release`.

### AC-4 · Refusals and failures are answered, and nothing is written by them

- **Verified by:** server tests.
- **Passes when:** a non-JSON `POST` is `415`; a body over 4 KiB, an unknown field, `into` on `accept`, `name` on
  `reject`, `maxCalls` with `no_backfill` or without it on `backfill`, a `basis` of 201 characters are `400` with `field`;
  a module refusal is `409` with the module's `reason` and `entry` (and `usedBy` for `entry_in_use`); with no
  `graph.sqlite` every route answers `available: false, reason: graph_not_set_up` (`409` on a `POST`) and starts no
  child; a stub that never answers is `502 graph_timeout` after 20 s (fake clock) and its group is signalled; a stub that
  exits early is `502 graph_failed`.
- **Trace:** `GRAPH_INBOX_REQUEST_REFUSED`, `GRAPH_INBOX_REFUSED`, `GRAPH_INBOX_FAILED reason=…` (once).

### AC-5 · While a graph run is in hand, reading goes on, decisions and Apply wait, and the count refreshes after it

- **Verified by:** server tests with `GraphRun`'s stub holding a run; live in AC-9.
- **Passes when:** with a run in hand `GET /graph/inbox` and `GET /graph/types/preview` answer as usual, a decision is
  `409 graph_busy` and starts no child, `POST /graph/types/apply` is `409 already_running` with the run's `operationId`,
  and the view's `running` names the job; a writing call answered `in_use` by the module is `409 graph_busy`; after the
  run ends, the next `GET /graph/inbox/summary` starts a child although the kept count is under 30 s old.
- **Trace:** `GRAPH_INBOX_REFUSED reason=graph_busy`.

### AC-6 · Apply shows both prices first, spends only on the confirming request, and runs the way chosen

- **Verified by:** server tests (GraphRun's stub records the command line; the preview stub answers digests); live in
  AC-9.
- **Passes when:** `GET /graph/types/preview` passes `route` from `GraphRun`'s status and answers `backfill` and `press`
  with `costUsd` as the module gave; no `GET` starts a `types apply`; `POST /graph/types/apply` with `way: no_backfill`
  starts `types apply … --preview <digest> --by "owner (Inbox page)" --basis … --no-backfill`, with `backfill` and
  `maxCalls: 3` starts `… --max-calls 3`, and on the Harness route adds `--route harness --spend-cap <cap>`; a digest that
  differs from a fresh preview is `409 preview_stale` and starts no run, `maxCalls` below the calls is `409
  backfill_over_limit`, nothing to apply is `409 nothing_to_apply`; the finished run shows in `GET /graph/run` as `last.job:
  "apply"` with `release`, `fills`, `backfillRequests` and `costUsd` from the recorded apply lines; a recorded refused
  apply (`preview_stale`, exit 6) shows `outcome: refused, reason: preview_stale`. The "Update graph" press still starts
  `process` exactly as before (its existing tests pass unchanged).
- **Trace:** `GRAPH_TYPES_PREVIEWED`, `GRAPH_RUN_STARTED job=apply way=… max_calls=…`, `GRAPH_RUN_FINISHED job=apply …`;
  no `RELAY_DROPPED` for any recorded line.

### AC-7 · The app's MCP offers the inbox's tools under the module's names and answers as the module does

- **Verified by:** server tests over the MCP endpoint (as `Mcp.test.ts`), with the stub child.
- **Passes when:** `tools/list` holds the eleven tools of section 5 beside the existing ones; for each relayed tool, its
  input properties equal the module's in `graph-inbox.jsonl`'s `tools/list`, minus `by`, `price_in`, `price_out`, `route`;
  a call answers the recorded `structuredContent`; a refusal is an error result with `reason`; a writing call without
  `basis` is refused by the schema and starts no child; `by` reaches the child as `owner's agent (MCP: <client>)`;
  `types_apply` and `graph_run_status` behave as AC-6's route and `GET /graph/run`; the existing tools' tests pass.
- **Trace:** `GRAPH_INBOX_CALLED channel=mcp`.

### AC-8 · The logs hold no name, quote, definition, basis, by or client name

- **Verified by:** server tests that run AC-2 to AC-7 with fixture texts made of marker words, and search the captured log;
  live: the same search over the stand's server log after AC-9 and AC-10.
- **Passes when:** no marker word, no `owner (Inbox page)`, no client name and no basis text occur in the log; the events
  of section 7 occur.

### AC-9 · In a real browser, on a stand of invented data, a person decides entries and applies the release

- **Verified by:** the repository's check ("Checking a change in the running app", `docs/development.md`) on a copy of a
  stand of the invented persona whose graph store holds at least 5 pending entries of origin `model` with instances (a
  stand of `apps/graph/scenarios/types-through-the-inbox.md` or `concept-release.md`; else make one by `process` over the
  persona's notes). Chrome through Playwright; a screenshot of each step, looked at.
- **Passes when:**
  1. The sidebar shows Inbox after Graph with a badge equal to `inbox list --status pending` on the store, read before.
  2. `/inbox` shows a card per pending entry with name, definition, "Seen N times in M notes" equal to the list's
     `instances` and `notes`, and 2–3 quotes for an entry with that many examples; `GET /graph/inbox` answered in at most
     5 s (measured, with the machine named in the record only as "the check machine").
  3. Accept, Later, Reject (then its Undo), and This is the same as… (into a similar registry type, and into another
     entry) each change the entry as the module's `inbox show` reports afterwards, and the badge follows.
  4. While "Update graph" runs (pressed on the Library page), the Inbox page shows the run line and its buttons are
     disabled; after the run, the page and the badge show the run's new entries.
  5. Apply… shows the release and both ways with prices (or "price unknown") equal to `types preview --json --route
     <route>` on the store; with no way chosen the button is disabled; way (a) completes with `release` 1 (or the next
     number) and 0 model calls (`draft_calls` count unchanged), and the types appear in the Library.
  6. Optional, within USD 0.10 estimated before: on a second copy, way (b) with the shown calls; the result's cost is
     within the shown estimate's order of magnitude, or the difference is recorded.
  7. No console error, no `pageerror`.
- **Trace:** the events of section 7 for each step.

### AC-10 · An agent manages the inbox through the app's `/mcp`

- **Verified by:** an MCP client (for example the search console's client in `SearchCommand.ts`, or any streamable-HTTP
  client) against the AC-9 stand's `/mcp`.
- **Passes when:** `tools/list` holds the eleven tools; `inbox_list`, `inbox_show` on a pending entry (quotes present),
  `registry_show`, `inbox_defer` then `inbox_reopen` on one entry, and `types_preview` answer as the module's own
  commands do on the same store (same entries, statuses and digest); a write without `basis` is refused; `inbox_decisions`
  holds `by` = `owner's agent (MCP: <client name>)` for those calls.

### AC-11 · Nothing else changes

- **Verified by:** `pnpm check` and `pnpm test` from the root; the graph module's tests; the "Update graph" panel on the
  Library page in the AC-9 browser session.
- **Passes when:** all pass; the panel presses and reports a run as before; no package is added; no table, prompt,
  extractor version or preview digest of the module changes.

## Scope of change

- **May change:** `apps/graph/src/kos_graph/inbox/service.py` (`merged_into`), `inbox/preview.py`,
  `inbox/types_commands.py` and `inbox/tools.py` (`route` with `auto`, `spend`), `mcp_server.py` (the caller's operation ID kept across a call's run), new `apps/graph/tests/test_inbox_relay_sample.py`
  and its additions to the recorded samples, `apps/graph/AGENTS.md`; `apps/server/src/GraphInbox.ts`,
  `GraphInboxRoutes.ts`, `McpInbox.ts` (new, with tests), `GraphRun.ts`, `GraphRunRoutes.ts` (the job in answers), `Mcp.ts`
  (toolkit and instructions), `main.ts` (wiring), `fixtures/` (new stub and samples); `apps/web/src/` new `inbox.ts`,
  `inboxPage.tsx`, `inboxWords.ts` (with tests), `App.tsx`, `paths.ts`, `Layout.tsx`, `graphRunWords.ts` (the apply job's
  words), styles; `docs/mcp-schema.md`.
- **Deviations:** `apps/graph/src/kos_graph/mcp_server.py` is outside the list above and was changed (a root-cause fix: each call
  reset the log's operation ID, so the server's relay would have dropped every event of a session). `types_apply` asks the person
  by MCP elicitation (`McpServer.elicit`) on both ways, by the owner's answer of 2026-12-11, which the first text left to the
  client's hints. `types preview --route` also takes `auto`, and `auto` is its default. The preview's `spend` block gains
  `min_left_usd` (null on the direct route), read from the Harness pins. `harness/route.py` `_call_record` records a pass that made no
  request as cost `None`, not 0, so a Harness run's `total.cost_unknown` counts passes that spent nothing; that is outside this spec's
  "May change" and is left as it is: the price sums the attempts' costs instead and does not read `cost_unknown` on the Harness route. Amendment (a): `inbox/keys.py` (the built-in lookup `builtin_of`, beside the keys it uses) is outside the amendment's list and was changed; `extraction/run.py` needed no change (the log's counts come from `place.py`).
- **Must not be touched:** the module's matching, extraction, prompts, extractor versions, store tables and migrations;
  the pipeline; `packages/lake`; the Lake's tools; the "Update graph" panel's place.
- **Has to keep working:** the press and its answers; the module's own `kos-graph mcp` server and commands (their answers
  only gain `merged_into` and, in the preview, `spend`); every existing test.
- **Build estimate:** about 4 hours by one implementer: the module's additions and sample test 0.75 h; `GraphInbox` and its
  routes 1 h; `GraphRun`'s apply job 0.5 h; the MCP toolkit 0.5 h; the page, sidebar, picker and dialog 1.25 h. Then the
  review and the browser check. If time runs short, cut first the lazy quotes past 30 cards (show "and N more"), then the
  `press` figure (show the backfill's price only, and the words "the next Update graph may read some notes again").

## Open questions

- [answered 2026-12-11] Who the decisions record as `by`. The owner's answer: two fixed labels, "owner (Inbox page)" for a decision
  made on the page and "owner's agent (MCP: <client>)" for one made over MCP. The client's name is the client's own text, so
  the server turns control, invisible format (zero-width, bidirectional) and line-separator characters to spaces, collapses whitespace and cuts it to 60 characters (whole characters); "unnamed
  client" when empty. The module gets no new command. The page does not show who decided: the owner's word is that it is
  recorded.
- [answered 2026-12-11] Whether a person's agent may start Apply on its own. The owner's answer: yes, with the price and a
  question. An agent may apply a release through MCP, but only with the price shown and a question to the person first. The server enforces it: `types_apply`, both
  ways, takes a fresh preview, asks the person by MCP elicitation with the price in plain words, and starts only on an
  explicit accept (`person_not_asked`, `person_declined`, `preview_stale` otherwise). The tool stays marked destructive and
  open-world.

## Amendment (a), 2026-12-11

**Status: ready (read 2026-12-11, READING.md round 2, after REVIEW-10 and REVIEW-11).** The owner tried the page on the deployed instance and asked why some entries read "Seen 0 times
in 0 notes", why the inbox proposes "File" and "Folder" when the app already has them, and where an accepted type went. He
then decided (product decision of 2026-12-11, "One list of types, with a fixed built-in part and a part grown through the
inbox"; his question, marked translation: "shouldn't it be one shared list: a static part we set and a dynamic part?"; asked
whether to do its minimal part now, "Yes, now"):

> The built-in part comes with the app. It cannot be renamed, merged into or removed, and only the app makes its objects: a
> file exists when the app takes the file, not when a model reads its name in a text. [...] Every check sees the whole list.
> [...] No status is changed by code: the owner decides.

### What the code is (read at `a420458`)

- An entry's `notes` and `instances` count only the latest done full run of each content (`inbox/read.py`, `counts`,
  `_LATEST_FULL`); `inbox_show`'s examples and its `similar` rule hits come from the same instances (`counted_instances`).
  An entry proposed by a reading that a later reading of the same note superseded is therefore at 0, and its card has no
  quote, although its earlier instances are kept.
- **The graph's registry does not hold the app's types.** Its `system: true` types are its own value vocabularies
  (`assertion`, `state_vocabulary`, `assertion_status`, `time_kind`, `date_precision`, `reference_rule`, in
  `registry/base.toml`), and `thing` is a reserved key there (`registry.py`, `RESERVED`). The app's built-in types are the
  Lake's (`packages/lake/src/SystemObjects.ts`: `#thing`, `#document`, `#text`, `#file`, `#folder`, formats). The module
  knows of them only `system:thing` and `system:file` as Lake IDs. So a proposal "File" meets nothing: `_existing_type`
  (`extraction/draft.py`) looks at the registry's types, and placement (`inbox/place.py`) at the inbox's entries; it becomes
  a new entry, and later items typed "File" join it by its form (`form_index`). The made-by-code types of the registry
  (`content`, `meeting_recording`, `assertion`, `system_work`) are already met: a proposal of one of their names is
  `existing_type`, and items typed so are `reserved_type`.
- The do-not-propose text of both routes is one function, `do_not_propose_block` (`inbox/read.py`): the staged passes'
  `do_not_propose` block (`extraction/stages.py`, roots, subtypes and links) and the Harness `REGISTRY.md` (`harness/inputs.py`,
  `registry_text`). It is a data block, not part of a prompt template: no prompt digest and no Harness pin covers its text.
- A merge into a registry type marked `system` is refused `merge_target_unknown` (`inbox/service.py`); the server's registry
  view leaves out the made-by-code types, and the page's picker any type marked `system`.

### The built-in types

**The built-in types** are the app's types that the owner's decision names: `thing`, `file`, `folder` and `text`. The module
holds them as one fixed list (in `registry.py`, beside `CODE_OBJECT_TYPES`): each with its name as the app gives it (the
Lake's), its Lake ID (`system:<name>`), and its forms, the notes being in Russian, Kazakh and English:

| Built-in | Forms |
|---|---|
| `thing` | `Thing` |
| `file` | `File`, `Файл`, `Файлдар` |
| `folder` | `Folder`, `Папка`, `Папок`, `Папкалар` |
| `text` | `Text`, `Текст`, `Мәтін` |

**A name meets a built-in type** when its normalised key equals a form's normalised key, or its proposal stem key
(`inbox/keys.py`, `proposal_stem_key`) is not empty and equals a form's. The Latin (transliteration) key is never used here:
the two keys used keep the script, so a Latin name meets only a Latin form and a Cyrillic name only a Cyrillic one. Letter
case and the plurals and cases the stem key cuts do not matter (`FILE`, `Files`, `Файлы`, `Файлов`, `Папки`, `Тексты`,
`Мәтіндер`); the forms the stem key does not reach are listed (`Папок`, `Файлдар`, `Папкалар`). English `Fail`, `Fails`,
`Fille`, Russian `Филе`, and `Filing`, `Textile`, `Text message`, `File system` meet nothing. The lookup is built once, beside
the list. A comment there says the list mirrors the Lake's `systemTypes` and that a change of it is a change of this
amendment.

The registry's `system: true` vocabularies are not built-in types in this sense: they are kinds of values, not things, and
their names ("State", "Time kind") would catch ordinary proposals such as a country's state. `document` and the formats
(`plaintext`, `markdown`, `commonmark`) are left out too: the decision names four types, and a document a note mentions
(a contract, a report) is often not a document in the Lake.

### What changes

**A1. Zero in the latest readings (the module).** Every entry of `inbox list` / `inbox_list` and `inbox show` /
`inbox_show` gains:

- `notes_ever`: the contents that hold an instance of the entry in any done full run;
- `instances_ever`: for each of those contents, the entry's instances in that content's latest done full run that holds
  any, summed. So a note read three times is counted once, by its latest reading that saw the entry, and `notes_ever` ≥
  `notes`, `instances_ever` ≥ `instances`.

`notes` and `instances` keep their rule. When an entry's counted instances are none, `inbox_show` takes its examples, and
its `similar` rule hits, from the instances `instances_ever` counts (one per note first, then by note order, as now), and
each such example carries `earlier: true`; otherwise every example carries `earlier: false`. Its `notes` (content IDs)
then follows the examples: the contents `notes_ever` counts, in the same order, so the answer never shows earlier examples
under an empty list of notes. **Earlier quotes are shown**: they are the only evidence the owner has for an entry at zero,
and the mark says they may no longer be in the note. The words of `inbox show` print the notes line as
`Notes (earlier readings): N` then, and end each such example's line with `(earlier reading)`; the tool's description says
that `notes` and the examples come from earlier readings when `instances` is 0.

**A2. Zero on the page and over the app's MCP.**

- `GraphInbox` decodes the three fields and `earlier`; an entry of the view gains `notesEver`, `instancesEver` and
  `builtin` (A5), and a quote `earlier?: true`. The first 30 pending entries given quotes are taken most `notes` first,
  then most `notesEver`, then by entry ID.
- In each section of the page (To decide, Ready to apply, Later), the entries with `instances` > 0 come first (most notes
  first, then entry ID), then those at 0 (most `notesEver` first, then entry ID).
- An entry at 0 replaces "Seen N times in M notes" with "Not seen in the latest reading of any note. Earlier readings saw
  it N times in M notes." (`instancesEver`, `notesEver`), or, when `notesEver` is 0, "Not seen in any note so far."
  Its quotes, when earlier, stand under the line "From earlier readings; the notes may have changed since:".
- The app's `inbox_list` and `inbox_show` relay the module's answer as they do now, so they carry the fields; the
  description of `inbox_list` says what `notes_ever`, `instances_ever` and `builtin` mean, and `inbox_show`'s that an
  example with `earlier: true` comes from an earlier reading. `docs/mcp-schema.md` says the same.

**A3. Accepted (the page).** A settled card (Ready to apply, Later) says its status once:

| Status | Line under the name | Sentence below it |
|---|---|---|
| `accepted` | the seen line alone (A2's zero line when at 0) | "Accepted. It appears in your types after Apply." |
| `merged` into a type | the seen line alone | "Merged into <type>. Its names are added to that type after Apply." |
| `deferred` | "for later · " and the seen line, as now | none |

Nothing else of the two sections changes.

**A4. Built-in types in the model's prompt (the module).** `do_not_propose_block` for the object levels (`root`, and
`subtype` under any root) begins with one line per built-in type, `- <name> (built into the app; never propose it)`, before
the rejected entries' lines; the link level is unchanged. The block is then never `(none)` at the object levels. The
built-in lines are not counted in the limit of 100 and are not filtered by a `scope: listed` allowance (they come from no
note). Both routes take it as they take the block now: the staged roots and subtypes passes, and the Harness `REGISTRY.md`
under "# Do not propose", "Object types:". No internal ID is written: no Lake ID, no registry key. `pending_block` ("Types
proposed earlier") leaves out every open entry whose `builtin` (A5) is set, before its cut to 40 entries (so 40 other
entries can still be shown), and the prompt never shows a built-in name as a type proposed earlier.

**A5. Built-in types at placement (the module).**

- **Proposals.** In `validate_stage`, a `type_proposal` of level `root` or `subtype` whose name meets a built-in type gets
  `builtin` (the built-in's name) and no `existing`; this check comes before the registry's types and the merged entries'
  forms. Placement gives it the outcome **`builtin`**: no entry is made or joined, no form is added (to an open, a rejected
  or any other entry), and no instance is entered. Its row in `inbox_proposals` is written with the outcome
  `existing_type` and `resolved_to` the built-in's Lake ID (`system:file`): the table's check admits no other outcome and
  this amendment changes no table; the Lake ID cannot be a registry key, so the row is told apart.
- **The inbox's forms.** `form_index` and `merged_type_forms` (`inbox/read.py`) leave out every form that meets a built-in
  type, whatever entry holds it: a built-in name never types an item as an entry or as a type an entry was merged into.
- **Items: the built-in check comes last.** An object's `type` is resolved as step 8R says now, with one change: a text, or a
  part of `<X> (<Y>)`, that names a proposal of this answer which got `builtin` counts as not resolved. Only when the whole
  text and each of its parts have failed is the whole text checked: when it meets a built-in type, or is the `id` of a
  proposal that got `builtin`, the item is marked `reserved` with `builtin` set; else it is `unknown_type` as now. So
  `Work (Thing)` and `work (Folder)` resolve to Work as before, `File` and `Папки` are built-in, and `Gadget (File)` is
  `unknown_type` (its whole text meets no built-in). The rule holds in the roots and backfill passes, and in the subtypes
  pass for each of its texts (`<Y>`, then `<X>`, then the whole) against the subtree, the proposals and the forms; there a
  `subtype` item left with a built-in whole text is dropped with the reason `builtin`, as an `unknown_type` one is, and its
  object keeps its root type, so `Project (Thing)` still refines to Project.
- **What a reserved built-in item does.** It is dropped as a `reserved_type` item is: it makes no object, no claim, no
  index row, no link endpoint, no inbox instance and no fill or backfill item, and the draft keeps it with its decision
  `reserved_type`. Only the app makes objects of a built-in type.
- **Logs and answers.** `PROPOSALS_FOUND` gains `builtin` (proposals) and `builtin_items` (items dropped so);
  `MATCHES_DECIDED`'s `reserved` counts those items as it counts the made-by-code ones; `process`'s output line gains
  `proposals_builtin`. Both counts come from `command_summary` (`inbox/place.py`), which also selects `resolved_to` from
  the command's `inbox_proposals` rows: an `existing_type` row whose `resolved_to` begins with `system:` counts in
  `proposals_builtin`, and every other `existing_type` row in `proposals_existing_type`. The draft's proposal row has
  `outcome: "builtin"`. No name, form or quote is logged.
- **The list's `builtin` field.** Every entry of `inbox_list` and `inbox_show` gains `builtin`: the built-in's name when the
  entry is of kind `object_type` and its own name (`inbox_entries.name`) meets a built-in type, else `null`. No form counts:
  a form placement joined already meets the entry's keys, and a form copied in by a merge between entries, or given by
  `inbox add`, is another name's. So an entry `Документ` into which the owner merged a pending `File` keeps `builtin: null`
  and stays in "Types proposed earlier"; only its form `File` stops typing items (above). Its status is not changed by code,
  by a run or by a read.
- **A pending card with `builtin`** says, above its buttons: "The app already has the built-in type “<builtin>”. Things of
  this type come from the app itself, not from your notes, so we suggest Reject." Its buttons are as for any entry. A
  settled card (accepted, merged, deferred) does not show it: the owner has decided.
- **The merge picker stays as it is.** The built-in types are not in the graph's registry, so the picker does not offer
  them and `inbox_merge` into one is refused `merge_target_unknown`, as a merge into a `system` type is.

**What does not change.** The rule of `notes` and `instances`; the price (`types preview`, its `spend` block and digest);
the release and the apply; the fill and the backfill (they never meet a built-in item, which is reserved); the Harness
route's pins (its `INPUT_LAYOUT` too: no heading of `REGISTRY.md` changes), caps and spend limits; the decision labels
(`by`, fixed `basis` sentences); the prompt templates, their digests and the extractor versions. A note already read keeps
its draft and is not read again for this amendment: the rule acts on the next reading of a note. No status, table or
migration changes; `inbox add` of a built-in name is not refused (out of scope, with an accept of a pending built-in entry:
the owner decides, the card advises).

### Acceptance criteria of Amendment (a)

#### AC-12 · The module counts earlier readings and gives their quotes, marked

- **Verified by:** the module's tests, on an invented store.
- **Passes when:** with one content read three times (done full runs), entry A having 4 instances in the first run and
  none later, entry B 2 instances in the first and 3 in the third, entry C (origin `owner`) no instance: A is `notes` 0,
  `instances` 0, `notes_ever` 1, `instances_ever` 4; B is 1, 3, 1, 3; C is 0, 0, 0, 0. `inbox_show` on A gives up to
  the requested examples from the first run, each `earlier: true`, and `notes` holding that content (not `[]`), its words
  `Notes (earlier readings): 1`; on B its examples from the third run, each `earlier: false`; on C `notes: []` and no
  example; `similar` of A reads A's earlier instances. A not-done run's instances are never counted. `inbox_list`
  and `inbox_show` carry the same fields over `kos-graph mcp`.

#### AC-13 · The prompts of both routes name the built-in types, and nothing that decides a re-read changes

- **Verified by:** the module's tests.
- **Passes when:** the roots and subtypes passes' `do_not_propose` block and the Harness `REGISTRY.md` "Object types:" under
  "# Do not propose" begin with `- thing`, `- file`, `- folder`, `- text` lines (with the fixed suffix), then the rejected
  entries; the links block and `REGISTRY.md`'s "Link types:" are unchanged; no line holds `system:` or a registry key; a
  pending entry named `Files` is absent from the `pending` block and from "Types proposed earlier"; with 100 rejected
  entries all 100 are still listed; `prompt.staged_digest()`, `passes.passes_digest()` and every extractor version are
  equal before and after the change.

#### AC-14 · A proposal of a built-in name is not placed, and its items are dropped and counted

- **Verified by:** the module's tests: one real `process --passes staged` command with injected answers (`--answer-dir`)
  over two invented notes of the persona, on an invented store and the fake Lake; and the same answers through the Harness
  route's assembly. No model is called.
- **Passes when:**
  1. The answers propose `Files` (note 1), `Папки` (note 2), `Filing` and `Content`, with object items of each, and also
     give object items typed `file`, `Файлов`, `Work (Thing)`, `work (Folder)` and `Gadget (File)` directly; a pending
     entry `File` exists before.
  2. No entry is made for `Files` or `Папки`; the `File` entry gains no form and no instance, and its status stays
     `pending`; the draft's proposal rows are `outcome: "builtin"`; `inbox_proposals` holds `existing_type` rows with
     `resolved_to: "system:file"` and `"system:folder"`.
  3. The items of `Files` and `Папки` and those typed `file` and `Файлов` are `reserved` with `builtin` set, and, read from
     the store after the command, the objects, claims and index rows are exactly those of the other items: none has the
     name of a built-in item, and their counts equal a run of the same answers with the built-in items removed.
  4. `Work (Thing)` and `work (Folder)` are objects of type `work`, as before this amendment; `Gadget (File)` is dropped
     `unknown_type`.
  5. `Filing` keeps the outcome `new` and `Content` `existing_type` (`resolved_to: "content"`).
  6. The command's one output line has `proposals_builtin: 2` and `proposals_existing_type: 1`; `PROPOSALS_FOUND` has
     `builtin=2` and `builtin_items` equal to the reserved built-in items; `MATCHES_DECIDED reserved` counts them.
  7. A subtypes answer typing `Project (Thing)` refines to Project; one typing `Folder` is dropped `builtin` and its object
     keeps its root type.
  8. With 41 open entries of level `root`, one of them named `File`, the `pending` block lists the 40 others.
  9. The Harness route's assembly of the same answers gives the same outcomes.

#### AC-15 · The list says which entries have a built-in name, and nothing changes their status

- **Verified by:** the module's tests, on an invented store with the fake Lake.
- **Passes when:**
  1. `inbox_list` gives `builtin: "file"` for pending entries named `File`, `files`, `Файлы` and `Файлов`, `"folder"` for
     `Folder` and `Папок`, `"text"` for `Мәтін`, and `null` for `Fail`, `Fails`, `Fille`, `Филе`, `Filing`, `Document`
     and every link entry.
  2. With a pending `File`, a pending `Мәтін` and a deferred `Folder` entry, and one accepted ordinary entry so that the
     apply has a release, the three built-in entries' statuses and `inbox_decisions` rows are unchanged after one real
     `process` command (AC-14's answers) and after one `types apply --no-backfill`, read from the store after each.
  3. `inbox_merge` of the `File` entry with `into: "file"` is refused `merge_target_unknown`, writes no decision, and
     leaves its status `pending`; `registry_show` holds no built-in type.
  4. After `inbox_merge` of a pending `File` into a pending `Документ`, `Документ` has `builtin: null`, is still listed in
     the `pending` block, and `form_index` does not map `file` to it.

#### AC-16 · The server and the page show the counts, the order and the words

- **Verified by:** the server's tests (the stub replays a sample with A, B, C and a `File` entry recorded by the module's
  test, as AC-2) and the web app's tests of `inboxWords.ts`.
- **Passes when:** the view carries `notesEver`, `instancesEver`, `builtin` and `earlier` as the module gave them; the 30
  entries quoted are taken in the amended order; each section lists the entries at 0 after the others in the amended
  order; the zero, earlier-quotes, accepted, merged and built-in lines read as A2, A3 and A5 say; an accepted or merged
  card states its status once (no "accepted" or "merged into" word in the line under its name); the built-in advice is on
  a pending card and on no accepted, merged or deferred one; the merge picker's options are unchanged.

#### AC-17 · In a real browser and over the app's MCP, on a stand of invented data

- **Verified by:** the repository's check, as AC-9, on a stand whose store was made by the build before this amendment
  (`a420458`) with injected answers: a pending `File` entry with instances, an entry A at 0 after a later reading of its
  note (the note changed, the second answer without the proposal), and an entry accepted; then the new build. And an MCP
  client against the stand's `/mcp`, as AC-10.
- **Passes when:** A's card reads "Not seen in the latest reading of any note. Earlier readings saw it N times in M notes."
  with N and M equal to `inbox list --json`'s `instances_ever` and `notes_ever`, its quotes under the earlier-readings
  line, and it stands after the entries with sightings; the accepted card has its "after Apply" line; the `File` card has
  the built-in line and Reject works on it, the status changing only then; an "Update graph" press over a note whose
  injected answer proposes `File` makes no new entry and the `File` entry's counts do not grow; `inbox_list` and
  `inbox_show` over `/mcp` carry `notes_ever`, `instances_ever`, `builtin` and `earlier` equal to the module's commands.
  Screenshots of each card, looked at; no console error.

#### AC-18 · Nothing else changes

- **Verified by:** `pnpm check` and `pnpm test` from the root; the graph module's tests; AC-1 to AC-11's tests unchanged.
- **Passes when:** all pass; `types preview`'s answer and digest on the AC-12 store are equal before and after; no table,
  migration, prompt template, digest, pin, extractor version or decision label changes; AC-8's log search finds no name,
  form or quote in the new events' fields.

### Scope of change of Amendment (a)

- **May change:** `apps/graph/src/kos_graph/registry.py` (the built-in list), `inbox/keys.py` (the built-in lookup),
  `inbox/read.py` (the counts over all readings, the earlier instances, the two blocks, the forms left out), `inbox/place.py` (`builtin`), `inbox/service.py` (`public`,
  `inbox_show`, its words), `inbox/tools.py` (descriptions), `extraction/draft.py` (the built-in check), `extraction/run.py`
  (the counts of the log and the output line), the module's tests and its recorded samples, `apps/graph/AGENTS.md`;
  `apps/server/src/GraphInbox.ts`, `McpInbox.ts` (descriptions), their tests and `fixtures/`; `apps/web/src/inboxWords.ts`,
  `inboxPage.tsx`, their tests and styles; `docs/mcp-schema.md`.
- **Must not be touched:** what "What does not change" names; `packages/lake`.
- **Build estimate:** about 2 hours: the module 1 h, the server and the page 0.75 h, the samples 0.25 h; then two reviews
  and the browser check.

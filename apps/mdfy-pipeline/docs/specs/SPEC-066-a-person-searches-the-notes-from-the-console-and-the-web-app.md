---
id: SPEC-066
title: A person searches the notes from the console and from the web app, through the one request and answer of the MCP tool search
roadmap: R-07
status: ready
created: 2026-12-01
updated: 2026-12-01
---

Task: [T-084](../../tasks/done/T-084-a-person-searches-the-notes-from-the-console-and-the-web-app.md). Decision: [DEC-066](../decisions/DEC-066-one-search-contract-in-the-mcp-schema-the-console-speaks-mcp-the-web-app-a-thin-route.md) (where the contract lives, how the console and the web app ask, the route's path). Builds on [SPEC-063](SPEC-063-agents-search-notes-by-words-and-meaning-over-mcp.md) (the tool `search`, its input, answer, states and log), [SPEC-061](SPEC-061-agents-read-processing-and-the-note-over-mcp.md) (note content IDs, byte offsets) and [SPEC-050](SPEC-050-show-processing-and-the-note-in-the-web-app.md) (the Note panel, `GET /notes/<content ID>`).

The owner's request (2026-12-01, translations): how can he try search himself, "at least from the console, but best right in the UI"; then "Yes, both", one task; then "think through the contracts too".

## Current state (checked in the code at `2721fb9`)

- The tool `search` is in `apps/server/src/McpSearch.ts`: input schema `SearchParameters`, answer schema `SearchAnswer`, refusal `SearchRefused`; the work (file IDs checked against the Lake, `Search.query`, `Search.progress`, the answer shaped, events `MCP_SEARCH_READ`, `_UNAVAILABLE`, `_REFUSED`, `_FAILED` under function `McpSearch`) is the closure `run` inside `SearchToolHandlers`, reachable only through `/mcp`.
- `/mcp` refuses any request with an `Origin` header (`Mcp.ts`, `allowedOrigins: []`); it needs `initialize` and a session header before `tools/call`, and answers plain JSON (as `McpSearch.test.ts` drives it).
- HTTP routes are one file per area, merged in `apps/server/src/main.ts`; `ProcessingRoutes.ts` is the pattern (refusal `{message}`, `Cache-Control: no-store`, `X-Operation-Id`, `LocalOnly.layer`). The web app's dev proxy passes `/notes` on already (`apps/web/vite.config.ts`).
- The web app: routes in `App.tsx`, paths in `paths.ts`, shell in `Layout.tsx` (sidebar with Library; header `kos-bar` with the Breadcrumb). The Note panel (`notePanel.tsx`) shows the current version's note of a file, read through `noteSource.ts` from `GET /notes/<content ID>` (with its `sha256`), cut at 2,000,000 UTF-16 units (`cutNote`), drawn as literal text in a `<pre>` or, for enriched PPTX, XLSX and CSV, by `NoteContents` (`noteContentsView.tsx`), which draws generated Contents rows differently from their source text.
- Web tests: `vitest` for `src/**/*.test.ts` (Node, no DOM); Playwright e2e in `apps/web/e2e`, whose servers always run with `SEARCH_DISABLED=true` (`e2e/childEnv.ts`).
- The root `package.json` has the scripts `dev`, `start`, `check`, `test`, `test:ci`, `build`. pnpm 11.10.0 (the pinned `packageManager`) has a command of its own named `search` (aliases `s`, `se`, `find`: a search of the package registry), and a built-in command wins over a script of the same name, so `pnpm search "question"` would send the question to the registry. A script named `search` is reached only by `pnpm run search`. pnpm's `run` writes the script's command line to stderr (`$ …`) unless `--silent`, and on a non-zero exit its reporter writes "Command failed with exit code N." through stdout (pnpm's bundle, `reportLifecycleError` and the default reporter's `process.stdout.write`) and then exits with the script's code (`killProcesses(errno)`); `--silent` makes the reporter silent. Read in pnpm's bundled code on 2026-12-01, not run.
- MCP sessions: Effect's stateful MCP runtime keeps every HTTP session in memory until the process ends, and ends one only on `DELETE /mcp` when `McpServer.layerHttp` is given `allowSessionTermination: true` (204, then `404` for that session ID); `Mcp.ts` does not set it, so `DELETE /mcp` answers `405` and every agent connection leaves a small entry until restart.
- The server's HTTP logger (on by default in `HttpRouter.serve`) writes one line `Sent HTTP response` per request with `http.method`, `http.url` (the path without its query) and `http.status`; it is the only trace of an MCP request that writes no event of its own (`initialize`, `get_object`).

## What we build

### 1. One contract, written once

The request and the answer are those of the MCP tool `search`, unchanged: no field is added, removed or renamed by this slice. Their one home is `docs/mcp-schema.md`, "Searching the notes" (DEC-066). That section gains:

- **One example**, a request and its answer, each in a fenced `json` block between the HTML comments `<!-- search-example-request -->` … `<!-- /search-example-request -->` and `<!-- search-example-answer -->` … `<!-- /search-example-answer -->`. The text to put there is the example below. A server test reads both blocks and decodes them with the tool's own `SearchParameters` and `SearchAnswer` (strict: an unknown field fails); a web test decodes the answer with the web app's reader (below), with unknown fields refused in that test only. At run time the web reader ignores fields it does not know, so a field the server adds later does not break the page; it refuses an answer that lacks a field it reads. So the document, the server and the web app fail together when one moves.
- **Who uses it**: one paragraph saying that the console (`pnpm --silent run search`) is an MCP client of this tool and that the web app sends the same request to `POST /notes/search`, which answers the same JSON as the tool's `structuredContent`.
- **What search does not do yet**: the list of "Gaps" below marked out, one line each, and the recipe for searching within one note.

`docs/architecture.md` (search module section), `docs/development.md` (a new short "Search by hand" section) and `apps/search/docs/child-interface.md` (one line: the server's answer to callers is described there) point to that section and do not repeat the fields.

Example request:

```json
{
  "query": "when must the supplier deliver",
  "limit": 5,
  "unitsPerNote": 2,
  "filters": { "kinds": ["pdf", "docx"] }
}
```

Example answer:

```json
{
  "operationId": "6f1d2c9e-3b7a-4c55-9a21-0e8d4b6f7a13",
  "search": { "state": "ready" },
  "index": { "notes": 42, "units": 1311, "pendingNotes": 0, "pendingVectors": 0, "complete": true },
  "engines": { "words": "used", "exact": "no_terms", "vectors": "used", "reranker": "used" },
  "notes": [
    {
      "contentId": "sha256:f245bf6913791c35ae6570bbb86958c35ac200bf95291ca841ef96d4b2cdf5f6",
      "note": { "contentId": "sha256:ca89aaca6c6f0a4d29a871f07034320dcf304b99811f305c3ff9036a4a2fc8cc", "epoch": 1, "bytes": 48210 },
      "current": true,
      "fileIds": ["8c7dd922-ad47-494f-a02c-388e12c00eac"],
      "kind": "pdf",
      "docType": "contract",
      "topic": "Supply contract for office furniture",
      "score": 3.412,
      "units": [
        {
          "unitId": "f12", "family": "fragment", "anchor": "mdfy-v3-0-f12",
          "range": { "offset": 18234, "bytes": 1890 },
          "page": { "first": 3, "last": 3 },
          "context": "Supply contract for office furniture · 4. Delivery",
          "text": "4.1. The Supplier delivers the Goods within 30 (thirty) calendar days of the advance payment…",
          "truncated": true,
          "rank": 1, "score": 3.412, "relevance": 0.947,
          "matched": ["words", "vector"], "via": ["unit", "fact"]
        },
        {
          "unitId": "f13", "family": "fragment", "anchor": "mdfy-v3-0-f13",
          "range": { "offset": 20124, "bytes": 1102 },
          "page": { "first": 3, "last": 4 },
          "context": "Supply contract for office furniture · 4. Delivery",
          "text": "4.3. A delay of more than 10 days entitles the Buyer to a penalty of 0.1% of the price per day.",
          "truncated": false,
          "rank": 3, "score": 1.874, "relevance": 0.512,
          "matched": ["words"], "via": ["unit"]
        }
      ]
    }
  ]
}
```

### 2. The route `POST /notes/search`

- The handler's work moves out of the toolkit closure into one exported function of `McpSearch.ts` (called here **the search function**) that takes an operation ID, a decoded request and the channel, and returns the answer or a `SearchRefused`. The tool and the route both call it; neither holds search logic of its own. The tool's behaviour, input schema, answer, messages and description do not change.
- `Content-Type` must be `application/json` (parameters such as `charset` allowed); anything else is `415` `{ message, operationId }` and the body is not read. This protects against a page open in a browser on this machine but served from another origin, such as another program's page on another `localhost` port, which `LocalOnly` lets through because it compares host names, not ports: such a page could send a simple `text/plain` POST without asking first and start paid rerank calls, though it could not read the answer. A JSON content type makes the browser ask first (a CORS preflight), which the server never grants. A program on this machine is inside the trust and is not kept out.
- Body: the request JSON, at most 1 MiB, decoded with `SearchParameters` with unknown fields refused, exactly as the tool decodes its arguments. Defaults are the tool's (`limit` 8, `unitsPerNote` 3, `versions` `current`).
- Answers, each with `Cache-Control: no-store` and `X-Operation-Id` (the operation of the request in the server's log, equal to the answer's `operationId` when there is one):

| Case | Tool (MCP) | Route |
|---|---|---|
| An answer, the module ready or not | `isError: false`, `structuredContent` | `200`, the same JSON as `structuredContent` |
| Body not JSON, over 1 MiB, or refused by `SearchParameters` | JSON-RPC `-32602`, nothing logged | `400` `{ message, operationId }`; the module is not asked; one event `SEARCH_REQUEST_REFUSED` |
| `Content-Type` not `application/json` | (MCP answers `415` itself) | `415` `{ message, operationId }`; one event `SEARCH_REQUEST_REFUSED` |
| A file ID that names no file, or not a file | `isError: true`, message | `400` `{ message, operationId }`, the same message text |
| The module could not answer, or an error nobody foresaw | `isError: true`, message | `502` `{ message, operationId }`, the same message text |

- `message` of a `400` for a refused body says in words what was wrong and names the field when the schema names one (for example `limit`); it never echoes the query.
- Guard: `LocalOnly.layer`, like every route: a `Host` that is not loopback or `ALLOWED_HOST`, or an `Origin` of another host, gets `403`. Unlike `/mcp`, the web app's own `Origin` is allowed; `/mcp` keeps refusing every `Origin`.
- `GET /notes/search` is not a search: it stays the existing note route, which refuses `search` as a content ID (`400`).

### 3. The console: `pnpm --silent run search`

`apps/server/src/SearchCommand.ts`, run by Node from the root script `"search": "node apps/server/src/SearchCommand.ts"`. Written with what `effect` and Node give; no new dependency. Never `pnpm search`, which is pnpm's registry search (see "Current state").

```
pnpm --silent run search [options] "question"     # the documented form: stdout holds only the console's output
node apps/server/src/SearchCommand.ts [options] "question"   # the same, without pnpm, from the repository root
```

`pnpm run search …` without `--silent` also works, but pnpm then writes its own command line (with the question) to stderr and, on a non-zero exit, a line such as "[ELIFECYCLE] Command failed with exit code N." to stdout; the exit code stays the console's. `docs/development.md` ("Search by hand") gives the two documented forms and says why not `pnpm search`.

- **Where it asks.** `--url URL` (default `http://127.0.0.1:<PORT>`, with `PORT` from the environment as the server reads it, else `8100`). It speaks MCP to `<URL>/mcp` as an agent does: `initialize` (client name `knowledge-os-search-console`), `notifications/initialized`, `tools/call` `search` with the request; no `Origin` header. It waits at most 30 s for the answer. Once it has a session it ends it with `DELETE /mcp` (its session ID and protocol version headers) before it exits, whatever the outcome after `initialize` (an answer, a refusal, a timeout of the call, an interrupt by Ctrl-C); a refused or failed `DELETE` changes neither the output nor the exit code.
- **The request** is built from the options, one to one with the contract: `--limit N`, `--units N` (`unitsPerNote`), `--all` (`versions: "all"`), and repeatable `--kind`, `--doc-type`, `--person`, `--org`, `--place`, `--tag`, `--file` (file ID), `--content` (content ID). The query is the remaining arguments joined by one space. The console checks nothing the tool checks: a value out of range is the tool's to refuse.
- **`--json`**: prints the answer's `structuredContent` as JSON (two-space indentation) on stdout and nothing else there; no other tool call is made (the session's `initialize` and closing `DELETE` still are).
- **Human output** (default), on stdout:

```
Search: words used · meaning used · reranker used · index complete (42 notes, 1,311 passages)
1 note, 2 passages · operation 6f1d2c9e-3b7a-4c55-9a21-0e8d4b6f7a13

1. Supply contract 2026.pdf — Supply contract for office furniture  [pdf · contract]
   #1  page 3 · score 3.41 · relevance 0.95 · words, meaning · via fact
       4.1. The Supplier delivers the Goods within 30 (thirty) calendar days of the advance payment…
       read_note contentId=sha256:f245bf6913791c35ae6570bbb86958c35ac200bf95291ca841ef96d4b2cdf5f6 offset=18234 maxBytes=1890
   #3  pages 3–4 · score 1.87 · relevance 0.51 · words
       4.3. A delay of more than 10 days entitles the Buyer to a penalty of 0.1% of the price per day.
       read_note contentId=sha256:f245bf6913791c35ae6570bbb86958c35ac200bf95291ca841ef96d4b2cdf5f6 offset=20124 maxBytes=1102
```

  - The first line is the state line of "Words for the states" below. The second counts notes and passages and gives the operation ID.
  - A note's heading: its number in `notes` order; the **name** of its first file (`fileIds[0]`), read with one `get_object` call per note shown (none with `--json`); then ` — ` and `topic` when not null; then `[kind · docType]` (docType left out when null). With more files: `(+N more files)`. A note whose name cannot be read (no file, refused) shows `topic`, or `(no topic)`, and its content ID shortened as `sha256:` + first 4 + `…` + last 4 hex.
  - Each passage, in `rank` order within its note: `#rank`, the place (below), `score` and `relevance` with two decimals (`relevance` left out when absent), `matched` as words (`words`, `exact terms`, `meaning`), and `via` the guide rows other than `unit`; then `text` with its whitespace collapsed to single spaces, ending with `…` when `truncated`; then the `read_note` coordinates (`maxBytes` the larger of `range.bytes` and 1,024).
  - With no notes and the module ready: `Nothing found.` after the two lines. A note with `current: false` (only with `--all`) is marked `[earlier version]`.
- **Exit codes and failures** (the message on stderr, one line, in words):

| Code | When | Message (in substance) |
|---|---|---|
| 0 | The module answered, with notes or none | — |
| 1 | `search.state` is not `ready`: the answer is printed (in `--json`, the JSON) | starting: "Search is starting; try again in a few seconds." · down/disabled: "Search is turned off on this server." · down/other: "Search is down (reason)." · stopping: "Search is stopping." |
| 2 | A usage error found before any request: no query, an unknown option, an option without its value, `--limit`/`--units` not an integer | the usage line |
| 3 | The tool refused the call (`isError: true`) or its arguments (`-32602`) | the tool's message, then `operation <id>` when it names one |
| 4 | No answer from a Knowledge OS server at the address: connection refused or reset, 30 s passed, `403`, or not an MCP answer | "No Knowledge OS server answered at URL" with the cause in words (not running, refused this address, timed out, not Knowledge OS) |

- **Server side, one option.** `Mcp.ts` gives `McpServer.layerHttp` `allowSessionTermination: true`, so `DELETE /mcp` ends a session (`204`) instead of `405`. Who may send it is bounded by `LocalOnly` and by holding the session ID; any MCP client (an agent included) may now end its own session. Nothing else in `Mcp.ts` changes.
- **Log.** The console's own events go to stderr only with `--log`, as JSON lines in the server's trace form, function `SearchCommand`: `COMMAND_STARTED` (5: `query_chars`, `filters`, `url_host`), `SESSION_OPENED` (8), `SEARCH_ANSWERED` (9: `operation_id` from the answer, `state`, `notes`, `units`, `exit`), `SEARCH_FAILED` (10: `stage` `connect`/`initialize`/`call`, `reason`, `exit`). Never the query, a passage, a name or the URL's path. The full trace of a call is the server's, found by the operation ID the output prints.

### 4. The web window: the page `/search`

- **Where.** A page at `/search`; the query is in the address, `/search?q=<query>`, so a reload asks again and Back returns to it. The sidebar gets an item **Search** (the lucide `Search` icon) above Library; the breadcrumb shows "Search". The page has a search field (labelled "Search the notes", focused when the page opens) and a submit button.
- **Asking.** Enter or the button runs a search: the address becomes `/search?q=<trimmed query>` (a new history entry) and the page sends `POST /notes/search` with `{ "query": q, "limit": 20, "unitsPerNote": 3 }` from its own origin. It does not search while the person types (each search may cost a rerank call). The page trims with the server's whitespace set (`trimQuery` and `pythonSpace` of `McpSearch.ts`, the module's Python set), not JavaScript's `trim`; its copy of the set is checked by a web test that reads `McpSearch.ts` and requires the two to be equal. An empty query (after trimming) does nothing; one over 1,000 characters (code points after trimming) is not sent and the page says "A question is at most 1,000 characters." A new search aborts the one still running. The page keeps, in memory, the last answer for each query it asked in this tab, so Back to a results page shows that answer without asking again; a reload asks again.
- **While waiting:** "Searching…" in a `role="status"` line; the field stays usable.
- **The state line**, above the results, from `search`, `engines` and `index`, in the words of "Words for the states" below.
- **Results, grouped by note**, in `notes` order. Each group:
  - heading: the **name of its first file** from the browser's Lake (`fileIds[0]`), as a link to that file's page; when the Lake has no such file yet, `topic`, else "A note without a title". Under it, in small text, `topic` (when not null and not the heading), `kind`, `docType`, and "also in N other files" when `fileIds` has more than one.
  - each passage, in `rank` order: a link whose text is the passage `text` (whitespace collapsed, `…` when `truncated`), with a line above it: `#rank`, the place, `score` with two decimals, `relevance` with two decimals when present, which engines matched (`words`, `exact terms`, `meaning`). The link's address is the passage address below. Every passage is reachable by Tab and opened by Enter; a middle click opens it in a new tab.
  - a hit with no `fileIds` (it was current when indexed and is not now) is shown without a link, with "No file has this version now."
- **Nothing found** (ready, no notes): "Nothing found for “q”." plus the incomplete-index line when `index.complete` is false.
- **Failures:** `400` shows the server's `message`; `502` "The search couldn't be answered." with the operation ID in small text; a network failure or no answer in 30 s: "The server didn't answer." In each a "Try again" button repeats the request. `403` cannot happen from the app's own origin and is treated as a failure.
- **Look:** the app's existing `kos-*` classes and tokens; new classes in `styles/shell.css`; usable at 375 px width with no horizontal scroll of the page.

### 5. Opening the note at a passage

- **The passage address:** `/objects/<fileId>?content=<contentId>&note=<note.contentId>&at=<range.offset>&bytes=<range.bytes>`, with `fileId` = `fileIds[0]`. `paths.ts` builds and reads it. A file page whose parameters are missing or malformed (`content`/`note` not `sha256:` + 64 lowercase hex, `at`/`bytes` not non-negative integers) shows as it does today, with no line about a passage.
- On that page the Note panel is brought into view and, once its note is shown, it does exactly one of these:
  1. **The passage is marked.** When the file's current version is `content`, the shown note's `sha256` is the digest in `note`, and the passage starts inside the part shown: the passage's characters are marked with the CSS Custom Highlight API under the name `kos-passage` (styled by `::highlight(kos-passage)` in `shell.css`), the note text scrolls so that the passage's first line is visible, the note text (`aria-label="Note"`) takes focus, and a `role="status"` line above it says "Passage found by search" and its place (for example "page 3"). Nothing of the note's DOM is rewritten for the mark, so the Contents controls work as before.
  2. **"The file's version here is not the one search found; this is the note of the version here."** when the file's current version, as this browser's Lake has it, is not `content` (the file changed after the search, or the browser's Lake is behind the server's). No mark.
  3. **"This note changed after search indexed it; the passage may have moved."** when the version is `content` but the note's `sha256` differs. No mark.
  4. **"The passage is past the part of the note shown here."** when it starts at or after the cut of `cutNote`. A passage that starts before the cut and ends after it is marked up to the cut. The cut is a boundary: when `cutNote` cuts between the two halves of a surrogate pair, the shown text ends with a lone high surrogate, and a passage that reaches it is marked up to the start of that pair.
  5. **"The passage couldn't be placed in this note."** when `at` or `at + bytes` is past the note's UTF-8 length or inside a character. No mark.
- **From bytes to the shown text.** `at` and `bytes` are UTF-8 bytes of the note's Markdown; the panel's text is a JavaScript string. A pure function (`notePassage.ts`) turns `[at, at + bytes)` into `[start, end)` in UTF-16 units of the Markdown by walking its code points (1 to 4 bytes each, a surrogate pair counted as one code point of 4 bytes), refusing a boundary inside a character, without copying the note.
- **Where the panel draws Contents rows** (`NoteContents`), the rows' drawn text is not their Markdown: a boundary that falls inside such a row moves to that row's start (for the passage's start) or end (for its end); a boundary in literal text or in a cited source line maps to that character exactly.
- **When the passage is applied.** The panel first draws the note as plain text and may then replace it with the Contents view once the Contents are verified (`notePanel.tsx`), which removes the nodes a mark was made on. So the passage is applied once that choice has settled (the Contents resource is ready, whether or not it gives rows), and applied again, the cases 1–5 judged afresh and the status line rewritten, whenever the drawn text or the shown note's `sha256` changes: for example the note moving from `enriching` to `ready` while the page is open, which makes case 3. While the panel waits for the note ("Waiting for the pipeline's answer."), nothing is applied and no status line is shown.
- A new passage address for the same file (the person goes back and opens another passage) moves the mark; leaving the passage address removes the mark and the status line.

### Words for the states

One table for the console and the web window. Each keeps its own copy of these words, whose code comment names the other copy (`SearchCommand.ts` and `apps/web/src/search.ts`) and this table; a unit test in each checks that every code of `Engines` and `SearchState` has an entry, "(nothing)" being an entry that shows no words, so an added code fails the test. The state line joins the shown entries with ` · `, in the table's order; when both `words` and `exact` are `no_terms`, the last row below replaces their two entries.

| From the answer | Words |
|---|---|
| `search.state` `starting` | Search is starting; try again in a few seconds. |
| `down`, reason `disabled` | Search is turned off on this server. |
| `down`, another reason | Search is down (reason). |
| `stopping` | Search is stopping. |
| `words` `used` | words used |
| `words` `no_terms` (alone) | no words to match |
| `exact` `used` | exact terms used |
| `exact` `no_terms` (alone) | (nothing) |
| `vectors` `used` | meaning used |
| `pending` | meaning used, still indexing (`pendingVectors` passages to go) |
| `loading` | meaning search is starting: words only |
| `not_configured` | meaning search isn't set up: words only |
| `timed_out` | meaning search didn't answer in time: words only for this search |
| `unavailable` | meaning search is unavailable just now: words only |
| `failed` | meaning search failed: words only |
| `reranker` `used` | reranker used |
| `not_needed` | (nothing) |
| `loading` / `not_configured` / `timed_out` / `unavailable` / `failed` | no reranking: (starting / not set up / didn't answer in time / unavailable just now / failed) |
| `words` and `exact` both `no_terms` | the question has no words to match: meaning only |
| `index.complete` false | Indexing isn't finished (`pendingNotes` notes, `pendingVectors` passages waiting): results may be incomplete. |

The place of a passage, the same in both: `page 3` / `pages 3–4`; `0:42–1:30` (minutes:seconds, `h:mm:ss` from one hour); `slide 5`; `sheet 2 "Budget"` and `rows 10–40`; `segments 3–5` only when there is no `time`; otherwise nothing, and the passage's `context` stands for its place (the web window shows `context` under the place in small text; the console does not).

### Log

- The search function's events keep their function `McpSearch` and names (SPEC-063, "Log") and gain `channel` (`mcp` or `http`). Each request to the route or call of the tool ends in exactly one of them, or, for a body the route refuses, in `SEARCH_REQUEST_REFUSED` (9, function `SearchRoutes`: `operation_id`, `reason` (`wrong_content_type`, `body_too_large`, `malformed_json`, `invalid_request`), `field` when the schema names one, `bytes`). No event holds the query, a passage, a file name or an error's message; the query is counted (`query_chars`) as today.
- The operation ID of a web search is the response's `X-Operation-Id`; the child's events of that search carry it (`QUERY_ANSWERED`), as for MCP.

## Gaps: what an agent cannot do today

None is built in this slice: the slice adds ways to call the one contract, not new search abilities. The open ones go to the owner as one request.

| Gap | Today | In this slice | Why |
|---|---|---|---|
| Paging past 50 notes | `limit` ≤ 50, no next page, no total count | Out | Needs a cursor and a rule for pages when the reranker reorders the first 20; a contract change for MCP, console and web together |
| A date range | No date filter | Out | First decide which date: the file's modified time, the document's own date from the header, or when it was indexed. Owner's choice |
| A folder | `filters.fileIds` (≤ 200 files) | Out | A folder filter in the server (folder → its files' current versions) is small, but a folder of more than 200 files cannot be expressed today and the child would need the folder in its holders. Next slice candidate |
| Within one note | `filters.contentIds: [id]`, `limit: 1`, `unitsPerNote` ≤ 10 gives up to 10 passages | Out (recipe documented) | More than 10 passages of one note needs paging (above) |
| File names in the answer | `fileIds` only; one `get_object` per note | Out | The console and the web window resolve names themselves; adding `fileNames` is a contract change |
| Which words matched inside a passage | `matched` says which engines, not where | Out | Needs term offsets from the child; the window cannot bold terms |
| The Lake's own objects, names and texts | Search covers the pipeline's notes only | Out | A different index (architecture.md, search module) |
| Opening an earlier version's passage in the web app | `versions: "all"` hits with no file | Out | The Note panel shows a file's current version only; the window asks `current` |
| Excluding (not) filters; sorting by date | None | Out | No request yet |

## Acceptance criteria

The **words-only stand** is a server started from the change with the search child running and no search job (`SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB` unset), a new data directory and a watched folder of invented files: at least one PDF, one DOCX, one Markdown note with Cyrillic text and a passage after at least one emoji or other 4-byte character, and one enriched XLSX or PPTX (so the Contents view draws). The **cloud-jobs stand** is the same with both jobs configured on invented data (the synthetic layer, DEC-065's providers). A third start with `SEARCH_DISABLED=true` is the **disabled stand**. The browser is the installed Chrome driven by Playwright as `docs/development.md`, "Checking a change in the running app", says.

### AC-1 · The contract has one home, with one example that the server and the web app both decode

- **Verified by:** reading `docs/mcp-schema.md`, `docs/architecture.md`, `docs/development.md`, `apps/search/docs/child-interface.md`; `pnpm test` (the server test and the web test that read the example).
- **Passes when:** the example request and answer stand between their markers in `docs/mcp-schema.md`, equal to this specification's; the server test decodes them with `SearchParameters` and `SearchAnswer` and fails when a field is added to either block or a required one removed (shown by the test with a changed copy); the web test decodes the answer with the web reader with unknown fields refused, and a web test shows the runtime reader accepts the answer with one extra field; the section names the console and `POST /notes/search` as users of the same request and answer and lists every gap of "Gaps" with the within-a-note recipe; the three other documents point to it and repeat no field list.

### AC-2 · `POST /notes/search` answers what the MCP tool answers for the same request

- **Verified by:** a server test that builds both `McpRoutes` and the search route over one fake `SearchApi` and one Lake copy, and sends each case to both; on both stands, the same request sent with `curl` to the route and through the console's `--json`.
- **Passes when:** for each case — an answer with filters and two notes; an answer with `relevance` absent on some passages; the module `starting`; `down` `disabled`; a refused unknown file ID; a module failure — the route's JSON equals the tool's `structuredContent` after removing `operationId`, or, for a refusal, the route's `message` equals the tool's message text after removing from both the closing `Operation <id>.` (each naming its own operation ID); and the fake received equal requests (defaults included); for a refused body the tool answers `-32602`, the route `400`, and the fake received nothing from either. On each stand, the route's and the console's `notes` (with `operationId` removed) are equal for three queries on the words-only stand; on the cloud-jobs stand they hold the same notes and units (`rank` and `relevance` may differ between two calls).
- **Trace:** per call exactly one event of function `McpSearch`, with `channel=mcp` for the tool and `channel=http` for the route: `MCP_SEARCH_READ` for the two answers, `MCP_SEARCH_UNAVAILABLE` for `starting` and `down`, `MCP_SEARCH_REFUSED` for the unknown file ID, `MCP_SEARCH_FAILED` for the module failure; for a refused body, `SEARCH_REQUEST_REFUSED` from the route and nothing from the tool.

### AC-3 · The route refuses what it must and nothing more

- **Verified by:** server tests on the route.
- **Passes when:** a body sent as `text/plain` (valid JSON inside) or with no `Content-Type` gets `415` and the module is not asked; a body that is not JSON, one over 1 MiB, one with an unknown field (top level or in `filters`), `limit: 51`, an empty `kinds` list or a query of only spaces each get `400` `{message, operationId}` with `X-Operation-Id`, the field named where the schema names one, the query never in the message, and the module not asked; a `Host` of another name, and an `Origin` of another host, get `403`; the web app's own origin (`http://localhost:5173`, and `ALLOWED_HOST` when set) gets `200`; `/mcp` still refuses the same request with an `Origin`; every answer has `Cache-Control: no-store`.
- **Trace:** `SEARCH_REQUEST_REFUSED` (9) with `reason` and `field` for each refused body, and no `McpSearch` event; nothing for a `403` beyond what `LocalOnly` does today.

### AC-4 · The log alone tells one search's story from the console or the web window, without its text

- **Verified by:** on the cloud-jobs stand, one search from the web window and one from the console; then reading the server's log by the operation ID (from the response's `X-Operation-Id`, read in the browser's network log, and from the console's output).
- **Passes when:** for each, the server's log has, under that ID, exactly one `MCP_SEARCH_READ` with the right `channel`, `notes`, `units`, `vectors`, `reranker`, `complete`, and the child's `QUERY_ANSWERED` with the same `notes` and `units`; the counts equal what the page or the console showed. No line of the server's log for the run holds the query, a passage or a file name (searched for with the query's words, a passage's first 20 characters and the file's name); the HTTP logger's `http.url` shows `/notes/search`, `/mcp` and, for a built app, `/search` without its query. Run as `pnpm --silent run search … --log`, the console's stderr holds no query, passage or name either. With `--log`, the console's stderr has `COMMAND_STARTED`, `SESSION_OPENED` and `SEARCH_ANSWERED` with the same `operation_id`, and stdout has none of them.

### AC-5 · The console prints a readable answer on both stands

- **Verified by:** `pnpm --silent run search "<question>"` from the repository root (and once `node apps/server/src/SearchCommand.ts "<question>"`), against each stand by `--url`, for three questions whose answers are in the invented files, one with `--kind pdf`, one with `--all`.
- **Passes when:** the output follows "Human output": the state line in the table's words (words-only: "meaning search isn't set up: words only" and "no reranking: not set up"; cloud-jobs: "meaning used", "reranker used"), the counts and the operation ID, each note with its file's name as the Lake has it, each passage with `#rank`, place, score, relevance where present, engines and its text; `read_note` with the printed `contentId`, `offset` and `maxBytes` (through the same MCP endpoint) returns a page that starts with the passage's text; `--kind pdf` shows only PDF notes; exit code 0. `--json` prints JSON that the contract's `SearchAnswer` decodes, nothing else on stdout, and makes no `get_object` call: the server's HTTP logger has, for that run, exactly three `POST /mcp` lines (`initialize`, `notifications/initialized`, `tools/call`) and one `DELETE /mcp` with status `204`; a human-output run with N notes shown has 3 + N `POST /mcp` lines and one `DELETE`. Once, as a real run during acceptance, `pnpm run search` (without `--silent`) with a question that makes the console exit 1 confirms what pnpm adds: its command line on stderr, "Command failed with exit code 1." on stdout, exit code 1; the result is written in the evidence, and if pnpm behaves otherwise, "Current state" and `docs/development.md` are corrected to what was seen.
- **Trace:** the server's `MCP_SEARCH_READ` with `channel=mcp` per run, and the HTTP logger's lines above.

### AC-6 · The console says plainly when it cannot search, with its exit code

- **Verified by:** running the console (`pnpm --silent run search`) against: no server (a free port); the disabled stand; a stand right after its start, until `starting` is seen or 10 tries pass, and a console unit test of a `starting` answer (exit 1, the starting words), so the case is proven even when the live try misses it; a server reached under a `Host` it refuses (by `--url` naming the machine by another name, when one exists; otherwise a server test of the console's handling of `403`); `--file` with an unknown file ID; `--limit 0`; no query; `--limit x`.
- **Passes when:** exit codes and words follow the table of "Exit codes and failures": 4 with "not running"; 1 with "Search is turned off on this server." and, with `--json`, the answer's JSON; 1 with the starting words (or the case reported as not caught); 4 with "refused this address"; 3 with the tool's message naming `filters.fileIds[0]` and the operation; 3 for `--limit 0` (the tool's `-32602`); 2 with the usage line for the last two, with no request sent: the server's HTTP logger has no `/mcp` line for those runs.

### AC-7 · The web window finds, groups and shows passages, and keeps the query in the address

- **Verified by:** on both stands, in Chrome: open the app, press **Search** in the sidebar, type a question, press Enter; read the page's accessibility tree and take a screenshot; reload; open a file's page from a result and press Back; Tab through the results; at 375 px width.
- **Passes when:** the address is `/search?q=<question>`; one group per note in the answer's order, headed by the file's name; under each, its passages in `rank` order with `#rank`, place, score (two decimals), relevance where present and engines, and the passage text; the groups and passages equal what `POST /notes/search` answered for the same question (read in the network log); reload shows the same question and asks again (one new request); Back shows the results with no new request; every passage is reached by Tab and opened by Enter; at 375 px nothing scrolls sideways; no `pageerror` or console error.

### AC-8 · The window says in words what search could and could not do

- **Verified by:** in Chrome on the words-only stand, the cloud-jobs stand, the disabled stand, and the words-only stand right after its start (while `index.complete` is false, or with a folder of many invented files still being indexed); web unit tests of the words.
- **Passes when:** the state line reads, in the table's words: words-only "meaning search isn't set up: words only" and "no reranking: not set up"; cloud-jobs "meaning used · reranker used"; disabled "Search is turned off on this server." with no results and no error; incomplete "Indexing isn't finished (… waiting): results may be incomplete."; a question with no results "Nothing found for “q”."; the unit test fails when a code of `Engines` or `SearchState` has no words.

### AC-9 · A click opens the note at the passage, marked and in view

- **Verified by:** in Chrome on both stands, from the results: a passage of the PDF, one of the Markdown note that lies after the 4-byte character, and one of the enriched XLSX or PPTX; then `CSS.highlights.get("kos-passage")` read in the page; the passage's bytes read independently with `read_note` (offset, maxBytes) over MCP. Web unit tests of `notePassage.ts`: ASCII, Cyrillic (2 bytes), 3-byte, 4-byte characters (a surrogate pair), a boundary inside a character, a range past the end, a range across the cut, a range inside a Contents row.
- **Passes when:** the address is the passage address; the Note panel is in view; the status line says "Passage found by search" and the place; the highlight holds one range whose text equals the passage's Markdown (decoded from the bytes `read_note` gave) for the PDF and Markdown passages, and, for the Contents view, covers the passage with any boundary inside a Contents row moved to that row's edge; the range's first line lies inside the visible part of the note text and of the window; the note text has focus; the Contents controls of the XLSX or PPTX still focus their rows after the mark; opening another passage of the same file moves the mark; the unit tests pass.

### AC-10 · When the passage cannot be shown as found, the panel says why and marks nothing

- **Verified by:** on the words-only stand in Chrome: search, then replace the found file's bytes in the watched folder with an invented new version, wait until its new note is shown, then open the old passage address; edit the passage address by hand to an `at` past the note's end, to a `note` of another digest, and to a malformed `content`; web unit tests for the cut and the changed-note cases.
- **Passes when:** the newer-version case shows "The file's version here is not the one search found; this is the note of the version here."; the past-the-end case "The passage couldn't be placed in this note."; the other-digest case "This note changed after search indexed it; the passage may have moved."; the malformed address shows the file page with no line about a passage; in every case `CSS.highlights.get("kos-passage")` is empty or absent; the unit tests cover the cut ("The passage is past the part of the note shown here.", and a passage across the cut marked up to it).

### AC-11 · The window's failures are answers in words

- **Verified by:** in Chrome: a question of 1,001 characters; the server stopped while the page is open, then a search; e2e on the disabled stand.
- **Passes when:** the long question is not sent ("A question is at most 1,000 characters.", no request in the network log); the stopped server gives "The server didn't answer." and a "Try again" button that searches once the server is back; a `400` shows the server's message (e2e, a request made malformed by `page.route`); the e2e on the disabled stand shows "Search is turned off on this server.", keeps `q` in the address through a reload, and has no `pageerror`.

### AC-12 · Nothing else changes

- **Verified by:** `git diff --stat main` against "Scope of change"; the existing server tests of `McpSearch.test.ts`, `Search.test.ts`, `ProcessingRoutes.test.ts`, `Mcp.test.ts` and the web e2e; `tools/list` on `/mcp`.
- **Passes when:** no file outside "May change" is touched; the tool's input schema, description, answer, messages and `instructions` are unchanged (the `tools/list` entry for `search` equals the one at `2721fb9`); the existing tests pass with no change except the added `channel` field where a test reads `McpSearch` events; a file page opened without passage parameters behaves as today (the e2e of the Note panel passes unchanged); no lock file changes.

### AC-13 · The repository's checks pass

- **Verified by:** `pnpm install --frozen-lockfile`, `pnpm check`, `pnpm test:ci`, `pnpm build` from the root; `python3 methodology/gm.py check .` in `apps/mdfy-pipeline`.
- **Passes when:** all four exit 0 with no Effect language-service error or warning; the new server tests (route, equality, example, console's argument parsing and rendering) and the new web tests (`search.test.ts`, `notePassage.test.ts`) run in them; the e2e `search.spec.ts` runs in `pnpm test`; `gm.py check` reports no error.

### AC-14 · Repeated console runs leave no MCP session behind

- **Verified by:** a server test over `McpRoutes`: `initialize`, then `DELETE /mcp` with the session ID, then `tools/call` with that ID; a console test against an in-process server whose `search` call is refused, times out, or is interrupted after `initialize`; on the words-only stand, 20 runs of `pnpm --silent run search` (10 answered, 5 with `--json`, 5 refused with an unknown `--file`), then the HTTP logger's lines.
- **Passes when:** the `DELETE` answers `204` and the later call with the same session ID answers `404`; the console sends `DELETE` in every path after `initialize` (answer, refusal, timeout, interrupt) and its exit code and output do not depend on the `DELETE`'s answer; on the stand, the log has exactly 20 `DELETE /mcp` lines with status `204`, one per run, and a `POST /mcp` reusing a session ID ended this way gets `404`: the Verifier opens that session by hand with `curl` (`initialize`, reading `Mcp-Session-Id` from its answer headers), ends it with `DELETE`, and sends the call. Sessions held only in memory have no counter to read, so "no session left" is shown by every session opened being ended (`initialize` count = `204 DELETE` count) and by an ended ID being refused.
- **Trace:** the HTTP logger's `POST /mcp` and `DELETE /mcp` lines; the `McpSearch` events per run as in AC-5.

### AC-15 · A browser test in CI guards the passage address and the mark, with faked server answers

- **Verified by:** `apps/web/e2e/search.spec.ts`, in `pnpm test`, on the e2e server as it is (search disabled, pipeline off), with Playwright's `page.route` answering in the browser for three paths, so no production code of the server changes: it uploads an invented Markdown file as `upload.spec.ts` does and computes its content ID (`sha256:` of its bytes); `POST /notes/search` answers a contract answer pointing to that file, content and a fixed note (its `note.contentId` the SHA-256 of the note's UTF-8 bytes, the passage after a 4-byte character); `POST /processing` answers that version `ready` with that note's digest, in the shape `processingWords.ts` reads; `GET /notes/<content ID>` answers the note.
- **Passes when:** the results page shows the file's name and the passage; a click opens the passage address; `CSS.highlights.get("kos-passage")` holds one range whose text is the passage; the status line says "Passage found by search"; a second answer of `GET /notes/<content ID>` with another note (after a reload) gives case 3's words and no mark. Its limit, stated in the test's comment: the Contents view (rows drawn differently, boundaries moved to a row's edge) needs a verified enriched note and stays covered by `notePassage.test.ts` and the live check of AC-9; the real route and module are covered by the server tests and the stands, not by this test.

## Scope of change

**May change:**

- Server: `apps/server/src/Mcp.ts` (the one option `allowSessionTermination: true` of `McpServer.layerHttp`, and its comment); `apps/server/src/McpSearch.ts` (the search function exported, the schemas exported, `channel` on its events); new `SearchRoutes.ts` and `SearchRoutes.test.ts` (the route, its refusals, the equality with MCP, the example read from the doc); new `SearchCommand.ts` and `SearchCommand.test.ts` (the console; its pure parts — argument parsing, rendering, exit codes, the words — tested without a server, and its session handling against an in-process server); `main.ts` (merge the route; the comment listing the proxied paths); `McpSearch.test.ts` (the `channel` field only).
- Web: `App.tsx` (route `/search`), `paths.ts` (search and passage addresses), `Layout.tsx` (sidebar item, breadcrumb), new `searchPage.tsx`, new `search.ts` and `search.test.ts` (request, trimming, reader of the answer, words, place), new `notePassage.ts` and `notePassage.test.ts`, `objectPage.tsx` (read the passage parameters, hand them to the panel), `notePanel.tsx` (bring the panel into view, apply the passage, the status line), `noteContentsView.tsx` (expose where its rows lie so a boundary can move to a row's edge; no change to how it draws), `styles/shell.css` (search page classes, `::highlight(kos-passage)`), `vite.config.ts` (comment only: `/notes` now carries the search too), new `e2e/search.spec.ts`.
- Root `package.json`: the script `search` only.
- Documents: `docs/mcp-schema.md` ("Searching the notes": example, users, gaps), `docs/architecture.md`, `docs/development.md` ("Search by hand"), `apps/search/docs/child-interface.md` (one pointer). The module's records: `apps/mdfy-pipeline/docs/STATE.md` (the task's line in "In progress", later in "What works"), the task, its scenario and this specification's dated lines.

**Must not change:** `apps/mdfy-pipeline/src` and its environment; `apps/search` code and its `uv.lock`; `pnpm-lock.yaml` and every other lock; `Search.ts` (the module's client and follower); the MCP tool's contract; `LocalOnly.ts`; `Mcp.ts` beyond that one option; `e2e/childEnv.ts` (tests keep `SEARCH_DISABLED=true`).

**Must keep working:** `processing`, `read_note` and `search` over MCP; `POST /processing` and `GET /notes/<content ID>`; the Note panel and its Contents controls; the Processing column.

## Open questions

- [non-blocking] A global key to open search (for example `/` or Ctrl/Cmd+K) is not in this slice: the web app's command bus may already claim keys, and the app's author decides. It goes into the notice to him.
- [non-blocking] Filters in the web window (kind, document type, versions) are not in this slice; the console has them all.
- [non-blocking] The CSS Custom Highlight API is in Chrome and Safari 17.2+ and in Firefox 140+. In a browser without it the panel still scrolls to the passage and says so in its status line, with no mark.
- [non-blocking] The gaps marked out go to the owner as one request (product session): paging, date range and which date, folder filter, file names in the answer.

Read on 2026-12-01 by one Verifier (2 blocking, 12 non-blocking findings). Corrected the same day by the Architect: the console is `pnpm --silent run search` or `node apps/server/src/SearchCommand.ts`, never `pnpm search` (pnpm's registry search), with pnpm's echo and failure line described and confirmed by one real run in AC-5; AC-5 and AC-6 count the HTTP logger's `/mcp` lines instead of events that do not exist; `Mcp.ts` gains `allowSessionTermination`, the console ends its session, and AC-14 shows no session is left (the open question closed); the route requires `Content-Type: application/json` (`415`), with the caller it keeps out; AC-2 names one event per case and strips `Operation <id>.` from messages; AC-4 reworded for `http.url` and the console's stderr; the words table gains `words` and `exact`; the mark is applied after the Contents view settles and again when the drawn note changes; case 2's words are neutral; the cut is a boundary for surrogate pairs; the web reader is strict in its test and lenient at run time; the page trims with the server's set; a `starting` unit test backs AC-6; AC-15 adds a CI browser test with answers faked by `page.route`. Rejected: none.
- Corrected 2026-12-01 by the Orchestrator after the second reading's two wording notes: `--json` makes no other tool call (the session's `initialize` and `DELETE` still go), and AC-14's reuse check opens and ends its own session by hand, so the session ID it reuses is one it read.
- Corrected 2026-12-01 by the Orchestrator after the two reviews of the build, which judged these deviations right: the console's `read_note` line prints the full content ID, since a shortened one cannot be passed to `read_note` (the shortened form stays only as the fallback name of a note whose file name cannot be read); the console takes `--` to end its options and exits 130 when interrupted; a JSON-RPC error that is not the tool's refusal (such as an ended session) exits 4; the web page's status line names the passage's place only when this tab's answers hold it (the address carries no place); a single row or segment reads `row 10` or `segment 3`, and a sheet with rows reads `sheet 2 "Budget", rows 10–40`; the page keeps answers only for Back and Forward to the same address, never a not-ready answer or a failure, and asking again sends a request.
- Corrected 2026-12-01 by the Orchestrator after the live check: pnpm's failure line carries the prefix `[ELIFECYCLE]` as observed, and "May change" names the module's records (`docs/STATE.md`, the task, its scenario), which the methodology requires the slice to update; nothing that runs changed.

---
id: DEC-066
title: Search has one request and one answer, written once in docs/mcp-schema.md; the console asks through MCP and the web app through a thin route, POST /notes/search, over the same function
status: accepted
date: 2026-12-01
decided_by: architect
---

## Context

The owner wants to try search by hand, "at least from the console, but best right in the UI" (translation), chose both in one task ([T-084](../../tasks/done/T-084-a-person-searches-the-notes-from-the-console-and-the-web-app.md)) and added "think through the contracts too" (translation). The product session turned that into one contract for the MCP tool `search` ([SPEC-063](../specs/SPEC-063-agents-search-notes-by-words-and-meaning-over-mcp.md)), the console and the web window, written down once with an example.

What constrains the choice, checked in the code at `2721fb9`:

- The tool's input and answer are Effect schemas in `apps/server/src/McpSearch.ts` (`SearchParameters`, `SearchAnswer`); the handler's work (file IDs checked against the Lake, the module asked, the answer shaped and logged) is a closure inside the toolkit layer, reachable only through MCP.
- `/mcp` refuses every request that carries an `Origin` header (`allowedOrigins: []` in `Mcp.ts`), so no web page, the app's own included, can call a tool. That guard covers the write tools too.
- The web app's dev server passes server paths on by prefix (`apps/web/vite.config.ts`): a server path that is a prefix of a page path would send the page's own reload to the server.
- `docs/mcp-schema.md`, "Searching the notes", is the living description agents read; a specification is a record and is not rewritten.
- The web app already decodes the server's answers with its own reader schemas (`processingWords.ts` beside `McpPipeline.ts`); it does not import server code.

## Options

Criteria: one shape that cannot drift silently; no widening of who can call MCP; no new dependency; the console a real proof of what an agent sees; little for the web app's author to carry.

**Where the contract lives.**
1. In SPEC-066. Rejected: a specification is a record; the next change to search would leave it stale or need a new one, and agents do not read specifications.
2. A new `docs/search-contract.md`. Rejected: agents would read two documents for one tool, and `mcp-schema.md` would have to repeat or point.
3. **`docs/mcp-schema.md`, "Searching the notes"**, which already holds the fields, gains one example request and answer between markers; the server's test decodes that example with the tool's own schemas and the web app's test with its reader, so the document, the server and the web app fail together when one moves. Chosen.

**How the console asks.**
1. Through a new HTTP route. Simple (one request), but it proves the route, not what an agent gets.
2. **Through MCP**, as an agent does (`initialize`, then `tools/call search`, plain `fetch`, no `Origin`). Chosen: the console's answer is the agent's answer by construction, the owner's "the same way the MCP tool does" holds literally, and it needs no route. Cost: about 40 lines of handshake and an MCP session per run, which the console ends with `DELETE /mcp`; that needs one option in `Mcp.ts`, `allowSessionTermination: true`, without which Effect keeps every session until the server stops and answers `DELETE` with `405`. The script is reached as `pnpm --silent run search` (or `node apps/server/src/SearchCommand.ts`): pnpm 11 has its own `search` command, a registry search, which wins over a script of that name.

**How the web app asks.**
1. Let `/mcp` accept the app's own origin. Rejected: it opens every write tool to a page, which the current guard exists to prevent.
2. **A thin route over the same function**: the handler's work is moved out of the toolkit closure into one exported function that both the tool and the route call; the route decodes its body with the tool's own parameter schema and answers the tool's own answer schema. Chosen. A test asserts the two answers are equal for the same request.

**The route's path.** `POST /search` would need a proxy entry `/search`, which would also catch the page `/search?q=…` in development. **`POST /notes/search`** sits under the `/notes` prefix the proxy already passes on, cannot be mistaken for `GET /notes/<content ID>` (a content ID always starts with `sha256:`), and reads as "search the notes". Chosen.

## Decision

One contract, the MCP tool `search`'s, described once in `docs/mcp-schema.md` with one example; the console is an MCP client; the web app calls `POST /notes/search`, a route over the same function as the tool, guarded by `LocalOnly` like every other route and accepting only `Content-Type: application/json`. `/mcp` gains `allowSessionTermination: true`, so any MCP client can end its own session. The function's log events keep their names and function (`McpSearch`, `MCP_SEARCH_*`, as SPEC-063 lists them) and gain a field `channel` (`mcp` or `http`).

## Consequences

<!-- Amended 2026-12-01 after the first reading of SPEC-066, before any build: the pnpm command, session termination and the content type. -->

- A change to search's request or answer is made in `McpSearch.ts` and in the example of `docs/mcp-schema.md` together, or the tests fail; the console and the web app then follow.
- The web app reaches search without any change to who may call MCP.
- The console opens one MCP session per run and ends it; with session termination allowed, agents that send `DELETE /mcp` at their end no longer leave a session in memory either. Whoever holds a session ID can end that session; `LocalOnly` bounds who can reach `/mcp` at all.
- `pnpm search` is pnpm's registry search and must never be documented as our command: it would send the question to the registry.
- An event named `MCP_SEARCH_READ` may now describe an HTTP call; `channel` says which. Renaming would break SPEC-063's recorded trace and was not worth it.

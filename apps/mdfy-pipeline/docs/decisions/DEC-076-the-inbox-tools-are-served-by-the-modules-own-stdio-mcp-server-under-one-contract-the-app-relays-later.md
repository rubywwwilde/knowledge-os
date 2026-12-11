---
id: DEC-076
title: The inbox's MCP tools are served now by the graph module's own MCP server over standard input and output, under one contract that the app's MCP relays once the graph child exists
status: accepted
date: 2026-12-03
decided_by: architect
---

## Context

Product decision `DEC-339` asks for the inbox of proposed types and its actions "as commands and MCP tools first"
([SPEC-074](../specs/SPEC-074-new-types-through-the-owners-inbox-and-extraction-in-stages.md)). The graph module is a
command-line program today: it reaches the app's `/mcp` only as a client, has no server of its own, and SPEC-069's
graph child (`serve`, started by the server) is week 51 and not built. The app's `/mcp` has no tool that reaches the
module.

## Options

Criteria: agents can use the tools as soon as the inbox is built; no step waits for the app's author; the module keeps
the standard library only; one piece of logic behind the command and the tool; one place where agents find the tools in
the end; nothing opens a network listener the trust of the project does not cover.

- **Tools on the app's `/mcp` now.** The server would run the command for each call, or the child would have to exist.
  It changes the app (its author's surface, `pnpm check`, the repository's browser check) for a function the module
  owns, and it waits for slice 6 or adds a second way to run the module. Lost: it waits and spreads the logic.
- **The module's own MCP server over standard input and output now** (`kos-graph mcp --data DIR`), the tools calling the
  same functions as the commands, with the contract (names, input and output schemas) defined once in the module; the
  app relays the same tools to the child in week 51. No listener, no app change, standard library JSON-RPC. Costs: an
  agent registers one more local server for now, and the store's lock is shared with long commands.
- **Commands only until week 51.** Cheapest, but `DEC-339` asks for MCP tools first, and the Objects tab of week 51
  needs a tested contract to build on.

## Decision

The module's own MCP server over standard input and output, now. It serves `inbox_list`, `inbox_show`,
`inbox_accept`, `inbox_merge`, `inbox_defer`, `inbox_reject`, `inbox_reopen`, `inbox_add`, `types_preview` and
`registry_show`, each the same function as its command, each call one command run with its own log. It never opens the
Lake, calls no model and opens no network connection. `types apply` and `process`, which write the Lake and call the
model, stay commands; in week 51 they become jobs of the graph child, and the app's `/mcp` relays the inbox's tools to
the child under the same names and schemas, so an agent's calls do not change. A notice goes to the app's author then.

## Consequences

- The tool contract (the input and output schemas written in SPEC-074, "The MCP server of the module") is part of the
  module's interface: a change of a tool's name or schema is a change of SPEC-074 and, from week 51, of the app's relay.
- An agent that uses the inbox now starts `kos-graph mcp` as a local server with the instance's store folder.
- A decision made while a long `process` or `types apply` holds the store waits (`in_use`) until it ends.
- Two ways reach the inbox until week 51 (the module's server and the commands); after the relay, the app's `/mcp`
  is the one place for agents, and the module's server stays for checking and for instances without the app.

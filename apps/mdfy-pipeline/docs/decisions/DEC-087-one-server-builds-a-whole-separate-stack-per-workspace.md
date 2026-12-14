---
id: DEC-087
title: One server builds a whole, separate stack per workspace, with its own children started at server start
status: accepted
date: 2026-12-14
decided_by: architect
---

## Context

The owner's roadmap item "workspaces are kept fully apart" (on the product's roadmap, above this module): one person keeps several workspaces, each
with its own folders, uploads, notes, Lake, graph, inbox, search index, models file and spending, with nothing visible from
another, on one server. Today every service of `apps/server` is one Effect layer built once per process from `DATA_DIR`
([SPEC-102](../specs/SPEC-102-workspaces-are-kept-apart-on-one-server.md), "What the code is today"). It is also the first
step towards a shared server for another system's users, where each user's data is kept apart physically and the computing
is shared.

## Options

Judged by: whether a missed line of code can show one workspace's data in another, how much of the pipeline, search and
graph modules must change, and what one more workspace costs.

- **A. One process, today's whole stack built once per workspace**, each in its own root memo map and with its own
  `DATA_DIR`, behind a dispatcher by address. Every module runs unchanged against its own directory; the wall is the
  construction, tested once. Costs two Python children (pipeline, search) and a Lake copy per workspace.
- **B. One process per workspace behind a proxy.** The strongest wall, but it doubles the install, its ports and its
  supervision, and departs from "one server, shared computing".
- **C. Shared services that take a workspace argument.** Least memory, but every module (search and graph included, owned by
  other lines) changes, and one forgotten argument leaks a workspace's notes.

A shared pool of pipeline and search children was set aside for this version for the same reason as C: neither child takes a
workspace per request today.

## Decision

A. Each workspace's children start with the server (and at a workspace's creation), not on first request, because the folder
watch and the start reconciliation must run with no page open. Effect's forked memo maps reuse what the parent built
(`Layer.ts` `CurrentMemoMap.forkOrCreate`), so each workspace's stack is built in a root memo map of its own, never through
`HttpRouter.serve`, `toHttpEffect` or `LayerMap`; a test builds two stacks and fails if they share a service.

## Consequences

- Memory and processes grow with the number of workspaces (two children each); a limit of 20 workspaces besides the default
  holds this in v1. Starting idle workspaces lazily and a shared pool are the later step for the shared server.
- The process-wide environment is split: runtime paths are shared, spending and Harness settings are each workspace's own,
  other `MEMORY_OS_*` variables reach the default workspace only (SPEC-102, the scoping table).
- Every log line and diagnostics message carries the workspace it belongs to.

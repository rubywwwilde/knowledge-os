---
id: DEC-088
title: A workspace lives at /w/<id>/, the default keeps today's addresses and data directory, and each has its own store ID
status: accepted
date: 2026-12-14
decided_by: architect
---

## Context

With several workspaces on one server ([DEC-087](DEC-087-one-server-builds-a-whole-separate-stack-per-workspace.md)), a
request, a page, an agent's MCP connection and the browser's copy of the Lake must each belong to exactly one workspace, and
an existing install must keep working unchanged: its data directory, its addresses, the agents configured with its `/mcp`,
and the copy of the Lake each browser already keeps.

## Options

Judged by: whether an existing install and browser copy keep working with nothing moved, whether a tab or an agent can be
bound to one workspace with no state outside the address, and whether the browser keeps two workspaces apart.

- **Address.** A path prefix `/w/<id>/` (chosen); a sub-domain per workspace (needs names and certificates the install does
  not have); a header or cookie (an MCP client cannot be told to send it, and a tab's workspace would hang on state).
- **The existing install.** Adopted in place as the workspace `default`: its data directory is the root data directory and the
  unprefixed paths are its own (chosen); or moved into `workspaces/default/` (a move of many gigabytes, and every agent's
  `/mcp` and every browser copy would break).
- **The browser's copy.** A store ID per workspace (chosen); or one store ID with LiveStore's `storage.directory` per
  workspace, which separates the OPFS files only, while the shared worker, its locks and broadcast channels stay named by the
  store ID and would be shared between two tabs of different workspaces.

## Decision

Every workspace is served at `/w/<id>/` with today's paths after the prefix, its MCP at `/w/<id>/mcp`. The existing data
directory is the workspace `default`, at the unprefixed paths, with nothing moved; other workspaces live in
`<root>/workspaces/<id>/`, listed in `<root>/workspaces.json`. The default keeps the store ID `firstSpaceId`, so each
browser's copy stays as it is; another workspace's store ID is `workspace-<id>` (`workspaceStoreId`; LiveStore accepts `[a-zA-Z0-9_-]`), and its leader worker
syncs at `/w/<id>/sync`. An ID is compared raw, never decoded; an unknown one answers 404 after the local-only check.

## Consequences

- A tab, a link and an agent's configuration each name one workspace by address alone; switching is a page load.
- `BLOB_DIR` and `GRAPH_DATA_DIR` now apply to the default workspace only; another workspace always keeps its blobs and graph
  in its own directory, and a server whose default stores point inside `<root>/workspaces/` refuses to start.
- A backup of the default's data directory also holds the other workspaces, since they live inside it; a separate root for
  them is left for the shared-server step.
- The web app calls the server only through one function that adds the workspace's prefix.

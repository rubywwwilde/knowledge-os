---
id: T-115
title: Workspaces are kept apart on one server, and today's install is the default workspace
status: done
roadmap: R-08
spec: SPEC-102
created: 2026-12-14
updated: 2026-12-14
---

## Goal

One server holds several workspaces, each with its own folders, uploads, notes, Lake, graph, inbox, search index, models file
and spending, served at `/w/<id>/` with its own MCP address and chosen in the web app's switcher; nothing of one is visible from
another. Today's install keeps working unchanged as the default workspace
([SPEC-102](../../docs/specs/SPEC-102-workspaces-are-kept-apart-on-one-server.md),
[DEC-087](../../docs/decisions/DEC-087-one-server-builds-a-whole-separate-stack-per-workspace.md),
[DEC-088](../../docs/decisions/DEC-088-a-workspace-lives-at-w-id-and-the-default-keeps-todays-addresses.md)).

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
- [x] AC-15

## Evidence

All on invented data: the default holds a greenhouse log, workspace `a` the files of the persona Dauren Alzhanov, `b` those
of a second invented persona (a coffee roastery), `c` is empty. No model was called and nothing was paid. The stand's
screenshots, logs, MCP answers and the Verifier's reports are kept beside the stand, outside this repository.

### Live check (2026-12-14, an independent Verifier on Opus, Chrome through Playwright, one stand on one port)

- **Phase 1, the old server (`edc0298`) on the invented data directory:** the default's baseline. Over `/mcp`: 5 objects, 2
  texts, 1 file, 15 types, "Зозуля" finds 1 note. The browser's storage holds one Lake directory, named by the first space's
  store ID; the sync socket is `/sync`.
- **Phase 2, this branch on the same directory:**
  - AC-1 PASS: the same counts, the same note ID and processing state, the same top-level names of the data directory with
    no `workspaces.json` before a creation, the same 8 `STEP_ENVIRONMENT` lines now with `workspace=default`, and a file added
    to the watched folder after the swap was recorded.
  - AC-2 PASS: the page reached ready in 229 ms with no "receiving" state; an object went from MCP to the page within 0.07 s
    and from the page to MCP in 0.44 s.
  - AC-3 PASS: `a` made from the switcher's "New workspace…", `b` by `POST /workspaces` (201, 0.125 s); both directories mode
    700 with their own `sync.sqlite`, `lake/`, `mdfy-pipeline/`, `search/`.
  - AC-4 PASS (live subset): 404 for `/w/nope/mcp`, `/w/%61/mcp`, `/w/../mcp`, `/w/Default/`, `/w/a%2Fb/`; 403 for a foreign
    Origin or Host before the lookup; 400 for every bad name and ID the AC lists; 409 `id_taken`; the registry's digest and
    the `workspaces/` listing unchanged.
  - AC-5 PASS: an object made over each MCP is found only in its own workspace (6 cross reads: not found); with three tabs
    open at once each shows only its own object and files (2/4/3); the browser holds three Lake directories; each tab syncs
    on its own `/w/<id>/sync`; no-such-workspace pages make no Lake directory.
  - AC-6 PASS: `a`'s content asked at `b` and the default gives 404, processing there gives no note, `b`'s Library and MCP
    list only `b`'s 3 files; 9 folder additions into the data directory or another workspace answer 400.
  - AC-7 PASS: hits as default/a/b, the same over the route, MCP and each search page: "Qadam" 0/2/0, "Альжанов" 0/3/0,
    "Иргачеффе" 0/0/3, "Касымов" 0/0/2, "Зозуля" 1/0/0.
  - AC-8 PASS (live parts): an inbox entry seeded in `a` is shown in `a` by the route, the MCP tools, the Inbox page and
    the badge, and in neither `b` nor the default; `b`'s inbox children run on `b`'s graph directory.
  - AC-9 PASS: three pipeline and three search children, each under its own workspace's directory; killing `a`'s worker
    logged `CHILD_EXIT` and `CHILD_RESTART_SCHEDULED` with `workspace=a` only, while `b` and the default answered `ready`
    on all 117 polls.
  - AC-10 PASS (live part): the children of `a` and `b` get no profile, cap or language name, and get the shared Docling and
    pandoc names; the default keeps all six; `b`'s new notes are described `skipped / model_not_configured`.
  - AC-14 PASS: the sidebar names the workspace, the menu lists all with the current one marked and each MCP address, every
    switch (click, Enter, arrows, middle click) loads the right address, a reload keeps it, 8 pages look the same under
    `/w/a/` as at `/`, and 274 requests from `/w/a/` include none to an unprefixed workspace route.
  - Memory per workspace (pipeline and search, launcher and worker): 161.9, 163.0 and 162.4 MB; the server 236.9 MB.
  - Defects found: D1 a false `WORKSPACE_REFUSED` on every creation; D2 the page's agent hint and `llms.txt` named the
    default's `/mcp` from a workspace's page; D3 a new workspace's first search child restarted with `publisher_changed`;
    D4 the spec listed the creation trace in the wrong order.
- **Phase 3, after the fixes and a restart:**
  - AC-3 and AC-9 PASS: with no request made, all three workspaces' children were running, `WORKSPACE_STARTED` for each in
    107 to 123 ms; each kept its objects (9/8/6), files (2/4/3), notes in search (2/3/3) and inbox; the pages reached
    ready without a new pull.
  - D1 fixed: creating `c` logged only `WORKSPACE_STARTED` and `WORKSPACE_CREATED`; one refusal logs one line.
  - D3 fixed: `c`'s search child started once, after `PREPARE_WAITED_FOR_PIPELINE pipeline=ready elapsed_ms=705`; since the
    restart no `publisher_changed`, `TERMINATE` or `CHILD_EXIT` line.
  - D2 fixed: the hidden hint names `…/mcp`, `…/w/a/mcp`, `…/w/b/mcp` on those pages; `llms.txt` states the rule.
  - AC-12 PASS: all 421 lines after the restart are JSON with `workspace` (a 146, b 127, default 80, c 64); the 4 `-` lines
    are the server's own answers to addresses of no workspace and to a refused creation.
  - D5 found: on a no-such-workspace page the static hint read `/w//mcp`, its `<id>` parsed as a tag; fixed by escaping.
- **Phase 4 (a reviewer and checker on Sonnet):** the escaped hint reads the literal `/w/<id>/mcp` on `/w/nope/` and
  `/w/Default/`, and `…/mcp`, `…/w/a/mcp`, `…/w/b/mcp` on `/`, `/w/a/`, `/w/b/library`; no page error. Pass.

- **Phase 5, after the rebase onto `main` (the graph and search lines merged), a Verifier on Opus:** the short path of
  phase 3 passed again on a restart with four workspaces (objects 9/8/6/0, files 2/4/3/0, the persona words only in their own
  workspace, the Lake tabs ready without a new pull, 1009 log lines all with their workspace, no `publisher_changed`). The
  answer from the notes and the graph was checked with the free stand stub of SPEC-105 as the model, `a` and `b` each holding
  invented graph facts of their own: every answer in `a` (route, MCP, the search page) sent the model only `a`'s facts, and
  every answer in `b` only `b`'s, also for a question naming the other workspace's people; each workspace's search child had
  its own `KOS_GRAPH_DATA_DIR` and `KOS_MODELS_CONFIG`.

### A leak the graph line's change exposed

The search child takes its graph store from `GRAPH_DATA_DIR` in its environment (SPEC-105). Another workspace's children
inherited the server's environment, so with the default's graph store set elsewhere, `b`'s search would have read the
default's graph. Each workspace's children now get its own `DATA_DIR`, `BLOB_DIR` and `GRAPH_DATA_DIR`
(`Workspaces.ts`, `workspaceOf`); `WorkspacesWiring.test.ts` fails without the fix.

### Tests

- AC-4's limit and rollback, AC-5's foreign-store pull, AC-8's graph run `--mcp` address, AC-11 and AC-13 are proven by
  route and unit tests (`Workspaces.test.ts`, `WorkspacesWiring.test.ts`, `WorkspaceEnvironment.test.ts`,
  `GraphRun.test.ts`, `SyncServer` tests): AC-11 builds two workspaces in two root memo maps and compares their services;
  AC-13 starts on bad JSON, a duplicate ID, an unknown setting, a profile without a cap, a missing directory and a blob or
  graph directory inside `workspaces/`, and each stops before it listens with nothing changed. AC-10's settings case (a
  profile and cap in an entry) is a unit test, not live.
- The full suites, once before the hand-over (2026-12-14, `--maxWorkers=2`, one after another): `pnpm check` clean; server
  46 files, 920 tests; web 24 files, 311 tests; lake 14 files, 141 tests; all pass.

### Reviews

- Round 1: a reviewer on Opus (13 findings, 1 blocking: requests ran in the server's scope, so their finalizers ran only at
  shutdown) and one on Sonnet (14 findings, 1 blocking: the switcher's links were taken by the router). All fixed.
- Round 2: both pass. A light review on Opus of the malformed-address fix (a `/w…` address with no valid ID opened the
  default): pass.
- After the live check, a light review on Sonnet of the D1, D2 and D3 fixes: pass, with one should-fix (the hint's `<id>`,
  the same as D5), fixed.

### A fix of an earlier defect

D3 is a start race that predates this change: search prepared its index before the pipeline published its ID, read none,
and was restarted once the ID appeared. Earlier single-workspace stands show the same restart in their logs right after a
start. `Search.ts` now waits for a starting pipeline, up to 120 s, before it prepares, and writes
`PREPARE_WAITED_FOR_PIPELINE`.

### Not done here

- A worker sent SIGTERM exits 134, not 0 or 143 (seen before this change).
- A `.md` uploaded through the app is recorded as `application/octet-stream`; the watched copy is `text/markdown` (not
  checked against the old build).
- The 404 page for a missing workspace reads `index.html` on each request.
- The wiring test covers the pipeline and search children's environment, not the graph and inbox children's.

## Work log

- 2026-12-14 · Orchestrator: SPEC-102 drafted by the Architect (Opus), read by a Verifier (Opus): ready after fixes, 5
  blocking and 17 non-blocking findings, all answered in the spec. DEC-087 and DEC-088 recorded. Baseline at `edc0298`:
  `pnpm check` clean; tests server 889, web 299, lake 139, all passing.
- 2026-12-14 · Orchestrator: built by an Implementer on Opus (server) and one on Sonnet (web), docs by a writer on Sonnet.
  Two review rounds (Opus and Sonnet), light reviews of each later fix (Opus, Sonnet, Sonnet). Live check by a Verifier on
  Opus in four phases; D1 to D5 fixed, D3 being an earlier start race of search. Full suites pass. All criteria accepted;
  committed on the branch `workspaces`, which waits to be merged into `main` after the graph and search lines.
  Deviations: `Search.ts` gained a wait for a starting pipeline, beyond the spec's scope for that file, to fix the earlier
  start race the live check found (D3); the spec's AC-3 trace order was corrected to what the code writes (a workspace is
  registered only after it has started); AC-5's foreign-store pull, AC-8's graph run `--mcp` address and AC-10's settings
  case were proven by route and unit tests, not live.
- 2026-12-14 · Orchestrator: rebased onto `main` after the graph and search lines; conflicts in `STATE.md` and the web
  search's answer call resolved, `Search.ts` merged with its graph directory and the wait for the pipeline both kept. The
  leak of the server's `GRAPH_DATA_DIR` into another workspace's search child fixed. Affected tests (server 111, web 52) and
  `pnpm check` pass; light review on Sonnet: pass, two nits applied (a comment, a line of `docs/architecture.md`); live check
  phase 5: pass. Open for the search line: an answer reads the graph unless `graph: false` is sent, while the owner asked for
  the graph only when it is switched on.

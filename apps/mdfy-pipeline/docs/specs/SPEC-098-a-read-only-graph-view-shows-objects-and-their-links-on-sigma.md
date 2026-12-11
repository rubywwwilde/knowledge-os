---
id: SPEC-098
title: A read-only graph view shows objects and their links on Sigma, with filters, search and dates
roadmap: R-07
status: ready
created: 2026-12-09
updated: 2026-12-10
---

## What we build

**The owner's need.** On 2026-12-09 the owner said the graph is hard to see as the app shows it now. He
chose (product decision 378, marked translation) "Sigma view in the app", and allowed four packages. The app
gets a **Graph** page. It draws the Lake's objects as nodes and their links as edges. It offers:
- the neighbourhood of an object, expanded on click;
- filters by object type and by link type;
- search for a node;
- dates where the data has them.

It stays readable from 100 to 10,000 nodes. It writes nothing. It serves the product roadmap's item on
people, tasks and products becoming objects with links, also in time.

**Where.**
- The view is **built, reviewed and checked in a real browser in the working copy**. That
  is where this module's builds go (product decision 371, SPEC-093, SPEC-096), so that the code under the
  code of a deployed instance does not change mid-build.
- After acceptance, the scoped files are **copied into the main working copy**, the tree the deployed instance
  runs, and the deployed build is made there ("Deployment").
- The app author's repository `knowledge-os/` is not touched, and nothing is pushed.

### What the code is today (read at `eb873f8` plus the working tree, 2026-12-09)

- **The web app is Solid** (`solid-js`, `@solidjs/router`), not React (`apps/web/package.json`). The lock
  (`pnpm-lock.yaml`, `autoInstallPeers: true`) holds no `react`. `packageManager` is `pnpm@11.10.0`.
- **The browser's copy of the Lake.**
  - The browser keeps its own LiveStore copy of the Lake. Its leader worker syncs it over the `/sync`
    WebSocket (`src/lake/worker.ts:15`).
  - Pages read it with `live(Query, ...args)` (`src/lake/live.ts`). This subscribes the computation, and
    it re-reads after every Lake change, paced by `src/lake/pace.ts`.
  - The queries are only those that `@knowledge-os/lake/queries` exports. The function that makes queries
    is not exported, but the `Query` type is.
- **Objects.**
  - `individuals()` gives every element of `#thing`, trash left out (`src/objects.ts:51`).
  - In the same file: `nameOf` (:12), `shownTypeOf` (:40; the first type people made, else
    `#text`/`#file`/`#folder`) and `valueKindOf` (:64; objects, numbers, dates or texts).
  - Types: `src/schema.ts`, with the type tree in `src/typeTree.ts`.
- **Links.**
  - A link is a relation of a relation class with two places.
  - The web app creates place 0's property, X, with the expected type, and its partner "X of" with none, in
    one commit (`packages/lake/src/operations/Properties/create.ts:43`).
  - `Queries.valuesOfPropertyOnAll(propertyId)` gives, for every holder, each value with its `relationId`
    (`Read.ts:386`). A relation appears once under each of its two properties.
  - `Queries.properties` gives `{id, name}` only (`Read.ts:518`). `Queries.expectedTypesOf` gives a
    property's expected types.
  - Numbers and dates are objects under `#object`, not individuals. A date's name is `YYYY-MM-DD`.
  - **Every text value is its own `#text` individual** (`docs/model.md`, "Text"), so it is an element of
    `#thing`.
- **What the graph module writes** (SPEC-070; `apps/graph/registry/base.toml`).
  - Types: Person, Organization, Product, Work (with Project, Task, Meeting and System work under it),
    Content and Meeting recording.
  - **Link classes**, all **not single-valued**: Member of, Participant of, Part of, Assigned to, About,
    Records, Mentioned in, Same as and Possibly same as.
  - **Value classes**, all single-valued: State (objects, members of State), Due date (dates), Role
    (texts) and Date (dates). Contradiction exists only inside a single-valued group, so **only a value
    can be contradicted, never a link**.
  - **Every link and every value has its own Assertion object.** Its properties:
    - Subject, Relation and Object;
    - Number, Date and Text, the value of a value class;
    - Valid from and Valid to;
    - Time kind, Precision and Reference rule (objects);
    - Reference date and Recorded on (dates);
    - Date as written, Source, Quote, Run and Assertion key (texts).

    That is 15–16 values each, 4–6 of them texts. Relation is the link's property, or a Lake type for a
    membership. Assertion status is current, superseded, contradicted or withdrawn.
  - The current links and values are **projected** as plain values on the subject.
  - System types: Assertion and the vocabularies State, Assertion status, Time kind, Date precision and
    Reference rule.
  - The test-Lake marker: a type `kos-graph test lake` with one object `test-lake:<uuid>`.
- **Paths.**
  - Vite passes every path that **starts with** `/graph` to the server (`vite.config.ts:36`, prefix
    match), and the server owns `/graph/run`.
  - The server serves `index.html` for other page paths, after its own routes (`apps/server/src/WebApp.ts`).
  - It reads `WEB_DIR` once at start.
- **The server's event history.** It is `sync.sqlite` in the data directory, table `events`. The head is
  `max(seq_num)` (`apps/server/src/SyncHistory.ts:135`).
- **Logging.** The web app logs only failures, with `console.error` (`src/screen/CommandBus.ts`,
  `src/lake/runtime.ts`).
- **Tests.**
  - `pnpm -F @knowledge-os/web test` runs vitest (`src/**/*.test.ts`, in Node, on an in-memory Lake), then
    Playwright e2e. The e2e runs build into `node_modules/.e2e-dist`, with a server per test, an empty
    Lake and a 30 s default timeout.
  - `pnpm -F @knowledge-os/web perf <name>` runs `e2e/perf/*.perf.ts` with one worker.
  - The check in a real browser follows `docs/development.md`, "Checking a change in the running app".

### Choices

1. **Three packages, not four.**
   - `@react-sigma/core` is a React binding. In this Solid app it would bring `react` and `react-dom` into
     the lock, which the owner's word does not cover. Sigma itself is framework-free.
   - So the view uses `sigma` 4.0.6, `graphology` 0.26.0 and **`graphology-layout-forceatlas2` 0.10.1**,
     pinned exactly, with a small Solid wrapper of our own.
   - The npm registry was read on 2026-12-09:
     - 0.10.1 is the latest ForceAtlas2. It depends on `graphology-utils ^2.1.0`, and its only peer is
       `graphology-types >=0.19.0`, with no peer on `graphology` itself. So it accepts graphology 0.26.0,
       whose own peer is `graphology-types >=0.24.0`.
     - sigma 4.0.6 depends on `events ^3.3.0` and `graphology-utils ^2.5.2`, and was published on
       2026-11-10.
   - Types are imported only from the three packages, never from `graphology-types` directly.
   - **For the owner, in one line:** `@react-sigma/core` is unused because it needs React, and ForceAtlas2
     is pinned at 0.10.1.
2. **The client's local store, no new server call.**
   - The view reads only exported queries through `live()`.
   - It works offline, updates live like every other page, and needs no change to `packages/lake` or the
     server.
   - Its reads are narrowed ("Reads", below), and their cost is measured (AC-14).
3. **Path `/links`, labelled "Graph".** A path under `/graph` collides with the proxy prefix. The URL forms:
   - `/links`: the start view;
   - `/links?focus=<object id>`: a focus object.
4. **Assertions are not nodes.**
   - Each link is one edge between its two objects. The dates and states of its assertions ride on the
     edge.
   - The details panel lists each node's dated history.
   - Drawn as nodes, assertions and their texts would outnumber the objects several times over. Every link
     would become a two-step path, which is the clutter the owner complained of.

### The model

**A pure function over query results.** `buildGraphModel(results)` takes the results of the queries listed
under "Reads" and returns nodes, edges and History. It touches no runtime.
- The page feeds it from `live()`.
- vitest feeds it in Node from the in-memory Lake's `store.run(query, ...args)`, since `live()` needs the
  browser runtime.
- A thin page module does the reading; the function holds every rule below.

- **Candidate nodes.** Every individual not in the trash. Its **type** is `shownTypeOf(typeIds)`, or the
  bucket "No type". Its label is `nameOf`. How they are read is under "Reads", "Node reads" (Amendment 1).
- **Hidden by default** (group "System" in the type filter, which can switch them on):
  - `#text` and every type under it, `#file` and `#folder`;
  - the types named exactly `Assertion`, `State`, `Assertion status`, `Time kind`, `Date precision`,
    `Reference rule`, `System work` and `kos-graph test lake`.
  - A focus object is always drawn.
- **Reads.**
  - **Node reads (Amendment 1).** There is **no live read of `elementsOf(#thing)`**. On the assertion density
    the graph module writes, that read is mostly text values (17,450 of 21,880 individuals on the 1,000
    world), and LiveStore reruns it after every Lake change.
    - **Live:** `elementsOf(T)` for each type T that is **switched on** in the type filter. These are the
      types people made, plus `#text`, `#file` or `#folder` when switched on. A switched-off type is not
      read live; switching it on starts its read.
      - `elementsOf(T)` includes T's subtypes. So T is read only when no type above it is read.
      - The results are deduplicated by ID, and each object is placed by its shown type. An object whose
        shown type is switched off is dropped.
    - **`thingTypes` is read live.** A type made while the page is open, other than a hidden-by-default
      one, is switched on, and its read starts.
    - **Once, at the page's opening and on "Refresh":** `elementsOf(#thing)`, read outside any computation
      (`untrack`, so `live()` reads once and subscribes nothing). It gives the counts of the switched-off
      types and the objects of no type.
    - **The objects of no type** are the snapshot's, plus any object of no type that a live relation read
      gives as a value. So one linked while the page is open appears at once.
    - **The focus** is read live with `Queries.object`.
    - What the page shows at its opening is unchanged. While it stays open, these lag until "Refresh" or a
      reopening:
      - the count of a switched-off type;
      - an object of no type that has no link: a new one, a rename or a trashing;
      - search over the names of objects of switched-off types, which covers them as of the last opening
        or "Refresh".
  - **Relation reads:** `valuesOfPropertyOnAll(P)` for every property P whose `valueKindOf` is `objects`,
    **except**:
    - the Assertion type's **own** fields, by ID: `recordsOn(Assertion)`, which holds the records on the
      type itself, not those it inherits. Also excluded is each property named "F of", where F is one of
      those fields. A user property of that name only loses a duplicate read, since its partner is still
      read;
    - a property named "X of" where a property named "X" has a kind other than objects.
  - **Assertion reads:** the Assertion type is found by name among the types people made. **Ten** of its
    fields are found by name **within `fieldsOf(Assertion)`**, not among all properties, because Meeting
    also has a "Date". They are read once each: Subject, Relation, Object, Number, Date, Text, Valid from,
    Valid to, Time kind and Assertion status.
  - **Node-date reads:** each property of kind `dates` that is not an Assertion field.
  - **Text values for History** come from `LakeObject.text` of the Text value.
  - **Assertion reads, step B (Amendment 1), only if needed.** The node reads above are step A, and are
    always built. Step B is taken when, on the 1,000 master, any of **three renames of different drawn
    nodes** over MCP has a longest main-thread task over 500 ms in its window. The ten Assertion reads then
    become a read at opening and on "Refresh", and are no longer live.
    - The page shows "Dates and history as of HH:MM" beside the "Refresh" button.
    - Relation-backed edges stay live. An edge that appears while the page is open is undated until
      "Refresh".
    - The Implementer records in the task each read's time on the 1,000 master, with step A alone and with
      step B, and which step was needed. The times come from a CPU profile of the rename windows
      (`PROFILE=<file>`, as `tables.perf.ts` does).
- **Link type and direction.**
  - Two properties that share relation IDs are partners, and the pair is one link type.
  - **Name:** when one name is the other's plus " of", the type takes the shorter name.
  - **Direction:** from the holder of the named property to its value (Member of: Person → Organization).
  - **Fallback:**
    - when the names do not fit the rule, the named side is the property with an expected type
      (`expectedTypesOf` not empty);
    - when both or neither has one, the property created first, then the smaller ID.
  - A property read without its partner (excluded above) takes its own name and points holder → value.
- **Relation-backed edges.**
  - There is one edge per `relationId`, and an edge is drawn only when both ends are drawn nodes.
  - The graph is a `MultiDirectedGraph`, keyed by `relationId`.
- **Assertion-backed facts.** An assertion whose Relation is a property R (one of `properties()`) has the key
  (S, R, O), where S is Subject and O is Object. Its value is Number, Date or Text when Object is empty.
  - It **supports** the relation-backed edge with holder S, property R and value O, if there is one.
  - An **assertion-only edge** has no relation. Its key is `a:<S>|<R>|<O>`, and its link type and direction
    come from R, as for a relation. It is drawn only in these cases:
    - **ended**: all its non-withdrawn assertions are superseded. Drawn only with "Show ended links" (off
      by default).
    - **contradicted side**: one of its assertions is contradicted. Drawn only with "Show contradicted
      links" (on by default).
  - A **current** assertion with no relation (a future `starts`, or a projection that is behind) draws
    nothing. It is listed in History.
  - A **membership** assertion (its Relation is a type, not a property) draws nothing. It is listed in
    History.
  - A **withdrawn** assertion draws nothing. It is listed in History, folded.
  - **"Show contradicted links" off hides only assertion-only contradicted edges.** A relation-backed
    `contradicted` edge stays drawn in the warning colour, because the Lake holds that relation. The toggle
    hides only claims the Lake does not hold.
  - Because link classes are never single-valued, the contradicted toggle in practice concerns value edges
    of kind objects, such as Task → State member. State is hidden by default, so it shows only when the
    State type is switched on.
- **Edge state.**
  - A relation-backed edge is `contradicted` when one of its supporting assertions is contradicted;
    otherwise it is `current`.
  - An assertion-only edge is `contradicted` or `ended`, as above.
- **Edge interval.** It is taken over the edge's non-withdrawn supporting assertions:
  - *from* is the earliest Valid from, and *to* is the latest Valid to.
  - **If any of them lacks Valid from, *from* is open; if any lacks Valid to, *to* is open.**
  - An edge with no assertions is undated.
- **Node dates.**
  - The values of the node-date properties, such as a Meeting's Date or a Task's Due date, are the
    projected values.
  - A node with several dates spans the earliest to the latest.
  - A **contradicted** Date or Due date shows the projected value. The panel marks it "in dispute", and
    History lists both claims.
- **No Assertion type, or a field missing.** Edges carry no dates or states from assertions, and History is
  empty. One `console.error` says, without data, that link dates are not available.

### The page

- **Entry.**
  - Sidebar item "Graph", icon `Waypoints`, after Models.
  - Breadcrumb "Graph".
  - On an object's page, a link "Open in graph" in the header, to `/links?focus=<id>`.
- **Start.**
  - With `focus`: the focus object and its neighbours.
  - Without: the **top 300** candidates by degree, then by ID. Degree counts only edges between
    candidates that pass the filters. The view draws the edges among them.
  - A selector offers Top 100, 300, 1,000 and All, with All capped at 10,000. When more pass than are
    drawn, the page says "N of M shown".
  - An unknown or trashed focus:
    - The page shows the start view at once.
    - It shows "This object is not in the Lake" only if the focus is still missing **5 s after the page
      opened**.
    - If the object arrives later, by the first pull still under way, the live read brings it, and the page
      focuses it and drops the message.
    - The wait, rather than reading `lakeReceiving()`, keeps the page free of `src/lake/runtime`, and
      `lakeReady()` does not say whether the first pull is complete.
- **Click on a node.**
  - It selects the node and opens its details panel.
  - It **expands** the node: its neighbours that pass the filters are added, by degree then ID, capped at
    200. "Show N more" adds the rest.
  - "Reset" returns to the start view. A click on empty space closes the panel.
  - Hovering highlights the node and its neighbours, and names the hovered edges' link types.
- **Details panel.**
  - Name, types, and "Open page" (`/objects/<id>`).
  - Dates, with "in dispute" where contradicted.
  - Links grouped by link type, each neighbour clickable, with "Show all" over 50.
  - **History**: the assertions whose Subject is this node, newest Valid from first. Each row gives:
    - the link or value class;
    - the value: Object's name, or Number, Date or Text up to 80 characters;
    - the interval `YYYY-MM-DD – YYYY-MM-DD`, with `…` for an open end;
    - the status.
  - Withdrawn rows are folded, and memberships are named "type: <type name>".
- **Filters and legend.**
  - Type list: each type with candidates, its colour swatch and its count. The list is the legend. The
    "System" group is folded and off.
  - Colours: a fixed palette of 12, readable in the light and dark themes. The 12 types with the most
    candidates get them, and the rest share "Other types".
  - Link type list: each link type with its count, all on. Two toggles: "Show ended links" (off) and
    "Show contradicted links" (on).
  - A filter change redraws in place, and keeps the selection and the camera.
- **Search.**
  - A field over all candidate names, drawn or not. It matches a substring, case-insensitive after NFC,
    Cyrillic included, and lists up to 20 results with their types.
  - Enter or a click **jumps**: a node not drawn is added with its neighbours, as by a click. Then it is
    selected, and the camera moves to it.
- **Date range.**
  - **Its span and its presence are computed over the candidates that pass the type filter**, and over
    their edges. It is offered only when they hold at least one date.
  - Two day fields, defaulting to that span, so by default it hides nothing.
  - An edge passes when its interval overlaps the range. A node passes when one of its dates is in the
    range.
  - "Keep undated" is on by default. A focus object always passes.
- **Drawing.**
  - Node size grows with the logarithm of the degree, from 3 to 15 px. Edges are arrows: current
    neutral, contradicted in the theme's warning colour, ended faint.
  - Labels show for the selected and hovered nodes, their neighbours and the 50 largest nodes. Others
    show by Sigma's zoom threshold.
  - Above 5,000 edges, edges are hidden while the camera moves.
- **Layout.**
  - First positions: nodes are taken by degree, then ID. Each new node is placed beside its first drawn
    neighbour; otherwise on a disc, from a PRNG seeded with 1.
  - ForceAtlas2 runs **in its worker supervisor** (`graphology-layout-forceatlas2/worker`), with
    `inferSettings`, and Barnes–Hut above 2,000 nodes.
  - Every 500 ms the page samples the mean node displacement. The layout **stops** when that is below
    **0.1% of the diagonal of the nodes' bounding box** on two samples in a row, or after **10 s** up to
    1,000 drawn nodes (**20 s** above).
  - Stopping **kills** the supervisor, so its worker ends. An expansion or a live addition starts a new
    one for at most 3 s.
  - "Re-layout" starts a new run, and "Pause" stops the current one.
  - **Leaving the page kills the supervisor too** (Solid `onCleanup`), so no layout worker outlives the
    route.
  - The build confirms that the 0.10.1 supervisor makes its worker from a `blob:` URL (AC-11).
- **Live.**
  - The model is a computation over the `live()` reads. A Lake change is applied as a difference to the
    drawn graph: adds, removals and renames.
  - Positions, the selection, the filters and the camera stay. A removed selected node shows "This object
    was removed".
- **Read-only.** No Lake operation, no screen command, no `.commit(`, no client document, no `fetch`, no
  `localStorage` or `sessionStorage`. Filters live in the page's memory, and the focus in the URL.
- **No WebGL.** The page says "This browser can't draw the graph: WebGL is off" and logs `console.error`.
- **Inspection for agents.**
  - The graph's container carries `data-graph-view`, `data-nodes`, `data-edges` and
    `data-layout="running|stopped"`.
  - `window.__kosGraphView` is read-only: `counts()`, `nodeIds()`, `selected()`, `viewportPosition(id)`
    (viewport pixels), `graphPosition(id)` (graph coordinates) and `layoutState()`.
- **Marks, the trace.** The page writes `performance.mark` entries whose `detail` holds counts and
  milliseconds only:
  - `kos-graph:model` (`candidates`, `edges`, `ms`);
  - `kos-graph:first-draw` (`nodes`, `edges`, `ms` since the route opened);
  - `kos-graph:layout-stopped` (`reason`: `settled`, `time` or `user`; `ms`);
  - `kos-graph:update` (`added`, `removed`, `changed`, `ms`: the main-thread time from the reads' new
    result to the drawn graph).

### The invented graph

`src/graphView/inventedWorld.ts` is a pure function, `inventedWorld({ nodes, seed })`. It builds a world
around the synthetic persona **Dauren Alzhanov** (Даурен Альжанов). The other names come from invented
syllable lists, in Latin and Cyrillic. It holds no material of the owner or of the customer.
- **Shares.** Person 40%, Organization 3%, Project 4%, Task 35%, Meeting 18%, with about 2.5 links per
  node.
- **Values.** Every Task has a State and a Due date, every Meeting a Date, and half of the Persons a Role.
- **At the density the graph module writes.** **Every link and every value has one Assertion**, with the
  values of SPEC-070's table: 4–6 text values, each its own `#text` individual. The world also writes the
  Assertion type with its properties, the vocabulary members, and the `kos-graph test lake` type with its
  marker.
- **Planted cases:**
  - 1 contradicted State on a Task: two assertions, one projected relation;
  - 1 contradicted Due date on a Task;
  - 1 contradicted Date on a Meeting;
  - 1 superseded Member of whose relation is gone (an ended link);
  - 1 current `starts` assertion in the future, with no relation;
  - 1 membership assertion;
  - 1 withdrawn assertion;
  - 1 relation-backed edge with two assertions, one with Valid to and one without.
- **Its own expected counts:** candidates by type, relation-backed edges by link type, assertion-only edges
  by state, dated nodes, and dated edges.

**The size of the speed world.** Before the speed run, the Orchestrator records in the task, **as counts
only**, the composition of the deployed instance: individuals by shown type, assertions and texts. No
content is read. The 10,000 world uses at least that ratio of assertions and texts to visible nodes.
- **If those counts are missing,** the default is the real density of the graph module's output on invented
  data. The Orchestrator counts it on an **existing** Lake the graph module already wrote from the synthetic
  persona, such as the SPEC-096 stand's data:
  - assertions per visible node, and text individuals per assertion;
  - counts only, with no content read and **no new extraction run**.

  The world matches those ratios.

**Writers.**
- `src/graphView/worldWriter.testing.ts`, on the in-memory Lake's operations, for vitest. It is the only test
  helper of the view, and only `*.test.ts` files import it.
- `e2e/seedGraphWorld.ts` over MCP, for e2e, perf and the browser check:
  - run as `node e2e/seedGraphWorld.ts --mcp <url> --nodes <n> --seed <s>`, with at most 16 calls at a
    time;
  - it **refuses** with exit 2, before any write, when:
    - the URL's scheme is not `http`, or its parsed hostname is not exactly `127.0.0.1`, `localhost` or
      `[::1]`;
    - the Lake holds **any individual** (`list_objects` on `#thing` not empty: files, folders, texts or
      objects) or any type people made.
  - Its seeding budget is 60 minutes per world. When the 10,000 world cannot be seeded within the budget,
    the report names the largest size seeded and measured.
- **The speed check's own server.** `e2e/perf/graphView.perf.ts` does **not** use the `lake` fixture of
  `e2e/fixtures.ts`, which makes a new data directory per test and deletes it. Instead it:
  - **Master.** Reads the master data directory of each world from an environment variable,
    `KOS_GRAPH_PERF_MASTER` (one folder per world inside it). It carries no machine path in the
    repository, and the test skips with a message when the variable is unset.
  - **Seeding.** When a world's master is absent, starts `apps/server` on it on a free port and seeds it
    with the writer above, under `test.setTimeout` of the 60-minute budget plus 10 minutes, then stops that
    server.
  - **Clone.** Takes a `cp -c` clone of the master into a temporary directory, **only while no server uses
    the master** (`docs/development.md`, "On a copy of the data"), and starts `apps/server` on the clone on
    a free port, with `WEB_DIR` set to the e2e build (`e2e/build.ts`, `node_modules/.e2e-dist`). It then
    measures there and deletes the clone afterwards.
  - **Environment.** Both servers, the one that seeds the master and the one on the measured clone, are
    started with `childEnv({ ...pipelineEnv(false), PORT, DATA_DIR, WEB_DIR })` from the unchanged
    `e2e/childEnv.ts`, as the fixture starts its servers. That sets `PIPELINE_DISABLED=true` and
    `SEARCH_DISABLED=true`, passes no model key and no `MEMORY_OS_*` variable, and so keeps the run offline.
    The seeding server has no `WEB_DIR`.
  - So `e2e/fixtures.ts` stays out of scope. Should this prove impossible, the Implementer stops, says why,
    and the Orchestrator brings `fixtures.ts` into scope with a data-directory option.

No module that the app's pages import imports `inventedWorld.ts`.

## Acceptance criteria

### AC-1 · The view is reached from the sidebar, from an object's page and by URL

- **Verified by:** e2e `e2e/graphView.spec.ts` on the 60-node world.
  - **Fail-before:** the Verifier opens `/links` on the deployed instance's current web build folder,
    served as `WEB_DIR` by a check server with an empty data directory on a free port. No new file is
    written into the main copy.
- **Passes when:**
  - The sidebar's "Graph" opens `/links` with the breadcrumb "Graph".
  - Dauren's page shows "Open in graph", which opens `/links?focus=<id>` with Dauren selected.
  - A reload shows the same.
  - `/links?focus=nope` shows the start view at once, and "This object is not in the Lake" after 5 s.
  - Fail-before: `/links` shows "There is no page here".
- **Trace:** `kos-graph:first-draw` on each open.

### AC-2 · Exactly three packages are added, and the install is locked and offline-capable

- **Verified by:** the Verifier diffs the working copy's `apps/web/package.json` and `pnpm-lock.yaml` against the
  baseline (see "Build and install"), and runs the install's step 3.
- **Passes when:**
  - `package.json` gains exactly `sigma: 4.0.6`, `graphology: 0.26.0` and
    `graphology-layout-forceatlas2: 0.10.1`.
  - Only the `apps/web` importer changes in the lock.
  - The packages added under `packages:` are exactly these, each at the version the lock resolves:
    - `sigma@4.0.6`, `graphology@0.26.0` and `graphology-layout-forceatlas2@0.10.1`;
    - `graphology-utils` (2.5.2 on 2026-12-09), `graphology-types` (0.24.8, through `autoInstallPeers`)
      and `events` (3.3.0).

    Any other entry is a finding the Verifier names. No existing entry changes its version.
  - There is no `react`, `react-dom` or `@react-sigma/*`.
  - `pnpm install --frozen-lockfile --offline` exits 0, and `pnpm --version` prints `11.10.0`.
  - `pnpm -F @knowledge-os/web build` exits 0. No file of `apps/web/dist` contains `Alzhanov`, `Альжанов`,
    `Dauren` or `Даурен`.

### AC-3 · Relation-backed nodes and edges are built as "The model" says

- **Verified by:** vitest `src/graphView/model.test.ts` on the 300-node world (seed 1), written to the
  in-memory Lake. `buildGraphModel` is fed from `store.run` in Node, with no browser runtime.
- **Passes when:**
  - Candidates by type and **relation-backed** edges by link type equal the world's counts.
  - The number of distinct relation IDs equals the number of relation-backed edges.
  - Member of points Person → Organization, and Assigned to points Task → Person.
  - A pair renamed so that the " of" rule fails is still oriented by its expected type.
  - With the default filters, no node of a hidden-by-default type is drawn. A focus on a text draws it.
  - A trashed object and its edges are gone.
  - The relation reads exclude the Assertion's fields and their "F of" partners: the test lists the
    properties read.

### AC-4 · Assertions give dates, states and History

- **Verified by:** the same vitest file; e2e on the 60-node world.
- **Passes when:**
  - Each relation-backed edge with assertions has the interval the Verifier computes from the world. The
    edge with one open and one closed Valid to is open at *to*.
  - With State switched on, the contradicted State gives a `contradicted` relation-backed edge and a
    `contradicted` assertion-only edge.
  - The contradicted Due date and Date show the projected value, marked "in dispute", with both claims in
    History.
  - With State on and "Show contradicted links" **off**, the assertion-only contradicted State edge goes,
    and the relation-backed one stays, in the warning colour.
  - The ended Member of is drawn only with "Show ended links".
  - The future assertion, the membership and the withdrawn assertion draw nothing, and are in History.
    The withdrawn one is folded.
  - In the browser, Dauren's History matches the world: values, including Number, Date and Text, plus
    intervals and statuses, newest first.
  - A world without the Assertion type gives the same relation-backed edges without dates, and one
    `console.error`.

### AC-5 · The start view and the cap

- **Verified by:** e2e (60 nodes). The cap is checked by vitest on the pure selection over a synthetic
  model input of 10,000 and 10,050 candidates (Amendment 1: no 10,000 world is seeded).
- **Passes when:**
  - `/links` draws `min(300, candidates)` nodes, the top by degree then ID.
  - "All" selects 10,000 of 10,000. Of 10,050, it selects 10,000, and the page's words are "10,000 of
    10,050 shown".
  - `data-nodes` equals the nodes drawn.

### AC-6 · A click selects and expands

- **Verified by:** e2e. **The test waits for `data-layout="stopped"`, or presses Pause**, then clicks at
  `viewportPosition(id)` of a node not yet expanded.
- **Passes when:**
  - The panel shows that node.
  - Its neighbours that pass the filters are drawn, at most 200; "Show N more" adds the rest.
  - "Reset" restores the start set.

### AC-7 · Filters by type and by link type, with colours and a legend

- **Verified by:** e2e.
- **Passes when:**
  - Person off removes every Person and its edges: `data-nodes` and `data-edges` drop by the world's
    counts. On restores them.
  - Member of off removes exactly its edges.
  - Switching on "System" › Assertion draws the assertion nodes **with no edges**. The Assertion's own
    fields are excluded from the relation reads, so this is by design, not a defect.
  - Each type's swatch matches its nodes' colour.
  - The selection survives every change.

### AC-8 · Search finds a node and jumps to it

- **Verified by:** e2e.
- **Passes when:**
  - `альжан` lists Dauren. Enter selects him and centres him: his `viewportPosition` lies within 10% of
    the canvas centre.
  - A node not drawn is added and selected.
  - A name that is not there lists nothing and changes nothing.

### AC-9 · The panel leads to the object's page

- **Verified by:** e2e.
- **Passes when:** "Open page" opens `/objects/<id>` of the selected node, and Back returns to the view
  with the same focus.

### AC-10 · The date range filters dated nodes and edges

- **Verified by:** e2e on the 60-node world. The Verifier picks a range covering half of the Meetings.
- **Passes when:**
  - The Meetings drawn are exactly those with a Date in the range, and the dated edges drawn are exactly
    those whose interval overlaps it.
  - With "Keep undated" off, undated nodes and edges go.
  - With only the default types on, the range's span excludes the hidden assertions' Recorded on and
    Reference date.
  - A world without dates shows no range.

### AC-11 · The layout runs in its own worker, settles and stops

- **Verified by:** e2e and perf. The test listens to Playwright's `page.on("worker")` and each worker's
  `close`.
  - At build time the Implementer confirms, from the installed package's source, that the 0.10.1
    supervisor creates its worker from a `blob:` URL, and records the line in the task.
  - **Fallback**, if it does not: the test identifies the layout worker as the worker that appears after
    the route opens and is neither LiveStore's leader (`src/lake/worker.ts`) nor its shared worker. The
    same appear-and-close rule applies.
- **Passes when:**
  - **One more worker with a `blob:` URL** appears when the layout starts, besides LiveStore's own
    workers, and closes after `kos-graph:layout-stopped`. Then `data-layout="stopped"`.
  - Navigating away from `/links` while the layout runs closes that worker too.
  - The stop comes within 10 s on 1,000 nodes. The 20 s cap above 1,000 nodes stays in the code but is not
    measured (Amendment 1).
  - Two loads of the same world and seed give the same `graphPosition` for every node at
    `kos-graph:first-draw`, before ForceAtlas2 starts.
  - On 1,000 nodes a pan and a zoom answer while the layout runs.
- **Trace:** `kos-graph:layout-stopped`.

### AC-12 · A change to the Lake shows without a reload

- **Verified by:** e2e. With Dauren's view open, three changes are made in turn over MCP:
  1. a new Person is added to a **drawn Organization's** "Member of of";
  2. that Organization is renamed;
  3. a drawn Task is moved to the trash.
- **Passes when:**
  - Each shows within 5 s with no navigation: a value set on `window` survives.
  - The new Person and its Member of edge appear, the label changes, and the Task disappears.
  - The filters and the selection stay.
- **Trace:** one `kos-graph:update` per change.

### AC-13 · The view writes nothing

- **Verified by:**
  1. **Static search of what the page imports, and nothing else.** The scope:
     - `apps/web/src/graphView/`, without `*.test.ts`, `inventedWorld.ts` and
       `worldWriter.testing.ts`;
     - the SPEC-098 edits (the diff against the baseline) to `App.tsx`, `Layout.tsx`, `paths.ts` and
       `objectPage.tsx`.

     The writers (`e2e/seedGraphWorld.ts` and the vitest writer) are out of the search, since writing is
     their purpose. Each of these in scope is a failure:
     - imports of `@knowledge-os/lake/operations`, `@knowledge-os/lake/testing`, `src/commands/`,
       `src/screen/` or `src/lake/runtime`;
     - `.commit(`, `fetch(`, `localStorage` or `sessionStorage`;
     - any use of the `Query` or `Argument` type, or an object literal with `run` and `key`. Every query
       passed to `live` must be a member of `@knowledge-os/lake/queries`;
     - any import of `inventedWorld.ts` or of a writer.
  2. **The server's event head.** On the browser check's own data directory, the Verifier reads
     `sqlite3 -readonly <DATA_DIR>/sync.sqlite "SELECT max(seq_num) FROM events"` before and after 2
     minutes of using every control.
     - **During the window nothing else writes:** no MCP write, no watched folder (the check server's
       watched-folder list is empty), and the pipeline off (`PIPELINE_DISABLED`).
     - **The "after" read** is taken only once the page has been idle for at least 10 s, or after the page
       is closed, so that a pending push would have landed.
  3. **MCP reads** of the 60-node world before and after: `list_types`, `list_objects` of each type, and
     `get_object` with values for every drawn node.
- **Passes when:**
  - The search finds nothing.
  - The event head is equal before and after.
  - The MCP reads are equal.

### AC-14 · Speed on invented data

- **Verified by:** `e2e/perf/graphView.perf.ts` (`pnpm -F @knowledge-os/web perf graphView`) in Chrome, on
  the **1,000** world (seed 1) at full density, with "All". It **reuses the master seeded during the build**
  (in the task's scratch folder; seeding took 675 s), and is not seeded again.
  - The model build at 10,000 is measured in memory, by vitest's `model.perf.test.ts` on a synthetic input of
    10,000 visible nodes at full density.
  - It runs on its own server, over a clone of the master, as "The speed check's own server" says, with
    `KOS_GRAPH_PERF_MASTER` set.
  - The report adds the time of each live read, measured after a rename.
  - Each world is measured after the browser holds its whole history.
  - The report gives the machine, the browser, every other process running (the deployed instance may be
    running), each number, and the main thread's long tasks (`longtask`).
  - The protocol and results go into `docs/architecture.md`.
- **Passes when:**
  - The first draw is within 2 s on 1,000.
  - `buildGraphModel` takes at most 1.5 s on the 10,000 input in memory (measured during the build:
    90–122 ms).
  - No long task after the first draw goes over 500 ms while the layout runs.
  - **The cost of one change.** On 1,000, a rename of one drawn node over MCP gives `kos-graph:update`
    `ms` ≤ 300. From the MCP call's return to the mark is at most 3 s, and **no long task in that window is
    over 500 ms**.
    - Fail-before: the build before Amendment 1 had a 782 ms task.
    - A switched-off type's count is no longer read live, so that rename leaves the 17,450 texts unread.
  - **Not a gate (Amendment 1):** the first draw and the cost of one change at 10,000 nodes in the browser.
    - Seeding 10,000 at full density over MCP takes about ten times the 1,000 world's 675 s, which is over the
      60-minute budget. So the largest size measured is 1,000.
    - Real-size evidence comes from AC-17, whose `kos-graph:first-draw` `ms` on the deployed instance is
      recorded, as a number only.

### AC-15 · The invented graph stays invented, and the seeding is guarded

- **Verified by:**
  - vitest: the same `nodes` and `seed` give byte-identical JSON.
  - **Verifier step:** the names of the worlds of 60, 300, 1,000, 10,000 and 10,050 nodes (seed 1) are
    dumped to a scratchpad outside the repository. They are grepped against the product folder's
    forbidden-strings list (the list kept outside the repository), case-insensitive.
  - Runs of `seedGraphWorld.ts` against four Lakes:
    - a non-loopback URL;
    - a URL whose hostname only starts with `127.0.0.1` (for example `127.0.0.1.example.com`);
    - a Lake with one file and no type;
    - a Lake with one type people made.
- **Passes when:**
  - The JSON is identical.
  - The greps find nothing.
  - Each of the four refusals exits 2, and the server's event head is unchanged.

### AC-16 · Everything that worked still works

- **Verified by:** from the working copy's root, `pnpm check` and `pnpm -F @knowledge-os/web test`.
  - The e2e tests of this spec are grouped into at most four tests, each seeding once, with
    `test.setTimeout(300_000)`.
  - `graphView.spec.ts` first asserts that the page gets a WebGL context. If headless Chrome has none, the
    file sets `test.use({ launchOptions: { args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] } })`,
    since the Playwright configs stay unchanged.
- **Passes when:**
  - Both exit 0.
  - The web test count is the baseline count plus the new tests only.
  - Every existing page opens as before in the browser check.

### AC-17 · On the deployed instance the new build serves the view, read by counts only

- **Verified by:**
  - After "Deployment", a Verifier opens `http://127.0.0.1:<port>/links` in a real browser, without `focus`.
  - It **reads only through JavaScript**:
    - `data-nodes` and `data-edges`;
    - `__kosGraphView.counts()` and `layoutState()`;
    - the `kos-graph:*` performance marks;
    - the number of console errors.
  - **No page text, no accessibility tree, no screenshot, and no `nodeIds()`.** The owner's names must not
    enter the agent's context.
- **Passes when:**
  - `kos-graph:first-draw` reports `nodes` > 0 when the Lake has individuals. Its `ms` and the
    `kos-graph:model` `ms` are recorded, as numbers only.
  - There are 0 console errors.
  - `/search` and `/library` load. This is checked by the same counts-only rule, through the absence of
    `pageerror`.

## Scope of change

- **May change** (in the working copy, then copied into the main copy by "Deployment"):
  - new files:
    - `apps/web/src/graphView/` (page, model, Sigma wrapper, layout, panel, filters, search,
      `inventedWorld.ts`, their `*.test.ts`);
    - `apps/web/src/styles/graphView.css`, imported by the page, not by `app.css`;
    - `apps/web/e2e/graphView.spec.ts`, `apps/web/e2e/seedGraphWorld.ts` and
      `apps/web/e2e/perf/graphView.perf.ts`;
  - `apps/web/src/App.tsx`: one route;
  - `apps/web/src/paths.ts`: `GRAPH_VIEW_PATH`, `graphViewPath(focus?)` and `isGraphViewPath`;
  - `apps/web/src/Layout.tsx`: the sidebar item and the breadcrumb;
  - `apps/web/src/objectPage.tsx`: one link in the header (line 76);
  - `apps/web/e2e/steps.ts`: a helper for the Graph item, if needed;
  - `docs/architecture.md`: the graph view's entry (what it reads, its model, its marks) and its speed
    protocol and results;
  - `apps/mdfy-pipeline/docs/architecture/MAP.md`: **exactly one row**, pointing to that entry. The map is
    already over the methodology's length limit (173 lines against 120), so nothing more goes there;
  - `apps/web/package.json` and `pnpm-lock.yaml`: the three packages, once.
- **Must not change:**
  - everything else, in particular `packages/lake`, `apps/server`, `apps/web/vite.config.ts`, the Playwright
    configs, `styles/app.css` and `shell.css`, `pnpm-workspace.yaml`, the other apps, and `knowledge-os/`;
  - no commit, no push.
- **Build and install (in the working copy).**
  1. **Baseline.** Before any edit, save to the task's scratch folder, outside the repository:
     - a copy and the SHA-256 of every scoped file that exists, `pnpm-lock.yaml` and `apps/web/package.json`
       included;
     - `git status --porcelain`;
     - the web test count.
     - The working copy carries other uncommitted work (`src/processingWords.ts`). The reviews read only SPEC-098's
       diff against this baseline.
  2. From the working copy's root, with pnpm 11.10.0 as `packageManager` names it:
     `pnpm --filter @knowledge-os/web add --save-exact sigma@4.0.6 graphology@0.26.0 graphology-layout-forceatlas2@0.10.1`
     - This is the one lock change. The module allows only locked installs (Q-042), and product decision
       378 allows this change.
     - If pnpm refuses a package as too new (`minimumReleaseAge`), stop and report. Add no exclusion.
  3. `pnpm install --frozen-lockfile --offline`. Any later install in either tree is this command only.
- **Size:** about 1,000 source lines and 800 test lines.

## Deployment

After both reviews and the check in a real browser pass in the working copy:
1. **Back up** the main working copy's copies of the scoped files.
2. **Compare** the SHA-256 of **every scoped file that exists in the main copy** with the build's baseline,
   including `pnpm-lock.yaml` and `apps/web/package.json`.
   - If `pnpm-lock.yaml` or `apps/web/package.json` moved, stop and report: the dependency set changed under
     another session.
   - For any other file that moved, do not overwrite it. Apply the SPEC-098 diff (the working copy's file against
     the baseline) by hand on top of the main copy's version, and list the file.
3. **Copy** the new files and the unmoved scoped files, `apps/web/package.json` and `pnpm-lock.yaml` from the
   working copy into the main copy. This is the same single lock change, not a second one.
4. In the main copy, run **only** `pnpm install --frozen-lockfile --offline`.
   - If step 2 listed any file, run `pnpm check` and `pnpm -F @knowledge-os/web test` in the main copy, and they
     must pass before step 5.
   - A hand-merged file is also part of what the reviews read.
5. In the main copy, run `pnpm -F @knowledge-os/web build`. Building there keeps the web app's `packages/lake` the
   same as the running server's.
6. Copy `apps/web/dist/.` into a new web build folder beside the deployed instance's current web build folder.
7. The Orchestrator points `WEB_DIR` of the deployed instance's entry there and restarts the entry.
   - `WEB_DIR` is read once at start, so a restart is needed.
   - The restart stops running pipeline work, so its moment is the owner's to agree.
8. AC-17.

Rollback: point `WEB_DIR` back to the deployed instance's web build folder of before step 6 and restart. The Lake schema does not
change, so the browser's copy of the Lake is unaffected.

## Open questions

- [non-blocking] **The hidden-by-default types** are found by fixed names, so a Lake that renamed them shows
  them. Default: as written. A system mark in the Lake would need `packages/lake`.
- [non-blocking] **Link names and direction** follow the " of" rule and expected types, because no exported
  query gives a property's place. Default: as written. Later, a notice to the app's author.
- [non-blocking] **A click both selects and expands**, as the owner asked. Default: yes, with "Reset".
- [non-blocking] **Filter state** is not kept across reloads. Default: memory only, and the focus in the
  URL.
- [non-blocking] **Deploying without a restart.** The current dist folder could be backed up, the new
  hashed `assets/` copied into it, and `index.html` replaced last. The server reads files per request with
  `no-cache`, so this leaves the pipeline running. Default: the new folder and a restart at the moment the
  owner agrees. This one is his choice.
- [non-blocking] **A full-density 10,000 world** exceeds the 60-minute seeding budget over MCP (about ten
  times 675 s). Decided in Amendment 1: the largest size measured is 1,000, and 10,000 is measured in memory
  for the model only. Faster seeding would need a writer outside `apps/web`'s dependencies.

## Revision 1 (2026-12-09), for reading 2

Status: draft, revised after reading 1 (the evidence kept outside the repository, product folder).

- **B1.**
  - Build, review and browser check in the working copy, with a baseline snapshot and a diff-only review.
  - Deployment backs up the main copy, checks its lock against the baseline, copies, runs only the frozen offline
    install, and builds there.
  - AC-1's fail-before runs on the main copy.
- **B2.**
  - The facts now say that links are never single-valued.
  - Assertion-backed facts and assertion-only edges are defined: key, direction, the ended and
    contradicted sides, a current assertion with no relation, membership and withdrawn.
  - One open end makes the interval open.
  - AC-3 is restricted to relation-backed edges.
  - The world plants contradictions in State, Due date and Date.
  - The contradicted toggle's reach is stated.
- **B3.**
  - Ten Assertion fields are read, found within `fieldsOf(Assertion)`; Number, Date and Text are added.
  - The fact list now gives the kinds of the Assertion's properties correctly.
- **B4.**
  - The world is at full density, with an Assertion per link and per value and its text values.
  - The reads are narrowed.
  - The speed world follows the instance's counts, which the Orchestrator supplies as counts only.
  - A cost-of-one-change bar is added, and a seeding budget with a named fallback size.
- **B5.** AC-11 checks one more `blob:` worker that appears with the layout and closes after it stops.
  Stopping kills the supervisor.
- **B6.** AC-17 reads only `data-*` attributes, counts, marks and the console error count, through
  JavaScript: no text, no accessibility tree, no screenshot.
- **B7.**
  - AC-13 compares the server's event head in `sync.sqlite`.
  - The static search adds `.commit(`, `lake/runtime` and hand-made Query literals.
  - The MCP read adds `get_object` of the drawn nodes.
- **B8.** The seeding guard refuses any Lake with any individual or type, and compares the parsed
  hostname exactly. AC-15 adds the cases of a file-only Lake and a look-alike hostname.
- **N1.** `/sync` is cited at `src/lake/worker.ts:15`.
- **N2.** The machine path and the customer's name are removed.
- **N3.** ForceAtlas2 is pinned at 0.10.1, and its peer range is checked. AC-2 lists the transitive
  packages.
- **N4.** The direction fallback goes by expected type, then by creation order.
- **N5.** The date span is taken over the type-filtered candidates (AC-10).
- **N6.** The stop threshold is 0.1% of the diagonal on two samples. `graphPosition` is added, and the
  order is degree, then ID.
- **N7.** AC-6 waits for the layout to stop, or pauses it.
- **N8.** AC-12 links through a drawn Organization's "Member of of".
- **N9.** e2e timeouts and grouping are set, and a WebGL check with launch options in the spec file is
  added.
- **N10.** The dist search covers `Dauren` and `Даурен`. AC-15's forbidden-word check is a Verifier step
  over every world size.
- **N11.** The `WEB_DIR` restart and the deployment without a restart are given as an open question.
- **N12.** `docs/architecture.md`, the module map and `e2e/steps.ts` are in scope; the CSS is imported by
  the page.
- **N13.** The test and perf commands are given, and the report records what else is running.
- **N14.** The owner's one line is in Choices 1.
- **Records.** The product roadmap item is named in words, so the module's records check finds no unknown
  identifier.

## Revision 2 (2026-12-09), for reading 3

Status: draft, revised after reading 2 (the evidence kept outside the repository, product folder).
Read in reading 3.

- **R1. The speed check's own server.**
  - `graphView.perf.ts` does not use the `lake` fixture.
  - It reads each world's master data directory from `KOS_GRAPH_PERF_MASTER` and seeds an absent master
    under `test.setTimeout` (70 minutes).
  - It clones the master with `cp -c` only while no server uses it, and serves the e2e build as `WEB_DIR`
    from its own `apps/server` on a free port.
  - `e2e/fixtures.ts` stays out of scope. If that proves impossible, the Implementer stops and says why.
  - See "The speed check's own server" and AC-14.
- **R2. The static search.** AC-13 covers only what the page imports: `src/graphView/` without tests,
  `inventedWorld.ts` and test helpers, plus the SPEC-098 edits to `App.tsx`, `Layout.tsx`, `paths.ts` and
  `objectPage.tsx`. The writers are out of the search. A page module may import neither
  `inventedWorld.ts` nor a writer.
- **R3. Deployment compares every scoped file.**
  - Step 2 compares the SHA-256 of every existing scoped file in the main copy with the baseline, which now
    records them all.
  - A moved lock or `package.json` stops the deployment.
  - Any other moved file gets the SPEC-098 diff by hand, is never overwritten, and puts `pnpm check` and
    the web tests into the run in the main copy.
- **AC-13 conditions.** Nothing else writes during the window (no MCP write, no watched folder,
  `PIPELINE_DISABLED`). The "after" read waits for 10 s of idle, or for the page to close.
- **The layout worker** is killed when the page is left too (AC-11).
- **Non-blocking items, all taken:**
  - **Contradicted toggle:** off hides only assertion-only contradicted edges. A relation-backed
    contradicted edge stays, because the Lake holds it.
  - **AC-7:** assertion nodes, when switched on, are drawn with no edges, by design.
  - **Exclusion by ID:** the Assertion's own fields are excluded by ID through `recordsOn(Assertion)`, not
    the inherited ones.
  - **Unknown focus:**
    - "Not in the Lake" shows only 5 s after the page opened, and clears if the object arrives.
    - A wait was chosen over reading `lakeReceiving()`. It keeps `src/lake/runtime` out of the page, and
      `lakeReady()` does not say the first pull is complete.
  - **The model:** `buildGraphModel` is a pure function over query results, fed by `live()` in the page and
    by `store.run` in vitest.
  - **AC-1's fail-before:** `/links` is opened on the deployed instance's current web build folder,
    with no file written into the main copy.
  - **AC-11's `blob:` check:** the `blob:` worker is confirmed at build time from the 0.10.1 source, with a
    fallback that identifies the worker by elimination.
  - **The map:** `MAP.md` gets exactly one row, and the view's entry goes into `docs/architecture.md`.
- **The speed world's size.** If the deployed instance counts are missing, the default is the density
  measured, as counts only, on a Lake the graph module wrote from invented data.

## Revision 3 (2026-12-09): accepted after reading 3

Reading 3 (the evidence kept outside the repository, product folder) found no blocking finding. Its notes 1–4
are folded in, and the status is `ready`.
- **Note 1.** The perf servers, for seeding and for the measured clone, start with
  `childEnv({ ...pipelineEnv(false), PORT, DATA_DIR, WEB_DIR })`: pipeline and search off, no model keys, no
  `MEMORY_OS_*`.
- **Note 2.** AC-4 checks the contradicted toggle turned off: the assertion-only edge goes, and the
  relation-backed edge stays.
- **Note 3.** The vitest writer is `src/graphView/worldWriter.testing.ts`, named in "Writers" and excluded by
  name from AC-13's search.
- **Note 4.** The default density is counted on an existing graph-module Lake, such as the SPEC-096 stand's
  data: counts only, with no new extraction run.
- **Note 5** (AC-10's span bullet holds by construction) needs no change. It stays as a regression guard.

## Amendment 1 (2026-12-09): the page's reads do not grow with the assertions

For one reading before the Implementer builds it. Status stays `ready` for everything else.

**Why.** On the 1,000-node master, a rename over MCP gave the Graph page one 782 ms main-thread task, against
AC-14's 500 ms bar. The Library page on the same Lake showed none over 50 ms.
- LiveStore reruns every live read after every Lake change.
- The page read `elementsOf(#thing)` live: 21,880 individuals, 17,450 of them the Assertions' text values.
- It also read ten Assertion fields live.
- At 10,000 nodes this would be about ten times worse.

**The root fix: the node read follows the type filter.**
- **Step A, always built.**
  - No live read of `elementsOf(#thing)`. Each switched-on type is read live with `elementsOf(T)`.
  - `elementsOf(#thing)` is read once, at the page's opening and on "Refresh". It gives the counts of
    switched-off types and the objects of no type.
  - Text values are hidden by default, so they never enter a live read unless `#text` is switched on.
  - What the page shows at its opening is unchanged. While it stays open, only a switched-off type's count
    and an unlinked object of no type wait for "Refresh".
- **Step B, only if AC-14's one-change bar still fails after step A.**
  - The ten Assertion reads become a read at opening and on "Refresh", with "Dates and history as of HH:MM"
    shown beside the button.
  - The task records each read's time, and which step was needed.

**What changed in this file.**
- "The model" › "Reads": node reads (step A) and step B.
- AC-5: the cap is checked on a synthetic 10,000 and 10,050 input in vitest.
- AC-11: only 1,000 nodes is measured.
- AC-14:
  - only the 1,000 world, reusing the build's master;
  - the model at 10,000 in memory;
  - the one-change bar on 1,000, with its fail-before of 782 ms;
  - the 10,000 browser bars dropped as gates.
- AC-17 records the first-draw and model `ms` on the deployed instance, as numbers only.
- Open questions: the 10,000 world is decided.
- **Scope** is unchanged: the files of `src/graphView/` only.
- **Reading 4's notes 1–5 (2026-12-09), folded in:**
  - typed reads skip a subtype whose parent is read, and are deduplicated by ID;
  - `thingTypes` is live, and a new type is switched on;
  - search covers the switched-off types as of the last "Refresh";
  - an unlinked untyped object's rename or trashing waits for "Refresh";
  - step B's trigger is three renames, each with its longest task at most 500 ms, with times from
    `PROFILE`.

## Amendment 2 (2026-12-10): dates and history refresh only on the button

The owner decided this on 2026-12-10. Review found that a snapshot taken during the browser's first pull is partial.
Automatic re-takes were tried: a quiet-spell re-take, then a live probe on the Assertions' Subject field with up to
five re-takes and a hint. The browser check then found the probe never ending on a cold pull of an existing Lake.
The automatic mechanism is removed.

- The Assertion fields are read when the page opens and when Refresh is pressed, never live. This is unchanged from
  Amendment 1.
- The label reads "Dates and history as of HH:MM", with a plain note that Refresh updates them. There is no hint of
  newer objects and no `data-probe` or `data-retakes` attribute.
- Until Refresh is pressed, a page opened during the first pull may show dates and history that are behind. The label
  is honest about when they were read.
- The e2e presses Refresh until the full count shows (its existing `holdsAll` helper). One press is not enough,
  because the pull of the hidden types may still be running and the page has no pull-complete signal. The file keeps
  at most four tests (AC-16).

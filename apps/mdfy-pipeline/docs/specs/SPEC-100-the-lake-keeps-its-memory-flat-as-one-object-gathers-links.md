---
id: SPEC-100
title: The Lake keeps its memory and its time per link flat however many links one object gathers, and a server fault reads as one
roadmap: R-07
status: ready
created: 2026-12-10
updated: 2026-12-15
---

**Status: ready (read 2026-12-10, READING.md round 7).** A root fix in the app (`packages/lake`, `apps/server`) and one
line of the graph module (`apps/graph`). It changes no event, no stored value and no tool's schema.

## Why

**What happened.** Every Lake write on a stand of invented data failed after a few thousand assertions in one server
lifetime. The diagnosis is kept with the session's notes (the evidence kept outside the repository, its
scripts and outputs in `live/diag-lake/`). All of it is on invented data.

- **The failure.** It is not a size limit, a timeout or a lock. The server's SQLite build (`@livestore/wa-sqlite`) has a
  hard 2 GiB heap. `sqlite3_prepare_v3` fails with `out of memory` (`SQLITE_NOMEM`). The heap belongs to the server
  process, so after that every read that needs a new prepare fails, and with it every write that links to a large
  object. The Lake on disk is intact (`PRAGMA integrity_check` ok), and a restart brings writes back.
- **Three causes, one chain.**
  1. **A new SQL text for every list length.** `packages/lake/src/Read.ts` reads lists with the query builder's
     `where(col, "IN", list)`. The builder writes one `?` per item, so each list length is a new SQL string, a new
     prepare and a new entry in LiveStore's 200-statement cache.
  2. **Each prepare leaks its SQL text** in the WASM heap: the upstream defect of F3. Measured: about 3 bytes for each
     item of the list. A cached `IN` statement of n items holds about 190 bytes for each item.
  3. **A new link reads every sibling.** `operations/internal/links.ts` `linkEvents` calls `read.siblings` for each
     side. On the far object, that reads every relation end of every class, then those relations with their types and
     texts, then their ends: four `IN` lists the size of the object's degree, on every link.
- **Why it hits the owner too.** The graph links each assertion to 5 or 6 shared objects: a status, a time kind, a
  precision, a reference rule, the property and a date. Each of these gains one link per assertion. On the stand the
  date 2026-12-10 had 14,492 relation ends, and four other objects had about 4,500 each. A reproduction of the read
  pattern alone ran out of memory at a degree of 13,690. The same pattern with one constant SQL per shape stayed flat
  at 17 MiB up to 20,000. Any Lake meets this once some object gathers about 10,000 links: a person named in every
  note, or a popular date. Writes also slow down linearly with the degree. The Lake's one write permit makes parallel
  runs wait behind them.
- **The graph's side.** The MCP framework turns the defect into a tool error with the text "Tool execution failed due to
  an internal server error." The graph maps every `isError` to `LakeRefused` (`apps/graph/src/kos_graph/lake.py`, in
  `call_raw`), so a server fault was logged `LAKE_FAILED reason=refused`, as if the app had refused a bad write.
- **Logs.** The cause went to the server's stdout through the framework's logger. The server's stderr, which is
  `logs/server.log` under the deployment's launch agent, did not carry it.

## What we build

### F1 · A list read uses one fixed SQL text per shape

- **The rule.** Every read of the rows whose column is in a list binds the list as one JSON text and uses one constant
  SQL text for its shape:

  `SELECT … FROM <table> WHERE "<column>" IN (SELECT value FROM json_each($ids))`

  `$ids` is `JSON.stringify` of the distinct values. JSON1 is in the build: the repository's LiveStore patch already
  uses `json_extract`, and the diagnosis ran `json_each` on the same wa-sqlite build. The query goes through
  `store.query({ query, bindValues, schema })`, the form `Read.ts` already uses for `linkedInPlace0Query`. Its rows
  are decoded with the table's own row schema, so booleans and every other column read as they do today.
- **The shapes.** There is one constant for each table and column pair below, and for each column selection where a
  read selects fewer columns.
- **`inParts` is removed.** Its 30,000-item chunking existed only because each item was one bound variable
  (`SQLITE_MAX_VARIABLE_NUMBER`). One JSON text is one variable, whatever the list's length. Distinct values are still
  asked once, and rows still come in no order.
- **Every list read, found by `grep -rn -e '"IN"' -e "'IN'" -e ' IN (' -e inParts` on `packages/` and
  `apps/server/src` (tests left out) on 2026-12-10.** All are in `packages/lake/src/Read.ts`:

  | Line | Function | Table and column |
  |---|---|---|
  | 162 | `withTypes` | `object_types."objectId"` |
  | 166 | `withTypes` | `texts.id` |
  | 187 | `findAll` | `objects.id` |
  | 312-315 | `folders` | `objects.id` |
  | 329 | `endsOf` | `relation_ends."relationId"` |
  | 506-509 | `thingTypes` | `objects.id`, selected columns |
  | 520-523 | `propertyNames` | `objects.id`, selected columns |
  | 546 | `allElementsOf` | `object_types."typeId"` |
  | 547 | `allElementsOf` | `objects.id` |

  `apps/server/src` has no list read of its own. It reaches these through the Lake's operations and `Reads`. In
  `SyncHistory.ts`, `SqlSchema.findAll` is a read of another database, not an `IN` list. The web app uses the same
  `packages/lake`, so it takes the fix too. Any new list read follows the rule.
- **Why the leak becomes bounded.** A prepare now happens only when a shape's SQL text is not in LiveStore's
  200-statement cache. The fixed set of shapes is a few tens of texts, far below 200, so after the first reads they stay
  prepared and are reused, whatever the length of the list. The leak of item 2 then no longer grows with the
  degree. What is left is a few hundred bytes for each uncached prepare elsewhere in LiveStore, a constant per write,
  which F3 removes upstream. AC-3 measures the total.

### F2 · A new link costs a fixed number of indexed reads

- **Today.** `linkEvents` needs two order keys for a new relation, one for each place. Each is the key after the last
  valid key among the values of that relation class on the object in the other place. It also gives fresh keys to
  values whose key counts as missing (an invalid key from another device; `Order.ts`, `docs/model.md` "Value order").
  It reads all of them through `read.siblings`.
- **The change.** The order key is found with indexed queries on derived columns of `relation_ends`:
  - **Three derived columns.** Each relation end gains `otherObjectId` (the object in the other place, whose values this
    end orders), `relationClassId` (the relation's class) and `orderValid` (1 when `isValidKey(order)`, else 0).
    - A relation's two objects and its class never change: its ID is made from them.
    - The materializer that inserts the ends (`Schema.ts`, the `INSERT INTO relation_ends` of a created relation) sets
      all three from the event.
    - The one that moves an end (the `UPDATE relation_ends SET "order"` of `RelationMoved`) sets `orderValid` again.
    - `isValidKey` runs in the materializer's code, where the bind values are made, not in SQL.
    - *[2026-12-10, after the reading, round 7]* **The conflict branch (R7-S2).** `setEnd` is `INSERT … ON CONFLICT (id) DO UPDATE SET "order" =
      iif(excluded.orderAt > orderAt, …)`. The same relation, created on two devices, takes that branch, so
      `orderValid` is set there under the same `iif`: `orderValid = iif(excluded.orderAt > orderAt,
      excluded.orderValid, orderValid)`. In `RelationMoved`'s `UPDATE`, it is set under the same `$at > orderAt`
      guard as `"order"`. `orderValid` thus always describes the `"order"` the row holds.
    - *[2026-12-10, after the reading, round 7]* **Only ASCII keys count as valid (R7-N1).** `orderValid` is 1 only when `isValidKey(order)` holds and
      every character of the key is ASCII. `fractional-indexing` accepts some keys with other characters, for
      example `a0é`, which another device could send. SQLite's `max()` compares UTF-8 bytes and JavaScript compares
      UTF-16 code units, and the two disagree beyond ASCII. Such a key is treated as missing and gets a fresh key, as
      an invalid one does today.
  - **One index:** `relation_ends_by_value_order` on (`otherObjectId`, `place`, `relationClassId`, `orderValid`,
    `"order"`).
  - **The last valid key:** `SELECT max("order") FROM relation_ends WHERE "otherObjectId" = $other AND place = $place AND
    "relationClassId" = $class AND "orderValid" = 1`. This is one indexed lookup. The keys it compares are ASCII
    (R7-N1 above), so SQLite's binary order equals the code-unit order of `lastValidKey`.
  - **The missing keys:** `SELECT "relationId" FROM relation_ends WHERE … AND "orderValid" = 0`, one indexed read that
    returns nothing in the usual case. They get fresh keys after the last valid key, in the order `byOrder` gives
    (by relation ID among missing keys), as today.
  - **Trash and pending keys.** Relations in the trash count, as they do in `siblings` today. The `pending` map of keys
    given earlier in the same commit is kept as it is.
- **The cost.** A new link costs `read.find` of the relation, then two indexed reads for each place: five reads, whatever
  the degree. No list of the far object's relations is loaded into the server. *[2026-12-10, after the reading, round 7]* Counted as `Read` calls,
  `linkEvents` makes 5. Counted as store queries, it makes 7, because `read.find` is 3: `objects`, then
  `withTypes`'s `object_types` and `texts`. `Values.add` also reads outside `linkEvents`, through `requireProperty`,
  `valueEvents`, `checkLink` and its final `require`, and none of those depends on the degree either.
- **What stays.**
  - `read.siblings` stays for the operations that place a value among the others on purpose: `Values.add` with
    `after`, `Values.replace` and `Relations.move`. They read the values on the object being edited, which the user
    orders, not the hub. With F1 they no longer leak. They are not changed here.
  - `recordKeys` stays.
  - The order the values show in, and the keys a new value gets, are those of today.
- **The state's tables are rebuilt once.** The new columns and index change the tables LiveStore derives from the
  eventlog. No event and no stored value changes. On the stand's Lake (98,139 objects) the rebuild takes a while at
  the first start of the new build, on the server and in each browser copy. `docs/deployment.md` gains that note.
  - *[2026-12-10, after the reading, round 7]* **How the rebuild happens (R7-N3).** It is LiveStore's naming of the state file, read in LiveStore
    0.5.0 as installed in the working copy:
    - the state database's file is named by a fingerprint of the state schema: `getStateDbBaseName` is
      `state${schema.state.sqlite.hash}` (`@livestore/common`, `schema/state/sqlite/persistence.ts:11`);
    - the fingerprint covers every table's columns and indexes (`db-schema/ast/fingerprint.ts:80-93`);
    - so the new schema opens a new, empty file, which LiveStore fills from the eventlog at boot, on Node and in
      the browser.
  - The replay tests ("rebuilds the same tables from the history alone") check the replay's result, not this trigger.
  - The question of the draft is answered: the rebuild happens.
  - *Note (kept from the draft's open question).* Had it not, the fallback would have been one fixed SQL query that
    joins the far object's ends to their relations' types and other ends. That keeps memory flat, but the time per
    link grows with the degree.
  - *[2026-12-10, after the reading, round 7]* **The earlier state file (R7-S4).** On Node, the earlier build's `state<hash>@6.db` stays on disk beside
    the new one, complete as of the update. A rollback to the earlier build would open it and read it as current,
    without every event written since. `docs/deployment.md`'s section "Update" says this:
    - delete that file once the new build has started and been checked (see "Check it before the other devices use
      it");
    - keep it until then, and keep room on disk for both files meanwhile.

    Its section "Going back" says that a rollback after that deletion rebuilds the earlier tables from the eventlog.

### F3 · The upstream leak is reported, not patched here

- **Not patched here.** `node_modules` is not patched, and no `pnpm install` is run. The lock file and `patches/` are not
  changed: this build may not change its dependencies. F1 and F2 alone bound the leak (above).
- **The report text.** It is kept with the session's notes, at the evidence kept outside the repository,
  as the text below. Filing it upstream is a public post, done only on the owner's word.

  > **`@livestore/wa-sqlite` 0.5.0: `statements()` never frees the SQL text it copies into the WASM heap.**
  > In `src/sqlite-api.js`, `statements(db, sql, options)` copies `sql` into a heap buffer (`pzHead`) and queues
  > `Module._sqlite3_free(pzHead)` in `onFinally`. The `finally` block that would run `onFinally` is commented out. So
  > each prepare leaks the UTF-8 text of its SQL, and the heap, capped at 2 GiB by `getHeapMax`, only grows.
  > - **Reproduction.** Open an in-memory database. Prepare, step and finalize distinct statements in a loop, for
  >   example `SELECT 1 WHERE 1 IN (?, ?, …)` with a growing number of placeholders, and read `_sqlite3_memory_used()`. The
  >   memory in use grows by about the text's length for each prepare. With texts of a few kilobytes it reaches `out of memory`
  >   after some thousands of prepares.
  > - **Effect.** With LiveStore's statement cache, every SQL text not seen before leaks once. Applications whose queries
  >   bind lists by placeholders leak in proportion to the list lengths they meet.
  > - **Suggested fix.** Run the queued `onFinally` once the statement loop ends. SQLite keeps its own copy of the
  >   text of a `prepare_v3` statement for `sqlite3_sql`, so the buffer can be freed after the last prepare; please
  >   confirm with a test.

### The graph reads a server fault as a fault, not a refusal

- **A new error.** `apps/graph/src/kos_graph/lake.py` `call_raw` raises `LakeServerFault` when a tool result has
  `isError` and its text is exactly the framework's "Tool execution failed due to an internal server error."
  - `LakeServerFault` is a new `LakeError` (exit 5), and not a `LakeRefused`. So none of the handlers that take a
    refusal as an answer (`emptied`, `registry`, `session`, `ledger_commands`) catch it.
  - Every other `isError` is still `LakeRefused`.
  - `LakeWriter._write` logs it as `LAKE_FAILED reason=server_fault error_class=LakeServerFault` (importance 10), never
    `refused`.
  - *[2026-12-10, after the reading, round 7]* **On a read too (R7-N2).** `call_raw` serves reads as well, so it raises the fault through `_failed(...)`,
    which logs `LAKE_FAILED reason=server_fault` once for a read or a write. `_write` does not log it a second time:
    it sees `logged`.
  - Other places catch `LakeRefused` too, beside the four above: `history.py` and `LakeWriter._write`. None of them
    catches `LakeServerFault`.
- **What the run does.** The command stops at that call. It does not go on to the next note or batch, as on
  `unreachable`.
  - The CLI's `GraphError` path ends it with exit 5, outcome `not_done` and `RUN_FAILED step=lake
    reason=server_fault`.
  - The batch being entered stays as SPEC-070 leaves an interrupted entry: the next run completes it (SPEC-070 AC-12).
    A `process --all` started again after the server is restarted takes up the rest.
  - The run's output line says `server_fault`. The person or agent restarts the server: the heap is the process's.
  - Nothing is retried within the run.
- **The record.** SPEC-070's table of `LAKE_FAILED` reasons is marked for `server_fault`.

### The server logs a store error where its log is read

- **The event.** When a Lake read or commit fails with an error from SQLite (`SqliteError`, or any defect whose cause is
  one), the server writes one JSON trace line to stderr, in the envelope of `pipelineTrace`
  (`apps/server/src/PipelineProcess.ts`):

  `LAKE_STORE_ERROR` (importance 10, function `lake`, block `mcp` or `route`), with these fields:
  - `tool`: the MCP tool, or the route;
  - `operation`: the Lake operation, such as `Values.add`, where known;
  - `error_class`;
  - `sqlite_code`: SQLite's result code, when the error carries one;
  - `sqlite_message`: SQLite's own message, such as `out of memory`;
  - `heap_mib`: the WASM heap, where the session exposes it;
  - `rss_mib`.

  It never holds SQL text, bound values, names or texts.
- **Where.** For MCP tools, through the error reporter the framework calls on an internal tool error (effect's
  `ErrorReporter`, which `McpServer` calls before it answers with the generic text), or a wrapper around each Lake tool
  handler, whichever the Implementer finds cleaner. For a commit that fails in its materializer, at the commit. The
  framework's generic answer to the client is unchanged. So `logs/server.log` holds the cause, and the client is told
  only that the server failed.

### Out of scope, named as follow-ups

- **Paging the values of `get_object`.** On a hub it returns every value: 1,384,540 characters at a degree of 4,471.
  This grows without bound for an agent too. It is a change of the tool's answer, for a specification of its own.
- **Moving status, time kind, precision, reference rule or Recorded on to texts.** This is not done: it would cost the
  typed vocabulary and a migration of written assertions, and it would still leave the property and date hubs.
- **Restarting a stand that is already exhausted.** That is an operator's step, not code.

## Acceptance criteria

### AC-1 · Every list read uses one fixed SQL text per shape, and its results are as before

- **Verified by:**
  - `grep -rn -e '"IN"' -e "'IN'" -e inParts packages/lake/src apps/server/src`, tests left out;
  - a Lake test that counts the distinct SQL texts the store prepares while `findAll`, `endsOf` and `allElementsOf` read
    lists of 1, 2, 3, 1,000, 30,001 and 100,000 IDs. The prepared texts are read where the test can count them: a
    counting wrapper around `store.query`, or the session's statement cache.
- **Passes when:**
  - the grep finds no list built by the query builder and no `inParts`;
  - the number of distinct SQL texts is the same after the 100,000-ID read as after the 1-ID read: one for each shape;
  - each read returns the same rows as the code before, a duplicated ID asked once included. The existing tests of
    `Read.ts`'s callers pass unchanged;
  - a 100,000-ID list is read in one statement with no error.
- **Trace:** none (reads).

### AC-2 · A new link costs five indexed reads, and gives the keys of today

- **Verified by:** Lake tests on invented data, on the real wa-sqlite build:
  - a counting wrapper around the store's reads while `Values.add` links a new value to an object of degree 10, and
    again at degree 10,000;
  - `EXPLAIN QUERY PLAN` of F2's two queries, as `Lake.test.ts` already checks other reads;
  - a hub where another device's events gave three relations keys that count as missing, then one new link;
  - *[2026-12-10, after the reading, round 7]* (R7-S2) one relation created by two `RelationCreated` events, as two devices would, the later with an invalid key
    (and, in a second case, with the non-ASCII key `a0é`), then one new link; and a `RelationMoved` with an older
    `at` than the end's `orderAt`, which must change neither `"order"` nor `orderValid`;
  - the existing order tests.
- **Passes when:**
  - *[2026-12-10, after the reading, round 7]* (R7-S1) `linkEvents` makes at most 5 `Read` calls and at most 7 store queries for one new link, at both
    degrees. `Values.add`'s total number of store queries is the same at degree 10 and at degree 10,000;
  - neither plan reads `relation_ends` or `object_types` from end to end: each uses `relation_ends_by_value_order`;
  - the three relations with missing keys get `RelationMoved` events with fresh keys after the last valid key, in the
    order today's code gives, and the new link's key follows them;
  - every other key a new link gets equals the key today's code gives on the same history;
  - "rebuilds the same tables from the history alone" passes, with the new columns equal to a fresh replay;
  - *[2026-12-10, after the reading, round 7]* in the two-device case, the row's `orderValid` is 0, the invalid or non-ASCII key gets a fresh key by a
    `RelationMoved` at the new link, and the older `RelationMoved` leaves the row as it was.
- **Trace:** none (reads and events).

### AC-3 · One object grows to 50,000 links with flat memory and flat time per link

- **Verified by:** a Lake test of its own, run on demand and not in the default `pnpm test` (its command is named in
  `docs/development.md`). On the real wa-sqlite build, on invented IDs, in one process, it adds 50,000 links
  from new objects to one object through `Values.add`, one commit each, as the graph does to a status. Every 1,000
  links it records:
  - *[2026-12-10, after the reading, round 7]* (R7-S3) SQLite's memory in use, `_sqlite3_memory_used()` of the wa-sqlite module. It counts every
    `sqlite3_malloc`, the leaked SQL text included, and does not grow in steps. The test reaches the module through
    the store's internals (`sqliteDbWrapper.db.metadata.vfs._module`), with no new dependency;
  - the WASM heap's length (`HEAPU8.length`), for the record only: Emscripten grows it in steps of up to 96 MiB, so
    it is not used for the bounds;
  - `process.memoryUsage().rss`;
  - the median time of one link.

  The test's Lake is in memory, so the rows it writes are in that memory too. The 4 KiB a link below allows for
  them.

  The same test is run once on the code before F1 and F2, for the record, and its result is kept in the task.
- **Passes when:**
  - there is no SQLite error;
  - **memory** *[2026-12-10, after the reading, round 7]*: `_sqlite3_memory_used()` grows by at most 4 KiB a link on average from link 10,000 to
    link 50,000. This is the rows themselves, which the Lake keeps. Its growth over links 40,001 to 50,000 is at most
    1.25 times its growth over links 10,001 to 20,000;
  - **time:** the median time of a link over the last 1,000 links is at most 1.5 times the median over links 1,001 to
    2,000, and at most 25 ms on the development machine;
  - the record of the earlier code shows the growth, or its `out of memory`, against which these bounds are read.
- **Trace:** none.

### AC-4 · A Lake written by the earlier build opens on the new one, with every value and order unchanged

- **Verified by:** a copy of an invented stand's Lake made by the earlier build. The copy of the stand's Lake kept by
  the diagnosis will do, since it is invented data. It is opened by the new build's server on its own port, after
  `get_object` of five objects (two hubs among them) and `list_objects` were read on the earlier build.
- **Passes when:**
  - the server starts and rebuilds its tables from the eventlog;
  - the same reads give the same values in the same order;
  - the rebuild's time is recorded for `docs/deployment.md`;
  - *[2026-12-10, after the reading, round 7]* (R7-S4) the data directory holds the new state file beside the earlier build's. The sizes of both are
    recorded. After the check, the earlier file is deleted as `docs/deployment.md`'s "Update" now says. The earlier
    build, started again on the same copy, rebuilds its tables from the eventlog and shows the events written by the
    new build. `docs/deployment.md`'s sections "Update" and "Going back" say this.
- **Trace:** the server's start lines.

### AC-5 · A server fault is told apart from a refusal, and the run stops honestly

- **Verified by:** the graph module's tests (`apps/graph/tests/`), with an injected MCP answer `isError` with the
  framework's internal-error text on a write, and with an app refusal's text. Also a server test, in which a Lake
  operation behind an MCP tool fails with an injected `SqliteError`.
- **Passes when:**
  - **The graph:**
    - the internal-error answer raises `LakeServerFault`, logs `LAKE_FAILED reason=server_fault`, and ends `process`
      with exit 5, outcome `not_done` and `RUN_FAILED step=lake reason=server_fault`;
    - the next note is not started;
    - none of the `LakeRefused` handlers takes it;
    - a refusal's text is still `refused`;
    - the next run completes the interrupted batch, as SPEC-070 AC-12 does.
  - **The server:**
    - the client gets the framework's generic text, unchanged;
    - stderr gets one `LAKE_STORE_ERROR` line with `tool`, `operation`, `error_class` and `sqlite_message`;
    - no SQL text, bound value, name or text is in it.
- **Trace:** `LAKE_FAILED`, `RUN_FAILED`, `LAKE_STORE_ERROR`.

### AC-6 · Nothing else changes: dependencies, events and the existing tests

- **Verified by:** `git diff --stat` of the change; `pnpm test` at the repository's root; the graph module's tests; the
  web app's type check and build.
- **Passes when:**
  - `pnpm-lock.yaml`, `patches/`, every `package.json` dependency and `node_modules` are unchanged;
  - no event schema (`docs/events.md`) and no MCP tool schema (`docs/mcp-schema.md`) changes;
  - every existing test passes;
  - the upstream report text is in the sandbox file named in F3.
- **Trace:** none.

### AC-7 · Live: a fresh stand takes the persona runs and the concept seed in one server lifetime, with no write failure

- **Verified by:** a Verifier, with real calls on invented data only. A fresh stand of the new build, its Lake marked
  test while empty, with the format-2 stored notes, so the 17 persona notes take no Enrich call. It is started once and
  not restarted. It takes:
  - the 4 graph runs of the 17 persona notes of SPEC-069 AC-32;
  - the concept seed of `apps/graph/scenarios/concept-release.md`, part 1, step 3.
- **Passes when:**
  - every run ends `done`, with 0 `LAKE_FAILED` and 0 `LAKE_STORE_ERROR` in the graph's log and in `logs/server.log`;
  - the five largest degrees, read from a copy of the state DB as in the diagnosis, are recorded;
  - the server's `rss_mib`, and its `heap_mib` where exposed, are stated before the first run and after the last;
  - writes on the largest hub take no longer at the end than at the start, by the `LAKE_WRITE` `ms` of its links: the
    median of the last 100 is at most 1.5 times the median of the first 100.
- **Spend:** the graph runs, about USD 0.02 each on the direct route, and the seed's Enrich and graph run, about USD
  0.02: below USD 0.15 in all.
- **Trace:** `LAKE_WRITE`, `NOTE_RUN_FINISHED`, the server's start lines.

## Scope of change

- **May change:**
  - `packages/lake/src/Read.ts`: F1's shapes; `inParts` removed;
  - `packages/lake/src/Schema.ts`: F2's three columns, their index and the two materializers;
  - `packages/lake/src/operations/internal/links.ts`: `linkEvents`'s keys;
  - `packages/lake/src/Order.ts`, only if `isValidKey` must be shared with the materializers;
  - the Lake's tests, and AC-3's test of its own;
  - `apps/server/src/Mcp.ts` or the layer that builds the MCP server, and the commit path, for `LAKE_STORE_ERROR`;
  - the server's tests;
  - `docs/development.md` (AC-3's command), `docs/deployment.md` (the rebuild at first start; *[round 7]* in "Update" and "Going back", the earlier state
    file) and `docs/architecture.md`
    (the rule that a list read uses one SQL text per shape, and the cost of a new link);
  - `apps/graph/src/kos_graph/lake.py` and `errors.py` (`LakeServerFault`), `apps/graph/tests/`, and `apps/graph/AGENTS.md`
    (the reason `server_fault`);
  - the sandbox file of F3.
- **Must not be touched:**
  - `node_modules`, `pnpm-lock.yaml`, `patches/` and the dependencies;
  - every event and its schema, and every MCP tool's schema and answers;
  - `docs/model.md`'s rules of order;
  - `read.siblings` and its callers other than `linkEvents`;
  - the graph's handling of every other Lake error.
- **Must keep working:** every existing test of `packages/lake`, `apps/server`, `apps/web` and `apps/graph`. That
  includes the tests that rebuild the tables from the history, the restart tests and the sync tests.

## Open questions

- *Answered 2026-12-10 (round 7 of the reading):* whether LiveStore 0.5 rebuilds its tables on a changed table
  definition. It does, through the fingerprint in the state file's name (F2). The fallback is kept as a note there.
- [non-blocking] **Filing the upstream report** is a public post, and is the owner's decision. *[2026-12-10]* The text
  is written to the sandbox file of F3.
- [non-blocking] **Paging of `get_object`** (out of scope above) is a follow-up for its own specification.

## Amendment of 2026-12-15: a folder watch outlives a store error and says so ([T-150](../../tasks/done/T-150-a-folder-watch-outlives-a-store-error-and-says-so.md))

**A correction first (dated 2026-12-15).** "The event" above says `LAKE_STORE_ERROR` has block `mcp` or `route`. The
code writes it with function `lake` and block `LAKE_STORE_ERROR` (the envelope's block is the event's name), with a
field `via` (`mcp`, `route` or `watch`) beside `tool` (`LakeStoreError.ts`, `pipelineTrace`); its tests assert that. The
code is right; read "block `mcp` or `route`" as "`via` `mcp`, `route` or `watch`".

**Why.** A trial on an invented stand (`chmod a-w` on one workspace's Lake store folder, then a file dropped into its
watched folder) showed the watch die on the first store error: one `LAKE_STORE_ERROR` line with `via` `watch` and
`tool` `folder_watch`, then nothing. Files dropped later were never seen, no line said the watch had ended, the
service's state of that folder kept `problem: null`, and adding the folder again answered 200 and did not start it.
Only a restart of the server found the files. The cause: `reportingStoreErrors` logs the store error and raises it
again as a defect (`LakeStoreError.ts`); the watch's loop catches and repeats only typed errors (`FolderWatch.ts`,
`watch`), so the defect ended the loop; the fiber the service forks (`FolderWatches.ts`, `start`) has nothing watching
its end, so it was neither logged nor recorded, and `add` returns early for any root in `running`.

**What changes** (in `apps/server/src/FolderWatch.ts`, `FolderWatches.ts` and their tests, and `docs/architecture.md`):

1. **A failed pass, whatever the cause, is a failed pass.** The watch's loop treats a defect of a pass (a store error
   included) as it treats a typed failure: it logs the sentence it logs today ("Folder watch made no pass over the
   watched folder <folder>: <reason> It changed nothing, and tries again in a minute."), reports the reason through
   `failed`, so the folder's `problem` says it, and tries again a minute later. The reason is fixed text: when the
   workspace's Lake store has stopped (`isStopped()` of the store), "The Lake store of this workspace has stopped; the
   server must be restarted."; otherwise "An error inside the server stopped the pass (<class>)." where <class> is the
   defect's `_tag`, else its `name`, else `unknown`. No message of the defect, no path but the folder's own, no file
   content. Interruption of the watch's own fiber (a watch stopped, the server ending) is not a failure: it ends the loop as
   today and reaches no handler (Effect skips recovery handlers of a fiber being interrupted). A cause that reaches the
   handler while the fiber is not being interrupted is a failed pass whatever it holds, an inner interruption included
   (class `interrupted`): it is logged, reported and retried like any other.
   **Log volume while a store is stopped:** the first failing commit writes one `LAKE_STORE_ERROR` (function `lake`,
   `via` `watch`, `tool` `folder_watch`); later passes fail at their first read of the folder list (`WatchedFolders.ts`, which is not wrapped and does not change),
   so each later minute writes only the watch's sentence, one per folder; a pass that sees a new file and reaches a
   commit before that read writes one more `LAKE_STORE_ERROR` (one per file dropped meanwhile, not per minute; seen in
   the live check). The sentence is a line of the server's Effect logger, which goes to standard output; the trace lines
   (`LAKE_STORE_ERROR`, `FOLDER_WATCH_ENDED`) go to standard error. A reader of standard error alone sees the store
   error, not the sentence: recorded as a finding, not changed here.
2. **A watch that ends on its own is logged and recorded.** The watch's fiber writes, from inside itself (so the trace
   carries its workspace), when it ends for any reason other than interruption: one JSON trace line in the envelope of
   `pipelineTrace`, `FOLDER_WATCH_ENDED` (function `FolderWatches`, block `FOLDER_WATCH_ENDED`, importance 10), with
   `folder_id`, `outcome` (`success` or `defect`) and `error_class` (the class as in 1, `-` for `success`), no path. The
   folder's state gains `ended: true` and `problem` "The watch of this folder stopped (<class>)." An ended watch stays
   in the service's list as `watched: true` with that problem, and `stop` removes it as it removes a live one.
   Invariant: an entry of `running` that is not ended has a fiber in the `FiberMap`.
3. **Adding a folder whose watch ended starts it again.** `add` of a folder whose entry is ended starts a new watch
   with `resumed: true` (it catches up on renames made while nothing watched), clears `ended` and the problem, and
   answers as today. A live watch is left as it is. An `add` that falls between a fiber's end and its `ended` mark
   starts nothing; the next `add` restarts it.

4. **A pass after a failed one offers its folder again.** The first pass that succeeds after a pass that died with a
   defect asks the pipeline for a partial reconciliation of that folder's current versions (`complete: false`, the
   offer `reoffer` makes: lookup, then submit or observe), so a version whose commit landed but whose pass died before its hand-off is offered without a restart. The offer runs
   beside the watch, as a child of its fiber (a stop interrupts it), and the watch does not wait for it: a slow or
   retried lookup never holds the folder's passes. The log of that reconciliation is the existing one; it does not say
   that every candidate was passed by. An offer that fails writes one trace line, `FOLDER_REOFFER_FAILED` (function
   `Pipeline`, importance 6) with `folder_id` and `error_class`, no path, and is not retried until the next pass after a
   defect.

No route or MCP tool reads the service's list of watches today, so `problem` and `ended` are seen in its unit tests and
in the log only; a person sees the log's sentence and `FOLDER_WATCH_ENDED`. The Lake store itself is not restarted: a
stopped store stays stopped until the server restarts (the owner's decision of 2026-12-11 defers the server's exit on a
stopped store, with a supervisor). With 1, the folder's passes fail every minute while the store is stopped, each
saying so, and the first pass after a restart finds every file dropped meanwhile, as before. Retrying a defect that is
a bug costs one pass and one sentence per minute per folder (about 1,440 lines a day) and may copy again the bytes of
the files a failing pass recorded; neither is a regression, since today the watch dies.

**Accepted when.**

1. Unit tests:
   - (a) a pass that dies with a defect (a store error from the Lake layer) is followed, one retry interval later, by
     another pass that sees a file added since; the folder's `problem` names the failure in the words of 1, and is `null` again after a pass succeeds; with the store's `isStopped` stubbed true as well,
     the problem is the stopped-store sentence; The test sets the test clock to the wall time first
     (`TestClock.setTime(Date.now())`), so the folder's real files are not ahead of the clock, or gives the watch a
     test-only retry interval whose default is one minute;
   - (c) a watch whose fiber ends with a defect outside the loop (a `FileSystem` whose `watch` throws on its first
     call, which happens in the watch's body before the loop's handler) is logged `FOLDER_WATCH_ENDED` with
     `outcome` `defect` and recorded `ended` with its problem; `add` of that folder then starts a new watch, which
     passes once; `stop` of an ended watch removes its entry;
      - (b) a guard: interruption of a watch (stop) is not reported as a failure, writes no `FOLDER_WATCH_ENDED` and
     starts no new pass; an inner interruption that reaches the loop's handler is a failed pass (`interrupted`), and the
     watch then records a file written after it;
   - (d) a pass whose commit of a new version succeeds and which then dies with a defect before the hand-off: the next
     pass, which succeeds, makes the pipeline offer that version (a partial reconciliation of the folder); a pass after a typed failure or after a successful pass asks for none (both asserted); a pass whose offer never
     ends is followed by the next pass on time; and a test of `Pipeline`'s own offer of a folder shows it registers that
     folder's current versions only (not a gone file, not another folder's) with `complete: false`.
   (a), (c) and (d) fail on the code before this amendment; (b) passes on it too.
2. Live, on the invented stand with no models (`lake-stop`), the trial's steps: stop the store of a non-default
   workspace with `chmod a-w` on its folder; drop a file into its watched folder; the log has `LAKE_STORE_ERROR` (`via` `watch`) and the watch's sentence (the first may name `CommitNotApplied` when
   the store's stop is not yet seen; the later ones carry the stopped-store reason); over the next two minutes drop two more
   files: each minute brings one more sentence for that folder (the watch is alive), no `FOLDER_WATCH_ENDED` appears,
   and the server's other workspace keeps working; restore the folder's permissions and restart the server through the stand's tool: every file dropped during the
   stop is handed over (`HANDOFF_ENQUEUED`) and the counts match the disk. No model is called. Part 4 needs a commit
   that lands and a pass that dies after it, with the store running; if the stand cannot produce that state, the check
   says so and test (d) covers it.

**Findings recorded, not fixed here** (T-150's task file keeps them):

- An upload answered 500 while the store is stopped leaves its bytes in the blob store with no file that names them.
- While a store is stopped, `POST /processing` answers its rows `unavailable` / `unexpected` while the pipeline still
  reads `ready`; saying that the store stopped belongs to the deferred work on the server's exit.

**Must not change.** The watch's pass (part 4 acts after a pass, not inside it), its debounce and its one-minute retry interval (a test-only override is
allowed), `LAKE_STORE_ERROR` and its fields, the routes and their answers, the web app, `WatchedFolders.ts`, the Lake.
`docs/architecture.md`, "Which folders are watched", gains one sentence: a watch outlives a failed pass, says why, and a
watch that ended is started again by adding its folder.

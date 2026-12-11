---
id: SPEC-094
title: A file in the trash gives no note, passage or bytes to any reader until it is restored
roadmap: R-05
status: ready
created: 2026-12-08
updated: 2026-12-08
---

## What we build

**The defect, seen live on 2026-12-08.** Five invented files were uploaded to an instance and then
moved to the app's trash over MCP `trash` (kept outside the repository, "Removal"). After that, `list_objects` showed none of them, `get_object` said
`trashed: true`, and search found none of their markers. But `read_note` and `processing`, called
with the trashed file IDs, still answered `found: true` and `ready`, and served the notes. So any
connected agent could still read the note of a file the owner had put in the trash. The owner asked
for the fix at the root.

**The rule.** A file in the trash keeps its object: `get_object` still shows it, marked
`trashed: true`, as the Lake does for every object. What was made of its bytes is not served while
it is in the trash: its bytes, its note, the note's passages and its processing state. One content
may be the current version of several files. So the rule for a content is:

- A content is **in the trash** when at least one file has it as its current version and every such
  file is in the trash.
- A content that a file outside the trash holds stays open, through that file and by its content ID.
- A content that no file holds now (an earlier version) is served by its content ID, as today.
- A file ID of a file in the trash finds nothing on any path. That includes a search filter, and it
  holds under both values of `versions`.

The code that says so is `file_trashed`. Restoring the file opens everything again: the same note,
the same state, the same passages. Nothing is made again.

**What the rule hides and does not hide.** The server's copy of the Lake knows each file's current
version only, not its history (see "The Lake's trash" below). Two cases follow from that, and the
rule accepts both:
- **Hidden more than needed.** A content that is the current version of a file in the trash, and
  an earlier version of a file outside it, is hidden by its content ID as well. The server cannot
  see the earlier holding.
- **Shown again.** A watched file in the trash whose bytes change gets a new current version. Its
  old content is then held by no file, so its note is served by content ID and searched under
  `all` again. See Questions 1 and 2.

**A folder in the trash does not put its files in the trash.** `Objects.trash` moves only the
object asked for, or a relation class with its two properties (`packages/lake/src/operations/
internal/trash.ts`, `trashGroup`). So the files of a trashed folder stay open on every path, as
they stay in `list_objects`.

### What was found in the code

The code read is the main copy's (`apps/` and `packages/lake/`), the code the owner's
instances run.

- **`read_note` and `processing` (`McpPipeline.ts`).** A file ID is resolved by `versionOfFile`
  (line 64). It checks that the object exists, is a file and has a version, and never looks at the
  trash. A content ID goes to `PipelineView.note` (line 419) with no look at the Lake at all.
  `processing` with `contentIds` groups `Queries.allFiles` (line 230), which includes files in the
  trash. `docs/mcp-schema.md` (line 81) documents this as intended: "files in the trash included".
- **`GET /notes/<content ID>` (`ProcessingRoutes.ts`, line 253).** This is the web Note panel's
  source (`apps/web/src/noteSource.ts`). It reads the pipeline view with no look at the Lake.
  The panel itself is shown only on an object page, and the page of an object in the trash is not
  shown (`Queries.individual`), so the panel cannot show it. The route still serves anyone who
  asks.
- **`read_file` (`ReadFile.ts`).** It resolves the file by `Reads.file`, which has no trash test,
  so it gives the bytes of a file in the trash.
- **Search (`Search.ts`).** This is the only place that already looks at the trash.
  - `desiredHolders` (line 606) leaves out files in the trash, and files gone from their folder,
    from the holders it sends to the search child.
  - The child (`apps/search/src/kos_search/store.py`, `allowed`, line 396) applies the holders only
    under `versions: "current"`. Under `versions: "all"` a content with no holders counts as an
    earlier version, so the note of a file in the trash is still searched (marked `current: false`).
    Its passages then still go into `answer`.
  - A `fileIds` filter under `all` reads `note_files` (`store.py`, lines 410–414). `put_holders`
    only ever adds to that table and never removes from it. So under `all`, the ID of a file in
    the trash still finds the contents other files hold now, and its own earlier versions.
  - `answer` with a `searchOperationId` reuses a cached search when the request is exactly the same
    and less than 15 minutes old (`answer.py`, `SearchCache`, `CACHE_SECONDS`). A search made
    before the trash can still feed a note in the trash into an answer.
  - A trash already reaches search at once. Every live query of the Lake depends on
    `lakeChanged`, which reads every Lake table and `total_changes()`
    (`packages/lake/src/LakeStore.ts`). The subscription to `Queries.allFiles` (line 700) therefore
    runs after a trash too, and makes the holders dirty, as the comment at line 476 says. The
    10-second look is only the fallback.
  - The mechanism is sound for `current`. It is reused here: the same split of holders serves every
    path, and the child learns which contents are in the trash.
- **The graph (`GraphRun.ts`, `apps/graph/src/kos_graph/extraction/`).**
  - "Update graph" runs `process --all`. `source.list_contents` lists files by `list_objects`, which
    leaves out the trash, so the run does not take a note held only by files in the trash.
  - `source.file_of` asks `processing` by content ID, and so can name a file in the trash as a
    note's source when a content is shared.
  - `process --content-id` and the inbox backfill read notes by content ID with no trash test.
  - All three read only through the server's MCP. The server rule therefore covers them, with no
    change to the graph module.
- **The pipeline store (`apps/mdfy-pipeline/src/memory_os/door_store.py`).** It keeps items and
  notes by content and holds no file ID, so it cannot know the trash. Only the server knows both the
  files and the contents. The pipeline is not changed: its note stays, so a restore costs nothing.
- **The Lake's trash.** `Objects.trash` and `Objects.restore` set and clear the object's mark
  (`docs/events.md`, `v1.ObjectTrashed`, `v1.ObjectRestored`). Trashing what is in the trash, or
  restoring what is not, commits nothing. The file's facts (version, folder, path) do not change. A
  watched folder keeps following a file in the trash (`Read.ts`, `filesIn`). The Lake's read model
  keeps only the current version of a file; earlier versions are only in the event history.

### One shared check (`apps/server/src/FileTrash.ts`, new)

Every path asks this one module, so that no two paths can disagree:

- `holdersByContent(store)`: one pass over `Queries.allFiles`. For each content that is some file's
  current version, it gives:
  - the files outside the trash (`open`), each with its `gone` flag;
  - the files in the trash (`trashed`).

  The trash is read with `Queries.object(id).trashed`. Content IDs not of the app's form are left
  out, as `desiredHolders` leaves them out today.
- `contentInTrash(store, contentId)`: true when the content's `open` is empty and its `trashed` is
  not.
- `fileInTrash(store, fileId)`: true when the object exists and is in the trash.
- `openFileIds(store, fileIds)`: splits a list of file IDs into those not in the trash (`kept`, in
  the order given) and those in the trash (`trashed`). `search` and `answer` use it for
  `filters.fileIds`.
- The code `file_trashed`, exported once.

Search's holders become this module's `open` files that are not gone. That is today's holder set,
now taken from the shared module.

**Cost.** The map is built once per change of the Lake, not once per call. It is built as a live
query read with `store.read`, which runs again only after the Lake changed (`LakeStore.ts`,
`live`). A call between two changes then costs one map lookup. That includes each page of
`read_note` read by the graph's `process --all`.

Built per call instead, the map would cost one pass over every file, with one `Queries.object`
each, per page. That would make a graph run take time proportional to notes × files.

### Each path, for a file or content in the trash

| Path | Asked with | Answer when in the trash | Today |
|---|---|---|---|
| MCP `read_note` | `fileId` of a file in the trash | `found: false`, `reason: "file_trashed"`, not an error. `contentId` is the file's current content, or null with no version | the note |
| MCP `read_note` | `contentId` in the trash | `found: false`, `reason: "file_trashed"` | the note |
| MCP `read_note` | `contentId` also held by a file outside the trash | the note, as today | the note |
| MCP `processing` | `fileIds` naming a file in the trash | not in `versions`; its ID is in a new list `inTrash` (shape below). The call is not refused | its version |
| MCP `processing` | `contentIds` | `versions` only for holders outside the trash; a content in the trash goes into `inTrash` | every holder, trash included |
| `GET /notes/<content ID>` | content in the trash | `404`, `{ "message": … }` saying the file is in the trash and can be restored | the note |
| MCP `read_file` | `id` of a file in the trash | refused (`isError: true`), naming the file as in the trash and saying `restore` brings it back | the bytes |
| MCP `search`, `POST /notes/search` | either `versions` | the content is not searched: no note, no passage | hidden only under `current` |
| MCP `search`, `POST /notes/search` | `filters.fileIds` holding a file in the trash, either `versions` | the server drops that ID from the filter before the child sees it, so it matches nothing; it is not refused. When every given ID is in the trash, the answer has no notes and the child is not asked (below) | under `all`, the ID still found its earlier versions and contents other files hold |
| MCP `answer`, `POST /notes/answer` | either `versions`, with or without `searchOperationId` | no passage of the content. `filters.fileIds` is reduced as for search. A cached search holding such a content is not reused: the answer searches again (`searchReused: false`) | passages under `all`, and from a reused search |
| Graph `process` (MCP client) | `--all`, `--content-id`, backfill | `--all` lists no such file (as today). By content ID, `read_note` answers `found: false`, and the run records the content as skipped (`no_note`, the module's existing reason) without a model call. `file_of` never names a file in the trash | by content ID it was read and extracted |

- **Unchanged.** The refusals that exist stay as they are, in the same order of checks. `read_note`
  and `processing` refuse an unknown ID and an object that is not a file. A trashed file is tested
  after those two and before `no_version`. A content ID no file holds still goes to `notHeld` in
  `processing`, and is still served by `read_note`.
- **The pipeline is not read.** For a file or content in the trash, `read_note` and
  `GET /notes` do not read the note from the pipeline view. `read_note` asks only
  `view.availability`, for the answer's `pipeline` field.
- **`inTrash` in `processing`'s answer.** It is a list of strings, always present and empty when
  nothing asked is in the trash. Its order is the file IDs' first, then the content IDs', each as
  asked, as `versions` is ordered. An ID asked twice is listed twice, as it is answered twice in
  `versions`. Its field description in `ProcessingAnswer`: "The IDs asked for that are left out
  because of the trash: a file ID of a file in the trash, or a content ID whose every holding file is
  in the trash. Nothing is said of them; restore the file to see them."
- **`filters.fileIds` in `search` and `answer`.** One shared step in `searchNotes` and `answerNotes`,
  using `openFileIds`, runs after today's refusals of unknown IDs and objects that are not files.
  - **Some IDs are in the trash.** The request goes to the child with only the IDs that are not.
  - **Every given ID is in the trash.** The child is not asked, so it is never sent an empty
    `file_ids` list, which it would read as no filter.
    - `search` answers `search` as the child's current state, `index` from `Search.progress`,
      `notes: []`, and no `engines`: the field is absent "when the module did not answer", as the
      schema already says.
    - `answer` answers `state: "no_passages"`, with no model call, `searchReused: false`, and its
      own operation as `searchOperationId`.
    - Neither calls a model, the reranker included.
  - **The cache.** Search and answer apply the same reduction before the child sees the request.
    A repeated request therefore still equals the cached one, as long as the trash marks have not
    changed between the two.
- **How soon each path follows a trash or a restore.**
  - `read_note`, `processing`, `GET /notes`, `read_file` and the `filters.fileIds` reduction read
    the Lake on each call, so they follow the commit at once.
  - Search and answer follow the child's mark, which lands within one holders send after the
    commit: one tick (`tickMs`, 100 ms) and one `PUT /v1/holders`. A search already running answers
    as it started.
  - The server does not also drop hits after the child answered. That would break the numbering
    of `rank` (1..N with no gap) and the rule of SPEC-068 that a smaller `limit` gives the top of a
    larger answer, to close a window of about 100 ms.
- **The words.** The descriptions of `processing`, `read_note`, `read_file`, `search` and `answer`,
  the MCP server's instructions in `Mcp.ts`, and `docs/mcp-schema.md` say the rule in one sentence
  each. The sentence "files in the trash included" goes.

### The search child (`apps/search`, interface `kos-search/1`)

- **`PUT /v1/holders`.** Each entry may carry `"in_trash": true`, and an absent field means false.
  The child keeps the mark per content in a table `in_trash` of its index.
  - The server sends the mark with the holders, and sends a content again when either its file list
    or its mark changed.
  - A full send (`sendAllHolders`) carries every mark, so a restarted server or child agree again.
- **The index.** An index made before this change opens without a rebuild: the table is created
  empty, and the next full send fills it. `_empty` keeps the marks, as it keeps the holders.
- **`allowed`.** A content marked in the trash is left out before ranking, under both values of
  `versions` and with any filter.
- **The answer's cache.** A cached search is not reused when any of its notes is now marked in the
  trash.
- **Notes stay in the index.** Notes are not removed from the index. A restore clears the mark and
  needs no new embedding.
- **The server and the child ship together.** The server sends the field only when it is true, so
  with no file in the trash the body is as today.

**When the mark is sent.** The existing subscription already makes the holders dirty on a trash or a
restore (see "What was found"). The mark rides the holders send that follows, and no new
subscription is added. AC-7 guards this.

### Build notes

- **`allowed` (`store.py`).** It returns `None`, meaning no narrowing, for `all` without filters.
  Add the mark test only when the `in_trash` table has rows. Otherwise every such search would turn
  into a full list of note IDs.
- **No rebuild.** Do not add `in_trash` to `_healthy`'s required tables, and do not raise
  `INDEX_VERSION`. Either one empties the index, against AC-6's "an old index". Create the table with
  `CREATE TABLE IF NOT EXISTS` when the index opens.
- **`put_holders` (`server.py`).** It checks that each entry's keys are exactly `content_id` and
  `file_ids`. Accept the optional `in_trash` there, as a boolean; any other key is still `400`.
- **`sentHolders` (`Search.ts`).** It forgets a content sent with an empty list. A content with the
  mark and no open holder must stay remembered with its mark, so that a restore sends it again
  without the mark. The comparison of what was sent covers the file list and the mark.
- **The cache test in `answer.py`.** It reads the marks of the cached answer's content IDs in one
  query.

### Restore

`restore` (MCP, or the app) clears the mark. The paths that read the Lake per call follow at once,
and search and answer within one holders send ("How soon each path follows"). Then every path
serves as before the trash:
- the same note content ID and epoch;
- the same `processing` state;
- the content back in search with its holders;
- `read_file` the bytes.

The trash and the restore start no pipeline work, no new epoch, no search re-indexing and no
model call.

### Log

Counts, codes and identifiers only. No name, path, query or text.
- Block names are at most 32 characters, and codes are at most 30 characters of the form
  `[A-Za-z][A-Za-z0-9_]*`.
- No reserved key is used (`timestamp`, `importance`, `function`, `block`, `source`,
  `child_timestamp`).
- Every new field is written by the server's own `pipelineTrace`. The search child's log and the
  graph's log are unchanged, so no new key passes through a relay, and the relay classifiers and
  their fixtures do not change.

| Function | Event | What is new |
|---|---|---|
| `McpPipeline` | `MCP_NOTE_ABSENT` (importance 9) | the reason `file_trashed`; keys as today: `operation_id`, `digest`, `file_id` (when asked by file), `reason`, `pipeline` |
| `McpPipeline` | `MCP_PROCESSING_READ` | the count `in_trash` |
| `ProcessingRoutes` | `NOTE_ABSENT` | `reason=file_trashed`, `status=404` |
| `ReadFile` | `MCP_FILE_REFUSED` (new, importance 9) | `file_id`, `reason=file_trashed` |
| `Search` | `HOLDERS_SENT` | the count `in_trash`: the contents of the batch sent with the mark |
| `McpSearch` | `MCP_SEARCH_READ` | the count `in_trash`: the file IDs dropped from `filters.fileIds` (0 when none). With every given ID dropped, `notes=0`, with `vectors` and `reranker` written as `-` |
| `McpAnswer` | `MCP_ANSWER_READ` | the count `in_trash`, as for search; with every given ID dropped, `state=no_passages` |

### Out of scope

- **The pipeline's work on a file in the trash.** The hand-off has no trash test: `Pipeline.ts`
  reads `Queries.allFiles`, and no `Pipeline*.ts` file tests `trashed`. A file trashed while it is
  processed, or a watched file in the trash whose bytes change, is still processed, and its note is
  then withheld. Question 1.
- **Earlier versions of a file in the trash.** They stay readable by content ID, because the
  server's copy of the Lake keeps no version history. Question 2.
- **What the graph already took from such a note.** This is the objects in the Lake, and the graph
  module's own store: extraction drafts kept by note content ID, and the inbox examples with quotes
  from notes that `inbox_show` on the graph's MCP returns. They stay. Question 3.
- **The web app's own byte route.** `GET /content/<content ID>` (`Content.ts`) is unchanged. This is
  an asymmetry, accepted here, and it is stated plainly:
  - After this change, `GET /notes` no longer serves the note of a content in the trash.
    `GET /content` still serves the same file's bytes to any caller that reaches the server from
    the owner's devices (`LocalOnly`), which is the same reach.
  - The reason for keeping it out is scope, not safety. It is the app's own route for a file's page
    and download, and no MCP tool or note reader uses it.
  - Question 4.
- **`POST /processing`**, the web column's state. It is unchanged: it carries no note text, and the
  web app asks it only for files it shows.
- A permanent delete or purge of notes, which the app does not offer.

## Acceptance criteria

### AC-1 · One check says whether a content or a file is in the trash

- **Verified by:** server unit tests of `FileTrash.ts` on an invented Lake (the server's test Lake,
  no network).
- **Passes when:** the Lake holds:
  - file A with content X, in the trash;
  - files B1 and B2 with content Y, only B1 in the trash;
  - file C with content Z, gone from its folder and not in the trash;
  - a file with no version, in the trash.

  Then:
  - `contentInTrash` is true for X and false for Y, Z and a content no file holds.
  - `fileInTrash` is true for A, B1 and the file with no version, false for B2 and C, and false
    for an unknown ID.
  - `holdersByContent` gives Y `open` = [B2] and `trashed` = [B1].
  - Search's holders from it equal today's `desiredHolders` on the same Lake: Y → [B2], X and Z
    absent.
- **Trace:** none.

### AC-2 · `read_note` serves no note of a file or content in the trash, and reads no note for it

- **Verified by:** `McpPipeline` tests with the invented Lake of AC-1 and a fake `PipelineView` that
  counts its `note` calls.
- **Passes when:**
  - `fileId` A, `fileId` B1 and `contentId` X each answer `isError: false`, `found: false`,
    `reason: "file_trashed"`, with no page text. The fake view's `note` is called 0 times for
    them.
  - `contentId` Y and `fileId` B2 answer the note (`found: true`).
  - A content no file holds answers its note, as today.
  - The file with no version in the trash answers `file_trashed`, not `no_version`.
  - An unknown ID and an object that is not a file are refused as today.
  - Restoring A in the test Lake makes `fileId` A answer the same note bytes and note content ID
    as before the trash.
- **Trace:** `MCP_NOTE_ABSENT reason=file_trashed` with `operation_id`. It also carries `digest`
  when a content is known, which is not so for the trashed file with no version, and `file_id` when
  asked by file. There is no `MCP_NOTE_READ` for those calls.

### AC-3 · `processing` leaves files in the trash out and names them in `inTrash`

- **Verified by:** `McpPipeline` tests on the same Lake.
- **Passes when:**
  - `fileIds` [A, B1, B2] answers one version (B2) and `inTrash` [A, B1], and is not refused.
  - `contentIds` [X, Y] answers one version (B2, Y) and `inTrash` [X].
  - `fileIds` [B1, A] with `contentIds` [X] answers `inTrash` [B1, A, X]: file IDs first, then
    content IDs, each as asked.
  - A call with nothing in the trash answers `inTrash: []`.
  - A content no file holds is in `notHeld`, as today.
  - The 200-version limit counts only versions answered.
  - An unknown file ID still refuses the whole call.
- **Trace:** `MCP_PROCESSING_READ` with `in_trash=2` and `in_trash=1` for the two calls.

### AC-4 · The web note route answers 404 for a content in the trash

- **Verified by:** `ProcessingRoutes` tests on the same Lake.
- **Passes when:**
  - `GET /notes/X` answers `404` with a message that says the file is in the trash, carries
    `Cache-Control: no-store` and `X-Operation-Id`, and does not read the view's note.
  - `GET /notes/Y` answers the note.
- **Trace:** `NOTE_ABSENT reason=file_trashed status=404`.

### AC-5 · `read_file` refuses a file in the trash

- **Verified by:** a server test of the `read_file` tool in `Mcp.test.ts`, where its tests are
  today, on the same Lake with invented blobs.
- **Passes when:**
  - `read_file` A and `read_file` B1 answer `isError: true`, with words that name the file as in
    the trash and point to `restore`, and no bytes.
  - `read_file` B2 answers the bytes.
  - After A is restored, `read_file` A answers the bytes.
- **Trace:** `MCP_FILE_REFUSED reason=file_trashed` with `file_id`.

### AC-6 · Search and answer leave out a content in the trash and a file ID in the trash, under both `versions`

- **Verified by:**
  - search child tests (`apps/search/tests`), with an invented index, no network and no model;
  - `Search` server tests with the fake child (`SearchFake.ts`), which keeps the marks it is sent
    beside its holders;
  - `McpSearch.test.ts` and `SearchRoutes.test.ts` (the answer), on the Lake of AC-1 with the fake
    child, whose recorded requests show what the child was sent.
- **Passes when:**
  - **In the child:**
    - With X marked `in_trash`, a query for X's marker answers no note of X under `current` and
      under `all`, and also with `filters.fileIds` [A] or `filters.contentIds` [X].
    - Y, held by B2, is found, with `fileIds` [B2].
    - An earlier version (no holders, no mark) is found under `all` only, as today.
  - **The file ID filter, on the server.**
    - `search` with `filters.fileIds` [B1, B2] under `all` sends the child `file_ids` [B2].
    - `search` with `filters.fileIds` [B1] under `all`, and the same under `current`, does not ask
      the child. Its answer has `notes: []`, no `engines`, and `search` and `index` as the server
      knows them. It is not refused.
    - The same holds with [A] and with [A, B1].
    - `answer` with `filters.fileIds` [B1] under `all` answers `no_passages`, without asking the
      child or calling a model.
  - **The answer's cache, with the exact request.** In the child:
    - A search is cached. Then X is marked, and `answer` repeats exactly that search's request
      (query, `limit`, `units_per_note`, `versions`, filters) with its `searchOperationId`, within
      the cache's 15 minutes, while X was among its notes. The answer is not reused: it carries
      `searchReused: false` and no passage of X.
    - **Control:** the same steps for a cached search whose notes hold no content in the trash give
      `searchReused: true`.
  - **An old index.** An index file made before the change opens with its notes, units and vectors
    kept: no rebuild, and the same counts in `GET /v1/status`.
  - **On the server.**
    - The holders body carries `"in_trash": true` for X only. A content not in the trash carries no
      such field.
    - A restore sends X again without the mark.
- **Trace:**
  - `HOLDERS_SENT` with `in_trash=1`, then `in_trash=0` after the restore;
  - `MCP_SEARCH_READ` with `in_trash=1` for [B1, B2], and with `in_trash=1 notes=0` for [B1];
  - `MCP_ANSWER_READ` with `in_trash=1 state=no_passages`.

### AC-7 · A trash or a restore reaches search without waiting for the 10-second look

- **Verified by:** a `Search` server test with `holdersMs` set to one hour and the test's clock.
- **Passes when:** trashing A in the test Lake leads to a holders send carrying X's mark within 10
  ticks, and restoring A to one without it. No note is sent again (`PUT /v1/notes`) and none is
  removed (`DELETE /v1/notes`) because of either.
- **Trace:** `HOLDERS_SENT`.

### AC-8 · The graph's run takes nothing of a note in the trash

- **Verified by:** a graph module test (tests only, `apps/graph/tests/`), with its fake MCP
  transport giving the server's answers of AC-2 and AC-3.
- **Passes when:**
  - `process --content-id X` records X as skipped `no_note` and makes 0 model requests.
  - `process --all` over a Lake whose only files are A, B1 and B2 plans only Y, and names B2, never
    B1, as its file. The test gives B1 an ID that sorts before B2's, so that `file_of`, which picks
    the smallest file ID, would name B1 if `processing` still listed it.
- **Trace:** the module's existing skip event for X; no extraction event for X.

### AC-9 · On the test stand, every path withholds the notes in the trash and serves them again after the restore

- **Verified by:** a Verifier on a local test stand (the main copy's
  code, synthetic layer), restarted from its launch entry after the build.
  - **Files.** Invented files of Dauren Alzhanov only:
    - `t94-alone.md`, with marker M1;
    - `t94-shared.md`, with marker M2, uploaded twice (B1, B2: two files, one content).

    Each marker is a unique made-up word.
  - **Upload.** By `POST /files`, as the web app's upload does.
  - **Tools.** Every check is made over MCP on the stand's `/mcp`, and over `GET /notes`.
  - **Spending.** The estimate is written down before the run: at most USD 0.06. That is two Harness
    descriptions on Flash at about USD 0.005 each, embeddings, a few reranks, and, when the stand's
    answer job is configured, the answer model's calls in step 2. There are at most two, at about
    USD 0.01 each: the control, and the answer that is not reused, which searches afresh and may
    find other notes by meaning. The run stops past USD 0.20.
  - **Not pressed.** The "Update graph" button: the stand's Lake may hold other notes, whose
    extraction would cost money. AC-8 covers the graph.
- **Passes when:**
  1. **Before the trash.** All three files are `ready` and final. The two note content IDs and
     epochs are recorded.
     - Search for M1 and for M2, each under `current` and under `all`, finds each note.
     - Two searches are kept, by their operation IDs and exact requests, both
       `{ query, limit: 8, unitsPerNote: 3, versions: "current" }` with no filters: S1 for M1 and
       S2 for M2.
     - Search for M2 with `filters.fileIds` [B1] under `all` finds Y.
  2. **After trashing A and B1** over MCP `trash`, within 15 seconds:
     - `read_note` A, B1 and content X answer `found: false`, `file_trashed`.
     - `read_note` B2 and content Y answer the note.
     - `processing` `fileIds` [A, B1, B2] answers B2 only, with `inTrash` [A, B1].
     - `processing` `contentIds` [X, Y] answers B2 only, with `inTrash` [X].
     - `GET /notes/X` is `404`.
     - `read_file` A is refused.
     - Search for M1 finds nothing under `current` and `all`. Search for M2 finds Y with
       `fileIds` [B2].
     - Search for M2 with `filters.fileIds` [B1] under `all` finds nothing.
     - **When the stand's answer job is configured,** within 15 minutes of step 1:
       - `answer` repeating S1's exact request with S1's `searchOperationId` gives
         `searchReused: false` and cites no passage of X.
       - **Control:** `answer` repeating S2's exact request with S2's `searchOperationId` gives
         `searchReused: true`, since S2 held no content in the trash.
     - When the answer job is not configured, this is said in the evidence.
  3. **After trashing B2**, within 15 seconds, Y is withheld on every path as X is.
  4. **After restoring A, B1 and B2** over MCP `restore`, within 15 seconds:
     - every path of step 1 answers as in step 1;
     - the note content IDs and epochs are the same as in step 1;
     - search finds M1 and M2 with the same `fileIds` as in step 1, and M2 with
       `filters.fileIds` [B1] under `all` finds Y again.
  5. **The logs.** From the first trash to the end, the server log holds:
     - no new pipeline epoch for X or Y;
     - no `NOTE_INDEXED` and no `NOTE_REMOVED` of the search child for their digests;
     - `MCP_NOTE_ABSENT reason=file_trashed`, `MCP_FILE_REFUSED`, `NOTE_ABSENT reason=file_trashed`,
       `HOLDERS_SENT` with `in_trash` and `MCP_SEARCH_READ` with `in_trash=1`, each at least once;
     - neither marker, in any line.
  6. **Cleaning up.** The three files are moved to the trash again at the end, and the evidence says
     so. The forbidden-strings check (the list kept outside the repository) over the evidence folder finds nothing.
- **Trace:** the events of AC-2 to AC-7, as in step 5.

## Scope of change

The build is made in the code (the main working copy), as for SPEC-092.

- **May change:**
  - `apps/server/src/FileTrash.ts` (new) and `FileTrash.test.ts` (new);
  - `apps/server/src/McpPipeline.ts`: `read_note` and `processing` (the check, `inTrash`, the
    descriptions), and `McpPipeline.test.ts`;
  - `apps/server/src/ProcessingRoutes.ts`: `GET /notes` only, which now also needs `LakeStore`,
    and `ProcessingRoutes.test.ts`. `main.ts` changes only if the route's layer needs the Lake
    provided there;
  - `apps/server/src/ReadFile.ts`: the trash refusal and its log line, with its test in
    `apps/server/src/Mcp.test.ts`;
  - `apps/server/src/Search.ts`: the holders from `FileTrash.ts`, the mark, and the comparison and
    memory of what was sent (`sentHolders`), and `HOLDERS_SENT`'s count; with `Search.test.ts`;
  - `apps/server/src/SearchFake.ts`: a map of the marks the fake child is sent, beside `holders`, so
    that a test reads the child's marks as it reads its holders;
  - `apps/server/src/McpSearch.ts` and `McpAnswer.ts`: the `filters.fileIds` reduction (one shared
    step through `openFileIds`), the answer without the child when every given ID is in the trash,
    the count `in_trash`, and the descriptions; with `McpSearch.test.ts` and `SearchRoutes.test.ts`;
  - `apps/server/src/Mcp.ts`: the server's instructions only;
  - `apps/search/src/kos_search/server.py` (`put_holders` takes `in_trash`);
  - `apps/search/src/kos_search/store.py` (the table, `put_holders`, `allowed`, `_empty`, the
    opening of an older index);
  - `apps/search/src/kos_search/answer.py` (the cache is not reused when it holds a content in the
    trash);
  - `apps/search/tests/`;
  - `apps/search/docs/child-interface.md` (`PUT /v1/holders`, `POST /v1/search`);
  - `apps/graph/tests/`: the AC-8 test, tests only;
  - `docs/mcp-schema.md`: `processing`, `read_note`, `read_file`, `search` and `answer`.
- **Must not change:**
  - `packages/lake/`: the trash and restore operations and every query;
  - `apps/mdfy-pipeline/src/`, among them `harness_*.py` and `door_steps.py`, which SPEC-093 is
    changing in another working copy. This spec needs neither;
  - `apps/graph/src/`;
  - `apps/web/`;
  - the MCP tools `trash`, `restore`, `get_object` and `list_objects`;
  - `POST /processing` and `GET /content`;
  - the relay classifiers (`searchFields`, the pipeline's and the graph's) and their fixtures;
  - the search child's notes, units, vectors and their indexing;
  - the pipeline's store.
- **Has to keep working:**
  - every existing refusal of `read_note`, `processing`, `read_file`, `search` and `answer`;
  - reading an earlier version by content ID;
  - search under `current` exactly as today for contents not in the trash;
  - the reconciliation of the search index at each start;
  - the graph's `process --all`;
  - an instance with no file in the trash, whose answers and holders bodies are byte for byte as
    today apart from `processing`'s new empty `inTrash`.
- **Size:**
  - server: about 190 source lines and 320 test lines;
  - search child: about 40 source lines and 90 test lines;
  - graph: about 40 test lines;
  - docs: about 30 lines.

## Open questions

- [non-blocking] **1. The pipeline still processes a file in the trash.** This happens to a file
  trashed during processing, and to a watched file in the trash whose bytes change. It spends model
  money on notes nobody can read. Recommended default: a follow-up specification. In it, the
  hand-off skips a version whose every file is in the trash, and a restore hands the version over
  if its note is missing. This specification stays as it is.
- [non-blocking] **2. Earlier versions of a file in the trash stay readable by content ID.** This
  includes a note that was just hidden: a watched file in the trash whose bytes change leaves its old
  content held by no file. That note is then served by content ID and searched under `all` again
  (Question 1 makes this happen). The reverse case is also accepted: a content that is the current
  version of a trashed file and an earlier version of an open one is hidden. Telling these apart
  needs each file's version history, which the server's copy of the Lake does not keep. Recommended
  default: keep this specification to current versions, and make a follow-up only if the owner
  wants earlier versions handled.
- [non-blocking] **3. What the graph already took from a note in the trash stays.** That is:
  - the objects and claims in the Lake;
  - the graph module's own store: extraction drafts kept by note content ID, and inbox examples
    with quotes from notes, which `inbox_show` on the graph's MCP server returns
    (`apps/graph/src/kos_graph/inbox/service.py`).

  Recommended default: leave them now. A later specification can decide whether trashing a source
  retracts or marks its claims, and hides its drafts and quotes.
- [non-blocking] **4. `GET /content/<content ID>` still serves a trashed file's bytes** to the
  owner's devices, while `GET /notes` stops serving its note. Recommended default: leave it in this
  specification. If the owner wants the trash to close the bytes in the browser route too, it is a
  one-check follow-up through `FileTrash.ts`.

### Verifier reading, 2026-12-08

Read once against the code on 2026-12-08: one blocking finding (V1, a trashed file ID in `filters.fileIds`
under `versions: "all"`) and twelve non-blocking ones (V2–V13). All are answered in the text, as the Architect's
correction below says; the finding lines are removed here as answered.

Architect's correction, 2026-12-08:
- V1 is answered by option (a). The server drops trashed IDs from `filters.fileIds`. When every given
  ID is in the trash, it answers without the child, and never sends an empty list. AC-6 and AC-9
  gain `fileIds [B1]` under `all`.
- V2 to V13 are worked into the text. V9's optional filtering of hits on the server is declined,
  for the reason given under "How soon each path follows".

### Verifier reading 2, 2026-12-08

The corrected lines read against the code again. Verdict: **ready, no blocking finding.** V1 is closed: the reduction
through `openFileIds` runs on the server before the child sees the request, and the case of every ID trashed never
sends an empty `file_ids` list (the child would read that as no filter, `apps/search/src/kos_search/store.py:410-419`).
The no-child answers fit today's schemas: `engines` is optional and documented "Absent when the module did not answer"
(`apps/server/src/McpSearch.ts:204-208`), `SearchApi.state` gives the search state (`Search.ts:126`), and
`no_passages` is one of `AnswerStates` (`McpAnswer.ts:79-82`). V2–V13 are worked in correctly; V9's decline (rank
numbering and SPEC-068's limit prefix, for a window of one holders send) is sound. Three non-blocking notes for the
Implementer, none of which changes a criterion:

- [non-blocking] **N1. Keep one live definition for the cost to hold.** `store.read` of a live query that nobody
  subscribes to makes the node and drops it again (LiveStore 0.5 `store.query`, `def` branch: `make`, then `deref`).
  The saving comes from the closure that `LakeStore.live` returns (`packages/lake/src/LakeStore.ts:192-208`), which
  holds the last result and compares `lakeChanged`. So `FileTrash.ts` calls `store.live` once when its layer is built,
  and reuses that definition; a definition made per call recomputes the whole map every call. Subscribing to it, as
  `Search.ts:700` does, keeps the node alive and is the simplest form.
- [non-blocking] **N2. Answer precedence when every file ID is in the trash.** Today the child refuses an answer that
  is not configured (`answer.py:541`) or over the day's cap before it searches. Answering `no_passages` without the
  child turns an unconfigured instance's refusal into a quiet empty answer. The default reading: check
  `search.answerStatus` (`Search.ts:133`, `:1065`) first and keep today's refusal when the job is not configured;
  answer `no_passages` only otherwise.
- [non-blocking] **N3. One sentence of the rule is wider than meant.** "A file ID of a file in the trash finds
  nothing on any path" (under "The rule") conflicts with `get_object`, `trash` and `restore`, which still take it.
  Read it as "on any path that serves what was made of its bytes", which the table already says.

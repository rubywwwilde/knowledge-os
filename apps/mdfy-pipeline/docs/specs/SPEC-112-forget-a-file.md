---
id: SPEC-112
title: Forget a file erases from this machine's stores what was made of its bytes that no other file holds, and cleans them; the Lake keeps the file's record
roadmap: R-05
status: ready
created: 2026-12-15
updated: 2026-12-15
---

## What we build

**Why.** A file deleted from its watched folder is only marked gone. Everything made of its bytes stays: the blob, the
pipeline's note, the search index's passages, words and vectors, and the graph's facts, drafts and quotes. A search with
`versions: "all"` still returns its text, and `read_note`, `GET /content` and the file's page still serve it (seen on a
test stand on 2026-12-15, the task's recon). The records ask for this: "Nothing is deleted for good" (`docs/model.md`,
Trash), "Nothing is deleted from it" (`docs/model.md`, blob store), and SPEC-094 leaves "a permanent delete or purge"
out. Nothing in the code erases a derived copy of a file.

The owner decided on 2026-12-15 (Q-067, "Add 'Forget file'"): "gone" stays what it is, and a separate, explicit,
irreversible action, confirmed by a person, erases what was made of the file's bytes that no other file holds, then
cleans the stores. The Lake's version history, which every device keeps, is a separate question for later. The product
session read that answer on the same day: this specification covers **only this machine's stores**, and anything that
changes the Lake, its sync protocol or the devices goes to the owner as an open question. The design is argued in
DEC-100.

**Example.** Dauren Alzhanov keeps `harbour-survey.md` in a watched folder. He edited it once, so it had two versions.
He deletes it from the folder, and the app marks it gone. He asks to forget it and confirms. A minute later, on this
machine, no search, `read_note`, `read_file`, answer or graph fact in an answer gives a word of its text, and the store
files no longer hold it. What stays is in the Lake, on this machine and on his phone: the file's object with its name
and the record of its two versions, and the objects the graph wrote from it, among them a source node named after the
file and Assertion objects with their quotes. `get_object` and the app still show those (Open question 1; the graph's
objects made only from the forgotten content go to the trash later, in T-139).

**Parts.** Each part can be built, reviewed and checked on its own. Their tasks: A1 T-130, A2 T-133, A3 T-134, A4 T-135,
A5 T-136, A6 T-137, B T-138; the graph's Lake objects go to the trash in T-139 (Q-068).

| Part | What | Criteria | Needs |
|---|---|---|---|
| A1 | the server: what may be forgotten, the plan, the record, every read path, nothing made again, the test route | AC-1, AC-2, AC-4, AC-5 | none |
| A2 | the server: the steps and their order against fakes of the modules' routes, the blob, the server's own records, resume, bytes held again, the Lake untouched | AC-3, AC-8, AC-10, AC-11 | A1 |
| A3 | the pipeline: its erase and clean routes | AC-6 | none |
| A4 | the search child: its erase and clean routes, and its relay fields | AC-7 | none |
| A5 | the graph module: its `forget` and `store clean` commands, and the `forget` job in the server's slot | AC-9 | none |
| A6 | the stand: the marker sweep over every store | AC-12 | A1 to A5 |
| B | the person's way in: the web action and confirm step, the request page, the MCP request, the app's words | AC-13 to AC-16 | A6 |

A1 to A6 are the erase on this machine. Until B, a person has no way to start a forget and an agent's MCP has none;
tests call the server's operation, and a stand calls a route that a test setting arms.

### Words used here

- **Forget a file**: the action. **A forgotten file**: a file it was done to.
- **Erase**: remove rows and files from a store. **Clean**: make the store's own files stop holding the removed bytes
  (below, "Cleaning"). A forget is finished only when both are done in every store.
- **Held by another file**: a content is some version, current or earlier, of a file that is not the one being
  forgotten and is not forgotten itself. A file in the trash, a file gone from its folder and an uploaded file all hold.
- **The record**: `forget.sqlite` in the workspace's data directory on this machine (below). It is the only place that
  says a file was forgotten. Nothing is written to the Lake.

### What can be forgotten

| The file | Forget |
|---|---|
| A watched file still in a folder the server watches now (not gone, or its path is hidden because it could not be read) | refused, `still_in_folder`. Its bytes are still in the folder: the next change of the file would make everything again, and the person still has the file |
| A watched file gone from its folder | allowed |
| A file of a folder the server no longer watches | allowed: nothing follows it any more |
| An uploaded file | allowed. Its bytes exist only in the blob store |
| Any of the allowed ones while in the trash | allowed. Forgetting does not change the trash mark |
| A forgotten file | nothing to do; the answer is its forget |
| An unknown ID, an object that is not a file | refused, `unknown_id`, `not_a_file` |

### Which contents a forget erases

A forget covers **every version of the file that this machine knows**, not only its current one: the earlier versions
are the same file's bytes. The server reads them from the copy of the Lake's history it already keeps (`sync.sqlite`,
the `v1.FileVersionStarted` events of the workspace's store). Only this server starts versions (`Files.record` and
`Files.newVersion`, from the folder watch and the upload route; the web app calls neither), so that copy knows them all;
nothing from another device is needed. The read model alone would not do: it keeps the current version only.

For each such content:

- **Erased** when no other file holds it.
- **Kept whole** when another file holds it: its blob, its note, its passages and the graph's facts from it stay, since
  they are that file's as well. The forgotten file loses only its own links to it: it stops being a holder, search's
  `note_files` row naming it goes, and no path reaches the content through the forgotten file's ID.

Examples, with invented files:

- `harbour-survey.md` had contents C1 and C2, and no other file ever had them: both are erased.
- `tide-log.md` was copied to `tide-log-copy.md`, and the copy was then edited. Forgetting `tide-log.md` keeps its
  content, because the copy's earlier version is the same bytes. Forgetting the copy as well then erases it.
- The same PDF was uploaded twice. Forgetting one upload keeps the content; forgetting the second then erases it, since a
  forgotten file holds nothing.
- An upload in the trash holds its content: a file in the trash can be restored.

The **plan** is the list of contents to erase and to keep, each kept one with its holders' IDs. It is computed when the
forget is started (and in Part B, when the person reads it and again at the confirm).

### What stays in the Lake

Nothing is written to the Lake, by the forget or by any of its steps. The file's object, its name, its types and values,
its placements and its version records stay, as the record that the file was. The graph's objects, links, values and
Assertion objects that it wrote into the Lake from an erased content stay too, the source node and the quote and text
values included; the graph's own store, which they came from, is erased (step 8). Another device keeps its own copy of
all of this and does not learn of the forget: it shows the file as before, as gone or as an upload, and its requests to
this server for the bytes or the note are answered as in the table below. All of this is Open question 1. The owner
answered its graph part on 2026-12-15 (Q-068): the graph's Lake objects made only from an erased content go to the
trash with existing operations, without a new sync event, in a task of its own (T-139) after part A. The rest stays
open.

### A forgotten content, and the paths

A content is **forgotten** on this machine when the record lists it as erased, or being erased, by a forget, and it has
not been **held again** since.

**Held again: one rule.** The moment the Lake's read model shows a file that is not forgotten with a forgotten content
as its current version, that content leaves the forget, whether the forget is running or finished. Only the server
records versions, through the folder watch and an upload, and the blob store has stored the bytes before the Lake
records the file (below, "Bytes that arrive again"). Then, in this order:
1. a step that is running for that content ends; no later step runs for it;
2. the record says `held_again` for it, with the time, and the in-memory view drops it from the forgotten set;
3. the next holders send carries it without the exclusion mark, so search shows it again once indexed;
4. the new file's version is handed to the pipeline as usual. A hand-off of a content while a forget step runs for it
   waits for that step to end, so step 4 can never erase the submission it just received. The pipeline makes the note
   again where step 4 erased it, and the index takes it from the feed.

Every path reads the record, checked after the existing refusals of an unknown ID and an object that is not a file, and
before the trash. The record is read in memory, kept up to date as forgets start, contents leave and forgets finish, so
a path pays one lookup.

| Path | Asked with | Answer (part) |
|---|---|---|
| MCP `read_note` | a forgotten file's `fileId`, or a forgotten content's `contentId` | `found: false`, `reason: "file_forgotten"`, no page; the pipeline is not read (A1) |
| MCP `read_note` | a kept content's `contentId` | the note, as today (A1) |
| MCP `processing` | a forgotten file's `fileIds`, or a forgotten content's `contentIds` | left out of `versions` and listed in a new list `forgotten`, as `inTrash` is listed (SPEC-094); not refused (A1) |
| `POST /processing` (the web app's Processing column) | the same | the same new list `forgotten`, with no version for it (A1). The file's page reads it in A1 |
| MCP `read_file` | a forgotten file's `id` | refused (`isError: true`), `file_forgotten`, even when its current content is kept by another file (A1) |
| `GET /notes/<content ID>` | a forgotten content | `410` with the reason `file_forgotten`; `Cache-Control: no-store` (A1) |
| `GET /content/<content ID>` | a forgotten content | `410` with the reason `file_forgotten`, never a missing-file error (A1) |
| MCP `search`, `answer`, `POST /notes/search`, `POST /notes/answer` | either `versions` | a forgotten content is not searched; a forgotten file's ID in `filters.fileIds` is dropped as a trashed file's is, and with every given ID dropped the child is not asked (SPEC-094's rule) (A1) |
| The inbox (its page and MCP tools) | examples | examples whose `content_id` is a forgotten content are left out until step 8 erases them (A1) |
| The graph's `process` | `--all`, `--content-id` | `read_note` answers `file_forgotten`, so the content is skipped (`no_note`) with no model call (A1; no graph change) |
| MCP `get_object`, `list_objects` | a forgotten file | the object as today (A1); `file.forgotten: true` with `forgottenAt`, from the record (B) |
| Web app, the file's page | a forgotten file | in A1: from `POST /processing`'s `forgotten`, no Content, Note or Download is offered and no error from a missing blob is shown; in B: the words that it was forgotten, when, and how many versions were erased and kept |
| Web app, the folder's table | a forgotten file's row | in A1: unchanged, so it still says "Gone from the watched folder. Its data is kept.", which is accepted until B; in B: "forgotten" with the date |
| Restore from the trash | a forgotten file in the trash | restores the object, which stays forgotten (A1) |

**Nothing makes an erased content again.** Every place that hands work on, or matches a file, reads the record too:

- **The hand-off.** The watch's hand-off, the upload's, and the reconciliation at each worker start (`Pipeline.ts`, which
  offers every current version of the watched folders and every upload) never offer a forgotten file's version or a
  forgotten content. Nothing is submitted whose blob is missing.
- **The search holders and the index's reconciliation.** A forgotten file is never a holder and never in a trash mark
  (an upload is never gone, so this needs the record). The index's reconciliation at each start finds no note of an
  erased content in the pipeline, so it adds none.
- **The folder watch.** A forgotten file never fits a file in the folder (`Reconcile.ts`, rules 1 to 4): bytes that come
  back to its last path, or anywhere in the folder, are a new file (and the content is held again). A forgotten file of
  a folder that is watched again, not gone in the Lake, fits nothing and so is marked gone by the watch's ordinary
  `MarkGone` before a new file is recorded at its path; `Files.record` at that path then finds no file there, since
  `filesAt` leaves out gone files.
- **The graph.** `process --all` lists objects with `list_objects`, which still lists the forgotten file; its
  `read_note` is refused, so nothing is extracted.

### The erase, store by store

The erase steps of forgets (1 to 8) run one forget at a time per workspace, each in the workspace's own stack
(SPEC-102); a forget waiting in its cleaning (step 9) does not hold the next one back. In this order:

| Step | Who erases | What is erased, for each erased content C (and for the forgotten file F) |
|---|---|---|
| 1. Record | server | the forget's row in the record, with the plan. From here every path answers as in the table above |
| 2. Withhold in search | server, search child | C is sent to the child with the exclusion mark the trash uses (SPEC-094), so it is left out under both `versions` and from the answer cache until step 5; F stops being a holder |
| 3. Hand-off | server | the server's queue (intake, observations) and the view's memory drop C's digests; each kept content that F held is submitted again with the names of its remaining holders (SPEC-113), so F's name leaves the pipeline's list |
| 4. Pipeline | pipeline, `POST /v1/items/forget` (below) | first the pipeline's own in-memory work for the digest: its queued submissions and restarts are dropped, and a submission being hashed (`taking`) or a unit running for the item ends first (below); then the item's rows in `items` (note and `previous_note` included), `events`, `attempts`, `speech_checkpoints`, `fragment_metadata` and the file names SPEC-113 keeps; the Docling receipts and assets of the digest; the Harness diagnostics folders of the item (`diagnostics/harness/<item>-<epoch>/`); any other file the instance keeps by the digest or the item |
| 5. Search | search child, `POST /v1/forget` (below); `DELETE /v1/notes/{contentId}` keeps its meaning for the reconciliation | C's rows in `notes`, `units`, `cards`, `docs`, `words`, `vectors`, `note_terms`, `holders`, `note_files` and `in_trash`; for each kept content K, the rows of `holders` and `note_files` that name F; every cached answer (the cache is emptied: a forget is rare) |
| 6. Blob | server | the blob of C, removed only when C has not been held again (below, "Bytes that arrive again") |
| 7. Server records | server | F's row in `upload-names.sqlite`; rows of `watched-files.sqlite` with C's hash or F's last path (a new file at that path then loses its cache row too and is read once more, which is harmless); anything the server keeps in memory by C or F |
| 8. Graph | graph module, `kos-graph forget` (below), as a third job in the slot of `process` and `apply` (`GraphRun.ts`), started when the slot is free | in `graph.sqlite` only, nothing in the Lake; what is erased and what is rewritten is in "The graph's store" below. The search child's join of graph facts reads this store, so it stops finding C's facts |
| 9. Clean | each module, for each store its step erased in | the cleaning below. When the next forget is waiting, the stores it will erase in are cleaned once, after its own erase: a forget is finished when the cleaning that followed its erase is done, and a queued forget may share it |
| 10. Finish | server | the record says finished, with the counts of each step |

A step that finds nothing to erase is done with count 0. A store that does not exist in the workspace (no graph set up,
no search index) is done as `absent`. Every step skips a content that is held again (above).

**The pipeline's work in hand (step 4).** The pipeline keeps work in memory that it has not taken in yet: the queue of
submissions and restarts, and the submission it is hashing (`door.py`, `queue`, `submissions`, `restarts`, `taking`).
The erase drops the queued ones and the restarts of the digest, so nothing is taken in again from the blob before step 6
removes it. A drop removes the entry from every place that tracks it: `queue`, `submissions`, `receipted_submissions`,
`restarts`, and its count in `pending_digests`. The worker reads the head of the queue under the lock, lets go of the
lock for its `pre_take` hook, and today takes the lock again and calls `popleft()` without looking (`door.py`, the
worker loop and `_take`). A drop in that gap would make `popleft()` remove another entry. So `_take` takes the head only
when it is still the same entry it read; otherwise it takes nothing and the loop reads the head again. For a submission
being hashed or a unit running for the item, the erase answers `item_busy` and the server asks again. A running unit is
asked to end: the unit's existing cancellation check (today it answers only "the service is stopping") also answers yes
for a digest being erased, so it ends as a stop does, its start is not counted as an attempt, and its Harness containers
and volumes end with the call (SPEC-109). A reader that does not look at the check between its own steps (a Docling or
Whisper worker in its subprocess, for example) runs to its own limit, at most the unit's time limit (1,200 s for a
conversion, 1,800 s for a description), and the step waits that long.

**Event numbers (step 4).** `events.seq` is an `INTEGER PRIMARY KEY` without `AUTOINCREMENT`, and the feed's head is
`MAX(seq)` (`door_store.py`). Erasing the newest events would let the next event take a freed number and move the head
back, which the server's follower reads as a new store (`Search.ts`, "A position that went back"). So the store keeps a
high-water mark: a column `high_water` in the one row of `publication_stream`, raised to the highest number erased; a
new event takes the next number above both the table's highest and the mark, and the head is the larger of the two.
This is schema version 11 of `door.sqlite3` (9 is a parallel line's, 10 SPEC-113's: the migrations run in the order
the changes are merged), with its migration (logged `MIGRATION_STARTED` and `MIGRATION_FINISHED`, run
by `memory-os migrate` as the others).

### The graph's store (step 8)

Rows of the graph's store hold C's text in three ways, and each is decided:

1. **Rows that only C made.** Erased: `asrt_batches` of C; the `asrt_assertions` made only by C's batches, with their
   `asrt_made_by`, `asrt_status_changes` and `asrt_contradictions` rows; `run_runs` of C (`source_content_id`) with
   their `run_writes`, `draft_drafts`, `draft_items`, `draft_blocks`, `draft_calls`, `draft_stage_blocks` and
   `run_harness_attempts` rows; `idx_contents` and `idx_renderings` of C; `inbox_proposals`, `inbox_instances` and
   `reg_coverage` of C.
2. **Rows that C and another content share.** An assertion is written once, with the `quote`, `as_written`, `unit`,
   `byte_range`, `content_id`, `file` and `note_epoch` of the batch that first made it; later batches only add
   `asrt_made_by` rows (`store.py`, `insert_assertion` and `made_by`; `enter.py`). When the first was C's, the row is
   rewritten to the earliest remaining batch: `content_id`, `file` and `note_epoch` from that batch's row, and `quote`,
   `as_written`, `unit` and `byte_range` from that batch's own claim with the same key in its stored batch
   (`run_writes.batch_json`), or null when it is not found there. The assertion's key, `value` and status stay: the
   other content asserts the same thing. The same holds for any other row that keeps the first source's text.
3. **Names and forms.**
   - A name or alias form (`idx_keys`) recorded by a run of C is erased, unless a remaining run recorded the same form.
   - An object (`idx_objects`, with its `idx_keys`, `idx_pairs` and `asrt_refs`) that no remaining assertion, draft item
     or form names is erased, unless it is the owner's (`owner = 1`, such as the owner's own person,
     `extraction/index.py`): an owner's object stays with its name, as a decided inbox entry does, and loses only the
     alias forms that only C's runs gave. An object that survives and whose `name` came from a run of C takes a form a
     remaining run recorded, and its `given_key` is computed again from that name; a name another content's runs also
     recorded is that content's text too, and stays.
   - An inbox entry (`inbox_entries`, with its `inbox_forms`) that only C's drafts proposed, and that nobody decided, is
     erased. One that other contents also proposed loses the forms only C's runs gave. When its name came from C's run
     (its `created_run`), it takes a remaining form as its name, its `normalised`, `latin_key` and `stem_key` are
     computed again from that name with the module's own key function (`proposal_keys`, as migration step 0004 does),
     and its `definition` and `suggested_json`, which C's draft wrote, are cleared (no proposal row keeps another
     content's definition). An entry the owner already decided (accepted, merged, applied, rejected) is the owner's, and
     stays with its words; its `inbox_decisions` stay.
   - `asrt_emptied` and `asrt_retypes` rows hold identifiers only. They are erased with the object they are about, and
     kept for an object that survives or is in the trash, so `emptied restore` and `retype undo` keep working.

So after step 8, the graph's store holds no text that only C held; text that a kept content also holds stays, because it
is that content's.

### Cleaning (step 9)

An SQLite delete leaves the removed bytes in the file's free pages and in the `-wal` file, and an FTS5 delete leaves the
old terms in the index's older segments. Each store that had rows erased is cleaned by the process that owns it, in this
order:

1. The erase ran with `PRAGMA secure_delete = ON` on its connection. In the search index it also ran with FTS5's own
   `secure-delete` option on (`INSERT INTO words(words, rank) VALUES ('secure-delete', 1)` before the delete, and `0`
   after it, since the option is kept in the table's configuration and slows every later delete). Without it, an FTS5
   delete leaves the row's terms in the index's live segments until a merge, where `secure_delete` does not reach them.
   The option needs SQLite 3.42 or later; the search child's locked Python has 3.50.4.
2. `PRAGMA wal_checkpoint(TRUNCATE)` (WAL stores): the zeroed pages reach the main file and the `-wal` is emptied, with
   no free disk room needed. From here the erased rows' own bytes, their full-text terms included, are gone from both
   files.
3. In the search index, `INSERT INTO words(words) VALUES ('optimize')` merges the full-text index into one segment, so
   that no older segment keeps terms from before the erase. It writes a new segment and can fail for lack of room, like
   `VACUUM` (below).
4. `VACUUM` rewrites the file with only what is still there. It is needed beyond `secure_delete`: copies of a note left
   by earlier updates (a note rewritten at each epoch, `previous_note`) sit in free space that no erase reaches.
5. `PRAGMA wal_checkpoint(TRUNCATE)` again (WAL stores).

Stores and owners: `door.sqlite3` (pipeline, rollback journal: items 2 and 5 do not apply), `index.sqlite3` (search
child, WAL), `graph.sqlite` (graph module, WAL), `upload-names.sqlite` and `watched-files.sqlite` (server).
`forget.sqlite` holds no text.

**Readers.** A checkpoint cannot finish while a reader holds an older snapshot; the search child opens `graph.sqlite`
read-only for each answer (`apps/search/src/kos_search/graph.py`). A checkpoint that comes back busy is reported
`checkpoint_busy` and tried again after 1 s, doubling up to 5 min.

**Cost.** A `VACUUM` rewrites the whole file: about the time and the free disk room of one copy of it. While it runs,
writes to that store wait; reads go on in a WAL store and wait in the pipeline's store. The stand measures the durations
(AC-12).

**No room.** When an `optimize` or a `VACUUM` fails for lack of disk room, the forget stays in `cleaning` with
`no_room`, and the server tries again every hour and at each start. Items 1 and 2 have already removed the erased rows'
own bytes and terms; what stays until a later try is older copies left by earlier updates.

### The modules' new interfaces

- **Pipeline** (A3), on its HTTP door, with the bearer token as every route. Both routes are added to `_ROUTES`
  (`door_http.py`) and not to `_READ_ONLY`:
  - `POST /v1/items/forget` with `{"sha256": [1 to 200 raw digests]}` answers `200`,
    `{"items": [{"sha256", "outcome": "done" | "item_busy", "rows": {table: count}, "files": count,
    "dropped": count}]}` in the order asked. An unknown digest is `done` with counts 0. Calling again is safe. A body of
    another shape is `400` `usage`, as the other routes answer.
  - `POST /v1/store/clean` with `{}` answers `200`,
    `{"outcome": "done" | "no_room" | "busy", "bytes_before", "bytes_after", "seconds"}`.
- **Search child** (A4), interface `kos-search/1`, documented in `apps/search/docs/child-interface.md`:
  - `POST /v1/forget` with `{"content_ids": [...], "file_ids": [...]}` (the contents to erase, and the forgotten file
    whose rows of kept contents go) answers `{"notes": [{"content_id", "outcome": "removed" | "absent",
    "rows": {table: count}}], "file_rows": count, "cache_cleared": true}`. Calling again is safe.
  - `POST /v1/clean` with `{}` answers as the pipeline's clean, with `checkpoint_busy` as a further outcome; an
    `optimize` that fails for lack of room is `no_room`. The erase sets FTS5's `secure-delete` option on `words` for its
    own deletes and sets it back to `0` before it answers, also when it fails.
- **Graph module** (A5), on its command line, which `GraphRun.ts` runs as it runs `process`. The module has one table of
  exit codes for every command (`apps/graph/AGENTS.md`, "Exit codes"), and the new commands keep its meanings:
  - `kos-graph forget --content-id <id> [--content-id <id> …]` writes one JSON line on stdout,
    `{"outcome": "done", "contents": [{"content_id", "rows", "rewritten", "objects"}]}`, and exits 0 when done; 2 for
    misuse; 3 when the store is in use (its lock, as today); 5 when it failed (an unreadable or unwritable store, an
    error nobody foresaw), with `{"outcome": "failed", "reason"}`. It never exits 1, which means "done, with refused
    claims". Calling again is safe.
  - `kos-graph store clean` writes `{"outcome": "done" | "no_room" | "checkpoint_busy" | "failed", "bytes_before",
    "bytes_after", "seconds"}` (sizes and seconds absent when it did not run) and exits 0 for `done`; 9 for `no_room`;
    10 for `checkpoint_busy`; 3 when the store is in use; 5 when it failed (an unreadable store included).
  - Two rows are added to the module's table: 9, "the store could not be cleaned: no room on the disk"; 10, "the store
    could not be cleaned: a reader holds the store" (owner SPEC-112).
  - `GraphRun.ts` maps them for its `forget` and `clean` jobs: 0 is `done`; 3 is `graph_busy`; 9 is `no_room`; 10 is
    `checkpoint_busy`; 5 and every other code is `failed` with the line's reason, or `exited`. Only 0 moves the forget
    past step 8 or the graph's part of step 9; every other outcome is a `waiting` with that reason, tried again.

### When a step fails or the service stops

- Every step can run again and gives the same end: erasing what is already gone counts 0.
- A step whose module is not running, is busy, or fails waits and runs again after 1 s, doubling up to 5 min, for as
  long as the server runs. The record shows the step and the reason code (`pipeline_down`, `search_down`, `graph_busy`,
  `item_busy`, `checkpoint_busy`, `no_room`, …).
- After a stop or crash of the server, the next start resumes every forget the record does not show finished, from the
  first step not done.
- Nothing is served meanwhile: from step 1 every path answers as in the table. A search child that restarts gets the
  exclusion marks in the full holders send before the server forwards it any search or answer.

### Bytes that arrive again

The same bytes can come back: Dauren copies the file into a watched folder again, or uploads it. Either way the content
is held again (the rule above).

- After the forget, they are a new file with that content. The blob store writes the blob again; the note and the rest
  are made again, as for any new file, at the cost of a first processing.
- During the forget, the steps not yet run leave the content alone, and step 6 does not remove its blob. The blob store
  never removes a blob that a file being recorded is about to name: an add of a digest that a forget is erasing waits
  for the forget's blob step and then stores its own copy, and a digest stays protected from its add until the Lake
  records the file.

### Starting a forget before Part B

- **The operation.** A server service, `Forget`, with one call that takes a file ID, checks "What can be forgotten",
  computes the plan, writes step 1 and runs the steps in the background; and one that reads a forget's state and
  counts. Tests call it directly.
- **The stand's route.** A test setting, `KOS_FORGET_TEST_ROUTE=1`, arms two routes on the server's HTTP port behind
  `LocalOnly`: one that starts a forget for a file ID, one that reads its state. Without the setting they answer `404`,
  as any unknown route. It is a test setting, as `MEMORY_OS_FAULT` is for the pipeline:
  - the server arms the routes only when the workspace's models file has layer `synthetic`, and otherwise logs
    `FORGET_TEST_ROUTE_REFUSED reason=layer_not_synthetic` and leaves them off; armed, it logs
    `FORGET_TEST_ROUTE_ARMED` at importance 10;
  - the accident this covers: the setting left on an instance with the owner's or a customer's files, where any program
    on the machine, an agent with a shell among them (`LocalOnly` lets a caller with no `Origin` through), could forget
    a real file;
  - the routes are not MCP tools, and no part before B adds an MCP tool: an agent's MCP cannot reach a forget.
- Part B replaces neither: its routes and tool file a request that a person confirms, and then call the same operation.

### Part B: who asks and who confirms

A forget runs only after a person confirms it in the web app. There are two ways to ask, and they meet in one request:

1. **The web app.** The file's page offers "Forget file" for a file that can be forgotten. For a watched file still in
   its folder the action is shown unavailable, with the reason in words. Choosing it opens the confirm step.
2. **An agent, over MCP.** A tool `forget_file { fileId }` files a request and erases nothing. It answers the request's
   ID, its state, when it expires, the plan's counts (versions, contents to erase, contents kept) and the web app's page
   where the person decides (`/forget/<request ID>`). A second call for the same file answers the same open request;
   after the forget it answers the finished forget. Refusals (`isError: true`): `unknown_id`, `not_a_file`,
   `still_in_folder`, `too_many_requests` (more than 20 open requests in the workspace). Its description says that
   nothing is erased by the call, that a person confirms or declines in the app, and that the agent should tell the
   person where. Annotations: not read-only, not destructive (the call erases nothing), idempotent, closed world.

**No MCP tool confirms, declines or cancels a request**, and the server does not ask by MCP elicitation: an agent's
client can answer an elicitation by program, so the server could not tell that a person answered (DEC-100).

**The confirm step** (on the file's page, and on the request page, which is reachable for a file in the trash too):
names the file and, for an agent's request, that an agent asked and when; says what will be erased (the bytes of N
versions, their notes, their passages in search, the graph's facts and drafts on this machine); names the files that
keep any content, read from the device's Lake by the IDs the plan gives; says that this cannot be undone, and that the
file's name, the record of its versions and the graph's objects stay in the Lake on every device (the graph's objects
until T-139 moves them to the trash); has "Forget forever" and "Decline" or "Cancel". The page then shows the progress:
erasing, waiting for a part of the app that is not running (named in words), cleaning, forgotten.

**The plan's digest.** The server gives the plan a digest over the file ID and the sorted lists of contents to erase and
to keep. The confirm carries it; when the plan computed again at the confirm differs, the confirm is refused
`plan_changed` and the page shows the new plan. A request expires 24 hours after it was filed; a confirm of an expired,
declined or finished request is refused with that state.

**Routes** (the web app's, behind `LocalOnly`): file a request, read a request with its fresh plan, confirm with the
digest, decline. Their answers carry IDs, counts, states and codes, never a name or a path; the page takes names from its
own Lake. Since the Lake carries no mark, the app learns that a file is forgotten from the server (`get_object`'s new
field over MCP, `POST /processing`'s `forgotten`, and the request routes).

**What these protections cover.**
- An agent that decides by itself to forget a file, or is misled by text in a note or a page, and reaches the app only
  through MCP, can only file a request that a person reads in the app.
- The digest covers what is erased changing between what the person read and the confirm.
- The refusal of a file still in its folder covers forgetting what the watch would make again at the next change.
- The expiry and the limit cover a request confirmed by habit long after it was filed, and a flood of requests.
- They do not cover a program on the owner's devices that calls the app's routes or drives the person's browser. That
  includes **a coding agent with a shell on that machine**: it can read a request's digest and call the confirm route,
  since `LocalOnly` lets a caller with no `Origin` through. The server has no authentication yet. The owner accepted
  this limit on 2026-12-15 (Q-068): B is built as written, the request page's help names the limit in words, and the
  confirmation is tied to a person once the app has sign-in.

### The record and the log

**The record.** `forget.sqlite` in the workspace's data directory: per forget its ID, the file ID, who started it
(`test`, and in Part B `app` or `agent`), when it was started (in B: filed, confirmed, declined, expired) and finished,
the plan (and in B its digest), the erased and kept content IDs, each content held again with its time, and per step its
state, counts, reason code and times. No name, path or text. Rows are never removed: this is how a later reader on this
machine knows why a version's bytes are missing. A content ID is the SHA-256 of the bytes; it names them without holding
them. The record is local: a copy of the data directory to another machine carries it, and nothing else does.

**The log.** Identifiers, counts, codes and times only, never text, a name, a path or a query, as every log of the app.
Block names at most 32 characters, codes `[A-Za-z][A-Za-z0-9_]*` of at most 30, no reserved key. New keys that pass
through a relay are added to its classifier with fixtures: the pipeline's, the graph's (`graphFields`) and the search
child's (`searchFields`, `Search.ts`), each of which drops a line with an unknown key whole.

| Who | Event | Fields | Part |
|---|---|---|---|
| server | `FORGET_STARTED` | `forget_id`, `file_id`, `origin`, `versions`, `erase`, `keep` | A1 |
| server | `FORGET_REFUSED` | `file_id`, `reason` | A1 |
| server | `FORGET_TEST_ROUTE_ARMED`, `FORGET_TEST_ROUTE_REFUSED` | `reason` for the second | A1 |
| server | `MCP_NOTE_ABSENT`, `NOTE_ABSENT`, `MCP_FILE_REFUSED`, `MCP_PROCESSING_READ`, `MCP_SEARCH_READ`, `MCP_ANSWER_READ` | as SPEC-094, with `reason=file_forgotten` and a count `forgotten` where SPEC-094 counts `in_trash` | A1 |
| server | `FORGET_STEP` | `forget_id`, `step`, `outcome` (`done`, `absent`, `waiting`), counts, `reason` | A2 |
| server | `FORGET_HELD_AGAIN` | `forget_id`, `content_id`, `step` (the step it left at) | A2 |
| server | `FORGET_FINISHED` | `forget_id`, `file_id`, `erased`, `kept`, `held_again`, `seconds` | A2 |
| pipeline | `ITEM_FORGOTTEN` | `digest`, `item_id`, rows per table, `files` removed, `dropped` (queued work) | A3 |
| search child | `NOTE_FORGOTTEN` | `content_id`, rows per table, `cache_cleared` | A4 |
| graph | `CONTENT_FORGOTTEN` | `content_id`, `rows`, `rewritten`, `objects` | A5 |
| server, pipeline, search child, graph | `STORE_CLEANED` | `store`, `outcome`, `bytes_before`, `bytes_after`, `seconds` | A2 to A5 |
| server | `FORGET_REQUESTED`, `FORGET_CONFIRMED`, `FORGET_DECLINED`, `FORGET_EXPIRED` | `request_id`, `file_id`, `origin` | B |

Lines written before a forget are not edited. They carry no note text by the log contracts; the folder watch names the
path of a file it could not read or that was still being written (`FolderWatch.ts`), and such a line stays.

### Out of scope

- **Anything in the Lake**, on this machine or another: the file's object, name, paths and version records; the graph's
  objects, links and Assertion objects with their quote and text values, the source node included; a Lake event that
  tells every device a file was forgotten; what another device shows. Open question 1. Moving the graph's Lake objects
  made only from an erased content to the trash is T-139's, after part A (Q-068).
- **Copies outside this machine's stores**: at cloud model providers (embedding, description and graph calls that a
  job's consent let out, SPEC-064); backups and snapshots (Time Machine, APFS snapshots, a copy of the data directory);
  disk blocks freed by a delete, a `VACUUM` or a truncated file, which the file system may keep until it reuses them;
  the person's browsers, which keep `GET /content` answers for a year (`immutable`); Docker volumes that a killed
  Harness call of C left behind, which the next start's sweep removes (SPEC-109).
- **Erasing on "gone".** A gone file stays as it is (Q-067, option (b) rejected).
- **A trash page**, emptying the trash, and forgetting a file still in its folder.

## Acceptance criteria

The numbers are kept as first drafted; each criterion names its part.

### AC-1 · (A1) The plan erases a content only when no other file holds it, over every version this machine knows

- **Verified by:** server unit tests of the plan on an invented Lake whose history the test writes: file F, gone, with
  versions C5, C1, C2 and C3 (current), in that order; file G whose earlier version is C2 and current version C6; upload
  U in the trash with current C3; file F2 with current C5; file H, already forgotten in the record, whose current version
  is C1.
- **Passes when:**
  - the plan of F erases C1 (H, forgotten, holds nothing) and keeps C2 (held by G, an earlier version), C3 (held by U,
    in the trash) and C5 (held by F2); each kept content lists its holders' IDs;
  - after F2 is forgotten, the plan of F erases C1 and C5;
  - the plan reads earlier versions from the server's history: a test whose read model alone would miss G's earlier C2
    still keeps C2.
- **Trace:** none.

### AC-2 · (A1) A watched file still in its folder is refused, the others can be forgotten, and only the operation or the armed test route starts a forget

- **Verified by:** server tests of `Forget` on an invented Lake and folder list; route tests with and without
  `KOS_FORGET_TEST_ROUTE`, on a test models file of layer `synthetic` and of layer `owner`; `Mcp.test.ts` tools/list.
- **Passes when:**
  - a file not gone in a watched folder, and one whose path is hidden, are refused `still_in_folder`; a gone file, an
    upload, a file of a folder no longer watched, and a gone file in the trash each start a forget; an unknown ID is
    `unknown_id`, a type is `not_a_file`; a forgotten file answers its forget;
  - without the setting both test routes answer `404`; with it on a `synthetic` layer they start and read a forget, and
    the start log holds `FORGET_TEST_ROUTE_ARMED`; with it on an `owner` layer they answer `404` and the start log holds
    `FORGET_TEST_ROUTE_REFUSED reason=layer_not_synthetic`;
  - tools/list has no tool that starts, confirms or requests a forget.
- **Trace:** `FORGET_REFUSED reason=still_in_folder` with `file_id`; `FORGET_STARTED origin=test` for the others.

### AC-3 · (A2) A forget writes nothing to the Lake

- **Verified by:** the server tests of AC-8, AC-10 and AC-11, counting the server history's events before and after;
  AC-9's check of the graph's fake MCP transport.
- **Passes when:** the forget adds no event to the server's history, and the Lake's read model of F, its object and its
  versions is the same before and after.
- **Trace:** none.

### AC-4 · (A1) From step 1 on, no path serves what was made of an erased content, and none fails on its missing blob

- **Verified by:** server tests on the Lake of AC-1 after F's forget started, with the fake pipeline held down so that
  step 4 waits, and the fake child recording what it is sent; the same calls again after the forget finished and the
  blob is gone; the graph module's test with its fake MCP transport for `process`; an inbox test whose module answer
  holds an example of C1; a web test of the file's page with a `POST /processing` answer that lists F in `forgotten`.
- **Passes when:**
  - every row of the table "A forgotten content, and the paths" marked (A1) answers as written, for F, for C1
    (forgotten) and for C5 (kept: served by content ID and through F2, and not through F), both while waiting and after;
  - the fake pipeline's note is read 0 times for F and C1;
  - the fake child was sent C1 with the exclusion mark before any search was forwarded, and F in no holders list;
  - `search` with `filters.fileIds: [F]` under `all` does not ask the child and answers no notes;
  - the inbox's answer leaves out the example of C1;
  - `process --content-id C1` records `no_note` and makes 0 model requests;
  - `GET /content/C1` after the forget answers `410 file_forgotten`, not `404` or `500`;
  - the file's page offers no Content, Note or Download for F and shows no error.
- **Trace:** `MCP_NOTE_ABSENT reason=file_forgotten`, `NOTE_ABSENT reason=file_forgotten status=410`,
  `MCP_FILE_REFUSED reason=file_forgotten`, `MCP_PROCESSING_READ forgotten=1`.

### AC-5 · (A1) Nothing on this machine makes an erased content again

- **Verified by:** server tests with the folder watch, the hand-off and the search holders on an invented Lake and
  folder, after F's forget finished; `Reconcile.test.ts` with plain values.
- **Passes when:**
  - the reconciliation at a worker start, the watch's hand-off and an upload's hand-off offer no version of F and no
    submission of C1; a forgotten upload (never gone) is not offered;
  - the holders sent to the child contain no forgotten file, also for a forgotten upload and a forgotten file in the
    trash;
  - a folder listing with a file at F's last path, with C1 and with other content, gives `Record` (a new file), never a
    change to F; F is never `MarkGone`d again once gone;
  - a forgotten file of a folder that is watched again, not gone in the Lake, is marked gone by the watch before a new
    file is recorded at its path, and the new file is recorded.
- **Trace:** none beyond the hand-off's existing events (no submission of C1's digest).

### AC-6 · (A3) The pipeline erases an item, its work in hand and everything it keeps for it, and cleans its store

- **Verified by:** pipeline tests (`apps/mdfy-pipeline/tests`) with an instance holding invented items: X, whose note
  and `previous_note` carry marker M, with events, attempts, a speech checkpoint, fragment metadata, a Docling receipt
  with assets, a Harness diagnostics folder and a row of file names (SPEC-113), its note written twice (two epochs) so
  an earlier copy sits in the store's free space; Q, submitted but still in the worker's queue behind a held unit; R,
  being hashed; Y, untouched. A scan of the instance's files for M (bytes, case-insensitive) before and after. A store
  of schema 10 for the migration.
- **Passes when:**
  - before the erase, the scan finds M in `door.sqlite3`, the receipt and the diagnostics folder (the control);
  - `POST /v1/items/forget` for X answers `done` with the counts; then X has 0 rows in each table, no receipt, no
    assets and no diagnostics folder; after `POST /v1/store/clean` the scan finds M in no file of the instance,
    `door.sqlite3` and any `-journal` included;
  - for Q, the queued submission is dropped (`dropped` 1), and after the held unit ends no item for Q is ever made;
  - for Q′, at the head of the queue, held at the worker's `pre_take` hook: the erase drops it (`dropped` 1); when the
    hook is released the worker takes nothing for Q′ and goes on to the next entry, Z, submitted behind it, which is
    taken in once; no item for Q′ is made, Z is not lost, and Q′ is absent from `submissions`, the `receipted` replay
    of its `submission_id`, `pending_digests` and `GET /v1/items`' `queued`;
  - a body of another shape answers `400` `usage`;
  - for R, the route answers `item_busy` until the hash ends, then `done`, and no item for R remains;
  - with X's unit running, the route answers `item_busy`, the unit ends through its cancellation check without counting
    an attempt, and the route then answers `done`;
  - Y's note, events and feed are as before; after erasing the newest events, the next event's number is higher than any
    given before, `head` never goes back, and `/v1/changes` from a position before the erase never offers X's note
    again;
  - a second call, and a call for an unknown digest, answer `done` with counts 0;
  - a submit of X's digest after the erase makes a new item from scratch;
  - a schema-10 store is migrated to 11 by `memory-os migrate` with `MIGRATION_STARTED` and `MIGRATION_FINISHED`, and
    its items and feed are unchanged.
- **Trace:** `ITEM_FORGOTTEN` with `digest`, `item_id`, counts and `dropped`; `STORE_CLEANED store=door`.

### AC-7 · (A4) The search child erases a content with every row that names it, and the forgotten file's rows of a kept content, and cleans its index

- **Verified by:** search child tests (`apps/search/tests`) with an invented index, no network and no model: content X
  (marker M, two units, a card, vectors), content K held by files F and G, content Y untouched; one cached answer that
  holds X. A scan of `index.sqlite3`, `-wal` and `-shm` for M, for M's stem as the index stores it (`stems_of`), and for
  a 64-byte slice of one of X's vectors recorded before. A server relay test with the child's new log lines.
- **Passes when:**
  - **failing on today's code:** the same index after today's `DELETE /v1/notes/{X}` still has X's `holders` and
    `note_files` rows, and the scan finds M or its stem; this run is kept in the task's evidence;
  - after `POST /v1/forget` for X and for F's rows of K, then `POST /v1/clean`: X has 0 rows in every table named in
    step 5; K keeps its note and its G rows and has no F row; the scan finds neither M, nor its stem, nor the vector
    slice; the `-wal` is 0 bytes;
  - with the cleaning stopped after its checkpoint (item 2), before `optimize`, the scan already finds neither M nor its
    stem in `index.sqlite3`; after the erase the `secure-delete` option of `words` reads `0` again;
  - the cached answer is gone (an `answer` with its `searchOperationId` searches again);
  - Y is found as before under both `versions`, with the same counts in `GET /v1/status` apart from X;
  - a second call answers counts 0; `POST /v1/clean` while a test holds a read snapshot answers `checkpoint_busy`, and
    `done` once it is released;
  - `NOTE_FORGOTTEN` and `STORE_CLEANED` pass `searchFields` with every field kept.
- **Trace:** `NOTE_FORGOTTEN` with `content_id` and counts; `STORE_CLEANED store=index` with the sizes and seconds.

### AC-8 · (A2) The blob and the server's own records of an erased content go; a kept content keeps its blob

- **Verified by:** server tests with invented blobs, the server's two record files and fakes of the modules' routes.
- **Passes when:** after F's forget, the blob of C1 is absent and the blobs of C2, C3 and C5 are present; for a forgotten
  upload, its row is gone from `upload-names.sqlite`; no row of `watched-files.sqlite` has C1's hash or F's last path;
  both files are cleaned (a scan for the file names and C1's hash finds none); the fakes were called in the order of the
  step table, the cleaning after the graph's step; `FORGET_FINISHED` comes only after every clean answered `done`.
- **Trace:** `FORGET_STEP` per step; `STORE_CLEANED` for each record file; `FORGET_FINISHED`.

### AC-9 · (A5) The graph erases what only a forgotten content gave its store, rewrites what it shares, and writes nothing to the Lake

- **Verified by:** graph module tests (`apps/graph/tests`) with an invented store and its fake MCP transport. Content C,
  with marker M in its quotes, drafts, calls, an inbox instance, an alias and a proposed type's name, made: an object
  O_c alone; an object O_cd that content D also names, with an assertion A_cd that C's batch made first and D's batch
  made again; an alias of O_cd that only C's run recorded; an inbox entry only C proposed, and one C and D both
  proposed, named first from C, with a definition and a suggestion only C's draft gave; an object O_owner marked
  `owner = 1` that only C named; an `asrt_retypes` row about O_cd. A scan of `graph.sqlite`, `-wal` and `-shm` for M
  (case-insensitive, so `normalised` and the other keys count). `GraphRun.test.ts` for the slot, with a fake child.
- **Passes when:**
  - after `kos-graph forget --content-id C` and `kos-graph store clean`: 0 rows keyed by C in every table of "The
    graph's store" item 1; no row of O_c and of the entry only C proposed;
  - A_cd keeps its key, value and status, and its `content_id`, `file`, `note_epoch`, `quote`, `unit` and `byte_range`
    are D's batch's; O_cd has no alias only C gave; the shared entry is named by D's form, its `normalised`,
    `latin_key` and `stem_key` equal `proposal_keys` of that name, and its `definition` and `suggested_json` are null;
    O_owner stays with its name and `owner = 1`, and has no alias only C gave; the `asrt_retypes` row of O_cd stays and
    `retype undo` works;
  - the scan finds M nowhere; the `-wal` is 0 bytes;
  - the fake MCP transport received no call;
  - `process --content-id D`, `history` and the inbox read work afterwards;
  - the output line and exit codes are as "The modules' new interfaces" says: `forget` exits 0, 2 for misuse, 3 with
    the store in use and 5 on an unreadable store, never 1; `store clean` exits 0, 3, 5, 9 with no room (a fault the
    test arms) and 10 while a test holds a read snapshot;
  - in `GraphRun.test.ts`, the fake child's exits map for the `forget` job: 0 to `done`, 3 to `graph_busy`, 5, 1 and
    any other to `failed` (the forget stays `waiting` at step 8 and is tried again, and is never past step 8); for the
    `clean` job: 0 to `done`, 9 to `no_room`, 10 to `checkpoint_busy`, 5 to `failed`;
  - the module's exit-code table (`apps/graph/AGENTS.md`) has the rows 9 and 10;
  - run while a `process` job holds the slot, the server starts `forget` only after it ended;
  - with no graph set up, the step is `absent`; a second run counts 0.
- **Trace:** `CONTENT_FORGOTTEN` with `content_id`, `rows`, `rewritten`, `objects`; `STORE_CLEANED store=graph`.

### AC-10 · (A2) A forget that stops or meets a module that is down finishes later, once, and serves nothing meanwhile

- **Verified by:** server tests with the test clock and fakes: the server is stopped after step 4 and started again; the
  search child is down during step 5 and comes back; the graph slot is busy during step 8; a clean answers `no_room`
  once and `checkpoint_busy` once.
- **Passes when:**
  - after the restart, the forget resumes at step 5 and finishes; step 4 is not run again;
  - while the child is down, the record shows `waiting` with `search_down`, retries follow 1, 2, 4 … s up to 5 min, and
    every path of AC-4 answers as there;
  - when the child is back, its full holders send carries C1's mark before the server forwards a search;
  - `no_room` leaves the forget in `cleaning`, tried again after an hour; `checkpoint_busy` is tried again after 1 s;
    both then finish;
  - the forget finishes once (`FORGET_FINISHED` once), and the steps' counts sum to what the plan named.
- **Trace:** `FORGET_STEP outcome=waiting reason=search_down`, then `outcome=done`; one `FORGET_FINISHED`.

### AC-11 · (A2) A content held again leaves the forget at once and is made again for the new file

- **Verified by:** server tests with the blob store, the folder watch, the Lake and fakes of the modules' routes: a file
  G with content C1 is recorded (a) after F's forget finished; (b) after step 4 is done and before step 5; (c) while
  step 4 runs for C1; (d) while the blob store adds C1 at the moment of step 6.
- **Passes when:** in each case:
  - the record says `held_again` for C1 with the step it left at, and the in-memory view no longer counts it forgotten:
    `read_note` by C1 and by G answers the note once the fake pipeline has made it;
  - no step after the one in hand runs for C1 (the fakes record no later call for C1);
  - G's version is handed to the fake pipeline, in (c) only after step 4 ended;
  - the next holders send carries C1 with G and without the mark, and a search for C1's marker in the fake child finds
    G's text;
  - G's blob exists and holds C1's bytes;
  - F stays forgotten.
- **Trace:** `FORGET_HELD_AGAIN` with `content_id` and `step` in (b), (c) and (d), and after the finish in (a).

### AC-12 · (A6) On the test stand, a sweep of every store finds the markers before the forget and nothing after it, and the log and record hold identifiers only

- **Verified by:** a Verifier on a local test stand of the main copy's code, synthetic layer, restarted from its launch
  entry after the build, with `KOS_FORGET_TEST_ROUTE=1` in that entry.
  - **Files.** Invented files of Dauren Alzhanov only. Each marker is a made-up ASCII word of at least 10 letters whose
    stem in the search index is the word itself (checked with the child's `stems_of` before the run):
    - `t130-<N1>.md` in a watched folder, first holding marker M1, then edited to hold M2 instead (two versions);
    - `t130-upload.md` holding M3, uploaded twice (U1, U2: two files, one content).
  - **Graph.** The graph's extraction is run on the stand's three contents only (`process --content-id`). The estimate is
    written down before the run: at most USD 0.10 (three Harness descriptions on the synthetic layer at about USD 0.005,
    three extractions at about USD 0.02, embeddings); the run stops past USD 0.25. When the stand's graph job is not
    configured, the graph store is covered by AC-9 alone and the evidence says so.
  - **Sweep.** Every regular file under the workspace's data directory, the blob directory, the pipeline instance, the
    search directory and the graph directory, SQLite `-wal`, `-shm` and `-journal` files included, is searched byte for
    byte, case-insensitively, for M1, M2, M3 and N1, and for a 64-byte slice of one vector of M1's content recorded
    before. The server's log is searched for the lines written from the first forget on. The Lake's files (the server's
    history `sync.sqlite*` and the Lake read model's directory) are searched too and their hits recorded, but not judged:
    they are out of scope.
- **Passes when:**
  1. **Before any forget,** with the watched file deleted from its folder (gone, today's behaviour), the sweep finds:
     M1 and M2 in the blob directory, `door.sqlite3` and the search index's files; the vector slice in the search
     index's files; M1 or M2 in `graph.sqlite` when the graph ran. This is the failure on today's code, recorded in the
     evidence.
  2. **Forget U1** through the test route: the plan keeps M3's content (held by U2); afterwards search finds M3 through
     U2, `read_note` U1 answers `file_forgotten`, and `search` with `filters.fileIds: [U1]` under `all` finds nothing.
  3. **Forget the watched file** through the test route. Within 2 minutes (the time is recorded) the forget is finished,
     and:
     - `read_note` by file and by both content IDs answers `file_forgotten`; `GET /content` and `GET /notes` for both
       content IDs answer `410`; `read_file` is refused; `search` for M1 and M2 finds nothing under both `versions`;
       `processing` lists the file in `forgotten`; the file's page shows no Content, Note or Download and no error;
     - the sweep finds M1, M2, N1 and the vector slice in no judged file, `-wal` files included (they may have grown
       again with new writes; none holds a marker);
     - the number of events in the server's history is the same as before the forget.
  4. **The server is restarted**, and a file with M1's bytes is put back in the watched folder under another name: it is
     a new file, processed from scratch, and found by search; the forgotten file stays forgotten.
  5. **Forget U2**: the sweep finds M3 in no judged file.
  6. **The log** holds `FORGET_TEST_ROUTE_ARMED`, `FORGET_STARTED`, a `FORGET_STEP` per step, `ITEM_FORGOTTEN`,
     `NOTE_FORGOTTEN`, `CONTENT_FORGOTTEN` when the graph ran, `STORE_CLEANED` per store with its seconds, and
     `FORGET_FINISHED` for each of the three forgets, and no marker and no name of a forgotten file in any line written
     from the first forget on. `forget.sqlite` holds the forgets, their steps and content IDs, and no name, path or text.
  7. **Cleaning up.** The evidence records the stores' sizes and cleaning times, and the Lake files' hits (expected: the
     file names, and the graph's quotes when the graph ran). The forbidden-strings check (the list kept outside the
     repository) over the evidence folder finds nothing.
- **Trace:** the events of AC-2 to AC-11.

### AC-13 · (B) Over MCP an agent can only ask, and asking erases nothing

- **Verified by:** `Mcp.test.ts` over the real MCP transport (tools/list and tools/call) with the invented Lake, fakes
  and invented blobs; a test client that declares the elicitation capability and records every server request.
- **Passes when:**
  - tools/list shows `forget_file` with the description and annotations of "Part B: who asks and who confirms", and no
    tool that confirms, declines or cancels a request;
  - `forget_file` on a gone file answers `state: "waiting_for_person"`, a request ID, `expiresAt` 24 h later, the plan's
    counts and the page's path; afterwards every store is as before and the record has no started forget;
  - a second call answers the same request ID; a call after 24 h on the test clock files a new one, and the old one is
    `expired`; the 21st open request in the workspace is refused `too_many_requests`; `still_in_folder` as in AC-2;
  - the test client received no elicitation request;
  - `get_object` and `list_objects` give a forgotten file `file.forgotten: true` and `forgottenAt`, and every other file
    `file.forgotten: false`.
- **Trace:** `FORGET_REQUESTED origin=agent`; no `FORGET_CONFIRMED`, no `FORGET_STARTED`.

### AC-14 · (B) The person confirms or declines through the app's routes, and a stale plan or request is refused

- **Verified by:** server route tests with the test clock.
- **Passes when:**
  - confirm with the read digest starts the forget through the `Forget` operation (`FORGET_CONFIRMED`, then
    `FORGET_STARTED origin=app` or `origin=agent`);
  - after a test adds a file holding C1 between the read and the confirm, the confirm is refused `plan_changed` and
    nothing is erased; reading the request again shows C1 kept;
  - decline sets `declined`; confirm of a declined, an expired and a finished request is refused with that state;
  - a request filed by the page and one filed by an agent run the same confirm path.
- **Trace:** `FORGET_CONFIRMED`, `FORGET_DECLINED`, `FORGET_EXPIRED` with `request_id` and `file_id`.

### AC-15 · (B) The web app says what a forgotten file is

- **Verified by:** web tests of the file's page and the folder table with a fake server answer; the browser check of
  AC-16.
- **Passes when:** a forgotten file's page says it was forgotten, on which date, and how many versions were erased and
  kept, with no Content, Note, Download or "Forget file"; its folder-table row says forgotten with the date instead of
  "Gone from the watched folder. Its data is kept."; a file the device's Lake shows as gone but the server reports
  forgotten is shown forgotten.
- **Trace:** none (the web app does not log).

### AC-16 · (B) In the web app, a person forgets a file on its page and answers an agent's request

- **Verified by:** the Verifier in a real browser on a stand built as AC-12's, without the test route.
- **Passes when:**
  - the page of a watched file still in its folder shows "Forget file" unavailable, with the reason in words;
  - on the page of the gone file, "Forget file" opens the confirm step, which names the file, the two versions to erase,
    no kept content, that it cannot be undone and that the name, the versions' record and the graph's objects stay in
    the Lake (or, once T-139 is built, that the graph's objects go to the trash); "Cancel" changes nothing;
  - "Forget forever" shows the progress, then the forgotten state; AC-12's sweep then finds the markers in no judged
    file;
  - the request page of an agent's request for U1 says an agent asked and when, names U2 as keeping the content, and
    offers "Forget forever" and "Decline"; a request declined there is `declined` over MCP;
  - the request page's help says in words that the app has no sign-in yet, so a program with a shell on this computer
    could confirm in the person's place (Q-068);
  - a page held open while another tab confirms, then confirmed again, is answered that the forget is already done.
- **Trace:** `FORGET_REQUESTED origin=app` and `origin=agent`, `FORGET_CONFIRMED`, `FORGET_DECLINED`.

## Scope of change

The build is made in the code (the main working copy). A1, A3, A4 and A5 can be built in any order or at once; A2 needs
A1; A6 closes A1 to A5; B starts once A6 is accepted.

- **Must not change (every part):**
  - the Lake: `packages/lake`, its events, operations, read model and sync; no forget writes to it;
  - what "gone", the trash and restore mean and do for a file that is not forgotten;
  - `DELETE /v1/notes/{contentId}` and its use by the reconciliation of the index;
  - search under both `versions` for contents that are not forgotten (SPEC-063 AC-6);
  - the log contracts of every module.
- **Has to keep working:**
  - every existing refusal of the paths in the table, in its order;
  - the trash rule of SPEC-094 for files that are not forgotten;
  - the reconciliation of the hand-off and of the search index at each start;
  - the pipeline's feed for every item not erased, and its migrations;
  - the graph's `process`, `apply`, `history`, `emptied restore`, `retype undo` and the inbox;
  - an instance where nothing was ever forgotten: answers as today, apart from the new empty `forgotten` list in
    `processing` and `POST /processing` (and in B, `file.forgotten: false`).
- **Size**, roughly (source and test lines): A1 server 350 and 450, web 20 and 20; A2 server 350 and 450; A3 pipeline
  220 and 300; A4 search 140 and 220; A5 graph 280 and 320, server 40 and 60; A6 a sweep script and evidence; B server
  300 and 350, web 250 and 150. Docs about 160 in all.

**Files A1 touches** (the server: plan, record, read paths, nothing made again, test route):
- `apps/server/src/Forget.ts` (new: the operation's entry, the checks of "What can be forgotten", the plan from
  `sync.sqlite`, the record `forget.sqlite` and its in-memory view, the test routes and their arming by layer) and
  `Forget.test.ts` (new);
- `apps/server/src/FileTrash.ts` (the one check every path asks gains "forgotten"; holders leave forgotten files out)
  and `FileTrash.test.ts`;
- `apps/server/src/McpPipeline.ts`, `ProcessingRoutes.ts` (`GET /notes`, `POST /processing`), `ReadFile.ts`,
  `Content.ts`, `McpSearch.ts`, `McpAnswer.ts`, `McpInbox.ts`, `GraphInbox.ts`, with `McpPipeline.test.ts`,
  `ProcessingRoutes.test.ts`, `Mcp.test.ts`, `Content.test.ts`, `McpSearch.test.ts`, `SearchRoutes.test.ts`,
  `McpInbox.test.ts`, `GraphInbox.test.ts`;
- `apps/server/src/Search.ts` (holders without forgotten files) with `Search.test.ts`;
- `apps/server/src/Pipeline.ts` (the hand-off and the reconciliation skip forgotten files and contents) with
  `Pipeline.test.ts`, `PipelineHandoff.test.ts`;
- `apps/server/src/Reconcile.ts`, `FolderWatch.ts` (forgotten files never fit) with `Reconcile.test.ts`,
  `FolderWatch.test.ts`;
- `apps/server/src/SyncHistory.ts` (a read of a file's versions) with `SyncHistory.test.ts`;
- `apps/server/src/ModelConfigCheck.ts` (read only: the layer for the test route), `main.ts` (wiring);
- `apps/web/src/fileRows.tsx`, `processing.ts` (read `forgotten`; no Content, Note or Download, no error), with
  `processing.test.ts`;
- docs: `docs/mcp-schema.md` (`file_forgotten`, `forgotten` in `processing`), `docs/deployment.md` (the record file, the
  test setting).

**Files A2 touches** (the server: steps, blob, records, resume, held again):
- `apps/server/src/Forget.ts` (the steps, their order, retries, resume, the held-again rule, the cleaning step, and
  step 3's submission of each kept content again with its remaining names, through the `namesOf` that `Pipeline.ts`
  provides by SPEC-113's part 1) and `Forget.test.ts`;
- `apps/server/src/Search.ts` (the exclusion mark for forgotten contents, the gate after a child restart, the client of
  `POST /v1/forget` and `POST /v1/clean`), `SearchFake.ts`, `Search.test.ts`;
- `apps/server/src/PipelineQueue.ts`, `PipelineView.ts`, `PipelineViewLive.ts` (drop a digest; defer a hand-off while a
  step runs), `PipelineClient.ts` (the client of `POST /v1/items/forget` and `POST /v1/store/clean`), with their tests;
- `apps/server/src/BlobStore.ts` (the first removal, and the protection of an add) with `BlobStore.test.ts`;
- `apps/server/src/UploadNames.ts`, `WatchedFiles.ts` (row removal and cleaning) with their tests;
- docs: `docs/model.md` (blob store and Trash: the one exception to "nothing is deleted"), `docs/deployment.md` (the
  blob store's sentence).

**Files A3 touches** (the pipeline):
- `apps/mdfy-pipeline/src/memory_os/door_http.py` (the two routes in `_ROUTES`), `door_store.py` (the erase, the
  cleaning, schema 11 with `high_water` and its migration, the version gate accepting 10 to migrate it), `door.py`
  (dropping queued work from every map that tracks it, `_take` taking the head only when it is still the entry it read,
  `item_busy`, the unit's cancellation check), `converters/docling_route.py` (the receipts and assets of a digest),
  `harness_enrich.py` (the diagnostics of an item), `cli.py` (`migrate` to schema 11), with tests in
  `apps/mdfy-pipeline/tests/`;
- `apps/server/src/PipelineProcess.ts` (the pipeline relay's classifier for the new keys) and its fixtures;
- docs: `apps/mdfy-pipeline/AGENTS.md` (the two routes), `apps/mdfy-pipeline/docs/architecture/MAP.md` if a module is
  added.

**Files A4 touches** (the search child):
- `apps/search/src/kos_search/server.py` (the two routes), `store.py` (the erase, `optimize`, the cleaning),
  `answer.py` (emptying the cache), `log.py` if a block is added, with tests in `apps/search/tests/`;
- `apps/server/src/Search.ts` (`searchFields` for the new keys) with its relay fixtures;
- docs: `apps/search/docs/child-interface.md`.

**Files A5 touches** (the graph):
- `apps/graph/src/kos_graph/forget.py` (new: the erase and rewrite of "The graph's store"), `cli.py` (`forget` and
  `store clean`), `store.py` (the helpers it needs; no schema change), with tests in `apps/graph/tests/`;
- `apps/server/src/GraphRun.ts` (the `forget` and `clean` job in the slot, the mapping of their exit codes, and
  `graphFields` for the new keys), with `GraphRun.test.ts` and the relay fixtures;
- docs: `apps/graph/AGENTS.md` (the rows 9 and 10 of "Exit codes", the two commands) and the graph module's command
  reference where `process` and `apply` are described.

**Files A6 touches**: none of the code; a sweep script under `apps/mdfy-pipeline/scenarios/` and the task's evidence.

**Files B touches** (the person's way in):
- `apps/server/src/Forget.ts` (requests, plan digest, expiry, limit, the app's routes) and `Forget.test.ts`;
- `apps/server/src/Mcp.ts` (the tool `forget_file`, `file.forgotten` in `get_object` and `list_objects`, the server's
  instructions) and `Mcp.test.ts`;
- `apps/web/src/objectPage.tsx`, `fileRows.tsx`, `pages.tsx`, `paths.ts`, a new request page and confirm step under
  `apps/web/src/`, with web tests;
- docs: `docs/mcp-schema.md` (`forget_file`, `file.forgotten`), `docs/model.md` (File: a forgotten file).

## Open questions

Question 1's (c) and question 2 were put to the owner and answered (Q-068); question 1's (a) and (b) stay open.
Questions 3 to 8 were taken by the product session at their recommended defaults on 2026-12-15; they are not owner
decisions and stand as this specification's known limits. Question 9 is the Implementer's to confirm.

- [partly answered] **1. The Lake and the other devices** (for the owner; the deferred part of Q-067). After a forget,
  the Lake on this server and on every device still holds the file's object, name and paths, the record of its versions
  with their content IDs, and the graph's objects and Assertion objects with their quote and text values (in the read
  model and in `v1.TextSet` events). Of these, the graph's objects are what the person will see most: `get_object` and
  the app still show the source node named after the file and the facts with their quotes. Another device does not learn
  of the forget: it shows the file as gone or as an upload, and this server answers its requests for the bytes or the
  note `410`; a browser that opened the file may keep its bytes in its cache. To go further needs, for the owner to
  decide: (a) a Lake event, synced to every device, that says a file was forgotten, so every device's app shows it and
  leaves it out; (b) erasing the version records and the graph's quote and text values from the Lake's history, which
  every device holds and which today is never rewritten; (c) whether the graph's Lake objects made only from an erased
  content are withdrawn and trashed with existing operations meanwhile (writes the Lake, no new event). Recommended
  default: a later specification once the owner decides; Part B's confirm step says what stays.
  **Owner's answer to (c), 2026-12-15 (Q-068): "Move to trash".** The graph's Lake objects made only from an erased
  content go to the trash with the operations that exist, without a new sync event, in a short specification and task of
  their own (T-139) after part A; until then they stay as written above. (a) and (b) were not asked and stay open (Q-067
  left the Lake's version history open).
- [answered] **2. The confirmation is in the web app only, and it binds the web app, not a person.** `types_apply`
  asks the person by elicitation before it spends money (`docs/mcp-schema.md`); here an agent's client could answer by
  program, and the loss cannot be undone (DEC-100); kept as decided by the product session. The limit, for the owner to
  see before B is built: an agent that has a shell on the owner's machine, not only MCP, can read a request's digest and
  call the confirm route, since the server has no authentication and `LocalOnly` lets a caller with no `Origin` through.
  So "a person confirms" holds only for agents that reach the app through MCP alone. Recommended default: build B as
  written and name this limit on the request page's help; bind the confirmation to a person when the app gains sign-in.
  **Owner's answer, 2026-12-15 (Q-068): "Yes, name the limit".** B is built as written, and the request page's help
  names the limit (AC-16).
- [known limit] **3. The forgotten file's object stays in its place, with its name.** It is not moved to the trash and
  not renamed (no Lake write). Recommended default: keep it, so the person sees what was forgotten and when.
- [known limit] **4. A kept content's graph facts keep naming the forgotten file.** The graph's batches and assertions
  record a `file`; for a content another file keeps, they may still name the forgotten one. Recommended default: leave
  them; a later change can re-attribute them.
- [known limit] **5. After the graph's store is erased, the graph no longer knows the Lake objects it wrote from the
  content.** A later file that names the same person or place may get a second object instead of joining the first.
  Those objects can still be found in the Lake by the content ID their source node carries, which T-139 will use.
  Recommended default: accept it.
- [known limit] **6. An inbox entry the owner already decided, and a graph object the owner set up (`owner = 1`),
  keep their words** even when only the forgotten content proposed or named them (step 8, item 3): they are the
  owner's, and a released type's name lives in the registry's release files. Recommended default: keep; the owner can
  reject or rename them.
- [known limit] **7. A unit whose reader ignores the cancellation check** (a Docling or Whisper worker) makes step 4
  wait up to the unit's limit, 1,200 s for a conversion or 1,800 s for a description. Recommended default: accept;
  ending those subprocesses on a forget can follow if the wait shows on the stand.
- [known limit] **8. The request's expiry (24 h) and limit (20 open requests per workspace)** are Part B's defaults.
- [non-blocking] **9. "A folder the server watches now"** is read as a folder whose watch was asked and not stopped
  (`WatchedFolders.ts`, `asked`). The Implementer confirms that stopping a watch leaves its files not gone, so that the
  watch's `MarkGone` on a later re-watch (AC-5) is the path that frees a forgotten file's last path.

### Verifier reading 1, 2026-12-15

Read once against the code: 3 blocking findings (B1 bytes held again mid-forget, B2 the pipeline's work in hand, B3 the
graph's shared rows, aliases and inbox entries), 12 should-fix (S1 to S12) and 4 nits. All are answered in the text
above; the finding lines are removed here as answered. Architect's correction, 2026-12-15:
- B1: one rule, "Held again", at the moment a file that is not forgotten is recorded with the content; AC-11 rewritten.
- B2: step 4 drops queued submissions and restarts, waits on `taking` and running units; AC-6 gains Q and R.
- B3: "The graph's store" decides shared assertions (rewritten to the earliest remaining batch), forms, names, inbox
  entries, `asrt_emptied` and `asrt_retypes`; AC-9 tests each.
- S1 high-water mark, schema 9 (now 11, see the last section); S2 the unit's cancellation check, with question 7 for
  readers that ignore it; S3 the cleaning order with a checkpoint first, and `checkpoint_busy`; S4 cleaning as step 9;
  S5 the sweep's `-wal` and log rules; S6 `POST /processing`; S7 the Example; S8 "The modules' new interfaces"; S9
  `searchFields`; S10 the test route armed only on a `synthetic` layer; S11 the parts A1 to A6; S12 Open question 2.
- Nits: AC-12 item 1 names where each marker is expected; step 7 says what the path-keyed delete costs; the folder table
  row in A1; Docker volumes of killed calls in "Out of scope".

### Verifier reading 2, 2026-12-15

One blocking finding and five should-fix, all taken; the four nits taken:
- The graph's exit codes keep the module's one table: `forget` fails with 5, never 1; `store clean` says `no_room` and
  `checkpoint_busy` with the new codes 9 and 10, added to `apps/graph/AGENTS.md` in A5; `GraphRun`'s mapping is stated
  and tested in AC-9.
- Dropping queued work clears every map that tracks the entry, and `_take` checks it still holds the head it read;
  AC-6 gains Q′.
- The pipeline's routes answer `400 usage` and are added to `_ROUTES`.
- The search erase turns on FTS5's `secure-delete` for its deletes, so the terms go at the delete; a failed `optimize`
  is `no_room`; AC-7 scans before `optimize`.
- A renamed shared inbox entry takes keys computed again from its new name and loses a definition and suggestion only C
  gave; a surviving object's `given_key` is computed again; owner objects (`owner = 1`) stay, with Open question 6.
- Nits: `graphFields` sits in `GraphRun.ts`; AC-12 item 6 says "no name of a forgotten file"; only the erase steps of
  forgets run one at a time; the roadmap item is aligned (the task and this spec both say R-05).

### Verifier reading 3, 2026-12-15

Read over the lines changed since reading 2, against the code: every finding of reading 2 is corrected (one blocking,
five should-fix) and the nits taken; nothing blocks. Marked `ready`. A note for part A4: terms that earlier versions of
a note left in the full-text index go only at `optimize`; the stand's sweep (AC-12) is what checks it.

### Edits after reading 3, 2026-12-15

Recording only, no change to a behaviour of part A: the owner's answers of Q-068 in "Open questions" 1 and 2, in
"What stays in the Lake", the Example and "Out of scope"; questions 3 to 8 marked known limits; the parts' task
numbers; Part B's limit paragraph, its confirm step's words on the graph's objects and AC-16's bullet that the request
page's help names the limit. Read by the two reviewers of the records change, not by a Verifier.

### Edits after SPEC-113, 2026-12-15

SPEC-113 (the describing model reads the file's names) is built before part A and keeps the names of a content's
files in a table of its own in `door.sqlite3`, schema 10. Three edits here change part A's behaviour as its Verifier
passed it:

- step 4 erases that table's rows with the item, and AC-6's invented item X has such a row;
- part A3's schema is 11, not 9 (9 is a parallel line's change, 10 SPEC-113's: the migrations run in the order the
  changes are merged), so AC-6's migration starts from a store of schema 10;
- step 3: after a forget, the server submits each kept content that the forgotten file held again, with the names of
  its remaining holders, so the forgotten file's name leaves the pipeline's list; the content's summary may still name
  it until it is described again, a limit SPEC-113 states. Part A2 (T-133) builds this, and SPEC-113's AC-1 (its
  forget clause) and AC-10 are checked there and in part A3 (T-134).

A Verifier reads these edits with parts A2 and A3 before T-133 and T-134 are built.

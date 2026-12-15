---
id: DEC-100
title: Forget a file erases, from this machine's stores only, what was made of any of its versions that no other file holds, and cleans them; the record lives in a local server file, nothing is written to the Lake, and a person confirms in the web app
status: accepted
date: 2026-12-15
decided_by: owner for the action and its bounds (Q-067, 2026-12-15) and for the graph's Lake objects and the confirmation's limit (Q-068, 2026-12-15); the product session for the first slice's scope (2026-12-15); architect for the design
---

## Context

T-130, SPEC-112. A file gone from its watched folder keeps every copy made of its bytes: the blob, the pipeline's note,
the search index's passages, words and vectors, the graph's facts, drafts and quotes. Nothing in the code erases any of
them, and the records say so on purpose ("Nothing is deleted for good", `docs/model.md`). The owner chose on 2026-12-15
(Q-067, option (a)): "Add 'Forget file'". "Gone" stays history; a separate, confirmed, irreversible action erases what
was made of the file's bytes that no one else holds and cleans the stores; over MCP it must not act without a person's
explicit confirmation; the log names what was forgotten by identifier only; the Lake's version history, which syncs to
devices, is a separate question for later.

The product session read that answer the same day and narrowed the first slice: only this machine's stores (the blob if
no one else holds it, the pipeline's note, search's passages, vectors and words, the graph's facts and drafts, then
cleaning); the file's Lake object and its versions stay as the record that the file was; no new sync event; whatever
changes the Lake's protocol or the devices goes to the owner. It also asked to build the bottom layer first (the erase
and the marker sweep), and the person's way in next.

Criteria: nothing a forget covers is served or made again on this machine, even when a module is down midway; nothing
another file still needs is lost; an agent alone can never complete a forget; the stores' own files stop holding the
text; nothing is written to the Lake; one code path, testable with invented data.

## Options

**Which contents.**
- The current version only. Lost: the earlier versions are the same file's bytes, and `versions: "all"` would still
  return the file's older text.
- Every version this machine knows, erasing a content only when no other file holds it as any version, current or
  earlier, in or out of the trash, gone or uploaded. A forgotten file holds nothing. Chosen. The server's own copy of
  the history (`sync.sqlite`) knows every version, since only this server records files and their bytes; nothing from
  another device is needed.
- Every version, whatever other files hold. Lost: it would take another file's bytes or past without that file being
  asked about.

**What may be forgotten.**
- Any file. Lost: a watched file still in its folder has its bytes there; the next change makes everything again.
- A gone file, a file of a folder no longer watched, and an uploaded file, in or out of the trash. Chosen.
- Only a file in the trash. Lost: the web app has no trash page, so the file's page could not offer it.

**Where the fact "forgotten" lives.**
- A new Lake event `v1.FileForgotten`, synced to every device (the first draft of this record). Deferred: it changes the
  Lake's sync protocol and what devices hold, which the owner kept for later. It is SPEC-112's Open question 1.
- A server record, `forget.sqlite`, in the workspace's data directory, read by every path through one in-memory view.
  Chosen. Its cost: every place that serves, hands on or matches a file must ask it, since the Lake looks unchanged;
  another device does not learn of the forget and gets `410` from this server for the bytes and the note.

**The graph's Lake objects.**
- Withdraw the assertions and trash the emptied objects and the source node with existing operations. Lost for now: it
  writes the Lake, which this slice does not.
- Erase only `graph.sqlite`. Chosen. The search answer's graph join reads that store, so C's facts leave answers; the
  Lake objects stay visible in the app's Lake views, with their quote values, until T-139 moves them to the trash
  with existing operations (the owner's answer of Q-068, "Move to trash"), without a new sync event.

**The graph's rows that a kept content shares.** An assertion row keeps the quote and source of the batch that first
made it; later batches only add `asrt_made_by` rows.
- Keep such rows as they are. Lost: C's quote stays in the store although another content asserts the same thing in
  its own words, and the marker sweep cannot pass.
- Erase them. Lost: the other content's fact goes too.
- Rewrite them to the earliest remaining batch, with that batch's own quote from its stored batch, or none. Chosen.
  Forms and names that only C's runs gave go likewise; a renamed entry or object takes keys computed again from its new
  name, and a definition only C gave is cleared; an inbox entry the owner already decided, and an object the owner set
  up (`owner = 1`), keep their words; the identifier-only `asrt_emptied` and `asrt_retypes` rows of surviving objects
  stay, so their undo keeps working.

**How a person confirms when an agent asks** (Part B).
- MCP elicitation, as `types_apply` asks before it spends money. Lost: the answer comes through the agent's own client,
  which a program can answer, so the server cannot tell a person answered; for spending the loss is capped and a run can
  be stopped, a forget cannot be undone.
- A tool that only files a request, confirmed or declined by a person in the web app, with no MCP tool that confirms.
  Chosen, and kept by the product session. It holds against an agent acting alone or misled by text in a note. It does
  not hold against a program on the owner's devices that calls the app's routes or drives the browser; the server has
  no authentication yet (`LocalOnly.ts`).

**How the first parts are started.** A server service that tests call, and two HTTP routes armed only by a test setting
for the stand, as `MEMORY_OS_FAULT` is for the pipeline, and only when the workspace's models file has layer
`synthetic`, so the setting left on an owner's or a customer's instance arms nothing. No MCP tool. An agent's MCP cannot
reach a forget before Part B, and in Part B only by a request a person confirms in the web app; an agent with a shell on
the machine can call the confirm route, a limit the owner accepted to be named on the request page (Q-068).

**A content whose bytes come back.** One rule: the moment the Lake shows a file that is not forgotten with the content
as its current version, the content leaves the forget, whether it is running or finished. A step in hand for it ends,
no later step runs, the search mark is lifted, and the new file's version is handed on once that step ended. Testing
the blob's presence instead would leave a running forget's mark and hand-off in place.

**How the stores are cleaned.**
- Delete rows only. Lost: SQLite keeps removed bytes in free pages and in the WAL; an FTS5 delete keeps the row's
  terms in the index's segments until a merge.
- `secure_delete` on the erasing connection, with FTS5's own `secure-delete` option on for the search index's deletes;
  then `wal_checkpoint(TRUNCATE)`, the full-text index merged (`optimize`), `VACUUM` and a second checkpoint, each by
  the process that owns the store. Chosen. The two delete options remove the erased rows' bytes and terms at the delete
  and need no disk room; `VACUUM` reaches copies of a note that earlier updates left in free space, at the cost of
  rewriting the file once per batch of forgets. The FTS5 option is turned off again after the erase, since it slows
  every later delete.

**Order and failure.** The record first, so every path refuses from the start; the search mark; the pipeline, with the
work it holds in memory for the digest, before the search index, so neither a queued submission nor the index's
reconciliation can bring a note back; the blob after the pipeline has stopped any work on it; the graph in its job slot,
since it may wait for a running job; the cleaning of each store last, shared by forgets that wait. Every step
idempotent, retried while its module is down, resumed after a restart. The pipeline keeps a high-water mark for its
event numbers, so an erase never moves its feed back.

**How the work is cut.** Six parts that can each be built and checked alone (the server's plan, record and read paths;
the server's steps; the pipeline; the search child; the graph; the stand's sweep), then the person's way in. The
modules' new routes and commands are named in SPEC-112, since the server relies on them. They keep each module's
conventions: the pipeline's `400 usage`, and the graph module's one exit-code table, where 1 means done with refused
claims and 5 a failure; so `forget` fails with 5, and `store clean` names its two new outcomes with the new codes 9
(no room) and 10 (a reader holds the store), added to that table.

## Decision

"Forget file" erases every version's content, as far as this machine knows them, that no other file holds: the blob,
the pipeline item with its receipts and diagnostics, the search rows, the graph store's rows, and the server's own
records; then it cleans each SQLite store. It is allowed for a gone file, a file of an unwatched folder and an upload,
and refused for a watched file still in its folder. Nothing is written to the Lake; the record is `forget.sqlite`, with
identifiers and counts, and every path, the hand-off, the search holders and the folder watch read it, so nothing is
served or made again from an erased content and nothing fails on its missing blob. Parts A1 to A6 build the erase,
started by a server operation and, on a synthetic stand, a test-armed route; Part B adds the web action, the request
page and the MCP request, confirmed by a person in the web app. The owner's words (Q-067): "Add 'Forget file'."

## Consequences

- "Nothing is deleted for good" and the blob store's "Nothing is deleted from it" gain one exception; `docs/model.md`
  and `docs/deployment.md` change with the build. SPEC-094's out-of-scope line about a permanent delete is answered for
  this machine; SPEC-063's `versions: "all"` keeps its meaning, with nothing left to find for a forgotten content.
- The Lake on this machine and every device still holds the file's object, name, paths and version records, and the
  graph's objects with their quote texts. Other devices do not learn of the forget. The graph's objects made only
  from an erased content go to the trash in T-139 (Q-068); the rest is the owner's open question.
- The fact "forgotten" is local: losing `forget.sqlite` would let a forgotten upload be offered to the pipeline again,
  which then fails on the missing blob rather than serving text; a copy of the data directory carries the record.
- Every new path that serves or hands on what was made of a file must read the record; this is one more check beside
  the trash's, in the same module.
- The graph no longer knows the Lake objects it wrote from an erased content; a later file may get a duplicate object.
- The pipeline's store moves to schema 9 (the high-water mark), and a running unit can now be ended for one digest
  through its cancellation check; a reader that ignores the check makes the erase wait up to the unit's limit.
- "A person confirms" holds for agents that reach the app through MCP alone; an agent with a shell on the owner's
  machine can call the confirm route until the app has sign-in.
- Copies at cloud model providers, backups and snapshots, freed disk blocks and browsers' caches are not reached.
- A `VACUUM` takes the time and the free disk room of one copy of each store; a full disk leaves a forget erased but not
  cleaned until a later try.
- The search child gains a route that erases more than `DELETE /v1/notes`; the pipeline gains its first route that
  removes an item, and its event numbers must never be reused.
- Revisit when the owner decides on the file's record in the Lake and on the other devices, or when the app gains
  authentication, which would let the confirmation be bound to a person rather than to the web app.

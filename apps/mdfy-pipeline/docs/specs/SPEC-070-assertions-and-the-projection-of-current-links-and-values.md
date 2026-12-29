---
id: SPEC-070
title: Every changing link and value is kept as an append-only assertion with its valid time and source, and code projects the current ones into a test Lake
roadmap: R-07
status: ready
created: 2026-12-02
updated: 2026-12-10
---

The parallel line of week 50 in the product's plan (product task 316). Product decisions it follows, by their numbers in the product's records: 328 (every extracted link is an append-only assertion, and code projects the current links; its memo's detail defaults hold), 332 (every changing value of an object is an assertion; only the name and aliases are written directly), 326 (one registry of object types and link types, closed first, growing by rule, a key mapped to a Lake ID), 327 (the source content is the middle node), 323 (the Lake is the only truth of objects, written by a module beside the app through the app's operations), 324 (a graph run's ID on every Lake event of the run), 322 (matching in layers; a merge is a link, never an ID rewrite), 329 (week 50: assertions on hand-made claims from the invented "Three months" world, with the bar that no older document overwrites a newer value) and 331 (no orchestration framework). They live in the product's records, outside this repository. The owner answered on 2026-12-02 in the graph-module session that the assertion's status lives in the Lake and code replaces only that value, the Lake keeping every change; that the writer of SPEC-069 hands its links and values to this code as claims already in week 50; and that the module runs without a lock of its own for now.

SPEC-069 (the rest of the graph module: extraction drafts, matching, the writer) is written beside this one. This specification owns everything the two share: the store and its versioning, the Lake client and the test-Lake guard, the registry's format and its base release, the claim hand-off, the assertion and the projection, `history`, and for the whole command `kos-graph` the exit codes, the refusal reasons, the log contract and the fault variable. SPEC-069 adopts these by reference and adds only its own rows. "Shared tables" and "What SPEC-069 builds on" hold the contract in one place.

**Amended on 2026-12-02**, after the specification was set ready, at the request of SPEC-069's Architect; every change adds to the text and none changes a criterion: (1) "Must not change" names SPEC-069's additive `extract_graph` job in the pipeline's `model_config.py` as the one exception; (2) "Registry keys" lists every key of `base.toml` `0.1` and of the Assertion's properties, and the vocabulary type of State is keyed `state_vocabulary`, since the value class holds the key `state` and keys are unique across tables; (3) SPEC-069 adds the read tools `processing` and `read_note` to `lake.py`; (4) an `origin: code` claim may carry any quote of the note with its rule; (5) events emitted inside `enter_batches` carry `run` when one is given; (6) the log contract allows `operation_id`; (7) AC-2 expects the version of the code's last migration step, which is 2 when SPEC-069's step is built too; after the acceptance of 2026-12-02: (8) the first writing command creates the store, `store info` only opens one (AC-2); (9) the key's time kind is the member's Lake name, and `history` gives each source's key; (10) AC-13's step (3) withdraws every assertion of the file with that core; (11) the map gets a paragraph, not a row; (12) `history` gives statuses as of today; (13) a resumed assertion keeps the Run of the run that began it; (14) `held` counts hold decisions; (15) a read whose fitted slope is negative gets no prediction; (16) `note_epoch` accepts 0 and refuses only a negative or non-integer value (`bad_source`), since the pipeline's epochs start at 0.

**Changed on 2026-12-10 (read and ready, READING.md round 4):** by SPEC-069 amendment 37 (an object whose every assertion a complete batch withdrew goes to the trash after step 4, and a claim that names such an object restores it in step 1; the table `asrt_emptied`; the output line's `objects_trashed`, `objects_restored`, `empty_kept`; the events `OBJECT_TRASHED`, `EMPTY_KEPT`, `OBJECT_RESTORED`), and by SPEC-074 Amendment 6 (a `lake_id` declaration with `type` and `retype_from`, the retype in step 1, the table `asrt_retypes`, the membership's projection reason, the output line's `objects_retyped`, `retypes_skipped`). After their reading, on the same day: `history` gains `type_changes` and `trash_changes`; the order in step 1 is restore, retype, guarded rename, aliases; a link left out of range by a retype stays claimed while its widening waits. After the second reading: `asrt_status_changes` gains `reason`, `entry` and `basis`; a rejected widening and a retype's undo withdraw at once, with that reason; the trash ledger records a hold. By SPEC-069 amendment 39, also on 2026-12-10, the `as_written` check reads the quote's plain view as well. The lines they change carry their marks; those amendments hold the full text.

## Current state (checked in the code at `fbc04d2`)

- No graph code exists in the repository: no `apps/graph/`, no assertion type, no projection.
- The app's MCP tools that write the Lake are `create_object`, `create_type`, `create_property`, `add_property`, `rename`, `set_type`, `add_value`, `replace_value`, `remove_value`, `set_text`, `trash` and `restore`; the read tools are `get_object`, `list_objects`, `list_types` and `get_properties` (`apps/server/src/Mcp.ts:132-358`, `docs/mcp-schema.md:26-38`). Tools take IDs, never names. No tool reads history, adds one of several types to an object (`docs/mcp-schema.md:252`), or finds an object by its name.
- `add_value` takes `{objectId}`, `{number}`, `{date}` or `{text, formatId}` (`Mcp.ts:272-306`). Adding an object, number or date the property already has commits nothing; a text is a new text object on every call (`docs/mcp-schema.md:50`, `:245`). A number is digits with an optional `-` and a decimal point, a date `YYYY-MM-DD`; equal numbers or dates are one object (`:54`). `replace_value` links the new value in the old one's place and trashes the old relation in one commit (`:57`). A text holds at most 4,096 code points (`docs/model.md:232`). A `#date` is a day with no time (`docs/model.md:253`). `create_type` and `create_object` commit one event each (`docs/events.md:151,155`).
- A relation's ID is a UUIDv5 of its class and its two objects, so a pair is linked once per relation class (`docs/model.md:150`); a property's value may be any object that exists and is not in the trash, a property or a type included: the link check refuses only a missing or trashed object, and only the system classes *fields* and *expected types* restrict their places (`packages/lake/src/operations/internal/links.ts:17-51`). Files and folders are elements of `#thing` (`docs/model.md:124-125`, `:226`).
- The Lake's history records when a change was made, not when it was true (`docs/model.md:97`). Every event's payload carries `at`, `channel`, `client`, `person` and `operation`, and `run` only when the caller has one (`packages/lake/src/Lake.ts:97-108`, `Schema.ts:189-196`). Over MCP, `client` is the name the client reports in `initialize` (`clientInfo.name`) and `run` is always empty (`Mcp.ts:376`; `docs/events.md:26-28`).
- The server keeps every event in `<DATA_DIR>/sync.sqlite`, table `events` (`seq_num`, `name`, `args` as JSON, `received_at`; `apps/server/src/SyncHistory.ts:39-49`), and its own copy of the Lake in `<DATA_DIR>/lake/` (`docs/development.md:75-77`). The server's copy commits with durability `disk` and waits until the commit is confirmed upstream (`apps/server/src/ServerLake.ts:67`, `Lake.ts:124-128`).
- `/mcp` answers on `127.0.0.1` only and refuses every request with an `Origin` header (`docs/development.md:25-26`, `:108`; `Mcp.ts:569-570`). The Streamable HTTP protocol versions `2025-11-25`, `2025-06-18` and `2025-03-26` are accepted (`Mcp.ts:569`). A standard-library client of this endpoint was used by an earlier product experiment (one `initialize`, the `mcp-session-id` header, JSON or event-stream answers, about 5.75 ms a call on an empty Lake).
- `PIPELINE_DISABLED=true` and `SEARCH_DISABLED=true` start the server without the pipeline and the search child (`docs/development.md:43-45`).

## What we build

### Words

- An **assertion** is a Lake object of type Assertion that records one claim: a subject, a relation, a value, the time it was true, its source, the run that entered it, the day it was recorded and a status. It is a sign that describes a state of its subject, in the words of `docs/ontology.md`. Its content is written once; only its status is replaced, by code (the owner's answer of 2026-12-02 in the graph-module session).
- A **claim** is what a producer hands in: one statement of one source, with its dates *as written*.
- A **class** is an entry of the registry: an object type, a link class (its values are individuals) or a value class (its values are numbers, dates, texts or members of a fixed vocabulary). Each link and value class is one Lake property recorded on its subject types.
- A **group** is what one current value is computed for: (subject, class) for a single-valued class; (subject, class, value) for any other class.
- The **projection** is the plain current value of every group, written into the Lake by this module's code only, as the value of a class's property on its subject.
- A **test Lake** is a Lake that this module marked itself when it was new and empty, bound to one store folder.
- **Content ID**, **note content ID** and **epoch** are those of SPEC-061. **Today** is the date the projection is computed for. **Valid time** is when a value was true in the world; `history` answers by valid time, not by what was known on that date.

### Choices made where the decisions left room

1. The status is the one value of an assertion that changes. Code replaces it with `replace_value`, so the Lake's own history keeps every status (the owner's answer of 2026-12-02 in the graph-module session).
2. The name and aliases are identity, written directly (product decision 332): the name once, at creation, from the declaration; every other name a later declaration gives is only added as an alias. No class writes into a name, which is what blocks the earlier experiment's third overwrite path. The world's change of a company's name is therefore not entered as assertions; keeping a history of names is an open question for the owner.
3. The run ID travels on every Lake event of a command as the MCP client's name, `kos-graph/<run ID>`, since the app's MCP has no `run` argument yet. This is an interim departure from product decision 324 ("carries its ID in `run`"), which foresaw the notice to the app's author.
4. A Lake is proven to be a test Lake by a marker this module writes only into a new, empty Lake, and binds to its store folder; every write command needs that marker and the flag `--test-lake`.
5. Withdrawal works per source file: the latest complete batch of a file says everything the file now claims.
6. The key → Lake ID map of the registry is kept per Lake in the store, since each Lake gives its own IDs; the registry file holds the types and classes.
7. `history` reads the assertions from the Lake, not from the store, so it shows what the Lake holds.
8. A contradiction holds the projection: the value the Lake shows stays until a claim that no one contradicts wins (the memo's default that product decision 328 keeps: "the projection keeps the last confirmed value"). The value held therefore depends on the order the sources arrived in: had the data room arrived before the pitch deck in the invented world, 36400 would be held instead of 42000.
9. The invented world's claims are built by a script from the world file and the documents' text; only the choice of a line where several hold the fact's words, the dates written in it, and the named exceptions come from a small hand-made table outside the repository.

### The module

A new Python project `apps/graph/` (package `kos_graph`, command `kos-graph`, Python 3.14). The code this specification adds imports the standard library only (`sqlite3`, `urllib`, `json`, `hashlib`, `tomllib`, `uuid`, `fcntl`); it calls no model and opens no connection but to the app's `/mcp` on a loopback address. Until the owner allows a lock of the module's own, `apps/graph/` has no `uv.lock` and is run with the pipeline module's interpreter (Python 3.14, with the pipeline's locked environment, which SPEC-069's code needs): from the repository root, `PYTHONPATH=apps/graph/src apps/mdfy-pipeline/.venv/bin/python -B -m kos_graph <command>`. Its `pyproject.toml` declares the package with `package = false` under `[tool.uv]` and no build system, so nothing fetches a build backend. Tests run with the same interpreter's `pytest` (`-m pytest apps/graph/tests`), the runner SPEC-069 uses too.

### The store

One SQLite file `graph.sqlite` in the folder `--data DIR` (created with the folder when missing), in WAL mode with foreign keys on.

- `meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)`: `schema_version` (an integer as text), `store_id` (UUIDv7), `created_at` (ISO UTC), and, once marked, `test_lake_marker` (the marker's UUID) and `test_lake_marked_at`.
- **Versioning.** Migrations are one ordered, append-only list of named steps in `kos_graph/store.py`; a committed step is never edited. This specification's step is `0001_store_and_assertions` (version 1); SPEC-069 adds its own step after it and the version rises by one per step. Opening a store applies the missing steps in one transaction (`STORE_MIGRATED`); a store whose version is higher than the code knows is refused and left untouched (exit 5, `STORE_REFUSED reason=too_new`).
- **Prefixes.** This specification's tables start with `asrt_`; SPEC-069's with `draft_`, `idx_` and `run_`; `meta` is shared. `asrt_runs` is the one table of command runs; SPEC-069's note runs are its own.
- **One writer.** A command that writes takes an exclusive `flock` on `graph.lock` beside the file for its whole run; a second writer is refused at once (exit 3, `STORE_REFUSED reason=in_use`). `history` and `store info` open the file read-only and take no lock.

The `asrt_` tables (step `0001`):

| Table | One row per | Columns |
|---|---|---|
| `asrt_registry_ids` | registry entry mapped on one Lake | `lake_marker`, `kind` (`object_type`, `link_class`, `value_class`, `member`, `assertion_property`), `key`, `lake_id`, `partner_id` (a property's partner, else null), `registry_version`, `mapped` (`created` or `found`), `at`; key (`lake_marker`, `kind`, `key`) |
| `asrt_refs` | producer reference on one Lake | `lake_marker`, `ref`, `lake_id`, `type_key`, `run_id`, `at`; key (`lake_marker`, `ref`) |
| `asrt_batches` | batch received | `batch_id` (integer), `run_id`, `lake_marker`, `file`, `content_id`, `note_epoch`, `note_content_id`, `reference_rule`, `reference_date`, `complete`, `claims`, `refused`, `digest` (SHA-256 of the batch's canonical JSON), `received_at` |
| `asrt_assertions` | assertion | `key` (primary), `core`, `lake_marker`, `lake_id` (null until created), `state` (`pending`, `written`), `subject_id`, `relation_key`, `relation_kind` (`link`, `value`, `membership`), `value_kind`, `value`, `valid_from`, `valid_to`, `time_kind`, `precision`, `as_written`, `reference_date`, `reference_rule`, `origin`, `rule`, `file`, `content_id`, `note_epoch`, `unit`, `byte_range`, `quote`, `run`, `recorded_on`, `status`, `entry_order` |
| `asrt_made_by` | assertion and batch that made it | `key`, `batch_id` |
| `asrt_status_changes` | status change | `key`, `old`, `new`, `run_id`, `at`; *[SPEC-074 Amendment 6, 2026-12-10]* `reason` (`widening_rejected`, `retype_undone`), `entry`, `basis`: null for every other change. A row whose `old` and `new` are the same changes no status; its `reason` keeps what an entry saw of that fact's value on the page: `set_by_hand`, `removed_by_hand`, `programs_own`, `object_in_trash` |
| `asrt_contradictions` | contradicted pair, once found | `key_a`, `key_b` (`key_a` < `key_b`), `run_id`, `at` |
| `asrt_retypes` *[SPEC-074 Amendment 6]* | retype of an object | see that amendment, item 7 |
| `asrt_emptied` *[SPEC-069 amendment 37]* | object trashed for having no current assertion | see that amendment, item 2 |
| `asrt_runs` | command run | `run_id` (primary), `command`, `started_at`, `ended_at`, `outcome`, `summary` (the JSON of the run's output line) |

The store is the module's manifest and a mirror of what it wrote; the Lake is the truth (product decision 323). A row of `asrt_assertions` is `written` only after every value of the assertion is confirmed in the Lake.

### The Lake client and the test-Lake guard

`kos_graph/lake.py` speaks the app's MCP over Streamable HTTP with `urllib`: `initialize` with protocol `2025-06-18` and `clientInfo {name: "kos-graph/<run ID>", version: <package version>}`, then `notifications/initialized`, then `tools/call`; it sends no `Origin` header, keeps the `mcp-session-id`, reads an answer as JSON or as the last `data:` line of an event stream, and ends the session with `DELETE /mcp`. A URL whose host is not `127.0.0.1`, `::1` or `localhost`, or whose scheme is not `http`, is refused before any connection. Each call has a deadline of 30 s. The client records each call's tool and wall time.

```python
client = LakeClient(url, run_id)                 # read tools only: get_object, list_objects, list_types, get_properties
writer = open_test_lake(client, store, test_lake=True)   # the guard; raises TestLakeRefused(reason) and writes nothing
writer.create_type(...), writer.create_object(...), writer.create_property(...), writer.add_property(...),
writer.rename(...), writer.add_value(...), writer.replace_value(...), writer.remove_value(...)
# each returns the tool's structuredContent; isError raises LakeRefused(message); a JSON-RPC error LakeProtocolError;
# a connection failure or deadline LakeUnreachable; a URL that is not loopback LakeAddressRefused (before connecting)
client.timings   # {tool: [seconds, ...]}
client.close()
```

SPEC-069 adds to `lake.py` the read tools `processing` and `read_note`, whose answers are text items without `structuredContent` (`docs/mcp-schema.md`); the client returns their parsed text as SPEC-069 says.

The write tools exist only on the object `open_test_lake` returns, so no write can be sent before the guard has passed. Every write logs `LAKE_WRITE`.

**Marking.** `kos-graph lake mark-test --url URL --data DIR --new-empty-lake` marks a Lake once, right after its server's first start and before a folder is added or anything is created in it:

1. the store folder has no `test_lake_marker` yet, else `store_already_bound`;
2. the Lake is new and empty: `list_objects` (`#thing`) returns no object (files and folders are elements of `#thing`, so a Lake with a watched folder is not empty) and `list_types` returns no type whose ID does not start with `system:`, else `lake_not_empty`;
3. it creates the type `kos-graph test lake` under `#thing` and one object of it named `test-lake:<marker UUIDv7>`, and records the marker in `meta`.

**Amended 2026-12-23: marking a Lake in use.** The empty-Lake rule above guarded a test store against an accident; on an ordinary install the owner's own Lake is the right one, and the graph reads files and makes its own types, so a folder, a file, a text, an object of `#thing` or a property does not stand in its way. `lake mark-test --with-files` marks such a Lake, and `--new-empty-lake` keeps the rule, its codes and its two writes (exactly one of the two options is given, else exit 2). With `--with-files` the first case that fits decides: the address and the graph folder of different workspaces, `other_workspace`, before the store is made; the server's own graph folder without its store (its `inbox_list` answers `graph_not_set_up`), `other_folder`; a bound store whose Lake holds one mark with one object naming it, `already` (nothing written), else `store_already_bound`; no own type (any type outside the trash whose ID does not start with `system:`), the mark is made (`new`); the mark alone with no object, its object is made (`resumed`); the mark alone with one object `test-lake:<UUID>`, the store takes that UUID with no write (`adopted`); two marks, two objects or another name, `marker_ambiguous`; the mark with other own types, `other_graph`; own types without the mark, `own_types` (the number in the log). Every refusal of the command adds `message` to its output line, and `store_already_bound` adds `mark_type` and `mark_object`; `TEST_LAKE_MARKED` has `how`. The guard before every write is not changed.

**The guard.** Every command that writes the Lake, SPEC-069's `process` and `serve` included, takes `--test-lake` and calls `open_test_lake` before its first write. It passes only when: the flag was given (else `flag_missing`); the URL is loopback (else `not_loopback`); the store has a marker (else `store_not_bound`); `list_types` holds exactly one type named `kos-graph test lake` (none: `no_marker`; more: `marker_ambiguous`); and `list_objects` of that type holds exactly one object, named `test-lake:<the store's marker>` (another name: `marker_mismatch`; more than one: `marker_ambiguous`). A refusal ends the command with exit 4 and no write tool called. The marker is also the Lake's identity in every `asrt_` table (`lake_marker`). After the guard, every writing command ensures the registry (below) before its first other write.

It protects against an accident: a command pointed at the wrong port, at the owner's own Lake, or at another stand's Lake. It is not a protection against a person who marks a new Lake on purpose. Writing to a Lake that is not a test Lake is not offered by this specification; it waits for the volume measurement (product decision 329).

### The registry

A TOML file of format `kos-graph.registry/1`. The base registry is `apps/graph/registry/base.toml`, version `0.1`; `--registry FILE` (repeatable) adds extension files, such as the invented world's. Keys are unique across all files given.

```toml
format = "kos-graph.registry/1"
version = "0.1"                    # the release; a release only adds

[[object_type]]
key = "person"                     # stable: [a-z][a-z0-9_]{0,63}; never removed or renamed
name = "Person"                    # the Lake type's name when this module creates it
parent = "thing"                   # "thing" (the Lake's #thing) or another object_type key
aliases = ["people", "Человек"]    # other names; a Lake type with one of them may be mapped (below)
since = "0.1"
system = false                     # true: a vocabulary or a type only this module's code uses; it records no Aliases

[[link_class]]
key = "member_of"
name = "Member of"                 # the Lake property on the subject; the app names its partner "<name> of"
subject_types = ["person"]         # where the property is recorded; its subtypes show it too
object_types = ["organization"]    # the expected type when exactly one; an empty list: any individual
single_valued = false              # the single-valued mark: data, read by the projection
since = "0.1"
aliases = []

[[value_class]]
key = "state"
name = "State"
subject_types = ["task", "project"]
value_kind = "objects"             # objects (members of object_types), numbers, dates or texts
object_types = ["state_vocabulary"]  # only with objects
single_valued = true
since = "0.1"

[[member]]                         # a fixed individual this module creates, such as a state
key = "state.open"                 # a member key: <prefix>.<name>, each part [a-z][a-z0-9_]*
type = "state_vocabulary"
name = "open"
since = "0.1"
```

Refused, with exit 6 and nothing written (`REGISTRY_REFUSED` with `reason` and the entry's `key`): `unknown_field`, `bad_format`, `bad_key`, `duplicate_key`, `unknown_parent`, `cycle`, `unknown_type` (in `subject_types`, `object_types` or a member's `type`), `object_types_not_objects`, `since_after_version`, `reserved_key` (`thing`, `name`, `aliases`), `name_collision` (two classes of one name recorded on one subject type). A registry whose version is lower than the version already ensured on this Lake is refused `registry_older_than_lake`. The value class `aliases` (texts, not single-valued) is built in: written only by identity code, recorded on every object type that is not `system`, never named by a claim.

**The base registry `0.1`** holds every entry both specifications use, so that both ship before the first ensure on any Lake; a later entry raises the version.

| Kind | Entries |
|---|---|
| Object types | Person; Organization; Product; Work, and under it Project, Task, Meeting and System work; Content, and under it Meeting recording. System: Assertion; the vocabularies State, Assertion status, Time kind, Date precision, Reference rule |
| Link classes, none single-valued | Participant of (Person → Work); Part of (Work → Project); Assigned to (Task → Person); Member of (Person → Organization); About (Work → Product); Records (Content → Meeting); Mentioned in (Person, Organization, Product, Work → Meeting, Content; no expected type); Same as and Possibly same as (Person, Organization, Product, Work, Content → any individual: recorded on these five types, no expected type) |
| Value classes, single-valued | State (Task, Project; members of State); Due date (Task; dates); Role (Person; texts); Date (Meeting; dates) |
| Members | State: open, in progress, active, paused, done, cancelled. Assertion status: current, superseded, contradicted, withdrawn. Time kind: starts, ends, holds at, starts and ends. Date precision: day, month, year. Reference rule: document date, meeting date, modified time (weak), none |

A Role is single-valued: a person's current role is one statement; two roles held at once by one person show as a contradiction, which the run's summary names (Open questions).

**Registry keys** of `base.toml` `0.1`, the strings both specifications and the build use (the Lake name in brackets):

| Kind | Keys |
|---|---|
| Object types | `person` (Person), `organization` (Organization), `product` (Product), `work` (Work), `project` (Project), `task` (Task), `meeting` (Meeting), `system_work` (System work), `content` (Content), `meeting_recording` (Meeting recording); system: `assertion` (Assertion), `state_vocabulary` (State), `assertion_status` (Assertion status), `time_kind` (Time kind), `date_precision` (Date precision), `reference_rule` (Reference rule) |
| Link classes | `participant_of` (Participant of), `part_of` (Part of), `assigned_to` (Assigned to), `member_of` (Member of), `about` (About), `records` (Records), `mentioned_in` (Mentioned in), `same_as` (Same as), `possibly_same_as` (Possibly same as) |
| Value classes | `state` (State), `due_date` (Due date), `role` (Role), `date` (Date); built in: `aliases` (Aliases) |
| Members | `state.open`, `state.in_progress`, `state.active`, `state.paused`, `state.done`, `state.cancelled`; `assertion_status.current`, `assertion_status.superseded`, `assertion_status.contradicted`, `assertion_status.withdrawn`; `time_kind.starts`, `time_kind.ends`, `time_kind.holds_at`, `time_kind.starts_and_ends`; `date_precision.day`, `date_precision.month`, `date_precision.year`; `reference_rule.document_date`, `reference_rule.meeting_date`, `reference_rule.modified_time_weak`, `reference_rule.none` (each member's Lake name is the name the base registry table gives it) |
| Assertion's properties (kind `assertion_property`) | `assertion.subject`, `assertion.relation`, `assertion.object`, `assertion.number`, `assertion.date`, `assertion.text`, `assertion.valid_from`, `assertion.valid_to`, `assertion.time_kind`, `assertion.precision`, `assertion.as_written`, `assertion.reference_date`, `assertion.reference_rule`, `assertion.source`, `assertion.quote`, `assertion.run`, `assertion.recorded_on`, `assertion.key`, `assertion.status` |
| Reserved | `thing`, `name`, `aliases` |

**Ensuring the registry on a Lake** (`kos-graph schema ensure`, and the start of every writing command after the guard): for each object type in parent order, a type already mapped in `asrt_registry_ids` is checked with `get_object` (missing or trashed: `registry_id_missing`, exit 5); otherwise `list_types` is searched for a type under the parent's Lake type whose name equals `name` or one of `aliases` after trimming and case folding: exactly one is mapped (`found`), more than one is refused (`ambiguous_type`, exit 6), none is created. For each link and value class: a property of that name among `get_properties` of the first subject type is mapped, else `create_property` on the first subject type with the value kind and, for objects with exactly one object type, its expected type; `add_property` on each further subject type. Each member is created once with `create_object` under its type. The Assertion type gets the properties of the table below. A second ensure on the same Lake writes nothing.

### The claim hand-off `kos-graph.claims/1`

A **batch** is the claims of one note of one source version. On the command line a file of JSON Lines holds one batch per line; `enter_batches` takes the same objects in a list.

```json
{
  "format": "kos-graph.claims/1",
  "source": {
    "file": "string, 1-512: the app's file ID of the source version (SPEC-069), or a producer's stable key for the file",
    "content_id": "sha256:<64 lowercase hex>",
    "note_epoch": 1,
    "note_content_id": "sha256:<64 lowercase hex> or null",
    "reference": {
      "document_date": "YYYY-MM-DD or null",
      "meeting_date": "YYYY-MM-DD or null",
      "modified_at": "YYYY-MM-DDTHH:MM:SSZ or null"
    },
    "complete": true
  },
  "objects": [
    { "ref": "string, 1-256", "type": "<object type key>", "name": "string, 1-1000", "aliases": ["string, 1-1000"] },
    { "lake_id": "<an object the Lake has>", "aliases": ["string, 1-1000"] },
    { "lake_id": "<an object the Lake has>", "name": "string, 1-1000", "rename_from": "string, 1-1000", "aliases": ["string, 1-1000"] },
    { "lake_id": "<an object the Lake has>", "type": "<object type key>", "retype_from": "<object type key>", "aliases": ["string, 1-1000"] }
  ],
  "claims": [
    {
      "origin": "model",
      "subject": { "ref": "..." },
      "relation": "<link class, value class or object type key>",
      "object": { "lake_id": "..." },
      "value": { "number": "42000" },
      "time": [ { "as_written": "from 1 October", "kind": "starts" } ],
      "unit": "string, 1-128, or null",
      "byte_range": [1200, 1388],
      "quote": "string, 1-4096 code points, or null",
      "rule": "string, 1-64; only with origin code"
    }
  ]
}
```

- **Objects.** *[SPEC-074 Amendment 6]* A `lake_id` declaration may also carry `type` and `retype_from` together (see that amendment, item 6). A declaration `{ref, type, name, aliases}` names a new object; `enter` creates it if its `ref` is unknown on this Lake, and only `enter_batches` creates the individuals a producer declares (the mark and the registry ensure create only the marker and the registry's own objects). A declaration `{lake_id, aliases}` adds aliases to a known object. A declaration of a known `ref` with another name adds that name as an alias: it never renames (product decision 332). *[SPEC-069 amendment 35]* One exception, for a name made by code: a `lake_id` declaration may carry `name` and `rename_from` together (one without the other is refused `bad_shape`); `enter` renames the object to `name` with the `rename` write only while its Lake name is exactly `rename_from`, and logs `OBJECT_RENAMED`. A name given since, in the app or by an earlier run, is never overwritten, and no alias is removed. SPEC-069's full note runs use it to replace the content ID they named the content's object by before, while the object still bears that name (product decision 384).
- **References.** `subject` is `{"ref"}` (declared in this batch or an earlier one on the same Lake) or `{"lake_id"}`; `object` is either of those or `{"member": "<member key>"}`, a member of a vocabulary.
- **Relation.** A link class (then `object`, no `value`); a value class (`object` for value kind objects; `value` as `{"number": "<digits, optional - and .>"}`, `{"date": "<as written>"}` or `{"text": "<1-4096>"}` for the others); or an object type key: a membership, with neither `object` nor `value`.
- **Time.** 0 to 2 mentions, each a date as written and its kind: `starts`, `ends` or `holds_at`; at most one `starts` and one `ends`, else `too_many_mentions`; `holds_at` stands alone, else `holds_at_not_alone`. A producer gives no resolved date: there is no field for one. Every `as_written`, and a `value.date`, occurs in `quote` exactly.
- **Unresolved and undated.** `unresolved: true` stands only with a `value.date` that names no single day. `undated: true` stands only beside `unresolved` and without `time`: the value stands beside the day its own note gives for the same deadline. Any other use refuses the file `bad_shape`.
- **Origin.** `model` (the default): `quote` is required. `code`, for a claim made by code (a `records` link, a `participant of` from the note's header, a `possibly same as`, a `mentioned in`): its `rule` always, and either any quote of the note (the header line it comes from or another passage) with that passage's `unit` and `byte_range`, or `quote: null`, and then no `time`.
- **Unit and byte range.** `unit` names the passage (`null` allowed); `byte_range` is an optional `[start, end)` of UTF-8 bytes in the note, `0 <= start < end`. Both go into the assertion's Source; neither is in its key.
- **Complete.** `true` says the batch holds every claim the producer makes from this note version, which lets withdrawal act; `false` only adds.
- **Epoch.** `note_epoch` is an integer of 0 or more, as the pipeline counts it (its first epoch is 0, SPEC-061), and it is stored and written into Source as given; a negative or non-integer epoch refuses the file `bad_source`.
- **Reference dates** come from the note's header (the document's date, the meeting's date) and the file version's modification time; any may be null.

### Dates: from as written to an interval

Each date as written is resolved by code against the claim's **reference date**, taken in this order: `document_date` (rule `document date`), then `meeting_date` (`meeting date`), then the UTC date of `modified_at` (`modified time (weak)`: a program can set it); with none, the rule is `none`, and a claim that needs a reference (undated, or a date without a year, or a relative one) is refused `no_reference`. A claim whose one mention is a `holds_at` with a full day and year (such as a chat line's own timestamp) resolves its `value.date` against that day instead, so that a yearless or relative value in a dated line is read from the line's day. A producer that reads a note hands over a year only from the document's or the meeting's own day. The UTC date of `modified_at` stays the weak reference of a claim that names no date at all; it never gives a year to a date the note writes without one: such a value is handed over as `unresolved`.

The grammar is closed; leading prepositions (`с`, `со`, `от`, `до`, `по`, `на`, `к`, `в`, `за`, `since`, `from`, `until`, `till`, `by`, `on`, `in`, `as of`) and a trailing time of day (`HH:MM`, optionally after `в` or `at`) and trailing spaces and punctuation (`. , ; : ! ?`) are ignored for the day and kept in the text as written, for a value, a mention and a header alike (`22.10.` is read as `22.10`):

| Written | Precision | Day or span |
|---|---|---|
| `YYYY-MM-DD`, `YYYYMMDD`, `DD.MM.YYYY` | day | that day |
| a day and a month name, Russian (genitive) or English, with or without a year (`15 сентября`, `15 September 2026`, `September 15`); `DD.MM` | day | without a year: the year, of the reference year and its neighbours, that puts the day nearest the reference date |
| `YYYY-MM`; a month name alone, Russian (nominative or prepositional) or English, with or without a year (`сентябрь`, `в сентябре 2026`, `September`) | month | the first to the last day of the month; without a year, the nearest such month |
| `YYYY`, `YYYY год`, `в YYYY году` | year | 1 January to 31 December |
| `сегодня`, `today`; `вчера`, `yesterday`; `завтра`, `tomorrow` | day | the reference date, one day before, one day after |

Anything else is refused `date_unresolved`. A value with `unresolved` is not refused. It is stored as the text the note writes. With no reference date, or with `undated`, its validity is unknown: Valid from and Valid to are empty, so it neither outranks nor contradicts a value that names its day. A claim's interval: `starts` sets **Valid from** to the start of its span; `ends` sets **Valid to** to the end of its span; `holds_at` sets both to its span; `starts` with `ends` gives the period (refused `interval_reversed` when it ends before it starts). A claim with no mention **holds at** its reference date: Valid from and Valid to are that day, the time kind is `holds at`; it does not start there. The precision recorded is the coarsest of the mentions (`day` for an undated claim). A `value.date` must resolve to a day for a value class of dates, else `value_date_not_a_day`.

### Entering a batch

`kos-graph enter --url URL --data DIR --test-lake --claims FILE [--registry FILE]... [--today YYYY-MM-DD]` (today: the run's UTC date when not given). The whole file is read and checked first: a line that is not JSON (`not_json`), an unknown `format` (`bad_format`), a missing or malformed `source` field (`bad_source`), `objects` or `claims` not a list (`bad_shape`), an unknown field anywhere (`unknown_field`) — the file is refused, exit 6, nothing written. Then the guard, the registry ensure, and each batch in file order. The library entry is `enter_batches(store, writer, registry, batches, today, run)`; `run` is the ID written into each new assertion's Run (SPEC-069 passes its note run; `enter` passes its own run ID), and every event emitted inside `enter_batches` carries it as `run` when one is given. For each batch:

1. **Identity.** *[SPEC-069 amendment 37]* An object the module trashed for having no current assertion, and that a declaration or claim names, is restored first. *[SPEC-074 Amendment 6]* Then a declaration with `type` and `retype_from` retypes its object, while its Lake type is exactly `retype_from`; then comes the guarded rename, then the aliases. Each declaration: an unknown `ref` is created with `create_object` (name, the type's Lake ID) and recorded in `asrt_refs`; then every alias, and a declared name that differs from the object's Lake name, are added to `Aliases` unless the object's name or one of its aliases has exactly those words. A `lake_id` declaration adds its aliases the same way, after its guarded rename when it carries one *[SPEC-069 amendment 35]*.
2. **Each claim** is checked (below), resolved, and given its **key**: `a1:` and the SHA-256 hex of the UTF-8 JSON array `["kos-graph.assertion/1", subject Lake ID, relation key, value, Valid from or null, Valid to or null, time kind, source content ID]`, the time kind spelled as its member's Lake name (`starts`, `ends`, `holds at`, `starts and ends`), where the value is `["object", Lake ID]`, `["number", n]`, `["date", "YYYY-MM-DD"]`, `["text", words exactly]` or `["member"]`, written with `json.dumps(..., ensure_ascii=False, separators=(",", ":"))`. The number `n` is written with no exponent, no `+`, no leading zeros (one `0` before a point), no trailing fractional zeros and no trailing point, and `-0` as `0` (`1.50` → `1.5`). The time kind refines product decision 328's "subject, relation, object, interval and source content ID": a `starts` and a `holds at` on one day say different things. Its **core** is `c1:` and the same hash without the content ID: what the claim says, whatever its source.
   - A key already `written` on this Lake is **known**: nothing is written for it (`ASSERTION_KNOWN`); a known assertion that was `withdrawn` is **made again** (below).
   - A key `pending` is **resumed**: its Lake object is read with `get_object` (a row with no Lake ID yet is looked for in `list_objects` of Assertion by its name's key prefix, adopted when found, created when not), then only the values it lacks are added (its Run stays the run that recorded it `pending`); a property holding a value twice (an add whose answer was lost) keeps one (`remove_value` on the other; `ASSERTION_REPAIRED`).
   - A new key is recorded `pending` with all its fields, then its object is created (type Assertion; named `<the key's first 16 hex digits> · <class name>: <value, at most 80 characters> (<Valid from>–<Valid to>)`; the prefix lets an interrupted run find it, the rest is for people), its Lake ID recorded at once, its values added in the order of the table below, the status last, and the row set `written` (`ASSERTION_WRITTEN`).
3. **Withdrawal**, for a batch with `complete: true` and no refused claim other than `object_in_trash` (else `WITHDRAWAL_SKIPPED`).
4. **Statuses and the projection** of every group the batch touched (its own claims' groups and those of withdrawn or remade assertions) are brought up to date at once, so that a file of many batches ends in the same Lake state as the same batches entered one per run. *[SPEC-069 amendment 37]* Then each object that an assertion withdrawn by this batch names is moved to the trash when it meets that amendment's conditions (item 2).

A claim is refused, its batch going on and nothing of it written (`CLAIM_REFUSED` with `batch`, `claim`, `reason`): `unknown_relation`, `reserved_relation` (`name`, `aliases`), `kind_mismatch` (an `object` for a class of numbers, a `value` for a link class, either for a membership), `invalid_number`, `text_too_long`, `quote_too_long`, `quote_missing` (a `model` claim without a quote, a `code` claim with neither quote nor rule), `unknown_ref`, `unknown_member`, `object_not_found` (a `lake_id` that `get_object` does not find), `object_in_trash` (the subject or the object is in the trash, where a person put it), `as_written_not_in_quote` (*[SPEC-069 amendment 39, 2026-12-10]* refused only when the mention is in neither the quote as written nor the quote's plain view, which has markdown marks removed and table cells and marked lines as hard boundaries; see that amendment), `too_many_mentions`, `holds_at_not_alone`, `date_unresolved`, `interval_reversed`, `value_date_not_a_day`, `no_reference`, `bad_byte_range`. A subject or value whose Lake type is not among the class's expected types is entered and logged `TYPE_UNEXPECTED`: expected types refuse nothing, as in the Lake.

`enter_batches` returns:

```
{ run_id, outcome, summary: { ...the output line's counts },
  batches: [ { batch, refs: { "<ref>": "<lake_id>" },            // every ref this batch declared or used
               withdrawal: "done" | "skipped_refused_claims" | "not_complete",
               claims: [ { claim, outcome: "recorded" | "unchanged" | "refused",
                           detail: "written" | "resumed" | "remade" | "known" | null,   // null when refused
                           reason: "<a claim reason>" | null,
                           key: "a1:…" | null, assertion: "<Lake ID>" | null } ] } ] }
```

`recorded` means this call wrote the assertion or changed its status (`written`, `resumed`, `remade`); `unchanged` means it was there already (`known`).

### The assertion in the Lake

Properties recorded on the type Assertion (the property's partner, named by the app `<name> of`, shows on the value: a subject lists its assertions under "Subject of"):

| Property | Kind | Values | Holds |
|---|---|---|---|
| Subject | objects | 1 | the subject |
| Relation | objects | 1 | the class's Lake property; for a membership, the Lake type |
| Object | objects | 0–1 | a link's object, or a value of kind objects (a member included) |
| Number, Date, Text | numbers, dates, texts | 0–1, one of them for a value class of that kind | the value |
| Valid from, Valid to | dates | 0–1 each | the interval |
| Time kind | objects (Time kind) | 1 | starts, ends, holds at, starts and ends |
| Precision | objects (Date precision) | 1 | day, month, year |
| Date as written | texts | 0–1 | the mentions as written, in order, joined by ` | ` |
| Reference date | dates | 0–1 | the reference date |
| Reference rule | objects (Reference rule) | 1 | document date, meeting date, modified time (weak), none |
| Source | texts | 1 | `content=<content ID> epoch=<n> unit=<unit or -> bytes=<start>-<end or -> note=<note content ID or -> origin=<model or code> rule=<rule or ->`, then ` file=<file>` |
| Quote | texts | 0–1 | the quote, exactly; none for a `code` claim with `quote: null` |
| Run | texts | 1 | the `run` it was written by |
| Recorded on | dates | 1 | the UTC date it was written |
| Assertion key | texts | 1 | the key |
| Assertion status | objects (Assertion status) | 1 | current, superseded, contradicted, withdrawn; replaced by code when it changes |

Assertion is a system type: it records no Aliases, so it shows exactly these 19 properties. A typical assertion holds 15 or 16 values, 4 to 6 of them texts; product decision 328 estimated 8 to 10. The measurement below says what this costs.

### Statuses and the projection

For each assertion A that is not withdrawn: **lo** is its Valid from (none: earlier than any day), **hi** its Valid to (none: later than any day). Its **asserted span** is [lo, hi] for `holds at` and `starts and ends`, [lo, lo] for `starts`, [hi, hi] for `ends`: an open end is an assumption, not a claim. A **ends explicitly** when its kind is `ends` or `starts and ends`. A is **known at** a day D when lo ≤ D. Its **anchor** at D is lo for `starts`, and the earlier of hi and D otherwise.

**A single-valued group at a day D.** The **winner** is the assertion known at D with the greatest anchor; on an equal anchor, one that does not end explicitly on that day wins over one that does (a change on one day), then the later reference date, then the later entry, then the greater key. The group's value at D is the winner's value, unless the winner ends explicitly and hi is before D: then the value **ended** at hi and the group has none. The **support** at D is every known assertion with the winner's value whose anchor is not before the greatest anchor of a known assertion with another value.

**Contradiction**, only in a single-valued group: two assertions with different values whose asserted spans overlap are both **contradicted**, both kept with their sources; sources are not ranked. A change stated on one day is not a contradiction: when one of the two ends explicitly on the day the other's span begins, they do not contradict.

**Any other group** (a class not single-valued, or a membership): its value holds at D when its winner exists and has not ended explicitly before D. Values of these groups never contradict and are never superseded by another value.

**Statuses**, computed at today for the touched groups, written with `replace_value` on Assertion status only when they change (`STATUS_CHANGED`; the owner's answer of 2026-12-02 in the graph-module session):
- `withdrawn` — set by withdrawal, for every class;
- in a single-valued group: `contradicted` when the assertion contradicts another; else `current` when it is in the support at today or is not yet known at today (a future start); else `superseded`;
- in any other group: `current` while its value holds at today or it is not yet known; `superseded` once its value has ended explicitly.

A new assertion of a single-valued group that is not the winner at today is logged `CLAIM_NOT_CURRENT` with `reason` (`older_valid_time`, `contradicted`, `ended`) and the winner's key. A pair found contradicted for the first time is recorded in `asrt_contradictions` and logged `CONTRADICTION_FOUND` in that run only.

**The projection at today**, written only by this code:
- a single-valued link or value class: when the winner at today is contradicted, the projection **holds**: the property keeps the value it shows, and nothing is written (`PROJECTION_HELD reason=contradicted`); when it shows more than one value, it keeps the person's, or the first in its order when all are the program's, and the others are removed with `remove_value`, so a held single-valued property never holds two values; a contradicted side never becomes the projected value by itself. Otherwise the property holds exactly the group's value, or nothing when it has none or ended: `add_value` when empty, `replace_value` when another value stands, `remove_value` on every further value of the program's own. A value a person set, in the app or through an agent, stays (`PROJECTION_HELD reason=set_by_hand`), and a field a person cleared stays empty (`reason=removed_by_hand`), whatever later readings say, until the person acts there again. Before an entry changes a fact or the page of a place, it compares the page with what the program's last entry left there, computed with these rules from the facts and the day of that entry, and notes a person's work in `asrt_status_changes`. An entry that left the place as it was (no fact had begun, or a contradiction) is passed over for the one before it, 50 at most; `project` counts as an entry; an entry that was cut off proves only what is the same whether it reached the page or not. Where nothing is proven, a missing link is written and a value that was once the program's counts as the program's. A value a person sets back to the one the facts give is the program's again. A value already standing is not written again: objects, numbers and dates are compared by ID, texts by their words;
- any other link or value class: each value of a group of this module that holds at today is on the property, and each value of a group that no longer holds is removed; a value no assertion speaks of is left alone. A link a person removed stays removed and a link a person added stays, whatever later readings say; a removed link put back while a fact still states it is the program's again;
- a membership: not written, since no tool adds one of several types (`PROJECTION_SKIPPED reason=no_add_type_tool`, *[SPEC-074 Amendment 6]* `reason=type_set_by_identity`: a type is written only by a retype in step 1); its assertions are kept and `history` reads them;
- an assertion not yet known at today changes nothing until a run on or after its start; `kos-graph project` brings every group up to today.

### Withdrawal

A complete batch of file F says everything F now claims. Every assertion that is not withdrawn, that some batch of F made, and whose core is not among this batch's cores, is **withdrawn** (`WITHDRAWN`), unless another file has made it in a batch that no later complete batch of that file contradicts by leaving its core out. A withdrawn assertion stays in the Lake with all its values and status `withdrawn`; it no longer takes part in the groups. An assertion whose key a later batch makes again returns to the status the rules give it (`ASSERTION_REMADE`). The same content in a new epoch is a batch of the same file: what it repeats is known, what it drops is withdrawn. A batch with `complete: false`, or with a refused claim, withdraws nothing; a claim refused as `object_in_trash` does not count here: every fact of this file with its subject, relation and value is kept, whatever its dates, and the others are withdrawn. *[SPEC-074 Amendment 6]* A link that a retype left out of its class's range is claimed again by every later batch while its widening waits, so withdrawal does not remove it. When the owner rejects that widening, `inbox reject` (which then needs `--mcp URL --test-lake`) withdraws its assertions at once, in its own run, with the reason `widening_rejected`, and brings their projection up to date. A `retype undo` withdraws the links of the new type's own classes with the reason `retype_undone` (see that amendment, items 8 and 9).

### `history`

`kos-graph history --url URL --data DIR (--object LAKE_ID | --ref REF) --as-of YYYY-MM-DD [--all] [--json] [--registry FILE]...` reads only: no guard, no lock, no write. It reads the object and every assertion listed under its "Subject of" with `get_object`, takes their fields and statuses from the Lake, applies the rules above at the date asked, and reads the projected properties. `as_of` is valid time: the answer says what the assertions say was true on that day, from documents of any date, not what was known then. Its answer, with `--json` one JSON object on stdout:

```
{ run_id, as_of, object: {id, name, aliases},
  classes: [ { key, name, single_valued,
               values: [ { value, valid_from, valid_to, time_kind, precision, status,
                           sources: [ { assertion, key, content_id, note_epoch, unit, byte_range, note_content_id, file,
                                        origin, rule, quote, as_written, reference_date, reference_rule, run,
                                        recorded_on } ] } ],
               contradicted_by: [ { value, ..., sources: [...] } ],   // the other side when the value given is contradicted
               ended: "YYYY-MM-DD" | null,
               projected: [ <the values the Lake property shows now> ] } ],
  all: [ { assertion, class, value, status, valid_from, valid_to } ],  // with --all: every assertion of the object
  type_changes: [ ... ],    // [SPEC-074 Amendment 6] from asrt_retypes; see that amendment, item 7
  trash_changes: [ ... ]    // [SPEC-069 amendment 37] from asrt_emptied; see that amendment, item 2
}
```

`values` holds the value of each group at the date; each `status` is the assertion's status as of today, as the Lake holds it, whatever date is asked (the date chooses the values, not the statuses) (for a single-valued class at most one, its sources being the support at the date); a withdrawn assertion is never a value or a source. Without `--json` the same is printed as lines for a person. An object the Lake does not have is refused (exit 6, `object_not_found`); an object with no assertion answers with empty `classes`.

### Commands

| Command | Writes | What it does |
|---|---|---|
| `lake mark-test --url --data --new-empty-lake` | marker | marks a new, empty Lake |
| `lake check --url --data --test-lake` | nothing | runs the guard only |
| `schema ensure --url --data --test-lake [--registry]...` | schema | maps the registry onto the Lake |
| `enter --url --data --test-lake --claims FILE [--registry]... [--today]` | identity, assertions, statuses, projection | enters batches |
| `project --url --data --test-lake [--registry]... [--today]` | statuses, projection | recomputes every group of the Lake |
| `history ...` | nothing | above |
| `store info --data` | nothing | the store's version, marker and counts, as JSON |

Stdout holds one JSON line at the end of a writing command: `run_id`, `command`, `outcome`, `batches`, `claims`, `refused`, `objects_created`, `aliases_added`, `assertions_written`, `assertions_known`, `resumed`, `repaired`, `remade`, `withdrawn`, `status_changes`, `projection_writes`, `held` (the number of hold decisions in the run: a group held in two batches counts twice), `contradictions` (each `{subject, class, keys}`), `lake_calls` (`{tool: count}`), `lake_ms`, *[SPEC-069 amendment 37]* `objects_trashed`, `objects_restored`, `empty_kept`, *[SPEC-074 Amendment 6]* `objects_retyped`, `retypes_skipped`.

### Shared tables (the whole command `kos-graph`; SPEC-069 adds only its own rows)

**Exit codes.**

| Exit | Meaning | Owner |
|---|---|---|
| 0 | done | shared |
| 1 | done, with refused claims | SPEC-070 |
| 2 | misuse: an unknown option, a missing value, `mark-test` without `--new-empty-lake`, a `KOS_GRAPH_FAULT` not in the table | shared |
| 3 | the store is in use | shared |
| 4 | the guard refused | shared |
| 5 | failed: the Lake unreachable or refusing a write that should pass, the store refused (`too_new`, `unreadable`) or unwritable, an error nobody foresaw | shared |
| 6 | the input refused: a claims file, a registry, an unknown object for `history` | shared |
| 7 | a note run ended `not_done` | SPEC-069 |

**Refusal reasons**, one vocabulary, each in the event named:

| Event | Reasons |
|---|---|
| `TEST_LAKE_REFUSED` | `flag_missing`, `not_loopback`, `store_not_bound`, `no_marker`, `marker_mismatch`, `marker_ambiguous`, `store_already_bound`, `lake_not_empty` |
| `STORE_REFUSED` | `too_new`, `in_use`, `unreadable` |
| `REGISTRY_REFUSED` | `unknown_field`, `bad_format`, `bad_key`, `duplicate_key`, `unknown_parent`, `cycle`, `unknown_type`, `object_types_not_objects`, `since_after_version`, `reserved_key`, `name_collision`, `registry_older_than_lake`, `ambiguous_type`, `registry_id_missing` |
| `INPUT_REFUSED` | `not_json`, `bad_format`, `bad_source`, `bad_shape`, `unknown_field`, `object_not_found` (`history`) |
| `CLAIM_REFUSED` | the claim reasons of "Entering a batch" |
| `LAKE_FAILED` | `refused`, `protocol`, `unreachable`, `deadline`, *[SPEC-100, 2026-12-10]* `server_fault` (the app's MCP answered with its generic internal-error text: a fault of the server, not a refusal; the command stops with exit 5) |
| `RUN_FINISHED outcome=refused` | the reason of the refusal event before it |

**The log.** Stderr, one event per line: `YYYY-MM-DD HH:MM:SS,mmm [IMP:n][function][BLOCK] key=value`; events of importance 4 and above are written unless `--log-level` says otherwise. Every event carries `run_id`, the command run (a UUIDv7 made at the command's start); SPEC-069's events about one note also carry `run`, the note run, and any event may carry `operation_id`, the operation of a caller that relays the log (the server, when it feeds the module in week 51). Functions of this specification: `cli`, `store`, `lake`, `guard`, `registry`, `enter`, `dates`, `project`, `history`; SPEC-069 adds its own. No event holds a quote, a text value, a name, an alias, a producer's `ref`, a file key, a path or a URL path; claims are named by `batch` and `claim` (their places, from 0), objects by Lake ID, assertions by `key` (its first 16 hex digits), contents by content ID. An input turned down with an answer is a decision of importance 9; every event of importance 10 carries `reason` and `error_class`, once, where found.

Shared events, one field list each (SPEC-069 emits them with the same fields, adding only the optional ones):

| Event | Imp. | Fields besides `run_id` |
|---|---|---|
| `RUN_STARTED` | 6 | `command`, `version`, `today` |
| `RUN_FINISHED` | 9 | `command`, `outcome` (`done`, `refused`, `not_done`), the command's counts, `ms` |
| `RUN_FAILED` | 10 | `command`, `step`, `reason`, `error_class` |
| `LAKE_WRITE` | 7 | `command`, `tool`, `lake_id`, `ms`; optional `kind`, `write_key`, `run` |
| `FAULT_ARMED` | 10 | `command`, `fault`, `reason=test_setting`, `error_class=-` |
| `FAULT_FIRED` | 10 | `command`, `fault`, `count`, `reason=test_setting`, `error_class=-` |

This specification's own events:

| Event | Imp. | Fields besides `run_id` |
|---|---|---|
| `STORE_OPENED` | 7 | `schema_version`, `action` (`created`, `opened`) |
| `STORE_MIGRATED` | 8 | `from`, `to`, `steps` |
| `STORE_REFUSED` | 9 | `reason` |
| `LAKE_CONNECTED` | 7 | `protocol`, `client`, `ms` |
| `LAKE_FAILED` | 10 | `tool`, `reason`, `error_class` |
| `TEST_LAKE_MARKED` | 9 | `marker` |
| `TEST_LAKE_CONFIRMED` | 9 | `marker` |
| `TEST_LAKE_REFUSED` | 9 | `reason` |
| `REGISTRY_LOADED` | 8 | `files`, `version`, `object_types`, `link_classes`, `value_classes`, `members` |
| `REGISTRY_REFUSED` | 9 | `reason`, `key` |
| `SCHEMA_ENSURED` | 8 | `created`, `found`, `known` |
| `BATCH_RECEIVED` | 7 | `batch`, `content_id`, `note_epoch`, `claims`, `complete`, `reference_rule` |
| `BATCH_DONE` | 8 | `batch`, the batch's counts |
| `INPUT_REFUSED` | 9 | `line`, `reason` |
| `CLAIM_REFUSED` | 9 | `batch`, `claim`, `reason` |
| `DATE_RESOLVED` | 4 | `batch`, `claim`, `time_kind`, `precision`, `reference_rule` |
| `TYPE_UNEXPECTED` | 6 | `batch`, `claim`, `role` (`subject`, `object`) |
| `OBJECT_CREATED` | 8 | `lake_id`, `type` |
| `OBJECT_RENAMED` *[SPEC-069 amendment 35]* | 8 | `lake_id` (never a name) |
| `OBJECT_RETYPED`, `RETYPE_SKIPPED`, `RETYPE_LINK_OUT_OF_RANGE` *[SPEC-074 Amendment 6]* | 8, 8, 7 | as that amendment's log table gives |
| `OBJECT_TRASHED` *[SPEC-069 amendment 37]* | 8 | `lake_id`, `assertions` |
| `EMPTY_KEPT` *[SPEC-069 amendment 37]* | 6 | `lake_id`, `reason` (`made_by_code`, `owner`, `touched`) |
| `OBJECT_RESTORED` *[SPEC-069 amendment 37]* | 8 | `lake_id`, `reason` (`command`, `claimed`, `app`) |
| `EMPTY_HELD` *[SPEC-069 amendment 37]* | 9 | `would`, `supported` |
| `ALIAS_ADDED` | 8 | `lake_id`, `count` |
| `ASSERTION_WRITTEN` | 8 | `key`, `lake_id`, `class`, `values`, `ms` |
| `ASSERTION_KNOWN` | 6 | `key` |
| `ASSERTION_RESUMED` | 8 | `key`, `found` (`by_id`, `by_name`, `created`), `values_added` |
| `ASSERTION_REPAIRED` | 8 | `key`, `removed` |
| `ASSERTION_REMADE` | 8 | `key`, `status` |
| `CLAIM_NOT_CURRENT` | 9 | `key`, `reason`, `winner` |
| `CONTRADICTION_FOUND` | 9 | `subject`, `class`, `keys` |
| `WITHDRAWN` | 8 | `key`, `batch` |
| `WITHDRAWAL_SKIPPED` | 9 | `batch`, `reason` (`refused_claims`, `incomplete`) |
| `STATUS_CHANGED` | 8 | `key`, `old`, `new` |
| `PROJECTION_WRITTEN` | 8 | `subject`, `class`, `action` (`added`, `replaced`, `removed`), and for numbers and dates `old`, `new` |
| `PROJECTION_HELD` | 9 | `subject`, `class`, `reason` (`contradicted`, `set_by_hand`, `removed_by_hand`, `object_in_trash`) |
| `PROJECTION_UNCHANGED` | 5 | `subject`, `class` |
| `PROJECTION_SKIPPED` | 9 | `subject`, `class`, `reason` |
| `HISTORY_READ` | 9 | `object`, `as_of`, `assertions`, `classes`, `ms` |

**The fault variable** `KOS_GRAPH_FAULT`, a test setting; any value not in the table refuses the start (exit 2); a value armed logs `FAULT_ARMED` at the start and `FAULT_FIRED` when it fires.

| Value | Fires | Owner |
|---|---|---|
| `exit:after_object:<n>` | the process exits right after the n-th assertion object of the run is created, before its Lake ID is recorded | SPEC-070 |
| `exit:after_value:<n>` | the process exits right after the n-th value added in the run | SPEC-070 |
| `malformed_first` | as SPEC-069 says | SPEC-069 |

`apps/graph/AGENTS.md` (commands, environment, these tables, how to keep a run's log with `2> FILE`) is written with this change.

### The "Three months" scenario

`apps/graph/scenarios/three_months.py` builds the claims of the invented "Three months" world and measures the volume. The world lives outside the repository and is given by path; its text is not copied into the repository, and the criteria below name only a few of its invented figures.

`three_months.py build --world FILE --text DIR --corpus DIR --table FILE --out DIR`:

- **The facts.** The groups of the world file whose versions change (a subject and a property with a superseded version), except the company's name: by product decision 332 a name is identity, not a value. That leaves 29 groups, 59 versions, and one claim per (version, document) pair the world names for it: 73 claims, in 23 of the world's documents.
- **The table**, hand-made, outside the repository: maps each world entity type to a registry object type, each changing (subject type, property) to a registry class key (base or the world's extension, also outside the repository), and each world entity used as a vocabulary value to a member; and per claim, where needed, the 1-based `line` of the document's text, the `time` mentions, and a `belief_time` reason (below).
- **The quote** is the line of the document's text file that holds every string of the fact's `contains` (compared after replacing no-break spaces with spaces and `\$` with `$`); when not exactly one line holds them, the table names the line, which must hold them. The quote is that line exactly; `unit` is `line-<n>`; `byte_range` the line's bytes.
- **The time.** A chat line that starts with a sender and a timestamp `(YYYY-MM-DD HH:MM)` gets the mention `{as_written: "<YYYY-MM-DD>", kind: holds_at}`; any other line none, so it holds at the document's date; the table may replace the mentions. Every mention must occur in the quote.
- **The value** is the world's: a number as digits; a date as the fact's first `contains` string, which is the date as written in the quote; an entity as its ref, or its member; a statement as text. The fact's `contains` strings in the quote are what support it.
- **The source.** `file` is `three-months:<the document's path in the world>`, `content_id` the SHA-256 of the corpus file's bytes, `note_content_id` that of the text file, `note_epoch` 1, `document_date` the text file's front-matter `date`, `complete: true`, `origin: model`. Each batch declares every entity its claims name (`ref` `three-months:<entity key>`, the entity's name and aliases).
- **The check.** The builder resolves every claim with this module's resolver and requires its interval [Valid from or earlier than any day, Valid to or later than any day] to overlap the world's validity of its version; a claim whose interval does not, on purpose, carries a `belief_time` reason in the table. It refuses (exit 1, naming fact and document) a missing document, a line that does not hold the strings, a quote with no table line where several hold them, a mention not in its quote, an interval outside the world's validity without a reason.
- **The output**: one batch file per document carrying a claim, in the world's order of arrival (`NN-<slug>.jsonl`, 23 files), all of them in one file in the same order, `oracle.json` (per claim: fact, group, version, world validity, resolved interval, reason if any; per group: its versions in order and the current one), `summary.json` (groups, versions, claims, documents, exceptions), and the withdrawal batches of AC-13.

A dry run of these rules over the world, with a draft table, gives the figures the criteria use (kept outside the repository): 0 builder refusals; 4 belief-time exceptions (the CTO claim of the employment contract, dated three days before the start it names; the CTO claim of the team chat's decision two days before the contract; the role claim of the same contract; the data room's MRR for September, which the world records from the day the data room arrived); the one group whose two values are stated in one chat line, the third course's start, takes the table's mention `ends` on that line's day for the old value, so it is a change on one day, not a contradiction.

### The volume measurement

`three_months.py measure --url URL --data DIR --lake-data DATA_DIR --out FILE [--reads-only]` reads the stand's `<DATA_DIR>/sync.sqlite` read-only, the sizes of `sync.sqlite` (with its `-wal`) and `lake/`, the store, the run logs given, and the Lake over MCP (read tools only). It writes one JSON file:

- `claims` C, `assertions` A, `status_changes` S, `projection_writes`, `identity_writes`;
- `values_per_assertion` (from `get_object` of every assertion: mean, min, max), against product decision 328's estimate of 8 to 10;
- `events`: the total of the runs (events whose `client` is `kos-graph/<run ID>` of the runs given), split into `schema` (types, properties, members, the marker), `identity` (objects, aliases), `assertion` (an assertion's creation, the relations whose two objects include it other than its status changes, the three events of each text that is its value, and the number or date objects first created as its value), `status` (the events of `replace_value` on Assertion status) and `projection` (the rest); the parts sum to the total; `per_assertion` (mean, p50, max of the assertion part), `per_status_change`, and per subject: assertions and events (mean, max);
- `bytes`: `sync.sqlite` and `lake/` after the schema and after the entry; `per_event` = the growth of each over the entry's events;
- `latency`: each tool's calls during the entry (n, p50, p95, max) from the runs' `LAKE_WRITE` events; and 30 samples each of `get_object` on an assertion, on the subject with the most assertions, on the member `current` of Assertion status and on the member `holds at` of Time kind (whose partners list every assertion), and `list_objects` of Assertion, with the count of assertions when sampled (`--reads-only` takes only these);
- `extrapolation`, with its formula written in the file: for a Lake of N notes with k claims a note, r = S / A and p = (projection and identity events) / C: events E(N) = N·k·(e_a + r·e_s + p), where e_a is the mean events per assertion and e_s per status change; bytes of `sync.sqlite` and of `lake/` = E(N) × their bytes per event; each sampled read takes a + b·N·k seconds, a and b fitted by least squares to the three samples; a read whose fitted slope b is negative (the samples too small to show growth) gets no prediction, only its samples and `not_fitted: slope_negative`. N = 1,000, 10,000 and 100,000; k = 17 (an earlier product experiment's 502 facts from 30 notes), named as an assumption until SPEC-069's measurement gives k.

### What SPEC-069 builds on

- **Store**: `graph.sqlite` in `--data`; `meta.schema_version`; append-only named migration steps in `kos_graph/store.py` (this one: `0001_store_and_assertions`); its tables `draft_`, `idx_`, `run_`; one writer by `flock` on `graph.lock`; `STORE_REFUSED reason=too_new`.
- **Client and guard**: `LakeClient(url, run_id)` (reads), `open_test_lake(client, store, test_lake=True)` (the writer, or `TestLakeRefused(reason)` with nothing written); `--test-lake` on every writing command, `process` and `serve` included; the registry ensured after the guard; client name `kos-graph/<run ID>`; the marker in `meta.test_lake_marker` is the Lake's identity in the store; a Lake is marked before any folder is added.
- **Registry**: `kos-graph.registry/1`, `base.toml` `0.1` with every entry both lines need (Content, Meeting recording, Records, Mentioned in, Aliases, State and its members, Due date, Role, Date); extensions by `--registry`.
- **Claims**: `kos-graph.claims/1`, one batch per note version, `file` the app's file ID of the source version, `complete` for withdrawal; objects by `{ref}` with a declaration, `{lake_id}`, or `{member}`; only `enter_batches` creates individuals and returns the `ref → lake_id` map; `origin: code` claims with a header line or `quote: null` and a `rule`; optional `unit` and `byte_range`; a date item of the draft becomes the `time` of the claim it is about when its `as_written` occurs in that claim's quote. `enter_batches(store, writer, registry, batches, today, run)` returns per claim `recorded`, `unchanged` or `refused`, its key and its assertion's Lake ID; the assertion's Run is the `run` given.
- **Shared tables**: the exit codes, refusal reasons, log contract, shared events and fault values above.

## Acceptance criteria

**The stand.** A server of this change's working tree, started from the launch configuration (outside the repository), on a free port, with a new empty `DATA_DIR` and `BLOB_DIR` outside the repository, `PIPELINE_DISABLED=true`, `SEARCH_DISABLED=true`, and no model key, `MEMORY_OS_*`, `SEARCH_*` or `KOS_MODELS_CONFIG` in its environment; for AC-1 a second such server, "the other Lake". The Lake is marked right after its first start. The store folder `--data`, the invented world (its world file, `text/`, `corpus/`), the table and the registry extension are outside the repository. `--today 2026-11-09` (the world's last day) in every writing command and every check of "today". `kos-graph` runs as "The module" says. The Verifier reads the Lake over `/mcp` with its own client (not `kos_graph`), the stand's `sync.sqlite` read-only with `sqlite3` (`json_extract(args, '$.client')` and `name` of table `events`), sizes with `stat`, the store read-only, and the commands' stderr. Recorded scenario: `apps/graph/scenarios/assertions-on-the-three-months-world.md`, with counts, IDs and class keys only; quotes and the world's text stay in the evidence outside the repository.

### AC-1 · A Lake becomes a test Lake only when it is new and empty, and every write command refuses a Lake not proven to be its store's, before any write

- **Verified by:** on the fresh stand: `lake mark-test` without `--new-empty-lake`; then with it; then again with a second new store folder. On the other Lake: create one object over MCP as a user, then `lake mark-test`. Then, with the first store folder: `enter` without `--test-lake`; `enter --test-lake` at the other Lake; `enter --test-lake --url http://192.0.2.1:<port>/mcp`. Restart the other Lake on a new empty data directory, mark it with the second store folder, and run `enter --test-lake` with each store folder at the other's Lake. Count each Lake's events before and after every step.
- **Passes when:** without the flag, exit 2 and 0 events; the mark exits 0, adds exactly 2 events (the type and the object), and `meta.test_lake_marker` equals the object's name after `test-lake:`; `lake check --test-lake` then exits 0; the second mark is refused `lake_not_empty` (the marked Lake is not empty), the other Lake's mark `lake_not_empty`; the `enter` runs are refused `flag_missing`, `no_marker`, `not_loopback` (no connection opened: no `LAKE_CONNECTED`) and `marker_mismatch` twice; every refusal exits 4 with no `LAKE_WRITE` in its log and 0 new events in either Lake.
- **Trace:** `TEST_LAKE_MARKED`, `TEST_LAKE_CONFIRMED`, `TEST_LAKE_REFUSED reason=...`, `RUN_FINISHED outcome=refused`.

### AC-2 · The store is created at its version, refuses a newer one and a second writer, and is not changed by a refusal

- **Verified by:** `lake mark-test --data <new folder> --new-empty-lake` on a fresh Lake (the first writing command creates the store; `store info` and `lake check` only open an existing one read-only and answer exit 5 `unreadable` when there is none), then `store info`; `sqlite3` on the file (`.tables`, `meta`); a copy of the store with `schema_version` set to 999, then `enter` on it; two `enter` runs started together on one store; `history` while an `enter` runs.
- **Passes when:** the file has `meta` with `schema_version` equal to the version of the code's last migration step (1 with this specification alone, 2 with SPEC-069), `store_id` and `created_at`, and the eight `asrt_` tables of "The store"; the copy's command exits 5 with `STORE_REFUSED reason=too_new` and the copy's bytes (SHA-256) unchanged; the second `enter` exits 3 with `reason=in_use` and writes no event; `history` answers during the run.
- **Trace:** `STORE_OPENED action=created`, `STORE_REFUSED`.

### AC-3 · The registry is checked and mapped onto the Lake once, and the single-valued mark is data

- **Verified by:** `schema ensure` with the base registry and the world's extension; the Verifier's `list_types` and `get_properties`; `schema ensure` again; registry files of the Verifier's own with one fault each (a duplicate key, an unknown parent, a key in two tables, `object_types` on a class of numbers, an unknown field, two classes named alike on one type, a lower version than ensured); after AC-5, a copy of the extension with the agents' "Runs on" class (no contradiction in the world) set to `single_valued = false`, then `project`, then the original and `project` again.
- **Passes when:** every object type, class and member of both files has exactly one Lake object, each in `asrt_registry_ids`; Assertion records the 19 properties of the table with their kinds and expected types and no Aliases; every non-system type records `Aliases`; the second ensure adds 0 events; each faulty file exits 6 with its `reason` and 0 events; with the mark off, each agent's "Runs on" holds every value of its assertions that holds at today (the August inventory's and the later one), and with it on again, exactly the later one.
- **Trace:** `REGISTRY_LOADED`, `SCHEMA_ENSURED`, `REGISTRY_REFUSED reason=...`.

### AC-4 · The world's claims are built by code, and every quote is found in its source text

- **Verified by:** `three_months.py build`; the Verifier's own script over the output and the world's files; a copy of the table with one line number moved to a line that lacks the fact's strings, built again.
- **Passes when:** the summary says 29 groups, 59 versions, 73 claims, 23 batch files (the documents arriving 1, 3, 4, 5, 7, 9, 10, 11, 14, 15, 16, 17, 19, 20, 21, 22, 23, 25, 26, 27, 28, 29 and 30); for every claim the quote occurs in its text file at the `unit`'s line, every `contains` string occurs in the quote, every `as_written` and date value occurs in the quote, `content_id` is the SHA-256 of the corpus file and `note_content_id` that of the text file; exactly the 4 exceptions of "The 'Three months' scenario" carry a `belief_time` reason; the moved line makes the build exit 1 naming that fact and document.
- **Trace:** the builder's own stderr lines; no command of `kos-graph` runs.

### AC-5 · Every claim is entered as one assertion with all its fields, and every Lake event of the run carries the run ID

- **Verified by:** on the marked stand after AC-3: `enter --claims <all batches in arrival order>`; the Verifier lists Assertion's objects and reads each with `get_object`, and reads `sync.sqlite`.
- **Passes when:** exit 0; 73 assertions, each with one value in Subject, Relation, Time kind, Precision, Reference rule, Source, Quote, Run, Recorded on, Assertion key and Assertion status, exactly one of Object, Number, Date and Text, Valid from and Valid to as its time kind gives, Date as written exactly when its claim had a mention, Reference date unless the rule is `none`; each Quote equals its claim's quote; each Source names its claim's content ID, epoch, unit, byte range and file; each key equals the Verifier's own computation by the recipe; statuses: 41 `current`, 30 `superseded`, 2 `contradicted`; `asrt_assertions` holds the same 73 keys with these Lake IDs, all `written`; every event added during the run has `client` = `kos-graph/<the summary's run_id>`, and no other event was added.
- **Trace:** `RUN_STARTED`, `LAKE_CONNECTED`, `TEST_LAKE_CONFIRMED`, `REGISTRY_LOADED`, `BATCH_RECEIVED` and `BATCH_DONE` 23 times each, `ASSERTION_WRITTEN` 73 times, `RUN_FINISHED`.

### AC-6 · Dates are resolved by code from the date as written against the reference date in the stated order, and an undated claim holds at the reference date

- **Verified by:** after AC-5, the Verifier resolves by hand 10 world claims (at least: a chat timestamp, a starts date without a year, the data room's month, the calendar's eight-digit day as a value, a value date in a dated chat line, an undated claim of a document) and compares with their assertions; then a claims file of the Verifier's own (invented, outside the repository) with four sources, each holding one undated claim: one with `document_date` and `meeting_date`, one with `meeting_date` only, one with `modified_at` only, one with none; plus claims with `15.13.2026`, an `ends` before its `starts`, a mention not in the quote, `holds_at` beside `starts`.
- **Passes when:** the 10 world assertions have the Valid from, Valid to, Time kind, Precision, Reference date and rule the Verifier resolved; the invented claims hold at the document's date (rule document date), at the meeting's date (meeting date), at the UTC date of `modified_at` (modified time (weak)), each with Valid from = Valid to and time kind `holds at`; the fourth and the faulty claims are refused (`no_reference`, `date_unresolved`, `interval_reversed`, `as_written_not_in_quote`, `holds_at_not_alone`), exit 1, and none of them left a Lake object.
- **Trace:** `DATE_RESOLVED`, `CLAIM_REFUSED reason=...`.

### AC-7 · The projection holds the current value of each of the 29 groups: the one with the latest valid time, one value for each single-valued class, and a contradiction holds

- **Verified by:** after AC-5, the Verifier's `get_object` on each subject of the 29 groups; `history --as-of 2026-11-09 --json` on each.
- **Passes when:** for 28 groups the property holds exactly one value, equal to the world's current version (a number, a date, the Lake ID of the entity's ref or the member, or a text with the same words), and equal to `history`'s value at today; for the startup's MRR the property holds 42000, the value standing when the contradiction was found, and `history` gives 36400 with 42000 in `contradicted_by`; every object keeps the name it was created with (the renamed company its declared name, with its other names among its Aliases).
- **Trace:** `PROJECTION_WRITTEN`; `PROJECTION_HELD reason=contradicted` for the MRR group.

### AC-8 · No older document overwrites a newer value: 0 overwrites over the 23 batches in arrival order, the three paths of the earlier experiment included

- **Verified by:** on a fresh marked stand after `schema ensure`: 23 `enter` runs, one batch file each in arrival order; after each, the Verifier reads the 29 groups' projected values and every subject's name over MCP. The expected value of a group after batch k is the world's version with the latest valid-from among the versions that have a claim in batches 1 to k (none before its first claim); for the MRR group, from the data room's batch (the 11th) on, the value that stood before it (the contradiction holds).
- **Passes when:** 0 mismatches in the 667 readings (23 × 29), of which the MRR group's 13 readings from the 11th batch on show 42000. The last three batches, the three August documents that arrive last, hold 12 claims in 12 groups and change no projected value and no name, and: (path 1, an old value added beside a newer one) every single-valued property of the 29 groups holds at most one value after every batch; (path 2, an undated claim of an older document) each of these 12 assertions has Valid from = Valid to = its document's date and status `superseded`; (path 3, a value in a name) no object's name changes in any run, and declarations only add aliases.
- **Trace:** in each of the last three runs, `CLAIM_NOT_CURRENT reason=older_valid_time` for each of its claims and no `PROJECTION_WRITTEN`.

### AC-9 · The planted contradiction is kept with both sources and marked contradicted, and nothing else is

- **Verified by:** after AC-5 and after AC-8, the Verifier reads every assertion's status; `history` on the startup with the planted figures at 2026-09-05 and at today; the logs of AC-8's runs.
- **Passes when:** exactly 2 assertions are `contradicted`: the startup's MRR of $42,000 from the pitch deck (holds 2026-09-05) and of $36,400 from the data room (holds September 2026, precision month), each with its own Quote and Source; at both dates `history` gives 36400 (the later valid time; at 2026-09-05 the tie goes to the later reference date) with the data room's source and 42000 in `contradicted_by` with the pitch deck's source and quote, and `projected` 42000; the summary of the run that entered the data room lists the pair.
- **Trace:** `CONTRADICTION_FOUND` with the two keys in the run that entered the data room (AC-8's 11th run) and in no other run of AC-8, nor in a later `project`.

### AC-10 · `history(object, as_of)` returns the values true on that date with their sources

- **Verified by:** after AC-5, for each of the 59 versions v: D_v = the later of the world's valid-from of v and the earliest Valid from (Valid to for an `ends`) of v's assertions read from the Lake, when D_v is not after v's valid-to; D'_v = the day before the earlier of the next version's world valid-from and the earliest such date of its assertions, when not before D_v; and today for the 29 groups. `history --object <subject> --as-of <date> --json` for each, checked against the world and against the Lake's assertions read by the Verifier.
- **Passes when:** 115 answers checked; in every answer the group's value is the world's version at that date, or for the planted contradiction that version is the value or in `contradicted_by`; every source names an assertion the Lake has, with the Quote, Source, interval and status reported; no withdrawn assertion and no assertion of another value appears as a source; 0 mismatches.
- **Trace:** `HISTORY_READ` per call, with `assertions` equal to the subject's assertions.

### AC-11 · Re-entering the same claims writes no new Lake event

- **Verified by:** after AC-5: `enter` with the same file, then `schema ensure`, then `project`; the Verifier counts events before and after each and reads every assertion and projected value.
- **Passes when:** 0 new events after each; the summary says `assertions_written` 0, `assertions_known` 73, `objects_created` 0, `aliases_added` 0, `status_changes` 0, `projection_writes` 0; every claim's result is `unchanged`; every object read is the same as before.
- **Trace:** `ASSERTION_KNOWN` 73 times, `PROJECTION_UNCHANGED`, `PROJECTION_HELD` for the MRR group, no `LAKE_WRITE`.

### AC-12 · An entry interrupted between its writes is completed on the next run, with no value twice

- **Verified by:** on a fresh marked stand: `enter` of all batches with `KOS_GRAPH_FAULT=exit:after_object:10`, then without it; again on a fresh stand with `exit:after_value:100`, then without it.
- **Passes when:** each faulted run logs `FAULT_FIRED` and ends there; after the first fault the Lake holds an Assertion object with no values whose name begins with the pending key's prefix, and the next run adopts it (`found=by_name`) instead of creating another; each second run ends as AC-5 does: 73 assertions (the Verifier's count of Assertion objects is 73), every property with the values AC-5 lists and none twice, the same keys and the same projected values as AC-5.
- **Trace:** `FAULT_ARMED`, `FAULT_FIRED`, `ASSERTION_RESUMED`, `ASSERTION_REPAIRED` when a value was there twice.

### AC-13 · A claim that a newer version of the same file no longer makes is withdrawn and kept; it returns when made again; a new epoch acts the same

- **Verified by:** on AC-8's Lake after AC-15's measurement, the builder's withdrawal batches for the home-lab journal, in order: (1) a new version of the file (its text without the line that holds the two claims about the homework agent's server and model), complete; (2) the original content as epoch 2; (3) the original content as epoch 3 without the line about the personal agent's move; (4) epoch 4, all claims; (5) a batch of the file with `complete: false` lacking a claim; (6) a complete batch with one refused claim. The Verifier reads the groups' assertions, projected values and `history --all` after each.
- **Passes when:** after (1) the two dropped claims' assertions are `withdrawn`, keep their Quote and Source and stay under their subject's "Subject of", and the two projected values fall back to the August inventory's; after (2) the same two assertions (same keys, no new ones for them) are `current` and the projection is back; after (3) every assertion of the journal with the core of its claim about the personal agent is `withdrawn` (two: the original content's and step (1)'s new version's), but its projected value does not change, since the agent's own README still makes the claim; (4) makes the original content's assertion `current` again, while the new version's stays `withdrawn`; (5) and (6) change no status.
- **Trace:** `WITHDRAWN`, `ASSERTION_REMADE`, `STATUS_CHANGED`, `PROJECTION_WRITTEN`, `WITHDRAWAL_SKIPPED reason=incomplete`, `WITHDRAWAL_SKIPPED reason=refused_claims`.

### AC-14 · Refused input writes nothing for the part refused and names the reason

- **Verified by:** claims files of the Verifier's own: one malformed line among valid ones; an unknown `format`; claims with an unknown class, the class `name`, the class `aliases`, an object for a class of numbers, the number `1,5`, a month for a class of dates, an unknown ref, an unknown member, a `lake_id` the Lake does not have, a quote of 4,097 code points, a `model` claim without a quote, two `starts`, a byte range whose end is before its start; a `code` claim with `quote: null` and a `rule`; events counted before and after.
- **Passes when:** the file faults exit 6 with `INPUT_REFUSED` and 0 events; each claim fault is refused with its reason (`unknown_relation`, `reserved_relation` twice, `kind_mismatch`, `invalid_number`, `value_date_not_a_day`, `unknown_ref`, `unknown_member`, `object_not_found`, `quote_too_long`, `quote_missing`, `too_many_mentions`, `bad_byte_range`), exit 1, the other claims entered, and no Lake object holds a part of a refused claim; the `code` claim is entered with no Quote and its rule in Source.
- **Trace:** `INPUT_REFUSED`, `CLAIM_REFUSED`.

### AC-15 · The volume is measured at the world's size, and the Verifier's own counts agree

- **Verified by:** in AC-8's sequence, `measure --reads-only` after batches 10 and 20 and `measure` after batch 23, with the runs' logs; the Verifier's own `sqlite3` queries, `stat` and `get_object` reads.
- **Passes when:** the file holds every field of "The volume measurement" with numbers; the Verifier's event total and its five parts (which sum to the total), values per assertion, assertions per subject and byte sizes equal the file's; each read sample has 30 calls; the Verifier recomputes the extrapolation from the file's measured numbers by the written formula and gets the same to 3 significant digits; the report states values per assertion beside the estimate of 8 to 10.
- **Trace:** none from `kos-graph` (the measurement reads only); the runs' `LAKE_WRITE` events are its latency source.

### AC-16 · The log tells each run's story by its run ID and holds no text of the world

- **Verified by:** the logs of the runs of AC-5, AC-8, AC-12 and AC-13; a search in them for the first 20 characters of every quote, every declared name and alias, every text value, every `ref` and file key, and the store folder's and the claims file's paths.
- **Passes when:** every line has the stated form and its run's `run_id`; each run's events tell its start, connection, guard, batches, assertions, statuses, projection and end, with counts equal to its summary; none of the searched strings is found; every event of importance 10 has `reason` and `error_class`.
- **Trace:** the events of the tables.

### AC-17 · The rules and the three overwrite paths are automated regressions from the first day

- **Verified by:** the module's tests with `pytest` under the interpreter of "The module", without a server.
- **Passes when:** they pass and cover, with invented claims and a fake Lake that records the calls it gets: the three paths of AC-8 (path 3 as a later declaration of a known ref with another name, which adds an alias and never renames); contradiction by overlapping asserted spans, none for an open end, none for a change on one day; the hold of a contradicted winner; the winner at a date for `starts`, `holds at` of a month, `ends` and `starts and ends`, and the ended value; statuses of a group that is not single-valued; withdrawal and a claim made again; the key and core recipe and the number's form; each row of the date grammar and each refusal of "Dates"; and the guard refusing with no write tool called.
- **Trace:** none.

### AC-18 · This specification's code changes nothing outside the module, calls no model, and opens nothing but the Lake

- **Verified by:** the working tree's `git status` and diff; `lsof -nP -i -a -p <pid>` of `kos-graph` every second during AC-5's run; a search of the modules of this specification (`cli.py`'s commands of the table, `store.py`, `lake.py`, `guard.py`, `registry.py`, `claims.py`, `dates.py`, `enter.py`, `project.py`, `history.py`, `log.py`) for environment reads and network calls.
- **Passes when:** changes are only those "Scope of change" allows (with SPEC-069's own, when built together); during AC-5 the process holds no socket but connections to the stand's loopback port; these modules read no environment variable but `KOS_GRAPH_FAULT` and open no URL but the one given.
- **Trace:** none.

## Scope of change

May be added: `apps/graph/` — `pyproject.toml` (`package = false`, no build system, no lock), `AGENTS.md` (commands, environment, the shared tables, logs, layout, rules), `src/kos_graph/` (`cli.py`, `store.py`, `lake.py`, `guard.py`, `registry.py`, `claims.py`, `dates.py`, `enter.py`, `project.py`, `history.py`, `log.py`), `registry/base.toml`, `scenarios/three_months.py`, the recorded scenario `scenarios/assertions-on-the-three-months-world.md`, `tests/` (invented text only). A paragraph on `apps/graph` in the "Boundaries" of this module's map `docs/architecture/MAP.md` (not a row of its parts table, which holds only paths inside the module), and one paragraph in the repository's `docs/architecture.md` naming the module beside the app.

Must not change by this specification: the app (`apps/server`, `apps/web`, `packages/`), the pipeline (`apps/mdfy-pipeline/src`, its scenarios, `pyproject.toml`, `uv.lock`; the one exception is SPEC-069's additive `extract_graph` job in `src/memory_os/model_config.py`, with its tests), search (`apps/search`), the root `package.json` and lock file. No lock file is added.

Has to keep working: the app's own tests and its MCP tools, unchanged; a Lake not marked by this module is never written by it.

## Out of scope

- Extraction, drafts, matching and the writer from notes (SPEC-069); the run object of product decision 324 (week 51); reading notes or files from the Lake.
- Writing to a Lake that is not a test Lake; the real Lake waits for this measurement (product decision 329).
- Ranking sources by reliability; resolving a contradiction; merging objects; moving a type under another; the content node and the note as Lake objects.
- A history of names; a membership written into the Lake; an MCP tool for `history`; a page of the run or the Objects tab.
- Times of day as values; a date between two observations as a precision.

## Open questions

- [non-blocking] For the owner: a name is identity (product decision 332), so a change of name, such as the world's company renamed on 1 October, is not entered as assertions and `history` cannot say what an object was called on a date; the earlier name stays as an alias. If the owner wants a history of names, name claims would become assertions whose projection only adds aliases and never renames. Until then, the design above holds.
- [non-blocking] Notices to the app's author (product decision 304): an optional `run` argument on the MCP write tools (meanwhile the client's name carries the run ID, an interim departure from product decision 324); an optional `source` on MCP events; a tool that adds one of several types to an object (membership's projection waits for it); a `history` tool over MCP, or a read of assertions in the app; texts made as values show in `list_objects` of `#thing` (an earlier product experiment saw it), which this measurement will make large; the partners of the vocabulary members ("Assertion status of" on `current`) grow with every assertion.
- [non-blocking] Role is single-valued in the base registry, so a person holding two roles at once shows as a contradiction and the projection holds; the measurement of SPEC-069 will show how often that happens.
- [non-blocking] The store is the manifest of refs: a lost store makes a re-entry create the declared objects again. Rebuilding the store from the Lake (the keys are in the Lake, refs are not) is not built.
- [answered 2026-12-28] Whether a person's hand edit of a projected single-valued property is undone at the next projection of its group: the person's value stays ("Projection" above).
- [non-blocking] Changing a released class's `single_valued` is allowed and takes effect at the next `project`, but the change is not recorded, and the rule for a person's work reads the past by the present mark (`apps/graph/AGENTS.md`, Rules): record it before a mark is changed; whether a release may change it, or must add a new class, is for the registry's owner.
- [non-blocking] A value that starts in the future becomes the projected one only at the first run on or after its start; nothing runs the projection by the calendar yet.
- [non-blocking] The world records some values from the day they were reported, not the day they were true; the builder names each such claim (4) instead of changing the world. Under the hold rule the MRR group keeps 42000 while the world's current value is 36400; the criteria expect that.
- [non-blocking] This module has no roadmap item of its own in this records folder; the header names R-07 (the next pipeline reads a verified note) as the nearest, and a graph item may replace it.
- Read on 2026-12-02 by a Verifier: 24 findings (7 blocking, 17 non-blocking); corrected, with the orchestrator's 13 findings on the seam with SPEC-069 and the owner's answers of the same day; the corrections (and one further finding on AC-3, with three notes) confirmed by the Verifier; ready.

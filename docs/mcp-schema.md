# MCP tools

An agent over MCP reads and changes the same Knowledge Lake as the web app, through the same operations (`packages/lake/src/operations/`): each tool that changes the Lake calls one, and where the web app makes the same change, its screen command calls the same one ([architecture.md](architecture.md)). The tools work on the server's own copy of the Lake, which syncs with the browsers like any device, so an agent's change shows in every browser and a browser's change shows in the agent's next read. Four tools, `processing`, `read_note`, `search` and `answer`, read what the file pipeline makes of the files, which is outside the Lake: where the pipeline stands with each file, the Markdown note it made, the notes found by words and meaning, and a short answer written by a model from the passages found. They change nothing, `processing` and `read_note` through the pipeline's view (`PipelineView`), `search` and `answer` through the search module (below). The words below are the ones in [the model](model.md).

While an update can still be undone, every tool that changes the Lake is refused with a message that nothing was changed and the call can be repeated in a few minutes. Reading and search go on.

The endpoint and the Claude Code setup are in [development.md](development.md#connect-claude-code).

**Access keys.** Once the owner has turned access keys on ([operations.md](operations.md#access-keys)), every MCP method asks for `Authorization: Bearer <key>`: without a right key the answer is 401 (`key_needed`, `key_unknown` or `keys_unreadable`, with `WWW-Authenticate: Bearer`). An agent's key opens the MCP address of its one workspace and `GET /content/:id` of that workspace; on another workspace's address it gets 403 `other_key`, the same whether that workspace exists or not. The owner's key opens every workspace's. No tool reads, makes or removes keys. With a key, each event an agent commits records the key's name as the client, and the owner's inbox says "owner's agent (MCP: <name>)" with it. `read_file` stops at 10 MB, so a larger recording or scan is taken by `GET /content/:id` with the same key. Keys off: all as before.

**The address.** A server holds several workspaces, each with its own Knowledge Lake and its own MCP server with these tools. The default workspace's is `/mcp`; another's is `/w/<id>/mcp`, and `GET /workspaces` lists the addresses. An agent connects to one workspace and every tool reads and changes only that one: no tool can name or reach an object, file, note, search hit or inbox entry of another. An unknown ID answers 404: a JSON message to an API caller, and the web app's page to a browser asking for a page.

When an agent connects, the server sends `instructions` in its `initialize` result: a short overview of how the tools fit together, written in `apps/server/src/Mcp.ts`. Each tool's own rules stay in its description, and the instructions say only what no single description can: where to start, how to find an existing record or property before creating one, which tools create on every call, and how the two pipeline tools fit. The field is optional in MCP, so whether the model sees it is up to the client; Claude Code puts it in the model's context.

## A concrete example

To record that Frank Herbert wrote *Dune*, an agent makes separate calls:

1. `list_types` to find the IDs of `#books` and `#people`, or `create_type` for each one that is missing.
2. `create_property` with `{"id": "<books ID>", "name": "Author", "valueKind": "objects", "expectedTypeId": "<people ID>"}`. Every book now shows *Author*, and its partner *Author of* will show on the people who are values of it.
3. `list_objects` with `{"typeId": "<books ID>"}` to look for a record of *Dune*, and with the ID of `#people` for a record of Frank Herbert. A record with the same name may stand for another thing, so `get_object` on it shows whether it is the one meant.
4. `create_object` with `{"name": "Dune", "typeId": "<books ID>"}` if the Lake has no record of *Dune*, and the same for Frank Herbert in `#people`.
5. `add_value` with `{"id": "<Dune ID>", "propertyId": "<Author ID>", "value": {"objectId": "<Frank Herbert ID>"}}`.
6. `get_object` on *Dune* to check the result.

Tools take IDs, never names. Names may repeat; an ID identifies exactly one object.

## Tools

| Tool | Input | Result |
|---|---|---|
| `get_object` | `id` | The object, the `properties` its types record with their values, even when empty, and its `extraProperties`. A date value that an assertion of the graph made also has `dateBasis`: a list of the different readings, each with `written` (the date as the note wrote it, only when it belongs to this date and not to a range), `rule` (`document_date`, `meeting_date`, `modified_time_weak` or `none`) and `yearComputed` (`yes`, `no` or `unknown`: whether the year was computed and not written). It is absent for a day nobody's assertion made, such as one a person typed |
| `list_objects` | optional `typeId`, `#thing` by default | `objects`: the elements of the type and of its subtypes, in creation order, trash left out |
| `list_types` | none | `types`: every type with its direct supertype, built-in ones included, trash left out |
| `get_properties` | `typeId` | `properties`: what the type's elements show, the properties its supertypes record first, then its own |
| `create_object` | optional `name`, optional `typeId`, `#thing` by default; `formatId` when the type is `#text` or under it | The object; with such a type, a text with empty words |
| `create_type` | `name`, optional `supertypeId`, `#thing` by default: `#thing`, `#text` or a type people made under either | The type |
| `create_property` | `id` of the type or object that shows it, `name`, `valueKind`, optional `expectedTypeId` | The `property` and its `partnerPropertyId` |
| `add_property` | `id`, `propertyId` | The property, now recorded on the type or object |
| `rename` | `id`, `name` | The object, type or property |
| `set_type` | `id`, `typeId` | The object, with that type in place of the types it had; a text keeps `#text` and its format. With a format as `typeId`, a text with that format in place of the one it had |
| `add_value` | `id`, `propertyId`, `value`: `{"objectId"}`, `{"number"}`, `{"date"}` or `{"text", "formatId"}`; optional `after`: a value's `relationId`, or `null` for first | The `relationId` that links the value, and the value |
| `replace_value` | `id`, `relationId`, `value` as in `add_value` | The `relationId` that links the new value, and the value |
| `remove_value` | `id`, `relationId` | The object, read again |
| `set_text` | `id` of a text, `text` | The text, with its new words |
| `trash` | `id` | The object, marked as in the trash |
| `restore` | `id` | The object, back from the trash |
| `read_file` | `id` of a file; optional `version` | The file as JSON, then the bytes of its current version, or of the earlier one that `version` names: as text, a picture or an embedded resource (below) |
| `file_versions` | `fileId`; optional `version` | The file's versions in the order they were recorded, with the one selected: its original, conversion, description, index and graph (below) |
| `workspace_health` | `{}` | Active workspace, observation time and read ID, services, queue summaries, model checks, free space and backup evidence |
| `watched_folders` | `{}` | `folders`: each watched folder with its `state`, why, what couldn't be read there, whether it is being read now (`looking`), the last reading with the number of files the library has from it, and how many files wait for a later one (`waitingCount`). The folder's own path is not given; the paths of what couldn't be read are inside the folder |
| `look_in_folder` | `folderId` | The folder as it is now, after the server was asked to look into it. Call `watched_folders` until `looking` is false. A folder nobody added in the app is refused |
| `processing` | `fileIds` and/or `contentIds`: 1 to 200 IDs in all | `pipeline`, and per version its `state`, `final`, `note` and `stages`; `notHeld` (below) |
| `read_note` | `fileId` or `contentId`; optional `offset`, `maxBytes`, `noteContentId` | The answer as JSON, then one page of the pipeline's note as text (below) |
| `search` | `query`; optional `limit`, `unitsPerNote`, `versions`, `filters` | `search`, `index`, `engines`, and the best `notes`, each with its best passages (below) |
| `answer` | as `search` | `answer`: a short answer whose statements cite numbered `passages`, with the search's `index` and `engines` (below) |
| `read_citation` | `reference`, optionally one-based `choice` | JSON metadata and the verified paragraph, text, cropped page, image frame or audio clip, or a reason why the original cannot be shown |

An object in a result has its `id`, `name`, `typeIds` in order, `supertypeId` (set for types only), `text` (set for texts only), `file` (set for files only) and `trashed`. A property has its `propertyId`, `name` and `expectedTypeIds`; with values, each value has the `relationId` that links it and the value's object.

- `valueKind` is `objects`, `numbers`, `dates` or `texts`. A property of numbers expects `#number`, one of dates `#date`, one of texts `#text`, and one of objects expects `expectedTypeId` or, without it, any object. `expectedTypeId` with numbers, dates or texts is refused.
- A text value is a new text on every call, even when another text has the same words: `{"text": "A novel", "formatId": "system:plaintext"}`. `formatId` is required and is one of `system:plaintext`, `system:markdown` and `system:commonmark`; the agent says what it wrote, since the Lake can't tell a format from the words. The words are kept exactly as given and can be empty; NUL, half of a surrogate pair or more than 4096 characters is refused.
- A text that isn't a value, such as a note, is made as any object: `create_object` with `typeId` `system:text`, or a type under it such as `#notes`, and a `formatId`. Its words start empty, and `set_text` sets them, so a note takes two calls. `create_object` refuses such a type without a `formatId`, and a `formatId` with any other type. A type under `#text` is only for texts: `set_type` refuses it on an object that isn't a text, since an object is a text only from its creation.
- `set_text` changes a text's words; `set_type` with one of the formats changes its format and leaves its other types; `rename` names it, as any object. A text without a name has an empty `name`, and the web app shows its words instead.
- `create_property` makes a relation class with two properties, as the web app does: the new property, and its partner named after it with " of". It records the property on the type or object too, so it shows there even while empty, all in one commit: a refused call leaves no relation class behind.
- A number is written in digits with an optional `-` and a decimal point, such as `-3` or `0.1`; a date as `YYYY-MM-DD`. Two equal numbers or dates are the same object.
- `add_value` puts the value at the end of the property's values, or right after the value whose `relationId` is `after`, or first when `after` is `null`. A value the property already has stays where it is, unless `after` is given: then it moves there. It refuses an `after` that isn't a value of the property on the object, or is in the trash.
- `remove_value` moves the relation to the trash. The value's object stays, and the value also leaves the partner on the other object.
- `replace_value` links the new value where the old one stood among the property's values and moves the old relation to the trash, in one commit. It is how a number or a date changes, since a number or a date itself never does. The same value commits nothing; a value the property already has moves into the old one's place. It refuses a relation in the trash, one that isn't a value on the object, a built-in relation, and a new value in the trash.
- A file's `file` has its `path` in its folder, or the path it was last seen at when it is `gone`; its `folderId`; its `mediaType`, which the last name in the path gives; and its current `version`: `contentId`, `size` in bytes, and `modifiedAt`, the modification time the version was first seen with, in UTC. `sameContent` counts the other files whose current version has the same bytes: `here`, `gone` and `inTrash`. `get_object` also gives `files`, at most five of them, those that are here first. It is absent when there is no other file and for an empty file. They hold the same bytes, so they don't confirm each other. `list_objects` with `typeId` `system:file` lists the files. Files are recorded only by the server's folder watch: no tool creates a file or changes its bytes, and `create_object` refuses `system:file`.
- Trashing a property trashes its relation class and its partner with it. The built-in objects, whose IDs start with `system:`, can't be renamed or trashed, and numbers and dates can't be renamed or trashed. Nothing in the trash can be renamed: `restore` it first.

## Reading a file's bytes

`read_file` gives the bytes of a file's current version, so an agent reads the file itself, not only what the Lake has about it. Its result has two content items:

1. The file as JSON in a `text` item: `id`, `name`, `path`, `gone`, `mediaType` and the `version` read. The version's `contentId` names exactly the bytes given, so an agent can write down which bytes it read in one string.
2. The bytes:
   - a text file whose bytes are UTF-8, such as `notes/Дюна.md`, a CSV or a JSON file, as a `text` item. Which files are text comes from the media type their name gives, so a file whose extension Knowledge OS doesn't know, such as `.py` or `.log`, goes as a resource;
   - a PNG, JPEG, GIF or WebP picture of at most 3.75 MB as an `image` item, which a model can look at: its base64 then stays within the 5 MB a model takes for one picture;
   - anything else, such as a PDF, a DOCX, an MP4, a larger picture, or a text file whose bytes aren't UTF-8, as a `resource` item with the URI `knowledge-os://content/<contentId>`, the `mimeType` and the bytes as base64 in `blob`. Claude Code saves such bytes to a file with the matching extension and tells the model its path; the model can then open that file with its own tools, such as Claude Code's `Read` for a PDF. Whether an agent makes sense of a DOCX or a video is up to its own tools. Another client may put the base64 in the model's context instead, where a PDF or a video is of little use: Codex does.

Unlike the other tools, `read_file` has no `structuredContent`: when a result has it, Claude Code gives the model only that and drops the text items, so a text file's words would never reach the model.

A file that is gone from its folder reads too: its bytes stay in the blob store. A file in the trash gives no bytes: `read_file` refuses it (`isError: true`), names it as in the trash and points to `restore`; once restored, it reads as before. `read_file` refuses an object that isn't a file, a file over 10 MB, that is 10,000,000 bytes (the owner downloads it from the file's page), and a file whose bytes the server doesn't have. At that size the answer, with the bytes as base64, stays under 16 MiB, which is what Claude Code is said to read of one answer. The server reads at most two files from the blob store at once, since each read takes the whole file into memory. `read_file` reads only, and nothing the file brings is run.

`read_file` isn't in the toolkit with the other tools (`apps/server/src/ReadFile.ts`): a toolkit tool answers with JSON only, so this one is registered on the MCP server directly, with the same strict input and hints.

## A file's versions

`file_versions` lists every version a file has had, as the web app's History does, and says of the selected one (the current version when `version` is left out) whether its original is whole and what the pipeline's receipt says of its conversion and description. A version's number is its place in the workspace's history, so the numbers have gaps; the answer gives each version's `recordedAt` and the current one's number. It is read from the file's own events in one step, so work on other files does not make it refuse. If the file's present state and its last event differ, the server reads again for up to a second and then answers "History is changing. Try again." A file in the trash has no versions until it is restored; a file gone from its folder has them. All of a file's versions are listed, also one whose bytes a file in the trash holds. `index` and `graph` say, for the note the pipeline holds now for that version's bytes, whether the search index and the graph's store hold it: `ready`, `words_only` (the meaning is not prepared), `waiting`, `failed`, `processed`, `skipped`, `no_note`, `off` or `unknown`, each with a `reason` where it helps and, for a finished graph run, `at`. They say what a store holds or what a past run did, not what a search will find. The protected profile's tool of the same name keeps its own answer.

`read_file` with `version`, a number from this list, gives that version's bytes under the same rules and the same limit of 10 MB; the JSON item then carries `versionNumber`. A number the file does not have is refused in words. The field is listed only where `file_versions` is. An earlier version's note is read with `read_note` and its `contentId`.

## Workspace health

Use `workspace_health` with `{}` on this workspace's MCP address. It has
the same fields as `health` on the local `GET /configuration/models` response.
The Models page refreshes on demand. A read never starts work, contacts a
model or attempts recovery. A caller correlates `operationId` (also the HTTP
`X-Operation-Id`) with `WORKSPACE_HEALTH_READ` by workspace and
`operation_id`. The event reports `channel` (`http` or `mcp`), `completeness`
and the first gap's safe `reason`. Check individual fields even on a partial
read. `observedAt` is UTC at the end of sampling. Services are sampled during
the read, without a cross-service transaction.

- `services` reports the pipeline and search supervisors separately from
  activity and the graph's run slot. A stalled status read timed out after
  1.5 seconds. It does not establish whether the child has stopped working.
  Search activity counts requests for search and answers. Pending vectors
  are the search child's status count, which has no queue-age field.
  `latestError` combines the observed supervisor history, handoff, failed
  current steps, search requests, note delivery, status errors and last
  graph run. No error observed is a statement about these sources only.
- `queues` gives waiting counts and the longest wait in milliseconds for
  dispatch, submission, restart, conversion, description and index delivery.
  Unknown counts are null with a reason. A null wait with zero waiting items
  means no wait applies. `groups` separates attempts by state and reason,
  including running and terminal steps excluded from waiting counts.
  Attempts count dispatches or unreleased starts for that step and epoch.
  Eligibility means due under the worker's current policy. Retry delays
  give the earliest next retry in a group. Waits round down, delays round
  up, to whole milliseconds. The worker uses the time a stage became due
  and the hold last observed by the worker. Reading cannot probe weights
  or release a hold. An unreconciled index queue is unknown.
- `models` reports checked roles and permitted model names. The configuration
  check has no model revision field, so `version` is null with
  `versionReason: "not_reported"`. The configuration schema version and
  model name do not establish the deployed revision. A changed file or
  supervisor generation marks the previous check stale.
- `storage` uses filesystem bytes available to this process per role. Several
  roles may use the same volume. `backup` reads the private per-setup
  verification receipt published in the selected backup directory after
  a successful snapshot. It checks the profile and setup binding, workspace,
  manifest digest, mandatory inventory and timestamp. `verifiedAt` is the
  completion time and `ageMs` measures age since `capturedAt`. Older copies
  without a receipt give no verification time. The receipt neither replaces
  the saved CLI result nor tests current restorability. Freshness stays
  unknown with `no_policy` regardless of a single restore's age limit.
- Bounds per read include one authenticated 32 KiB response per ready
  child, 128 groups per queue source, 100,000 host entries, 100,000
  pending index entries, 10,000 pending or failed worker steps with a
  200 ms iteration budget, the existing 1 MiB configuration digest limit,
  64 checked roles and at most eight backup locations. Each receipt is
  limited to 4 KiB and its manifest to 4 MiB. An incomplete observation
  never reports a sampled prefix as the full queue. No paths, raw worker
  rows, private inventory or credentials are returned.

## The pipeline's processing and notes

A file the folder watch or an upload records is handed to the file pipeline, which makes one Markdown **note** of each **content** (the bytes a version's content ID names). The note is not a text of the Lake: the pipeline keeps it, outside the Lake, for now. Two tools read it. They hold no pipeline logic: a version's state is the one the web app's Processing column shows, from the same function, and neither tool writes anything, to the Lake, the data directory or the pipeline. They name only file IDs, content IDs, note content IDs and epochs, never the pipeline's own item IDs or event numbers. A **note content ID** is `sha256:` and the SHA-256 of the note's UTF-8 bytes. The **epoch** counts the pipeline's runs on a content: processing again starts a new epoch and writes a new note. Only the owner's devices reach the tools, and they already reach any content's note through `GET /notes/<content ID>` and its bytes through `GET /content/<content ID>`.

**`processing`** says where the pipeline stands. `fileIds` ask for those files' current versions; `contentIds` ask for every file whose current version has that content, ordered by file ID. A file in the trash is left out, and so is a content whose every holding file is in the trash: their IDs are listed in `inTrash` and the call is not refused. A file ID that names no object, an object that isn't a file, or a file with no version yet refuses the whole call (`isError: true`, with the ID, what is wrong and the call's `operationId`), and so do more than 200 versions after the content IDs are resolved. A refused file ID is named in the message by its place in the list, such as `fileIds[1]` (counted from zero, as the log's `index`). The versions come as the file IDs' first, then the content IDs', each as asked. A content ID no file's current version has goes into `notHeld`; its note can still be read with `read_note`. The answer is `structuredContent`:

- `operationId`: this call's operation in the server's log.
- `pipeline`: `{"state": "ready"}`, `starting`, `stopping`, or `{"state": "down", "reason"}`. A pipeline that is not running is an answer, not an error: each version then reads what the mapping gives it: `unavailable` with the pipeline's state as `why`, or its hand-off state (a file gone from its watched folder stays `not_watched`).
- `versions`: per version, `fileId` and `contentId`; `state`, one of the Processing column's ten (`queued`, `converting`, `enriching`, `ready`, `ready_base`, `not_read`, `not_supported`, `not_handed_over`, `not_watched`, `unavailable`); `why`, the reason code, when there is one; `final` (true: the state changes only when the content is processed again); `running` (the worker is on this version in the step the state names); `notRead`, a list of `{job, reason, units}`: the pictures or pages the conversion did not read, by job and reason, present on `ready` and `ready_base`, and on `enriching` while the description waits for them, and only when the conversion left some unread (the web app reads every reason among them as "Partly read", except the owner's choices and those that lost nothing; `page_model_set_up_since` is a picture that no page model was set up for, or no rule let go to it, when the file was converted, and that the settings of today would send: nothing reads it by itself, and `retry_group` with `convert` and `pages_unread` does); `readLater` (true, only while those pictures will be read by themselves when the page model answers again; the note's content ID and epoch then change; on `enriching` it says that the text is ready and the description follows the pictures, or goes ahead after the longest wait, by default a day); `rereadFailed`, the reason code, on `ready` and `ready_base`, when the file was read again and that reading failed: the text is the one that stood before; its description may be newer; `newDescriptionFailed`, the reason code, when the new description of a file read again failed: the text and its description are the ones that stood before; `note`, `{contentId, bytes, epoch}` of the note the pipeline holds now, or null; and `stages`, the pipeline's own answer for the content, `{epoch, convert, describe}` with each stage `{state, reason?, model?, at?}`, or null while the pipeline has none. `ready_base` is a note that is final without enrichment, and `why` says why (such as `model_not_configured`). `stages` can show the previous run's finished stages while `state` says `queued`, for a version the host is handing over again.
- `notHeld`: the content IDs asked for that no file holds.
- `inTrash`: always present, empty when nothing asked is in the trash. The IDs asked for that are left out because of the trash: a file ID of a file in the trash, or a content ID whose every holding file is in the trash (a content one file holds outside the trash is not). The file IDs come first, then the content IDs, each as asked; an ID asked twice is listed twice. Nothing else is said of them: restore the file to see them. The 200-version limit counts the versions answered.

For the same versions at the same moment, `processing` and `POST /processing` give the same availability and the same `state`, `why`, `final`, `running` and `notRead`. The two count their own 60 seconds for a version the pipeline doesn't know yet, so one may say `queued` while the other says `not_handed_over`. `GET /notes` (its `processing`) and `read_note` do not carry `notRead`: their state is built from the note read, which has no conversion stage.

**`read_note`** gives the note of a file's current version (`fileId`) or of a content, whatever file holds it (`contentId`, as `GET /notes/<content ID>`; it reads an earlier version's note too). Give exactly one of them. Its result has no `structuredContent`, for the reason `read_file` has none, and so is registered on the MCP server directly (`apps/server/src/McpPipeline.ts`). It has a `text` item with the answer as JSON, and, when a note is found, a second `text` item with the page.

The note is read in **pages** counted in the note's UTF-8 bytes. `offset` (from 0) is where the page starts and `maxBytes` (1,024 to 1,000,000; 32,000 by default, sized for a model to read through Claude Code) the most it holds; it ends at the last character boundary that fits, so no character is split and a page may be up to 3 bytes short. The JSON with a note has `operationId`, `pipeline`, `fileId` (null when asked by content), `contentId` (the source version's), `found: true`, `note: {contentId, bytes, epoch}`, `state`, `why` and `final` as `GET /notes` gives them, `describe` (the enrichment stage), `speakers: "not_marked"` (only on every page of the note of a described recording, read from the note's own header: its transcript does not show who is speaking, so a name given to a speaker may be inferred), and `page: {offset, bytes, next}`, where `next` is the offset of the next page or null at the end. `state` tells an enriched note (`ready`) from a base one: `ready_base` is final without enrichment, `enriching` is the base note with enrichment still to come (`final: false`). The pages joined in order from offset 0 are the note's bytes, and their SHA-256 is the digest in the note content ID.

**A note that changes.** Pass the first page's `note.contentId` as `noteContentId` with each later page. If the note now has another note content ID, because the content was processed again or the file has a new version, the call is refused (`isError: true`) and the message names the current note content ID, its epoch and its source content ID: start again from offset 0. Without `noteContentId` the page is given and carries the note's own content ID, so a caller can see that pages belong to two notes. A note with `final: false` may still change; keep a note when `final` is true.

Without a note the JSON is `{operationId, pipeline, fileId, contentId, found: false, reason}` with `isError: false` and no second item. `reason` is `no_note` (the pipeline has none for the content now; `processing` says why), `pipeline_unavailable` (the pipeline is not ready; `pipeline` says how), `file_trashed` (the file asked for is in the trash, or every file whose current version has the content is; `contentId` is the file's current content, or null for a file with no version; no note is read; `restore` brings the note back, the same note), or a read failure that passes by itself (`transport_failed`, `request_timeout`, `door_busy`, `queue_full`, `stopping`). It is answered whatever `offset` and `noteContentId` say. A read that doesn't pass by itself (`note_digest_mismatch`, `invalid_response`, a code the service refused the read with), an `offset` at or past the end of the note (offset 0 always reads) or inside a character, and a file ID refused as in `processing` are `isError: true`.

**Cost.** Every page reads the whole note once from the pipeline (up to 16 MiB) and keeps nothing; a note of 16 MiB in pages of 1,000,000 bytes costs 17 reads. At most two `read_note` calls hold a note at once, and a third waits. The web app's `GET /notes` route is outside that limit, and so is the view's read for a call that was interrupted.

`processing` gives `state: ready` with `why: described_unreviewed` for a description that is a draft stopped by its time and that no later pass reviewed: it may be incomplete or hold an error a review would have found; say so when you quote it.

`processing` (and the state `read_note` carries) can answer `queued` with `why: enrich_again_waiting` while an earlier note is present, only between an accepted `enrich_again` (or a click in the web app) and the opening of the new epoch.

**`descriptionAttempts`** on a `processing` or `POST /processing` version gives the observed service `epoch` and `count` of unreleased description starts in it. The count excludes conversion starts. A measured zero is possible, even in epoch zero. Missing data, including a submission without an item, gives no field. A pending `enrich_again_waiting` still reports the prior epoch until the next one opens. A worker counts up to three starts per step per epoch. One start can involve several model calls. These counts give neither permission to retry nor a lifetime spending limit.

An accepted describe-only request may open one epoch. Check `processing` after an uncertain acknowledgement. The host keeps the agent reservation if it loses the response after dispatch and does not automatically resend the restart. Neither acceptance nor acknowledgement establishes completion. A later explicit request checks eligibility again for the current file and content. The request does not pin the epoch. A graph skip never initiates a retry.

**`enrichAgain`.** A version in `processing` carries `enrichAgain: true`, and only then, when Enrich can be run again from the stored base: the version is final, has a note and ended `ready` with a capped description (`described_capped`) or ended `ready_base` with a failed description for one of these reasons: `model_refused`, `model_key_refused`, `model_allowance`, `description_cap`, `model_answer_invalid`, `model_answer_truncated`, `model_timeout`, `model_unreachable`, `model_budget`, `attempts_exhausted`, `unexpected`. A final stored text or document note (excluding images and recordings) also qualifies when the description was `skipped` for `model_not_configured`. This code can also reflect a failed readiness check or a missing spending limit. A final DOCX, PDF or CSV note also qualifies when the description was `skipped` for `section_map_unavailable`. Setting up a model does not start this work. The pipeline checks the stored base, model and egress permissions on request. The web app's Note panel shows its "Enrich again" button from the same flag (`POST /processing/enrich-again`).

**`enrich_again`** runs the describe step again for a file's current version from the base the pipeline kept (`fileId` and `contentId`, both required, no other field). If a DOCX, PDF or CSV lacks required section data, the same request first rereads the retained original locally. If the original is missing, unreadable or changed, or local reading fails, the previous note remains available and no description is requested from the model. The note is also kept, and no model is asked, when it holds text that a page model read from its pictures or pages (check `page_model_text_would_be_lost` in `operations_status`), or when the local reading of a DOCX reports missing text that the note has (check `text_would_be_lost`). A PDF is not compared: rereading it leaves out running page headers and footers. The description then ends `skipped` with `section_map_unavailable`. `enrichAgain` stays true and the call still counts USD 0.50, so do not repeat it: it ends the same way. It is not read-only and not idempotent (`readOnlyHint: false`, `destructiveHint: false`, `idempotentHint: false`, `openWorldHint: true`). It is off unless the workspace's models file turns it on: `mcp_enrich_again = true` in the `harness_generate` job, read from the latest models check; `mcp_spend_per_day` (USD 0.50 to 10, 2.00 when absent; a value out of range makes the models file invalid) is the day's limit for agents. Each accepted call counts USD 0.50 against the limit in a ledger of the workspace's own (`enrich-again-mcp.sqlite3`, local day); a call the pipeline refuses after counting gives its USD 0.50 back. The web app's clicks are not counted. The result is a JSON text `{operationId, fileId, contentId, epoch, acknowledged}`: `acknowledged: false` and `epoch: null` mean the service had not yet answered; read the outcome with `processing`. A refusal is `isError: true` with a message, `Reason: <code>.` and `Operation <id>.`. The reasons, in the order the checks run: `update_in_progress` (the app is being updated; nothing was started), `mcp_enrich_again_off` (the setting is off, or no models check has been read, so it can't be known), `unknown_file`, `file_trashed`, `not_current` (the content is not the file's current one), `pipeline_unavailable`, `digest_busy` (the version is queued or at work), `not_allowed` (with `state` and `why`: `enrichAgain` is not true for it), `mcp_daily_limit` (with `limitUsd` and `spentUsd`), `ledger_unavailable`, and the pipeline's own refusals `epoch_not_final`, `base_unavailable`, `model_not_configured`, `egress_not_allowed`, `speech_text_not_authorized`. The server logs `ENRICH_AGAIN_ACCEPTED` and `ENRICH_AGAIN_REFUSED` with the operation ID, never a file's path or text, `ENRICH_AGAIN_RELEASE_FAILED` (importance 10) when a reservation could not be given back, and `ENRICH_AGAIN_MCP_SETTING` when a models check is read. A file ID is logged only in the Lake's own shape.

**Failures inside the server.** Each comes back as `isError: true` with a message that names the operation ID, never a generic text, and the server's log has an event with that ID:

- a pipeline view that answers another number of versions than asked: "The server couldn't tell where these versions stand.";
- a pipeline view that refuses the list of versions (which the tool's own input checks make unreachable): "The pipeline view can't take this list of versions.";
- an error nobody foresaw in either tool: a message that says an error inside the server stopped the call.

**What stays when the note's storage moves.** The note is kept in the pipeline's store. If a record of it is later added to the Lake, with its bytes in the blob store, neither tool changes: the inputs (file IDs, content IDs, `offset`, `maxBytes`, `noteContentId`) and the outputs above stay, and the note content ID is the content ID the note's bytes would have in the blob store. Only where `read_note` learns which note belongs to a content, and where it reads the bytes, would change. `state`, `why`, `final`, `running` and `stages` come from the pipeline in either case, so `read_note` answers `found: false` with `pipeline_unavailable` while the pipeline isn't ready. Which note is given while a version isn't final may differ if the note is recorded in the Lake.

**No feed.** The pipeline's change feed has no tool. No MCP client polls: an agent asks when it works, and `processing` says which versions are final and their note content IDs. Its positions are the pipeline's own event numbers and its events name the pipeline's item IDs, which would mean nothing once notes are recorded in the Lake. A reader that needs a "new note" signal, such as the next pipeline, is a program the server starts, and gets one record per verified final note (file ID, source content ID, note content ID, epoch) fixed together with the note's home.

## Searching the notes

**`search`** finds notes by words and by meaning, in the Markdown notes the pipeline made. It is a toolkit tool, so its answer is `structuredContent`, and it only reads. It holds no search logic: the server starts a search module beside the pipeline (`apps/search`, [architecture.md](architecture.md)), feeds it every note and the files that hold each content, and the tool shapes the question and the answer.

A **passage** (the answer's `units`) is a part of one note that can be cited: a fragment, a section, a window of speech, a slide, a block of spreadsheet rows, or a section under a heading, at most 2,000 characters. A guide row of a note (a summary point, a Contents part or topic, a fact, an outcome, a credit, a PDF section entry, or its topic, summary and tags) is searched too, and a hit on one returns the passage it cites, with the row in `via`.

Input, all strict (an unknown field, a value out of range, an empty list, an unknown kind or document type, or a malformed content ID is `-32602`):

| Field | Meaning |
|---|---|
| `query` | 1 to 1,000 characters after trimming |
| `limit` | The most notes, 1 to 50, default 8 |
| `unitsPerNote` | The most passages of a note, 1 to 10, default 3 |
| `versions` | `current` (default): only contents some file has as its current version. `all`: every content indexed, an earlier version's too |
| `filters.kinds` | The note header's kind: `text`, `pdf`, `media`, `image`, `docx`, `pptx`, `xlsx`, `csv`, `html`, `epub` |
| `filters.docTypes` | The header's `doc_type`: `chat`, `meeting_notes`, `contract`, `report`, `plan`, `letter`, `note`, `table`, `calendar`, `article`, `other`. A test requires this list to equal `DOC_TYPES` in `apps/mdfy-pipeline/src/memory_os/description.py` |
| `filters.people`, `organizations`, `places`, `tags` | 1 to 20 values of 1 to 200 characters; a value matches a member of the note header's list exactly after case folding, Unicode normalisation and collapsing spaces, so a note without these lists never matches |
| `filters.fileIds` | 1 to 200 file IDs: the contents these files hold now and, with `versions` `all`, every content the server has seen them hold |
| `filters.contentIds` | 1 to 200 content IDs |

Filters are applied to the set of notes before anything is ranked, so a filtered answer is never emptied by the engines' cut. Within a field any value matches; fields combine, all must hold. A file ID that names no object, or an object that is not a file, refuses the call (`isError: true`, naming the ID's place, such as `filters.fileIds[1]`, and the `operationId`), as in `processing`; a file with no version yet is accepted and matches nothing.

**The trash.** A content whose every holding file is in the trash is searched under neither value of `versions`: no note, no passage, whatever the filters. The ID of a file in the trash in `filters.fileIds` matches nothing under either `versions`: the server drops it from the filter before the module sees it, and the call is not refused. When every ID given is in the trash, the module is not asked: the answer has `notes: []`, `search` and `index` as the server knows them, and no `engines`. `answer` treats the IDs the same way, answers `no_passages` without a model call when every ID is in the trash (an instance that cannot answer keeps its refusal), and does not reuse a cached search that holds a note now in the trash. Restoring the file brings everything back without the note being made or indexed again. Search and `answer` follow a trash or a restore within a moment (one send of holders to the module), the other tools at once.

The answer:

```
{ operationId,
  search: { state: "ready" } | { state: "starting" } | { state: "down", reason } | { state: "stopping" },
  index: { notes, units, pendingNotes, pendingVectors, complete },
  engines: { words, exact, vectors, reranker, vectorsUpstream? }, // absent when the module did not answer
  notes: [{ contentId, note: { contentId, epoch, bytes }, current, fileIds, kind, docType, topic, score,
            units: [{ unitId, family, anchor, range: { offset, bytes }, page?, time?, segments?, slide?, sheet?,
                      columns?, rows?, context, text, truncated, rank, score, relevance?, matched, via }] }] }
```

- `rank` is a passage's place in the whole answer, 1 to N across all notes: sort every passage by `rank` to get one list from best to worst. `notes` come by their smallest `rank` and a note's passages by `rank`, so one note's ranks need not be next to each other (the second note's best passage may hold rank 2 while the first note's third holds 5). `score` is the fused score of words, exact terms and meaning, 0 to 4, comparable within one answer; with the reranker used, a passage of lower `score` may hold a better `rank`. `relevance`, 0 to 1, is the reranker's score and is only on the returned passages the reranker scored: the reranker scores up to 30 passages of the whole ranking, chosen before each note is cut to `unitsPerNote` and before the notes are cut to `limit`: the first 20 passages by `score`, whatever their place in their note, and the best passage of each other note among the first 20 passages once each note is cut to `unitsPerNote`, at most 10 more; so an answer may carry it on fewer passages, and the reranker may bring in a note of lower `score` or a passage that is not among its note's best by `score`; never compare it with `score`. The reranker chooses among the same passages whatever the `limit`, so a smaller `limit` gives the first notes of a larger answer when the scores are the same.
- `kind` is the note header's kind, or `unknown` for a note without a header; it is never null (`docType` and `topic` can be).
- A note ranks by its best passage. `contentId` is what `read_note` takes; `note.contentId` is its `noteContentId`; `current` says whether some file has the content as its current version, and `fileIds` which files.
- `range` is in UTF-8 bytes of the note: `read_note` with `offset` = `range.offset`, `maxBytes` the larger of `range.bytes` and 1,024, and `noteContentId` = `note.contentId` gives a page that starts with the passage. `text` is at most 800 characters of the passage; `truncated` says it is longer.
- `matched` says which engines found the passage (`words`, `exact`, `vector`); `engines` says which took part: `words` and `exact` are `used` or `no_terms` (the query had none), `vectors` (meaning) is `used`, `pending` (some passages have no vector yet), `loading` (the job's first check has not answered), `not_configured`, `timed_out` (this query's embedding passed its deadline), `unavailable` (the provider is rate-limited, erring or unreachable) or `failed` (no readable key, refused, a bad answer); `reranker` is `used`, `not_needed` (fewer than 2 candidate passages in the whole ranking, not when the answer holds fewer than 2), `loading`, `not_configured`, `timed_out`, `unavailable` or `failed`. `vectorsUpstream` (only with a cloud embed job) says whether meaning search uses one fixed upstream (`pinned`), lets the provider choose one per call so the same query can rank differently (`unpinned`), or uses another upstream than the one that built the index (`mismatch`), which the operator fixes by reindexing; the results answer either way. Whatever they say, words and exact terms answer, and a reranker that did not run leaves the fused order, never an error.
- An answer may take up to 45 s when a model is slow; past its models' deadlines search answers by words. An MCP client should wait at least 45 s for the `search` tool.
- A module that is not ready is an answer, not an error: `search.state` says so, `notes` is empty and `isError` is false. `starting` is the first seconds of a start, `down` has a `reason` (`disabled` when the server was told not to run it), `stopping` the end of a run.
- `index.complete` is true when the server has compared the module's index with the pipeline's notes at its last start, no note is waiting to be sent and no passage waits for its meaning to be indexed (`pendingVectors` is 0). Until then results may be incomplete; `pendingNotes` counts the notes waiting, `pendingVectors` the passages whose meaning is not indexed yet.
- An error nobody foresaw is `isError: true` with a message that names the `operationId` and never the error's text.

**Log.** Each call, by the tool or by the route, is one operation in the server's log, function `McpSearch`, with `channel` (`mcp` or `http`): `MCP_SEARCH_READ` (counts and sizes, with the states of `vectors` and `reranker`: the query is counted in characters, never logged), `MCP_SEARCH_UNAVAILABLE`, `MCP_SEARCH_REFUSED` and `MCP_SEARCH_FAILED`. The server's own events of the module (`Search`, and the module's, relayed) are in [architecture.md](architecture.md).

**Who uses it.** One request and one answer, written once, here. The console (`pnpm --silent run search "question"`, [development.md](development.md#search-by-hand)) is an MCP client of this tool: it asks as an agent does, over `/mcp`. The web app sends the same request to `POST /notes/search`, which answers the same JSON as the tool's `structuredContent` (a refusal is `{ "message", "operationId" }` with status `400` or `502`, a request whose `Content-Type` is not `application/json` is `415`, and a body that is not JSON or that the input schema refuses is `400`; the module is asked in neither case). The route and the tool call one function, so they cannot differ. The events carry `channel`: `mcp` for the tool, `http` for the route; a body the route refuses is `SEARCH_REQUEST_REFUSED`, function `SearchRoutes`.

**One example**, which a server test decodes with the tool's own input and answer schemas (an unknown field fails) and a web test decodes with the web app's reader, so this text, the server and the web app fail together when one moves. The request:

<!-- search-example-request -->
```json
{
  "query": "when must the supplier deliver",
  "limit": 5,
  "unitsPerNote": 2,
  "filters": { "kinds": ["pdf", "docx"] }
}
```
<!-- /search-example-request -->

and its answer:

<!-- search-example-answer -->
```json
{
  "operationId": "6f1d2c9e-3b7a-4c55-9a21-0e8d4b6f7a13",
  "search": { "state": "ready" },
  "index": { "notes": 42, "units": 1311, "pendingNotes": 0, "pendingVectors": 0, "complete": true },
  "engines": { "words": "used", "exact": "no_terms", "vectors": "used", "reranker": "used" },
  "notes": [
    {
      "contentId": "sha256:f245bf6913791c35ae6570bbb86958c35ac200bf95291ca841ef96d4b2cdf5f6",
      "note": { "contentId": "sha256:ca89aaca6c6f0a4d29a871f07034320dcf304b99811f305c3ff9036a4a2fc8cc", "epoch": 1, "bytes": 48210 },
      "current": true,
      "fileIds": ["8c7dd922-ad47-494f-a02c-388e12c00eac"],
      "kind": "pdf",
      "docType": "contract",
      "topic": "Supply contract for office furniture",
      "score": 3.412,
      "units": [
        {
          "unitId": "f12", "family": "fragment", "anchor": "mdfy-v3-0-f12",
          "range": { "offset": 18234, "bytes": 1890 },
          "page": { "first": 3, "last": 3 },
          "context": "Supply contract for office furniture · 4. Delivery",
          "text": "4.1. The Supplier delivers the Goods within 30 (thirty) calendar days of the advance payment…",
          "truncated": true,
          "rank": 1, "score": 3.412, "relevance": 0.947,
          "matched": ["words", "vector"], "via": ["unit", "fact"]
        },
        {
          "unitId": "f13", "family": "fragment", "anchor": "mdfy-v3-0-f13",
          "range": { "offset": 20124, "bytes": 1102 },
          "page": { "first": 3, "last": 4 },
          "context": "Supply contract for office furniture · 4. Delivery",
          "text": "4.3. A delay of more than 10 days entitles the Buyer to a penalty of 0.1% of the price per day.",
          "truncated": false,
          "rank": 3, "score": 1.874, "relevance": 0.512,
          "matched": ["words"], "via": ["unit"]
        }
      ]
    }
  ]
}
```
<!-- /search-example-answer -->

**What search does not do yet.** None of these is built; each would change this contract for the tool, the console and the web app together.

- Paging past 50 notes: `limit` is at most 50, with no next page and no total count.
- A date range: there is no date filter, and which date it would use (the file's modified time, the document's own date, or when it was indexed) is not decided.
- A folder: only `filters.fileIds` (at most 200 files); a folder of more than 200 files cannot be expressed.
- Within one note, more than 10 passages: needs paging.
- File names in the answer: `fileIds` only, so a client asks `get_object` once per note.
- Which words matched inside a passage: `matched` says which engines, not where.
- The Lake's own objects, names and texts: search covers the pipeline's notes only.
- An earlier version's passage in the web app: `versions: "all"` hits may have no file, and the Note panel shows a file's current version only.
- Excluding (not) filters and sorting by date.

**Searching within one note.** Send `filters.contentIds` with that note's content ID, `limit: 1` and `unitsPerNote` up to 10: the answer holds up to 10 passages of that note.

## Answering from the notes

**`answer`** (`apps/server/src/McpAnswer.ts`) runs the same search as `search`, with the same input (`limit` 8 and `unitsPerNote` 3 unless given) and one more optional boolean, `graph`, and has one model write a short answer from at most 8 of the passages found (with `graph: true`, and the graph's links of the people, tasks, projects, organisations and meetings the question names), in the question's language and script. Every statement cites the numbers of the passages that support it; a statement the passages do not support is removed before anything is shown. Decisions, commitments, dates, sums, assignees and who said what are also checked against the cited passages by a second model call, and a statement that fails is removed, never edited: "proposed" never turns into "approved".

`graph` is read only when asked (SPEC-326 Amendment 2): `true` also uses the graph's links of the people, tasks, projects, organisations and meetings the question names, each read from a passage the answer returns, at most 12, each with its dates and whether it is current; `false` or absent writes the answer from the passages alone and does not read the graph (`graph.state` `off`, `graph_decided_by` `default` when absent). With `graph: true` a year inferred for a graph fact the answer used is shown with `yearQualifier`; without the graph, any figure that the cited passages do not hold in this notation carries the mark `number_not_in_cited`, and so does a statement that puts a year beside a day when no cited line (of the passage's text or its context) does. The mark is set again from the final citations, so it can appear or go after the meaning check. There is no router: code picks the facts (the selection model only reorders them when one is configured). Anything that is not a boolean, `null` included, is `-32602` over MCP and `400` on the route; `search` takes no `graph`. The web app's search page asks the same through `POST /notes/answer`, and `GET /notes/answer` says whether this instance can answer.

The answer:

- `operationId`, `searchOperationId` (the search the passages came from) and `searchReused`; `search`, `index` and `engines` as in `search`. `index.complete` false means notes or their meaning were still being indexed when the passages were found, so the answer may miss what they hold: say so with the answer. The web page says it under the answer, and the server's `MCP_ANSWER_READ` line carries `complete`.
- `answer.state`: `answered` (statements follow), `not_found` (the passages do not answer; `missing` says what they lack), `rejected` (no statement could be shown: `reason` says why: `all_statements_removed`, every statement failed a check; `wrong_language`, the answer came back in another script than the question; `no_statements`, the model wrote none), `timed_out`, `unavailable` or `failed` (the model gave no answer; the passages are still there; `reason` `job_held` says the model failed on an answer a moment ago, so this one was not asked, and `answer_cut` that its reply was cut short), `no_passages` or `search_not_ready` (nothing to write from).
- `answer.statements`: each a plain `text` and its `cites`, an `id` (`s1` to `sN`), the numbers of the graph links it used in `facts` (empty when none, or when the graph is off), its `kinds` (the checked kinds it holds: `decision`, `commitment`, `date`, `sum`, `assignee`, `attribution`), `check` (`supported`: checked against its cited passages; `not_needed`: no checked kind in it, or a sentence was withheld, see `lines`, `unresolved` when dates conflict or `unavailable` when a source cannot be confirmed) and `links`, reserved and always `null`, `lines` (present only when a sentence made from a recording was withheld because it might name the wrong person: the recording's own words with their times, `{passage, segment, startMs, endMs, noteRange, text}`, which `text` repeats one to a row as `[0:00:10.700] text`; quote them, do not say who spoke; a jump in `segment`, or a row `…` in `text`, means something was said between; empty when no line could be matched and `text` is only `…`, then open the citation; with `lines`, `facts` and `kinds` are empty, `marks` is `["speaker_not_marked"]` and `check` is `not_needed`, or `unavailable` as before when the source changed or could not be read), and `marks`, among them `speaker_not_marked` (a cited passage is the transcript of a recording, which does not show who is speaking: a name given to a speaker may be inferred, so do not report it as established); `missing`, one sentence or `null`; `removed`, how many statements either check removed; `removedMeaning`, how many of them the meaning check removed.
- The answer rechecks versioned graph evidence against the current note
  within the same read budget as its citations. An `evidenceStatus` of
  `changed` or `unavailable` marks the affected fact, review entry or
  statement. Present these as earlier or unconfirmed evidence. Affected
  facts have `current` and `verified` set to false. Statements keep their
  words and citations with `check` set to `unavailable`. A changed
  publication also clears `index.complete` for the affected answer. This
  includes a reused search passage with a confirmed version mismatch,
  even without graph links. Missing preview geometry or an unavailable
  original alone does not invalidate text checked against the note.
- A statement with `check` set to `unresolved` carries a `qualifier` with
  `reason` set to `date_conflict`, the relevant `passages` and all date
  `alternatives`. Report the action with the conflicting dates explicitly
  unresolved, even if the model counted that statement as supported in
  `meaningCheck`. The original words and citations remain available.
- Each statement carries `destinations` in `cites` order. Each names the
  passage, including an unavailable one. A temporary `reference` binds
  `fileId`, original `contentId`, `noteContentId` and `epoch` to this
  workspace, client channel and the current version event of the selected file. Returning to earlier bytes requires a new reference. An in-memory workspace holds up to 1,024
  references for at most 15 minutes. Get a new answer after expiry,
  eviction or restart. Keep references out of URLs and logs.
- After rejection with `all_statements_removed`, `passages[].sourceReference`
  opens retrieved material (`purpose: passage`) without a statement.
  Otherwise check `sourceUnavailable` or the preview reason. The passage
  remains uncited. Use its pinned note and range for `read_note`.
- A resolved exact time preview may include `preview.contextReference`.
  Pass it as `reference` without a choice for up to one more second
  on each side of that segment on the same track, within the original
  expiry. Compare transcriptStartMs and transcriptEndMs with playback
  startMs and endMs. Speech can still extend beyond the clip.
- Use `read_citation` with the reference returned by MCP. Web uses its own
  reference in a JSON POST to `/notes/citation`. Only provide `choice`
  to select one of the locations actually offered, starting at 1.
  Responses carry an operation ID and a preview, or a refusal. A
  `passage` preview gives a reason and may offer choices. Keep using the
  cited note range when the original cannot be located. MCP sends JSON
  metadata as text and any PNG or WAV as a separate media item. Web gets
  those same bytes as base64 in `preview.data`. Reading incurs no model call.
  A place in an original of any size that has a note opens (a text over 50 MiB opens as a passage with the reason `limit`); a clip or a page of a large file can take up to 90
  seconds on a slow disk. A client or a proxy with a shorter limit than 90 seconds (60 seconds is usual) ends the
  request first and shows its own message. A refusal carries a closed `reason` and one sentence that says what
  happened; ask the question again only for `reference_unavailable` and `changed`.
- `answer.meaningCheck`: `state` (`done`; `not_needed`, no kept statement holds a checked kind; `not_run`, no statement reached the check; or why it could not run: `timed_out`, `unavailable`, `failed`, `bad_answer`, `daily_cap_reached`, `no_time`), `version` and the counts `checkable`, `supported`, `overstated`, `contradicted`, `unsupported`, `unchecked`. When the check could not run, no statement and no `missing` is shown (state `rejected` with `check_unavailable`, or `not_found` with `missingOutcome` `unchecked`): nothing unchecked is shown as checked.
- `answer.removed` and `answer.removedMeaning`: `removed` counts the statements removed by both checks (not validly cited or holding markup, or not confirmed by the meaning check); `removedMeaning` is the part the meaning check did not confirm in the passages. The check can also drop a true statement, so do not say that the passages say otherwise; read the passages.
- `answer.graph`: `state` (`used`: at least one link was sent; `none_found`; `off`, the request did not ask for the graph (`graph` absent or `false`); `not_read`, a request for the graph (`graph: true`) stopped before the read; or why the graph could not be used: `not_configured`, `absent`, `unreadable`, `schema_mismatch`, `empty`, `timed_out`, `too_large`, and then the answer is written from the passages alone), `seeds` (`named`, `owner`, `passages`), `objectsVisited` and `facts`: each link or value sent, with its `n` (the number the model saw), `subject`, `relation` (the registry key), `object` (or `null`), `value` and `valueKind` (`object`, `member`, `date`, `number`, `text`), `validFrom`, `validTo`, `timeKind`, `current` (false when the link or value ended or was replaced: the answer says so and never gives it as the present state), `passage` (the passage that holds it), `quote`, `assertion`, `origin` (`model` or `code`: who tagged it), `cited` and `author`, reserved and always `null`, and the fields of SPEC-326: `kind` and `basis` (as in the evidence), `modality` (the model's reading: `asserted`, `decided`, `proposed`, `reported`, `hypothesis`, `conditional`, `negated`, `completed`, or `null`), `speaker`, `marks` (what code doubts, the fact being kept: `doer_not_named`, `end_not_named`, `number_unmatched`, `speaker_unconfirmed`, `identity_unresolved`, `year_inferred`, `date_conflict`, `link_look_disagrees`), `asWritten` (the date as the note writes it), `yearQualifier` (`written`, `year`, `basis`: only when the year is not written), `alternatives` (the other readings of a date, only with `date_conflict`) and `candidates` (the other objects it may be, only with `identity_unresolved`). Only facts whose quote stands in a passage the model was given are sent, and a fact the selection did not take is not.
- `answer.passages`: numbered as the model saw them, each with `cited`, its note's `contentId`, `range` (for `read_note`, as in `search`), `fileIds`, `kind`, `topic`, its place (`page`, `time`, `slide` or `sheet`), `text` (at most 800 characters) and how much of it the model was given (`sentBytes`, `sentWhole`), `origin` (`search`, or `graph` for a passage that holds a graph link's quote and was not among the search's: numbered after the search passages and not in the search's results), `objects` (the graph's objects read from the passage, as `objectId`, `name`, `type`; empty when the graph is off or not read) and `author` (reserved, always `null`); `passagesWithheld`; `model` (`provider`, `model`, `locality`).

It needs the models file's `answer` job ([models.example.toml](models.example.toml)). Without it, the call is a tool error that starts with `answer_not_configured`, and `search` still works; a job the file's rules refuse starts with its reason. Spending is capped by the job's `spend_cap_per_answer` (above 0 and at most 0.10 USD, default 0.02) and `spend_cap_per_day` (above 0 and at most 10 USD, default 1.00); once the day's spend is used up the call is a tool error that starts with `daily_cap_reached`. While the app is being updated the call is a tool error that starts with `update_in_progress`, and nothing is spent. A file ID in `filters.fileIds` that is unknown or not a file is refused, as in `search`. Every new field is on every answer, with its empty value where the graph or the check was never reached (`meaningCheck.state` `not_run`, `graph.state` `off` when `graph` is absent or `false`, or `not_read` for `graph: true`). Each call is one operation in the server's log, function `McpAnswer`, with counts, states (including `graph` and `removed_meaning`) and reason codes, never the question, a name, a passage or a statement. The tool is marked read-only and open world, and not idempotent: each call writes anew and spends money.

## The owner's inbox of proposed types

The graph reads notes and proposes types and link types the registry lacks; the owner's inbox holds them until they are decided ([SPEC-101](../apps/mdfy-pipeline/docs/specs/SPEC-101-the-inbox-of-proposed-types-is-a-page-of-the-app-and-tools-of-its-mcp.md)). These tools relay the graph module's own inbox tools under its names and properties and return its `structuredContent` as it is, `run_id` included. Each call asks the module in a short-lived child process, one at a time.

| Tool | Input | Result |
|---|---|---|
| `inbox_list` | optional `status`: any of `pending`, `deferred`, `accepted`, `merged`, `rejected`, `applied` (default pending and accepted) | `entries`: each with its forms, definition, origin, status, `notes`, `instances` (the latest reading of each note), `notes_ever` and `instances_ever` (any earlier reading too, each note by the latest reading that saw the entry), `builtin` (the name of the app's built-in type, `thing`, `file`, `folder` or `text`, that the entry's own name meets, else `null`; such an entry is advised to be rejected, and its status is never changed by code), `release` and `merged_into` |
| `inbox_show` | `entry`; optional `examples` (1 to 10) | The entry, its definitions, notes, quotes from the notes and up to three similar registry types; an example has `earlier: true` when the entry has no instance in the latest readings and the example is from an earlier reading of its note (the note may have changed since); then `notes` lists the contents `notes_ever` counts |
| `inbox_accept` | `entry`, `basis`; optional `name`, `key`, `parent`, `definition`, `aliases`, `domain`, `range` | The entry accepted into the open release, and the release's entries |
| `inbox_merge` | `entry`, `into` (a registry key or another entry), `basis`; optional `inverse` | The entry merged |
| `inbox_defer`, `inbox_reject`, `inbox_reopen` | `entry`, `basis` | The entry's new status |
| `registry_show` | none | The registry's types with subtypes, link classes and their domain and range; the keys are the targets of `inbox_merge` |
| `types_preview` | none | What applying the open release would do, with no model call: the release, the fill, the backfill, `spend` (the price of each way in dollars, from this graph's own earlier runs, `null` when there is none to go by; `min_left_usd`, the least that must be left of a Harness cap for one pass to start, `null` on the direct route) and the `digest` |
| `types_apply` | `preview` (the digest), `way` (`no_backfill` or `backfill`), `maxCalls` (with `backfill` only), `basis` | `operationId` of the run it started |
| `graph_run_status` | none | Whether a run is in hand (its job, phase and counts) and the last finished run |

- `basis` is the reason in the agent's words, 1 to 200 characters, and is required on every deciding tool. `by` is not an input: the server records the decision as `owner's agent (MCP: <client>)`, the client's name from `initialize`, with control, invisible format (zero-width, bidirectional) and line-separator characters turned to spaces, whitespace collapsed and the name cut to 60 characters (`unnamed client` when empty). Nothing reaches the registry until `types_apply`.
- `types_apply` starts a run that writes the registry and, with `way: backfill`, re-reads each note that misses the new types, which spends money. The owner's rule is that an agent may apply a release only with the price shown and a question to the person first, and the server enforces it for both ways. It reads a fresh preview (a digest that is not the `preview` argument is refused `preview_stale`; a `maxCalls` below the preview's backfill calls `backfill_over_limit`; nothing to apply `nothing_to_apply`; a run in hand `already_running`), then asks the person by MCP elicitation (one confirm box) with the way, what will be applied, the notes to re-read, the estimated dollars and, on the Harness route, the cap (at most that much for the whole apply, all notes together), with a plain warning from the preview's `spend.min_left_usd` (the least that must be left of the cap for one Harness pass to start): "too small to read any note again" when the cap is below it, "may stop the apply before all N notes are read again" when the estimate is above the cap less it, and none otherwise. It starts only on an explicit accept, after reading the preview once more: a digest or a price that changed while the person decided is refused `preview_stale`. On the Harness route, `way: backfill` with a cap below `spend.min_left_usd` is refused `cap_too_small` before anything is asked (no note could be read); `no_backfill` is not affected. A client that did not declare the elicitation capability (form mode), or whose question fails or is answered with something that is not a confirm, is refused `person_not_asked`; a decline, a cancel or an unticked box is refused `person_declined`. Nothing starts in any of these. The digest guards the content of the apply, not its price. The tool is also marked destructive and open world. The call answers at once; `graph_run_status` shows the run's end.
- A refusal is the tool's failure with `reason` (and `entry`, `field`), the module's reason as it gives it, plus `graph_busy` while a graph run is in hand (deciding waits) or when the one slot of the graph's inbox stays taken for 5 s, `update_in_progress` while an update can still be undone (deciding waits), `already_running`, `cap_too_small`, `person_not_asked`, `person_declined`, and `module_missing`, `graph_data_dir_not_absolute` or `graph_not_set_up` when the module can't be asked, and `graph_failed` or `graph_timeout` when the child can't answer.
- `inbox_add` and the module's `route`, `price_in` and `price_out` are not offered (the server's route is the one the graph run reports, and `auto` when it reports none: the module then takes the route of the store's latest done full run, `direct` when there is none). An entry the graph itself proposed can't be rejected here (`lake_needed`).

## Success, refusals and malformed input

A successful call has `isError: false` and a `structuredContent` object; the text content holds the same result as JSON. `read_file` and `read_note` are the exception: their JSON is in the first text item only (above).

When an operation refuses a change, for an unknown ID, a type that isn't `#thing`, `#text` or under them, an object in the trash, or a number that isn't one, the result has `isError: true` and a text message that names what was wrong. Nothing is committed.

Every tool is strict: an unknown input field, a missing required field or a value outside an enum fails parameter validation, and MCP answers with a JSON-RPC error, code `-32602`. An agent can't send a setting a tool doesn't take and believe it changed something.

## Who made the change

Every event an MCP call commits records the channel `mcp`, the client's name as the client reports it in `initialize` (`clientInfo.name`), and the person it acted for: for now always the owner (see **Owner** in [the model](model.md)).

## Repeating a call

The tool hints say which tools only read, which only add, and which change nothing more when repeated. The read tools, `read_file`, `processing`, `read_note` and `search` among them, change nothing. `answer` changes nothing either, but it is not marked idempotent: each call asks the model again and spends. `add_property`, `rename`, `set_type`, `remove_value`, `set_text`, `trash` and `restore` can be repeated safely: renaming to the current name, or setting the words a text has, commits nothing. `replace_value` isn't marked so: after it, the old relation is in the trash, and a second call is refused. Nor is `add_value`: adding an object, a number or a date the property already has where it stands commits nothing, but a text is new on every call.

`create_object`, `create_type` and `create_property` make a new object each time, and so does `add_value` with a text. So an agent looks before it creates: `list_objects` for a record of the same thing, `list_types` for the type, `get_properties` for the property. Each thing has at most one record ([model.md](model.md), under Object), nothing refuses a second one, and no tool merges two. After an unclear result, read the same way before creating again.

## Current limits

- The server's copy can be a moment behind a browser, so a rule checked over MCP can pass while a browser makes a conflicting change. The merge then applies both (see "What a merge can break" in [events.md](events.md)).
- There are no tools yet to reorder values or properties, to move a type under another type, to add or remove one of several types on an object, or to find objects by words in their names (MAR-99).
- Duplicate names get no warning yet (MAR-115).
- Every look at a version reads its whole original to check it: 0.16 s for 300 MB. The search for a file's events passes over the whole table of events: 0.1 s at 200,000 events.
- The pipeline's notes are outside the Lake: another device sees them only through the server. `search` finds them by words and meaning, but only what the search module has indexed: the answer's `index.complete` says whether it caught up. It finds nothing in the Lake's own texts, names or properties (MAR-99).
- Every page of `read_note` reads the whole note from the pipeline, so a long note costs one read per page; nothing is cached.
- No tool gives the pipeline's change feed (above).

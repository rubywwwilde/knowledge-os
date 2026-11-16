# MCP tools

An agent over MCP reads and changes the same Knowledge Lake as the web app, through the same operations (`packages/lake/src/operations/`): each tool that changes the Lake calls one, and where the web app makes the same change, its screen command calls the same one ([architecture.md](architecture.md)). The tools work on the server's own copy of the Lake, which syncs with the browsers like any device, so an agent's change shows in every browser and a browser's change shows in the agent's next read. The words below are the ones in [the model](model.md).

The endpoint and the Claude Code setup are in [development.md](development.md#connect-claude-code).

When an agent connects, the server sends `instructions` in its `initialize` result: a short overview of how the tools fit together, written in `apps/server/src/Mcp.ts`. Each tool's own rules stay in its description, and the instructions say only what no single description can: where to start, how to find an existing record or property before creating one, and which tools create on every call. The field is optional in MCP, so whether the model sees it is up to the client; Claude Code puts it in the model's context.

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
| `get_object` | `id` | The object, the `properties` its types record with their values, even when empty, and its `extraProperties` |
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
| `read_file` | `id` of a file | The file as JSON, then the bytes of its current version: as text, a picture or an embedded resource (below) |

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
- A file's `file` has its `path` in its folder, or the path it was last seen at when it is `gone`; its `folderId`; its `mediaType`, which the last name in the path gives; and its current `version`: `contentId`, `size` in bytes, and `modifiedAt`, the modification time the version was first seen with, in UTC. `list_objects` with `typeId` `system:file` lists the files. Files are recorded only by the server's folder watch: no tool creates a file or changes its bytes, and `create_object` refuses `system:file`.
- Trashing a property trashes its relation class and its partner with it. The built-in objects, whose IDs start with `system:`, can't be renamed or trashed, and numbers and dates can't be renamed or trashed. Nothing in the trash can be renamed: `restore` it first.

## Reading a file's bytes

`read_file` gives the bytes of a file's current version, so an agent reads the file itself, not only what the Lake has about it. Its result has two content items:

1. The file as JSON in a `text` item: `id`, `name`, `path`, `gone`, `mediaType` and the `version` read. The version's `contentId` names exactly the bytes given, so an agent can write down which bytes it read in one string.
2. The bytes:
   - a text file whose bytes are UTF-8, such as `notes/Дюна.md`, a CSV or a JSON file, as a `text` item. Which files are text comes from the media type their name gives, so a file whose extension Knowledge OS doesn't know, such as `.py` or `.log`, goes as a resource;
   - a PNG, JPEG, GIF or WebP picture of at most 3.75 MB as an `image` item, which a model can look at: its base64 then stays within the 5 MB a model takes for one picture;
   - anything else, such as a PDF, a DOCX, an MP4, a larger picture, or a text file whose bytes aren't UTF-8, as a `resource` item with the URI `knowledge-os://content/<contentId>`, the `mimeType` and the bytes as base64 in `blob`. Claude Code saves such bytes to a file with the matching extension and tells the model its path; the model can then open that file with its own tools, such as Claude Code's `Read` for a PDF. Whether an agent makes sense of a DOCX or a video is up to its own tools. Another client may put the base64 in the model's context instead, where a PDF or a video is of little use: Codex does.

Unlike the other tools, `read_file` has no `structuredContent`: when a result has it, Claude Code gives the model only that and drops the text items, so a text file's words would never reach the model.

A file that is gone from its folder reads too: its bytes stay in the blob store. `read_file` refuses an object that isn't a file, a file over 10 MB, that is 10,000,000 bytes (the owner downloads it from the file's page), and a file whose bytes the server doesn't have. At that size the answer, with the bytes as base64, stays under 16 MiB, which is what Claude Code is said to read of one answer. The server reads at most two files from the blob store at once, since each read takes the whole file into memory. `read_file` reads only, and nothing the file brings is run.

`read_file` isn't in the toolkit with the other tools (`apps/server/src/ReadFile.ts`): a toolkit tool answers with JSON only, so this one is registered on the MCP server directly, with the same strict input and hints.

## Success, refusals and malformed input

A successful call has `isError: false` and a `structuredContent` object; the text content holds the same result as JSON. `read_file` is the exception: its JSON is in its first text item only (above).

When an operation refuses a change, for an unknown ID, a type that isn't `#thing`, `#text` or under them, an object in the trash, or a number that isn't one, the result has `isError: true` and a text message that names what was wrong. Nothing is committed.

Every tool is strict: an unknown input field, a missing required field or a value outside an enum fails parameter validation, and MCP answers with a JSON-RPC error, code `-32602`. An agent can't send a setting a tool doesn't take and believe it changed something.

## Who made the change

Every event an MCP call commits records the channel `mcp`, the client's name as the client reports it in `initialize` (`clientInfo.name`), and the person it acted for: for now always the owner (see **Owner** in [the model](model.md)).

## Repeating a call

The tool hints say which tools only read, which only add, and which change nothing more when repeated. The read tools, `read_file` among them, change nothing. `add_property`, `rename`, `set_type`, `remove_value`, `set_text`, `trash` and `restore` can be repeated safely: renaming to the current name, or setting the words a text has, commits nothing. `replace_value` isn't marked so: after it, the old relation is in the trash, and a second call is refused. Nor is `add_value`: adding an object, a number or a date the property already has where it stands commits nothing, but a text is new on every call.

`create_object`, `create_type` and `create_property` make a new object each time, and so does `add_value` with a text. So an agent looks before it creates: `list_objects` for a record of the same thing, `list_types` for the type, `get_properties` for the property. Each thing has at most one record ([model.md](model.md), under Object), nothing refuses a second one, and no tool merges two. After an unclear result, read the same way before creating again.

## Current limits

- The server's copy can be a moment behind a browser, so a rule checked over MCP can pass while a browser makes a conflicting change. The merge then applies both (see "What a merge can break" in [events.md](events.md)).
- There are no tools yet to reorder values or properties, to move a type under another type, to add or remove one of several types on an object, or to find objects by words in their names (MAR-99).
- Duplicate names get no warning yet (MAR-115).
- `read_file` reads only a file's current version. An earlier version's bytes are in the blob store, but no tool lists a file's versions or reads one of them yet (MAR-164 shows them on the file's page).

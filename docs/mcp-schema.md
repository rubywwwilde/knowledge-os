# Schema operations over MCP

The web app and MCP call the same Knowledge Lake operations. MCP is another way to edit the same data, not a separate schema or an import path.

The endpoint and Claude Code connection instructions are in [development.md](development.md#connect-claude-code). This document describes the schema operations. Individual objects and property values are not currently supported.

## A concrete example

To give books a reading status, an agent makes separate calls:

1. Call `get_schema` to find the IDs of `#resources` and `#books`.
2. Call `create_property` with `{"name":"Reading status","valueKind":"select","cardinality":"one"}`.
3. Keep the returned `property.id`. Call `add_option` once for each label, passing that property ID and the option name.
4. Call `attach_property` with the books type ID and the property ID.
5. Call `get_schema` again to inspect the result.

The status property is global. Attaching it to books does not create another copy of it. Renaming it changes the label wherever that same property is used. A second property with the same name is still a different property, with its own ID, options and attachments.

Agents must not write `"Reading status"` where a property ID is expected. Names can repeat, while IDs identify exactly one item. Unknown IDs fail and the error lists existing items with their IDs.

## Tool inputs and results

All IDs below are the full IDs returned by the server. An optional field may be omitted; an explicit `null` clears a nullable setting.

| Tool | Input | Successful result |
|---|---|---|
| `get_schema` | `{}` | Types, properties, options, direct attachments, effective fields and duplicate-name warnings |
| `create_type` | `name`, optional `parentId` | The type with its permanent ID and parent ID |
| `rename_type` | `id`, `name` | The type with the same ID and parent ID |
| `create_property` | `name`, `valueKind`, `cardinality`, optional `targetTypeId` | `property` and `warnings` |
| `rename_property` | `id`, `name` | `property` and `warnings` |
| `set_property_cardinality` | `id`, `cardinality` | `property` and `warnings` |
| `set_reference_target_type` | `id`, `targetTypeId`, which may be `null` | `property` and `warnings` |
| `add_option` | `propertyId`, `name` | The option with its permanent ID, property ID and creation-order position |
| `rename_option` | `id`, `name` | The option with the same ID, property ID and position |
| `attach_property` | `typeId`, `propertyId` | `changed`, `direct`, and all effective attachment `sources`, plus both input IDs |
| `detach_property` | `typeId`, `propertyId` | The same result shape as attach |
| `reorder_type_properties` | `typeId`, `propertyIds` in the desired order | `typeId`, the ordered `propertyIds`, and `changed` |

`valueKind` is `text`, `number`, `date`, `select` or `reference`. It cannot change after creation. `cardinality` is `one` or `many`. Only reference properties may have a non-null target type. Options belong only to select properties. Option names must be unique within their property, ignoring Unicode case.

`propertyIds` in a reorder must contain every directly attached property ID exactly once. Reorder cannot add, remove or attach properties. To reorder inherited fields, edit their source type.

## Success, warnings and errors

A successful MCP call has `isError: false` and a machine-readable `structuredContent` object. The text content describes the same result.

A duplicate property name is a successful write, not an error. Its result includes a warning with:

- `code: "DuplicatePropertyName"`;
- the affected `propertyId`;
- `duplicates`, the IDs of the other matching properties;
- a message explaining that distinct names are recommended, not required.

No warning merges properties, changes their IDs, or selects one of them on the agent's behalf. `get_schema` includes current warnings so an agent can notice that another client has renamed a property. Warnings are derived from the current schema rather than stored as flags.

The duplicate comparison ignores Unicode case after trimming, so `Status` and `status` match, as do `Straße` and `STRASSE`. This comparison is about spelling, not font-dependent visual resemblance between different letters. Similar-looking letters from different alphabets get no warning (see **Name** in [the model](model.md)). The comparison does not identify properties; IDs do.

An operation refusal, such as an unknown ID, a taken option name, an option on a date property or an invalid reorder, returns a tool result with `isError: true` and an explanatory text message. It does not return a successful `structuredContent` object and changes no data.

Malformed arguments, including unknown fields, invalid enum values and missing required fields, fail parameter validation. MCP reports these as a JSON-RPC invalid-parameters error, code `-32602`, rather than a successful tool result. HTTP rejects the same malformed write payloads with status 400. This prevents an agent from sending an immutable setting to a rename tool and mistakenly thinking it changed.

Tool annotations say whether an operation reads, adds, or changes data and whether repeating it is idempotent. Those hints help clients choose tools; the schemas and Lake operations enforce the rules.

## Attachments, inheritance and unchanged requests

Direct attachments record what was explicitly attached to each type. Effective fields are the fields the type has after inheritance. `get_schema` exposes both.

If *Published* is attached to resources and books, books has one effective field for that property ID, with both source type IDs. Detaching it from books returns `direct: false` but still lists resources as a source. The field therefore remains inherited.

Repeating the same direct attach, detaching an absent direct attachment, renaming to the current exact name, or setting the current order or setting changes nothing. It writes no change-log row. A new direct attachment is a change even if the field was already inherited.

Every actual write appends exactly one change-log row in the same SQLite transaction. The row records the MCP channel and the client's reported name. HTTP writes use the `ui` channel. A failed transaction cannot leave a schema change without its log row.

Do not blindly retry creation after an uncertain network result. Property names are not unique, so retrying `create_property` can create a second property. Read the schema and inspect the result before deciding whether another creation is intended. Setters and direct attachment operations can be repeated without duplicating their changes.

## Current limits

These tools define properties, options and type attachments. They do not create individual objects, set property values or return MCP object reads.

Both cardinality directions and reference-target changes are currently allowed because no property values are stored. The schema-change and value-preservation rules are in [the model](model.md).

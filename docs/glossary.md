# Glossary

> **The data model is changing (MAR-117).** This glossary describes the app as it runs today. New work follows [model.md](model.md) and [events.md](events.md), which replace these entries: Type, Subtype, Property, Value kind, Cardinality, Option, Target type, Object, Individual object, Extra property, Body, Schema change, Trash and Change log. Where they disagree with this glossary, they win for new work. The entries here get rewritten when the app moves to the new model.

This document answers one question: what does each word of Knowledge OS mean, and what behaviour does it commit the system to? It exists so that everyone who works on Knowledge OS, people and AI agents alike, uses every word for the same thing and builds the same behaviour from it, even when this document is all the context they have. Issues and code use the terms as they are defined here. If an issue or the code disagrees with this document, one of them is wrong.

What the product is for and how it is used is in [concept-of-use.md](concept-of-use.md). What to build, and by when, is in Linear issues and milestones. A sentence here that answers one of those questions is in the wrong place: nobody updates it here when the plan moves, so it goes stale.

An entry starts with one sentence you could put in place of the term: "An X is a Y that Z", the broader kind first, then what sets X apart from its neighbours. One name per thing, one meaning per name; a word with two meanings gets two entries, or the entry names both. For things with an identity, the entry says when two of them are the same thing. An example or a "Not to be confused with" line appears only where it settles a real confusion. Entries keep the words the product is already talked about in, rather than inventing new ones.

After the definition come the term's rules. A rule is present-tense behaviour: what the system does, refuses or returns, stated so that a test could be written from it. It says what happens when an operation is refused, and where the web app and MCP differ. The reason is added when it isn't obvious. A definition is a tool, not the whole meaning: where a meaning or a behaviour isn't settled, the entry marks it as an open question instead of guessing. A rule marked *for now* is a current product decision that can be loosened later, not a technical limit. A rule without that mark is meant to hold.

## The app

**Knowledge Lake.** The Knowledge Lake is the store of all objects: individual objects, and the types, properties and options of the schema. The section of the app where you browse and search it has the same name. *Not to be confused with:* Quarries, which bring material in but store no objects.

**Space.** A space is a part of the Knowledge Lake with its own objects and, optionally, its own schema. *For now*, there are no spaces: the whole Lake has one schema.

**Quarry.** A quarry is an intake line that connects deposits through connectors, processes what arrives, and submits new objects to the Knowledge Lake or updates existing ones. **Quarries** is the section of the app where quarries are set up.

- A quarry changes the Lake only through the same operations the web app and MCP use.

**Deposit.** A deposit is an external system, reachable over the internet, that a quarry draws material from.

**Connector.** A connector is the link between a deposit and a quarry, for example a Telegram bot. *Open question:* where a deposit ends and a connector begins.

**Operation.** An operation is one action on the Knowledge Lake, such as creating a type, setting a value or searching. The web app, MCP and quarries all call the same operations, so a change has the same effect on the Lake whichever of them makes it. How they offer the operations can differ: the web app can create an option while you fill in a value, while over MCP each operation is a separate call (see Inline creation).

**MCP.** MCP (Model Context Protocol) is the protocol AI agents use to call Knowledge OS operations. Every operation is available over MCP.

**Sidebar.** The sidebar is the app's navigation panel. A section switcher under the workspace name, at the top of the sidebar, moves between the Knowledge Lake and Quarries sections and names the current one. Under it, the Knowledge Lake section lists the Library, then the type tree (`#resources` › `#books`, …).

- Clicking a type lists its objects, including objects of its subtypes.

**Library.** The Library is the page of the Knowledge Lake section where the schema is kept, with a Types tab and a Properties tab.

- The Types tab lists every type in tree order, each followed by its subtypes, with its parent. Types are created there, and renamed by inline editing.
- A type's name cell is never a link. Clicking anywhere in it edits the name; a round arrow at its right edge opens the type's page.
- An arrow before a type's tile expands and collapses it. Collapsing a type hides everything under it; whatever was typed there is still there when it is expanded again. The arrow tells screen readers whether the type is expanded. A type without subtypes shows its arrow only on hover or keyboard focus, unless it is expanded.
- An expanded type ends with "+ New subtype", and the table ends with "+ New type". Each adds an unsaved row with the cursor in its name, just above itself. Naming the row creates the type, under that type or at the top level. Escape, or leaving the row empty, removes the row and creates nothing.
- A type starts expanded when it has subtypes and collapsed when it has none. Once a type is expanded or collapsed, it stays that way in this browser, after a reload and whether or not it gains subtypes.
- IDs are not shown.
- Each tab has its own address: `/library/types` and `/library/properties`. `/library` and `/schema` open the Types tab.

**Inline editing.** Inline editing is the web app's one way to change a value: the value is edited where it is shown, by clicking it, with no Rename button, edit mode or dialog. Every editable value in the web app works this way and follows the same rules. *For now*, it covers a type's name, in the Library and as the title of the type's page.

- Enter or leaving the field saves. Nothing is saved while you type, because every save writes a change-log row and a half-typed name can be another item's name.
- Escape puts the saved value back.
- Saving the value the field already had changes nothing.
- A refused value stays in the field, marked in red with the server's message, until it is fixed or Escape puts the saved value back.
- *For now*, a new item starts as an unsaved row and is created once it has a name, so a press that is never named creates nothing.
- Navigation lists, such as the sidebar and the type chips, are links: clicking them opens the item.

## Schema

**Schema.** The schema is the set of types, properties and options that gives individual objects their structure.

**ID.** An ID is the permanent identifier the server gives every object when it creates it. The app treats two things as the same thing exactly when they have the same ID. An ID is a sign given to a thing, not what makes it that thing: two types with different IDs stay separate in the app even while they have the same elements.

- IDs are UUIDv7.
- Order never comes from IDs: UUIDv7 values aren't strictly ordered within one millisecond. The order of changes comes from the change log.

**Name.** A name is the editable label of an object. It never identifies the thing; the ID does, so a rename changes nothing that refers to the thing.

- Surrounding whitespace is dropped, and an empty name is refused.
- Names of individual objects are never unique.
- *For now*, the names of types and options are unique, ignoring case in every script: `Books` and `books` collide, so do `Книги` and `книги`, `ΟΣ` and `οσ`, `Straße` and `STRASSE`. This holds for type names across the schema, and for option names within one property. Items in the trash count, so a restore never collides. A create or rename that would collide is refused, and the refusal names the item that has the name.
- Property names may repeat. Distinct, descriptive names such as *Reading status* are recommended, not required.
- A rename to the name the thing already has changes nothing and writes no change-log row. A rename that changes only the case is a change.
- MCP write tools take IDs, not names, so repeated names do not make an ID-addressed write ambiguous. Reads and name-based discovery must still distinguish same-named items.

**Type.** A type is an object that is a class of individual objects, shown as a tag such as `#books`. The book *Dune* is an element of `books`. A type has a name, an optional parent and the properties attached to it, and it is an element of the class of all types. *Not to be confused with:* a value kind, which is what a property holds.

- A property is present on a type when it is attached to that type or to one of its ancestors. Presence says only that the field shows on the type's elements, even while empty. It sets no value, no default and no requirement.

- A type's parent is set when the type is created and never changes.
- A type's name doesn't start with `#`, which belongs to the tag: the type shown as `#books` is named `books`. A name that starts with `#` is refused.
- *For now*, a type's name has at most 100 characters.

**Subtype.** A subtype is a type that has a parent type and is a subclass of it. *Example:* `#books` is a subtype of `#resources`.

- Every element of a subtype is also an element of the parent: browsing the parent lists it, and it fits a reference property whose target type is the parent.
- Every property present on the parent is present on the subtype, and a subtype can't remove or override it. This is a product rule; it doesn't follow from the subtype being a subclass.

**Property.** A property is a named field that is defined once in the schema and can be present on any number of types. It has a value kind and a cardinality.

- Attaching a property to a type states that the property is present there, and detaching removes that statement. A direct attachment on a type whose ancestor already has the property attached restates what is already in force.
- Properties are global, not owned by a type. Two properties with different IDs remain different properties even when their names match.
- A repeated property name gets a dim, non-blocking warning. Creating, renaming or attaching a property is not refused because another property has the same name. This also holds when two same-named properties appear on one type, whether inherited or directly attached.
- The warning appears next to the property in the Library and on property pages, while creating or renaming, and in MCP create or rename results.
- The duplicate-name warning compares trimmed names ignoring Unicode case, using the same comparison as type and option names. Similar-looking letters from different alphabets, such as Latin `C` and Cyrillic `С`, are different letters and get no warning.
- Direct attachments of the same property to a type and its ancestors or descendants are independent. Attaching it at one type never removes another type's attachment. The effective field appears once per property ID, with every attachment source shown. Different property IDs remain separate fields even when their names match.
- The Library and MCP distinguish direct attachments from effective fields, including a local attachment that is also inherited, so redundant attachments can be found and removed.
- Attaching the same property to the same type again changes nothing. Detaching removes only that type's direct attachment; if a parent still supplies the property, the field stays and the result explains its source. A subtype cannot suppress an inherited property.
- Detaching never erases values. Values not supplied by the individual object's type remain visible as extra properties. Detaching an absent direct attachment changes nothing. Unchanged requests write no change-log row.
- New direct attachments go at the end of the type's order. That order is stored explicitly and survives renames and restarts. The owner can reorder direct attachments, with keyboard-accessible controls in the web app and an equivalent MCP operation.
- Effective fields are ordered by walking from the top-level ancestor to the type, in each type's direct order, keeping the first occurrence of each property ID. Inherited fields come before own fields. A field supplied by an ancestor is positioned there, even when it is also attached locally; the editor explains this.
- A reorder supplies every directly attached property ID exactly once. Omissions, additions and duplicates are refused without changing anything. An unchanged order writes no log row; a changed order writes one row for the whole operation. Detaching and reattaching appends the new attachment; restoring its old position uses reorder.

**Value kind.** A value kind is the kind of value a property holds: `text`, `number`, `date`, `select` or `reference`.

- A property's value kind is set when the property is created and never changes.

| Value kind | A value is |
|---|---|
| `text` | One line of plain text, no Markdown. Longer text belongs in the body. |
| `number` | A decimal number, stored exactly (0.1 stays 0.1). |
| `date` | A calendar day, `YYYY-MM-DD`, with no time. |
| `select` | An option of the property. |
| `reference` | Another object. |

To choose between `select` and `reference`, ask: would you ever open this value as a page? If yes, it's a `reference` (genres, authors). If not, it's a `select` (a status such as *To read*).

**Cardinality.** Cardinality is the setting on a property that says whether it holds one value or many. Every property has it, whatever its value kind.

**Option.** An option is one of the labels a `select` property offers as its values. *Example:* *Reading* on *Status*. *Not to be confused with:* a referenced individual object, which has its own page.

- An option belongs to exactly one property.
- Options keep their creation order.

**Target type.** A target type is an optional setting on a `reference` property that limits its values to elements of that type or its subtypes.

- Without a target type, a value can be any object: an individual object, a type, a property or an option.

## Objects

**Object.** An object is a thing in the Knowledge Lake that has an ID and a name: an individual object such as the book *Dune*, a type such as `books`, a property such as *Reading status*, or an option such as *Reading*. It stays the same object when it is renamed or edited, because its ID doesn't change.

- Types, properties and options are classes. A type is the class of its elements. A `text`, `number`, `date` or `reference` property is a class of tuples: one value, such as ⟨*Dune*, *Frank Herbert*⟩ on *Author*, is one tuple. A `select` property is the class of its options, and an option is a class: *Reading* is the class of things being read.
- *For now*, properties and options have only an ID, a name and their settings, with no property values or body of their own.

**Individual object.** An individual object is an object that is not a type, property or option. It has exactly one type, property values and a Markdown body. *Example:* the book *Dune*.

- *For now*, an individual object has exactly one type, set at creation and never changed. Several types per individual object stay forbidden until users ask for them. To turn a book into an article, create a new article.
- *For now*, an individual object keeps only the current value of each property. Earlier values are in the change log, which records when the app changed a value, not when the value was true.

**Extra property.** An extra property is a property that an individual object has a value for although its type doesn't have it. Any property in the schema can be used this way.

**Body.** The body is the Markdown text of an individual object.

- It is rendered with raw HTML turned off and unsafe link schemes such as `javascript:` blocked.
- A link to `/objects/<id>` opens that object.

**Inline creation.** Inline creation is creating an option, a property or a referenced object while filling in a value.

- In the web app, typing a new option, a new property, or a new name in a reference field creates it on the spot. A new referenced object gets the property's target type; without a target type, the app asks for one.
- Over MCP, there is no inline creation: the option, property or object must already exist, otherwise the call fails and the error lists what exists. Agents create these with separate tools, and each creation is logged. This way an agent's typo can't quietly grow the schema.

## Changes

**Schema change.** A schema change is creating, renaming, changing or deleting a type, property or option.

- *For now*, a schema change that would make stored values invalid is refused, and the error names the objects in the way.
- Renaming a type, property or option never makes stored values invalid, so the rule above never refuses it. A rename is refused only by the naming rules under Name and, for a type, under Type: for example a blank name, or a duplicate type name or option name within one property. A repeated property name produces a warning, not a refusal.
- Cardinality can go from one to many. Going from many to one is refused while any object has more than one value.
- A reference property's target type can change only if every current value fits the new target.
- Deleting a type that has elements or subtypes, a type that is a reference property's target, a property that has values, or an option in use is refused.

**Trash.** The trash is where deleted objects go. Anything in it can be restored.

- Items in the trash still count as in use. For example, a type whose elements are all in the trash can't be deleted.
- Deleting an object that others reference is allowed. The references stay, reads mark them as in the trash, and restoring the object clears the mark.
- Trashing a type or property keeps its attachments, and restoring brings them back.
- Restoring an option whose property is in the trash is refused; restore the property first.
- *For now*, nothing is deleted permanently.

**Change log.** The change log is the append-only record of every operation that changes data. *Not to be confused with:* event sourcing. The tables are the source of truth, and the log records what happened to them.

- Every operation that changes data writes one row in the same SQLite transaction as the change. Reads and searches write nothing.
- A row holds: a sequence number, which is the order of changes; the operation and its input; the before and after values; the IDs of the affected objects and schema items; the channel; the MCP client's name, as the client reports it; the time.

**Channel.** A channel is the route an operation came through: `ui`, the HTTP API that the web app calls, or `mcp`. Another program on this machine that calls the HTTP API is logged as `ui` too.

## Search

**Search index.** The search index is the copy of the searchable text that Qdrant holds and that is derived from SQLite.

- A sync reads the change log and re-indexes each affected object from its current state in SQLite. An object in the trash has nothing in the index.
- If Qdrant is down, writes still succeed in SQLite, and the index catches up once Qdrant is back.
- The index can be rebuilt from SQLite at any time.

**Keyword search.** Keyword search is search that matches words and their forms, ranked by BM25 (a score of how often and how distinctively a word occurs), with Russian and English stemming, so "книги" finds "книга". *Not to be confused with:* semantic search.

- It searches names, bodies, and `text` and `select` values.

**Semantic search.** Semantic search is search by meaning, using a local embedding model, so a note can be found by an idea it expresses in other words.

**Chunk.** A chunk is a piece of a body that the search index stores and matches separately.

- A body is split at headings, then at paragraphs. Small pieces are merged, and a piece over the upper bound on size is split at sentence boundaries.

**Snippet.** A snippet is the short piece of matching text shown under a search result, so you can see why it came up.

**Picker.** The picker is the field for choosing an object as a reference value.

- It matches the beginnings of words in object names.

## Reading over MCP

**Object read.** An object read is the Markdown document an agent gets back when it reads one individual object over MCP.

- Every property line includes the property's name and ID, even when no names repeat: it starts with the name as a Markdown link to `/objects/<property-id>`, followed by `::` and the value. Properties are objects, so they are linked the same way as reference values.
- *Open question:* how a name is encoded in the link text so that any name, including one with `[`, `]`, `\` or `*`, reads back exactly. No additional property-name restrictions are settled.

The example below illustrates the heading, property lines, values and body.

```markdown
# [Dune](/objects/0199e3a2-7c4b-7f3e-9a1d-2b5c8e4f6a10) #books

[Published](/objects/0199e3a2-…):: 1965-08-01
[Status](/objects/0199e3a2-…):: Reading
[Genres](/objects/0199e3a2-…)::
  - [Science fiction](/objects/0199e3a2-…)
  - [Classic](/objects/0199e3a2-…) (in trash)

The body, in Markdown…
```

- The heading holds the name, linked to the object's URL, and the type as a tag. Every `::` line is a property, whatever the property is called.
- Properties come in this order: inherited, then the type's own, then extra properties.
- Every property of the type and its parents gets a line, even when empty. Extra properties appear only when they have a value.
- References are Markdown links to `/objects/<id>`. Several values go in a nested list.

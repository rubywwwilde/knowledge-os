# Model

This document answers one question: what does each word of Knowledge OS mean, and what behaviour does it commit the system to? It exists so that everyone who works on Knowledge OS, people and AI agents alike, uses every word for the same thing and builds the same behaviour from it, even when this document is all the context they have. Issues and code use the terms as they are defined here. If an issue or the code disagrees with this document, one of them is wrong.

What the product is for and how it is used is in [concept-of-use.md](concept-of-use.md). How changes are recorded, as events, is in [events.md](events.md). What kind of thing each term is in the foundational ontology Knowledge OS builds on, BORO and the systems approach, is in [ontology.md](ontology.md). What to build, and by when, is in Linear issues and milestones. A sentence here that answers one of those questions is in the wrong place: nobody updates it here when the plan moves, so it goes stale.

An entry starts with one sentence you could put in place of the term: "An X is a Y that Z", the broader kind first, then what sets X apart from its neighbours. One name per thing, one meaning per name; a word with two meanings gets two entries, or the entry names both. For things with an identity, the entry says when two of them are the same thing. An example or a "Not to be confused with" line appears only where it settles a real confusion. Entries keep the words the product is already talked about in, rather than inventing new ones.

After the definition come the term's rules. A rule is present-tense behaviour: what the system does, refuses or returns, stated so that a test could be written from it. It says what happens when an operation is refused, and where the web app and MCP differ. The reason is added when it isn't obvious. A definition is a tool, not the whole meaning: where a meaning or a behaviour isn't settled, the entry marks it as an open question instead of guessing. A rule marked *for now* is a current product decision that can be loosened later, not a technical limit. A rule without that mark is meant to hold.

## The app

**Knowledge Lake.** The Knowledge Lake is the store of all objects: records of individual things such as books and people, and the types, relation classes, properties, relations and values that describe them. The books and people themselves are in the world, not in the Lake. The section of the app where you browse and search it has the same name. *Not to be confused with:* Quarries, which bring material in but store no objects.

**Space.** A space is a part of the Knowledge Lake with its own objects and, optionally, its own schema. Spaces nest, and a resource that is brought in gets a space of its own inside the space it was brought into (see [ontology.md](ontology.md), "Spaces"). *For now*, there are no spaces: the whole Lake has one schema.

**Workspace.** A workspace is one Knowledge Lake, with every object and the schema, and its settings, the same on the server and on every device that syncs it. The sidebar shows its name. *Not to be confused with:* a space, which is a part of the Knowledge Lake.

- *For now*, a workspace isn't shared: it has exactly one owner, and nobody else has access.
- One server holds several workspaces, for example one for each project. Each has its own Knowledge Lake, folders, files, notes, search, graph, models file and spending, and nothing of one is visible from another, in the web app, over HTTP or over MCP. An agent addresses one workspace.
- The default workspace is the one an install had before workspaces: it keeps the addresses without a prefix (`/`, `/mcp`) and the name Knowledge OS. Another workspace lives at `/w/<id>/` ([architecture.md](architecture.md), "Workspaces").

**Owner.** The owner is the person a workspace belongs to, who administers it.

- *For now*, every operation, from the web app or over MCP, acts on the owner's behalf: the server answers only requests from the owner's machine, and from the owner's other devices through the one address the owner names for them.

**Quarry.** A quarry is an intake line that connects deposits through connectors, processes what arrives, and submits new objects to the Knowledge Lake or updates existing ones. **Quarries** is the section of the app where quarries are set up.

- A quarry changes the Lake only through the same operations the web app and MCP use.

**Deposit.** A deposit is an external system, reachable over the internet, that a quarry draws material from.

**Connector.** A connector is the link between a deposit and a quarry, for example a Telegram bot. *Open question:* where a deposit ends and a connector begins.

**Operation.** An operation is one action on the Knowledge Lake, such as creating a type, adding a value or searching. The web app, MCP and quarries all call the same operations, so a change has the same effect on the Lake whichever of them makes it. How they offer the operations can differ: the web app can create an object while you fill in a value, while over MCP each operation is a separate call (see Inline creation).

**MCP.** MCP (Model Context Protocol) is the protocol AI agents use to call Knowledge OS operations. Every operation is available over MCP.

**Sidebar.** The sidebar is the app's navigation panel. A section switcher under the workspace name, at the top of the sidebar, moves between the Knowledge Lake and Quarries sections and names the current one. Under it, the Knowledge Lake section lists the Library, then the type tree (`#resources` › `#books`, …).

- Clicking a type lists its elements, including the elements of its subtypes.
- A type's page has two tabs, each with its own address: Objects, `/types/<id>`, lists the type's elements, including those of its subtypes; Settings, `/types/<id>/settings`, sets the properties the type gives its elements. *For now* a type's page takes the whole width of the window, so a table of many columns, such as `#file`'s, fits; every other page keeps a narrower column.
- The Settings tab lists, under "Properties", each type of the type's line from its top-level type down to itself, joined by a line in the family's colour. Each type has a card, tinted in its family's colour, with the properties that type records and "+ Add property". A card edits its own type: adding a property to `#resources`' card on `#books`' page adds it to `#resources`, and so to every type under it. Each property shows the type its values have: its expected type, such as `#people`, or `#date`, `#number`, or `#thing` for any object. Clicking a property's name renames it; clicking its type opens the type list (Expected type) in its place.
- A type's tile is a `#` in its family's colour. An object's tile is the same square in its type's family colour with a page in place of the `#`, so it shows which family it belongs to but can't be taken for a type. An object of `#thing` has a neutral tile.
- The Objects tab is a table. Its columns are the name, then the properties the type gives its elements, in the order Settings lists them. A property only some elements have is not a column, and the type is not a column, since a type is not a property. A property's cell adds and removes values as the object's page does. `#file`'s table has more columns after the name (see File).

**Tables.** Every table in the web app has the same controls, as in Notion's tables (MAR-122):

- A column's header opens a menu: sort ascending, sort descending, remove the sort, hide. One column sorts at a time, and empty values go last either way. In the Types table, sorting by name sorts each type's subtypes among themselves, so the tree holds.
- A column's right edge is dragged to resize it, or focused and moved with the arrow keys. Double-clicking it puts the width back.
- A menu at the right end of the header lists every column, on every table, to hide and show them. The first column names the row and can't be hidden; the menu lists it, always checked.
- *For now*, none of this is remembered: a reload puts the sort, the widths and the hidden columns back.

**Library.** The Library is the page of the Knowledge Lake section where the schema is kept, with a Types tab and a Properties tab.

- The Types tab lists every type in tree order, each followed by its subtypes, with its direct supertype. Types are created there, and renamed by inline editing.
- A type's name cell is never a link. Clicking anywhere in it edits the name; its tile opens the type's page (see Inline editing).
- An arrow before a type's tile expands and collapses it. Collapsing a type hides everything under it; whatever was typed there is still there when it is expanded again. The arrow tells screen readers whether the type is expanded. A type without subtypes shows its arrow only on hover or keyboard focus, unless it is expanded.
- An expanded type ends with "+ New subtype", and the table ends with "+ New type". Each adds an unsaved row with the cursor in its name, just above itself. Naming the row creates the type, under that type or at the top level. Escape, or leaving the row empty, removes the row and creates nothing.
- A type starts expanded when it has subtypes and collapsed when it has none. Once a type is expanded or collapsed, it stays that way in this browser, after a reload and whether or not it gains subtypes.
- IDs are not shown.
- Each tab has its own address: `/library/types` and `/library/properties`. `/library` and `/schema` open the Types tab.

**Inline editing.** Inline editing is the web app's one way to change a name or a value: you change it where it is shown, by clicking it, with no Rename button, edit mode or dialog. Every editable name and value in the web app works this way and follows the same rules. It covers the name of a type or an individual object, as its page's title, in its name cell in the Library's Types table or a type's Objects table, and as a value; a property's name on an object's page and on a type's Settings card; and a property's values. Renaming a property renames it on every object that shows it.

- Enter or leaving the field saves. Nothing is saved while you type, because every save commits an event and a half-typed name can be another item's name.
- Escape puts the saved value back.
- Saving the value the field already had changes nothing.
- A refused value stays in the field, marked in red with the refusal's message, until it is fixed or Escape puts the saved value back.
- *For now*, a new item starts as an unsaved row and is created once it has a name, so a press that is never named creates nothing.
- Navigation lists, such as the sidebar and the type chips, are links: clicking them opens the item.
- An object shown by its name, as a page's title, in a table's name cell or as a value of a property, is that object. Clicking the name renames the object everywhere, as its page's title does. Clicking its tile opens its page. Under the pointer or keyboard focus the tile keeps its shape and family colour and shows an open arrow in place of its mark; screen readers hear it as "Open" and the name. On touch, tapping the tile opens the page.
- The rule covers a name that stands for its object. A type shown as a tag to choose from, as an object's type on its page and a property's type on a Settings card, opens the type list, and a column's header opens its menu.
- A name that can't be renamed is plain text: clicking it does nothing, so the app never offers an edit only to refuse it. This holds for the system objects, such as `#thing`, and for objects in the trash. An object in the trash also has a plain tile, because its page isn't shown.
- A number or a date shown as a value is edited in place as well, as text, but the edit replaces the value on this object: the number or date you type takes the old one's place in the order, and the old one's relation goes to the trash. The number itself never changes. Numbers and dates are shared objects whose ID comes from their value, such as `number:412`, so renaming one would change every object that has it.
- Under the pointer or keyboard focus, a value shows × over its right end, which removes the value as under Relation: its relation goes to the trash, never the object. Without a pointer that hovers, × shows inside every value. To put another object in a value's place, remove it and add the other.
- A property's values stand one per line, each as wide as the values' column. A long name is cut with an ellipsis and scrolls inside its field while you edit it. A table row is as tall as its property with the most values.
- Every value's line ends in a `+` that adds a value right after it; Alt-click, or Alt+Enter on it, adds right before it. While Alt is held, the `+` shows an add-above arrow instead. The `+` has its own slot at the right end of the line, so it covers nothing and takes no height. It shows on the line under the pointer or with focus, and the last line's also on the row under the pointer or with focus. Without a pointer that hovers, only the last line has a `+`, always shown. A property with no values shows "Empty" instead, and clicking it adds the first value; in a type's table, "Empty" shows only on the row under the pointer or with focus, and always without a pointer that hovers.
- Adding opens the picker as a line of its own where the value will go. After you pick a value, an empty picker opens on the line under it, for the next one. Enter with nothing typed, Escape, or leaving the picker stops adding; after Escape, focus is on the `+` of the value added last.
- Every name and value is a control with three looks: nothing at rest, raised under the pointer or keyboard focus, and the darker track while you type. A name cell's name is heavier than a value's, so the row's object stands out.

## Objects

**Object.** An object is anything the Knowledge Lake keeps: a record of a book or a person, a type, a relation class, a property, a relation, a number, a date or a text. Two objects are the same object exactly when they have the same ID, so an object stays the same object when it is renamed or edited.

- Each thing in the world has at most one record in the Lake. The app can't check this and refuses nothing: names may repeat (see Name), and a record with the same name may stand for another thing. So whoever creates a record, a person, an agent or a quarry, looks for a record of the same thing first.
- Two records stand for two things until it turns out they stand for one; then they are merged into one. *For now* there is no merge operation, so two records of one thing stay two. This merge is not the merge of two devices' offline changes in [events.md](events.md). *Open question:* how a merge works: which ID remains, and how the other ID still finds the record.

- Every object has one or more types, kept in order. These are its direct types: through the supertypes of `#books`, *Dune* is also an element of `#resources`, `#thing` and `#object`. An object always keeps at least one type.
- *For now*, the web app shows an object's types but doesn't offer adding a second one. Changing the type on an object's page replaces it. Reordering an object's types isn't offered yet.
- The type says what sort of thing an object is. There is no separate kind: an object is a type, a relation class, a property, a relation, a text, a number or a date because one of its types is `#type`, `#relation-class`, `#property`, a relation class, `#text`, `#number` or `#date`. An object has at most one of these types.
- Any object can be moved to the trash and restored, except the system objects, numbers and dates.
- Relations are left out of lists of objects by default.

**Individual object.** An individual object is an element of `#thing`: an object that is not a type, relation class, property, relation, number or date. *Example:* the book *Dune*. A document, such as a text, is an individual object too.

- An individual object has properties with values. Only a document has a body (see Body).
- Only individual objects gain or lose types. A text keeps `#text` and its format whatever happens to its other types (see Text).
- An individual object's current values are in the tables. Earlier values are in the history, which records when a change was made, not when the value was true.

**ID.** An ID is the permanent identifier an object gets when it is created. The app treats two things as the same thing exactly when they have the same ID. An ID is a sign given to a thing, not what makes it that thing: two types with different IDs stay separate in the app even while they have the same elements.

- A new object gets a UUIDv7, made on the device that creates it.
- Relations, numbers, dates and system objects have IDs computed from what they are, so every device makes the same ones. The rules are under Relation, Number and date, and System objects.
- The content of a file has an ID computed the same way, though *for now* it is not an object (see Content).
- Order never comes from IDs: UUIDv7 values aren't strictly ordered within one millisecond. The order of changes comes from the history.

**Name.** A name is the editable label of an object. It never identifies the thing; the ID does, so a rename changes nothing that refers to the thing.

- Every object has a name, except relations.
- Surrounding whitespace is dropped. The names of types, relation classes and properties can't be empty. The name of any other object can be empty: a new object starts unnamed and shows "Untitled".
- Any object with a name can be renamed, except the system objects, numbers, dates and anything in the trash, a type or property included. An object in the trash is restored first.
- Names are never unique. Names of types, relation classes and properties may repeat. A repeated name gets a dim, non-blocking warning; nothing is refused because of it. The warning appears next to the item in the Library and on its page, while creating or renaming, and in MCP create or rename results.
- The duplicate-name warning compares trimmed names ignoring case in every script: `Books` and `books` match, so do `Книги` and `книги`, `ΟΣ` and `οσ`, `Straße` and `STRASSE`. Similar-looking letters from different alphabets, such as Latin `C` and Cyrillic `С`, are different letters and get no warning.
- A rename to the name the thing already has changes nothing and commits no event. A rename that changes only the case is a change.
- MCP write tools take IDs, not names, so repeated names do not make an ID-addressed write ambiguous. Reads and name-based discovery must still distinguish same-named items.
- *Open question:* whether an object can have several names, such as *Dune* and *Дюна*, so that either one finds it.

## Schema

**Schema.** The schema is the set of types, relation classes, properties, property records and expected types that gives objects their structure. The schema is made of objects and relations like everything else, so the same operations edit the schema and the data.

**Type.** A type is an object that is a class of objects, shown as a tag such as `#books`. The type of a type is `#type`. Two types with the same elements stay two types if their IDs differ.

- `#object` is the root type. Every object is an element of `#object`.
- `#thing` is the type of individual objects, such as books and people. It is a subtype of `#object`. Types, relation classes, properties, relations, numbers and dates aren't elements of `#thing`.
- `#document` is a system type under `#thing`; texts are its elements (see Document). A type people make can go under `#text`, as `#notes` does, and is then a type of texts (see Text). *For now*, it can't go under `#document` itself or under a format.
- Every type except `#object` has exactly one direct supertype, the type it sits directly under. Its supertypes are its direct supertype, that type's direct supertype, and so on up to `#object`. A type is a subtype of each of its supertypes. *Example:* `#books` has the direct supertype `#resources`, and its supertypes are `#resources`, `#thing` and `#object`.
- A type's supertype is not its type: `#books` has the type `#type` and the direct supertype `#resources`.
- A type created at the top level has the direct supertype `#thing`. A type people make sits under `#thing`, under `#text`, or under another type people made.
- Every element of a subtype is also an element of each of its supertypes.
- A type's direct supertype can change. A change that would put a type under itself or under one of its subtypes is refused, and the refusal names the type.
- A type's name doesn't start with `#`, which belongs to the tag: the type shown as `#books` is named `books`. A name that starts with `#` is refused.
- *For now*, a type's name has at most 100 characters.
- A new individual object starts with the type `#thing`. Types can be added to it and removed from it: `#thing` or any type people made under it, in any direction.
- Adding or removing a type writes no values and removes none. A property that has values on the object and that no remaining type records becomes an extra property. An empty property that nothing records any more disappears from the object.
- A type gives its elements no default values. Creating an object or adding a type fills in no property. Default values aren't planned.
- Types, relation classes, properties, relations, numbers and dates keep their type for good. A text keeps `#text` for good.

**Relation class.** A relation class is a type whose elements are relations, for example *authorship*. Its type is `#relation-class` and its direct supertype is `#relation`.

- A relation class follows the naming rules for types: its name can't start with `#` and has at most 100 characters.
- A relation class has exactly two places, 0 and 1, and each place has its own property.
- Both properties are created together with the relation class, so a relation class never exists with only one property. Which property belongs to which place never changes.
- Every relation class is many-to-many, with no limit on how many relations an object has.
- The tables keep one row per place of a relation, so relation classes with three or more places can be added later without changing how relations are stored.

**Relation.** A relation is an object that connects two objects, one in each place of its relation class. *Example:* ⟨*Frank Herbert*, *Dune*⟩ in *authorship*. Its type is its relation class, and it has no name.

- The two objects of a relation never change. Linking other objects is a new relation.
- A relation's identity includes its relation class: the same two objects in two relation classes are two relations. BORO differs here. There, a tuple is the same tuple whenever the same objects stand in the same places, and one tuple can belong to several tuple classes.
- A relation's ID is a UUIDv5 (RFC 9562), computed under one fixed Knowledge OS namespace from the relation class's ID, the ID of the object in place 0 and the ID of the object in place 1, in that order, encoded as a JSON array. The same link made on two offline devices is therefore one relation, not a repeated value, and linking a pair again restores the relation from the trash.
- Linking to an object in the trash is refused. The refusal says the object is in the trash, and the web app offers to restore it. A link made on another device before it saw the trashing still applies, and reads show that value marked as in the trash.
- Removing a value moves its relation to the trash. Restoring the relation brings the value back where it was in the order.
- A removed value disappears from both properties of the relation, because both show the same relation. Removing *Frank Herbert* from *Dune*'s *Author* also removes *Dune* from *Frank Herbert*'s *Books*. What happens to the property on each object is under Extra property.

**Property.** A property is an object that names one place of a relation class: on an object in the other place, it lists the objects related to it in this place. *Example:* *Author* is place 0 of *authorship*. On *Dune*, which is in place 1, *Author* lists *Frank Herbert*.

The app uses the one word for the property in the schema and for the property as it shows on one object, the object's relations of that relation class seen from its side: *Dune*'s property *Author* shows *Frank Herbert*. Showing on an object is a role the property plays, not a separate thing.

```
 Dune's page                           What's behind it
┌───────────────────────────────┐
│ Dune  #books                  │ ──── Dune · #books
│                               │
│ Author          Frank Herbert │ ──── relation · authorship
│                               │        Author: Frank Herbert
│                               │        Books:  Dune
│                               │
│ Published       1965-08-01    │ ──── relation · publication
│                               │        Published:       1965-08-01
│                               │        Published works: Dune
│                               │
│ Reading status  Reading       │ ──── relation · reading status
│                               │        Reading status: Reading
│                               │        Items:          Dune
└───────────────────────────────┘
```

- A property's type is `#property`. It belongs to one relation class and one place, for good.
- The other property of the same relation class is its partner: *Books* is *Author*'s partner.
- Two properties with different IDs remain different properties, on every object, even when their names match.
- An object shows the property *P* whenever at least one relation that isn't in the trash has the object in the place opposite *P*. No record is needed for that.
- A property goes to the trash and comes back together with its relation class and its partner. Before trashing a property, the web app warns that the whole relation class goes with it.
- *For now*, the web app creates a property together with its relation class, which takes the property's name, and a partner named after it with " of": creating *Author* creates *Author of*, which lists Frank Herbert's books on his page.

**Expected type.** An expected type of a property is a type whose elements usually sit in the property's place. *Example:* *Author* expects `#people`.

- When you link a value, the picker offers elements of the expected types and their subtypes first. A property without expected types offers every object.
- Expected types refuse nothing. A link to an object of any other type is allowed, and no link, type change or schema change is refused because of them.
- Expected types are relations of the system relation class *expected types*, edited like any other value on the property's page. *Example:* ⟨`#people`, *Author*⟩ in *expected types*.
- *For now*, a property in the web app expects one of: `#text`, `#date`, `#number`, one type people made (such as `#people`), or nothing, which means any object and shows as `#thing`. The web app then takes its values as texts, as dates, as numbers or as objects.
- The web app picks a property's type from one list: `#thing`, the types people made, `#text`, `#date` and `#number`, with the current type marked. Typing filters it; Enter takes the type whose name is the text, or else the first that matches, so "pe" takes `#people`. "Create “#…”" makes a new type at the top level. The list opens where the property's values go: on an object's page by clicking the property's icon, on a type's Settings card by clicking its type. Changing the type keeps the values the property has.
- *For now*, the web app adds a property as a new row above "+ Add property", which looks like a finished row: the cursor in the name and a faint `#thing` where the values go (MAR-134). Typing lists, in a box under the name, the properties that exist and match it, then "Create". Enter takes the property whose name is the text, which adds it to the page, or else creates the property as `#thing`, and its row opens the type list where its values go. Escape or leaving the type list keeps `#thing`. Escape or leaving the name before Enter creates nothing.

**Property record.** A property record is a relation of the system relation class *fields* that makes a type's elements, or one object, show a property even when it has no values. *Example:* ⟨*Author*, `#books`⟩ in *fields*. The system relation class keeps its stored name *fields* for now.

- A record ⟨*P*, `#books`⟩ in *fields* gives every book the property *P*, even when it's empty, at the position of that record among `#books`'s records. *Example:* ⟨*Author*, `#books`⟩ in *fields*. A type's records are set and reordered on the type's page, as in Tana.
- Place 0 of a *fields* relation must hold a property. A relation that breaks this is refused.
- A type shows the properties recorded on its supertypes first, from `#object` down, then its own. A property shows once even when several types up the tree record it.
- An object with several types shows the properties of each type in the order of its types. A property shows once, where it first appears.
- Removing a record from a type never removes values. An object keeps its relations, and properties its types no longer record become extra properties.
- *For now*, every property shows; nothing is hidden. *Open question:* how page defaults such as "hidden by default" are stored. In BORO terms the record ⟨*Author*, `#books`⟩ would also belong to a second class, "properties hidden by default", which needs relations to gain a type. Without that, a second relation with the same two objects in a relation class *hidden by default* does the same job.

**Extra property.** An extra property of an object is a property it shows that none of the object's types records. *Example:* *Dune* has a *Rating*, and `#books` has no record for *Rating*.

- Extra properties show after the types' properties, below a thin line. On an object's page, only extra properties can be reordered.
- A record on the object itself, ⟨*P*, *Dune*⟩ in *fields*, is stored only when an extra property needs something its values can't give it:
  1. You add the property *P* to *Dune* before it has a value. The record makes the property show while empty.
  2. You move an extra property. Every extra property of *Dune* without a record first gets one at its current position, then the moved property's record gets its new position.
  3. You remove the last value of an extra property. The record is stored at the property's current position, so the property stays, empty. Unrecorded extra properties above it get records too, so it doesn't jump ahead of them. This applies to the object whose page you remove the value on. On the other object of the relation, the property goes if that was its last value and it has no record.
- Nothing is recorded when a value is added to a property a type records. ⟨*Author*, `#books`⟩ already places *Dune*'s *Author*.
- A record on an individual object only places a property. It doesn't show as a value of the *Fields* property on that object's page. A type's records do show as values of *Fields* on the type's page, where they are edited.
- Extra properties with a record come first, in the order of their records. Extra properties without a record follow, in the order of the earliest relation ever created between the object and the property, trashed relations included. A tie goes to the lower property ID. An extra property created offline can move once, when its device syncs; after that its position is the same on every device.
- Trashing a record doesn't remove a property that still has values, because the values alone keep it on the object. To remove an extra property, you remove its values, then its record. *For now*, the web app doesn't offer removing an extra property.

## Values

**Value.** A value is a role an object plays: an object is a value of a property on an object when a relation links it to that object. *Frank Herbert* is a value of *Dune*'s *Author*. Seen from his own page, *Dune* is a value of his *Books*. Being a value isn't a type, and any object can play this role.

**Value order.** The values of a property on an object keep the order you give them.

- Each relation holds two order keys, one per place: where it stands among the values on the object in the other place. Keys are fractional index strings, so a value moves without renumbering the others.
- A new value goes at the end, unless it is added right after or before a given value. On the new value's own object, it goes at the end.
- A replaced value takes the old value's place. Replacing a value links the new one and moves the old one's relation to the trash, in one change. A value the property already has on the object moves into that place, and replacing a value with itself changes nothing. On the new value's own object, the relation goes at the end, as a new value does.
- Two values with the same key are ordered by relation ID, so every device shows the same order.

**Document.** A document is an individual object that holds content: the words of a text, or the bytes of a file. Every document is a text or a file. `#document` is under `#thing`, and its elements are classified in two independent ways: what kind of document it is, `#text` or `#file`, and its format. *For now* only a text has a format (see File).

**Text.** A text is a document whose words the Lake keeps itself: an element of `#text`. There is no text in the app outside a document. *Example:* the description "A novel about the desert" on *Dune*.

- A text has a name, such as a note's title, as any individual object does. It starts empty: a description made as a value usually has none. Wherever a name would show, in lists and pickers, a text without a name shows its words, and "Untitled" only when its words are empty too.
- A text is made as an object or as a value. Creating an object with the type `#text`, or with a type under it such as `#notes`, makes a text with empty words: a note, whose words are set next. Adding a value to a property makes a new text with the words and the format given, in one commit. Either way whoever makes it names its format. Each text gets its own ID, even when its words are the same as another's. If two books have the description "A novel", these are two texts, and changing one doesn't change the other.
- A text's words are kept exactly as given: no trimming and no Unicode normalisation. Line breaks and tabs are allowed. A text's words can be empty, as a new note's are. They can't contain the NUL character or half of a UTF-16 surrogate pair. *For now*, a text has at most 4096 characters, counted as Unicode code points. A refusal never repeats the text.
- A text's words can change. It stays the same object, so every object it is a value of shows the new words, and the history keeps the old ones. The same words again change nothing; the same words in another Unicode form are a change.
- A text's words are in the history, in the event that sets them, like a name, not in an Automerge document. When two devices change the same text offline, the later change wins whole, and the other stays only in the history.
- An object is a text only from its creation and stays one: `#text` can't be added to an object or removed from one. *For now*: letting an object that exists become a text would be a looser rule, and every text made under this one would still follow it.
- A text has exactly one format, which only setting another changes. Setting a format as a text's type replaces its format and leaves its other types.
- Besides these, a text takes types people made, as any individual object does: types under `#text`, such as `#notes`, and types under `#thing`, such as `#drafts`. On a text, `#thing` or `#text` means no type of its own: setting it removes the text's own types and keeps `#text` and its format.
- A type under `#text` is only for texts. It can't be given to an object that isn't a text. A type can't be moved under `#text`, or under a type under it, while it or one of its subtypes has an element that isn't a text, in the trash or not: the refusal names that object.
- An object is a text when `#text` itself is one of its types. A type under `#text` doesn't make it one.
- *Open question:* whether other kinds of objects get domain rules of their own, as a text does: a fixed kind it can't leave, and a part that defines it, such as its words.
- A text has properties with values, as any individual object does: a property can be recorded on it and keeps its place while empty.
- A text can be moved to the trash and restored. A text in the trash can't change its words or its format until it is restored.
- In the web app, a property that expects `#text` takes what is typed as a new text in `#plaintext`. The built-in `#text` stands among the top-level types, in the Library and in the list of types, and its name can't be edited there. "New object" in its table, or in the table of a type under it, makes a text in `#plaintext` with the name typed and empty words, which are written on its page. A text has its own page, which shows its name and type, then its words in a field of several lines. Elsewhere a text without a name shows its words and edits them in place on one line, unless they have a line break, which a one-line field would drop: then they are edited on its page.

**Format.** A format is how a document is written: `#plaintext`, `#markdown`, or a variant of Markdown such as `#commonmark`, which sits under `#markdown`. The format types are under `#document`.

- Every text has exactly one format. Whoever creates a text names its format, and there is no default: any text is valid Markdown (RFC 7763), and a variant says what its author meant, so the Lake can't tell a format from the words.
- A format is an ordinary type of the text. Changing the format replaces that type, and the history keeps the change. *Open question:* recording the format for each stretch of the text's life instead, so the model says which format the text had at a given time (MAR-170).

**Number and date.** `#number` and `#date` are the system types of objects that exist only to be values.

- A number is an element of `#number`: a decimal number of any length, stored exactly, so 0.1 stays 0.1. Its ID is `number:` followed by the number in its shortest exact decimal form, for example `number:0.1` or `number:-3`. Two devices that create the same number create the same object. `1.5` and `1.50` are the same number.
- A date is an element of `#date`, a calendar day with no time. Its ID is `date:` followed by `YYYY-MM-DD`.
- A number's or date's name is its value, in the same form as in its ID: `0.1`, `1965-08-01`. Its page shows that name.
- A number's or date's value never changes. It can't be renamed or moved to the trash. To change a value, link another number or date.

**Body.** A body is the content of a document, and only a document has one. A text's body is its words. A file's body is the bytes of its current version. *Example:* a note about *Dune* is a text of its own, linked to *Dune* by a property; it isn't a part of *Dune*.

- The Lake changes only a text's body. A file's body changes in the folder the server watches, and the Lake records which bytes it has now (see File).

- A text in `#markdown` or a variant of it is rendered with raw HTML turned off and unsafe link schemes such as `javascript:` blocked. *For now* the web app shows every text as written, without rendering Markdown.
- A link to `/objects/<id>` opens that object.
- *Open question:* keeping a text's words in an Automerge document, so that two devices' offline changes to the same text are merged rather than the later one winning.

**Inline creation.** Inline creation is creating a property or an object while filling in a value.

- In the web app, typing a new property name, or a new name in a property's picker, creates it on the spot. A new object made this way gets the property's expected type. When that type is under `#text`, such as `#notes`, the new object is a text in `#plaintext` with the name typed and empty words, as "New object" in that type's table makes. *Open question:* which type a new object made this way gets when its property has several expected types or none.
- Over MCP, there is no inline creation: the property or object must already exist, otherwise the call fails and the error lists what exists. Agents create these with separate tools, and each creation is recorded. This way an agent's typo can't quietly grow the schema.

## Files

**File.** A file is a document whose content is bytes, such as a PDF, a photo or a recording: an element of `#file`. It is what a person calls "my file `Дюна.pdf`": the same file through its edits, renames and moves, so it is neither its bytes nor its path. *Example:* `archive/2026/Дюна.pdf` in the folder the server watches.

- A file is a file wherever its bytes are: in the watched folder, or only in the blob store.
- The Lake records a file's current version and its current placement: which folder it is in (see Folder), and where in it. It doesn't hold the bytes: the server keeps a copy of them in the blob store.
- A version is the file during a stretch when its bytes don't change. Only other bytes start a new version: a new modification time or a new name doesn't. The Lake records three things about a version: the ID of its content (see Content); its size in bytes; and the file's modification time as the file system reported it when the version was first seen, in UTC to the second. That time is usually when the version started. A program can set a file's modification time, so a version can carry an earlier time than the version before it: the order of a file's versions comes from the history, not from these times.
- A placement is the file during a stretch when it is in one folder at one path. A move or a rename starts a new placement and leaves the version as it is; other bytes start a new version and leave the placement as it is.
- The Lake shows a file's current version, its folder and its current path. Its earlier versions and placements are in the history, and the bytes of every version stay in the blob store.
- The Lake has no object for a version or for a placement. It records the start of each as an event in the history, and keeps the current ones with the file. Neither has an ID, a page, types or properties, and nothing links to one. The ID of a version's content says which bytes the version has, not which version it is: a file that goes from bytes A to bytes B and back to A has two versions with the content A. Objects for versions and placements can be made later from the events, if that turns out not to be enough.
- A media type says what kind of bytes a file's name promises, such as `application/pdf`. It comes from the extension of the last name in the file's path alone: nothing reads the bytes, so a file with a wrong extension gets a wrong media type. A name without an extension, or with one Knowledge OS doesn't know, gets `application/octet-stream`. It isn't recorded: it follows the path, so a rename to another extension changes it and starts no version. So the history doesn't say what a file's media type was, and two devices show the same one only while they run the same version of Knowledge OS. A file that is gone keeps the media type its last path gave it. *For now* a file that was never in a watched folder has `application/octet-stream`: it has no path, and its object's name is a label people change, not a file name.
- *For now* a file has no format: its media type follows its name, and it is not a type. So a Markdown file isn't an element of `#markdown`, and a list of `#markdown` shows no files. *Open question:* whether a file gets a format type as a text does.
- A path names where a file is in its folder: the names of the subfolders down to it and its own name, joined by `/`, starting from the watched folder, such as `notes/Список дел.md`. A path alone names no file: a placement says the folder and the path. It is kept exactly as the file system gives it, with no trimming and no Unicode normalisation: Finder writes Cyrillic names in decomposed form (NFD), and the path has to find the file again. A path can't be empty, start with `/`, hold an empty name, `.` or `..`, or contain the NUL character or half of a UTF-16 surrogate pair.
- Two files are never at one path in one folder. Recording a file at a path where the folder has one with other content is refused: that is a new version of the file there. Two folders can each have a file at `notes/a.md`, and these are two files.
- A file that moves or is renamed in the folder stays the same object, with its new path.
- A file gets its name from its path: the last name in it, such as `Дюна.pdf`. While the object still has the name its path gave it, a rename in the folder renames the object too. A name a person gave the object in the app stays.
- A file that is no longer in the folder is marked as gone from it. Its object, its folder, its last path and its versions stay, and its bytes stay in the blob store. Deleting a file and moving it out of the folder look the same from the folder, so both are "gone". A file that is gone gets no new version until it is in the folder again.
- A file can be moved to the trash and restored, as any individual object. The trash is the app's mark on the object: the file goes on changing in the folder, and the Lake goes on recording its versions and paths.
- An object is a file only from its creation and stays one: `#file` can't be added to an object or removed from one. Only the file operations make a file: creating an object with the type `#file` is refused, and no type goes under `#file`.
- Besides `#file`, a file takes the types people made under `#thing`, such as `#invoices`, as any individual object does. On a file, `#thing` or `#file` means no type of its own. A file isn't a text and can't get `#text` or a type under it.
- A file has properties with values, as any individual object does.
- A file that was never in a watched folder, such as an uploaded one, has no folder and no path, and is never gone.
- A person uploads a file in the web app: they pick one file of their device, the server keeps its bytes in the blob store and records the file, with the channel `ui`. The file's name is the name it had on that device, such as `Дюна.pdf`, and its version carries the modification time it had there. *For now* one file is uploaded at a time, and there is no limit on its size but the room on the server's disk.
- In an ordinary workspace the server compares an upload with the workspace's files before it records anything. An upload with the same bytes as the current or an earlier version of any file, watched or uploaded, under any name, also a file gone from its folder, or with the name a file was first uploaded with (the kept upload name; a rename of the object does not change it), is not recorded: the server answers with the question, naming at most five files, those with the same bytes first. The bytes of an empty file count only together with the name. A file in the trash is named only for the same bytes and only when no file outside the trash matches, and it offers only a separate copy. The person keeps what is there (nothing changes), saves the upload as a new version of an uploaded file outside the trash whose current bytes differ (a file of a watched folder gets versions from its folder only), or makes a separate copy, which is a file of its own. A new version keeps the name the file was first uploaded with, so its kind does not change. The choice is refused if the bytes or the file changed since. An upload that matches nothing creates a new file, as before. Look and record are one step for a workspace, so of two uploads of the same bytes at once one is recorded and the other asked. The name is compared with uploads only. In a protected workspace a new selection matching an original upload name offers keeping a file, creating a separate copy or adding changed bytes as a new version of a chosen live upload. A retry of the same request recovers the original receipt. Watched files keep their own identity.
- An uploaded file is handed to the pipeline as a file of a watched folder is, and is processed the same way. Its kind is told by the name it was uploaded with, which the server keeps, so renaming the object later does not change it, and, for a PDF, by its bytes; once the pipeline has taken the file in, by what the pipeline recorded. A file uploaded without its extension is uploaded again under a name with it.
- *For now* an uploaded file isn't shown on its page, whatever it is: without a path its media type is `application/octet-stream` (above), so its "Content" panel only offers the download.
- In the web app, the built-in `#file` stands among the top-level types, in the Library and in the list of types. Its name can't be edited, it has no "New object", and nothing is created under it. In its place the table has "Upload file", which opens the browser's window for picking a file. While the file is on its way the line says which, and takes no other. The new file shows as the table's last row. An upload that fails says why under the line.
- `#file`'s table shows, after the name, what the file's page shows the Lake keeps about the file (below): Folder, Path, Same content, Size, Media type and Modified, with the same values in the same words. Same content says how many other files that are here have the same bytes; it is empty when there is none and for an empty file. Sorted by it, the files that are here with one content stand together; a file gone from its folder may stand apart from them. They sort and hide as property columns do; Size sorts as a number and Modified by the time. A cell is empty where the file's page has no row: the folder and path of an uploaded file, and the rest for a file whose first version hasn't arrived. A file that is gone from the folder shows its last folder and path, and the table doesn't say it is gone. *For now* these columns are not properties: they look like property columns but can't be edited, and no other type's table has them. MAR-204 makes these facts a file's properties, and then they become property columns.
- A file's page shows its name and type, then one sheet: first the rows the Lake keeps about the file itself, then the file's properties, then "+ Add property". The file's own rows are its folder, whose tile opens the folder's page unless the folder is in the trash, its path, whether it is gone from the folder, its current version's size, its media type, and the modification time its current version was first seen with, as "Modified", in the reader's time zone. They look as a property's row does, but their names can't be edited and don't answer the pointer, and a thin line parts them from the properties below.
- Under the sheet, a file's page has a panel of its own, "Content": a framed surface, apart from the page around it. Beside its title, a download icon (named "Download" for a screen reader and in its tooltip) saves the bytes of the version the page shows under the file's own name, the last in its path, exactly as the folder has it. An uploaded file has no path, so it comes down under its object's name: the name it was uploaded with, until someone renames the object. Under the title the panel shows the file itself when the browser can do that alone: a picture (PNG, JPEG, GIF, WebP, BMP), a PDF, sound, video, or text. Any other file, such as a DOCX, has the download icon and a line that says it isn't shown. A file that is gone from the folder is shown and downloads too: its bytes are kept.
- A text file is shown as written, in a fixed-width face, with no Markdown rendered and no HTML run: an HTML file shows its source. The page reads the first 64 kB as UTF-8 and says so when the file is longer. *For now* an SVG picture is not shown, because it can carry scripts.
- Over MCP, an agent reading a file gets its path, its folder, whether it is gone, its media type and its current version, with the object's name and types. It also gets how many other files have the same bytes, by whether they are here, gone or in the trash. Reading the file's bytes gives the bytes of its current version, with the ID of their content, so the agent can write down which bytes it read. A text file whose bytes are UTF-8 comes as text, a PNG, JPEG, GIF or WebP picture small enough for a model as a picture, and any other file, such as a PDF or a DOCX, as its bytes with its media type. A file that is gone gives its bytes too. *For now* only the current version can be read, and a file over 10 MB is refused: the owner downloads it from its page. Files are recorded only by the server; an agent can't create one or change its bytes ([mcp-schema.md](mcp-schema.md)).

**Content.** Content is what a document holds: the words of a text, or the bytes of a file. For a file the word means the bytes taken as a sequence, wherever copies of them are: in the watched folder, in the blob store, on another disk. So two files can have the same content, and the content of a file's version doesn't end when the file changes. *Example:* `Дюна.pdf` and a copy of it in `archive/` have the same content.

- The content of a file's version has an ID computed from its bytes: `sha256:` followed by the SHA-256 of the bytes in lowercase hex. The same bytes have the same ID everywhere, as a number's ID is computed from the number.
- *For now* the content of a file's version is not an object of the Lake, though it has an ID: it has no page, no types and no properties, and nothing links to it. A version records its content's ID, and that is all the Lake has about it. A text's words have no ID: two texts with the same words are two texts. Nothing needs more yet, and objects for contents can be made later from the IDs the versions record.
- Two files have the same content when their current versions record the same ID. A copy of a file is a file of its own. The file's page names the others: first those that are here, then those gone from their folder, then those in the trash, at most five, then how many more. Empty files are not named as copies of each other. This is worked out from the current versions and stored nowhere.

**Folder.** A folder is an individual object that stands for a folder on the server's disk that the server watches, or watched once: an element of `#folder`. It is what a path starts from: every placement of a file is in one folder. *Example:* the folder `Archive` on the server's disk, in which `notes/Список дел.md` is a file. *Not to be confused with:* a subfolder such as `notes/`, which *for now* is only a name in a path, not an object.

- Only the server makes a folder: it records one when it is asked in the web app to watch a folder it doesn't know (see Folder watch). Creating an object with the type `#folder` is refused, no type goes under `#folder`, and `#folder` can't be added to an object or removed from one.
- A folder gets its name from the folder on the disk when it is recorded, such as `Archive`. It can be renamed in the app, as any object. *For now* its name doesn't follow a rename on the disk.
- The Lake doesn't record where a folder is on the server's disk. That path is true on one machine only and stops being true when the folder moves, and the history goes to every device and stays. The server keeps it in its own data (see Folder watch).
- A file's folder and path change together: a placement names both. A file placed in another folder is the same file, moved there.
- Each folder the server watches is an object of its own, and the server can watch several at a time. *For now* the web app has no way to stop the watching of a folder.
- The server knows how each folder is doing: when it last read it, which files and folders there it couldn't read, and why. The folder's page shows it, with **Look again now** where a look can help, and an agent reads it with `watched_folders`. None of it is in the Lake (see Folder watch).
- Besides `#folder`, a folder takes the types people made under `#thing`, such as `#projects`, and has properties with values, as any individual object does. On a folder, `#thing` or `#folder` means no type of its own.
- A folder can be moved to the trash and restored. The trash is the app's mark on the object: the server goes on watching the folder, and its files go on being recorded in it.
- In the web app, the built-in `#folder` stands among the top-level types, as `#file` does: its name can't be edited, it has no "New object", and nothing is created under it. In its place the table has "Add folder".
- "Add folder" opens a window that shows the folders on the server's computer, starting in the home directory of the user the server runs as. A folder in the list opens on a click, the arrow opens the folder that holds the one shown, and the path is in a field that takes a typed or pasted one. "Watch" is off until a folder is picked or a path typed: the folder the window opens in is where picking starts, not a choice. A folder the server can't watch is refused in the window, with the reason. A new, empty library whose pipeline is on refuses its first folder until its owner and graph are set up ([install.md](install.md), "First start, in order", step 2).
- A folder's page shows its name and type and its properties, and under them the files that are in the folder now. A file that is gone from the folder, or whose object is in the trash, isn't there. They have two tabs, the switch a type's page has under its title, in the same place and look, with no frame or heading around them; each tab has its own address, as a type's tabs do: Table, `/objects/<id>`, and Tree, `/objects/<id>/tree`. So a reload keeps the tab, and Back goes to the one before. Opening a tab doesn't move the page.
- The Table tab is `#file`'s table with this folder's files alone: the same columns, sorting and hiding, and no "Upload file". The tab shows how many files it lists, as a type's Objects tab does. Its Folder column starts hidden, since it is this folder in every row; the columns menu shows it.
- The Tree tab shows the same files as a tree. Its first level is what is directly in the folder: the subfolders first, then the files, each by name, as the tables sort text. A subfolder shows how many files are under it, and expands and collapses with a click, Enter or Space; every subfolder starts collapsed. A file is a link to its page. Which subfolders are open holds while the page is open, across the tabs, and isn't remembered: leaving the page closes them.
- A folder with no files says so in place of the table or the tree.
- *For now* the page finds the files by their placement, and the tree is built from the files' paths: a subfolder in it is not an object, and has no page, no tile and no properties (MAR-166 makes it one). MAR-204 makes a file's folder its property, and the page then lists the files by it.

**Folder watch.** The folder watch is the part of the server that keeps the Lake's files in step with the folders on the server's disk that it watches, the watched folders. Each watched folder has a watch of its own, and what follows is true of each. *Example:* you move `Дюна.pdf` into `archive/2026/` in Finder, and two seconds later the same object shows the new path.

- The server watches the folders a person added in the web app (see Folder). It remembers them in its list of folders, so it watches them again when it starts. Adding a folder in the app is the only way to have it watched: no setting of the server names one.
- A folder is refused when the server can't list it, when the server's data or the blob store is inside it, and when it is inside a watched folder or holds one: every file of the inner folder would be recorded twice, as two files.
- A folder added in the app is recorded in the Lake at once, before its first pass, so it shows as soon as it is added. Its files follow as passes record them.
- The folder watch only reads the watched folder. It never writes to it, renames in it or deletes from it.
- It makes a pass when the server starts, so it catches up with what changed while the server was stopped, and another after every change in the folder, once the folder has been quiet for 2 seconds: one change is often several to the file system, such as a file deleted and written again, and a pass in the middle would take the first of them for the whole. The file system can lose a report of a change, so the folder watch also makes a pass when nothing was reported for a minute after the last one, or for up to ten minutes in a folder with very many files. A folder that is never quiet, because a program writes in it all the time, gets a pass about as often, in the middle of the changes.
- A pass records a file only once it is settled: nothing has written to it for 5 seconds. *Example:* a download that takes a minute is in the folder from its first second, half-written. The Lake gets it about 5 seconds after its last byte, as one file with one version. The folder watch tells by the file's change time and its modification time: a write moves both, so a file is settled once either is 5 seconds old by the server's clock. A file that was only renamed, moved or tagged is settled, because that moves the change time alone.
- A file that isn't settled is left as the Lake has it: a new file isn't recorded yet, a file the Lake has gets no new version and isn't marked as gone, and none of its bytes go to the blob store.
- A file that is missing from its place is marked as gone, or as moved, only once it has been away for 2 seconds: a program that saves a file may have taken the old one away for a moment. The folder watch goes by the directory the file was in, when that hasn't changed for 2 seconds, or by a second pass at least 2 seconds after the first that missed the file. It looks for the file a few times in between, and starts anew if the file was back. A file that is new in the folder, or back in it, also waits until it has been at its path for 2 seconds.
- A pass that left a file asks for another one for when the file is old enough, so the file is recorded though nothing more changes in the folder. That pass waits for the folder to be quiet, as every pass does but the ones in a folder that is never quiet. So a file that is written slowly, such as a download, a recording or a large copy, becomes one file with one version, the finished one. An edit that is written slowly becomes one new version.
- A file that changes while the folder watch copies its bytes isn't settled either: the copy is dropped, and a later pass reads the file again.
- So a file that was saved shows in the Lake 5 seconds after its last write, and one that was moved, renamed or deleted after 2 seconds, when nothing else changes in the folder meanwhile. When something else changes in the file's directory, a hidden file such as `.DS_Store` too, a move, a rename or a deletion takes about 4 seconds, and in a folder that is never quiet about two minutes, or longer in one with very many files. If another file takes the old name before the rename is recorded, that file becomes the next version of the old object, and the renamed file is a new object.
- A file that is moved or renamed within 5 seconds of an edit, before the edit is recorded, is recorded as a new file, and the old one as gone: the Lake never saw the new bytes at the old path (rule 5 below). The other way round, a file that is renamed, and edited once a pass has seen it under its new name, about 2 seconds later, stays the same object, though the rename may not be recorded yet. The server forgets what it saw when it stops: if it stops before the rename is recorded, the edited file is a new one.
- Four things get past this. A program that pauses for longer than 5 seconds in the middle of writing a file, such as a recorder that writes every 10 seconds, gets a version for what it had written before each pause; only knowing that a program has the file open would prevent that, and the folder watch doesn't look for it. A write that is broken off, as when the program is stopped or the network fails, leaves a half-written file in the folder, and the folder watch records it as it is: nothing tells it from a finished one. A program that sets a file's modification time back and then goes on writing makes the file look settled in between. And the age is told by the server's clock, so on a disk whose files another machine stamps, such as a network share, a clock that is more than 5 seconds behind makes a file that is being written look settled.
- A file that isn't settled is no fault, so the server's log has no warning for it. The folder's page counts such files apart ("2 more are taken in once nothing has written to them for a few seconds."), and the log counts them once, as information, when a second pass finds them still being written. A file written at a time that is ahead of the server's clock isn't settled until the clock has passed that time. The page names it among those that could not be read, with "Its date is ahead of this Mac's clock.", and the log warns once with the number of such files: the clock is wrong, or was.
- At the start of a pass, once it has listed the folder, the folder watch finds which folder of the Lake the watched folder is (see Folder). The server keeps a list of the folders it has watched in its data directory: each one's object, its path, and which directory on the disk it was. Paths are compared as the file system spells them now, with links followed. The watched folder is the first of these that fits:
  1. A folder the server watched before that is the same directory on the disk, by its inode number and its creation time, at this path or another: it was renamed or moved, or its path is spelled differently now. Where the file system gives no creation time, only the path tells.
  2. The folder the server watched at this path last, though another directory is there now, such as a folder restored from a backup.
  3. Otherwise a new folder, which the folder watch records in the Lake.
- The folder watch can't tell a folder restored from a backup from another folder put at the same path, so it takes both for the folder that was there, and the server's log says that another directory is at the path. The files of another folder put there are then compared with the files the Lake has in the first one: a file at the same path becomes its new version, and the first folder's other files are marked as gone. If the first folder is still on the disk at another path, the server takes it for a new folder from then on. An empty folder is not taken for it when the Lake has files there (see the end of this list).
- A folder copied or moved to another disk is another directory at another path. When you add it while the watched folder isn't at its place, the window asks whether it is the same folder and says how many of its known files are there. **Same folder** keeps the folder and its files. **Another folder** records a new one. Nothing is recorded until you answer. If the first folder is back by then, **Same folder** is refused, and until the app is restarted the copy is taken in only when you press **Another folder**. When the first folder is still at its place, or its disk doesn't answer, and nothing was asked before, the copy is a folder of its own, and its files are recorded a second time.
- When the list can't be read or written, or doesn't name a folder the Lake has files in, as when it is lost, the pass changes nothing: without the list every file would be recorded a second time, in a new folder. The server's log names each folder the list lacks, with its ID.
- Every pass compares the whole folder with the files the Lake has in that folder. The files of other folders take no part. A second pass over an unchanged folder changes nothing.
- Each file in the folder is the first of these that fits:
  1. The file the Lake has at exactly this path. Other bytes there are its new version; the same bytes are the version it has, whatever their modification time is now.
  2. The file the Lake has at this path spelled differently, in the case of its letters or in its Unicode form, when that spelling is no longer in the folder. On a Mac the two spellings name one file.
  3. A file the Lake has at a path that is no longer in the folder, with the same bytes: it moved.
  4. A file that was gone from the folder, with the same bytes: it came back, and is the same object again.
  5. Otherwise a new file. So a file that was edited and moved between two passes is recorded as a new file, and the old one as gone.
- A file the Lake has that fits no file in the folder is marked as gone.
- An empty file has the same bytes as every other empty file, so it is never taken for one that moved.
- A pass reads a file's bytes only when the file doesn't look as it did when the server last read them. *Example:* a program rewrites `report.xlsx` where it is, with as many bytes as before, and puts the old modification time back. The file's change time has moved, so the next pass reads the file and records a new version. The server remembers four things of every file it has read, as the file system keeps them, to the nanosecond: its inode number, its size, its modification time and its change time. It takes a file's bytes as known only when all four are what they were. The modification time alone can't tell, because a program can set it. No program can set the change time, and the file system moves it at every write. A file saved by writing another file and renaming it over this one has another inode number. The four are compared for being the same, never for being later: a file put there by a copy can carry an older modification time than the file before it.
- A file that changed less than a second before the start of the pass that read it is read once more by the next pass. A disk that keeps times only to the second, as HFS+ does, gives a write in that same second the same times, so the file would look as it did.
- This costs a read where no bytes changed. Whatever moves a file's change time makes the next pass read the file once: on a Mac's APFS a rename, a move, a tag, a change of permissions, and `touch`. The file stays the version it was, and the passes after that don't read it. A pass over a folder in which nothing changed reads no file.
- What the server remembers of the files is true of one disk only, as a folder's path is, so it is in the server's data directory and not in the Lake. It only saves reading: when it is deleted, lost or damaged, the server reads every file once and changes nothing in the Lake.
- Two things get past this. A disk that has no change time of its own, as exFAT, gives the modification time for it: there a program that overwrites a file where it is, with as many bytes, and puts the modification time back leaves the file looking as it did, and the edit goes unnoticed. And on a disk that keeps times only to the second, an edit looks the same when the clock was set back and the edit falls in the very second of the file's last change.
- The bytes of a version are in the blob store before the Lake records the version.
- Names that start with a dot are left out, files and folders alike, such as `.DS_Store` and `.git`. Symbolic links aren't followed.
- What the folder watch can't read is never skipped silently: each path is named with the reason, such as "The server isn't allowed to read it.", on the folder's page, which shows the first 20. The server's log has each reason with the number of paths, and no path. A symbolic link is named on the page as left out, which is no fault. The file the Lake has at that path stays as it is; it isn't marked as gone.
- When the watched folder itself can't be read, such as on a disk that isn't plugged in, the pass changes nothing, and the folder watch tries again in a minute. The server's log says so, with the reason. So does the folder's page. A fault of the app's own storage is told as one, not as a fault of the folder. The same happens when an empty folder is at the place of one the Lake has files in, as a disk that is taken out can leave behind: the log says "An empty folder is at its place." A folder with nothing but folders in it counts as empty. If you emptied and remade the folder yourself, put a file into it whose name doesn't start with a dot: the next pass, within a minute, marks the files that are no longer there as gone. The server can't tell this where the disk gives no creation time, or when the folder left behind holds a file. Nor does it notice a disk mounted inside a watched folder: when that is taken out, its files are marked as gone. They are the same objects again when it is back, except those edited meanwhile.
- Every change the folder watch makes goes through the file and folder operations and carries the channel `folder`. All the changes of one pass carry one run ID, so the history shows them together.
- The server refuses a folder that its data or the blob store is inside: it would take in its own files. It asks the disk whether they are, so the answer doesn't depend on how the folder's path is written: in another case, in the other Unicode form, or through a link.

**Blob store.** The blob store is the directory on the server where the bytes of every version of every file are kept, each as a plain file named by the SHA-256 of its bytes in lowercase hex.

- Anyone can read the blob store without Knowledge OS: a blob holds the file's bytes and nothing else, with nothing added to them and nothing packed. What a file system keeps beside a file's bytes can come along with a copy, such as the file's permission bits and, on a Mac, its Finder tags. That is no part of the content or of its ID.
- The same bytes are stored once, whichever files and versions have them.
- What a blob costs depends on the disk. *Example:* the watched folder and the blob store are on one Mac's disk, and you drop a 4 GB video into the folder: the disk has as much room after the server took it in as before. The blob is a clone there: a file that shares the video's blocks on the disk. It takes room only once the video is edited or deleted, and then it keeps the bytes it had. A clone needs the blob store on the same volume as the watched folder, and a file system that can clone, as a Mac's APFS can. Elsewhere, on another volume or on a file system that can't clone, each blob is a full copy and takes the size of its bytes.
- Nothing is deleted from it.
- It is only on the server. The Lake, which every device has, holds the content's ID, not the bytes.
- The server gives the bytes of a content to the owner's devices at `/content/<content ID>`. Without more they come as a download, never as a page to show: a file can be an HTML page, and shown at the app's own address it could read and change the Lake. A page that shows a file asks for the bytes under the file's media type, and the server answers so only for pictures, PDF, sound and video, which a browser shows without running anything the file brings.
- So a file's body, shown or downloaded, needs the server, while the rest of the web app works without it.

## Changes

**History.** The history is the ordered list of every event, the record of one change each, that every device keeps. It is the truth: the tables are built from it and can be rebuilt from it at any time. The events are defined in [events.md](events.md).

- Every operation that changes data commits one or more events. Reads and searches commit nothing.
- When two devices change the same thing, the change made later wins, judged by the hybrid logical clock described in events.md, not by the order the changes arrive in.

**Channel.** A channel is the route a change came through: `ui`, the web app, `mcp`, an agent, or `folder`, the server's folder watch. Every event records its channel and, for `mcp`, the name of the agent's access key or, without one, the MCP client's name as the client reports it. The system objects created at startup record the channel `system`.

**Trash.** Being in the trash is a mark on an object, not a place and not a type. An object is in the trash from the moment it is moved there until it is restored. The trash page lists every object with the mark.

- Nothing is deleted for good. Anything in the trash can be restored.
- Lists of objects leave out objects in the trash.
- Moving an object to the trash leaves its relations in place. Wherever the object is a value, reads show it marked as in the trash.
- Trashing a relation class also trashes both of its properties. Its properties stop showing on objects, and its relations stop showing as values. Restoring the relation class brings all of it back.
- *Open question:* what trashing a type that has elements or subtypes does.

## System objects

**System object.** A system object is an object that exists on every device from the start, with the same fixed ID. System objects can't be renamed or moved to the trash.

```
#object                  every object
├── #thing               individual objects; the types you create go under it
│   ├── #document        documents
│   │   ├── #text        texts
│   │   ├── #file        files
│   │   ├── #plaintext   documents in plain text
│   │   └── #markdown    documents in Markdown
│   │       └── #commonmark  documents in CommonMark
│   └── #folder          folders the server watches
├── #type                every type
│   └── #relation-class  every relation class
├── #relation            every relation; the direct supertype of every relation class
├── #property            every property
├── #number
└── #date
```

| Object | Type | Direct supertype | Holds |
|---|---|---|---|
| `#object` | `#type` | none | every object |
| `#thing` | `#type` | `#object` | individual objects |
| `#type` | `#type` | `#object` | every type |
| `#relation-class` | `#type` | `#type` | every relation class |
| `#relation` | `#type` | `#object` | every relation; the direct supertype of every relation class |
| `#property` | `#type` | `#object` | every property |
| `#document` | `#type` | `#thing` | documents |
| `#text` | `#type` | `#document` | texts |
| `#file` | `#type` | `#document` | files |
| `#plaintext` | `#type` | `#document` | documents in plain text |
| `#markdown` | `#type` | `#document` | documents in Markdown |
| `#commonmark` | `#type` | `#markdown` | documents in Markdown that follows CommonMark |
| `#folder` | `#type` | `#thing` | folders the server watches |
| `#number` | `#type` | `#object` | numbers |
| `#date` | `#type` | `#object` | dates |
| *fields* | `#relation-class` | `#relation` | place 0 *Fields* expects `#property`; place 1 *Field of* expects `#type` |
| *expected types* | `#relation-class` | `#relation` | place 0 *Expected types* expects `#type`; place 1 *Expected in* expects `#property` |
| *Fields* | `#property` | | place 0 of *fields* |
| *Field of* | `#property` | | place 1 of *fields* |
| *Expected types* | `#property` | | place 0 of *expected types* |
| *Expected in* | `#property` | | place 1 of *expected types* |

- `#type` has the properties *Fields* and *Expected in*. `#property` has the properties *Field of* and *Expected types*. These, and the expected types in the table, are eight relations that every device creates together with the system objects, with computed IDs, so all devices make the same ones.
- *For now*, *fields* and its properties *Fields* and *Field of* keep the names they were created with, from before the app called the concept a property.
- Place 0 of an *expected types* relation must hold a type. A relation that breaks this is refused.

## Search

**Search index.** *Planned, not built.* The search index is a copy of the searchable text derived from the Lake's tables. What is built today searches the pipeline's notes, which are outside the Lake, with an index of its own ([architecture.md](architecture.md), "The search module").

- A sync reads new events and re-indexes each affected object from its current state. An object in the trash has nothing in the index.
- If the index is down, changes still succeed, and the index catches up once it is back.
- The index can be rebuilt from the tables at any time.

**Keyword search.** Keyword search is search that matches words and their forms, ranked by BM25 (a score of how often and how distinctively a word occurs), with Russian and English stemming, so "книги" finds "книга". *Not to be confused with:* semantic search.

- It searches names and texts.

**Semantic search.** Semantic search is search by meaning, using a local embedding model, so a note can be found by an idea it expresses in other words.

**Chunk.** A chunk is a piece of a text that the search index stores and matches separately.

- A text is split at headings, then at paragraphs. Small pieces are merged, and a piece over the upper bound on size is split at sentence boundaries.

**Snippet.** A snippet is the short piece of matching text shown under a search result, so you can see why it came up.

**Picker.** The picker is the field for choosing an object as a value.

- It matches the beginnings of words in object names, ignoring case.
- A letter written as one character and the same letter written as a letter with a combining mark are one letter, in the picker and wherever the app compares a name with what was typed. Finder writes `Ё` and `й` in file names the second way, and a keyboard types them the first way, so `ёж` finds `Ёжик в тумане.md`. Different letters stay different: `ежик` doesn't find it.
- It offers elements of the property's expected types first.

## Reading over MCP

**Object read.** An object read is the Markdown document an agent gets back when it reads one individual object over MCP.

- Every property line includes the property's name and ID, even when no names repeat: it starts with the name as a Markdown link to `/objects/<property-id>`, followed by `::` and the values. Properties are objects, so they are linked the same way as values.
- *Open question:* how a name is encoded in the link text so that any name, including one with `[`, `]`, `\` or `*`, reads back exactly. No additional property-name restrictions are settled.

The example below illustrates the heading, property lines and values.

```markdown
# [Dune](/objects/0199e3a2-7c4b-7f3e-9a1d-2b5c8e4f6a10) #books

[Published](/objects/0199e3a2-…):: 1965-08-01
[Reading status](/objects/0199e3a2-…):: [Reading](/objects/0199e3a2-…)
[Genres](/objects/0199e3a2-…)::
  - [Science fiction](/objects/0199e3a2-…)
  - [Classic](/objects/0199e3a2-…) (in trash)
```

- The heading holds the name, linked to the object's URL, and the object's types as tags. Every `::` line is a property, whatever it is called.
- Properties come in the order the object's page shows them: the properties its types record, then its extra properties.
- Every property its types record gets a line, even when empty.
- Values are Markdown links to `/objects/<id>`, except numbers and dates, which show their value, and texts, which show their words. Several values go in a nested list.

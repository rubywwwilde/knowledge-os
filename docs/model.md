# Data model

Status: approved by Ruby for MAR-117 and built in `packages/lake`, which the server and web app don't use yet. For new work this document replaces the entries of [glossary.md](glossary.md) about objects, types, properties, options, value kinds, cardinality, target types, extra properties, bodies and the trash. The glossary still describes the app as it runs today, until the app moves to `packages/lake`. Knowledge OS's own events, which record every change to this data, are in [events.md](events.md).

## The model in short

Everything in the Knowledge Lake is an object with an ID and a type.

```
┌───────────────────────┐ ┌───────────────────────┐ ┌───────────────────────┐
│ Dune                  │ │ books                 │ │ Author                │
│ id    0199e3a2-7c4b…  │ │ id    0199e3a2-81f0…  │ │ id    0199e3a2-9a2d…  │
│ type  #books          │ │ type  #type           │ │ type  #property       │
└───────────────────────┘ └───────────────────────┘ └───────────────────────┘
┌───────────────────────┐ ┌───────────────────────┐
│ (no name)             │ │ (no name)             │
│ id    0199e3a2-b3c1…  │ │ id    date:1965-08-01 │
│ type  authorship      │ │ type  #date           │
└───────────────────────┘ └───────────────────────┘
```

From left to right: a book, a type, a property, a relation and a date.

Objects are linked by relations. A relation connects two objects, and every relation belongs to a relation class such as *authorship*. A relation class has two places, and each place has a property. A property is the field that shows the related objects: *Author* on a book, *Books* on a person. Values are objects too. A number, a date or a piece of text is an object, and a relation links it to the object it describes.

The schema is made of the same things. Types, relation classes and properties are objects. Which fields a type has, and which types a property expects, are relations of two built-in relation classes, so one set of operations edits both the schema and the data.

## Example

*Dune* by Frank Herbert, published on 1965-08-01, being read.

| Object | Its type | Notes |
|---|---|---|
| *Dune* | `#books` | |
| *Frank Herbert* | `#people` | |
| *authorship* | `#relation-class` | places: 0 *Author*, 1 *Books* |
| *Author* | `#property` | place 0 of *authorship*, expected type `#people` |
| *Books* | `#property` | place 1 of *authorship*, expected type `#books` |
| ⟨*Frank Herbert*, *Dune*⟩ | *authorship* | a relation |
| *publication* | `#relation-class` | places: 0 *Published*, 1 *Published works* |
| 1965-08-01 | `#date` | ID `date:1965-08-01` |
| ⟨1965-08-01, *Dune*⟩ | *publication* | a relation |
| *reading status* | `#relation-class` | places: 0 *Reading status*, 1 *Items* |
| *Reading* | `#reading-status` | what was an option of a `select` |
| ⟨*Reading*, *Dune*⟩ | *reading status* | a relation |

`#books` has the fields *Author*, *Published* and *Reading status*, in that order. On *Dune*'s page, *Author* lists *Frank Herbert*. On *Frank Herbert*'s page, *Books* lists *Dune*, if `#people` has *Books* among its fields.

*Dune*'s page, and the objects it is built from:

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

No field is stored on *Dune* itself. Each value is a relation between *Dune* and another object, and the page reads it from there.

## Terms

**Object.** An object is anything in the Knowledge Lake: a book, a person, a type, a relation class, a property, a relation, a number, a date or a text value. Two objects are the same object exactly when they have the same ID.

- Every object has one or more types, kept in order. These are its direct types: through the supertypes of `#books`, *Dune* is also an element of `#resources`, `#thing` and `#object`. An object always keeps at least one type.
- *For now*, the web app shows an object's types but doesn't offer adding a second one. Changing the type on an object's page replaces it. Reordering an object's types will come later.
- The type says what sort of thing an object is. There is no separate kind: an object is a type, a relation class, a property, a relation, a text, a number or a date because one of its types is `#type`, `#relation-class`, `#property`, a relation class, `#text`, `#number` or `#date`. An object has at most one of these types.
- Every object has a name, except relations and text objects. A name is trimmed. The names of types, relation classes and properties can't be empty. The name of any other object can be empty: a new object starts unnamed and shows "Untitled".
- Any object with a name can be renamed, except the system objects.
- Any object can be moved to the trash and restored, except the system objects, numbers and dates.
- Relations are left out of lists of objects by default.

**Type.** A type is an object that is a class of objects, shown as a tag such as `#books`. The type of a type is `#type`. Two types with the same elements stay two types if their IDs differ.

- `#object` is the root type. Every object is an element of `#object`.
- `#thing` is the type of individual objects, such as books and people. It is a subtype of `#object`. Types, relation classes, properties, relations, and text, number and date objects aren't elements of `#thing`.
- Every type except `#object` has exactly one direct supertype, the type it sits directly under. Its supertypes are its direct supertype, that type's direct supertype, and so on up to `#object`. A type is a subtype of each of its supertypes. *Example:* `#books` has the direct supertype `#resources`, and its supertypes are `#resources`, `#thing` and `#object`.
- A type created at the top level has the direct supertype `#thing`.
- A type's supertype is not its type: `#books` has the type `#type` and the direct supertype `#resources`.
- Every element of a subtype is also an element of each of its supertypes.
- Type names can repeat. A repeated name gets a dim warning, and nothing is refused because of it.
- A type's direct supertype can change. A change that would put a type under itself or under one of its subtypes is refused.
- A new object starts with the type `#thing`. Types can be added to it and removed from it: `#thing` or any type under it, in any direction.
- Adding or removing a type writes no values and removes none. A field that has values and that no remaining type records becomes an extra field. An empty field that nothing records any more disappears.
- A type gives its elements no default values. Creating an object or adding a type fills in no field. Default values aren't planned yet.
- Only individual objects gain or lose types. Types, relation classes, properties, relations, and text, number and date objects keep their type for good.

**Relation class.** A relation class is a type whose elements are relations, for example *authorship*. Its type is `#relation-class` and its direct supertype is `#relation`.

- A relation class follows the naming rules for types: its name can't start with `#` and has at most 100 characters.
- A relation class has exactly two places, 0 and 1, and each place has its own property.
- Both properties are created together with the relation class, so a relation class never exists with only one property. Which property belongs to which place never changes.
- Every relation class is many-to-many, with no limit on how many relations an object has.
- The tables keep one row per place of a relation, so relation classes with three or more places can be added later without changing how relations are stored.

**Relation.** A relation is an object that connects two objects, one in each place of its relation class. *Example:* ⟨*Frank Herbert*, *Dune*⟩ in *authorship*. Its type is its relation class.

- The two objects of a relation never change. Linking other objects is a new relation.
- A relation's identity includes its relation class: the same two objects in two relation classes are two relations. BORO differs here. There, a tuple is the same tuple whenever the same objects stand in the same places, and one tuple can belong to several tuple classes.
- Removing a value moves its relation to the trash. Restoring the relation brings the value back where it was in the order.
- A removed value disappears from both properties of the relation, because both show the same relation. Removing *Frank Herbert* from *Dune*'s *Author* also removes *Dune* from *Frank Herbert*'s *Books*.
- Removing a value doesn't change the properties themselves. What happens to the field is under **Field**.
- A relation's ID is computed from its relation class and its two objects. The same link made on two offline devices is then one relation and not a duplicate value, and linking a pair again restores the relation from the trash. This follows teloi, where stating a membership twice is the same membership.
- The ID is a UUIDv5 (RFC 9562), computed under one fixed Knowledge OS namespace from the relation class's ID, the ID of the object in place 0 and the ID of the object in place 1, in that order, encoded as a JSON array. The same three IDs always give the same UUID, on every device. A relation's ID has the same 36-character form as other UUIDs, even when one of its objects is itself a relation.

**Property.** A property is an object that names one place of a relation class. It is the field that lists, on an object in the other place, the objects related to it in this place. *Example:* *Author* is place 0 of *authorship*. On *Dune*, which is in place 1, *Author* lists *Frank Herbert*.

- A property's type is `#property`. It belongs to one relation class and one place, for good.
- The other property of the same relation class is its partner: *Books* is *Author*'s partner.
- A property's expected types say which objects usually sit in its place: elements of an expected type or of its subtypes. When you link a value, the picker offers these first. *Author* expects `#people`.
- Expected types are an expectation, not a rule. A link to an object of any other type is allowed, and no link, type change or schema change is refused because of them. A property without expected types offers every object.
- Expected types are relations of the system relation class *expected types*, so they are edited like any other value, on the property's page. *Example:* ⟨`#people`, *Author*⟩ in *expected types*.
- Unlike expected types, two system rules are hard and refuse a relation that breaks them: the object in place 0 of a *fields* relation must be a property, and the object in place 0 of an *expected types* relation must be a type.
- Property names can repeat. A repeated name gets a dim warning, and nothing is refused because of it.
- A property goes to the trash and comes back together with its relation class and its partner. Before trashing a property, the app warns that the whole relation class goes with it.

**Field.** A field is a property as it shows on one object: the object's relations of that property's relation class, seen from the object's side. *Example:* *Dune*'s field *Author* shows *Frank Herbert*. A field is a role, like a property, not a separate thing. When the system needs to write a field down, it uses a relation of the system relation class *fields*, its record.

- An object has the field *P* whenever at least one relation that isn't in the trash has the object in the place opposite *P*. No record is needed for that.
- A record ⟨*P*, `#books`⟩ in *fields* gives every book the field *P*, even when it's empty, at the position of that record among `#books`'s records. *Example:* ⟨*Author*, `#books`⟩ in *fields*. A type's records are set and reordered on the type's page, as in Tana.
- A type shows the fields recorded on its supertypes first, from `#object` down, then its own. A property shows once even when several types up the tree record it.
- An object with several types shows the fields of each type in the order of its types. A property shows once, where it first appears.
- Removing a record from a type never removes values. An object keeps its relations, and fields its type no longer records become extra fields.

**Extra field.** An extra field of an object is a field that the object's type has no record for. *Example:* *Dune* has a *Rating*, and `#books` has no record for *Rating*.

- Extra fields show after the type's fields, below a thin line. On an object's page, only extra fields can be reordered. A type's fields are reordered on the type's page.
- A record ⟨*P*, *Dune*⟩ in *fields*, on the object itself, is stored only when an extra field needs something its values can't give it:
  1. You add the field *P* to *Dune* before it has a value. The record makes the field show while empty.
  2. You move an extra field. Every extra field of *Dune* without a record first gets one at its current position, then the move is a `v1.RelationMoved` on the moved field's record.
  3. You remove the last value of an extra field. The record is stored at the field's current position, so the field stays, empty. Unrecorded extra fields above it get records too, so it doesn't jump ahead of them. This applies to the object whose page you remove the value on. On the other object of the relation, the field goes if that was its last value and it has no record.
- Nothing is recorded when a value is added to a field the type records. ⟨*Author*, `#books`⟩ already places *Dune*'s *Author*.
- A record on an individual object only places a field. It doesn't show as a value of a *Fields* field on that object's page. A type's records do show as values of *Fields* on the type's page, because that's where they're edited.
- Trashing a record doesn't remove a field that still has values, because the values alone keep it on the object. To remove an extra field, you remove its values, then its record. *For now*, the web app doesn't offer removing an extra field.
- Extra fields with a record come first, in the order of their records. Extra fields without a record follow, in the order of the earliest relation ever created between the object and the property, trashed relations included. A tie goes to the lower property ID. An extra field created offline can move once, when its device syncs and its events get their final place in the history; after that its position is the same on every device.

**Value.** A value is a role an object plays: an object is a value of a field when a relation links it to the object that shows the field. *Frank Herbert* is a value of *Dune*'s *Author*. Seen from his own page, *Dune* is a value of his *Books*. Being a value isn't a type, and any object can play this role.

**Text, number and date.** Three system types, `#text`, `#number` and `#date`, hold objects that exist only to be values.

- A number is an element of `#number`. Its ID is computed from its value, `number:` followed by the number in its shortest exact decimal form, for example `number:0.1` or `number:-3`. Two devices that create the same number create the same object.
- A date is an element of `#date`, a calendar day with no time. Its ID is `date:` followed by `YYYY-MM-DD`.
- A number's or date's name is its value, in the same form as in its ID: `0.1`, `1965-08-01`. Its page shows that name.
- A number's or date's value never changes. It can't be renamed or moved to the trash. To change a value, link another number or date.
- A text object is an unnamed element of `#text` with a body. Each text object gets its own ID, even when its body is the same as another's. If two books have the subtitle "A novel", these are two text objects, and editing one doesn't change the other.

**Body.** A body is the Markdown text of an individual object or a text object.

- Each body is its own Automerge document, found by its object's ID, and kept outside the events. When two devices edit the same body offline, both edits are kept and merged.
- *For now*, a body is plain Markdown. A link to `/objects/<id>` points to an object. A richer format that holds objects inside the text may replace Markdown later, by converting each body.

**Value order.** The values of a property keep the order you give them.

- Each relation holds two order keys, one per place: where it stands among the values on the object in the other place. Keys are fractional index strings, so a value moves without renumbering the others.
- A new value goes at the end.

**Trash.** Being in the trash is a mark on an object, not a place and not a type. An object is in the trash from the moment it is moved there until it is restored. The trash page lists every object with the mark.

- Nothing is deleted for good. Anything in the trash can be restored.
- Lists of objects leave out objects in the trash.
- Moving an object to the trash leaves its relations in place. Wherever the object is a value, reads show it marked as in the trash.
- Linking to an object in the trash is refused. The refusal says the object is in the trash, and the web app offers to restore it. A link made on another device before it saw the trashing still applies, and reads show that value marked as in the trash.
- Trashing a relation class also trashes both of its properties. Its properties stop showing as fields, and its relations stop showing as values. Restoring the relation class brings all of it back.

## System objects

These objects exist on every device with the same fixed IDs. They can't be renamed or moved to the trash.

```
#object                  every object
├── #thing               individual objects; the types you create go under it
├── #type                every type
│   └── #relation-class  every relation class
├── #relation            every relation; the direct supertype of every relation class
├── #property            every property
├── #text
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
| `#text` | `#type` | `#object` | text values |
| `#number` | `#type` | `#object` | numbers |
| `#date` | `#type` | `#object` | dates |
| *fields* | `#relation-class` | `#relation` | place 0 *Fields* expects `#property`; place 1 *Field of* expects `#type` |
| *expected types* | `#relation-class` | `#relation` | place 0 *Expected types* expects `#type`; place 1 *Expected in* expects `#property` |
| *Fields* | `#property` | | place 0 of *fields* |
| *Field of* | `#property` | | place 1 of *fields* |
| *Expected types* | `#property` | | place 0 of *expected types* |
| *Expected in* | `#property` | | place 1 of *expected types* |

`#type` has the fields *Fields* and *Expected in*. `#property` has the fields *Field of* and *Expected types*.

The expected types and fields listed above are themselves relations: four relations of *expected types* and four of *fields*. Every device creates them together with the system objects. Their IDs are computed like any relation's, so all devices make the same ones.

## What goes away

- `select` and options as a separate kind. A reading status becomes an ordinary relation class whose property expects a type such as `#reading-status`, with the objects *To read*, *Reading* and *Read*.
- Value kinds. What a value is depends on its type: `#text`, `#number`, `#date` or any other.
- Cardinality. Every relation class is many-to-many.
- Target types. They become expected types, which guide the picker and refuse nothing.
- Attaching, detaching and reordering properties as separate operations. A type's field records are values of *Fields*, edited like any value.

## Open questions

- One name per object, or several.
- How page defaults such as "hidden by default" are stored. In BORO terms the field relation ⟨*Author*, `#books`⟩ would also belong to a second class, "fields hidden by default". That needs relations to gain a type, which only individual objects can do today. Without it, a second relation with the same two objects in a relation class *hidden by default* does the same job.
- Types that decide which fields are visible. *For now*, every field shows; nothing is hidden.

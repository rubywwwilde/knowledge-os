# Events

The terms used here are defined in [model.md](model.md).

Rules marked *Proposed* aren't approved by Ruby yet. Everything else follows decisions she has made.

## How the history works

Knowledge OS keeps its data in LiveStore. Every change is an event. Each device keeps the whole list of events and builds its SQLite tables from it, one materializer per event. The list of events is the truth, and the tables can be rebuilt from it at any time.

For now the whole Lake is one store, with one history. Its ID is the first space's ID, so that later each space can be a store of its own.

Devices exchange events through a sync server. The server puts all events in one order, the order in which they reach it. It refuses, as a different history, a device whose position is past the server's last event. A device that made changes offline first pulls the events it missed, then replays its own on top of them, then pushes. LiveStore has no conflict handling of its own, so Knowledge OS adds its own rule: when two events change the same thing, the one made later wins, judged by a hybrid logical clock (see "The clock" below), not by the order in which events reach the server.

A materializer can't refuse an event. The rules that need to look at the data run on the device before the event is committed, and a refused operation commits nothing. A rule checked on one device can still be broken by an event from another device. The section "What a merge can break" lists these cases.

## Rules for every event

- An event's name has a version, such as `v1.ObjectCreated`. Its shape never changes under that name. A new shape is a new version, and the old one keeps being understood, so old histories still replay.
- Adding an optional field to an event is not a new shape, and neither is adding a member to a union: newer code reads every older event. A device that runs older code ignores a new optional field. It can't decode an event that uses a new member of a union, and LiveStore stops a store that can't decode an event, so the code for a new member has to reach every device before the first event that uses it. The sync server refuses a push with an event it can't decode or whose name it doesn't know, and stores nothing of that batch: the server's own copy would stop at the first and pass over the second. The page stops syncing and keeps its changes, and sends them when a version that knows them runs. *Example:* `operation` and `run` below were added to every event without new versions.
- Adding a table or a column changes LiveStore's schema hash. The first time new code opens a store, LiveStore logs "Schema hash mismatch" and rebuilds the tables from the history. That is expected and harmless.
- Events state facts in the model's terms. They don't name screens or buttons. One operation can commit several events at once, and LiveStore applies them together.
- New IDs are UUIDv7, made on the device. Relations, numbers, dates and system objects have IDs computed from what they are, so every device makes the same ones. A relation's ID is a UUIDv5 of its class and its two objects.
- An event that creates an object that already exists makes no second object. That is how two devices that create the same number, or both create the system objects, end up with one object. If the two creations differ, for example in a relation's order keys, the later one by the clock wins, field by field, like any other change.
- Every event carries `at`, the hybrid logical clock timestamp of the moment it was made on its device.
- Every event carries `channel`, `ui` for the web app, `mcp` for an agent or `folder` for the server's folder watch, and `client`, the name of the agent's access key or, without one, the MCP client's name as the client reports it, or nothing for `ui` and `folder`. The system objects created at startup carry the channel `system`. LiveStore records only which device and session committed an event, so these say who made the change.
- An event can carry `operation`, the ID shared by every event of one operation. One operation is one commit (see "Operations and the events they commit" below), and each commit gets a new UUIDv7. *Example:* replacing a value commits a link and a trash; both carry one `operation`, so the history can show them as one replacement.
- An event can carry `run`, a string supplied by the caller. The folder channel shares one ID across a pass. A protected keyed UI upload on the server carries `kwiz-upload:1:<key hash>:<request hash>` on the same commit as its version. Each hash is SHA-256 of a UTF-8 JSON array. The first array holds setup ID, workspace ID and key. The second holds the exact decoded name, modification milliseconds, action, file ID, base sequence as a decimal string, expected content ID, received size and actual content ID, with null for omitted fields. No raw key is stored.
- `operation` and `run` are left out when empty, never set to nothing. Events made before they existed don't have them, and neither do the system objects' events, which every device stamps alike.
- Every event carries `person`, the ID of the person who made the change. An agent acting for a person records that person. Until people have accounts of their own, every operation acts on the owner's behalf, whoever's access key it comes with (see Owner in [model.md](model.md)), so every change carries the owner's ID, `person:owner`. The system objects carry no person.

## The clock

A hybrid logical clock timestamp is the device's time in milliseconds, a counter and the device's ID. A device's timestamps never go backwards: if its clock reads earlier than the last timestamp it made or received, it keeps that timestamp's time and raises the counter. Timestamps compare by time, then counter, then device ID, so two timestamps are never equal.

- Every value that an event can change keeps the timestamp of its last change: an object's name, a type's direct supertype, an object's trash mark, each order key, whether an object has a given type, a text's words, a file's current version, its folder and path, and when it last went from the folder.
- A materializer applies a change only if its timestamp is later than the stored one, and otherwise skips it. Every device then ends up with the same tables, whatever order the events arrived in.
- The comparison happens inside the SQL statement the materializer returns, so a materializer returns the same statements for the same event, whatever the tables hold. No statement uses the event's position in the history either. When a device that made changes offline syncs, LiveStore applies its events a second time, after the ones it pulled, and outside production it stops the store if the statements came out different.
- *Example:* a laptop renames *Dune* offline in the morning, and a phone renames it in the evening. The laptop's event reaches the server last, but its timestamp is earlier, so the phone's name stays.
- *Example:* a phone whose clock runs a year ahead renames *Dune*, and the rename reaches the laptop. The laptop's next rename is stamped later than the phone's, so it wins, also when the laptop restarted in between. The laptop knows the phone's timestamp from one row, `clock`, the latest timestamp of any event it has applied. Every materializer raises that row to its event's timestamp when that is later, in a statement that uses nothing but that timestamp, so the rule above holds for it too. The clock reads the row before it stamps an event.
- Every event a device applies counts, its own and every other device's, also one that changes nothing else, such as a change to an object the device doesn't have. The row is in the tables, so it is there after a restart, and it is rebuilt with them from the history. It only ever rises. LiveStore sometimes undoes a device's event to apply it again after others, for example a change made while pulled events were being applied, and that undo puts back what each row held before the event. It leaves this row alone, because the table has no primary key (`packages/lake/src/Schema.ts`, `clock`).
- The clock used to read the latest of every timestamp column instead, before every commit. That took longer with every row: with 10,000 files a change took over four times as long as in an empty Lake ([architecture.md](architecture.md#the-speed-of-a-change)).
- A device whose clock runs ahead can win changes it shouldn't. Nothing guards against that for now. Its timestamp also stays in every other device's `clock` row, whatever its event was about, until their own clocks pass it: every change they make before then is stamped with that time and a higher counter.
- LiveStore records no time for an event, so this clock is Knowledge OS's own code.

## The twelve events

| Event | Payload | What it does |
|---|---|---|
| `v1.ObjectCreated` | depends on what is created, see below | creates an object with its type and its name |
| `v1.ObjectRenamed` | `id`, `name` | sets an object's name |
| `v1.ObjectTypeAdded` | `id`, `typeId`, `order` | adds a type to an object, at a position among its types |
| `v1.ObjectTypeRemoved` | `id`, `typeId` | removes a type from an object |
| `v1.TypeSupertypeChanged` | `id`, `supertypeId` | moves a type under another type |
| `v1.ObjectTrashed` | `id` | moves an object to the trash |
| `v1.ObjectRestored` | `id` | brings an object back from the trash |
| `v1.RelationMoved` | `id`, `place`, `order` | moves a value within a property's values |
| `v1.TextSet` | `id`, `text` | sets a text's words |
| `v1.FileVersionStarted` | `id`, `contentId`, `size`, `modifiedAt` | starts a version of a file |
| `v1.FilePlacementStarted` | `id`, `folderId`, `path` | starts a placement of a file: says which watched folder it is in, and where in it |
| `v1.FileGone` | `id` | marks a file as gone from its folder, which ends its placement |

### `v1.ObjectCreated`

One event creates an object together with its type and name, so no replay of the history ever passes through an object without them. *Proposed:* the payload has five shapes.

```ts
// An object of an ordinary type, `#thing`, `#text`, `#file` and `#folder`
// included. A text's name is empty unless one is given; `v1.TextSet` in the
// same commit gives it its words. A file's version comes in the same commit
// too, in `v1.FileVersionStarted`.
{ id, typeId, name }

// A type. typeId is `#type`.
{ id, typeId, name, supertypeId }

// A relation class with its two properties. typeId is `#relation-class`.
// The event creates three objects: the relation class and both properties.
{ id, typeId, name, places: [
    { propertyId, name },   // place 0
    { propertyId, name },   // place 1
] }

// A relation. typeId is its relation class.
// order[i] is the order key of objects[i] among the values on objects[1 - i].
{ id, typeId, objects: [objectId, objectId], order: [key, key] }

// A number or a date. typeId is `#number` or `#date`.
// Its value is also its name.
{ id, typeId, value }
```

Checked before commit: the type exists and isn't in the trash; the name follows the naming rules; a type's direct supertype exists and isn't in the trash; a relation's objects exist and aren't in the trash; place 0 of a *fields* relation holds a property, and place 0 of an *expected types* relation holds a type; a number's or date's ID matches its value.

In the last shape `typeId` is one of exactly two types, so a new kind of value is a new member of a union (see "Rules for every event"): its code has to reach every device before the first event that carries it. *For now* nothing needs one: the content of a file has an ID computed from its bytes, but it is not an object (see Content in [model.md](model.md)), so no event creates it.

### `v1.ObjectRenamed`

Sets the name of an object that has one. Checked before commit: the object exists, has a name, isn't a system object and isn't in the trash; the name follows the naming rules. Renaming to the current name commits nothing.

### `v1.ObjectTypeAdded` and `v1.ObjectTypeRemoved`

Add a type to an object and remove one. `order` is a fractional index key among the object's types; a new type goes at the end. Modelled on teloi's `v1.TypeAddedToNode` and `v1.TypeRemovedFromNode`. Checked before commit: the type exists, isn't in the trash, and is `#thing`, `#text` or a type people made under either; the object is an element of `#thing`; `#text` or a type under it goes only to a text; a text keeps `#text`, and its format changes only by setting another format as its type; a removal doesn't leave the object without a type. Adding a type the object has, or removing one it doesn't have, commits nothing. Reordering an object's types will need its own event later.

### `v1.TypeSupertypeChanged`

Moves a type under another type. Checked before commit: both types exist; the new direct supertype isn't the type itself or one of its subtypes; the type isn't a system type or a relation class.

A system type whose direct supertype changed in a later version is moved by every device when it boots, until its own tables have the move. So far that is `#text`, which moved from `#object` to `#document` when texts became documents. The move carries the same stamp on every device, time 0 with counter 1: later than the system objects' creation, so a creation under the old supertype arriving from an older device loses to it, and earlier than any change a person makes.

### `v1.ObjectTrashed` and `v1.ObjectRestored`

Move an object to the trash and back. Removing a value is trashing its relation. Checked before commit: the object isn't a system object, a number or a date. Trashing something already in the trash, or restoring something that isn't, commits nothing.

### `v1.TextSet`

Sets a text's words, exactly as given. A new text gets its words from it in the same commit as its creation and its format, `ObjectCreated` with type `#text` and `ObjectTypeAdded` with the format; a change of words later is one more `TextSet`. Checked before commit: the object is a text and isn't in the trash; the words follow the rules for a text (see Text in [model.md](model.md)). The same words commit nothing. The payload checks only its shape, so the rules can change without a new version.

A device that runs code from before `v1.TextSet` doesn't know it. LiveStore 0.5 skips an event it has no definition for, with a warning, and goes on (its default for unknown events, read in its source), so such a device, in practice a browser tab left open across an update, shows a new text without its words until it loads the new code. Then LiveStore rebuilds its tables from the history, `TextSet` included. This is about an older page. A server that doesn't know the event refuses it.

### `v1.FileVersionStarted`, `v1.FilePlacementStarted` and `v1.FileGone`

A file is cut into stretches in two independent ways: its versions, during each of which its bytes don't change, and its placements, during each of which it is in one folder at one path (see File in [model.md](model.md)). Each kind of stretch has the event that starts it. A new file is `ObjectCreated` with type `#file` and `FileVersionStarted` in one commit, with `FilePlacementStarted` too when the file is in a watched folder. The folder is an object the folder watch made before, `ObjectCreated` with type `#folder` (see Folder in [model.md](model.md)); no event of its own makes a folder.

- `FileVersionStarted` carries the whole version: `contentId` is `sha256:` and the SHA-256 of the bytes in lowercase hex, `size` the number of bytes, `modifiedAt` the file's modification time when the version was first seen, in UTC to the second, such as `2026-11-08T14:03:12Z`. The bytes themselves are not in the event: they are in the blob store on the server. Only other bytes start a version. A file's media type is not in the event, or anywhere in the history: it follows the file's name, and each device works it out from the path with the code it runs.
- `FilePlacementStarted` carries the folder's ID and the path, relative to that folder, exactly as the file system gives it. The folder is in the event because a path alone names no file: two folders can each have a `notes/a.md`. Where the folder is on the server's disk is in no event: that is true on one machine only. The event is committed when the file is first seen, when it moves or is renamed, and when it comes back after it was gone.
- `FileGone` carries nothing but the file. It ends the file's placement; the folder and the path stay, as where the file was last seen.

Checked before commit: the object is a file; the version and the path follow the rules for a file; the folder exists and is a folder; no other file is at the path in that folder; a file that is gone gets no version. The same bytes, the same folder and path, or going when already gone commits nothing. The payloads check only their shape, so the rules can change without a new version.

The current version is the one whose event is latest by the clock, and so is the current placement. A file is gone when its latest `FileGone` is later than its latest `FilePlacementStarted`. So two timestamps are kept for where the file is, one for each event: the folder and the path come from the latest placement whether or not a going followed it.

`modifiedAt` is the file's modification time as the file system reported it when the version was first seen. It is usually when the bytes changed in the folder; a program can set it, so it can be earlier than the `modifiedAt` of the version before. The event's `at` is when the Lake learned of the version, and it is `at` that orders a file's versions. The two differ whenever the server was stopped, or the file is older than the watch.

A device that runs code from before these events skips them, as it skips `v1.TextSet` (above): it shows a file as an object with its name and without its version or path until it loads the new code.

### `v1.RelationMoved`

Gives a relation a new order key on one side. `place` is 0 or 1, and `order` is the new key for `objects[place]` among the values on the other object. Two devices can make the same key for different values; the relation's ID then breaks the tie, so every device shows the same order.

This is the one event that comes from neither of teloi's event sets. Teloi sets a value's position only when it creates the value. A relation's ID is computed from its class and its two objects, so a relation can't be created again with a new position: creating it again restores the old relation with its old position. Moving a value therefore needs its own event.

## Operations and the events they commit

The operations are in `packages/lake/src/operations/`, one file each, named here as the code names them. The web app's screen commands and the MCP tools call them ([architecture.md](architecture.md)). Each checks its rules, then commits all its events in one commit, or refuses and commits nothing. All the events of that commit carry the same `operation`.

"Link" below means: if the relation's computed ID is in the trash, `ObjectRestored` on it; if the relation doesn't exist, `ObjectCreated` for it; if it exists and isn't in the trash, nothing.

| Operation | Events |
|---|---|
| `Objects.create`: create an object | `ObjectCreated` with its type, `#thing` by default, and its name, empty by default. With `#text` or a type under it, a text: `ObjectCreated` with type `#text` and its name, `ObjectTypeAdded` with the format named, `TextSet` with empty words, and `ObjectTypeAdded` with the type, unless it is `#text` itself |
| `Objects.rename`: name or rename anything | `ObjectRenamed` |
| `Objects.setType`: replace an object's types with one (the web app, for now) | `ObjectTypeAdded` for the new type, then `ObjectTypeRemoved` for each other; a text keeps `#text` and its format. With a format, on a text: `ObjectTypeAdded` for the new format, then `ObjectTypeRemoved` for the old one |
| `Objects.addType`, `Objects.removeType` | `ObjectTypeAdded` or `ObjectTypeRemoved` |
| `Types.create` | `ObjectCreated` with type `#type` |
| `Types.move` | `TypeSupertypeChanged` |
| `RelationClasses.create` | `ObjectCreated` with both places, then a link of *expected types* per expected type |
| `Properties.create`: create a property on a type or an object | as `RelationClasses.create`, for the property and its partner "*name* of", then a link of *fields* between the property and the type or object |
| `Properties.record`: add a property that exists to a type, or an empty extra property to an object | a link of *fields* |
| `Relations.move` on a *fields* relation: reorder a type's properties | `RelationMoved` |
| `Values.remove` on a *fields* relation: remove a property from a type | `ObjectTrashed` on the relation |
| `Properties.moveExtra`: reorder an object's extra properties | a link of *fields* for each extra property of the object without one, at its current position, then `RelationMoved` on the moved property's record |
| `Properties.setExpectedType`: give a property one expected type, or none | for a new type, `ObjectCreated` with type `#type` under `#thing`; a link of *expected types*; `ObjectTrashed` on the property's other *expected types* relations |
| `Values.add` | for a new object, named as given and of the property's expected type, the events of `Objects.create`, a text's included when that type is `#text` or under it; `ObjectCreated` for a number or date that doesn't exist yet; for a new text, `ObjectCreated` with type `#text`, `ObjectTypeAdded` with its format and `TextSet`; then a link |
| `Texts.set`: change a text's words | `TextSet` |
| `Folders.record`: record a folder the server watches | `ObjectCreated` with type `#folder` and its name. Every call makes another folder: the Lake doesn't know where a folder is on the disk, so the caller remembers which object stands for which |
| `Files.record`: record a file the Lake doesn't have | `ObjectCreated` with type `#file` and its name, the last name in its path by default; `FileVersionStarted`; `FilePlacementStarted`, unless the file is in no folder. Nothing when the folder has a file at this path with the same content |
| `Files.newVersion`: the file's bytes changed | `FileVersionStarted`. Nothing for the bytes it has, whatever their modification time |
| `Files.newPlacement`: the file moved, was renamed, or came back | `FilePlacementStarted`; then `ObjectRenamed` with the last name in the new path, when the object still had the name its old path gave it. Nothing for the folder and path it has |
| `Files.markGone`: the file is no longer in the folder | `FileGone`. Nothing when it is gone already |
| `Values.number`, `Values.date` | `ObjectCreated` for the number or date, if it doesn't exist yet |
| `Relations.link` | a link |
| `Relations.move`: reorder values | `RelationMoved` |
| `Values.remove` | `ObjectTrashed` on the relation; if it was the last value of an extra property without a record, first a link of *fields* at the property's current position |
| `Values.replace`: replace one value, keeping its place | as `Values.add`, but the link gives the new relation, on the value's side, a key just after the old relation's, in `ObjectCreated` for a new relation or `RelationMoved` for one that exists or is restored; then `ObjectTrashed` on the old relation. Nothing for the same value |
| `Objects.trash`, `Objects.restore`: trash or restore anything | `ObjectTrashed` or `ObjectRestored` |

## Where teloi's events went

The events above are built from teloi's two event sets, the four additions Ruby named (rename, trash, subtypes and changing types) and `v1.RelationMoved` for reordering values.

| Teloi event | In Knowledge OS |
|---|---|
| server `v1.ObjectCreated` | `v1.ObjectCreated`: one event for the object and its name; a relation's objects are part of it, as a tuple's places are |
| server `v2.SignCreated` | not used while an object has one name, see open questions |
| server `v1.ElementAdded` | the `typeId` in `ObjectCreated`, then `ObjectTypeAdded` |
| web `v1.TupleTypeRoleAdded` | the two places in the `ObjectCreated` of a relation class |
| web `v1.TupleTypeRoleUpdated` | `ObjectRenamed` on the property; `required` is dropped |
| web `v1.TupleTypeRoleAllowedTypeAdded` | a relation of *expected types* |
| web `v1.TupleCreated` | `ObjectCreated` for a relation, with its order keys |
| web `v1.TupleDeleted` | `ObjectTrashed` |
| web `v1.TypeAddedToNode`, `v1.TypeRemovedFromNode` | `v1.ObjectTypeAdded` and `v1.ObjectTypeRemoved` |
| web `v1.NodeCreated`, `NodeMoved`, `NodesReordered`, `NodeDeleted` | not used; they build teloi's outline, which Knowledge OS doesn't have |

## Tables built from the events

| Table | One row per | Columns |
|---|---|---|
| `objects` | object | `id`, `name`, `supertype_id` (types only), `trashed`, `created_at`; a number's or date's value is its name |
| `object_types` | object and one of its types | `object_id`, `type_id`, `order`, `removed`; a removed type keeps its row, so an older add arriving later doesn't bring it back |
| `places` | property | `property_id`, `relation_class_id`, `place` |
| `relation_ends` | end of a relation | `relation_id`, `place`, `object_id`, `order` |
| `texts` | text | `id`, `text`: its words now |
| `files` | file | `id`; its current version: `content_id`, `size`, `modified_at`; where it is: `folder_id` and `path`, the folder and the path of its latest placement, both empty for a file that was never in a folder, and `gone`, set when that placement has ended |
| `clock` | device: the table has one row, and no primary key | `id`, always 0; `latest`, the latest timestamp of any event the device has applied (see "The clock") |

`created_at` is the timestamp of the object's earliest creation event, so lists keep creation order, the same on every device. Next to each value listed under "The clock", a table keeps the timestamp of its last change.

## What a merge can break

Each of these passes the checks on its own device and breaks a rule once both devices' events are in one history. Materializers apply the events anyway, because a failing materializer stops the store. Reads have to show the result sensibly.

- Two type moves made offline put each type under the other, which makes a loop.
- One device links to an object that the other device moved to the trash. Reads show the value marked as in the trash.
- Two devices link the same two objects through the same relation class. The relation's ID is computed from its class and its two objects, so this is one relation, not a repeated value.
- An object has two types, and each device removes a different one. Together the removals would leave no type. Both removals are stored, and reads keep the type that was removed last by the clock, so the object still shows one type. Adding a type to it on a device brings that kept type back in the same commit.
- Two files end at one path in one folder. *For now* only the server's folder watch commits file events, so this needs two servers on one history. The folder watch's next pass keeps the one with the smaller ID at the path and marks the other as gone.
- One device moves an empty type under `#text`, and the other gives that type to an object that isn't a text, such as a book. The book then has a type that is only for texts. It is still no text: an object is a text only when `#text` itself is one of its types, so reads show the book with that type and without words.

## Open questions

- One name per object, or several. Several names would bring back teloi's `v2.SignCreated`.
- How reads show each case under "What a merge can break", and whether some should be repaired by new events.
- Whether the history starts empty. The current database holds no real data, so nothing needs to carry over.
- Every rule marked *Proposed*.

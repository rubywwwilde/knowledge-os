# Ontology

This document answers one question: what kind of thing is each thing Knowledge OS deals with, in the foundational ontology we build on? [model.md](model.md) says what each word means and what the system does. This document says what category each thing falls in, when two of them are the same, and how they relate, so that new parts of the product are modelled the same way as the existing ones.

Parts marked *Proposed* are not decided yet; the decisions they wait on are listed at the end.

## Layers

The ontology is built in three layers. Each layer uses the words of the one below it.

1. **BORO**, Chris Partridge's four-dimensional ontology, is the base. It supplies the categories and the only four relations we use.
2. **The systems approach**: Levenchuk's School of Systems Management (ШСМ) and its First Principles Framework (FPF), ISO 15926-2, and the UK Government's Information Exchange Standard (IES). Knowledge OS aims to stay compatible with the systems approach wherever it can.
3. **Our own parts**: files, the processing of files, names, spaces and installations.

A concept becomes a system type in the Lake only when the product's behaviour depends on it. The versions of a file and the jobs that process files are system types, because the product records and shows them. A concept the product doesn't act on, such as a reading of a book or a person's role in a project, stays in this document as the reading of what the Lake holds, and people model it with types of their own.

## Levels of description

The systems approach separates three levels in any description, such as a type's table in the Lake:

| Level | What it is | In the Lake |
|---|---|---|
| Model | the things described, and what is recorded about them | the rows of `#books`' table: *Dune*, with *Frank Herbert* under *Author* |
| Meta-model | the types that say what matters to record | the table's type, `#books`, and its columns: *Author*, which expects `#people`, and *Published*, which expects `#date` |
| Meta-meta-model | the general types a meta-model is built from | functional object, state, work, sign: the categories in this document |

Two rules follow from it (Levenchuk, course R6, section "Системная модель, мета-модель, мета-мета-модель", and course R3, section "Онтологические уровни"):

- **General types stay out of the headers.** People name their own types, such as `#readings`, never `#state` or `#work`. A table whose headers name general types instead of the things meant, "equipment" where "bread slicer" is meant, invites errors. This document is where the general types live.
- **Built-in types are ontology every user adopts.** A program brings its own ontology, and its users have to take on that ontology's language, at a cost that is easy to underestimate. This is why the rule under Layers keeps system types to what the product acts on.

## How a part is modelled

Every new part goes through the same steps, in this order:

1. **Purpose.** Write down the questions the model has to answer. Without them there is no way to decide where a thing starts and ends.
2. **Precision.** Say how finely time is known, such as to the second or to the day. Anything shorter isn't in the model.
3. **Referent.** For each word, say what it means here. One word can point to several things: "file" can mean the bytes, the name or the document.
4. **Category.** Decide whether the thing is an individual, a class or a tuple, with BORO's identity test (below).
5. **Boundaries or membership.** For an individual, where it starts, where it ends and what belongs to it. For a class, what makes something a member. This is the real modelling decision, and it is made for the purpose in step 1.
6. **Relations.** Write every link as one of the four relations. A link that can't be written that way isn't understood yet.
7. **Recognition.** Separately, say how we tell the thing from what we observe. Recognition rules are not what the thing is.
8. **Check on a time axis.** Draw the individuals as bands along time before trusting the table.

## Foundational categories

Everything falls in exactly one of three categories. BORO decides which by asking when two such things are the same:

- **Individual**: the same when it occupies the same stretch of space and time. A person, a file, a meeting, a calendar day. Individuals are taken over their whole life; a part of one over a stretch of time is a **state**, itself an individual. An **event** is an instant: a slice of zero thickness in time, where a state starts or ends.
- **Class**: the same when it has the same members. Classes don't change over time. A class whose members are classes is a class of classes.
- **Tuple**: the same when the same things stand in the same places. A tuple belongs to a **tuples class**, such as "authorship".

There are four relations, and no others:

- **part-whole**, between individuals;
- **element-class**, between anything and a class;
- **sub-super-class**, between classes;
- **tuple place**: a thing stands in a place of a tuple.

A change, such as a car being repainted, is not a thing with properties. It is two events at the same instant: the end of the state before and the start of the state after.

On top of these we use three kinds of individual from the systems approach, and one kind of class from Peirce's distinction between type and token:

- **Functional object**: an individual that keeps its identity while its material is replaced, because it is picked out by what it does. A pump position in a plant stays the same while one pump is swapped for another. In ШСМ it is функциональный физический объект; in ISO 15926-2, `functional_physical_object`.
- **Work**: a dated occurrence of doing something, such as one run of a program.
- **Sign**: a physical thing that stands for something else, such as a written word or a stored record.
- **Sign type**: not an individual but a class: all the signs that count as the same sign under some rule. All written "Dune"s, in any font, are one sign type.

### Two patterns for a thing that changes

The systems approach separates two cases, and they are modelled differently:

1. **A position filled by an individual.** A pump fills a pump position; a person fills the office of president. For that time, the filler and the position are the same stretch of the world: the filler's state is a part of the position. This is part-whole.
2. **A thing whose states fall in different classes.** A car is in the class "blue" until it is repainted. Nothing fills anything: each state of the car is a member of a class. This is element-class.

Files, names and the values of properties are all the second case.

## Types and the top

**Every object is one of three kinds: an individual, a type or a relation.** *Dune* is an individual, `#books` is a type, "Frank Herbert wrote *Dune*" is a relation. These are BORO's individual, class and tuple. An object's kind is fixed when it is created, and the app marks types with "#". So a new type with no members is already a type.

**"Is a" links a member to its type.** *Dune* is a `#books`; Bessie is a `#cows`. It is a relation, as in Levenchuk's course, where the class "Classification" holds tuples such as ⟨Bessie, Cow⟩ and ⟨Cow, Animal species⟩.

- Types of types are allowed: `#cows` is a `#species`. Membership doesn't pass up the levels: Bessie is not a `#species`.
- An individual never stands in the type place. Nothing is a *Dune*.
- "Is a" has no loops of any length. Nothing is its own type, and no type is a member of a type that is, in turn, a member of it (Partridge, chapter 9, section 3.2.3.3).

**Kind and membership are two different things.** An object's kind says what it is. Its memberships say which types list it. They normally go together: every type is listed by Type. They come apart only at the top.

**The top.**

- **`#object`** lists every object except itself. It is a type by kind, but no type lists it, so it is the one object without a type. Partridge has the same top: "The class objects is the limiting case; it is at the top of both hierarchies" (chapter 11).
- **Type** lists every type except itself and `#object`. Its own type is `#object`. Its page is the page of all types.

A library catalogue works the same way: it lists every book, and even if it is bound like a book, it doesn't list itself.

**Why this way.** "All objects" can't simply contain everything, itself included, without something giving way; this is Russell's paradox. There are three ways out, and every ontology takes one:

1. The top contains itself: ISO 15926, RDF.
2. The top stands outside its own list: BORO, FPF, standard set theory.
3. Types are not objects: OWL 2 DL.

Knowledge OS takes the second. It is the only one that keeps types as objects, so that the same operations edit the schema and the data, while staying consistent with BORO and FPF. Its cost is one stated exception: the top has nothing above it. Data that follows this rule is also valid under ISO 15926, which allows more.

[model.md](model.md) and the app still follow the first way: there `#type` is its own type and `#object` one of its own elements.

## Terms

- **Functional object**, not "container", for a thing that persists while what it is made of changes. "Container" and "content" come from programming, where a storage location "has a content" (Strachey, 1967). In the ontology they suggest that one thing sits inside another, which never happens in either pattern above. They can stay in the product's interface.
- **Value**. *Proposed:* the word keeps only the sense [model.md](model.md) gives it: what an object is when a relation links it to a property on another object. In the systems approach, a value is likewise a role: the level on a scale that a characteristic takes. Numbers, dates and file byte sequences are not a kind called "values". What they share is that their ID is computed from what they are (`number:`, `date:`, `sha256:`).
- **Occupant**. *Proposed:* used only for the first pattern, an individual filling a position.
- **Place** is not used for a position that something fills: it already means a region of space, and BORO uses it for the places of a tuple.
- **State** means a temporal part of an individual, never "the value something has right now", as programming uses it.
- **Individual**, never "thing", for an object such as *Dune* or a person. `#thing` is only the app's name for the type whose members are individuals, and `#thing` itself is a type, not an individual.
- **World**. *Proposed:* only in BORO's sense: one maximal connected whole of space and time, ours or a possible one. A space is not a world (see Spaces), and "pluriverse", which in BORO is the one sum of all possible worlds, is not used for a workspace or a space.

## The Lake in these terms

| Lake term ([model.md](model.md)) | Category | Reading |
|---|---|---|
| Object | individual: a sign | *Proposed:* an entry that stands for something: a book, a person. model.md speaks of an object as the thing it stands for, for short. One sign for all installations (see Installations) |
| ID | sign type: an identifier | A name that is unique among Knowledge OS IDs. Most are assigned; the IDs of relations, numbers, dates and file byte sequences are computed from what the thing is |
| Name | individual: a sign | *Proposed:* the inscription of an object's main name, a part of the object (see Names) |
| Type | class | A class whose members are asserted, not computed. Two types with the same elements stay two types (departure 1) |
| `#object` | class | Every object except itself. It has no type (see Types and the top) |
| `#type` | class | Type: every type except itself and `#object`. Its type is `#object` (see Types and the top) |
| An object's types | element-class | |
| Supertype | sub-super-class | |
| Relation class | tuples class | |
| Relation | tuple | Its identity includes its relation class (departure 2) |
| Property | a place in a tuples class | One place of a relation class, seen from an object in the other place |
| Value | a role | What an object is when a relation links it to a property on another object |
| Number | class of classes | As in ISO 15926-2. Its ID is computed from the number |
| Date | individual: a period | A calendar day is all of space for one day. Its ID is computed from the day |
| Text | individual | *Proposed:* a document whose words the Lake keeps itself, so the object and the document are one thing. Two texts with the same words are two individuals, members of one string |
| Folder | individual | A folder the server watches, over the time it does (see Files, row 1). The placements of files in it are parts of it. Where it is on the server's disk is not in the Lake |
| Format | class | `#plaintext`, `#markdown` and its variants: classes of documents. A text's format is recorded on the text as a whole, though a format belongs to a state; MAR-170 keeps the alternative |
| History | signs: records of events | It records when a change was made, not when what changed was true. The Lake has no temporal parts except those modelled explicitly, such as the versions of a file. A record's history is the changes to everything its page shows: its name, its types and its values, including relations set from other records' pages. Each change is dated by when the Lake recorded it, and any point in the list shows the page as it then was. The relations stay objects of their own, not parts of the record. A file's versions keep their own dates from the file system, and the two times are never put on one timeline |
| Trash | a mark on an object | Not a place and not a type |

## Departures from the foundational ontology

Every departure from BORO or the systems approach states its purpose: the product behaviour that needs it. A departure without a purpose is removed.

1. **Types are asserted, not built from their members.** In BORO two classes with the same members are one class. In the Lake two types with the same elements stay two types. *Purpose:* the Lake records only some members of a category, and only at the moment. Two categories that agree on what is recorded today, such as `#to-read` and `#gifts` holding the same three books, are still different categories.
2. **A relation's identity includes its relation class.** In BORO a tuple is the same tuple whenever the same things stand in the same places, and one tuple can belong to several tuples classes. *Purpose:* a relation's places are the properties of its one class, and its ID is computed from the class and its two objects, so that the same link made on two offline devices is one relation.

## Files

*Proposed.*

**Purpose.** The model has to answer three questions:

- **F1.** What did this file contain at a given time?
- **F2.** Which files are the same file across its edits and moves?
- **F3.** Where did a value in the Lake come from?

**Precision.** Times are known to the second. The folder watch sees the folder only when it looks; a change it didn't see happen is known only to lie between two observations.

```mermaid
flowchart TD
    IO["Individuals"]
    PB["Physical bodies"]
    ST["States"]
    EV["Events"]
    FO["Functional objects"]
    WK["Works"]
    SG["Signs"]
    CL["Classes"]
    SGT["Sign types"]
    TC["Tuples classes"]
    IO --> PB
    IO --> EV
    IO --> WK
    PB --> ST
    PB --> FO
    PB --> SG
    PB --> FOLD["Watched folders"]
    PB --> COPY["Archive copies"]
    FO --> FILE["Files"]
    ST --> VER["Versions"]
    ST --> PLC["Placements"]
    ST --> PRT["Participations"]
    SG --> REC["Lake objects"]
    WK --> JOB["Jobs"]
    EV --> CHG["Creations, changes, moves, deletions"]
    CL --> BYT["Byte sequences"]
    CL --> SGT
    SGT --> STR["Strings"]
    STR --> PTH["Paths"]
    TC --> NMD["Named"]
    TC --> CPY["Copy of"]
    TC --> DSC["Describes"]
```

| # | Thing | Supertype chain | Referent | Boundaries or membership | Relations |
|---|---|---|---|---|---|
| 1 | Watched folder | watched folders ⊂ physical bodies ⊂ individuals | the folder the server follows, over time | from when it is followed until it isn't | placements are **parts** of it |
| 2 | File | files ⊂ functional objects ⊂ physical bodies ⊂ individuals | what a person calls "my file `notes.md`": the same through edits and renames. Neither the inode nor the bytes | from creation in the folder, which can be before the watch first saw it, to deletion. Leaving the folder ends its placement there, not the file | versions and placements are **parts** of it |
| 3 | Version | versions ⊂ states ⊂ physical bodies ⊂ individuals | the file during a stretch when its bytes don't change | from one change of bytes, or creation, to the next, or deletion | **part** of the file; **element** of its byte sequence: a copy of it |
| 4 | Placement | placements ⊂ states ⊂ physical bodies ⊂ individuals | the file during a stretch when it is in one folder at one path | from one move, or creation, to the next, or deletion | **part** of the file; **part** of the folder; place 0 of "named" |
| 5 | Byte sequence | byte sequences ⊂ classes | all copies of exactly these bytes, anywhere, at any time. MAR-152 calls it the content of a file | a thing is a member when it is a copy of exactly these bytes | versions and archive copies are its **elements** |
| 6 | Path | paths ⊂ strings ⊂ sign types ⊂ classes | a name within the folder, such as `notes/a.md` | an inscription is a member when the volume's naming rules treat it as this name, for example on APFS ignoring Unicode normalisation and, by default, case | place 1 of "named" |
| 7 | Archive copy | archive copies ⊂ physical bodies ⊂ individuals | the bytes of one version that the server keeps, so that nothing it once saw is lost (MAR-153) | from when it is made, with no end | **element** of the same byte sequence as its version; place 0 of "copy of" |
| 8 | Job | jobs ⊂ works ⊂ individuals | one processing run over one archive copy | from the start of the run to its end | its participations, and the creation events of the Lake objects it wrote, are **parts** of it |
| 9 | Participation | participations ⊂ states ⊂ physical bodies ⊂ individuals | the archive copy during the job | where the copy and the job overlap in time | **part** of the copy and **part** of the job |
| 10 | Lake object written by a job | Lake objects ⊂ signs ⊂ physical bodies ⊂ individuals | a record of a person, a book, a value | from its creation in the job onward | its creation event is **part** of the job; place 0 of "describes" |
| 11 | Creation, change, move, deletion | each ⊂ events ⊂ individuals | the instants where a file, version or placement starts or ends | an instant | **part** of the file whose states they bound |
| 12 | Named, copy of, describes | each ⊂ tuples classes | ⟨placement, path⟩; ⟨archive copy, version⟩; ⟨Lake object, state of the thing it describes⟩ | the same things in the same places | their members are **tuples** |

What the table says:

- **A file is cut into states in two independent ways.** Changes of bytes cut it into versions; moves cut it into placements. A move inside one version starts a new placement and leaves the version as it is.
- **"This version has these bytes" is element-class.** The version is a copy of a byte sequence, so it is a member of it. A file that goes A → B → A has two versions, two individuals, both members of A.
- **A job reads an archive copy, not the file.** A job usually runs after the version it reads has ended, because the file has been edited again. Only the copy overlaps the job in time.
- **F3 is answered by a chain:** Lake object → its creation event → job → participation → archive copy → "copy of" → version → file. The byte sequence says exactly which bytes were read.

**Recognition.** These rules recognise files from the watch's observations; they don't define them.

- Same path at a later observation: the same file. Same bytes at a new path: the same file, moved. Both changed between two observations: recognised as a new file, though it may be the same file edited and moved. The inode is a hint that can sometimes recover it.
- A version starts at the file's modification time, to the second, or else somewhere between two observations.
- If a file existed before the watch, the first observation shows only that it already existed.
- A byte sequence is recognised by the SHA-256 of the bytes; a path by the volume's naming rules.
- Deletion and a move out of the folder look the same to the watch.
- The same directory at a later observation, at whatever path: the same watched folder. Another directory at the path of a watched folder: recognised as the same folder, though it may be another one. A folder restored from a backup and another folder put in its place look the same to the watch.

**On a time axis.** `notes.md` is created with bytes A, edited to B, moved to `archive/`, then edited back to A. A job later reads the copy of the first version.

```mermaid
gantt
    dateFormat YYYY-MM-DD
    axisFormat %d %b
    section File
    notes.md (whole life)      :f, 2026-01-01, 2026-01-15
    section Versions
    v1, bytes A                :v1, 2026-01-01, 2026-01-05
    v2, bytes B                :v2, 2026-01-05, 2026-01-10
    v3, bytes A                :v3, 2026-01-10, 2026-01-15
    section Placements
    p1, notes.md               :p1, 2026-01-01, 2026-01-08
    p2, archive/notes.md       :p2, 2026-01-08, 2026-01-15
    section Archive copies
    copy of v1                 :c1, 2026-01-01, 2026-01-15
    copy of v2                 :c2, 2026-01-05, 2026-01-15
    section Job
    job reads copy of v1       :milestone, j, 2026-01-12, 0d
```

The move on 8 January falls inside v2. v1 and v3 are two individuals in one class, byte sequence A. The job runs after v1 has ended, so only the copy of v1 can take part in it.

## Names

*Proposed.*

The word "name" covers two things:

1. **A name in the world**: what people call a thing. *Dune*, and also *Дюна*; a person's name before and after marriage; a file's path.
2. **A label in the Lake**: the name an object shows, so that people recognise which object they are looking at.

In BORO a name names one thing: "a name is only a name if it names something". What two people called Anna Smith share is not a name but a string: the sign type of all inscriptions of "Anna Smith".

**The main name is a part of the object.** A Lake object is a sign. The name stored in it is an inscription, and that inscription is part of the object, the way a title printed on a library card is part of the card. So the main name needs no object of its own. A rename gives that part a new version, and the history keeps the old one.

**Further names are aliases.** A second name, such as *Дюна*, is another inscription and needs somewhere to live. It is a value of a multi-valued property such as *Also known as*: a text, as every text in the Lake is. Only objects that have aliases get extra objects: one per alias.

**The string is not a Lake object.** Two names with the same string are two inscriptions. Whether someone else has the same name is answered by comparing strings. Ontologically a string, like a byte sequence, is a class that many copies share; not making it a Lake object is a product choice, the same one the Lake makes for every text: a text is a document, and its string is not an object.

## Spaces

**Purpose.** The model has to answer three questions:

- **S1.** Which types can an object in a given space have?
- **S2.** Where did an object in a person's own space come from?
- **S3.** Two resources say different things about one thing. Where does each say it, and what does the person hold?

**Decided:**

- A workspace holds spaces, and spaces nest. Some are for an area of life or one need, such as Health or Software development. Each resource that is brought in, such as an article, a book or a chat, gets a space of its own, nested in the space it was brought into.
- A space sees its own types and the types of every space it is nested in. Its own types are not visible outside it: Health's types are not visible in Software development, and an article's types are not visible in Health.
- A resource's space has types of its own. Most of what is read from a resource is types, because a resource mostly names concepts: `#bowel` is every bowel, not one person's.
- What the processing of a resource writes into its space is not edited afterwards. The person edits copies in their own spaces.
- An object is taken from a resource's space into another space by copying it. The copy is a new object and records where it came from. When the object's type isn't visible in the target space, the type is copied with it.
- When a type copied from a second resource is the same as one the space already has, the two are merged. How a merge is modelled is open decision 12.

**A space is a context, not a world.** *Proposed.* Health and Software development don't disagree about facts: kefir in both is the same kefir. They differ in which things they describe and in which types they use. Partridge makes the same point about two systems that structure the same staff differently: what dictates the structure "is not the world they describe but what we want to do with them". In FPF a bounded context is likewise where one model applies, and meanings are related across contexts, never collapsed into one.

A resource's space doesn't describe a world of its own either. An article that says kefir helps the gut speaks about our gut, and it can be wrong; a world of its own would make every claim in it true by definition. A chat where Anna says kefir helps and Boris says it harms has no world in which both hold. So every object in a resource's space reads "this resource says so" about the one world all spaces describe. A world other than ours comes in only where a resource's signs stand for things that don't exist, as in fiction: Arrakis in *Dune*.

| # | Thing | Category | Reading |
|---|---|---|---|
| 13 | Space | individual | *Proposed:* the records of the Lake objects in it, over the time they are in it. They are its **parts**. Not yet given a precision or checked on a time axis |
| 14 | Resource's space | individual, a space | *Proposed:* the space made around one resource. The space and the resource are two things: the article is an object of type `#articles`, its space holds what was read from it |
| 15 | Made around | tuples class | *Proposed:* ⟨resource's space, resource⟩ |
| 16 | Nested in | tuples class | *Proposed:* ⟨inner space, outer space⟩. A tuple rather than part-whole while open decision 13 is open: if every object is in exactly one space, the article's objects are not parts of Health |
| 17 | Declared in | tuples class | *Proposed:* ⟨type, space⟩, the space a type belongs to |
| 18 | Taken from | tuples class | *Proposed:* ⟨copy, original⟩. Not "copy of" (row 12): an archive copy keeps the same bytes for good, while a copied object is edited away from its original |

**Visibility is a rule about names.** A type is visible in a space when it is declared in that space or in a space that space is nested in, at any depth. The rule is stated on its own: it doesn't follow from how nesting is written, as a tuple or as part-whole.

## Installations

**Purpose.** The model has to answer two questions:

- **I1.** Where did a job run?
- **I2.** What did one installation hold at a given time?

**Decided:**

- The Lake has an object for each installation of Knowledge OS: the server, and each client that keeps a copy of the Lake.
- An installation is not the machine it runs on. A server whose data directory is moved to another machine is the same installation.
- A job runs on one installation: on the server, and some jobs can run on a client.
- A Lake object is one sign, not one per installation.

**A Lake object is a scattered sign.** Its parts are the records of it in every installation's copy of the Lake, for as long as each copy holds them, the way milk in a glass and milk in a jug are one body (Partridge). Wiping a client and rebuilding its copy from the history ends some parts and starts others, and the object stays the same, as a file stays the same through its versions. The Lake as a whole is one individual in the same way. *Purpose:* two installations that hold the same ID hold the same object, which is what lets the same link, or the same number, made on two offline devices be one object (departure 2). While two installations are out of sync, the parts of one object can disagree, for example on its name, and the clock decides which change is current once both are in one history.

Every installation writes, and no copy outranks another: the later change by the clock wins, not the server's. The server is set apart only by putting events in one order, by holding the bytes of files and by creating the built-in objects.

**One rule for every copy.** A copy that sync keeps bringing to the same content is a part of the sign. A copy made to stay as it was, such as an archive copy of a file or a backup, is a sign of its own and stands in "copy of".

| # | Thing | Category | Reading |
|---|---|---|---|
| 19 | Installation | functional object | the server, or a client, over the time it keeps a copy of the Lake. The record of a Lake object held there is a **part** of the installation and a **part** of the object |
| 20 | Machine | physical individual | the computer an installation runs on. Its state while it runs the installation is a **part** of the installation, as a pump fills a pump position. The Lake doesn't record machines |
| 21 | Running on | part-whole | the installation's state during a job is a **part** of the job, as an archive copy's participation is (row 9) |

With row 21 the chain that answers F3 gains a link: Lake object → its creation event → job → the installation it ran on, and → participation → archive copy → version → file. I2 is answered by the parts of the Lake's objects that are parts of that installation at that time.

## Open decisions

**Terms**

1. Is "value" only a role (see Terms)?
2. Is "occupant" used only for an individual filling a position? A property's value and a file's path are then states that fall in classes, not occupants.

**Files**

3. Does a deleted file end, leaving only its archive copies (recommended), or survive as a functional object that can come back?
4. A job reads an archive copy rather than the file (recommended).
5. The start and end of a file: BORO's events of zero thickness, or IES's bounding states, which have duration.
6. On the same disk an archive copy starts as a clone that shares its blocks with the file until one of them changes, so at first there is one physical carrier, not two. Does row 7 still hold?
7. A job reads bytes under a format, such as UTF-8 Markdown or JPEG. How is that reading modelled, so that F3 also says how the bytes were read?

**Names**

8. Is a former name, such as a name before marriage, still one of the thing's names, kept as an alias, or only an earlier version of the main name in the history? As an alias it keeps old documents findable.
9. How is it recorded when a name was used, such as "until 2015"? Aliases don't say it.

**Installations**

10. Which installation is a client: a browser, with all its tabs, or each tab? The clock's device ID is held per tab (see architecture.md, "A session per tab"). And how is an installation recognised, so that a moved data directory is the same one?

**Spaces**

11. A chat goes on after it is read. Does a new reading of it make a new space, or add to the same one?
12. Is a merge of two types one type that replaces both, or do both stay, joined by a relation that says they are one class? The second can be undone, and departure 1 already keeps two types two until they are joined.
13. Is every object in exactly one space?

## Sources

- Chris Partridge, *Business Objects: Re-Engineering for Re-Use*, 3rd edition draft, 2014:
  - tuples and tuples classes: chapter 5, section 7.2.1;
  - classes of classes: chapter 6, section 2.2;
  - a position as a four-dimensional object, the Chairman of NatLand Bank: chapter 7, section 3.3.3;
  - states and events: chapter 8, sections 1, 2.2.1 and 3.1.1; a change as two events: section 3.1.5; tuples built from states: section 2.5; a creation event as part of a larger event: section 3.2.2;
  - names as classes of character strings, and "a name is only a name if it names something": chapter 12, sections 5.2.2 and 5.2.4;
  - a day as all of space for a period: chapter 17, section 3.1;
  - no class among its own members, directly or around a circle: chapter 9, section 3.2.3.3; the class objects at the top: chapter 11, section 5.5.2;
  - two systems structuring the same world differently: chapter 3, section 5.1.2; institutions with different views of the same countries: chapter 14, section 4.3.1.
- Levenchuk's School of Systems Management, course R3 "Рабочее моделирование в инженерии и менеджменте" (2026 edition): functional and material physical objects, roles as slots, classes and classes of classes, classification as a tuples class (section R3.2-19), signs and descriptions. Course R5 "Системное мышление": works and methods.
- First Principles Framework, `github.com/ailev/FPF`, commit `2b12006`, CC BY 4.0: carriers (A.7), slots (A.6.5), characteristic, scale and value (A.18). Later edition: bounded contexts (A.1.1), relating meanings across contexts (F.9).
- ISO 15926-2, as republished in the POSC Caesar reference data library: `FunctionalPhysicalObject`, `ArithmeticNumber`, `PeriodInTime`.
- IES4, `github.com/IES-Org/ont-ies`: `State`, `ReplaceablePart`, `informationContent`, `Representation`, `Name`, `ParticularPeriod`.
- Christopher Strachey, *Fundamental Concepts in Programming Languages*, 1967: locations and their contents. Rich Hickey, "The Value of Values", 2012: values.

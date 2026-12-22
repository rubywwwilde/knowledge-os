"""The prompt slot and the data blocks it is filled with (SPEC-069, step 8 and "The prompt slot").

The prompt text is empty until the winner of the measurement fills it (`prompt_not_filled`). The five data blocks are
assembled and kept first, apart from the prompt text; the request is their rendering through the prompt. The slot's
placeholders are `{{REGISTRY_VERSION}}`, `{{REGISTRY}}`, `{{CANDIDATES}}`, `{{SEEDS}}`, `{{RECORDED_MEETING}}` and `{{NOTE}}`.
"""

from __future__ import annotations

import hashlib

# SPEC-103 part A1: the Task rule, in prose, for both routes. `TASKS_WHAT` is what a Task is; `TASKS_LINK` asks for the doer's link, which the
# roots stage is not asked for (it is told links come in a later step). `TASKS` is the one paragraph the single prompt, the links prompt and the
# Harness template carry; `ROOTS_PROMPT` takes `TASKS_WHAT` alone.
TASKS_WHAT = (
    "Tasks. A Task is one action that a definite doer took on, promised, was asked or agreed to do, or that the owner of the notes set "
    "himself as a to-do; it is a task whether still open or already done. Its doer is a person, or the organisation or team the note "
    "tasks. These are not tasks: advice, a suggestion, a recommendation, an option or a plan of steps that an assistant, an author or "
    "anyone offers the reader, unless the note shows that a doer took that step on (then quote where he takes it on); a heading, a "
    "topic, a list title or a section of a plan; a deal, a round, an investment or a decision; an action only reported as done that the "
    "note does not say was promised, asked or agreed; waiting for what someone else will deliver, whose doer is the one who delivers it. "
    "When the note names no doer, give no Task item.")
TASKS_LINK = (
    "Every Task item has an assigned_to link to its doer, K-0000 for the owner's own to-do or promise, and the quote of that link shows "
    "who is tasked: it names the doer, or it is the doer's own words in a chat or words said to him there, or, for K-0000, the owner's "
    "own words or his to-do list. A Task also has a part_of link to the project the note places it in, and an about link to a product it "
    "concerns, each with the quote that shows it; give `context_quote` when the heading or an earlier line names the project.")
TASKS = TASKS_WHAT + " " + TASKS_LINK

# SPEC-103 part D(d): what deserves a new type; inserted after the paragraph that offers a type proposal in the single, roots and Harness prompts.
TYPE_WORTH = (
    "A new type is for a kind of thing with its own identity that notes name again and of which there can be many, such as a kind of "
    "document, event, place, group or tool. An amount, a price, a valuation, a figure, a share, a condition, a term, a risk, a lesson, "
    "a topic, a format or an opinion is not a kind of thing but a value or a statement about one: propose no type for it.")


def _paragraph_at(text: str, start: str) -> tuple:
    blocks = text.split("\n\n")
    places = [n for n, block in enumerate(blocks) if block.startswith(start)]
    if len(places) != 1:
        raise RuntimeError(f"a prompt holds {len(places)} paragraphs starting {start!r}")
    return blocks, places[0]


def _after(text: str, start: str, add: str) -> str:
    """`text` with the paragraph `add` right after the one paragraph that starts `start`."""
    blocks, at = _paragraph_at(text, start)
    return "\n\n".join([*blocks[:at + 1], add, *blocks[at + 1:]])


def _before(text: str, start: str, add: str) -> str:
    blocks, at = _paragraph_at(text, start)
    return "\n\n".join([*blocks[:at], add, *blocks[at:]])


# SPEC-326 B3 to B5: what the model reads and says of a link, a value or a date in the same call; code checks only what holds in any language.
MODALITY_SENTENCE = (
    "Give an optional field only when it applies; never write one as null or empty, leave it out. `modality`, only when it is not "
    "asserted, is the stance: asserted (the note states it as fact in its own voice), reported (an account or the words of a person other "
    "than the note's author, attributed to that person), proposed (offered or suggested, not yet agreed), decided (agreed, approved or "
    "decided by those who can decide it), hypothesis (an assumption, estimate, forecast or opinion that someone offers as such), uncertain "
    "(the note itself says it is unsure or unconfirmed), conditional (holds only if a condition the quote states is met), negated (the "
    "note says it does not hold, or that it was refused or cancelled). `aspect`, only when it holds: planned (the act lies ahead of the "
    "note: it was promised, assigned, asked, scheduled or intended, or it is a deadline) or completed (the note says the act took place, "
    "attendance at a meeting held included); leave it out for a lasting state, a role, a membership, or an item with no place in time. "
    "`speaker`, only when the item has one, is the person or body that says it when it is a report, a quotation, a proposal or a decision: "
    "give the `id` of its object item (or the label of a known object), or its name as the note writes it.")
LINK_EXTRA = (
    "For assigned_to, participant_of and member_of, and only for these links, also give `doer_text`: the exact words of the quote that "
    "name the doer. A link gives `context_quote` only when an exact earlier passage of the note, such as a heading, names an end the quote "
    "leaves out.")
DATE_EXTRA = (
    "Give `reading` only when `as_written` holds a word or holds no digit: {\"year\": number or null, \"month\": number or null, "
    "\"day\": number or null}, what the date as written stands for, with a year only when the text writes it; every number of "
    "`as_written` must be one of the numbers of `reading`. Only when the note moves a value to another date, give the new value with "
    "`change`: \"moved\" and `previous_as_written`, the old date exactly as written; when it gives two values with no stated move, give "
    "both and order neither.")
ALIAS_SENTENCE = (
    "`aliases` also holds every inflected or spelled-out form of the name that the note itself writes (a form with a case ending, a "
    "short form), each exactly as the note writes it.")

# The slot, filled by product decision 333 (variant t1; product decision 333): the measurement's t1 prompt verbatim, its block of
# known objects replaced by the candidate block, with one paragraph for `value` items and the recorded meeting `M-REC`.
PROMPT = """You read one note and extract the objects it names and the links between them. Reply with one JSON object and nothing else.

# Object types and link types (registry {{REGISTRY_VERSION}})

Use only these types. Types marked "made by code" are not extracted by you.

{{REGISTRY}}

If nothing fits, you may propose a new type under one existing parent with a `type_proposal` item. An object or link that uses a proposed type takes the parent's type and carries `"candidate": "<id of the type_proposal item>"`.

# Known objects

Objects already known, each under a label. The owner of the notes is always K-0000 ("я" in a note means K-0000).

{{CANDIDATES}}

For each object that you find, give `"match": "K-0000"` style (the ID of a known object) when it is the same individual as that known object, even if it is spelled differently or declined, or `"match": "new"` when it is not any known object. When unsure, give "new".

# Hints from the note's header

A script read these without a model; they may be incomplete or wrong. Check them against the text.

{{SEEDS}}

# What to return

{"items": [ ... ]} where each item has a unique `id` within this answer and one `kind`:

- `object`: {"id","kind":"object","type","name","aliases":[...],"match","quote"}. `name` and `aliases` as below. For a person, give "given": the word of the name that is the given (first) name, whatever the word order.
- `link`: {"id","kind":"link","type","from","to","quote"}, with the optional fields below. `from` and `to` are the `id` of an object item of this answer or a known ID such as K-0000. {{LINK_EXTRA}} {{MODALITY}}
- `date`: {"id","kind":"date","about","as_written","date_kind","quote"}, with the optional fields below. `about` is the `id` of an object item. `as_written` is the date or time exactly as the text writes it, for example "26 ноября" or "до 14-го"; never convert it to another form. {{DATE_EXTRA}} {{MODALITY}} `date_kind` is one of "starts", "ends", "holds at". A deadline, the date by which a task is to be done ("до 14-го", "tomorrow" in a to-do), is never a date item: give it as a value item of class Due date.
- `type_proposal`: {"id","kind":"type_proposal","parent","name","definition","quote"}.
- `value`: {"id","kind":"value","about","class","value","quote"}, with the optional fields below. `about` is the `id` of an object item, a known label such as K-0000, or M-REC. `class` is one of the value classes listed above. `value` is, for a class with members (State), the name of one of its members exactly as listed; for Due date the date exactly as the text writes it; for Role the words as written. For a Due date, `reading`, `change` and `previous_as_written` as for a date (only when they apply). {{MODALITY}}

Names. `name` is the name the note gives the object, in the note's own words, the fullest one when it gives several. A task is named by its action, in the note's own language and words, as an infinitive or a verbal noun ("показать архитектуру Hermes", "send the venue contract to Mira"), without its doer and without the words of the promise or request; the doer is given only as an assigned_to link. When the passage names the object only by a common word that would fit any object of its kind, build the name from the words of the note that tell which one, its title and headings included: a note titled "Acme — memo" that speaks of "the deal" gives the name "Acme deal". A word may be put in its dictionary form; add no word the note does not hold. `aliases` are other names of this same object that the note writes: never the name of another object, and never a common word alone. {{ALIAS}}

The note's subject. When the note's title (the `Title` hint above, usually also the note's first heading) names a thing the note is about, that thing is an object of this note: give it once, named as the title names it without the words that only say what kind of note this is, and quote the heading or another passage of the note text that names it. When that thing is the meeting this note records (M-REC below), its item is that meeting's, with `"match": "M-REC"`, not a second object. A note titled "Acme website — journal" gives the object "Acme website". A title that names only the kind of note or a date gives no object.

If the note records a meeting (the section "The meeting this note records" below), that meeting is the label M-REC: never create it, refer to it in `from`, `to` or `about`, or give `"match": "M-REC"` on the object item of type Meeting that is that meeting. A `date` item may also have as `about` the `id` of a `link` or `value` item, or M-REC.

Every item has a `quote`: one short passage copied letter for letter from the note text below that supports the item (no more than 25 words, no changes, no "…"). Extract only what the text states. Do not use the front matter. Do not invent people or events.

# The meeting this note records

{{RECORDED_MEETING}}

# The note text

{{NOTE}}
"""

BLOCKS = ("registry", "seeds", "recorded_meeting", "candidates", "eligible_text")
PLACEHOLDERS = {"registry": "{{REGISTRY}}", "seeds": "{{SEEDS}}", "recorded_meeting": "{{RECORDED_MEETING}}",
                "candidates": "{{CANDIDATES}}", "eligible_text": "{{NOTE}}"}


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def filled(prompt: str | None = None) -> bool:
    return bool((PROMPT if prompt is None else prompt).strip())


def digest(prompt: str | None = None) -> str:
    """The prompt's digest, or `-` while the slot is empty."""
    text = PROMPT if prompt is None else prompt
    return sha256_hex(text) if text.strip() else "-"


def recorded_meeting_block(date_as_written: str | None, parties: list) -> str:
    lines = ["Label: M-REC (the meeting this note records; refer to it, never create it)"]
    lines.append(f"Date as written: {date_as_written}" if date_as_written else "Date as written: (none)")
    for name, role in parties:
        lines.append(f"Party: {name}" + (f" ({role})" if role else ""))
    return "\n".join(lines)


def assemble(*, registry_text: str, seeds_text: str, recorded_meeting_text: str | None, candidates_text: str,
             eligible_text: str) -> dict:
    """The data blocks of one run, each `{text, sha256}`; `recorded_meeting` only when the note records a meeting."""
    found = {"registry": registry_text, "seeds": seeds_text, "candidates": candidates_text, "eligible_text": eligible_text}
    if recorded_meeting_text is not None:
        found["recorded_meeting"] = recorded_meeting_text
    return {name: {"text": found[name], "sha256": sha256_hex(found[name])} for name in BLOCKS if name in found}


def render(blocks: dict, registry_version: str, prompt: str | None = None) -> str:
    text = PROMPT if prompt is None else prompt
    text = text.replace("{{REGISTRY_VERSION}}", registry_version)
    for name, placeholder in PLACEHOLDERS.items():
        text = text.replace(placeholder, blocks[name]["text"] if name in blocks else "(none)")
    return text


# ---- SPEC-074: the staged passes' prompts, verbatim from the specification, and their blocks
#
# A staged run makes up to three kinds of request (roots, subtypes, links); the backfill has its own (slice 6). Each prompt has
# its own digest; a staged run's `prompt_digest` is the SHA-256 of the roots, subtypes and links digests joined by line feeds.
# The placeholders are the names between two braces on each side, as the slot's are.

ROOTS_PROMPT = """You read one note and find the objects it names. Reply with one JSON object and nothing else.

# Object types (registry {{REGISTRY_VERSION}}, first level)

Use only these types. A narrower type is chosen in a later step; you may already name it when you are sure.

{{REGISTRY}}

# Types proposed earlier

{{PENDING}}

# Do not propose

{{DO_NOT_PROPOSE}}

If the note names a thing that matters and fits none of the types above, do not force it into a type and do not leave it out. If a type proposed earlier fits it, give that proposed name exactly as its `type`. Otherwise propose a new first-level type with a `type_proposal` item, where `name` is a short singular noun and `definition` is one sentence, and give each such thing as an `object` item whose `type` is the `id` of that `type_proposal` item. Never propose a type listed under "Do not propose".

# Known objects

Objects already known, each under a label. The owner of the notes is always K-0000 ("я" in a note means K-0000).

{{CANDIDATES}}

For each object that you find, give `"match": "K-0000"` style (the ID of a known object) when it is the same individual as that known object, even if it is spelled differently or declined, or `"match": "new"` when it is not any known object. When unsure, give "new".

# Hints from the note's header

A script read these without a model; they may be incomplete or wrong. Check them against the text.

{{SEEDS}}

# What to return

{"items": [ ... ]} where each item has a unique `id` within this answer and one `kind`:

- `object`: {"id","kind":"object","type","name","aliases":[...],"match","quote"}. `name` and `aliases` as below. For a person, give "given": the word of the name that is the given (first) name, whatever the word order.
- `type_proposal`: {"id","kind":"type_proposal","level":"root","name","definition","quote"}.

Names. `name` is the name the note gives the object, in the note's own words, the fullest one when it gives several. A task is named by its action, in the note's own language and words, as an infinitive or a verbal noun ("показать архитектуру Hermes", "send the venue contract to Mira"), without its doer and without the words of the promise or request; the doer is given only as an assigned_to link. When the passage names the object only by a common word that would fit any object of its kind, build the name from the words of the note that tell which one, its title and headings included: a note titled "Acme — memo" that speaks of "the deal" gives the name "Acme deal". A word may be put in its dictionary form; add no word the note does not hold. `aliases` are other names of this same object that the note writes: never the name of another object, and never a common word alone. {{ALIAS}}

The note's subject. When the note's title (the `Title` hint above, usually also the note's first heading) names a thing the note is about, that thing is an object of this note: give it once, named as the title names it without the words that only say what kind of note this is, and quote the heading or another passage of the note text that names it. When that thing is the meeting this note records (M-REC below), its item is that meeting's, with `"match": "M-REC"`, not a second object. A note titled "Acme website — journal" gives the object "Acme website". A title that names only the kind of note or a date gives no object.

Links, dates and values are asked for in a later step; do not give them now.

If the note records a meeting (the section "The meeting this note records" below), that meeting is the label M-REC: never create it; give `"match": "M-REC"` on the object item that is that meeting.

Every item has a `quote`: one short passage copied letter for letter from the note text below that supports the item (no more than 25 words, no changes, no "…"). Extract only what the text states. Do not use the front matter. Do not invent people or events.

# The meeting this note records

{{RECORDED_MEETING}}

# The note text

{{NOTE}}
"""

SUBTYPES_PROMPT = """You refine the types of objects found in one note. Reply with one JSON object and nothing else.

# Types under {{ROOT}} (registry {{REGISTRY_VERSION}})

{{SUBTREE}}

# Objects to refine

Each object below was found in the note as {{ROOT}}. Its label is the first thing on its line.

{{OBJECTS}}

# Types proposed earlier under {{ROOT}}

{{PENDING}}

# Do not propose

{{DO_NOT_PROPOSE}}

# What to return

{"items": [ ... ]} where each item has a unique `id` within this answer, different from every label above, and one `kind`:

- `subtype`: {"id","kind":"subtype","object","type"}. `object` is the label of one object above. `type` is the name of one type above, "{{ROOT}}" itself when no narrower type fits, a type proposed earlier under {{ROOT}} written exactly, or the `id` of a `type_proposal` item of this answer.
- `type_proposal`: {"id","kind":"type_proposal","level":"subtype","parent":"{{ROOT}}","name","definition","quote"}, for a narrower type under {{ROOT}} that neither the types above nor the types proposed earlier name. `name` is a short singular noun and `definition` is one sentence. Never propose a type listed under "Do not propose".

Give exactly one `subtype` item for each object above.

Every `type_proposal` has a `quote`: one short passage copied letter for letter from the note text below that supports it (no more than 25 words, no changes, no "…"). Do not use the front matter.

# The note text

{{NOTE}}
"""

LINKS_PROMPT = """You read one note and give the links between the objects found in it, the values of their properties, and the dates. Reply with one JSON object and nothing else.

# Objects of this note

Each line starts with a label. The owner of the notes is K-0000 ("я" in a note means K-0000). M-REC is the meeting this note records. C-NOTE is this note itself, as a source. An object marked "same as" a known label is that known object; either label may be used.

{{OBJECTS}}

# Link types and value classes (registry {{REGISTRY_VERSION}})

A link goes from an object of a type left of the arrow to an object of a type right of it.

{{LINK_TYPES}}

# Link types proposed earlier

{{PENDING}}

# Do not propose

{{DO_NOT_PROPOSE}}

# What to return

{"items": [ ... ]} where each item has a unique `id` within this answer, different from every label above, and one `kind`:

- `link`: {"id","kind":"link","type","from","to","quote","modality","speaker","doer_text","context_quote"}. {{LINK_EXTRA}} {{MODALITY}} `from` and `to` are labels from the list above. `type` is the name of a link type above, a link type proposed earlier written exactly, or the `id` of a `type_proposal` item of this answer.
- `value`: {"id","kind":"value","about","class","value","quote","modality","speaker","change","previous_as_written"}. {{MODALITY}} For a Due date, `reading`, `change` and `previous_as_written` as for a date. `about` is a label from the list above. `class` is one of the value classes above. `value` is, for a class with members (State), the name of one of its members exactly as listed; for Due date the date exactly as the text writes it; for Role the words as written.
- `date`: {"id","kind":"date","about","as_written","reading","date_kind","modality","speaker","quote"}. {{DATE_EXTRA}} {{MODALITY}} `about` is the `id` of a `link` or `value` item of this answer, or a label from the list above. `as_written` is the date or time exactly as the text writes it, for example "26 ноября" or "до 14-го"; never convert it to another form. `date_kind` is one of "starts", "ends", "holds at". A deadline, the date by which a task is to be done ("до 14-го", "tomorrow" in a to-do), is never a date item: give it as a value item of class Due date.
- `type_proposal`: {"id","kind":"type_proposal","level":"link","name","definition","quote"}, for a way two objects are linked that neither the link types above nor the link types proposed earlier name. `name` is a short phrase and `definition` is one sentence. Never propose a link type listed under "Do not propose".

Every item has a `quote`: one short passage copied letter for letter from the note text below that supports the item (no more than 25 words, no changes, no "…"). Extract only what the text states. Do not use the front matter.

# The note text

{{NOTE}}
"""

BACKFILL_PROMPT = """You read one note again to find things of new types only. Reply with one JSON object and nothing else.

# New types (registry {{REGISTRY_VERSION}})

Give only objects of these object types and only links of these link types; nothing else. A link goes from an object of a type left of the arrow to an object of a type right of it.

{{NEW_TYPES}}

# Known objects

Objects already known, each under a label. The owner of the notes is K-0000 ("я" in a note means K-0000). M-REC is the meeting this note records. C-NOTE is this note itself, as a source.

{{KNOWN}}

For each object of a new type that you find, give `"match"` the label of a known object of the same type when it is the same individual, even if it is spelled differently or declined, or `"match": "new"` when it is not any known object. When unsure, give "new". Never give an object the known list holds under another type (not a new type and not the parent of one) as an object of a new type; name it by its label only in a link. The one exception is a known object whose line says "may be" a new type: when the text shows it is one, give it as an object of that type, with its label as "match".

# What to return

{"items": [ ... ]} where each item has a unique `id` within this answer, different from every label above, and one `kind`:

- `object`: {"id","kind":"object","type","name","aliases":[...],"match","quote"}. `type` is one of the new object types above; `name` as written in the note.
- `link`: {"id","kind":"link","type","from","to","quote","modality","speaker","doer_text","context_quote"}. {{LINK_EXTRA}} {{MODALITY}} `type` is one of the link types above; `from` and `to` are the `id` of an object item of this answer or a label from the list above.
- `date`: {"id","kind":"date","about","as_written","reading","date_kind","modality","speaker","quote"}. {{DATE_EXTRA}} {{MODALITY}} `about` is the `id` of a `link` item of this answer. `as_written` is the date or time exactly as the text writes it; never convert it to another form. `date_kind` is one of "starts", "ends", "holds at". A deadline, the date by which a task is to be done, is never a date item: leave it out.

Every item has a `quote`: one short passage copied letter for letter from the note text below that supports the item (no more than 25 words, no changes, no "…"). Extract only what the text states. Do not use the front matter.

# The note text

{{NOTE}}
"""

SECOND_LOOK_PROMPT = """You decide whether objects found in one note are individuals already known. Reply with one JSON object and nothing else.

# Pairs

Each pair shows an object found in the note, with the passage of the note it was found in, and a known object under its label, with its names and up to two passages where it was named before. The notes are one owner's: his own writing, and his conversations with other people. Where a line or message names who wrote it, "I" in it is that writer; elsewhere "I" is the owner.

{{PAIRS}}

# How to judge a pair

The found object and the known object are the same only when the note shows that both refer to one individual: one particular person, organization, thing, project, task, meeting or piece of work, the very one the known object's passages are about.

- Equal or similar names are not evidence when the name is a common word for a kind of thing: such a name fits many individuals and does not say which one is meant. A proper name of a person, organization or place is different: it names one individual. A shorter form of it, such as a first name for a full name, names the same one when what the note says of it agrees with the known object's passages.
- A proper name of a product, service, organization, platform or tool also names one individual, the same in every note. A note that speaks of it in general still means that one individual, not a kind, and a different conversation, chat, session, account or use of it is not a different individual. Judge the object its name names, not something else the passage speaks of. A thing that only bears the name or lives on it, such as a deal with the organization, a bot on the platform or a project named after it, is a different individual from the one the name names, unless the note shows that the found object is that very thing.
- Being of one kind is not evidence. Two meetings, two tasks or two products of the same sort are two individuals unless the note ties the found one to the known one.
- What ties them is what tells an individual apart: a proper name, an owner, a date, a place, the people taking part, or the same event or commitment, shown by the note and agreeing with the known object's passages.
- When one side means a kind in general and the other a particular one, they are not the same. When the note does not show which individual the found object is, they are not the same.
- A wrong true joins two different individuals for good; a wrong false only leaves the pair for the owner to review. So when you are unsure, answer false.

Three invented examples. A known product "notebook", named before in "students bring their own notebooks", and a found product "notebook" in "Teva lent me the notebook with her drafts" are not the same: the first is notebooks in general, the second is Teva's own. A known task "send the signed lease", named before in "Orrin promised to send the signed lease by 12 May", and a found task "send the lease" in "Orrin: the lease goes out to you before the 12th" are the same: the same person, the same document and the same date. A known product "Pellora", named before in "I asked Pellora to tidy the slides", and a found product "Pellora" in "in this chat Pellora suggested a shorter title" are the same: one product, whatever conversation it is used in.

# What to return

{"pairs": [ ... ]} with one entry for every pair, its keys in this order: {"id": "P1", "found_is": "...", "known_is": "...", "same": true, "quote": "..."} or {"id": "P1", "found_is": "...", "known_is": "...", "same": false}.

- "found_is": in a few words, which individual the note means by the found object, or that it means a kind in general.
- "known_is": the same for the known object, from its names and passages.
- "same": true only when these two are one individual by the rules above. Then "quote" is one short passage copied letter for letter from the note text below that shows it (no more than 25 words, no changes, no "…").
- The passages of the known object come from other notes. They help you recognise it; never quote them.

# The note text

{{NOTE}}
"""

# SPEC-103 parts A1 and D(d): the Task rule and the type-worth paragraph join the three prompts that carry them (the single request's, the
# roots stage's and the links stage's); the Harness template adds them in `harness/passes.py`. The subtypes, backfill and second-look prompts stay.
PROMPT = _after(_after(PROMPT, "Names. ", TASKS), "If nothing fits", TYPE_WORTH)
ROOTS_PROMPT = _after(_after(ROOTS_PROMPT, "Names. ", TASKS_WHAT), "If the note names a thing that matters", TYPE_WORTH)
LINKS_PROMPT = _before(LINKS_PROMPT, "Every item has a `quote`", TASKS)


def _fill_shared(text: str) -> str:
    """The SPEC-326 sentences, written once, into the prompts that name them (not slot placeholders: they are filled here)."""
    return (text.replace("{{LINK_EXTRA}}", LINK_EXTRA).replace("{{MODALITY}}", MODALITY_SENTENCE)
            .replace("{{DATE_EXTRA}}", DATE_EXTRA).replace("{{ALIAS}}", ALIAS_SENTENCE))


PROMPT, ROOTS_PROMPT, LINKS_PROMPT, BACKFILL_PROMPT = (_fill_shared(t) for t in (PROMPT, ROOTS_PROMPT, LINKS_PROMPT, BACKFILL_PROMPT))

SYSTEM_LINES = {
    "roots": "You extract objects from one note. Reply with JSON only.",
    "subtypes": "You refine object types in one note. Reply with JSON only.",
    "links": "You extract links, values and dates from one note. Reply with JSON only.",
    "backfill": "You extract objects and links of new types from one note. Reply with JSON only.",
    "second_look": "You decide whether objects found in one note are individuals already known. A shared common word or kind is not enough. Reply with JSON only.",   # SPEC-069 amendment 28, revision 2; amendment 29, revision 3
}
STAGE_PROMPTS = {"roots": ROOTS_PROMPT, "subtypes": SUBTYPES_PROMPT, "links": LINKS_PROMPT, "backfill": BACKFILL_PROMPT,
                 "second_look": SECOND_LOOK_PROMPT}
STAGE_PLACEHOLDERS = {
    "roots": {"registry": "{{REGISTRY}}", "pending": "{{PENDING}}", "do_not_propose": "{{DO_NOT_PROPOSE}}",
              "candidates": "{{CANDIDATES}}", "seeds": "{{SEEDS}}", "recorded_meeting": "{{RECORDED_MEETING}}",
              "eligible_text": "{{NOTE}}"},
    "subtypes": {"subtree": "{{SUBTREE}}", "objects": "{{OBJECTS}}", "pending": "{{PENDING}}",
                 "do_not_propose": "{{DO_NOT_PROPOSE}}", "eligible_text": "{{NOTE}}"},
    "links": {"objects": "{{OBJECTS}}", "link_types": "{{LINK_TYPES}}", "pending": "{{PENDING}}",
              "do_not_propose": "{{DO_NOT_PROPOSE}}", "eligible_text": "{{NOTE}}"},
    "backfill": {"new_types": "{{NEW_TYPES}}", "known": "{{KNOWN}}", "eligible_text": "{{NOTE}}"},
    "second_look": {"pairs": "{{PAIRS}}", "eligible_text": "{{NOTE}}"},
}
STAGED_STAGES = ("roots", "subtypes", "links")
ROOTS_STAGE_BLOCKS = ("registry", "seeds", "recorded_meeting", "candidates", "eligible_text")   # kept in `draft_blocks`
EMPTY_BLOCK = "(none)"


def stage_digest(stage: str, prompt: str | None = None) -> str:
    return sha256_hex(STAGE_PROMPTS[stage] if prompt is None else prompt)


def staged_digests() -> dict:
    return {stage: stage_digest(stage) for stage in STAGED_STAGES}


def staged_digest() -> str:
    """A staged run's `prompt_digest`: the SHA-256 of the roots, subtypes and links digests joined by line feeds."""
    digests = staged_digests()
    return sha256_hex("\n".join(digests[s] for s in STAGED_STAGES))


def stage_block(text: str) -> dict:
    return {"text": text, "sha256": sha256_hex(text)}


def render_stage(stage: str, blocks: dict, registry_version: str, root_name: str | None = None) -> str:
    """One pass's request text: its prompt with the registry version, the root's name and the pass's stored blocks."""
    text = STAGE_PROMPTS[stage].replace("{{REGISTRY_VERSION}}", registry_version)
    if root_name is not None:
        text = text.replace("{{ROOT}}", root_name)
    for name, placeholder in STAGE_PLACEHOLDERS[stage].items():
        text = text.replace(placeholder, blocks[name]["text"] if name in blocks else EMPTY_BLOCK)
    return text

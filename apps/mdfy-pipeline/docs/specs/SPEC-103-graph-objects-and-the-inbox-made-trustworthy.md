---
id: SPEC-103
title: Graph objects and the owner's inbox made trustworthy — tasks with a doer, spelling variants of a person, names without hashes, file mentions, and an inbox that says what it waits for
roadmap: R-07
status: ready
created: 2026-12-14
updated: 2026-12-14
---

**Status: ready (read 2026-12-14: round 1 not ready with 8 blocking findings, all resolved; round 2 one blocking finding, resolved).** Amends, by reference and without editing them,
[SPEC-069](SPEC-069-the-graph-module-extracts-matches-and-writes-objects-into-a-test-lake.md) (the run, matching, the second look,
the batch), [SPEC-074](SPEC-074-new-types-through-the-owners-inbox-and-extraction-in-stages.md) (the staged prompts, the inbox's
keys, the fill and the backfill), [SPEC-096](SPEC-096-object-extraction-is-a-harness-draft-from-the-enrich-header-then-review-passes.md)
(the Harness passes, their prompt and the host's check) and [SPEC-101](SPEC-101-the-inbox-of-proposed-types-is-a-page-of-the-app-and-tools-of-its-mcp.md)
(the inbox page). Built in the order A to F; each part is accepted on its own criteria.

## Why

The persona run of 2026-12-11 (Harness route, extractor 3.11.6, 17 invented notes, Flash) found 45 of 45 reference objects with
0 wrong merges, but its precision was 0.193: 179 Task items for 11 reference tasks, 155 of them matching none, most in chats with
AI assistants and in plans; 15 wrong links. The owner's rules for this line: a Task is only an assignment with a concrete doer
(SPEC-069 amendment 35); one list of types whose built-in part reads like the grown part; a mention of a file is a link to the
real file in the Lake; no code merges two objects on spelling alone; a person decides on the inbox; no status is changed by code;
dropping a whole kind of item needs the owner's word.

## What the code is today (read at `edc0298`, 2026-12-14)

Checked in the code and in the 2026-12-11 drafts.

- **The Task rule reaches the model only as the registry's one-line definition** (`extraction/registry_view.py` `DEFINITIONS["task"]`):
  inline in the direct route's prompts, as one row of `REGISTRY.md` on the Harness route. No prompt paragraph states it; the
  Harness `DRAFT` paragraph calls every task a header row names "a candidate item". No code checks that a Task has a doer, that an
  `assigned_to` is grounded, or anything else task-specific: `passes.screen` and `HarnessRoute._checked` drop only structure and
  unfound quotes; `tasknames.py` only warns. `assigned_to` runs from a task to a person only (`registry/base.toml`).
- **In the 2026-12-11 drafts** 149 `assigned_to` items exist for 179 Tasks (169 of them `new`); 108 point to the owner (K-0000), and
  33 new Tasks have none. No `participant_of` link points to an item typed Task: of the 107 `participant_of` links, 51 point to Work
  items, 37 to meetings and 19 to projects. Among the Work items are commitments the scorer matched to reference tasks ("демо
  первого агента", "материалы к первому занятию", "Разбор домашек от Алии"): the model typed them Work and linked their doer by
  `participant_of`, which A1 asks it to give as a Task with an `assigned_to`.
- **A replay of A3's rules as written below** on the 2026-12-11 drafts (offline, by the Architect; to be confirmed in acceptance):
  10 notes have turns (the five AI-assistant chats and the five Telegram chats); rule 1 drops 2 of the 41 `assigned_to` links to
  persons other than the owner, both in the investment memo (a report, "На встрече разобрала их пайплайн до винтика", and a
  description, "всех крупных клиентов закрывал сам"), none in a chat and no reference link (`c_arman_proto` → Арман and
  `c_ups_mb2` → Ильяс are kept); rule 2 drops 48 owner links of the 68 new owner-assigned Tasks in notes with turns, all in the AI
  chats; rule 3 then drops those 50 Tasks and the 33 that had no `assigned_to`, 83 of 169 new Tasks. No Task the scorer matched to a
  reference task is among them, with one exception to watch: in the stream-3 retro the Task "прислать разбор домашних заданий" (the
  action of reference task `c_s3_review`, whose doer Алия the note names) has no `assigned_to` in the draft, so rule 3 drops it unless
  the model now gives the link A1 asks for. On the seven notes of AC-6 the rules drop 62 Tasks, none matched.
- **A spelling variant of a known person is not a candidate.** "Айгерим Сапарова" / "Айгерем Сапорова" give the Latin keys
  `aigerim saparova` / `aigerem saporova`: no shared word, trigram similarity 0.478 < `NEAR_THRESHOLD` 0.6 (`index.near`). A `new`
  item with no hit ends `new` with no pair (`matching.decide`); the second look is asked only about round 1's refusals (`run.py`).
  A near candidate the block did offer, and the model called `new`, also stays `new` with no pair.
- **A recorded meeting with no title and no date is named `Meeting <12 hex of the content ID>`** (`batch.meeting_name`), written to the
  Lake and never renamed; its index row (`idx_objects`, ref `meeting:<content ID>`) holds the same name and one `idx_keys` name row.
  The Harness route shows that name as `M-REC`. A fill or backfill names a content it makes by its content ID (`batch.build`,
  `source_name`), since it has no file name. Amendment 35's content rename changes only the Lake: a content has no `idx_objects` row.
- **Inbox keys** (`inbox/service.py` `_default_key`) come from the loosened Latin key: Collection → `colection`, Company → `compani`.
- **Built-in type names** are lowercase in the app: `apps/web/src/schema.ts` `builtInTypes`, and the `builtIns` map of
  `buildGraphModel` in `apps/web/src/graphView/model.ts` (the values of its `BUILT_INS` are never read).
- **The Apply dialog** (`apps/web/src/inboxPage.tsx`): the legend "Choose how to apply" already stands above the two radios; the
  confirm button is disabled until a way is chosen and is labelled only "Apply" (`inboxWords.ts` `applyButtonWords(undefined, preview)`),
  with no word next to it. The dialog's foot holds Cancel, then the confirm button.
- **The Lake and a file object.** A file is an object of the recorded type `#file`, not a built-in object (`isSystemObject` holds only
  the built-in IDs). `Values.add` checks the property, the relation class and the trash, never the subject's type; the graph's entry
  only logs `TYPE_UNEXPECTED` for a subject outside the class's subject types. So the graph may write a link whose subject is a file.
  The empty-object trash takes only objects this module made (`emptied.py`, condition (a)), so never a file. The Lake's MCP has no
  event reader: an object is read with `get_object`.
- **The server's relay** (`apps/server/src/GraphRun.ts` `graphFields`) keeps an integer under any key, and a code word only under a
  key of `codeKeys` (`reason` is one).
- **Cost.** A Harness note run makes up to 3 passes; in the 2026-12-11 run every pass 2 reported a change, so pass 3 ran on 17 of 17
  notes, cost USD 0.505 of 1.324 (38 %), and ended `no_output` on 3 (`answer_cut`, `harness_budget`, `harness_worker_exit`). On the
  62,632-character invented note of 2026-12-10, pass 1 cost 0.0285, pass 2 0.1403 (kept), pass 3 0.1718 and kept nothing (stopped
  by the pass share).

## What we build

### A. A Task has a doer (prompt and code)

**A1, prompt (both routes).** Two constants. `prompt.TASKS_WHAT`, verbatim:

> Tasks. A Task is one action that a definite doer took on, promised, was asked or agreed to do, or that the owner of the notes set
> himself as a to-do; it is a task whether still open or already done. Its doer is a person, or the organisation or team the note
> tasks. These are not tasks: advice, a suggestion, a recommendation, an option or a plan of steps that an assistant, an author or
> anyone offers the reader, unless the note shows that a doer took that step on (then quote where he takes it on); a heading, a
> topic, a list title or a section of a plan; a deal, a round, an investment or a decision; an action only reported as done that the
> note does not say was promised, asked or agreed; waiting for what someone else will deliver, whose doer is the one who delivers it.
> When the note names no doer, give no Task item.

and `prompt.TASKS_LINK`, verbatim:

> Every Task item has an assigned_to link to its doer, K-0000 for the owner's own to-do or promise, and the quote of that link shows
> who is tasked: it names the doer, or it is the doer's own words in a chat or words said to him there, or, for K-0000, the owner's
> own words or his to-do list.

`prompt.TASKS = TASKS_WHAT + " " + TASKS_LINK` (one paragraph). `TASKS` is inserted, the same text once each, into `prompt.PROMPT`
(after the paragraph that starts "Names."), `prompt.LINKS_PROMPT` (before the paragraph that starts "Every item has a `quote`"), and
the Harness template (`harness/passes.py` `template`, in `head` right after `ATTRIBUTION`, for the draft and the review, not when
`backfill` is true). `prompt.ROOTS_PROMPT` takes `TASKS_WHAT` alone, after its "Names." paragraph: that stage is told links come in
a later step, so it is not asked for one. A test pins that each of the four holds its text exactly once. `SUBTYPES_PROMPT`,
`BACKFILL_PROMPT` and `SECOND_LOOK_PROMPT` are unchanged.

**A2, the review's task line (Harness).** A new constant `REVIEW_TASK_TASKS` is appended to `REVIEW_TASK` as its last bullet in
the review template when `backfill` is false, never in a backfill review (which holds no Tasks rules and is not task-checked), verbatim:

> - Check every Task item by the Tasks rules above: delete a Task that is advice, an option, a heading, a deal, or an action only
> reported as done that the note does not say was promised, asked or agreed; give each Task you keep an assigned_to link to its doer
> whose quote shows who is tasked. For a row of REMARKS.json with reason task_without_doer, doer_not_in_quote or
> owner_task_from_assistant, write the Task again only with such a link.

In `REVIEW_FILES` the text `quote_not_found (the quote does not occur in SOURCE.md within one stretch); answer_cut` becomes, verbatim:
`quote_not_found (the quote does not occur in SOURCE.md within one stretch), task_without_doer (a new Task with no assigned_to link;
it left with its links, values and dates, which carry the same reason), doer_not_in_quote (an assigned_to whose quote and whose Task's
quote neither name its doer nor lie in a chat where he speaks), owner_task_from_assistant (an assigned_to to K-0000 whose quote and
whose Task's quote both lie in an AI assistant's turns of a chat); answer_cut`. `REVIEW_FILES` stays one text for both reviews: in a
backfill review the three reasons never occur, since the fill and the backfill are not task-checked.

**A3, the host's task check (code, both routes).** A new module `extraction/taskcheck.py` with one pure function
`check(items, *, ranges, registry, labels, index, eligible, mentions=()) -> Checked`, where `ranges` maps an item ID to the byte range of its found
quote (only items whose quote was found are in it), `labels` maps a label to a known object ID, `eligible` is the note's
`EligibleText`, and `mentions` is the note's header mentions as the run resolves them, `[(name, type key)]` (`Seeds.mentions` with the
registry view's `resolve_object_type`). `Checked` holds the drops `[(item id, reason)]`, `turns` (the number of turn lines when the
note has turns, else 0) and `assistant_turns` (the number of those lines whose speaker is an assistant, else 0; amendment of 2026-12-14
after acceptance (2)).

*Words.* Two texts *meet* when a word of one and a word of the other share a key: the normalised, Latin or stem key of the word, as
`tasknames._word_keys` builds them (so a declined form meets). A *form* of a person is, for an object item, its name, aliases and
`given`, plus the known object's strong forms when its `match` is a label; for a label, the known object's strong forms. The owner's
forms are the strong forms of the index's owner object (K-0000). A speaker *meets* a set of forms when every word of the speaker
meets a word of one of those forms.

*Turns* (`taskcheck.turns(eligible, owner_forms, products, persons)`). A *turn line* is a match of
`TURN_LINE = r"^(?:\*\*(?P<b>[^*:\n]{1,40}):\*\*|\[(?P<t>[^\]\n]{1,40})\][ \t]*(?P<p>[^:\n]{1,40}?):)"` (multiline) in the text of a
segment of `eligible.segments`, and only when its speaker, the group `b` or `p` trimmed, has 1 to 4 words (a longer group makes no
turn line) and, in the bracket form, the group `t` holds a digit (a timestamp, never a to-do box). Its position is
`segment.byte_lo + len(segment.text[:match.start()].encode("utf-8"))`, the offsets of `quotes.find`'s `byte_range`. A speaker is,
in this order:

- the *owner* when it meets the owner's forms;
- else *other* when it meets the forms of one person (`persons`, one list of forms per person): an object item of the answer whose
  type is person or under it and whose `match` is not K-0000 (its name, aliases and `given`, plus the known object's strong forms when
  its `match` is a label), a known person other than the owner named by a label of the answer (its strong forms), any known object of
  the object index other than the owner whose type is person or under it (its strong forms), or a header mention whose type is person
  or under it (its name);
- else an *assistant* when it meets the forms of one product (`products`): an object item of the answer whose type is product or under
  it (its name and aliases), a known product named by a label of the answer (its strong forms), any known object of the object index
  whose type is product or under it (its strong forms; amendment of 2026-12-14 after acceptance: an AI chat whose answer makes no
  item for its assistant left the assistant's advice to the owner), or a header mention whose type is product or under it (its name);
- else *other*.

(Amendment of 2026-12-14 after acceptance (2).) On a store that knows no product, the first chat with an assistant gave the assistant's
"держи шаблон" to the owner as his Task: the answer made no item for the assistant, and nothing else named it a product. The header
mention is that signal: Enrich's format-2 header (SPEC-097) types each name it gives from the registry's type list, and the graph keeps a
mention only when its name occurs in the eligible text (`note._harness_note`), so the signal reads nothing outside the eligible text and
sends nothing. The person check comes before the product check, so a speaker whom anything names a person (a colleague called Алиса while the store knows a product "Алиса", say)
is never an assistant, whatever the products. A speaker that nothing names as a person or a product is *other*: the absence of a person
is never evidence of an assistant, since on a fresh store the answer may give no item for a colleague who only asks the owner for
something, and his request must keep the owner's link. Three other signals are not used. The source file's front matter (a `source`
or `participants` field) lies outside the eligible text, which SPEC-069 never reads, and its values are an exporter's own words.
A list of assistant names in code is a word list, which the owner's standing rule excludes; it would also need upkeep as assistants
appear and would take a person named like one (Claude, Алиса) for an assistant. A note's type (`chat`, `correspondence`) is the same for
a chat with a person and one with an assistant. The rule assumes that an exported AI chat labels the owner's turns with his name or
alias and the assistant's with its name, as the invented exports do. When the owner's turns are labelled otherwise ("User", "You"), the
note has no turns and rule 2 keeps every owner link. When the header is format 1 (no typed mentions, the default today), or Enrich gives
the assistant's name no type, a speaker that neither the answer nor the store knows as a product stays *other*, and its advice to the
owner is kept as his Task (owner question Q3). Replayed offline on the 2026-12-11 drafts with their format-2 headers, the five AI
chats have assistant turns from the header alone, on a store that knows no product and with the answer's product items removed. None
of the five Telegram chats has an assistant speaker, and rule 2 drops the same 48 owner links as before.

A note *has turns* only when it holds a turn line of the owner and a turn line of another speaker. A turn runs from its
line to the next turn line or the end of the eligible text; a position lies in the turn whose line is the last at or before it, and
before the first turn line it lies outside turns. A note without turns has no turns for rules 1 and 2.

The rules, in this order, over the items not already dropped; a link whose quote was not found (not in `ranges`) is neither checked
nor counted as left:

1. **Doer grounding**, reason `doer_not_in_quote`. An `assigned_to` link whose `to` is a person other than the owner (an object item of
   type person or under it whose `match` is not K-0000, or a label of a known person other than K-0000) is kept when its own quote or
   its Task item's quote meets a form of that person, or when the note has turns, one of the two quotes lies in a turn, and a speaker
   of the note meets the person's forms (the doer speaks in the chat: his own promise, or a request said to him). Otherwise it is
   dropped. No grounding by name is asked for the owner: his to-dos and promises rarely name him (`task-doers/owner-todo.md`). A link
   to an organisation or team is not checked by this rule.
2. **The owner and an assistant's turns**, reason `owner_task_from_assistant`. An `assigned_to` link to the owner (K-0000, or an object
   item whose `match` is K-0000) from a Task item whose `match` is `new` is dropped when its own quote and its Task's quote both lie in
   turns of an assistant. A quote in the owner's turn, in another person's turn or outside turns keeps the link.
3. **No doer**, reason `task_without_doer`. A Task item (type task or under it) whose `match` is `new` and from which no `assigned_to`
   link is left is kept with its links, values and dates and marked `doer_not_named`; only its `assigned_to` links to what cannot be a
   doer are dropped, with the dates about those links. A Task whose own quote lies in an assistant's turn is dropped with every link,
   value and date about it, each with the same reason. A kept Task that no stored fact is about stays in the draft only, with the same
   reason. An `assigned_to` link counts as left when its `to` can be a doer: the owner, or an object
   (an item of the answer or a known object named by a label) whose type is person or organization or under one of them, or whose
   type is not a type of the registry (a proposed type, which may be a team; a proposed subtype is judged by the root it is
   proposed under, so one under product, work or content is not a doer). Its later range verdict does not matter: a Task whose
   doer is an organisation or team keeps the Task (on the staged route the range check, which runs after this check, then marks
   that link `out_of_range` as today, and it makes no claim). A link to an object of another registry type (a product, a work, a
   content and the rest) is not a doer: amendment 35's doer is a person, team or organisation (amendment of 2026-12-14 after
   acceptance (3): an AI chat's answer gave the advice Task one link, to the assistant as a product, and kept it). A Task whose
   `match` is a label (a known task) is exempt.

On the **direct route** (single and staged) `run.py` calls it right after step 10 (quotes), before the concept bar and the range
check, with `ranges` from the items whose `quote_found` is true, `labels=block.labels`, `eligible=read.eligible` and `mentions` (the run's resolved header mentions of step 5); a dropped item
gets `dropped: <reason>` as other dropped items do, so it is neither matched nor claimed. On the **Harness route**
`HarnessRoute._checked` keeps `found.byte_range` per item in its quote loop, calls the check after that loop with
`labels=task.label_map.labels`, `eligible=task.read.eligible`, `index=task.index` (`PassTask` gains `index`, set in
`assemble.note_task`) and `mentions=task.read.seeds.mentions(task.view.resolve_object_type)` (amendment of 2026-12-14 after acceptance (2)), marks each dropped item `dropped: <reason>` in `validated.items` (so the published answer carries the mark),
adds the dropped IDs to `gone`, and appends one `Remark(kept=False)` per dropped item with its reason and place, so the pass's
`HARNESS_ITEM_REMARK` rows and the next review's `REMARKS.json` show them. The published answer still goes through `run.py`'s call,
which skips what is already dropped. The fill and the backfill are not checked.

Log: event `TASKS_CHECKED` (level 7, stage `extract`), once per note run, written by `run.py` only: `run`, `tasks` (Task items
checked), `turns`, `assistant_turns` (amendment of 2026-12-14 after acceptance (2)), `task_without_doer`, `doer_not_in_quote`, `owner_task_from_assistant` (items whose `dropped` is that reason,
whether the Harness check or `run.py`'s call marked them; dependents not included), `dependents_dropped` (counts only).
`NOTE_RUN_FINISHED` and the output line gain `tasks_dropped` (Task items dropped for the three reasons). All new fields are
integers, which the server's relay keeps.

**A4, `participant_of`.** The registry is left as it is. Narrowing `participant_of` to meetings and projects would drop its 51 links to
Work items, a kind of link the owner may want: owner question Q1. No code check of `participant_of` is built: no such link points to
an item typed Task in the evidence; the commitments it links as Work are A1's to make Tasks.

### B. A spelling variant of a known person goes to the second look

- **The predicate** `normalize.spelling_variant(a, b) -> bool` on two Latin keys as stored (`latin_key`, after loosening): true when
  both have the same number of words, 2 to 4; some one-to-one pairing of their words (at most 24 pairings, tried in full) has every
  pair within its bound; and at least one pair is not equal. The bound is the optimal-string-alignment distance (restricted
  Damerau-Levenshtein) by the longer word of the pair: 0 under 4 letters, at most 1 for 4 to 7, at most 2 for 8 or more
  (`VARIANT_MIN = 4`, `VARIANT_LONG = 8`, `VARIANT_MAX_WORDS = 4`).
- **A near candidate.** `ObjectIndex.near` keeps a row also when `spelling_variant(latin, other)` holds, with its trigram score, for the
  person type only.
- **The second look** (an amendment of `matching.decide`'s rule that a `new` item, one the block offered included, stays `new` with no
  pair). In `decide`, a person item that reaches the end with no pick taken and no rule hit (the branch that today makes it `new`,
  checked before `_cut_matches`) looks for known persons, the owner excepted, any of whose strong forms' Latin keys is a spelling
  variant of the item's name's; the first in creation order is the target. `(item, target)` is added to `refusals` with cause
  `spelling_variant`; when it is in `confirmed` the item is `enriched`, layer `second_look`; otherwise it is `unsure` with exactly one
  pair, to the target. This holds whether or not the block offered the target: a target the block did not label is shown to the second look
  under a label made for that request only, never a match label, with its name, aliases and passages limited as for any pair
  (amendment of 2026-12-14 after acceptance: Enrich's header often does not list the person, so the block does not offer
  the variant). A pick of the variant by the model goes through the
  merge guard as any pick does: for a variant the guard refuses it unless the known spelling stands in the quote (cause
  `merge_unquoted`, asked as today). A second-look merge plans its aliases as today (revision 3), so the variant becomes an alias.
- Unchanged: amendment 33 (one-word forms), amendment 38 (given names), the fill and the backfill, `SECOND_LOOK_PROMPT`.
- Logs: `SECOND_LOOK_ASKED` gains `variant_pairs`; `MATCHES_DECIDED` gains `spelling_variants` (decisions of that cause).

### C. No object is named by a hash

- `batch.meeting_name(seeds, content_id, file_name=None)`: the title as today; else the file's name without its last extension,
  followed by one space and the document date as written when there is one; else `Meeting <date>`; else `Untitled meeting`; never the
  content ID; cut to `MAX_NAME`. The file name is the one amendment 35's content name takes (`NoteFacts.file_name`). `run.py` passes it
  in its three calls (the recorded meeting, the staged and the Harness `recorded_name`).
- **A meeting renamed once.** On a full run (`header=True`), when the note's recorded meeting's index name matches
  `^Meeting [0-9a-f]{12}$`, the store step (step 12) calls a new `ObjectIndex.rename(object_id, name, run)`, which sets
  `idx_objects.name` to the new name and replaces the object's one `idx_keys` row of kind `name` by the new name's row (its normalised
  and Latin keys; the index's word map is reset, as `_add_form` does); the old hash form is dropped, not kept as an alias, since a hash
  is never a name. This happens once: later runs find a name that no longer matches and leave the index as it is.
- **The Lake follows on every full run.** On every full run whose recorded meeting has a Lake ID and the ref `meeting:<content ID>`
  of this note, and whose index name is not the hash form, `batch.build` declares `{lake_id, name: <the index name>,
  rename_from: "Meeting <first 12 hex of the content ID>"}`, the hash form computed from `facts.content_id` (no new field).
  `enter._rename` renames the Lake object only while its Lake name is exactly that hash form, as for amendment 35's content, so the
  declaration is idempotent: a Lake write that failed is repaired on the next full run, and a name given in the app is kept. A meeting
  with no Lake ID yet is declared under its index name. Event `MEETING_RENAMED` (level 7, the index's one-time rename): `run`, `object`
  (the index ID), `lake` (true when the meeting has a Lake ID, so a `rename_from` is declared).
- **A fill or backfill content** takes the file's name when the Lake knows it: `inbox/fill.py` and `inbox/backfill.py` fill
  `NoteFacts.file_name` from `source.file_of(client, content_id)` when a Lake client is at hand; `batch.build` uses `content_name` when
  `header` is true or `file_name` is given, else the content ID as today. This supersedes amendment 35's sentence "Fill and backfill
  never rename, and a content they would make is named by its content ID": they still never rename, and a content they make is named
  by its file when the Lake knows it. Fill and backfill never rename a meeting.

### D. The inbox

- **(c) Keys.** `_default_key(name, kind)`: `normalise`, transliterate each letter by `normalize.TABLE` with no loosening, NFKD and drop
  combining marks, map every character outside `[a-z0-9]` to `_`, collapse and strip `_`, cut to 64; a key that starts with a digit
  takes the prefix `type_` for an object type and `link_` for a link class; an empty key is refused `bad_key` as today (the caller may
  give a key). Collection → `collection`, Company → `company`, Соглашение → `soglashenie`. Keys already stored never change.
- **(b) Names.** Display only: "Text", "File" and "Folder" in `schema.ts` `builtInTypes` and in the `builtIns` map of
  `graphView/model.ts` (and its `BUILT_INS` values, kept in step though unread). The Lake's names and IDs and `packages/lake` are not
  touched.
- **(e) Apply.** While no way is chosen the confirm button reads "Choose how to apply" (`applyButtonWords(undefined, preview)`), and
  a hint stands in the dialog's foot between Cancel and the confirm button, "Choose one of the ways above. Nothing is spent until you
  confirm." (`inboxWords.ts` `chooseWayHint`), named by the button's `aria-describedby` and shown only while no way is chosen. No way is
  preselected; the rest of the dialog is unchanged.
- **(d) What deserves a type (prompt).** One constant `prompt.TYPE_WORTH`, verbatim:

  > A new type is for a kind of thing with its own identity that notes name again and of which there can be many, such as a kind of
  > document, event, place, group or tool. An amount, a price, a valuation, a figure, a share, a condition, a term, a risk, a lesson,
  > a topic, a format or an opinion is not a kind of thing but a value or a statement about one: propose no type for it.

  Inserted after the Harness `TYPES` paragraph, after the `ROOTS_PROMPT` paragraph that starts "If the note names a thing that
  matters", and after the `PROMPT` paragraph that starts "If nothing fits". No code gate is built: refusing a class of proposals by
  code needs the owner's word (Q2); a gate on unfound quotes is not needed, since the Harness check already drops such items and the
  2026-12-11 run had 0 unfound quotes. No status is changed by code.

### E. A mention of a file links to the Lake's file

Code only; no model sees the files.

- `process` reads the Lake's file objects once per command (`client.list_objects("system:file")`, not trashed) into `Params.lake_files`
  (`[(lake ID, name)]`); with no Lake client the list is empty.
- On a full run each file other than the note's own has *forms*: its whole name, and its name without the last extension; a form
  counts only when it has at least 4 characters and holds `-`, `_`, `.` or a digit (so "Договор аренды" or "plan" is never a form,
  while "plan.txt" and "smeta-tipografiya-2027" are). A form *occurs* when its case-folded text is found in the case-folded eligible
  text with neither a letter, a digit, `_` nor `-` right before or after it. The files whose forms occur, in the order of their first
  occurrence, at most `LAKE_FILES_MAX = 20` a note, each give one code claim `mentioned_in` from `{lake_id: <the file>}` to the note's
  mention target (the recorded meeting, else the content, as every other `mentioned_in`), rule `file_name_in_text`; its passage is the
  first occurrence, at the byte range where it was found, with the note's own text there (not `quotes.find` of the file's name).
- The graph never declares, creates, renames, retypes or trashes a file; the entry's `TYPE_UNEXPECTED` for a file subject is expected.
  A later run that no longer finds the name withdraws the claim as any code claim. A file trashed while a long command runs gives
  that batch's claim `CLAIM_REFUSED object_not_found` and the command exit 1, as any vanished object does; the next run reads the
  list again. The Lake file and the graph's own Content object of the same note (named by the file since amendment 35) stay two
  objects; only the Lake file gets the link.
- The model is not offered the files: an exact name in the text is what code sees as well as a model, and labels for Lake files would
  change the label map of both routes. An object item the model types File stays `reserved` as today.
- Event `LAKE_FILES_MENTIONED` (level 7): `run`, `files` (listed), `mentioned`, `cut` (over the bound).

### F. The cost of large notes

- **F1, the measurement.** Per note, before (the 2026-12-11 run) and after A to E: `cost_usd`, `tokens_out`, passes run, requests,
  each pass's outcome and cost, from `run_harness_attempts` and `NOTE_RUN_FINISHED`.
- **F2, one change.** Pass 3 does not start when the note's `SOURCE.md` is over `REVIEW_TWO_MAX_CHARS = 30_000` characters
  (`task.base.source_chars`, the figure `HARNESS_PASS_STARTED` logs) and pass 2 was a review that was kept with changes (`described`),
  with at most `REVIEW_TWO_MAX_REMARKS = 5` remarks of `kept: false` in its check (rows that dropped an item, A3's included; rows such
  as `match_unknown` that keep their item do not count). The passes then end and publish pass 2, and `HARNESS_PASSES_DECIDED` gives
  `reason=review_two` (`HarnessRoute._reason` returns it when the skip fired); no new log key, so the server's relay is untouched. An
  `unchanged` pass 2 ends the passes as today, with `reason=unchanged`, whatever the size. It is a host rule, not prompt text, so SPEC-096 (f), which bounds a pass by money, time and the answer
  check, holds. The figure: the only measured note over 30,000 characters (62,632) spent 0.1718 on pass 3 and kept nothing, while
  every persona note (at most 8,530 characters) stays under the bound, so F2 does not touch A's measurement. Whether A alone is enough
  for large notes is not known yet; F2 is built either way, and the bound is one constant.
- **Versions.** `EXTRACTOR_VERSION` 2.11 → 2.12, `STAGED_EXTRACTOR_VERSION` 3.11 → 3.12 (the fill and the backfill take it),
  `ROUTE_VERSION_PART` `.7` → `.8`, so the Harness route is 3.12.8. The template digests, and so `passes_digest()`, change with A1, A2
  and D(d). The bump makes every note run once more at its next update; in a workspace that already holds real notes that is a paid
  rerun, the operator's choice.

## Acceptance criteria

All on invented data. A stand is a fresh copy of the app from this working tree with its Lake marked test, on which the owner is
recorded first (`kos-graph owner`, the persona Даурен Альжанов with the alias "Даурен"), since the owner's tasks and the turns need
him. The cases are the files of
`apps/graph/scenarios/graph-quality/` and `apps/graph/scenarios/task-doers/`, with their `expected.json`; the graph-quality cases run on
two stands (`order` and `order_stand_2` of its `expected.json`).

### AC-1 · A new Task without an assigned_to link is kept and marked, and the review is told why

- **Verified by:** the module's tests with injected answers (checking runs, both routes), and the bundle of one Harness checking run.
- **Passes when:** a new Task with no `assigned_to` is kept with its links, values and dates and marked `doer_not_named`; one from an
  assistant's turn is dropped with its links, values and dates (`dropped: task_without_doer`) and no claim names it; a kept Task that no
  stored fact is about stays in the draft only; a Task matched to a known task with no `assigned_to` is kept; a Task whose only `assigned_to` goes to an organisation is
  kept (staged: that link `out_of_range`, no claim); on the Harness route the next pass's `REMARKS.json` holds a `task_without_doer`
  row for the kept Task, and for a dropped one and each dependent, its `PREVIOUS.json` holds none of the dropped, and the published
  answer carries those as dropped.
- **Trace:** `TASKS_CHECKED doer_not_named=1`, or `task_without_doer=1 dependents_dropped=N` for a dropped Task, once per note run; `HARNESS_ITEM_REMARK reason=task_without_doer`.

### AC-2 · An assigned_to that does not name its doer is dropped, a chat's speaker grounds, and the owner's are judged by turns

- **Verified by:** tests with injected answers on `quoted-request.md`, `meeting-promise.md`, `asked-of-named.md`, `owner-todo.md`,
  `assistant-chat.md`, `deal-not-task.md`, `telegram-promise.md` and `todo-by-tool.md`; tests of `taskcheck.turns`.
- **Passes when:** a link to a person whose link quote and Task quote hold no form of the person, in a note without turns, is dropped
  `doer_not_in_quote`; the declined "Ерлану Бекетову" grounds; a link to the owner is never dropped for grounding; in
  `telegram-promise.md` the link to Ерлан Бекетов from "настроить запись занятий", whose quotes ("Настроишь запись к первому занятию?",
  "всё поставлю и проверю") do not name him, is kept, and so is the owner's link from his own turn; in `assistant-chat.md` a link to the
  owner from a new Task whose quotes lie in the ChatGPT turns is dropped `owner_task_from_assistant`, and one whose link quote lies in
  the owner's turn is kept; in `todo-by-tool.md` (bold product labels and a to-do box) the note has no turns and no owner link is
  dropped. `turns` finds no turn line for a speaker group of 5 words, for "[ ] Notion:" and in a note with only one speaker.
  Amendment of 2026-12-14 after acceptance (2), each with an index that knows only the owner unless it says otherwise:
  (i) `assistant-chat.md` with the answer of the live stand (no product item; Tasks "написать трём выпускникам потока 4 про
  видеоотзывы" in the owner's turn and "держать короткий шаблон письма выпускникам" in the last ChatGPT turn, both assigned to K-0000)
  and `mentions=[("ChatGPT", "product"), ("Даурен", "person")]`: the second Task's owner link is dropped
  `owner_task_from_assistant`, the Task then `task_without_doer`, the first is kept, `assistant_turns=2`; (ii) the same with
  `mentions=()` (a format-1 header): nothing is dropped, `assistant_turns=0`; (iii) the same with the mention typed by a type the
  test registry puts under product: as (i); (iv) a Telegram-form chat in which "Ильяс" writes "Даурен, сделай выгрузку к пятнице" and
  the owner answers "Ок", with a new Task whose link and Task quotes both lie in Ильяс's turn, assigned to K-0000, no item for Ильяс
  and `mentions=()`: the link is kept, Ильяс is *other*; (v) a chat of the owner with "Алиса", the index knowing a product "Алиса":
  with the mention ("Алиса", "person"), or with an answer person item "Алиса", or with a known person "Алиса Ким" in the index, Алиса
  is *other* and the owner's link from her turn is kept; with none of the three she is an assistant (the case the person check cannot
  see, kept as a test so a change of it is seen); (vi) the index knowing a product "Claude" and a person "Claude Varnier": the speaker
  "Claude" is *other*; (vii) a mention typed product whose name the speaker does not wholly meet (speaker "Grok Ильяс", mention
  ("Grok", "product")) leaves the speaker *other*; (viii) a speaker meeting the owner's forms and a product mention is the owner.
  The existing tests of `turns` and `check`, the one of a known product of the index among them, pass unchanged.
- **Trace:** `TASKS_CHECKED turns=… assistant_turns=… doer_not_in_quote=… owner_task_from_assistant=…`.

### AC-3 · The six task-doer cases still give their tasks, on both routes

- **Verified by:** real runs, direct and Harness, of `meeting-promise.md`, `asked-of-named.md`, `owner-todo.md`, `retold-dialogue.md`,
  `calls-to-readers.md` and `quoted-request.md`, read with `kos-graph show` and the Lake.
- **Passes when:** each note's Task count is within its bounds and every `must_include` task is there with its doer; `owner-todo.md`
  gives its two tasks, each with an `assigned_to` to the owner (the Implementer updates that note's line in `task-doers/expected.json`
  and the reading of AC-28 (a) in `scenarios/task-doers-and-source-names.md` to say so); `quoted-request.md` gives its one task, to
  Tobin Vale; `retold-dialogue.md` and `calls-to-readers.md` give none.
- **Trace:** `TASKS_CHECKED` and `NOTE_RUN_FINISHED tasks_dropped=…` on each note run.

### AC-4 · Advice and a deal are not tasks, and a chat keeps its speakers' tasks

- **Verified by:** real runs, direct and Harness, of `assistant-chat.md`, `deal-not-task.md` and `telegram-promise.md` (stand 1); and
  (amendment of 2026-12-14 after acceptance (2)) real runs, direct and Harness, of `assistant-chat.md` alone on stand 3: a fresh stand
  as above, with the owner recorded, whose Enrich writes format 2 with the registry's type list (`MEMORY_OS_HARNESS_NOTE_FORMAT=2`,
  `MEMORY_OS_MENTION_TYPES_FILE` naming the graph registry's `show --json` output); its store knows no product.
- **Passes when:** each gives exactly the tasks of its `expected.json`, with their doers, and none of its `must_not_include`, with one
  allowance: on stand 1, whose notes are format 1, a Task from a ChatGPT turn that `assistant-chat.md` keeps because the answer made no
  product item for ChatGPT is recorded, not failed (the format-1 gap of A3, owner question Q3). On stand 3 `assistant-chat.md` passes
  only as written. When stand 3's header does not type ChatGPT product (read with `harness_note_reader.read_note`), that is recorded
  and AC-2 (i) decides.
- **Trace:** `TASKS_CHECKED` on each note run; `assistant_turns=0 doer_not_in_quote=0 owner_task_from_assistant=0` on
  `telegram-promise.md`; on stand 3 `assistant_turns=2` and, when the answer gives a Task from a ChatGPT turn to the owner,
  `owner_task_from_assistant≥1`.

### AC-5 · The persona bar holds on the direct route

- **Verified by:** a real staged direct run (Flash) of the 17 persona notes on a fresh stand, scored by the persona measurement's scorer
  (kept outside the repository), and a before-run of `edc0298` the same way on a copy of the same instance.
- **Passes when:** found at least 40 of 45, wrong merges 0, duplicate persons 0, reference tasks found at least 7 of 11; each of the
  reference links `assigned_to c_arman_proto → arman` and `assigned_to c_ups_mb2 → ilyas` that the before-run found is found (the
  scorer counts a link in whichever note it is found); no `assigned_to` link to Арман in the chat with Арман or to Ильяс in the chat
  with Ильяс is dropped (`TASKS_CHECKED doer_not_in_quote=0` on the five Telegram notes); and fewer Task items matching no reference
  than the before-run.
- **Trace:** `TASKS_CHECKED` per note, with `doer_not_in_quote=0` and `assistant_turns=0` on the five Telegram notes;
  `NOTE_RUN_FINISHED tasks_dropped=…`.

### AC-6 · On the Harness route the noisy notes lose their false tasks at no higher cost

- **Verified by:** a real Harness run of seven persona notes, `chats/claude-qadam-dd`, `chats/gpt-assistant-hiring`, `chats/grok-homelab`,
  `notes/qadam-memo`, `notes/potok-4-plan`, `notes/sozvon-sanzhar-2026-11-03` and `telegram/aliya`, scored per note and compared with the
  2026-12-11 run (before, on these seven: 124 Task items, 108 unmatched, 3 wrong `assigned_to`, 6 wrong `participant_of`, USD 0.679,
  451,794 output tokens).
- **Passes when:** at most 45 unmatched Tasks in all; at least 6 of the 7 reference tasks the before-run found in these notes
  (`c_term_sheet`, `c_retention`, `c_intro_marat`, `c_s4_demo`, `c_guest_topic`, `c_s4_materials`, `c_ups_mb2`) are found; at most 1
  wrong `assigned_to`; at most 6 wrong `participant_of`; total cost and output tokens not above the before figures. F1's per-note table
  is recorded. The bar of 45 is a target set just under what A3's code alone gives on the before-drafts (108 − 62 = 46, none of the 62
  matched): the prompt of A1 and A2 must remove at least one more.
- **Trace:** `TASKS_CHECKED`, `HARNESS_PASSES_DECIDED` and `NOTE_RUN_FINISHED cost_usd=… tokens_out=…` per note.

### AC-7 · A spelling variant of a known person is asked, never merged by code

- **Verified by:** real direct runs on two fresh stands: stand 1 `variant-known.md` then `variant-same.md`, stand 2 `variant-known.md`
  then `variant-other.md`; tests of `spelling_variant` and of `decide` with injected answers.
- **Passes when:** on both stands the variant reaches the second look, as a `spelling_variant` pair when the model called it `new` or a
  `merge_unquoted` pair when it picked the known person (the merge guard refuses that pick, since "Нуржанова" does not stand in a quote
  that writes "Нуржонова"), and the outcome follows the second look's answer: "same" gives one Person for Сымбат Нуржанова with the alias
  "Сымбад Нуржонова", layer `second_look`; "not same" or a failure gives a new Person "Сымбад Нуржонова" with exactly one
  `possibly_same_as`, to Сымбат Нуржанова, and nothing merges. On stand 2 the answer is not "same" (a merge there is a wrong merge); on
  stand 1 a "not same" is recorded, not failed. The tests cover both causes and both answers. The predicate is true for
  (`aigerim saparova`, `aigerem saporova`) and (`aigerim jumabaeva`, `aigerem jumaboeva`), false for (`alia nurlanova`,
  `alia saparova`), for one-word keys, for keys of 5 words and for equal keys. The tests of amendments 33 and 38 pass unchanged.
- **Trace:** `SECOND_LOOK_ASKED variant_pairs=1` or a `merge_unquoted` pair; `MATCHES_DECIDED spelling_variants=…`;
  `SECOND_LOOK_DECIDED`.

### AC-8 · A meeting is named by its title, else by its file and date, and an old hash name is replaced once

- **Verified by:** a real run of `planerka-potok5.md` on stand 1 (no sentence of it reads as a title; a date it holds may become the
  document date, which only adds that date after the file's name);
  module tests with checking runs: a note whose Enrich header types it `meeting_notes` with a title and a date that do not occur in
  the text, the same note with a title that does occur, and an index meeting named `Meeting 0123456789ab` with and without a Lake ID;
  tests of a fill and a backfill with a Lake that knows the file.
- **Passes when:** in the real run, when the stand's Enrich types the note `meeting_notes` and gives no literal title, the Meeting's Lake
  name starts with "planerka-potok5" and holds no run of 12 hexadecimal characters (otherwise that is recorded and the checking-run
  test decides); in the tests, a non-literal title and date give a name from the file's name, and a literal Enrich title names the
  meeting by that title as today; the hashed meeting is renamed on the next full run, once: its `idx_objects.name` and its one name row
  of `idx_keys` hold the new name, no form of the hash remains, the Lake is renamed (`OBJECT_RENAMED`) only while its name is the old
  one, a meeting the app renamed keeps its Lake name, a later run renames nothing more (no `OBJECT_RENAMED`, no `MEETING_RENAMED`),
  and a Lake whose rename failed in one run is renamed on the next full run; a fill's or backfill's new content takes
  the file's name; no object on any stand of this specification is named by a content ID.
- **Trace:** `MEETING_RENAMED run=… lake=true` once, then none; `OBJECT_RENAMED lake_id=…`.

### AC-9 · A file named in a note links to that file in the Lake, and nothing else of the file changes

- **Verified by:** the real runs of stand 1 with the three files of the folder in its watched folder; each file read with the Lake's MCP
  `get_object` before the first run and after the last; the graph's `run_writes` (`batch_json`) of each run.
- **Passes when:** `afishi-potok5.txt` and `smeta-tipografiya-2027.csv` each hold one Mentioned in link to the naming note's mention
  target (its recorded meeting when the stand's Enrich typed it meeting notes, else its content), quoting the occurrence; `plan.txt`
  holds none; between the two reads each file's name, types and trash state are unchanged and its only new values are those links;
  no batch declares a file's Lake ID or makes any claim with a file subject other than `mentioned_in`.
- **Trace:** `LAKE_FILES_MENTIONED mentioned=1` on the two naming runs, `mentioned=0` on `planerka-potok5.md`.

### AC-10 · The inbox gives readable keys and names and says what Apply waits for

- **Verified by:** tests of `_default_key`; a check in a real browser on a stand whose inbox holds pending entries.
- **Passes when:** accepting "Collection" stores the key `collection` and "Company" `company`; an entry accepted before keeps its key;
  the sidebar and the graph view show "File", "Folder" and "Text"; in the Apply dialog, while no way is chosen, the confirm button reads
  "Choose how to apply" with the hint between Cancel and it, and once a way is chosen the hint goes and the button names the price as
  today; no way is preselected.
- **Trace:** `INBOX_DECIDED` for each accept, its key in the decision row.

### AC-11 · A large note runs two passes when its first review is kept

- **Verified by:** tests with injected pass results; a real Harness run of the 62,632-character invented note.
- **Passes when:** over 30,000 characters, with pass 2 a review kept with changes (`described`) of at most 5 dropping remarks, pass 3
  does not start and pass 2 is published (`reason=review_two`); an `unchanged` pass 2 ends as today (`reason=unchanged`); under the
  bound, with more remarks, or after a failed pass 2, pass 3 starts. In the real run pass 2's remark count is
  recorded; when `review_two` fired, the run costs at most USD 0.20 and publishes the kept answer; when it did not (more than 5
  remarks), the run is judged by the tests alone and its cost recorded.
- **Trace:** `HARNESS_PASSES_DECIDED passes=2 reason=review_two`.

### AC-12 · On the control set the graph answers people and task questions at least as well as before

- **Verified by:** the control set of 2026-12-14 (its `questions.toml`) over the months corpus: a staged direct run of the corpus with this
  build and one with `edc0298`, each on its own copy of the same pipeline instance (the line's before-graph is reused when it is such a
  run); the 10 people and 6 task questions read by hand from the graph alone (`kos-graph show`, the Lake), C6 by hand.
- **Passes when:** over the 16 questions the `must` items present after are at least those before, and the `must_not` items present at
  most those before; C4, C5 and C7 give their assignees as `assigned_to` links and none to the trap person; C6 has no Task with an
  `assigned_to` for the open term-sheet points (board, pro-rata, vesting).
- **Trace:** `NOTE_RUN_FINISHED` and `TASKS_CHECKED` per note of both runs.

## Scope of change

- **May change:** `extraction/` (`prompt.py`, `taskcheck.py` new, `run.py`, `normalize.py`, `index.py`, `matching.py`, `secondlook.py`
  logs, `batch.py`, `commands.py` for the file list, `__init__.py` versions), `harness/` (`passes.py`, `route.py`, `assemble.py`),
  `inbox/` (`service.py`, `fill.py`, `backfill.py`), `apps/web/src/` (`schema.ts`, `graphView/model.ts`, `inboxPage.tsx`, `inboxWords.ts`
  and their tests; `typePicker.tsx` and its test for the same letter case; the locators of `apps/web/e2e/` that name these types),
  the module's tests, `apps/graph/AGENTS.md`, the owner-todo line of `scenarios/task-doers/expected.json`, and
  `scenarios/task-doers-and-source-names.md` (the reading of AC-28 (a)).
- **Must not change:** `registry/base.toml`, `packages/lake/`, `apps/server/src/GraphRun.ts` and its test, the second-look and backfill
  prompts, the fill policy, the Enrich side, any stored key or status, the Harness caps (`NOTE_USD`, `PASS_USD`).
- **Must keep working:** amendments 29, 33, 35 (but for the sentence C supersedes, whose fill and backfill tests change with C), 37, 38
  and 39 with their tests; the SPEC-096 and SPEC-101 tests; `pnpm check` and `pnpm test`; the server's relay of the graph's log lines
  (every new field is an integer, `true`/`false`, an index ID, or a code under `reason`; the new field names are added to `GENERAL` in
  `apps/graph/tests/test_graph_run_lines.py`, one of the module's tests).

## Spend

Estimated for acceptance, on Flash through OpenRouter: AC-5, two direct runs of 17 notes, about USD 0.05; AC-6, seven Harness notes, at
most 0.70 (spend cap 0.80); AC-3 and AC-4 on both routes, about 0.35; Enrich and direct runs of the cases on two stands, about 0.12; stand 3's Enrich and two runs of one note, about 0.03;
AC-11, one large note, at most 0.20 (about 0.34 if pass 3 runs); AC-12, two direct runs of the months corpus, about 0.15 (more if its
notes must be enriched again). About USD 1.58 in all, over two days: inside USD 2 a day and USD 3 for the task.

## Open questions

- [non-blocking] Q1 (owner): narrow `participant_of` to meetings and projects? It would drop its 51 links to Work items (of 107 in the
  2026-12-11 drafts) and needs a registry version written to the Lake. Built default: unchanged.
- [non-blocking] Q2 (owner): may code refuse a type proposal whose name is a value word (price, amount, risk, lesson)? Built default: the
  prompt paragraph of D(d) only.
- [answered 2026-12-14: accept, format 2; [DEC-089](../decisions/DEC-089-an-assistant-in-a-chat-is-known-by-the-note-not-by-a-list-of-names.md)] Q3 (owner; amendment of 2026-12-14 after acceptance (2)): on a format-1 note (the default today), a chat with an
  assistant that neither the answer nor the store knows as a product keeps the assistant's advice as the owner's Task, until a note
  makes that product known. Closing it in code would take a list of assistant names, which the standing rule of no word lists excludes.
  Recommended: accept the gap and let Enrich's format 2 (SPEC-097, the variable `MEMORY_OS_HARNESS_NOTE_FORMAT`) close it where it
  is on; with a list, the owner would also accept its upkeep and a person named like an assistant. Built default: no list.
- [non-blocking] F2 gives up the second review of a note over 30,000 characters on the strength of one measurement; the owner may move the
  bound.
- [non-blocking] For the owner's information: a Lake file and the graph's Content object of the same note stay two objects (E); only the
  file gets the Mentioned in link.

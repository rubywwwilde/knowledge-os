---
id: SPEC-106
title: The answer speaks the question's language, a table in a note reads as text, and the graph is used only when asked or routed and only for the objects the question names
roadmap: R-07
status: ready
created: 2026-12-14
updated: 2026-12-15
---

Changes to search's answer and cut, for task T-119. Parts 1 and 2 are defects the live check of T-118 found. Part 3 carries
out the owner's decision of 2026-12-14, relayed by the product session as "Off by default, narrow, re-measure". Part 4 is
Amendment 1, the owner's word of the same day, "Да, добавляй и поднимай потолок до $8" ("Yes, add it and raise the cap to
$8"): a model decides per question whether the graph is used, and a model selects the facts; both models are open-weight
(the owner's word earlier that day). Part 5 is the measurement. It builds on
[SPEC-091](SPEC-091-search-gets-a-short-answer-written-from-the-found-passages.md) (the answer, its check and script rule),
[SPEC-063](SPEC-063-agents-search-notes-by-words-and-meaning-over-mcp.md) ("Text, coverage and identifiers"),
[SPEC-064](SPEC-064-one-models-file-per-instance-with-keys-by-reference-and-declared-egress.md) (the models file) and
[SPEC-105](SPEC-105-a-question-is-answered-from-the-notes-and-the-graph-together.md) with its Amendments 1 and 2. The
choices later work lives with are in
[DEC-093](../decisions/DEC-093-the-graph-is-asked-for-per-question-and-narrow-and-code-names-the-answers-script.md).

## Current state (read on 2026-12-14 at `2bd0622`)

**The answer's language** (`apps/search/src/kos_search/answer.py`).
- The prompt says "Write in the language of the question, even when the passages are in another language" and that a
  passage's words in its own language stand only inside double quotation marks (`PROMPT_HEAD`, `:59`, `:62`); nothing names
  the language. `PROMPT_VERSION = "a3"`.
- The script rule (`check`, `:537-541`): the question's script is `dominant_script(query)` over all its letters (quoted
  fragments included) when it has at least 3 letters; the answer's is the dominant script of the kept statements and
  `missing`, quoted fragments out; when both exist and differ and the state is `answered` or `not_found`, the answer becomes
  `rejected`, `wrong_language`, and its statements are cleared. `dominant_script` counts letters by the first word of their
  Unicode name. «Какие задачи у Timur Bekov и Aigerim Sadykova?» (13 Cyrillic, 25 Latin letters) is Latin by this rule.
- `missing` is withheld (`missingOutcome` `form`) when it holds a quoted fragment (`:514`), which the prompt's quoting rule
  invites.
- `rejected` has the reasons `all_statements_removed` (`:534`) and `wrong_language` (`:541`). An answer with `answerable`
  true and no statement is `rejected`, `all_statements_removed`, with nothing removed.
- The meaning check's fail-closed removal counts in `removed["meaning"]` (`:520-523`), so the page shows the line "their
  sources say otherwise or less" beside "could not be checked" (`apps/web/src/searchPage.tsx:372-377`).
- The page shows one line for every `rejected`: `rejectedWords` (`apps/web/src/search.ts:451`, used by `stateWordsOf`
  `:480`); a `rejected` answer is remembered in the tab (`rememberWritten` `:439`) and has no "Try again" (`retryable` `:488`).
- Seen live on T-118's months stand: 2 of 5 English questions over Russian notes ended `wrong_language` (read from that
  run's records, kept outside the repository).

**A table in a note** (`apps/search/src/kos_search/cut.py`).
- `cut_semantic` takes a non-recording piece's text as the raw source slice (`pieces_for`, `:590-615`; the unit at `:702`).
  Only a described recording's text is cleaned (SPEC-105 Amendment 2).
- Every Docling base writes a table through `_table` (`apps/mdfy-pipeline/src/memory_os/converters/docling_comparison.py:194-222`):
  a `<table>` line; for a sheet with text a caption `<caption>` + `html.escape(text)` (with `quote=True`, and the text may
  hold line breaks) + `</caption>` (`:200`); per row a `<tr>` line, one line per cell `<th>V</th>` or `<td>V</td>` with an
  optional ` rowspan="N"` then ` colspan="N"` (a spanned cell written once), and `</tr>`; then `</table>`. `V` is
  `html.escape(text, quote=False)` with each line break written `<br>`. A code item is fenced (`_fenced`, `:224-226`) and
  holds raw text. Other Docling text is backslash-escaped Markdown (`_block`, `:251-263`). A picture's base holds Docling's
  items for the picture (a table among them when Docling finds one), then, since SPEC-108, a paragraph
  `Visual transcription (picture N)` and the page model's reading as an escaped paragraph
  (`converters/docling_image_trial.py:410-422`). A Harness note's source is that body.
- A described note's units keep those escapes: `cut_semantic` takes the raw slice with `decoding` `none` (`cut.py:595`,
  `:613`, `:702`), so a unit reads `R\&D` or `INV\_2024\_001`, and a quote the model writes without the backslash fails
  the quote check.
- A Docling base nobody described is cut by `cut_headings` through `clean()` (`:142-149`), which keeps those lines.
- `semantic._table_positions` (`semantic.py:320-350`) gives a later piece of a table, as `lead_in`, every leading row that
  holds a `<th>` cell, one line each (its `<th>` cells joined by ` | `, tags removed, `unescape`d), or nothing.
- SPEC-063 says `decoding` `none` keeps a text note's Markdown and a PDF section body verbatim (`SPEC-063`, "Text, coverage
  and identifiers"); a Docling PDF base is kind `pdf`, decoding `none`, and holds these tables.
- A unit's `text` is stored, indexed, embedded, shown (`lineOf`, `search.ts:297`, one line) and sent to the answer's model; the
  quote check compares with it (`normal.py` `check_form`, which decodes only `&#NN;` of ASCII punctuation and `·`).
  `CUT_VERSION = 13` (`store.py:23`).
- Word tables of the earlier DOCX reader keep `<br>` in Markdown cells (`docx_render.py:588-608`).

**The graph in the answer** (`graph.py`, `answer.py`, the server, the web).
- The child's default is `true` (`answer.py:773`), stated in `apps/server/src/McpAnswer.ts:39-46`, `:171`, `:233`,
  `apps/search/docs/child-interface.md:123`, `docs/mcp-schema.md:242`, `:250`. The server passes `graph` only when given
  (`McpAnswer.ts:295`, `Search.ts:1111`) and labels its own answers (`noPassages`) `off` only for `false` (`McpAnswer.ts:264`,
  `:297`). The page sends `graph: false` only for `graph=0` (`search.ts:376`, `:397`; `searchPage.tsx:75`, `:263`).
- `Answerer.answer` (`answer.py:767-830`): request check, the day cap, the search, the passages, `no_passages`, the job's
  gate, the spend reservation (`:815`), then `call` (`:837`), which reads the graph (`GraphReader.read`, `graph.py:285`, all
  of it inside `GRAPH_DEADLINE = 1.5` s, `:26`) and sends the answer. The meaning check reserves its own ledger row, takes
  its time from what is left of `answer_total`, appends its cost to the answer's and settles (`:888-921`).
- The read loads current assertions only (`graph.py:156-163`); seeds are the named forms and the owner on any first-person
  word, at most 8 (`:520-556`), then the passages' objects; a two-link walk with `VALUES_PER_OBJECT = 4` values after the links
  (`:39`, `:649`); the pipeline's duplicate filter keys on (subject, relation, value) (`:717`); at most 40 facts. The line's
  time part is `moment()` (`:853-863`), which gives nothing when `time_kind` and the dates disagree.
- The graph's rules (`apps/graph/src/kos_graph/rules.py:121-143`): an undated or future-dated assertion is always
  `current`; `superseded` is an earlier value of a single-valued group, or a value of a multi-valued relation that no longer
  holds (ended).
- Search's `rerank` job (Qwen3 reranker in the example models file) runs only on a cloud HTTP provider: a local one is
  `job_not_run` (`apps/search/src/kos_search/jobs.py:140`, `:164`). The `answer` job may be local on loopback
  (`answer.py:132-175`); `model_config.py` refuses a cloud job on the `customer` layer (`customer_layer_cloud`).
- AC-12 of SPEC-105 (2026-12-14, 40 invented questions, months stand): pass rate 0.525 off, 0.500 on; 1,521 facts sent,
  105 cited (T-118's evidence). Read from that run's records outside the repository: a median of 110 facts found; 60
  objects visited on 25 of 40; 18 answers citing no fact; the owner a seed on 22 questions; by kind off → on, multihop
  0.40 → 0.60, provenance 0.00 → 0.50, history 0.67 → 0.00, current 0.60 → 0.40.
- The runner `apps/search/scenarios/graph_compare.py` runs both modes per question (`MODES = ("off", "on")`, `:43`), takes
  `--only`, and stops before a question when spent plus the mean per question would pass `--max-spend` (`:721-727`).

## What we build

### Part 1 · The answer is written in the question's script, and a refusal says why

**One script rule, `script_of(text)`, for the question, the prompt and the answer.**
- A **word** is a maximal run of letters, digits, `-` and `'`; its script is that of its letters (by the first word of each
  letter's Unicode name; `CJK`, `HIRAGANA`, `KATAKANA` and `BOPOMOFO` are one script `cjk`; a name outside `LATIN`,
  `CYRILLIC`, `GREEK`, `ARMENIAN`, `GEORGIAN`, `ARABIC`, `HEBREW`, `DEVANAGARI`, `THAI`, `HANGUL` and the `cjk` family is
  `other`). A word with no letter is not counted. A word is **capitalised** when its first letter is upper-case.
- The words counted are the first of these sets that holds at least 3 letters: (1) the words outside quoted fragments
  (`QUOTED`) that are not capitalised; (2) all words outside quoted fragments; (3) all words. None holds 3 letters: no script.
- The script is the one of the most counted words; a tie goes to the script with more letters among them; a tie of both, or
  the winner `other`: no script.
- Examples: «Какие задачи у Timur Bekov и Aigerim Sadykova?» Cyrillic (задачи, у, и); «Что решили по Knowledge OS pilot?»
  Cyrillic (решили, по against pilot); `potok 4 course plan dates` Latin; `Тимур contract tasks` Latin; `Задачи Timur?`
  Cyrillic (set 3, a tie of words, 6 letters against 5); `Что такое "project plan"?` Cyrillic; `"Поток 4" ok?` Cyrillic;
  `Q3?` none.
- A graph name is not consulted: the script is decided before, and without, the graph.

**The prompt (`PROMPT_VERSION = "a4"`).** When the question has a script, the user message holds, after the question's
line, `Script: <word>` (`Latin`, `Cyrillic`, `Greek`, `Armenian`, `Georgian`, `Arabic`, `Hebrew`, `Devanagari`, `Thai`,
`Hangul`, `Chinese or Japanese characters`); for no script, no line. The language rule says, in meaning (the wording is the
Implementer's): write every statement and `missing` in the question's language and the named script, whatever the passages'
language; the question's language is that of its ordinary words, not of its names; a passage's words in another script stand
inside double quotation marks; `missing` holds no quotation marks and names what is lacking in the question's own words.

**The check.** The rule stays a rule of the whole answer: `answer_script` is computed over the kept statements and
`missing` joined, before any result clears them, by counting only the words outside quoted fragments that are not
capitalised (set 1 of `script_of`, with its tie rules); with fewer than 3 letters there the answer has no script and is not
rejected. The question keeps all three sets. So an English answer made of Russian names, "Owner: Марат Султанов.", has no
script and stands (Amendment 2). A script without letter case (Arabic, Hebrew, Devanagari, Thai, Hangul, `cjk`) has no
capitalised word, so all its words count; when both scripts exist and differ and the
state is `answered` or `not_found`, the answer is `rejected`, `wrong_language`. An answer with `answerable` true and no
statement given is `rejected`, `no_statements`.

**The page's words, per reason** (`apps/web/src/search.ts`). `rejectedWords` goes; `stateWordsOf` gives, in meaning:
- `wrong_language`: "The answer came back in another language than the question, so it is not shown." with "Try again"; not
  remembered in the tab;
- `no_statements`: "The model wrote no statement from the passages." with "Try again"; not remembered;
- `all_statements_removed`: "No statement of the answer could be shown.", followed by the lines that say why.
The meaning check's removal line (`removedMeaningWords`) shows only when the check ran (`checkFailed` false); when it could not
run, only `checkFailedWords` shows.

**Log.** `ANSWER_WRITTEN` gains `question_script` and `answer_script` (the lower-case word, `-` for none) and says
`prompt_version=a4`.

### Part 2 · A table in a converted note is cut into rows of plain cells

**Where it applies.** In a note whose header `kind` is present and is neither `text` nor `media`, outside fenced code. A line
opening with 3 or more backticks or tildes opens a fence, closed by a line of at least as many of the same character. The
fence state at a slice's start is found by scanning from the start of the body the slice is taken from (a described note's
source, a base note's body), never from the fragment's start. A text note's own Markdown and any fenced code keep their bytes.

**The table forms.** Lines are split on LF only; a line holding a CR is of no form. The forms: `<table>` (any attributes),
`</table>`, `<tr>` (any attributes), `</tr>`; a cell line `<th>V</th>` or `<td>V</td>` whose opening tag holds at most
` rowspan="N"` then ` colspan="N"` and whose `V` holds no `<` except `<br>`, `<br/>`, `<br />`; a caption, from a line
starting `<caption>` to the first line ending `</caption>`, holding no other `<`. A **table run** is a maximal run of lines of
these forms. Anything else is not HTML to this rule and is left as it is.

**`cell_text(V)`**: each `<br>` form made one space, then `html.unescape`, then trimmed.

**A run's text** replaces its lines: the cells from a `<tr>` (or the run's start) to the next `</tr>` (or the run's end) make
one line of their `cell_text`s joined by ` | ` (an empty cell is an empty place; a spanned cell appears once); a caption becomes
its lines, each through `cell_text`; tag lines leave nothing; lines are joined by LF. A `|` inside a cell is kept as it is,
so ` | ` in a cell reads as a separator: the text is for reading and search, not parsing. A run whose cells and caption give
no text is left as it stands, so no unit's text is emptied.

Example (a described picture's source, and its unit's text):

```
## Picture 1                      ## Picture 1

<table>                           Item | Qty | Note
<tr>                              Milk | 2 | R&D kitchen
<th>Item</th>                     Bread |  | morning shift
<th>Qty</th>
<th>Note</th>
</tr>
<tr>
<td>Milk</td>
<td>2</td>
<td>R&amp;D kitchen</td>
</tr>
<tr>
<td>Bread</td>
<td></td>
<td>morning<br>shift</td>
</tr>
</table>
```

**The escapes of a described note.** In the same notes, outside fenced code and outside table runs, a non-recording piece of
`cut_semantic` is decoded `backslash` (a backslash before ASCII punctuation removed, SPEC-063's rule), and its unit's
`decoding` is `backslash` (it was `none`): `R\&D` reads `R&D`, `INV\_2024\_001` reads `INV_2024_001`. Since SPEC-090 only a
Docling base is described, and Docling escapes all its Markdown text, so nothing written by a person loses a backslash. An
undescribed Docling PDF base keeps `decoding` `none` and its escapes: its cutter (`cut_pdf`) is not touched here.

**In the cut.** `table_text(text, in_fence)` in `cut.py`, applied to each non-recording piece of `cut_semantic` (then the
backslash decoding above), and in `clean()` before the `backslash` or `entities` decoding, which then applies to the lines
outside table runs only. `clean(raw, decoding, kind, in_fence)`: each caller (`cut_headings`, `cut_office`, `cut_pdf`,
`cut_compact`) passes the note header's `kind` and the fence state at its slice's start. The header
`lead_in` (`semantic.py`) builds each `<th>` cell's text by `cell_text` (other tags removed as today); it stays every leading
row holding a `<th>` cell, one line each, or nothing, so for a header row of `<th>` cells it reads as that row's line.

**What stays.** Every unit's ID, note range, source range, anchor, context and cards; the `decoding` word except as said
above. A described
recording keeps Amendment 2's cleaning. The note, the pipeline and the graph are not touched. Word tables of the earlier DOCX
reader (Markdown with `<br>`) are out of scope.

**`CUT_VERSION = 14`.** An existing index is emptied and filled again at its next start, by cutting and embedding only. While
it refills, SPEC-105 Amendment 2's known limit applies again (a recording's name may go with another note's fact when
transcripts may not reach the answer's model); with the graph off by default it touches only answers that use the graph.

**The join's needle.** A graph fact's quote is a raw substring of the source. Steps 4 (b), 5 and 9 of SPEC-105's join test
two forms, `check_form(quote)` and `check_form(unit_form(quote))`, where `unit_form` drops whole tag lines, replaces each
whole cell line by its `cell_text`, then turns the remaining `<br>` forms into a space, removes a backslash before ASCII
punctuation, and applies `html.unescape`. Either found holds; the answer's quote check compares with the unit's text, which
is the same decoding. A quote that spans two cells in part matches neither, and is counted
`facts_beyond_text`.

**The page.** No change of code: `lineOf` shows the rows on one line, plain cells and separators.

### Part 3 · The graph is off unless asked or routed, and its block holds only facts of the objects the question names

**The decision point** (`answer.py`): `graph_wanted(query, requested, context) -> tuple[bool, str]`. `requested` is the
request's `graph` (`True`, `False` or `None`); `context` is the answer's model context (below). It is called once, in
`Answerer.answer` after the spend reservation, so a model behind it is booked and capped like the answer. The second value
is `graph_decided_by`. Nothing else in the child decides; `_Run.graph_on`, the read and the shape take its first value. Its
body: `requested` when given (`request`); else the router of Part 4 when its job is configured; else `False`
(`not_configured`).

**Before the decision.** An answer that stops before it (not configured, the day cap, `no_passages`, the gate, the
reservation, an unexpected error) labels the graph from the request alone: `true` is `not_read`; `false` and absent are `off`.
`graph_decided_by` is `request` for a given value, `not_configured` without a router, `not_decided` with one. The server's own
answers (`noPassages`) label the same way; it passes `graph` as given and decides nothing.

**The default is off everywhere.**
- Child `POST /v1/answer`: `graph` absent goes to `graph_wanted`; anything not boolean is still `400 malformed`.
- `POST /notes/answer` and MCP `answer`: the description says, in meaning, "true: also use the graph's links of the people,
  tasks, projects, organisations and meetings the question names, each read from a passage the answer returns; false: the
  passages alone; absent: the passages alone, unless this instance has a router, which decides per question". `GraphState`
  `off` reads "the graph was not used: the request, the router or the default said so". `AnswerBody.state`'s `rejected`
  reads "no statement could be shown: see `reason`".
- The web page: `graph=1` in the address sends `graph: true`; without it the page sends no `graph`. `graph=0` is retired: read
  as absent, not rewritten. The kept answer is remembered per question and per `graph=1`; the pressed address keeps `graph=1`.
- Docs: `apps/search/docs/child-interface.md:123`, `:125`; `docs/mcp-schema.md:242`, `:247`, `:250`; `apps/search/AGENTS.md:86`
  (prompt `a4`, the router and the selection); the pipeline's `AGENTS.md` models paragraph (the new job).

**The seeds** (`graph.py`, `seeds`):
- **Named:** the question's named forms, by SPEC-105's rule, in its order.
- **The owner, for the owner's relations only:** a first-person word **and** an owner cue. `FIRST_PERSON` gains `we`, `our`,
  `ours`, `мы`, `нас`, `нам`, `наш`, `наша`, `наше`, `наши`, `нашего`, `нашей`, `наших`, `нашим`, `нашими`, `нашему`, `нашу`.
  The cues match by SPEC-105's kind-cue rule (NFC, `casefold`, `ё` → `е`, word start; `…` a stem, else a whole word), from
  `OWNER_CUES`:

  | Relations taken from the owner | English cues | Russian cues |
  |---|---|---|
  | `assigned_to` | `task…` `assign…` `responsib…` `todo` `todos` `to-do` `to-dos` | `задач…` `поруч…` `ответствен…` |
  | `member_of` | `team` `teams` `colleague…` `member…` `company` `companies` `organisation…` `organization…` `employer…` `staff` `department…` | `команда` `команды` `команде` `команду` `командой` `коллег…` `сотрудн…` `компани…` `организаци…` `отдел` `отдела` `отделе` `отделу` `отделом` |
  | `participant_of` | `meeting…` `call` `calls` `event` `events` `attend…` | `встреч…` `созвон…` `совещан…` `мероприят…` `участв…` `участник…` |
  | `member_of`, `part_of`, `participant_of` | `project…` | `проект…` |
  | `role` (a value) | `role` `roles` `position…` `job` `jobs` | `роль` `роли` `ролью` `должност…` |

  Then the object with `owner = 1` is a seed, with only the relations its cues name. When the owner is also named, it is a
  named seed with all its relations. The owner counts in the 8, after the named seeds.
- **No seeds from the passages**: `graph.seeds.passages` and `seeds_passage` are always 0; the passages' `objects` stay.
- **No seed**: `graph.state` `none_found`, `GRAPH_READ reason=no_seeds`, no block and no links rules; `objects` still filled.

**The candidates** (the walk becomes one step), per seed in seed order, at most 24 (`CANDIDATES_PER_SEED`):
1. its own values first (SPEC-105's value kinds, subject the seed): at most 6 (`VALUES_PER_SEED`; `VALUES_PER_OBJECT` goes),
   ordered by `VALUE_ORDER` then key, current before not current, newest `entry_order` first;
2. then the links touching it at either end (`relation_kind = 'link'`, `value_kind = 'object'`, not in `NOT_HOPPED`; for the
   owner only the cued relations), ordered: sourced in a search passage first, then `LINK_ORDER` then key, current before not
   current, newest first.
An assertion touching two seeds is taken once, at the first. A link to a trashed object is `facts_trashed`, a value of another
kind `facts_kind_other`. No second hop (`depth` 1, or 0 with no candidate); `objects_visited` counts the seeds and the other
ends.

**No longer current.** The read loads `status IN ('current', 'superseded')` (both count toward `too_large`); `withdrawn` and
`contradicted` are never read. A superseded assertion is no longer current: ended or replaced. It is a candidate marked not
current. The passages' `objects` use current assertions only.

**The join and its filters**, as SPEC-105 has them and in its order, with two changes: the needle forms of Part 2, and the
duplicate filter's key, now (subject, relation, value, current), so a current value is never hidden by a sourced copy of the
same value that is no longer current (a value that returned). What passes is a **sendable candidate**.

**The read returns, the answer selects, the read finishes.**
- `GraphReader.read(...)` does, inside `GRAPH_DEADLINE`, the load, the seeds, the candidates and the join, and returns the
  sendable candidates and the seeds. When the read ends there (a fault: `not_configured`, `absent`, `unreadable`,
  `schema_mismatch`, `empty`, `timed_out`, `too_large`; or `reason=no_seeds`), `read` logs `GRAPH_READ` itself, as today;
  otherwise `finish` logs it. Each read logs exactly one `GRAPH_READ`.
- `Answerer` then calls `select_facts(candidates, query, seeds, context) -> list[Candidate]`, outside the graph's deadline.
- `GraphReader.finish(selected)` takes only candidates it gave (by assertion key), in the order returned, at most 12
  (`MAX_FACTS = 12`); each sendable one not taken is `facts_not_selected`. It makes the graph passages in that order within
  SPEC-105's caps (6 passages, 12,000 bytes; a fact past them is `facts_capped`), numbers G1.. in that order without
  re-sorting, and logs `GRAPH_READ`. All selected facts below the caps: `graph.state` `used`; none selected: `none_found`,
  `reason=none_selected`.
- `Candidate`: the assertion key, the subject `{objectId, name, type}`, the relation key, the object or the value with its
  `valueKind`, `validFrom`, `validTo`, `timeKind`, `current`, the seeds it touches, whether its passage is a search passage,
  its rank in the candidates' order, its `quote` through `unit_form` (at most 300 characters), and its `line` (the block
  line below without `[Gn]` and the passage part). Nothing else of the store.
- `Seeds`: the named seeds' Lake IDs in order, the owner's or none, and the owner's cued relations.
- **The model context** `ModelContext`: the operation ID; the seconds left of `answer_total`; `reserve()` (a ledger row under
  the answer job's day cap, reserving the per-answer cap, or none at the cap) and `settle(row, cost)` (books the cost, adds it
  to the answer's costs); the provider session of the answer (SPEC-091 Amendment 2), which the answer, its meaning check and
  its retry share and the router never uses (Amendment 4, Part A). The router and the selector book through it exactly as the
  meaning check does.
- **The code selection** `select_by_code`: round robin over the seeds in seed order, each turn that seed's next candidate, until
  12. With one seed its first 12; two seeds with 6 or more each give 6 and 6. A seed's own values come first. It is today's
  body, and the fallback of Part 4.

**The counters add up**: `facts_found` equals the sum of `facts_trashed`, `facts_kind_other`, `facts_no_source`,
`facts_not_allowed`, `join_none`, `facts_withheld`, `facts_duplicate`, `facts_beyond_text`, `facts_name_withheld`,
`facts_value_withheld`, `facts_not_selected`, `facts_capped` and `facts_sent`.

**The block's line** keeps SPEC-105's form, with a time part always and a status word:
`[G1] task "agree the pilot schedule" — due date: 2026-12-15 | from 2026-11-02 | no longer current | passage 3`.
- The time part is `moment()`; when it gives nothing, `from D` for a `valid_from` alone, `until D` for a `valid_to` alone,
  `D1 to D2` for both, and `no dates` only when both are empty. A date the recording rule withheld counts as empty.
- Then `current` or `no longer current`. At most 300 bytes, names cut as today. The links rule gains, in meaning: a link
  marked "no longer current" ended or was replaced; say so when you use it, and never give it as the present value.
- `graph.facts[]` gains `current: boolean` (required in `McpAnswer.ts`). Every other field of SPEC-105's shape stays;
  `graph.seeds.passages` is always 0.

### Part 4 · Amendment 1 (2026-12-14): a model routes the question, and a model selects the facts

Both models are open-weight, so either can run on the customer's own machine; nothing here is tied to one cloud service. The
models file names them; no model is built into code. The planning session's choice for the stands is DeepSeek V4.1 Flash for
the router and search's Qwen3 reranker for the selection.

**The router: a job `route_question`** of the models file, read only by `model_config.py`, declared like search's `answer`:
- A chat job on `chat-completions` (`[jobs.route_question] use = ["provider:model"]`, an optional `request` table from the
  same closed set). Material: `queries` only; it sends the question and nothing else.
- Egress: a cloud provider needs a search rule (today's form: `text`, `transcripts`, `queries`, `sources = "all"`) to that
  provider that lists the router's model and names the instance's layer, else `job_without_egress`; a local provider on
  loopback needs none. On the `customer` layer a cloud router is refused (`customer_layer_cloud`). The rule's form names
  more than the router sends, so `config check` reports the job by what it sends: in words "route_question sends only the
  question to <provider>", and in the JSON row the material `["queries"]` (`MATERIAL_OF`).
- Caps: none of its own. Its calls are booked in the answer's ledger under the `answer` job's per-answer and day caps,
  through `ModelContext`; a router call exists only inside an answer.
- Keys: `route_question_job(environ)` answers like `answer_job` (provider, protocol, address, model, request, locality,
  origin, layer, `key_env`, the provider's session, settled cost and allowance keys) with `job: "route_question"`, and
  `resolve_key` matches it by that. The child loads it through `models.py` like `answer_job` (absent function:
  `model_not_configured`), and `JOBS_CONFIGURED` gains its state.
- The call: the system prompt (version `r1`, wording the Implementer's) says the graph holds links between people, tasks,
  projects, organisations and meetings with their dates, and asks for exactly one word, `graph` when the question asks about
  such links, who does or attends what, a value's history, or a chain across notes, else `search`; the user message is the
  question. `max_tokens` 16. When the job's `request` table holds none of `reasoning`, `reasoning_effort`,
  `chat_template_kwargs`, the child adds `reasoning_effort: "none"` (a reasoning model given few tokens returns no content);
  when the table holds one, it goes as written and `max_tokens` is 1,024. The router call carries its own provider session, never
  the answer's (Amendment 4, Part A). `logprobs` is never sent (DEC-093 says why). Deadline: the smaller of 4 s and the time left less 1 s; no hedge.
- The reading: the reply's content, trimmed, is exactly `graph` or `search`: `(True or False, "router")`. Otherwise
  `False` and `router_fallback_<reason>`: `format` (any other content), `timeout`, `error` (a provider error or a bad
  answer), `refused` (the key or the gate refused), `daily_cap`, `no_time` (less than 2 s left).
- An explicit `graph` in the request always wins, and no router call is made.

**The selection by the reranker.** `select_facts` scores the sendable candidates against the question with search's
`rerank` job (the same `Reranker`, provider and egress as search's ranking):
- The documents are the first 48 candidates in the candidates' order (`RERANK_FACTS`), each its `line` followed by
  ` — "quote"`. The call is booked through `ModelContext` (purpose `select`); deadline the smaller of 5 s and the time left
  less 1 s.
- Kept: the candidates scoring at least 0.5 (`FACT_SCORE_MIN`), in score order, ties by rank, at most 12. None above: no
  fact, `none_found` with `reason=none_selected`.
- Fallback to `select_by_code` when no rerank job runs or its gate is closed, or on an error, a timeout, a refusal, the
  day cap, or less than 2 s left before the call (no time).
  `facts_selected_by` says which ran: `rerank`, `code_not_configured`, `code_error`, `code_timeout`, `code_refused`,
  `code_daily_cap`, `code_no_time`.
- Recordings: a candidate reaches the reranker only when its fact may go to the answer's model (SPEC-105 Amendments 1 and 2,
  already applied by the join) **and** the rerank job may receive transcripts. A cloud rerank job may (its search rule names
  `transcripts`); a local one may only with the rule of the next point, else it does not run.

**A local provider on the customer's machine.** The models file needs:
- `route_question` on a provider declared `local`, on loopback (`http` or `https` to 127.0.0.1 or ::1 with a port), that speaks
  `chat-completions`, serving an open-weight model (for example a llama.cpp or vLLM server). No egress rule (the question is
  not a transcript). Its `request` table turns reasoning off in the server's own way (`chat_template_kwargs`).
- `rerank` on a provider declared `local`, on loopback, that speaks `rerank`, serving the reranker, and a rule to that
  provider naming only `transcripts`, the layer and `sources = "all"` (SPEC-064's form for a local rule). This specification
  makes the child run such a job (`jobs.py:164` today says `job_not_run`): without that rule it stays not run, with
  `reason=transcripts_not_allowed`. A local provider's key, when it declares one, is resolved as for a cloud one; without one,
  no `Authorization` header is sent. A configured local rerank job also reranks search's own candidates, as SPEC-064 meant;
  a local `sentence-transformers` reranker stays not run, and so does a local HTTP `embed` job (`jobs.py:163-164` serves
  both; only `rerank` is lifted).
- `docs/models.example.toml` shows both blocks, cloud and local.

**The job's state, by purpose.** A router or selection call must not shut what it borrows. `observe` (`jobs.py:428-447`)
gains two rows:

| Purpose | Job | `ok` | timeout | server error, unreachable | bad answer | 401 |
|---|---|---|---|---|---|---|
| `route` | `route_question` | `ready` | counted in a row like `query`: the third makes it `unavailable` | `unavailable` with the cool-down, like `query` | no change | `failed` |
| `select` | `rerank` | `ready` | no change | no change | no change | `failed` |

So a slow or malformed selection never changes search's reranking; only a refused key, which search would meet too, does.
A selection whose call is not made because the job is not `ready` falls back with `code_refused`.

**What a call with no cost figure books** (`cost_of`, `answer.py:870-882`, for every purpose of the child's chat and rerank
calls): a call to a provider declared `local` books 0, whatever it reports, as the local Harness route does (`free: true`);
a loopback provider declared `cloud` (a forwarding proxy) is not local. A cloud call with no figure books as today: the
per-answer cap for a call that may have been paid for, 0 for a refusal or an unreachable provider (SPEC-064's rule that an
unknown cost is never free). The runner counts the calls logged with `cost=-` per purpose and prints them beside the spend.

### Part 5 · The runner and the measurement

**The runner** (`graph_compare.py`):
- `--mode router|narrow|off`, required, one per run: `router` sends no `graph` (and stops with `router_not_configured`
  when an answer's `graph_decided_by` is `not_configured`); `narrow` sends `graph: true`; `off` sends `graph: false`. No mode
  runs unless named.
- `--baseline DIR` reads a saved run's `records.jsonl` (AC-12 of SPEC-105, modes `off` and `on`) and reports per kind
  (`type`) and overall the new mode's pass rate and mean recall beside each old mode, and the owner's bar: the new mode is no
  worse than the better old mode on each kind (yes or no, with the gap).
- Per record: `route` (`graph` or `search`, whether the graph was used), `routeReason` (`graph_decided_by`),
  `factsSelectedBy`, `seedsPassage`, `depth`, and the product cost split `costRoute`, `costAnswer`, `costCheck`,
  `costSelect`, read from the server log's `ANSWER_WRITTEN`, `GRAPH_READ` and `PROVIDER_CALL` (`purpose` `route`, `query`,
  `check`, `select`) by operation ID. The summary adds the four sums.
- The line the judge reads for a `rejected` answer (`REJECTED_LINE`, `graph_compare.py:42`) becomes one per reason:
  `all_statements_removed` "No answer was shown: every statement failed the check against its sources."; `wrong_language`
  "No answer was shown: it came back in another language than the question."; `no_statements` "No answer was shown: the
  model wrote no statement."; any other reason "No answer was shown."

**Comparability.** Two things differ from the baseline besides the graph. Prompt `a4` changes every answer, and the
saved run has no `a4` answer without the graph; so `--mode off` runs again on the 15 moved-kind questions, and the report
reads the narrow and router figures on those 15 against this new `off` as well as against the saved modes. The baseline was
cut at `CUT_VERSION` 13; these runs come after 14 reaches the months stand (the product as it ships). Before the restart the Verifier counts the months stand's units whose `text` holds `<table` or `<td`
(the index's `units` table, by `content_id`) and lists the control set's questions whose `sources` include such a note. The
report gives the bar on all questions and on those without a table note; when the two disagree on a kind, the confound is
named for the owner.

### Log, all together

| Event | Change |
|---|---|
| `ANSWER_WRITTEN` | `prompt_version=a4`; `question_script`, `answer_script`, `graph_decided_by` (codes); `route_ms`, `route_cost`; `reason=no_statements` |
| `ANSWER_REFUSED` | `graph_decided_by` |
| `GRAPH_READ` | logged once per read, by `read` when it ends there, else by `finish`; `facts_not_selected`, `facts_earlier_sent`, `facts_scored`, `facts_below_score`, `select_ms` (counters), `select_cost`, `facts_selected_by` (code); `reason=no_seeds`, `none_selected`; `seeds_passage=0`; `depth` ≤ 1 |
| `PROVIDER_CALL` | `purpose=route` and `purpose=select` |
| `JOBS_CONFIGURED` | the router's state and reason |
| `RERANKER_NOT_CONFIGURED` | `reason=transcripts_not_allowed` |

`Search.ts` changes only its key sets (`:200-237`, the cost rule `:269`): `searchCodes` gains `question_script`,
`answer_script`, `graph_decided_by`, `facts_selected_by`, `router`; `searchCounters` gains `facts_not_selected`,
`facts_earlier_sent`, `facts_scored`, `facts_below_score`, `route_ms`, `select_ms`; the cost rule gains `route_cost`,
`select_cost`. The Implementer checks each against the sets and the relay's reserved keys; a clash is renamed on the child's
side. `Search.ts` belongs to the line that spawns the child (T-115): the orchestrator agrees the change with it. No event holds
a question, a reply of the router, a cell, a quote, a name or a path.

### Spend

The owner raised this line's spend ceiling to USD 8; the coordinator puts what is left for T-119's live runs at about USD
2.92. The judge costs about USD 0.028 per judged answer. Estimate before each run.
- Parts 1 and 2: AC-1, about 12 answers, at most USD 0.03; AC-5 live with the re-embed, at most USD 0.10.
- The router adds one short call per answer with `graph` absent (about USD 0.0002 at Flash's rate); the selection one rerank
  call when the graph is used. A local provider books 0.
- AC-14: router mode on 40 questions, about USD 1.20 (`--max-spend 1.40`); narrow on 15, about USD 0.45 (`--max-spend 0.55`);
  off on the same 15, about USD 0.45 (`--max-spend 0.55`).
- In all about USD 2.55, inside the USD 2.92 left.

## Acceptance criteria

The stands. **Months stand (live):** the planning session's stand on the invented corpus «months», as SPEC-105's, with its
models file's `answer`, `rerank` and `route_question` jobs on their declared providers; invented data only; each live
criterion states its spend before it runs. **Test stand:** SPEC-105's test stand with `scenarios/answer_stub.py` (which
answers the router and `/rerank` too) and its fixture graph store. The suites: `uv run --locked pytest` in `apps/search`
and `apps/mdfy-pipeline`, `pnpm check` and `pnpm test` at the root, `apps/web/e2e/search.spec.ts`.

### AC-1 · Latin-script questions over Russian notes are answered in their script, and a Russian question over a Spanish passage in Russian (live)

- **Verified by:** the months stand over MCP `answer` with `graph: false`: every control-set question whose `script_of` is
  Latin (5 at the round of 2026-12-14), each asked twice; then SPEC-091's AC-4 on its local stand with the invented Spanish
  schedule. Spend: at most USD 0.03.
- **Passes when:** none of the answers is `rejected`; each is `answered` or `not_found` with `answer_script=latin`; every
  quoted fragment is found in its cited passage; SPEC-091's AC-4 passes as written. The question IDs go into the evidence.
- **Trace:** `ANSWER_WRITTEN prompt_version=a4 question_script=latin answer_script=latin graph_decided_by=request`.

### AC-2 · One script rule for the question, the prompt and the answer

- **Verified by:** the suites: `script_of` and the stub's recorded body for «Какие задачи у Timur Bekov и Aigerim
  Sadykova?», «Что решили по Knowledge OS pilot?», `potok 4 course plan dates`, `Тимур contract tasks`, `Задачи Timur?`,
  `Что такое "project plan"?`, `"Поток 4" ok?`, `Q3?`, a Japanese question mixing kanji and kana, and one in a script
  outside the list; then the check with stub answers: Cyrillic to `potok 4 course plan dates`; Russian with Latin names
  unquoted to the first question; Latin with one unquoted Cyrillic name among English words; `missing` with a quotation;
  `answerable` true and no statement.
- **Passes when:** the scripts are Cyrillic, Cyrillic, Latin, Latin, Cyrillic, Cyrillic, Cyrillic, none, `cjk`, none; the
  user message holds `Script: …` exactly for those with a script; the Cyrillic answer is `wrong_language` and its log has
  `answer_script=cyrillic`; the Russian answer with names is `answered`; the Latin one with the name is `answered`;
  SPEC-091's AC-6 third case is still `wrong_language`; the prompt says `missing` holds no quotation marks; the last is
  `rejected`, `no_statements`.
- **Trace:** `ANSWER_WRITTEN question_script=… answer_script=… state=… reason=…`.

### AC-3 · A refused answer says why

- **Verified by:** the test stand in a real Chromium, the stub answering in turn: Russian statements to an English question;
  no statement with `answerable` true; only statements the citation check removes; only checkable statements judged
  `overstated`; only checkable statements with the check answering `500`. "Try again" on the first two. The page's unit tests.
- **Passes when:** the first two show their lines and "Try again", each press sends exactly one `POST /notes/answer`, and Back
  then Forward sends one again; the third and fourth show "No statement of the answer could be shown." then the citation
  line, the meaning line; the fifth shows that line and only the "could not be checked" line; no page shows "The answer could
  not be checked against the passages".
- **Trace:** `ANSWER_WRITTEN state=rejected reason=wrong_language`, `reason=no_statements`, then `all_statements_removed`.

### AC-4 · A table in a converted note is cut into rows of plain cells, and nothing else changes

- **Verified by:** the suites on invented notes: a Docling picture base as SPEC-108 writes it (the picture's items with the
  example's table, then `Visual transcription (picture 1)` and an escaped reading holding `R\&D` and `INV\_2024\_001`), and
  its format-2 Harness note; the table also with a two-line caption holding a quotation mark, a `rowspan="2"` cell, a cell holding ` | `, two leading header rows and a table of
  only empty cells; the same table past 2,000 characters; the base undescribed; a PDF base (kind `pdf`) with a table inside
  fenced code and one outside; a line of the table ending in CR; a text note (kind `text`) with `<div>x</div>` and a
  one-line `<table class="t"><tr><td>a</td></tr></table>`; a described recording; every golden fixture of the cut.
- **Passes when:** the unit's text holds the example's right column, the caption's lines with the quotation mark decoded, the
  spanned cell once, the ` | ` cell as written, and the reading as `R&D` and `INV_2024_001`; the described units say
  `decoding` `backslash`; apart from the unit holding the table of only empty cells, which stays as written, no converted
  unit's text holds `<table`, `<tr`, `<th`, `<td`, `</t`, `<br` or `&amp;`; the second piece starts at a body row and its `lead_in` is the two header
  rows' lines; the fallback unit holds the same rows; the fenced table, the CR line and the text note are byte-identical to
  13, and so is the fenced code's backslash; ID, note range, source range, anchor and context equal 13's for every unit, and
  `decoding` too except the described units of those kinds; the recording's units equal
  Amendment 2's; every golden fixture without a renderer table is byte-identical.
- **Trace:** `NOTE_INDEXED` per note.

### AC-5 · The table's words are found, quoted and joined (suites and live)

- **Verified by:** the suites: a words search and an exact-terms search for a cell word and for `R&D`; stub answers quoting
  `"R&D kitchen"` and `"INV_2024_001"`; graph fixture facts whose quotes are `R&amp;D kitchen`, `morning<br>shift`, a whole
  `<td>…</td>` line, `INV\_2024\_001`, and a part of two cells. Live, after the re-cut: MCP `search` for a word of T-118's invented described picture, then `answer`
  with `graph: true` about one of its cells. Spend: at most USD 0.10 with the re-embed.
- **Passes when:** both searches return the unit; `quotes_found` equals `quotes` in both answers; the first three facts join
  and are sent;
  the escaped quote joins too; the two-cell fact is `facts_beyond_text`; the counters add up; live, the unit's text holds plain rows, its `range` equals
  13's, and the answer cites it.
- **Trace:** `ANSWER_WRITTEN quotes=N quotes_found=N`; `GRAPH_READ facts_beyond_text=1` in the suite.

### AC-6 · `CUT_VERSION` 14 rebuilds the index at the next start, and nothing else

- **Verified by:** the suites (an index of 13 opened by 14); on the months stand its first start after the change, with no
  graph run started from the restart until `VECTORS_FILLED` (the Update graph button not pressed, no `process` run).
- **Passes when:** the index is emptied and every note cut and embedded again; the pipeline's log has no
  `HARNESS_PASS_STARTED` for the restart; `graph.sqlite` has the same SHA-256 before and after.
- **Trace:** `INDEX_PREPARED` with the version change, `NOTE_INDEXED` per note, `VECTORS_FILLED`.

### AC-7 · The graph is off unless a request or the router asks for it, on every entry

- **Verified by:** the test stand without a `route_question` job: the child's route with `graph` absent, `true`, `false`,
  `null`; `POST /notes/answer` and MCP `answer` with absent, `true`, `false`, and `tools/list`; the server-built answers (all
  `filters.fileIds` in the trash; no `answer` job) with absent, `true`, `false`; the page at `?q=…?`, `&graph=1`, `&graph=0`.
- **Passes when:** absent and `false` write from the passages alone, `graph.state` `off`, no `GRAPH_READ`, no block; `true`
  reads the graph; `null` is `400` and `-32602`; the server-built answers say `off`, `not_read`, `off`; `tools/list` and the
  three docs say off by default and name the router; the page sends no `graph`, `graph: true`, no `graph`.
- **Trace:** `ANSWER_WRITTEN graph=off graph_decided_by=not_configured`, `graph_decided_by=request`; `MCP_ANSWER_READ graph=off`.

### AC-8 · One decision point, booked; one selection step, outside the graph's deadline

- **Verified by:** the suites: `graph_wanted` replaced to return `(True, "test")`; the day cap reached before the answer;
  `select_facts` replaced by one that sleeps 2 s then returns the last candidate; by one that returns a foreign candidate
  plus 13 real ones; by one that records its `ModelContext`.
- **Passes when:** the replaced decision reads the graph with no `graph` sent and logs `graph_decided_by=test`, and the
  request's `graph` is read once; the day cap gives the cap refusal with `graph.state` `off`, `graph_decided_by=not_decided`
  when a router is configured, and no router call; the sleeping selector's fact is sent as G1 with no `timed_out`; the
  foreign candidate is ignored and 12 are sent; the context holds the operation ID and a time left below `answer_total`;
  the counters add up in all.
- **Trace:** `GRAPH_READ facts_not_selected=… facts_sent=…`.

### AC-9 · Seeds are the named objects, and the owner only for the owner's relations

- **Verified by:** the suites on SPEC-105's fixture: «Какие задачи у Тимура?»; a question whose only name is "team";
  «Какие у меня задачи?»; "Who is on our team?"; "What did I write about the pilot?"; «Я еду в командировку, что взять?»;
  "What should I do eventually?"; a question naming the owner by name with a first-person word; one naming 8 objects and
  "my tasks"; one naming nobody.
- **Passes when:** the first seeds Timur Bekov only; "team" gets `none_found`; the third sends only the owner's
  `assigned_to` links; the fourth only the owner's `member_of` links; the fifth, sixth and seventh have `owner_seed=False`;
  the eighth sends the owner's links of every relation; the ninth has 8 named seeds and no owner; the last is `none_found`,
  `reason=no_seeds`, with no block and no links rule; `seeds_passage=0` everywhere.
- **Trace:** `GRAPH_READ seeds_named=… owner_seed=… seeds_passage=0 reason=…`.

### AC-10 · The block holds at most 12 facts that touch the seeds, each with its dates and whether it is current

- **Verified by:** the suites on the fixture with: a seed with 30 links and a `state` and a `due_date`; two named seeds with
  10 links each and one link between them; a `due_date` pair (one superseded with `valid_from`, one current); a value that
  returned (current A, an earlier B, and a superseded A sourced in a search passage); an ended `member_of`; a withdrawn link
  and a contradicted pair; a value with no dates; a value of kind `ends` with only `valid_from`; SPEC-105's byte-cap case.
- **Passes when:** by the code selection, the hub sends 12 starting with its `state` and `due_date`; the two seeds send 6 and
  6 and the link between them once; both due dates are sent, lines ending `| current | passage N` and `| no longer current |
  passage N`; the returning value's current A is sent as `current`; the ended link is `no longer current`;
  `facts_earlier_sent` counts them; nothing withdrawn or contradicted is read; the undated value says `no dates`, the `ends`
  value `from D`; every fact touches a seed (`depth=1`); the byte cap binds at the third graph passage; the counters add up.
- **Trace:** `GRAPH_READ facts_found=… facts_not_selected=… facts_capped=… facts_earlier_sent=… depth=1`.

### AC-11 · The router decides for an absent `graph`, falls back to search alone, and is booked

- **Verified by:** the suites with the stub as the router's provider answering in turn `graph`, ` search\n`, `Graph`, an
  empty content, `500`, a hang past 4 s; a request with `graph: false` and `graph: true`; the day cap reached by the router's
  reservation; under 2 s left; a job with `request` `{ chat_template_kwargs = { enable_thinking = false } }`; the job on a
  local loopback provider without a key; `config check` and `route_question_job` on the `customer` layer with a cloud
  provider and with a local one; a cloud provider without a matching rule; one router timeout, then three in a row; a bad
  answer; a cloud reply with no cost figure; a local reply with none.
- **Passes when:** the decisions are graph (`router`), search (`router`), then search with `router_fallback_format` twice,
  `_error`, `_timeout`, `_daily_cap`, `_no_time`; the explicit requests make no router call (`request`); the recorded router
  bodies hold the question alone, `reasoning_effort: "none"` (absent in the `chat_template_kwargs` case, which has
  `max_tokens` 1024), no `logprobs`, and a session header different from the answer's; each call's cost is in the ledger and in the answer's cost;
  the local job runs with no `Authorization` header; the customer cloud job is refused `customer_layer_cloud` and the local
  one is configured; the unmatched one is `job_without_egress`; after one timeout the job is still `ready` and the next
  answer calls it, after three it is `unavailable`; the bad answer leaves it `ready`; the cloud call with no figure books the
  per-answer cap, the local one 0, and a local answer job's own call with no figure books 0 too.
- **Trace:** `PROVIDER_CALL purpose=route`; `ANSWER_WRITTEN graph_decided_by=… route_ms=… route_cost=…`.

### AC-12 · The reranker selects the facts, the code selection is the fallback, and recordings follow the rule

- **Verified by:** the suites with the stub's `/rerank` scoring 30 candidates (15 at or above 0.5); all below; `500`; a
  hang past 5 s; no rerank job; a candidate from a recording with the answer allowed transcripts; a local rerank job with and
  without a rule naming `transcripts`; a select call that times out, one answering `500`, one with a malformed body, each
  followed by a search; the rerank job's gate closed; a cloud rerank reply with no cost figure; a local one with none.
- **Passes when:** 12 are sent in score order, `facts_scored=30 facts_below_score=15 facts_selected_by=rerank`; all below
  gives `none_found`, `reason=none_selected`; the failures and the missing job send the code selection's 12 with
  `code_error`, `code_timeout`, `code_not_configured`; the recording's fact is scored; the local job runs only with the
  rule, else `RERANKER_NOT_CONFIGURED reason=transcripts_not_allowed`, and when it runs search's ranking uses it too; the
  rerank cost is in the ledger; after each failed select call the rerank job is still `ready` and the next search reranks
  (`reranker=used`); the closed gate gives `code_refused` with no call; the cloud call with no figure books the per-answer
  cap and the local one 0.
- **Trace:** `PROVIDER_CALL purpose=select`; `GRAPH_READ facts_selected_by=… select_ms=… select_cost=…`.

### AC-13 · The runner runs one named mode and compares it with a saved run

- **Verified by:** `test_graph_compare.py` with a fake server and log: each mode; no mode; router mode against a log with
  `graph_decided_by=not_configured`; `--baseline` over a fixture `records.jsonl` of `off` and `on`; `rejected` answers of
  each reason; `PROVIDER_CALL` lines with `cost=-`.
- **Passes when:** each mode sends its `graph` as Part 5 says; no mode exits with a usage error and asks nothing; the router
  run stops with `router_not_configured`; each record has `route`, `routeReason`, `factsSelectedBy`, `seedsPassage`, `depth`
  and the four costs; the judge reads the line of each rejected answer's reason; the calls with no figure are counted per
  purpose; the report gives per kind both old modes, the new one and the bar.
- **Trace:** none.

### AC-14 · The kinds that moved, and all 40 with the router, are measured (live)

- **Verified by:** `graph_compare.py` on the months stand after AC-6, the control set, world, judge, scorer and corpus as in
  SPEC-105's AC-12, output outside the repository, `--baseline` that run's records: `--mode router` on all 40
  (`--max-spend 1.40`), then `--mode narrow --only` the 15 of `type` `multihop`, `provenance`, `history`, `current`
  (`--max-spend 0.55`), then `--mode off --only` the same 15 (`--max-spend 0.55`); and the comparability count of Part 5.
  Spend: about USD 2.10.
- **Passes when:** the three runs exit 0 with no `stopped`; every narrow answer and every routed graph answer has at most 12
  facts, `seedsPassage` 0, `depth` at most 1; the report gives per kind both old modes and the new one, the bar, the router's
  choices and reasons, facts sent and cited, the spend split into router, answer, check and selection, the narrow and router
  figures on the 15 against the new `off`, and the bar with and without the table notes. The figures are the result: the owner decides on them whether the router stays on.
- **Trace:** per question `ANSWER_WRITTEN graph_decided_by=router` (or a fallback) in router mode, `graph_decided_by=request`
  in narrow and off mode; `GRAPH_READ` by operation ID.

### AC-15 · Every new log field reaches the server's log, and no text does

- **Verified by:** `Search.test.ts` sending `ANSWER_WRITTEN`, `ANSWER_REFUSED`, `GRAPH_READ` and `PROVIDER_CALL` lines with
  every new field; the test stand's log after AC-3, AC-7, AC-9, AC-11 and AC-12, grepped for the questions' words, the
  router's reply words, a cell's text and a fixture name.
- **Passes when:** no line is rejected, no `RELAY_DROPPED`; the grep finds nothing.
- **Trace:** no `RELAY_DROPPED`.

### AC-16 · The models file declares the router and a local reranker

- **Verified by:** the pipeline's suites and search's contract test on `docs/models.example.toml` and invented files: a cloud
  router with its rule; a local router; a local rerank with and without its `transcripts` rule; `config check --json`.
- **Passes when:** `route_question` is a job with its row in `config check` (provider, model, locality), whose words say it
  sends only the question and whose JSON material is `["queries"]`; the example file loads; the local rerank with the rule is configured and reported "Nothing leaves this Mac" for it.
- **Trace:** `MODEL_JOB_CONFIGURED job=route_question`.

### AC-17 · The suites pass

- **Verified by:** `uv run --locked pytest` in `apps/search` and `apps/mdfy-pipeline`; `pnpm check` and `pnpm test`; the
  web's e2e `search.spec.ts`; `python3 methodology/gm.py check .` in `apps/mdfy-pipeline`.
- **Passes when:** all pass, SPEC-105's tests changed only where this specification changes them, with the new cases of AC-2
  to AC-13 and AC-16.
- **Trace:** none.

## Scope of change

May change:
- `apps/search/src/kos_search/`: `answer.py` (`script_of`, prompt `a4`, `no_statements`, `graph_wanted` and its place, the
  router call, `ModelContext`, the call of `select_facts`, `cost_of` for a local provider, the log); `graph.py` (the load, the seeds, `OWNER_CUES`,
  `FIRST_PERSON`, the candidates, the duplicate key, the needle forms, `read`/`finish`, `select_facts` and
  `select_by_code`, `MAX_FACTS = 12`, the line, `current`, the counters, who logs `GRAPH_READ`); `cut.py` (`table_text`,
  `cell_text`, the fence scan, the backslash decoding of described pieces, `clean()`'s arguments);
  `semantic.py` (the header cell rule); `store.py` (`CUT_VERSION = 14`); `models.py` (`route_question_job`); `rerank.py`
  (a call with purpose `select` and its deadline); `jobs.py` (running a local rerank job on loopback; the two rows of
  `observe`; the new timings); `cli.py`
  (the router job and `JOBS_CONFIGURED`).
- `apps/search/scenarios/graph_compare.py` (the modes, the baseline, the record fields, the rejected lines), `answer_stub.py`; `apps/search/tests/`; `apps/search/AGENTS.md`;
  `apps/search/docs/child-interface.md`.
- `apps/mdfy-pipeline/src/memory_os/model_config.py` (the job `route_question` and `route_question_job`, `resolve_key`, the
  local rerank's transcripts rule) and its tests; `docs/models.example.toml`; the models paragraph of
  `apps/mdfy-pipeline/AGENTS.md`.
- `apps/server/src/`: `McpAnswer.ts` (descriptions, labels, `graph.facts[].current`) and its test; `Search.ts` (the key sets
  and the cost rule only, agreed with its line) and `Search.test.ts`; `SearchRoutes.test.ts` where it checks the default.
- `apps/web/src/`: `search.ts`, `searchPage.tsx`, their tests, `apps/web/e2e/search.spec.ts`. `docs/mcp-schema.md`.

Must not change: anything under `apps/graph/` and the graph store (read, never written); the pipeline's other code and the
notes it writes; the `search` tool beyond a unit's re-cut `text` and the ranking beyond a local rerank job now running;
SPEC-091's citation check and the meaning check `c1`; the ledger's form and the answer's caps.

What this specification changes in SPEC-105 (read through this one): the default of `graph`; "The seeds"; "The walk and its
limits"; "What enters the answer" and "Statuses" (facts no longer current are sent, marked); where the read ends and the
facts are selected; the line's time part; AC-3's "only the current due date appears", AC-4's seeds and limits, AC-8 and
AC-9's labels. SPEC-105's AC-5 and AC-12 stay as run. SPEC-063 gets one amendment line (`decoding` no longer fully describes
`text`).

Size estimate (source / tests, lines): `answer.py` 120 / 220; `graph.py` 170 / 280; `cut.py` and `semantic.py` 70 / 180;
`models.py`, `rerank.py`, `jobs.py`, `cli.py` 60 / 120; `model_config.py` 60 / 120; runner 90 / 120; server 30 / 50; web 50 /
90; docs 60. About 700 source and 1,180 test lines: the Implementer may split it into slices in this order: Parts 1 and 2;
Part 3; Part 4; Part 5.

## Open questions

- [non-blocking] 1. **Rows on lines in the results.** The page shows a passage on one line, so rows run together. Keeping line
  breaks in every passage changes how every passage looks. Recommended: a small follow-up, asked of the owner with a
  screenshot of both.
- [non-blocking] 3. **Whether the router stays on.** It runs wherever `route_question` is configured. The owner decides on
  AC-14's figures whether the stands and installs configure it.
- [non-blocking] 4. **The selection's threshold.** `FACT_SCORE_MIN = 0.5` is a starting value, not a measured one; AC-14's
  `facts_below_score` and cited facts show whether to move it. It assumes probabilities: a local server may return raw scores
  (llama.cpp does), which the validator clamps to 0..1 (`jobs.py:763-776`), so 0.5 then means a raw score of 0.5 and the order
  above 1 is lost, in search's ranking too. A job key declaring raw scores, mapped by a logistic function, is the likely fix,
  once a local reranker is measured.
- [non-blocking] 5. **Logprobs for the router.** Left out (DEC-093). A provider that returns them (a local server) can be
  added later by a job key that declares it, with a threshold measured first.
- Read 2026-12-14 by a Verifier (Opus), confirmation of the second reading: its 2 blocking findings are answered (the `route` and `select` rows of `observe`; a provider declared `local` books 0, and the models file keeps a loopback forwarder `cloud` with `forwards_to`, a `local` one on loopback with no `forwards_to` and no cloud key), the described units' `backslash` decoding stays out of text notes, recordings, fenced code and table runs, and the answers to items 3 to 13 hold; set `ready` with 3 non-blocking notes: SPEC-063's amendment line should also say that a described unit's `backslash` decoding skips fenced code, or a rebuild strips the backslash AC-4 keeps; `clean()` is called from seven places, in `cut_headings`, `office_units`, `table_units`, `slide_units`, `cut_compact` and `cut_pdf`, and each passes `kind` and the fence state; the spend items add up to about USD 2.23 (USD 2.63 at the `--max-spend` limits), not 2.55, both inside the USD 2.92 left.

## Amendment 2 (2026-12-14) · The script instruction is said twice in plain words, and AC-1 names its questions

Read 2026-12-14 by a Verifier (Opus): the one blocking finding is answered (the answer's side counts only the words outside quotes that are not capitalised, under 3 letters no script; checked on invented answers: "Owner: Марат Султанов." none, "The owner is Марат Султанов." Latin, a wholly Cyrillic answer Cyrillic, a Japanese and an Arabic one their own script), the five AC-1 questions are Latin, and the prompt, the quote limit, the `cjk` label and the retry hold; ready, with 1 non-blocking note: Latin terms left unquoted can outvote short Russian prose ("Сервер homelab на hermes, настройка docker и nginx." reads Latin), so a Russian question's answer depends on the model quoting them.

**Why.** AC-1 failed live on the months stand (the stand's `answer` job, DeepSeek V4.1 Flash, temperature 0,
`graph: false`): the five English questions over Russian notes, asked twice each, all logged `question_script=latin`
`prompt_version=a4`; 3 of 10 answers came back wholly Cyrillic (4 statements each) and were rejected `wrong_language`.
Naming the script once, as a `Script:` line under the question, before thousands of bytes of Russian passages, is not
enough.

**Prompt `a5`** (`PROMPT_VERSION = "a5"`; replaces `a4` everywhere this specification says `a4`, the log table and
`apps/search/AGENTS.md` included). When the question has a script (`script_of`, unchanged), one instruction is sent twice:
- **The instruction**, word for word: `Write every statement and missing in <Label> script, the script of the question, even
  when the passages are in another script; names may stay as written, inside double quotation marks.` `<Label>` is
  `SCRIPT_LABEL`'s word (`Latin`, `Cyrillic`, …). `SCRIPT_LABEL["cjk"]` changes from `Chinese or Japanese characters` to
  `Chinese or Japanese`, so the line reads "in Chinese or Japanese script".
- **In the system message**, as its last line, after the rules and the links rules.
- **In the user message**, as its last line, after the passages and, when sent, the links block, after one empty line.
- The `Script:` line under the question goes. The rule that named it (`answer.py` `PROMPT_HEAD`, the language line) reads,
  in meaning: write every statement and `missing` in the language of the question, whatever language the passages are in;
  the question's language is that of its ordinary words, not of its names. The rule that a passage's words in another
  script stand inside double quotation marks stays, and the instruction repeats it: a name is not transliterated, it is
  quoted as written.
- With no script: neither line, and the language rule as above.
- Nothing else of the prompt changes. `ANSWER_WRITTEN` says `prompt_version=a5`.

**The check, on the answer's side** (Verifier's reading of this amendment): `answer_script` counts only the lower-case
words outside quoted fragments; under 3 letters there, the answer has no script and is not rejected (Part 1's check
paragraph says so). The question keeps `script_of` with its fallbacks. A name left in its own script, quoted or capitalised,
is not counted, so the instruction and the check agree. "Owner: Марат Султанов." has no script and stands; "The owner is
Марат Султанов." is Latin and stands.

**A known limit of the quotes** (`QUOTED`, `answer.py:488`): `«»`, `“”`, `„“` and straight `"` pairs are quotes; `‘ ’` and
`「」` are not, so a name inside them counts as words; an odd `"` (`12"`) shifts the pairing of the straight quotes after it.
Accepted: a name is also capitalised, which already keeps it out of the answer's count.

**AC-1, replaced.**
- **Verified by:** the months stand over MCP `answer` with `graph: false`, each asked twice: "Marat contract tasks owner",
  "Qadam term sheet valuation", "potok 4 course plan dates", "homelab hermes setup", "Damu kickoff decisions" (10 answers);
  then SPEC-091's AC-4 on its local stand with the invented Spanish schedule. Spend: at most USD 0.03.
- **Passes when:** 10 of 10 final answers are `answered` or `not_found` with `answer_script=latin`, none `rejected`; every
  quoted fragment is found in its cited passage; SPEC-091's AC-4 passes as written. An answer whose first reply was in the
  wrong script has `retried=1` and a `PROVIDER_CALL purpose=retry`, and its first reply made no meaning-check call; the
  evidence gives how many of the 10 were retried. A single final `wrong_language` fails the criterion.
- **Trace:** `ANSWER_WRITTEN prompt_version=a5 question_script=latin answer_script=latin graph_decided_by=request retried=0`
  (or `retried=1`), ten times.

**AC-2, changed in one point.** In place of "the user message holds `Script: …` exactly for those with a script": the
system message's last line and the user message's last line are both the instruction, with the right label, exactly for
those with a script (the Japanese question's lines say "in Chinese or Japanese script"); neither message holds a `Script:`
line; for `Q3?` and the script outside the list, neither line. And the check, with stub answers to an English question:
"Owner: Марат Султанов." is `answered` with `answer_script=-`; "The owner is Марат Султанов." is `answered` with
`answer_script=latin`.

**The one retry, built.** The owner answered open question 2 on 2026-12-14: "Yes, at most once" (translated). It is
built as defined here, and open question 2 is closed (the other open questions keep their numbers):
- at most one retry per answer, and only when the check's result is `rejected`, `wrong_language`;
- the retry sends the first call's messages, the model's reply as an assistant message (its content only, never its
  reasoning), and one user message, in meaning:
  "That answer was not in <Label> script. Write the same answer again, every statement and missing in <Label> script." Its
  reply goes through the whole check again, and its result is the answer's;
- inside the answer's time: its deadline is computed as the first call's is (`answer.py:1063`: the smaller of
  `answer_deadline` and the time left less the meaning check's deadline and 1 s), so the check keeps its time; with less than
  5 s for it, it is not sent (`retry_skipped=no_time`);
- its job state is observed like `query` (`observe` gains a `retry` row equal to `query`'s);
- inside the per-answer cap: it reserves its own ledger row under the day cap and settles like the meaning check, and it is
  not sent when the answer's costs so far (answer, checks, router, selection) plus the first call's own cost would pass the
  per-answer cap (`retry_skipped=cap`) or the day cap is reached (`retry_skipped=daily_cap`); a first call whose cost is
  unknown is booked at the per-answer cap (`cost_of`), so after it the retry is always skipped as `cap`;
- the script rule is tested before the meaning check, for the first reply and the retried one, so a reply in the wrong
  script costs no meaning-check call (before this, the meaning check ran first, `answer.py:687-701`); a reply in the right
  script goes on to the meaning check as before;
- `ANSWER_WRITTEN` gains `retried=1` (a counter, `0` when not) and `retry_skipped` (a code, `-` when none); `PROVIDER_CALL`
  says `purpose=retry`; `Search.ts`'s key sets gain them (`retried` a counter, `retry_skipped` a code); the runner's records
  gain `costRetry` from `PROVIDER_CALL purpose=retry`, and its summary the sum.
Its cost on Flash is one more answer call, about USD 0.001, and 3–8 s, for each wrong-language answer only.

**AC-2, more cases (the retry).** The suites, with the stub answering an English question in turn: Cyrillic then Latin;
Cyrillic twice; Cyrillic with less than 5 s left; Cyrillic with no cost figure from a cloud provider; Cyrillic with the day
cap reached by the first reply; Latin at once. Passes when: the first is `answered` with `retried=1`, one `purpose=retry` call
whose body holds the first reply's content (no reasoning) and the correction, and no meaning-check call for the first reply;
the second is `rejected`, `wrong_language`, with `retried=1` and no third call; the next three are `rejected`,
`wrong_language`, with `retried=0` and `retry_skipped` `no_time`, `cap` and `daily_cap`; the last has `retried=0` and
`retry_skipped=-`; a retry call that times out three times in a row across answers makes the job `unavailable`, as a
`query` would; the counters and the ledger hold every call's cost.

**AC-13, one more case.** A fake log with `PROVIDER_CALL purpose=retry`: the record's `costRetry` holds its cost and the
summary sums it.

**Known limits of `a5`'s check** (from the reading of `a5`), accepted:
- A Russian reply made only of capitalised one-word sentences ("Да.", "Решено. Принято.") has no lower-case word, so it has
  no script and is accepted for an English question.
- A name the model quotes in `missing` makes that sentence be dropped (`missingOutcome` `form`, `answer.py:514`); the
  statements are not affected.

**Comparability.** AC-14's three runs (router on 40; narrow and off on the 15) run on `a5`, and so does AC-1's rerun; a run
made on `a4` is not comparable and is not reported beside them. The saved baseline is on `a3`, so the new `off` run on the
15 remains the like-for-like for the prompt, as Part 5 says.

**Scope.** `apps/search/src/kos_search/answer.py` (`PROMPT_VERSION`, `PROMPT_HEAD`'s language line, `system_prompt` and
`messages_for` taking the script, `SCRIPT_LABEL["cjk"]`, the answer's side of the script rule); the tests that assert `a4`
move to `a5` (`apps/search/tests/test_answer.py:337`, `test_answer_graph.py:125` and `:251`, `test_router_and_select.py:123`)
with the new cases of AC-2; `apps/search/AGENTS.md`. For the retry: `answer.py` (the retry, the order of the script rule
and the meaning check, the log fields), `jobs.py` (the `retry` row of `observe`), `apps/server/src/Search.ts` (the two keys)
and `Search.test.ts`, `apps/search/scenarios/graph_compare.py` (`costRetry`) and `test_graph_compare.py`,
`apps/search/docs/child-interface.md` (the fields). Nothing else.

## Amendment 3 (2026-12-14) · Quotation marks only for another script, a half-answer is answered, and ranking after the decode

Read 2026-12-14 by a Verifier (Opus), Parts 1–2 and Part R, over three readings: the 4 blocking findings are answered (`other_script` decides on the values of all sent passages joined, without the header's labels or the picture labels; the overrule runs only with the meaning check, sends it every surviving statement and ends `not_found` when none stays or the check fails; `c2`'s rule is word for word, with the contrast that keeps a passage's own negative facts; `vectors_pending` exits 8, not 7); the overrule's check stays inside the answer's cap and time, and the resume, the rates and the tie limit hold; no non-blocking note is left.

**Why.** The planning session ran graph off on `a5` (40 questions, the months stand's `answer` job; 36 ran before the spend
stop) against AC-12's graph-off records (`a3`, cut 13). Read from the measurement's records outside the repository: the pass
rate on the same 36 went 0.556 → 0.472 (4 lost, 1 gained: M1 by the cut and a half-answer turned `not_found`, M16 by the
meaning check, M8 and M4 by answer and judge variance); quoted fragments in the answers rose from 8 to 43, 2 of them not
found, so the citation check removed a statement in M11 and in C2; the meaning check's removals rose from 3 to 7. `a5`'s
instruction invites quotation marks for every script, Cyrillic over Cyrillic included. In M1 a sent passage held the option
pool ("Option pool (ESOP) | 10%") but not the liquidation preference, and the answer was `not_found`, kept 0, its `missing`
naming the preference.

### Prompt `a6`

`PROMPT_VERSION = "a6"`; it replaces `a5` wherever this specification says `a5`. The instruction stays the last line of the
system message and of the user message (Amendment 2), and gets two shapes:

- **Which shape.** `other_script` is true when `script_of` (the question's rule, with its fallbacks) of the **values** of all
  sent passages, joined, exists and differs from the question's script. The values are each search and graph passage's
  `topic`, `context` and `text`; never the code's own labels and values in the passage header (`topic:`, `place:`,
  `context:`, `page`, `time`, `slide`, `sheet`, `part`, as `passage_block` writes them, `answer.py:479-483`), never the links
  block, and with the picture labels of SPEC-108's base removed from the text (a line that is exactly `Visual transcription
  (picture N)` or `Visual description (picture N)`). The decision is on all passages joined, so one short passage or card
  cannot flip it. Computed in code; the model is not asked to judge it.
- **Same script** (`other_script` false), word for word: `Write every statement and missing in <Label> script, the script of
  the question.` No word about quotation marks, and the rules' line "Words of a passage in another script than the
  question's … may stand only inside double quotation marks" is not sent.
- **Another script** (`other_script` true), word for word: `Write every statement and missing in <Label> script, the script
  of the question, even when the passages are in another script; a name written in another script may stay as written,
  inside double quotation marks.` The rules' line on quotation marks is sent as in `a5`.
- **No script:** neither line; the rules as in `a5` without a script.
- `ANSWER_WRITTEN` says `prompt_version=a6` and gains the flag `other_script` (`Search.ts`'s `searchFlags` gains it).

A Russian question over Russian notes thus reads only "Write every statement and missing in Cyrillic script, the script of
the question."; an English question over Russian notes reads the second shape. Known limit, as the reading of `a5` noted:
Latin terms a Russian passage leaves unquoted ("docker", "nginx") do not make it another script, and the model may then
write them unquoted; the answer's side of the check counts them, so a short Russian answer full of them can read Latin.
A second known limit: a tie between the passages' scripts gives no script (`script_of`'s tie rule), so `other_script` is
false and the short shape is sent although half the text is in another script.

### A half-answer is answered (M1)

- **The prompt.** `PROMPT_TAIL`'s first rule becomes, in meaning: when the passages answer part of the question, set
  `answerable` to true, give the statements for that part with their citations, and name in `missing_parts` and `missing`
  what was not found; set `answerable` to false, with no statements, only when no part of the question is answered.
- **The state rule** (`check`), so that a half-answer is not lost when the model still says `answerable: false`. Read from
  the measurement's log outside the repository: M1's `ANSWER_WRITTEN` said `state=not_found statements=1 missing_parts=1
  missing_outcome=kept`, every removal counter 0: the model wrote one statement and marked the answer not answerable, and the
  state rule dropped the statement. The overrule, with its guards:
  - It applies only when the meaning check is available for the answer (the child runs it; `meaning` is not None). Without
    it there is no overrule: `answerable: false` is `not_found`, as today.
  - When it applies and statements survive the citation check, every surviving statement is sent to the meaning check,
    whatever its kinds (not only the checkable ones), and is kept only when judged `supported`; the check failing removes
    them all (fail closed, as SPEC-105 has it).
  - The meaning check's prompt gains one rule, which reaches every checked statement (statements with a checked kind are
    checked today, `answer.py:1175`). Its version becomes `c2` (`check_version=c2`). Word for word, as it goes into the
    check prompt:

    ```
    - A statement that only says the passages or the notes do not give something (for example "the notes do not state the end date", or the same in another language) is unsupported. A statement that a passage itself says something is absent, refused, not done or not decided (for example "the contract has no end date", "the budget was not approved", "Marat did not agree") is judged like any other statement, against what its cited passages say.
    ```
  - At least one kept: the state is `answered`, and `missing` is judged by SPEC-091's Rule 2 (`judge_missing`), as for any
    answered result. None kept: the state is `not_found` with the model's `missing` (never `rejected`,
    `all_statements_removed`).
  - `answerable: false` with no statement surviving the citation check stays `not_found`.
  - `ANSWER_WRITTEN` gains the flag `answerable_overruled` (true whenever the overrule applied; `searchFlags` gains it).
- **What already holds and needs no change.** An answer with `answerable: true` and `missing` set is accepted: it is
  `answered`, its `missing` shown when its parts are copied from the question and not covered by a statement
  (`missingOutcome` `kept`), withheld otherwise (`covered`, `unparted`), and the page shows it under the statements
  (`searchPage.tsx`, the `missing` line). The validator accepts that shape today.
- The prompt's rule addresses the model's side; the overrule, the state rule's side, which was M1's cause.

### Criteria

**AC-2, more cases (`a6`).** The suites, with the stub recording the bodies: a Cyrillic question over Cyrillic passages; a
Cyrillic question over the one passage "[3] topic: Раунд Qadam AI | place: page 2 | context: Условия раунда / Опционный
пул: 10%."; a Cyrillic question over a picture passage "Visual transcription (picture 1)" then "Молоко 2 шт."; a Cyrillic
question over five Cyrillic passages and one short English one; an English question over Cyrillic passages; `Q3?`. Passes
when: the first four carry the short shape in both last lines, no message holds "quotation marks", and they log
`other_script=False`; the fifth carries the long shape and the rules' quotation line, with `other_script=True`; `Q3?` has
neither line; every answer logs `prompt_version=a6`.

**AC-2, more cases (the half-answer).** The stub answers a two-part question («Какая ликвидационная привилегия и какой
опционный пул…» over passages holding only the pool) first with `answerable: true`, one statement citing the pool's passage,
`missing_parts` the preference copied from the question and `missing` naming it; then the same with `answerable: false`;
then `answerable: false` and no statement; then `answerable: false` with one statement saying only that the notes do not
state the preference, the meaning check stub judging it `unsupported`; then the second case with the meaning check off
(`meaning` None); then the second case with the meaning check answering `500`. Passes when: the first two are `answered`
with the one statement and `missing` kept (`missingOutcome` `kept`), the second with `answerable_overruled=True` and its one
statement sent to the meaning check although it holds no checkable kind; the third is `not_found`; the fourth is `not_found`
with its `missing`, `answerable_overruled=True`, `removedMeaning` 1, never `rejected`; the fifth is `not_found` with
`answerable_overruled=False` and no check call; the sixth is `not_found` with its `missing` (fail closed); the system prompt
holds the half-answer rule; the meaning check's prompt holds the "says only what the passages lack" rule and logs
`check_version=c2`.

**AC-1, replaced again (live).** On the months stand, `graph: false`, prompt `a6`: the ten English answers of Amendment 2's
AC-1 (bar 10 of 10, unchanged), then the five questions the `a5` run changed, M1, M4, M8, M16 and C1 of the control set,
each asked twice, and the run's report on them beside `a5`'s. Passes when: the ten pass as in Amendment 2; across the ten
answers of the five, no statement is removed for an unfound quote, the quoted fragments are fewer than `a5`'s on the same
questions, the report gives the meaning check's removals on the five beside `a5`'s on the same questions (7 over `a5`'s
36, read from the measurement's records outside the repository), so a rise from `c2` shows, and M1 is `answered` with a
statement about the option pool and a `missing` naming what was not found (or with
both parts answered, if Part R returns the preference's passage). The other four are judged and reported; their pass is the
owner's reading, not a bar, since M4 and M8 moved by variance. Spend: about USD 0.05.

**Comparability.** The measurement (AC-14's runs) and AC-1 run on `a6` with the meaning check `c2`. A run on `a5`, like a run on `a4`, is not reported
beside `a6`'s; the `a5` figures above are this amendment's reason, not its baseline.

**Scope.** `apps/search/src/kos_search/answer.py` (`PROMPT_VERSION`, the two shapes, `other_script`, `PROMPT_TAIL`'s first
rule, the state rule with its guards and `answerable_overruled`, the meaning check's prompt `c2`); its tests (the `a5` assertions move to `a6`); `apps/server/src/Search.ts`
(two flags) and `Search.test.ts`; `apps/search/AGENTS.md` and `apps/search/docs/child-interface.md` (the prompt version and
the flags). Nothing else.

### Part R · Ranking after the version-14 decode

**The finding** (an Opus investigator, read-only, no spend; read from the stand's index and logs outside the repository).
Version 14 is not the cause of M1's loss.
- The unit holding the liquidation preference (the term sheet's section 4) has byte-identical indexed text at cut 13 and 14.
- AC-12's M1 search ran with vectors pending (`index.complete` false, after a child restart), 6 s before the term sheet's
  units got their vectors, so it ranked on words alone, where that unit leads its note.
- With vectors, SPEC-068's step 5 keeps at most 3 units of a note before the reranker (`apps/search/src/kos_search/rank.py:245-258`),
  and the vector engine, at double weight, favours a note's generic units, which share the title's context; the section-4
  unit is dropped there.
- Version 14 changed 17 of the stand's 216 units, each only getting cleaner (its rank rose): the cell rows touched one unit,
  and the backslash decoding 9 units of one contract (`1\.1` is now one token).

**What T-119 does with it.**
- The per-note cap is not changed here. The product session decided its fix is its own task in line 2, started right after
  T-119's commit; that task also decides how search or the answer tells the person that the index is still being built.
  Decided 2026-12-15 by [SPEC-068 Amendment 1](SPEC-068-a-smaller-limit-gives-the-top-of-the-larger-answer.md#amendment-1-2026-12-15), Part B (task T-128).
- M1 is a known loss of this measurement, with this cause; T-119's report names it.

**The runner's guard** (`graph_compare.py`): no question is answered while the index is incomplete.
- **How it knows:** each `POST /notes/search` response's `index` (`complete`, `pendingNotes`, `pendingVectors`), which the
  runner already receives for every question. `complete` false means a unit lacks its vector or a note is not yet cut.
- **Before the first answer:** when the first question's search says `complete` false, the runner asks no answer, waits 10 s
  and searches again, up to `--vectors-wait` seconds (default 600, at most 3,600). Complete within it: the run goes on with
  that search. Not complete: it stops before any answer with `stopped` `vectors_pending`, exit code 8 (7 is already
  `router_not_configured`, `graph_compare.py:1023`), and prints
  `VECTORS_PENDING_STOP pending_notes=N pending_vectors=N waited_s=N` to standard error. The waiting searches cost one query
  embedding each.
- **During the run:** a question whose search says `complete` false gets a record marked `vectorsPending: true` (with the two
  counts), no answer is asked for it, and the run stops the same way (`vectors_pending`, exit 8). It stops rather than
  excluding the question and going on: an incomplete index means a restart or new notes, which touch every later question
  too; excluding would shrink the set kind by kind without anyone choosing it; and stopping costs one search. A
  `vectorsPending` record has no answer and is left out of every pass rate, recall and pairwise list; the summary counts it
  apart.
- **Resuming.** One output folder per measurement: `--resume` with the same `--out` reads its `records.jsonl`, refuses
  (`INPUT_REFUSED reason=resume_mismatch`) when its mode or inputs differ, runs only the questions that have no answered
  record there (narrowed further by `--only` when given), appends their records to the same file, and writes `summary.json`
  over the whole file: a question's answered record wins over its `vectorsPending` one, and the spend stop counts the spend
  already recorded. No merge step is needed.
- Every record gains `indexComplete` (true for every answered record).

**Comparability.** The `a5`-against-`a3` comparison of Amendment 3 and AC-14's `--baseline` comparison are each reported
twice: on all questions, and without the AC-12 questions whose search ran with vectors pending. Read from the
measurement's records outside the repository (76 distinct search operations matched in the server log): in AC-12, 2 of 40
searches per mode ran with `complete` false, M1 and M2, and the other 38 were complete; in the `a5` graph-off run all 36 were
complete. So the `a5`-against-`a3` comparison is reported on the 36 and on the 34 without M1 and M2, and AC-14's baseline
comparisons on all questions and without M1 and M2. The runner takes the list as `--baseline-exclude M1,M2` and gives both
tables.

**Criteria.**
- **AC-13, more cases.** `test_graph_compare.py` with a fake server whose search says, in turn: `complete` false twice then
  true; false past `--vectors-wait 1`; true for the first question and false for the second; and a run with
  `--baseline-exclude`; then `--resume` on the third's folder with the index complete, and `--resume` with another mode.
  Passes when: the first waits, then answers, and its record has `indexComplete: true`; the second exits 8 with
  `vectors_pending`, `VECTORS_PENDING_STOP` on standard error and no answer request; the third writes the first record, a
  second marked `vectorsPending: true` with no answer request, and exits 8, and its summary leaves that record out of the
  pass rate; the fourth gives the tables with and without the listed questions; the resumed run asks only the second
  question, appends its record, and its summary covers both questions with the earlier spend counted; the other mode is
  refused `resume_mismatch`.
- **AC-14, one more condition.** No record of the three runs has `vectorsPending`, and the report names M1 as a known loss
  with this cause.

**Scope.** `apps/search/scenarios/graph_compare.py` (the guard, exit code 8 in its docstring, `--vectors-wait`,
`--baseline-exclude`, `--resume`, the record fields)
and `apps/search/tests/test_graph_compare.py`. Nothing in the child or the ranking.

## Amendment 4 (2026-12-14) · The answer after a route call, and one unreadable reply no longer holds every answer

Read 2026-12-14 by a Verifier (Opus), before any code: no blocking finding. A provider that always returns broken JSON is called only when someone asks, each call is reserved under the day cap first, and an unknown cost is still booked at the per-answer cap, so the day cap bounds it; `faults_in_row` changes no count of the check, the route or the retry, it only adds the answer's and the retry's `bad_answer`; booking from an invalid reply's usage reads the same `settled_cost` path as a valid reply, and a missing figure falls back to the cap; `answer_cut` is a `failed` reason, which the page already shows as "No answer this time" with "Try again". 2 non-blocking notes: a `bad_answer` while the job is not ready should restart the cool-down as a timeout does (`jobs.py:458-462`), or up to 3 calls go out per cool-down instead of 1; and `answer_cut` should also be named in `McpAnswer.ts`'s reason description and `docs/mcp-schema.md`, as `job_held` is.

Addition to Part A (the `cached_tokens` field, below): read 2026-12-14 by a Verifier (Opus).

Both defects come from the planning session's router run, read from its log outside the repository.

### Part A · The answer after a route call

**The defect.** M24 of the control set (expected `not_found`) answers normally with `graph: false`. With the router, which
routed it to search, the answer's call returns `200` in 7.4 s with no usage figure; the reply is read as `bad_answer` and the
answer is `failed`. It reproduces on every run.

**The cause** (an Opus investigator: the code, the stand's log, and 6 probe calls of about USD 0.0014 in all on invented
text). The route call carries the answer's own provider session: `Router.decide` passes `context.session`
(`apps/search/src/kos_search/answer.py:323`), so the route call is that session's first request. The provider keeps a
session's requests on the serving path its first request got, so the short route call picks where the answer runs. Read from
the log outside the repository:
- answers after a route call: 34 of 35 had no prompt-cache hit; answers without one: 117 of 168 were over 30% cached;
- the only answer replies of `200` that failed validation were M24's three routed ones; all 168 unrouted answers read fine;
- the same ranking (one score digest) answered `not_found` unrouted;
- in the probe, a route call then an answer in one session both landed on a second upstream path, with no cache.
What makes M24 fail on that path is the provider's behaviour, not visible to us. Likely a long reply cut at `max_tokens`
(1,200) into broken JSON (4.9–8.3 s against 1.6–2.1 s); this is inferred, because the client drops the body.

**Fix (a): the route call gets its own session.** `Router.decide` passes no session; `CloudJob.call` already makes a fresh
one for the role `route` (`jobs.py:596-597`). The answer, its meaning check and its retry keep sharing the answer's session.
Part 4's line on the router's session now says so. Side effect: routed answers get the prompt cache back.

**Fix (b): a `200` that fails validation keeps what is readable.** Today `_send` drops such a reply's usage,
`finish_reason` and size, books it at the per-answer cap (which raised `ANSWER_OVER_CAP`), and logs `tokens=-`. Now, for
every call of the child's jobs:
- when the reply's usage is readable, its real cost is booked (by the provider's settled-cost path, as for a valid reply) and
  `PROVIDER_CALL` logs `out_tokens`; when it is not, the booking is today's (Amendment 1's no-figure rule);
- `PROVIDER_CALL` logs `finish_reason` (a code, `-` when absent) and `reply_bytes` (the body's size) in all cases; never the
  body's text.
- An answer or retry whose reply has `finish_reason` `length` and fails validation gets its own reason: state `failed`,
  reason `answer_cut` (not `bad_answer`), so a reply cut by `max_tokens` is told apart; it still counts as a fault in Part B's
  run of faults in a row. Whether `max_tokens` (1,200) should rise is left to the figures `answer_cut` will now give.
- `Search.ts`'s key sets gain `finish_reason` (code), `reply_bytes` and `out_tokens` (counters); `reason=answer_cut` fits the
  existing `reason` key. The page shows `answer_cut` as "No answer this time", with "Try again".

**Tests, written to fail first.**
- The stub records the session header of each call of one routed answer: the route call's differs from the answer's, and
  the answer, its meaning check and its retry carry one and the same (today the route call and the answer carry the same
  UUID).
- The stub answers the answer's call with `200`, a body that is not the schema, `finish_reason` `length` and a usage with a
  cost: the answer is `failed`, `answer_cut`; the ledger holds that cost, not the per-answer cap; `PROVIDER_CALL` logs
  `finish_reason=length`, `reply_bytes`, `out_tokens`, and no `ANSWER_OVER_CAP` follows; the same without usage books the cap
  as today; the same with `finish_reason` `stop` is `bad_answer`.
- Live, in AC-14's router run: no routed answer is `failed` with `bad_answer` or `answer_cut` where its unrouted run
  answered, and the routed answers' cached share (`cached_tokens` divided by the prompt tokens, from their
  `PROVIDER_CALL purpose=query` lines) is reported beside the unrouted answers'.

**Addition: the cached tokens.** That share could not be measured: `PROVIDER_CALL` had no cached-token field.
- `PROVIDER_CALL` logs `cached_tokens` from the reply's `usage.prompt_tokens_details.cached_tokens` (`-` when absent) on
  every call whose reply has a usage, valid or not; and the prompt tokens as `in_tokens` (`usage.prompt_tokens`, `-` when
  absent), so the share can be computed from the log alone.
- `Search.ts`: `cached_tokens` and `in_tokens` are relayed as counters that also accept `-`.
- Test: a reply with `usage.prompt_tokens_details.cached_tokens` and one without: the first logs the figure, the second
  `cached_tokens=-`; both lines reach the server's log through `searchFields` with no `RELAY_DROPPED`.

**Scope of Part A.** `apps/search/src/kos_search/answer.py` (the route call's session, `answer_cut`), `jobs.py` (`_send`
keeping usage, `finish_reason` and size of an invalid reply; the new log fields, `cached_tokens` and `in_tokens`
included), their tests; `apps/server/src/Search.ts`
and `Search.test.ts` (the five keys); `apps/search/docs/child-interface.md`.

### Part B · A bad reply fails its own answer only

**What happens today.** `observe` (`apps/search/src/kos_search/jobs.py:442-465`) treats a `bad_answer` of purpose `query`
as `failed` (`FAILED_KINDS`, `:229`, from SPEC-063's state table, which SPEC-091 applies to the `answer` job), with a 30 s
hold. Every answer in that time is refused at the gate (`answer.py:1050-1053`) in about 1 ms, with no provider call, and
states the earlier answer's `failed`, `bad_answer` as its own. In the router run the next 4 questions were refused so; in
another run, 3. `check`, `select` and `route` are already exempt; `query` and `retry` are not.

**The rule, for the `answer` job only** (its purposes `query` and `retry`):
- A `bad_answer` fails only the answer that got it: that answer is `failed`, `bad_answer`, as SPEC-091 says. The job's
  state does not change.
- It counts in the same run of faults in a row as a timeout (today's `query_timeouts`, renamed `faults_in_row`): a timeout or
  a `bad_answer` of `query`, `check`, `route` or `retry` adds one (a `bad_answer` of `check` or `route` still adds nothing);
  any `ok` resets it. The third in a row makes the job `unavailable`, its reason the third fault's kind (`timeout` or
  `bad_answer`), with the cool-down of 30 s.
- `unauthorized` stays immediate: `failed` at once.
- Search's `embed` and `rerank` jobs keep SPEC-063's table unchanged, `bad_answer` included.

**An answer refused because the job is held says so in its own words.** At the gate, when the job is not ready:
- The answer's state is `failed` when the job is `failed` (a refused key), else `unavailable`; its reason is `job_held`;
  `ANSWER_WRITTEN` gains `held_by` (the job's own reason: `bad_answer`, `timeout`, `unauthorized`, …) and keeps
  `retry_after_ms`.
- It makes no provider call, reserves nothing and spends nothing (the gate stands before the reservation, as today).
- The page (`apps/web/src/search.ts`, `stateWordsOf`): for `job_held`, in meaning, "The model failed on an answer a moment
  ago, so this one was not asked. Try again shortly." with "Try again"; the other `timed_out`, `unavailable` and `failed`
  answers keep "No answer this time".
- `McpAnswer.ts`'s `AnswerBody` `reason` description and `docs/mcp-schema.md` (the `answer.state` line, `:247`) name
  `job_held`.
- The relay (`apps/server/src/Search.ts`): `reason` is already a code key, and `job_held` fits its form; `searchCodes` gains
  `held_by`, which the server must pass. No other key.

**Which tables change.** SPEC-063's state table stays as written, for `embed` and `rerank`. SPEC-091 (the answer's states,
"by SPEC-063's table") and SPEC-105 ("The job's state") are read through this part for the `answer` job: the `bad_answer` row
and the held refusal's words. Their text stays as read; the orchestrator may add a pointer line to each.

**A router call with no cost figure keeps today's booking.** A no-figure call that may have been paid is booked at the
per-answer cap, so unknown spend is never under-counted (Amendment 1's rule). Known effect, read from the router run's log
outside the repository: 3 timed-out router calls were booked at USD 0.06 against a real router cost of about USD 0.00004 a
call. The runner reports such calls as `noFigure`, so the inflated booking shows in each report.

### Criteria

**AC-11, more cases (the job's state).** The suites, with the stub as the answer's provider:
- one reply that is not the schema, then a valid one: the first answer is `failed`, `bad_answer`; the second is asked (a
  `PROVIDER_CALL purpose=query`) and `answered`; the job's state stays `ready` throughout (no `MODEL_FAILED` or
  `MODEL_UNAVAILABLE` line);
- three bad replies in a row, then a fourth question: the third turns the job `unavailable`, reason `bad_answer`; the fourth
  is refused with no `PROVIDER_CALL`, state `unavailable`, reason `job_held`, `held_by=bad_answer`, `cost=0`, and no ledger
  row;
- a bad reply, a timeout, then a bad reply: the third turns the job `unavailable` (mixed faults count together);
- a `401`: the job is `failed` at once, and the next answer is `failed`, `job_held`, `held_by=unauthorized`;
- an embed job answering a reply of the wrong shape: `failed`, `bad_answer`, as SPEC-063 says (unchanged).

**AC-3, one more case.** The page, with the stub holding the job after three bad replies: the held answer shows the
`job_held` words and "Try again", and never "No answer this time".

**AC-15, more keys.** `Search.test.ts` sends `ANSWER_WRITTEN` with `reason=job_held held_by=bad_answer`; neither is
dropped.

**Scope.** `apps/search/src/kos_search/jobs.py` (`observe` for the answer job, `faults_in_row`), `answer.py` (the held
refusal, `held_by`), their tests; `apps/server/src/Search.ts` (`held_by`) and `Search.test.ts`; `McpAnswer.ts` (the reason's
description) and its test; `apps/web/src/search.ts`, its test and `apps/web/e2e/search.spec.ts`; `docs/mcp-schema.md`;
`apps/search/docs/child-interface.md` (the field and the reason). Nothing else.

## Amendment 5 (2026-12-15) · A capital that opens a sentence is grammar, not a name

Read 2026-12-15 by a Verifier (Opus), before any code: no blocking finding. The rule, modelled from this text alone, gives every row of the examples' table and every known limit as written; patched over `script_of` on the answer's test files it fails exactly the one assertion named (`test_router_and_select.py:599`, the question side of «Owner: Марат Султанов.»), keeps Amendment 3's `other_script` cases, and leaves the answer's side unchanged on AC-18's nine inputs; the opener, the punctuation passed over, the tie order and the sets each have one reading. Ready, with 8 non-blocking notes: a name then a one-word question still goes by the letters to the name («Qadam AI? Кто CTO?» `latin`, «Тимур Беков. Who?» `cyrillic`, as today; list it, or add before the letters "the script of the word opening the last sentence", which changes no row of the table); «1) Кто CTO в Qadam AI?» stays `latin` (the digit stops the scan), list it beside `1.`; names separated by terminators can now outvote the question («Тимур? Алия? Марат? Who leads?» `latin` → `cyrillic`, «Damu. Qadam. Atlas. Что общего?» `cyrillic` → `latin`) and initials stay as abbreviations («Кто J. Smith?» `latin`), list them; `other_script` can flip too (topic `Damu`, text `Roadmap. Q1 launch. Q2 pilot. Тимур отвечает за запуск.` reads `cyrillic` today, `latin` after), so a before/after run differs beyond the changed `question_script`s, visible in `ANSWER_WRITTEN other_script`; AC-18's second stub answer also fails on `01d6b88`, not only the first and third; AC-19's Trace should allow `answer_script=-` as its Passes when does; AC-20's diff against `01d6b88` will also show SPEC-106, T-141 and `docs/STATE.md`, so name the records in the scope; and DEC-093, which states the rule as "leaving out capitalised words", is not named, nor is it said that the table's «…» are delimiters, not part of the question.

Notes of reading 1 settled (2026-12-15, Architect): 1 adopted, a step before the letters in set 1, the script of the last opener ("How the question's words are counted"), on the question's side only, since in the passages joined for `other_script` the last sentence is only the last-ranked passage's and the step would flip Amendment 3's tie case («Заметка один.», «Note one.») by passage order; it fixes «Qadam AI? Кто CTO?», «Qadam AI. Кто CTO?» and «Тимур Беков. Who?», changes no other row, and «Qadam AI⏎Кто CTO?» is a known limit; 2 «1) Кто CTO в Qadam AI?» listed as a known limit (a list-marker rule would be a second scan for a rare form); 3 the contrived regressions and initials listed among the known limits, re-checked under the new step (unchanged by it); 4 "Where it applies" says `other_script` can flip, and "Log, prompt, versions" separates such answers by `other_script`; 5 AC-18 names all three stub answers as failing at `01d6b88`; 6 AC-19's Trace allows `answer_script=-`; 7 the scope names the records; 8 DEC-093 gets a pointer line, and the table says its «…» are delimiters.

Blocking finding of reading 2 settled (2026-12-15, Architect): step 3's last opener is now the last **capitalised** word of set 1 that opens a sentence, so a lower-case first word («k8s где?», «ok кто?», «v2.0 Damu: кто?», «кто owner?») never reaches it and keeps today's script; these four join the examples and AC-18. Note 1: `answer=True` stays the answer side's spelling, the passages' side is a new keyword `passages=True`, and the question is the default. Note 2: «Qadam AI! Кто CTO?» and «Qadam AI… Кто CTO?» join AC-18.

Read again 2026-12-15 by a Verifier (Opus), reading 3: reading 2's blocking finding is answered (step 3 counts only a capitalised opener, so «k8s где?», «ok кто?», «v2.0 Damu: кто?» stay `cyrillic` and «кто owner?» `latin`, while «Qadam AI? Кто CTO?», «Qadam AI! Кто CTO?», «Qadam AI… Кто CTO?» and «Тимур Беков. Who?» are still settled by it); the keyword paragraph (the question by default, `passages=True`, `answer=True` kept) is exact and consistent with AC-18, AC-20 and the scope; modelled from this text, all 40 questions of the table and all 11 known limits give their stated results, the answer's side and `other_script`'s cases are as AC-18 states, and the whole `apps/search` suite with the rule patched in fails only the named assertion at `test_router_and_select.py:599`. Ready, with 2 non-blocking notes: no criterion checks the `ValueError` for both keywords at once; and step 3's "when set 1 has no opener" should read "no capitalised opener".

Notes of reading 3 settled (orchestrator, wording only): step 3 reads "no capitalised opener", and AC-18 checks the `ValueError`. After the code reviews (orchestrator, wording only, no result changed): the `Damu` / `Roadmap` example's explanation names the words that open sentences in the joined text, and three questions whose name follows the question are added to the known limits.

Task: [T-141](../../tasks/done/T-141-a-question-in-one-script-that-names-things-in-another-keeps-its-script.md). The product
session's instruction, in its words: "Fix the root: a capital that opens a sentence is grammar, not a name. Test it on «Кто CTO
в Qadam AI?» and a few like it, both ways: Latin questions with Cyrillic names, and Cyrillic questions with Latin names." It
refines, for the question's side, the "leaving out capitalised words" of
[DEC-093](../decisions/DEC-093-the-graph-is-asked-for-per-question-and-narrow-and-code-names-the-answers-script.md).

**Why.** In T-128's live check on the months stand (invented data) the Russian question «Кто CTO в Qadam AI?» was rejected
`wrong_language`. The cause is the question's side of `script_of` (`apps/search/src/kos_search/answer.py:557`), read at
`01d6b88`:
- Set 1 counts the words outside quoted fragments that are not capitalised. «Кто» is capitalised only because it opens the
  sentence, so it is left out with the names, and set 1 holds «в» alone, 1 letter.
- Under 3 letters the rule falls to set 2, all words outside quotes: CTO, Qadam, AI (3 Latin) against Кто, в (2 Cyrillic),
  so the question is `latin`.
- The prompt then asks for Latin script; the model writes Russian; the answer's side reads it `cyrillic` and the answer is
  `rejected`, `wrong_language` (after the one retry, Amendment 2).
The same fall happens the other way: «Who is Тимур Беков?» keeps only «is» (2 letters) in set 1, and set 2 ties 2 words to 2,
which the letters (10 Cyrillic against 5 Latin) give to `cyrillic`. A question's first word is nearly always a question word
or a verb («Кто», «Когда», «Who», «Is»), so leaving it out removes the one word that most surely carries the language.

### The rule

**What opens a sentence.** Sets 1 and 2 are counted on the text outside quoted fragments: the text with each `QUOTED` match,
its marks included, replaced by one space (`without_quotes`, unchanged). In that text a word **opens a sentence** (an
**opener**) when, going back from its first character over the characters that are neither letters nor digits (Unicode
`isalnum` false), one reaches the start of the text, or one of `.` `!` `?` `…` (U+2026), before reaching any letter or digit.
So:
- opening punctuation and spaces are passed over: `«Кто…`, `"Кто…`, `(Кто…`, `— Кто…`, `- Кто…`, `¿Qué…`, and `1. Кто…`
  (the scan meets `.` before the digit);
- `:`, `;` and `,` are passed over too, so they never open a sentence, and neither does a line break alone. After a colon a
  capital is more often a name or a label's value than a sentence («Owner: Марат», «Тема: Damu»); Russian writes lower case
  after a colon and a semicolon; a list of names one per line would otherwise make every name an opener. A line that follows a
  line ending in `.`, `!`, `?` or `…` does open a sentence, since the scan crosses the line break and meets the terminator;
- `...` is three `.` and works as `…`; `?!` and `!?` work. No other terminator is used: a case-less script (Arabic, Hebrew,
  Devanagari, Thai, Hangul, `cjk`) has no capitalised word, so its sentence ends do not matter; Greek writes its question mark
  as `;`, which is not a terminator, so a Greek capital after it counts as a name, as today. A period after an abbreviation or
  an initial («т.е. Damu», «J. Smith») makes the next word an opener: accepted, below.

**How the question's words are counted.** Set 1 of the question (and of the passages, "Where it applies") becomes: the
words outside quoted fragments that are not capitalised **or** that open a sentence. Sets 2 and 3 and the 3-letter threshold stay. The ranking in set 1, each step used
only when the steps before it tie:
1. the script of the most words;
2. the script with more words that are **not capitalised**;
3. on the question's side only, the script of the **last opener**: the last word of set 1, in text order, that opens a
   sentence and is capitalised (a lower-case opener is an ordinary lower-case word and already counted in step 2). When its script is one of the scripts still tied, that script wins (and if it is `other`, the result is no
   script, as for any `other` winner); when set 1 has no capitalised opener, or the last opener's script is not among the tied ones,
   this step decides nothing;
4. the script with more letters;
5. still tied, or the winner `other`: no script.
In sets 2 and 3 the ranking stays as today (most words, then more letters, then no script).
- Step 2 keeps a name that opens the question from deciding it: in «Qadam AI — кто CTO?» set 1 holds Qadam (an opener, Latin,
  5 letters) and «кто» (Cyrillic, 3 letters); one word each, and the lower-case word decides, `cyrillic`.
- Step 3 settles a name followed by a short question: in «Qadam AI? Кто CTO?» set 1 holds two openers, Qadam and Кто, and
  no lower-case word; the question is the last sentence, so Кто decides, `cyrillic`, where the letters (5 to 3) would give
  `latin`. Likewise «Тимур Беков. Who?» is `latin`. Only capitalised openers count here because the step is about a name
  followed by a question: a lower-case first word («k8s где?», «ok кто?») would otherwise hand a tie to its own script and
  read a Russian question as Latin, the defect this amendment fixes.
- Steps 2 and 3 are used only in set 1, where openers and lower-case words meet: in set 3 step 2 would turn `"Поток 4" ok?`
  (Part 1's example, `cyrillic`) into `latin` through «ok».

**Where it applies.** Three callers, which `script_of` tells apart by keyword: the question is the default
(`script_of(text)`), the passages are `script_of(text, passages=True)`, and the answer stays `script_of(text, answer=True)`,
so the current tests keep their calls; both keywords at once is a programming error (`ValueError`).
- the question: `answer.py:718` in `check` and `:1045` `run.question_script`, so the prompt's instruction, the retry's
  correction and `ANSWER_WRITTEN question_script`. Set 1 with openers, steps 1 to 5.
- the passages: `other_script` (`:97`), which Amendment 3 bound to the question's rule. Set 1 with openers, steps 1, 2, 4
  and 5, not step 3: in the passages joined, the last sentence is the last-ranked passage's, so step 3 would make the
  instruction's shape depend on passage order (Amendment 3's tie case, «Заметка один.» then «Note one.», would read `latin`,
  and `cyrillic` in the other order). Without it both orders read `cyrillic` (step 4, the letters), as today.
- the answer: unchanged, below.

The passages gain their openers, so `other_script` can flip for some questions whose `question_script` does not change. Invented example: topic `Damu`, context
`Damu / Roadmap`, text `Roadmap. Q1 launch. Q2 pilot. Тимур отвечает за запуск.` reads `cyrillic` today and `latin` after
(in the joined text the topic's `Damu` opens it, and `Q1`, `Q2` and `Тимур` open sentences; `Roadmap` does not, as the context line before it ends in a letter: Latin 5 words against Cyrillic 4), so a Russian question over it gets the long instruction and the quoting rule. Over
passages of ordinary length an opener adds about one word a sentence, mostly in the passages' own language.

**The answer's side does not change.** `script_of(text, answer=True)` keeps Amendment 2's set: only the words outside quoted
fragments that are not capitalised, openers or not; fewer than 3 letters, no script; ranked as today (most words, then more
letters). Steps 2 and 3 are not used there, so the answer's result is today's for every text. The trade-off:
- An answer's sentences often open with a name: "Марат Султанов." or "Тимур Беков. CTO." to an English question. Counting
  openers there would read them `cyrillic` and reject an answer the instruction allows ("names may stay as written"), with
  a retry call each. Questions open with question words; answers open with their subject.
- Kept as Amendment 2's known limit: a Russian reply made only of capitalised one-word sentences ("Да.", "Решено.
  Принято.") has no script and stands for an English question.
- `script_of("Owner: Марат Султанов.", answer=True)` stays `None`.

**Log, prompt, versions.** Nothing new is logged: `ANSWER_WRITTEN` already carries `question_script`, `answer_script` and
`other_script`. `PROMPT_VERSION` stays `a6` and `CHECK_VERSION` `c2`: no prompt text changes, only which script, and which
shape of the instruction, some answers get. A run before this change and one after differ on the answers whose
`question_script` or `other_script` changed; each answer's line carries both, so a comparison can set those answers apart.
AC-19 lists the control-set questions whose `question_script` changes.

**Examples.** The «…» around a question are this table's delimiters, not part of the question: a test passes the text
between them (a question actually wrapped in guillemets is wholly quoted, a known limit below). "Today" is `01d6b88`, with the
set that decided it; "After" is this rule, set 1 unless said. Each is a suite case of AC-18.

| Question | Today | After | Why after |
|---|---|---|---|
| «Кто CTO в Qadam AI?» | latin (set 2) | cyrillic | Кто (opener), в |
| «Кто CTO в Qadam AI» (no question mark) | latin (set 2) | cyrillic | Кто (opener), в |
| «(Кто CTO в Qadam AI?)», «— Кто CTO в Qadam AI?», «1. Кто CTO в Qadam AI?» | latin (set 2) | cyrillic | punctuation and a list number with `.` are passed over |
| «Qadam AI — кто CTO?» | cyrillic (set 1) | cyrillic | Qadam (opener) 1, кто 1; step 2: the lower-case word |
| «Qadam AI? Кто CTO?» | latin (set 2) | cyrillic | Qadam, Кто: two openers; step 3: the last opener, Кто |
| «Qadam AI. Кто CTO?» | latin (set 2) | cyrillic | as above |
| «Где работает Timur Bekov?» | cyrillic | cyrillic | Где (opener), работает |
| «Что решили на Damu kickoff?» | cyrillic | cyrillic | Что, решили, на against kickoff |
| «Когда Series A у Qadam?» | latin (set 2) | cyrillic | Когда (opener), у; Series, A, Qadam are names |
| «Кто CTO и CFO в Qadam AI?» | latin (set 2) | cyrillic | Кто, и, в |
| «Кто такой Damu owner?» | none (a tie in set 1) | cyrillic | Кто, такой against owner |
| «Timur Bekov? Кто он?» | latin (set 2) | cyrillic | Кто (opener), он against Timur (opener): 2 to 1 |
| «Who is Тимур Беков?» | cyrillic (set 2) | latin | Who (opener), is |
| «Who is Марат Султанов?» | cyrillic (set 2) | latin | Who, is |
| «Тимур Беков. Who?» | cyrillic (set 2) | latin | Тимур, Who: two openers; step 3: Who |
| «Qadam AI! Кто CTO?», «Qadam AI… Кто CTO?» | latin (set 2) | cyrillic | as «Qadam AI? Кто CTO?» |
| `k8s где?` | cyrillic | cyrillic | k8s is a lower-case opener: step 2 ties 1 to 1, step 3 skips it, the letters give где |
| `ok кто?` | cyrillic | cyrillic | as above |
| `v2.0 Damu: кто?` | cyrillic | cyrillic | v2 opens the text in lower case; Damu follows a digit, a name; step 3 has no capitalised opener |
| `кто owner?` | latin | latin | step 3 skips the lower-case opener; the letters give owner, as for «Кто owner?» (a known limit) |
| «What did Алия decide about Damu?» | latin | latin | What (opener), did, decide, about; Алия and Damu are names |
| «Алия Нурланова — who is she?» | latin | latin | Алия (opener) 1 against who, is, she 3 |
| «Is Марат the owner?» | latin | latin | Is (opener), the, owner |
| «Тимур? Алия? Who leads?» | latin | latin | 2 words each (Тимур, Алия; Who, leads); step 2: leads |
| «Кто?» | cyrillic (set 2) | cyrillic | the opener alone, 3 letters |
| «CTO?» | latin (set 2) | latin | the opener alone; a question of one Latin word is Latin |
| «Who?» | latin (set 2) | latin | |
| `Q3?` | none | none | 1 letter in every set |
| «Какие задачи у Timur Bekov и Aigerim Sadykova?» | cyrillic | cyrillic | |
| «Что решили по Knowledge OS pilot?» | cyrillic | cyrillic | |
| `potok 4 course plan dates` | latin | latin | |
| `Тимур contract tasks` | latin | latin | Тимур (opener) 1 against contract, tasks 2 |
| `Задачи Timur?` | cyrillic (set 2) | cyrillic | Задачи (opener) |
| `Что такое "project plan"?` | cyrillic | cyrillic | |
| `"Поток 4" ok?` | cyrillic (set 3) | cyrillic (set 3) | «ok» opens the text outside quotes but has 2 letters; set 3 unchanged |
| «Скажи, что такое API gateway Kafka?» | cyrillic | cyrillic | Скажи now counts too |
| «Owner: Марат Султанов.» (question side) | cyrillic (set 2) | **latin** | Owner opens the text and is its one ordinary word; Марат follows a colon, a name |

Every other case of the current suites keeps its result (checked with this rule in place of `script_of` over the whole
`apps/search` suite, no model call). The one assertion that changes is the question's side of «Owner: Марат Султанов.» in
`apps/search/tests/test_router_and_select.py:599`, from `cyrillic` to `latin`. That is right by the product session's rule:
as a question its only word that is not a name is the English «Owner». The answer's side of the same line stays `None`.

**Known limits, accepted** (each a suite case of AC-18 with the result given).
- A question wholly inside quotation marks, «"Кто CTO в Qadam AI?"» or the same in guillemets, has no word outside quotes and
  falls to set 3, which stays as today: `latin`. Applying openers in set 3 would change `"Поток 4" ok?`.
- A capital after a colon or a bare line break is a name: «Qadam AI: Кто CTO?» and «Qadam AI⏎Кто CTO?» (⏎ a line break)
  stay `latin`, as today. Making `:` a terminator would make «Owner: Марат Султанов.» a tie; making a line break one would make
  every name of a one-per-line list an opener.
- A list number with `)`: «1) Кто CTO в Qadam AI?» stays `latin`, as today: the digit stops the scan before any terminator.
  Skipping a list marker would need a second scan (digits, `)`, at a sentence start) for a form questions rarely take, and the
  scan as it is keeps «v2.0 Damu» from opening.
- A period after an abbreviation or an initial makes the next capital an opener: «Кто ведёт т.е. Damu?» counts Damu (still
  `cyrillic`); «Кто J. Smith?» stays `latin` and «Who's А.Б. Сидоров?» stays `cyrillic`, as today.
- Names set apart as sentences now count, and enough of them outvote the question: «Тимур? Алия? Марат? Who leads?» goes
  `latin` → `cyrillic` and «Damu. Qadam. Atlas. Что общего?» goes `cyrillic` → `latin` (three openers against two words;
  step 3 is not reached). Contrived; accepted.
- Latin terms written in lower case inside a Russian question still count as Latin words, as Amendment 2's reading noted:
  «Кто owner?» is `latin` (one opener against one lower-case word; step 2 gives it to the lower-case word).
- A name after the question, as its own sentence or after a dot or an ellipsis inside it, decides a tie of one word each by
  step 3: «Кто CTO? Qadam AI.», «Кто... Damu?» and «Где Qadam.AI?» stay `latin`, as today.

### Criteria

### AC-18 · A capital that opens a sentence counts as the question's language, both ways, and the answer's side is unchanged

- **Verified by:** the suites in `apps/search`, invented text only:
  - `script_of` on every question of the examples' table and of the known limits (`k8s где?`, `ok кто?`, `v2.0 Damu: кто?`,
    `кто owner?`, «Qadam AI! Кто CTO?» and «Qadam AI… Кто CTO?» among them), and on the cases of the current suites;
  - `script_of(..., answer=True)` on «Owner: Марат Султанов.», «The owner is Марат Султанов.», «Марат Султанов.», «Тимур
    Беков. CTO.», «Да.», «Решено. Принято.», a wholly Cyrillic statement, a Japanese and an Arabic one;
  - `other_script` on Amendment 3's AC-2 cases, on its tie case in both orders («Заметка один.» and «Note one.», then the
    reverse), and on the `Damu` / `Roadmap` passage above with a Cyrillic question;
  - `script_of(text, answer=True, passages=True)` raises `ValueError`;
  - with the stub provider recording the bodies, over one invented Cyrillic passage that says Тимур Беков is the CTO of
    Qadam AI and that its Series A closed in March: «Кто CTO в Qadam AI?», the stub answering `Тимур Беков — CTO компании
    Qadam AI.`; «Who is Тимур Беков?», the stub answering `Тимур Беков is the CTO of Qadam AI.`; «Когда Series A у Qadam?»,
    the stub answering `Раунд Series A у Qadam закрыли в марте.`; each statement citing the passage.
  These cases are written first and fail on `01d6b88`: the scripts of the rows whose "After" differs from "Today", and all
  three stub answers, which are `rejected`, `wrong_language` there.
- **Passes when:**
  - every question's script is the table's "After" column, and each known limit gives the result it states;
  - every other case of the current suites keeps its result, and only the question-side assertion on «Owner: Марат
    Султанов.» changes (to `latin`);
  - the answer's side gives `None`, `latin`, `None`, `None`, `None`, `None`, `cyrillic`, `cjk`, `arabic`, as today;
  - Amendment 3's `other_script` cases keep their flags, the tie case `False` in both orders; the `Damu` / `Roadmap`
    passage gives `other_script` true for a Cyrillic question;
  - the first and third stub answers are `answered` with `question_script=cyrillic`, `answer_script=cyrillic`, `retried=0`,
    and the last line of the system message and of the user message say "in Cyrillic script";
  - the second is `answered` with `question_script=latin`, `answer_script=latin`, `retried=0`, both last lines say "in Latin
    script";
  - `prompt_version=a6` and `check_version=c2` on each.
  - both keywords at once raise `ValueError`.
- **Trace:** `ANSWER_WRITTEN prompt_version=a6 question_script=cyrillic answer_script=cyrillic state=answered retried=0`
  twice, and `question_script=latin answer_script=latin state=answered retried=0` once.

### AC-19 · On the months stand, Russian questions that name things in Latin are answered, not refused (live)

- **Verified by:** the months stand (the planning session's stand on the invented corpus «months», started from the tested
  tree, its `answer` job on its declared provider), over MCP `answer` with `graph: false`, each asked once: «Кто CTO в Qadam
  AI?», «Когда Series A у Qadam?», «Кто CTO и CFO в Qadam AI?», and one Latin question that names a person of the corpus in
  Cyrillic by first and last name, «Who is <Имя Фамилия>?», the person chosen by the Verifier from the corpus's invented
  notes and named in the evidence. Spend: at most USD 0.02 of real charge (4 answers with their meaning checks; Flash's
  answer is about USD 0.001). Reported beside it, with no model call: `script_of` before and after on the control set's 40
  questions, by question ID, listing those whose script changes (old → new).
- **Passes when:** the three Russian questions log `question_script=cyrillic` and the Latin one `question_script=latin`;
  none of the four is `rejected`; each is `answered` or `not_found`, with `answer_script` equal to its `question_script` or
  `-`; the evidence gives each answer's operation ID, `retried`, `other_script`, state and cost, and the summed real charge is
  at most USD 0.02 (a call booked without a cost figure is named as such, not counted as a real charge). The list of changed
  control-set questions is in the evidence, even when it is empty.
- **Trace:** `ANSWER_WRITTEN prompt_version=a6 question_script=cyrillic graph_decided_by=request` three times and
  `question_script=latin` once, each with `answer_script` equal to its `question_script` (or `-` when `state=not_found`) and
  no `reason=wrong_language`; `MCP_ANSWER_READ` for each.

### AC-20 · The tests and checks pass, and only Amendment 5's scope changed

- **Verified by:** `uv run --locked pytest` in `apps/search`; `pnpm check` and `pnpm test` at the root;
  `python3 methodology/gm.py check .` in `apps/mdfy-pipeline`; `git diff --stat` against `01d6b88`.
- **Passes when:** all pass; the answer's side of `script_of`, `QUOTED`, `without_quotes`, `PROMPT_VERSION`,
  `CHECK_VERSION`, the prompt's text, the retry, `other_script`'s inputs, the log's fields and every request and answer shape
  of the child and the tools are unchanged; no dependency or lock file changed; only the code and the records of Amendment
  5's scope changed.
- **Trace:** `git diff --stat`.

### Scope of change of Amendment 5

Code, which may change:
- `apps/search/src/kos_search/answer.py`: `script_of` (the set 1 of the question and the passages, its ranking, and the
  keyword `passages`), `words_of` or a helper beside it that marks the words that open a sentence,
  `other_script`'s call to `script_of` (`passages=True`); their docstrings;
- `apps/search/tests/test_router_and_select.py` (the one assertion above and AC-18's cases), `apps/search/tests/test_answer.py`
  (AC-18's cases), or a new test file in `apps/search/tests/` for them;
- `apps/search/AGENTS.md`: the phrase on `script_of` ("the question keeps three fallback sets") says that a word opening a
  sentence counts in the question's first set.

Records, which change with it: this specification; the task T-141; `apps/mdfy-pipeline/docs/STATE.md`; DEC-093's pointer line
to this amendment.

Must not change: the answer's side of the rule; anything in `apps/server/`, `apps/web/`, `apps/graph/` and the pipeline's
code; the prompt, its versions and the log.

**With the next prompt change.** The task planned next on this line, in which the answer keeps the passages' details,
changes the answer's prompt. Its before-run is taken on this amendment's code, so a script that changed here is not counted
as the prompt's effect.

Nothing else.

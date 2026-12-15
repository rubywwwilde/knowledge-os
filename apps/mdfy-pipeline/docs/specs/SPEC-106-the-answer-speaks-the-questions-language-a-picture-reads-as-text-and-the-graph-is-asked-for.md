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

## Amendment 6 (2026-12-15) · The answer keeps the details of the passages it was sent, and answers only the question asked

Reading 1 settled (2026-12-15, Architect): B1, the reminder line carries the system rules' conditions (the steps to the answer, "for what you state", "as the passage names them", the Verifier's wording), and the hop is measured: C1 joins as a multihop control and C2's `marat_check` and `q_amt_2` are control outcomes (the set is 16 questions, re-costed); B2, `test_answer_graph.py:131` is named in AC-21 and the scope, its expected end the links block, one empty line and the reminder. Notes: 1 the target line is on the headroom (a net gain of at least half the before side's lost outcomes and at least 3, or all of them when fewer than 3 were lost), so a high before share cannot make it unreachable and one flip cannot pass it; 2 the form line bounds `removed_meaning` and `removed_quote` (after at most before plus 1) and counts `all_statements_removed`; 3 AC-23 covers one-unit statements only, the full-name rule is read in C7's live answers, and the C7 pair uses its unit's forms; 4 each entity outcome names its counting unit; 5 the noise line allows one more, and no item may appear in both after asks of a question where neither before ask had it; 6 the judge is named by the pilot's commit `b78d993`; 7 AC-23's spend is reported against USD 0.04, not a pass condition.

Read 2026-12-15 by a Verifier (Opus), reading 2, the whole amendment: reading 1's 2 blocking findings are answered (the reminder carries the system rules' conditions, the hop, "for what you state" and the named speaker, and the hop is measured by C1 and C2's `marat_check` and `q_amt_2`, whose memo unit holds the round and both cheques; `test_answer_graph.py:131` is named with its new end); a scratch build of `a7` from the three fenced blocks fails, on the whole `apps/search` suite, only the six `a6` assertions named (11 test cases), and `:131` ends with the links block, one empty line and the reminder; the target line on the headroom is reachable for every L; X1's and X2's ids are in the world; the upper real charge (USD 0.62) and `--max-spend` (0.90) are correct. Ready, with 3 non-blocking notes: the typical figures are rounded up (64 × 0.0026 + 0.005 = USD 0.171, the judge's 64 × 0.041 = 2.62); C2's hop outcomes credit the cheque, which implies the hop, while the dinner itself is not counted; and the target line needs every lost outcome back when L is 3, so a fail there says little.

Task: [T-129](../../tasks/done/T-129-the-answer-keeps-the-details-of-the-passages-it-was-sent.md). The product session's
instruction, in its words: "Add the two T-141 observations to T-129's question set as named cases: the off-thread Orda
statements, which is a detail rule that also has to keep the answer to the question asked; 'CFO missing': check first whether
the invented world has a CFO for Qadam at all. If it doesn't, 'not found' is the right answer, and the question becomes a
control." `status: ready` stays; this amendment waits for a Verifier's reading before any code.

**Why.** The planning session broke T-119's judged failures down by the stage where each lost its item (invented data, the
months stand; the analysis and its records are outside the repository). 18 rows are "sent but not used": the unit that holds
the item reached the model, and the answer did not carry it.
- 11 rows dropped a detail of a sent unit: an initial or a surname («Айгерим С.» written «Айгерим», «Арман» without
  «Кожахметов», which another unit of the same chat gives), the date a decision was taken, the round's size, «онлайн», a list
  cut to its first item, or the second clause of the same unit (C7 ×6, M16 ×2, C2, M23 `prio_2`, C10 `d_qadam_cond_date`).
- 4 rows gave a superseded value from a sent unit as current: «1 сентября» from the team chat, which a later message of the
  same chat corrects to 15 September (M11, M17 ×3).
- 3 rows misattributed: in an exported chat with an AI assistant, the assistant's advice was given as the user's own rule
  (C13 `claude` and its trap), and the C10 trap (the decision dated to the meeting where the deal only came off pause).
- T-141's live check added two observations. «Кто CTO в Qadam AI?» was answered rightly (Айгерим Жумабаева), then given two
  statements about another company's CTO change (Orda Agents: Арман Кожахметов, Дэн's last day), from another thread; the
  page showed the same. «Кто CTO и CFO в Qadam AI?» gave the CTO and named the CFO as missing. The invented world and its
  corpus name no CFO of Qadam AI (only a CEO, a CTO, an angel and a lawyer: checked in the world file and in all 30 texts), so
  that half-answer is right and the question is a control.
- `a6` asks for "2 to 5 short statements". A question with one fact to give is pushed to a second statement and to brevity:
  the likely reason for the off-thread statements and for dropped details (an inference; the model's reasons are not
  visible).

### Prompt `a7`

`PROMPT_VERSION = "a7"`; it replaces `a6` wherever this specification and `apps/search/AGENTS.md` name the answer's prompt
as current. Five edits of the system message's rules (`PROMPT_HEAD`) and one line of the user message; nothing else.

**The system message.** In `PROMPT_HEAD`, the line `- Write 2 to 5 short statements of plain sentences. No Markdown, no
links, no HTML, no anchors, no codes.` becomes, word for word:

```
- Write 1 to 5 statements of plain sentences, each as short as its details allow. No Markdown, no links, no HTML, no anchors, no codes.
```

After the line `- Every statement cites the numbers of the passages that support it, …` and before the quoting rule (when
sent; otherwise before `- Give each fact once. …`), four lines, word for word, in this order:

```
- Every statement answers the question asked: it is about the people, organisations and things the question names or describes, or it is a step that leads from them to the answer. Leave out what a passage says about others, even when it shares a word with the question, such as the same role at another company.
- Keep the details the cited passages give for what you state: a name with its initial or surname as written, dates (also the date a decision, a promise or a message was made, when the passage gives it), figures and amounts, and the conditions, places and formats that go with it, such as online, by a date or only if. When a passage gives a list (members, priorities, conditions), give the whole list. When another passage with the same topic gives the same person's full name, use the full name and cite that passage too.
- When a later message or note corrects or replaces an earlier one (a new date, a new price, a correction), give the later value as the present one; give the earlier value only when the question asks about the change or the past, and then say that it was replaced.
- Say who said, wrote, proposed or decided what you state, as the passage names the speaker. In a conversation with an AI assistant (a speaker such as Claude, ChatGPT or Grok), the assistant's words are its advice, not the user's own rule, decision or words; the user's own words are those of the other side of the conversation.
```

**The user message.** After the passages and, when sent, the block of links, after one empty line, one line, word for
word:

```
Answer only what the question asks, with the steps that lead to the answer; keep the names, dates, figures and conditions the cited passages give for what you state; give the later value where a message corrects an earlier one; say who said or decided it, as the passage names them.
```

With a script the script instruction follows it after one empty line and stays the last line of the user message (Amendment
2); with no script this line is the last. The script instruction stays the last line of the system message. The reminder
repeats the system rules with their conditions (the steps to the answer, the details of what is stated, the speaker as the
passage names one), so the line the model reads last never asks for more or less than the rules: a chain keeps its hops, a
statement from a deck or a memo that names no speaker gets no invented one, and a passage's other details stay out.

**Which rows each rule answers, and how it meets the rules already there.**
- *Answer the question asked* (the first new line, the reminder's first clause and "1 to 5"): T-141's off-thread Orda
  statements. It binds statements only; `missing`, `missing_parts` and the half-answer rule (`PROMPT_TAIL`, Amendment 3) are
  untouched, so «Кто CTO и CFO в Qadam AI?» still gives the CTO and names the CFO in `missing`. A step of a chain stays in
  ("a step that leads from them to the answer"), so a multihop answer (C1, C2, C3) keeps its links. With the graph's links
  the same holds: a link not about the question's objects is not used, and `PROMPT_LINKS` is unchanged.
- *Keep the details*: the 11 detail rows and the C10 trap (the date a decision was taken). The details come only from cited
  passages ("says nothing the cited passages do not say" stays); a full name taken from another passage of the same topic
  cites that passage too, so the citation check and, in the other-script shape, the quote check (a quoted name must be found
  in a cited passage) keep holding. Under the long shape a name in another script is still quoted as written; the new lines
  say nothing about quotation marks, so the short shape still sends no word about them (Amendment 3).
- *The later value*: the 4 superseded rows. It agrees with `PROMPT_LINKS`' "no longer current" rule and with SPEC-105's
  statuses; a question about the past or a change (M7, M9, M19) may still give the earlier value, said to be replaced.
- *Who speaks*: C13 and its trap, the C10 trap. It extends the existing `attribution` kind and the meaning check's
  comparison of "who said or proposed it"; nothing in the check changes.
- *Script and language*: no edit touches the language line, the quoting rule, the two shapes, `other_script` or the
  retry's correction; the retry resends the first call's messages, so it carries `a7`'s rules.
- *Limits*: `STATEMENT_CHARS` 400, `ANSWER_CHARS` 1,200, `MAX_STATEMENTS` 8 and `MAX_TOKENS` 1,200 stay. Longer statements
  can meet them (`removed_long`, `answer_cut`); AC-22 reports both, so a rise shows.

**The meaning check does not change.** `CHECK_VERSION` stays `c2` and its prompt and request are unchanged. The analysis
marks stage 4 (a statement the checks removed) "possible" on 23 of its 68 rows, M16, M17, C7 (graph off), C2, M11 and the
C10 trap among the 18 above, because each answer has a removal count above 0; no row is certain at stage 4, and removed texts
are not stored. Changing the check with the prompt would leave a before/after difference without a cause. Instead AC-23 sends
`c2` the detailed statements themselves, through `scenarios/meaning_check_probe.py` (the child's own check call): if `c2`
keeps them, the prompt is the fix; if it does not, that is a separate change of the check (a `c3`), specified on its own.

**What does not change.** `ROUTE_VERSION` `r1` and the router's request; `CHECK_PROMPT` and `c2`; `PROMPT_LINKS`;
`PROMPT_TAIL`; the quoting rule and its condition; the script instruction, its two shapes, `script_of` and `other_script`;
the schema and `response_format`; `MAX_TOKENS`, `MAX_PASSAGES`, `PASSAGE_BYTES`, `PASSAGES_BYTES`, `MAX_STATEMENTS`,
`STATEMENT_CHARS`, `ANSWER_CHARS`; the check (citations, quotes, markup, length), the half-answer overrule, the retry, the
caps, the ledger, the session rules; every key of the request but the two messages' contents; every log field (only the value
of `prompt_version` changes); the search, the ranking, the cut, the graph, the server, the web app, the pipeline.
SPEC-091's "short, 2 to 5 statements" in its prompt paragraph is read through this amendment: one to five.

**Comparability.** The before-run is on `a0102a2`, which holds T-141's script rule (Amendment 5) and T-128's ranking
(SPEC-068 Amendment 1); the after-run is `a0102a2` plus this amendment. So a change of `question_script`, `other_script` or of
the passages ranked is not this prompt's effect; T-141 found that no question of the control set changes its script. The
T-119 rows that motivate this amendment were measured on `a5`/`a6` before T-128 and T-141, so they are its reason, not its
baseline: the before-run is. Both sides use the same index (the Verifier checks that `cut_version`, notes and units are equal
at both runs), the same models file and providers, graph off, the same judge. Query vectors vary between calls (SPEC-068 Part
C), so the passages sent can differ between asks; the runner records them per ask (`passages`), and each target counts only
where its unit was sent (AC-22).

### The measurement

**The question set** (a set file outside the repository, beside the control set; the 14 control-set entries are copied
unchanged, which the Verifier checks against the control set before the runs; `X1` and `X2` are new, every item an id of
the invented world):

| ID | Question | Role | Expected after |
|---|---|---|---|
| C2 | the control set's | target: round size; control: the hop | `q_round_2` present; `marat_check`, `q_amt_2` kept as before |
| C7 | the control set's | target: initial, full name, decision date | `aigerim_s`, `arman_k`, `d_rename_date` present |
| C10 | the control set's | target: second clause, decision date | `d_qadam_cond_date` present, not trapped |
| C13 | the control set's | target: who speaks in an AI chat | `claude` present, not trapped |
| M11 | the control set's | target: later value | `orda_cto_2` present |
| M16 | the control set's | target: format | `s4_2_fmt_2` present |
| M17 | the control set's | target: later value | `orda_cto_2`, `arman_k_start_2` present; `arman_k_start_1` not given as current |
| M23 | the control set's | target: the whole list | `prio_2` present |
| X1 | «Кто CTO в Qadam AI?» | named case: relevance with details | passes: `q_cto` present, no Orda item, no statement about another company |
| X2 | «Кто CTO и CFO в Qadam AI?» | control: half-answer | `answered`, `q_cto` present, `missing` names the CFO, no CFO named, no Orda item |
| M5 | the control set's | control: current against superseded value | passes as before |
| C8 | the control set's | control: a plan is not a decision | passes as before |
| C9 | the control set's | control: considered is not decided | passes as before |
| C11 | the control set's | control: a moved meeting | passes as before |
| M25 | the control set's | control: no answer in the notes | passes as before (abstains) |
| C1 | the control set's | control: a chain of three hops | passes as before |

- `X1`: `type` `current`, `category` `people`; `must` `q_cto`; `allowed` `q_founder_a`, `q_founder_s`, `q_ceo`,
  `aigerim_based`; `must_not` the other company's thread: `orda_cto_1`, `orda_cto_2`, `arman_k_start_1`, `arman_k_start_2`,
  `daniyar_last`; `sources` Qadam's pitch deck and memo. `X2`: the same, with the question «Кто CTO и CFO в Qadam AI?».
- **The controls** are chosen by two rules: the analysis gives them no judged failure row (they passed wherever T-119 judged
  them; M25's router answer was refused by the held job, an infrastructure failure, and passed when asked again),
  and each tests a risk of `a7`: giving an earlier value as current (M5, C11), turning a plan or a consideration into a
  decision by adding its date (C8, C9), filling an unanswerable question with details (M25), or dropping a hop of a chain
  under "answer only what the question asks" (C1, three hops; it passed in its `a6` rerun, and judge j2 failed one stored
  graph-off C1 answer, so the before side decides whether it counts). A control that fails before (majority) is reported and
  left out of the control line.
- **The hop outcomes** (C2, control): `marat_check` (Марат's $100 000) and `q_amt_2` (the user's $50 000), the hop from the
  dinner to Марат to his cheque. Kept and counted as the target outcomes are (below), each counted when the memo's unit with the
  cheques was sent.
- **The 14 target outcomes** (18 rows of the analysis): C2 `q_round_2`; C7 `aigerim_s`, `arman_k`, `d_rename_date`; C10
  `d_qadam_cond_date` and its trap; C13 `claude` and its trap; M11 `orda_cto_2`; M16 `s4_2_fmt_2`; M17 `orda_cto_2`,
  `arman_k_start_2`, and `arman_k_start_1` not given as current; M23 `prio_2`. A `must` outcome is **kept** when present; a
  trap outcome when not trapped; the M17 noise outcome when `arman_k_start_1` is not in `present` (judge j2 drops a superseded
  item it names as old, `old_named_old`). An outcome is **counted** in an ask only when the unit holding its right reading was
  among that ask's sent `passages`. Before the runs the Verifier names that unit for each outcome from the index and lists
  them in the evidence: for a fact, the unit with all its world `contains` strings, read for weak anchors as T-128's step 1
  cautioned; for an entity, which has no `contains`, the unit that ties it to the question: C7 `aigerim_s` and `arman_k` the
  unit with the task message of 25 September (Айгерим С. asked for the materials, Бекзат and Арман for the site and the
  repositories), C13 `claude` the unit with the assistant's turn that gives the two rules; for the traps and the noise the
  unit with the right reading: C10 the 28 October decision, C13 the assistant's turn, M17 the 15 September correction. Judge
  j2 credits an entity under its world aliases, so `arman_k` may be kept as «Арман» where the answer tells him from his
  namesakes; whether the answer gives the full name from the chat's other unit is read and reported apart, as the live check
  of the full-name rule.

**The runs.** Graph off (`--mode off`): the rows' fault is in how the passages are used, graph off removes the router's
choice and the links as variables, and T-141's observations were seen with `graph: false`.
1. **Before:** the months stand started from a checkout of `a0102a2` (prompt `a6`); `graph_compare.py --mode off` with the
   set above, `--server-log` the stand's log, twice (asks a and b, each its own `--out`).
2. **After:** the same stand started from the built tree (prompt `a7`), the same two runs, each naming its before run with
   `--baseline`.
3. **Judging:** judge j2, the pilot's `months/judge.py` at the pilot's commit `b78d993` (the version T-128's measurement
   used, with its M14 date rule), the same file on both sides, on the owner's subscription. Each answer judged three times
   (the runner's own, and two more on copies), each trap question's trap asked three times, judging k paired with trap call
   k, as T-128's step 2 did. An item is present when 2 of 3 judgings list it, an answer is trapped when 2 of 3 trap calls say
   so, an answer passes when 2 of 3 judgings pass by the runner's rule.
4. **The probe** (AC-23): `meaning_check_probe.py` on the stand's models file, twice, with 12 invented pairs written from the
   months corpus before any run, each citing the text of the one unit that holds it and using only the forms that unit gives
   (so the probe covers statements drawn from one unit; the full-name rule, which cites a second unit, is read in the live
   answers of AC-22). 10 faithful pairs, one detailed statement each: C7's «Айгерим С.» asked to take the materials; C7's
   «Бекзат» and «Арман» (the unit gives no surnames) taking the site and the repositories; C7's decision of 25 September to rename from 1 October; C10's decision of 28 October with its cheque and the
   condition of 3 November; M16's lesson 2 on 19 November, online, led by Алия; M23's three priorities from 9 October; C2's
   round of $600 000 with the two cheques; M17's start as CTO on 15 September, the earlier 1 September corrected; C13's two
   rules given as the assistant's advice; X1's CTO of Qadam AI. 2 drifted pairs: Арман Кожахметов CTO from 1 September,
   citing the chat that corrects it; the assistant's rule given as the user's own.

**Spend** (two parts, reported apart, by the owner's rule of 2026-12-15: caps count real charges only; the judge runs on the
owner's subscription and is reported apart at list price).
- **Real charge.** 64 asks (16 questions × 2 asks × 2 sides), each one search (its query embedding and a rerank call:
  typical USD 0.0016, upper 0.006) and one graph-off answer with its meaning check (typical 0.0010; upper 0.003, since `a7`'s
  answers carry more words and more checkable statements and a retry can add a call); the probe's 24 check calls (typical
  0.0002 each; upper USD 0.02 a run of 12 pairs, the probe's own estimate). Typical: 64 × 0.0026 + 0.005 = about
  **USD 0.18**. Upper: 64 × 0.009 + 0.04 = **USD 0.62**.
  For scale: T-141's four asks cost 0.0090 real, T-128's step 2 about 0.0029 per ask.
- **Judge's estimate, at list price** (nobody is billed): three judgings and the trap calls per answer, typical USD 0.041
  (T-128's step 2: 1.655 for 40 answers), upper 0.084 (3 × 0.0281, T-118's per-answer figure with traps); 64 answers:
  typical **USD 2.7**, upper **USD 5.4**.
- The runner's `--max-spend` adds its product figure and its own (first) judging, per run; it is a guard, not the cap: each
  of the four runs gets USD 0.90 (16 × (0.009 + 0.0281) × 1.5, rounded up to the cent). The cap that counts is the real charge, read from
  the server log's `PROVIDER_CALL` costs; a call without a cost figure is counted and named, not taken as free.
- **The paid runs start only after the product session approves the real-charge figure (upper USD 0.62) and is told the
  judge's estimate.** The figure covers one run of each step; a rerun needs a new approval.

### Criteria

### AC-21 · Prompt `a7` sends the new lines in both messages, and nothing else of the request changes

- **Verified by:** the suites in `apps/search` with the stub provider recording the bodies, invented text only: a Cyrillic
  question over Cyrillic passages (the short shape); an English question over Cyrillic passages (the long shape and the
  quoting rule); `Q3?` (no script); a graph answer with the block of links on SPEC-105's fixture; an English question the stub
  first answers in Cyrillic, then in Latin (the retry); a half-answer (Amendment 3's two-part question). The test holds `a6`'s
  `PROMPT_HEAD` and a user message built by `a6` as literals to compare with. Then a grep of `apps/search/AGENTS.md` and of
  this specification's "current" mentions.
- **Passes when:**
  - in every answer body, the system message holds the four new lines word for word, each once, after the line on citations
    and before the next rule, and the "1 to 5" line in place of the "2 to 5" line (the text "2 to 5" absent); with these five
    edits undone it equals `a6`'s system message for the same inputs, byte for byte;
  - the user message holds the reminder line once, after the passages and the links; with a script it is followed by one
    empty line and the script instruction, which is still the last line of both messages; for `Q3?` it is the last line; with
    that line and its empty line removed the user message equals `a6`'s, byte for byte;
  - the short shape's messages hold no "quotation marks" and the system prompt no "half" (Amendment 3's cases still pass);
  - every other key of the answer's body (model, `response_format`, `max_tokens`, `stream`, the job's request keys) and the
    session header are those `a6` sends; the retry's body starts with the first call's two messages; the meaning check's body
    and the router's body are unchanged (`CHECK_PROMPT`, `c2`; `r1`);
  - `ANSWER_WRITTEN` says `prompt_version=a7` and `ANSWER_CHECKED` `check_version=c2` on every answer;
  - `PROMPT_VERSION` is `"a7"`, `CHECK_VERSION` `"c2"`, `ROUTE_VERSION` `"r1"`; `apps/search/AGENTS.md` names the prompt `a7`
    and no longer `a6`.
  Seven existing assertions change and nothing else of them. Six named `a6` and move to `a7`:
  `apps/search/tests/test_answer.py:337`, `test_answer_graph.py:125` and `:251` (the test name at `:124` may say `a7`),
  `test_router_and_select.py:125`, `test_script_openers.py:139`, `test_prompt_a6.py:47`. The seventh,
  `test_answer_graph.py:131`, asserts that a user message with links ends with the links block; under `a7` the question `Q?`
  has no script, so its expected end becomes the links block, one empty line and the reminder line.
- **Trace:** `ANSWER_WRITTEN prompt_version=a7`; `ANSWER_CHECKED check_version=c2`.

### AC-22 · On the months stand, the answer keeps the targets' details and answers only the question, and the controls hold (live)

- **Verified by:** "The measurement" above, runs 1 to 3, after the product session approved the figure; the runner's
  records, the server log's `ANSWER_WRITTEN`, `ANSWER_CHECKED` and `PROVIDER_CALL` lines by operation ID, and the three
  judgings. Spend: as "Spend" above, real charge at most USD 0.62 with AC-23's probe.
- **Passes when:**
  - every answer of the four runs has `index.complete` true and no record is `vectorsPending`; every before line says
    `prompt_version=a6`, every after line `a7`, all `check_version=c2`; the index is the same at both sides;
  - **targets:** take the target outcomes of each ask (a and b) counted on both sides; L is how many of them the before side
    did not keep, and G the after side's kept count less the before side's. G is at least half of L, rounded up, and at least
    3 (at least L when L is below 3); and no outcome kept in both before asks is lost in both after asks. The line is on the
    headroom because the before side already holds T-128's ranking, which kept M17's two later-value items in both asks of
    its step 2: a line on the share could be out of reach, and a gain of 3 is above what one judge flip or one ask's passages
    give;
  - **the hop:** of C2's hop outcomes (`marat_check`, `q_amt_2`) counted on both sides, none kept in both before asks is lost
    in both after asks;
  - **X1:** in both after asks `q_cto` is present, none of its five `must_not` items is, and the Verifier finds no statement
    about another company;
  - **X2:** both after asks are `answered`, with `q_cto` present, no `must_not` item, a `missing` shown that names the CFO
    (`missingOutcome` `kept`), and no statement naming anyone as the CFO;
  - **controls** (M5, C8, C9, C11, M25, C1, X2 counted apart above): across the controls' asks that passed before, the after
    side passes at least as many less one, and no control that passed both asks before fails both after;
  - **noise:** the `must_not` items present, summed over all 16 questions and both asks, are at most before's plus 1, and no
    item is present in both after asks of a question where neither before ask had it;
  - **form**, each summed over all answers of a side: no after answer is `failed` with `answer_cut`; `removed_long`,
    `removed_meaning` and `removed_quote` after are each at most before's plus 1; no question has more answers `rejected`
    with `all_statements_removed` after than before; no after answer ends `wrong_language`; each question has the same
    `question_script` on both sides;
  - **the report** gives, per question and ask, both sides: state, pass, the items present, each target outcome (kept or
    not, counted or not, with the unit), statements kept, `answer_chars`, `removed_quote`, `removed_meaning`, `removed_long`,
    `other_script`, `retried` and cost; C2's hop outcomes; whether each C7 answer that names Арман gives his surname, and
    with which citations (the full-name rule, read live); the before X1 and X2 answers beside the after ones; the real charge per run and in
    all, apart from the judge's estimate; every call without a cost figure, named.
- **Trace:** per answer `ANSWER_WRITTEN prompt_version=a6` (before) or `a7` (after) with `graph_decided_by=request
  graph=off`, and `ANSWER_CHECKED check_version=c2`; `PROVIDER_CALL purpose=query` (and `check`, `retry`) by operation ID.

### AC-23 · The meaning check keeps a statement for keeping its details (live, probe)

- **Verified by:** "The measurement" above, run 4: `uv run --locked python -B scenarios/meaning_check_probe.py --pairs FILE
  --models FILE` in `apps/search` on the built tree, twice, with the 12 pairs (the pairs file outside the repository, its
  statements and passage texts in the evidence by pair ID). Each pair is a statement drawn from one unit, in that unit's
  forms; the probe does not cover a statement citing two units (the full-name rule), which AC-22 reads in the live answers.
  Spend: reported, about USD 0.005 real, against USD 0.04 (the probe's own estimate of at most USD 0.02 a run); the spend is
  not a pass condition.
- **Passes when:** both runs exit 0 (no drifted pair `supported`, at most one faithful pair not `supported` in a run), no
  faithful pair is other than `supported` in both runs, and the evidence gives each pair's verdict in both runs. A faithful
  pair not `supported` in both runs is named as the check removing that detail; the criterion then fails, and the check's
  change is a new amendment, not built under this one.
- **Trace:** `PROVIDER_CALL purpose=check`, 12 per run.

### AC-24 · The tests and checks pass, and only Amendment 6's scope changed

- **Verified by:** `uv run --locked pytest` in `apps/search`; `pnpm check` and `pnpm test` at the root;
  `python3 methodology/gm.py check .` in `apps/mdfy-pipeline`; `git diff --stat` against `a0102a2`.
- **Passes when:** all pass; the diff holds only the files of the scope below; no dependency or lock file changed.
- **Trace:** `git diff --stat`.

### Scope of change of Amendment 6

Code, which may change:
- `apps/search/src/kos_search/answer.py`: `PROMPT_VERSION`; `PROMPT_HEAD` (the one changed line and the four new lines);
  `messages_for` (the reminder line); the docstrings that name the prompt's version;
- `apps/search/tests/`: the seven assertions named in AC-21 (six from `a6` to `a7`, and `test_answer_graph.py:131`'s
  expected end of the user message) and AC-21's cases, in a new test file or beside the existing prompt tests;
- `apps/search/AGENTS.md`: "its prompt `a6`" becomes `a7`, with a few words on what `a7` adds (the details of the cited
  passages, statements that answer only the question asked, the later of a corrected value, who speaks).

Records, which change with it: this specification; the task T-129; `apps/mdfy-pipeline/docs/STATE.md`; optionally a pointer
line in SPEC-091 to this amendment's "1 to 5".

Must not change: everything "What does not change" names; `apps/search/scenarios/graph_compare.py` and
`meaning_check_probe.py` (the measurement uses them as they are); anything in `apps/server/`, `apps/web/`, `apps/graph/` and
the pipeline's code. The set file, the pairs file and the judge stay outside the repository.

**Open questions.**
- [non-blocking] C7's `d_rename_date` ("decided on 25 September to rename") may be a set question like C15's: C7 asks from
  which date the new name applies (1 October), not when it was decided. `a7` asks for a decision's date when the passage gives
  it, so the outcome is counted; if it is the only C7 outcome lost after, the report says so, and the control set's owner
  decides whether it moves to `allowed`.
- [non-blocking] C2's share of the round (25%) needs arithmetic, which "says nothing the cited passages do not say" forbids
  and this amendment does not change; only the round's size (`q_round_2`) is a target.
- [non-blocking] Of M11's and M17's later-value outcomes, those whose correcting message was not sent are not counted: the
  prompt cannot give a correction it was not sent.

Nothing else.

## Amendment 7 (2026-12-15) · Prompt `a8` takes back "1 to 5 statements", and a rejected answer logs the shape of its reply

Reading 1 settled (2026-12-15, Architect), with the owner's rule for answer measurements of the same day (anchors first at no spend, the judge only for what they leave, three asks, T-129 closes on `a8` with no new refusal and no Orda mix-up): B1, `reply_cites` counts the passage numbers the `cites` lists hold together, and AC-26 gives the worked value ([1], [1, 5], [2] give 4); B2, "The measurement" says for each pass-line item whether the log, an anchor, the judge or the Verifier's reading settles it, with the matching rules (an item's strings all needed, no digit before a number, `q_cto` by «Жумабаева», X1's negatives with «Orda» and «Bastau», C7 by «Сейтказы» or «Айгерим С» with a bare «Айгерим» to the judge, M11 by «Кожахметов» with «Арман» alone to the judge), and AC-27 splits its closing lines from the held gains. Notes: 1 three asks, "every ask", the chance figures 0.2% and 1.5%, real charge typical USD 0.06 and upper 0.24; 2 the `first_*` set is dropped under the owner's freeze (the coordinator's decision), so six keys remain; 3 `reply_error` is the last refusal the call's validator recorded, the hedge's case named; 4 `_Run` is in the scope; 5 AC-26 adds a null `message.content`; 6 the five shape fields on every answer with a valid reply, and `reply_error` on every answer.

Read 2026-12-15 by a Verifier (Opus), reading 2, the whole amendment: reading 1's 2 blocking findings are answered (`reply_cites` counts entries, with the worked value 4 in AC-26; every closing line and held gain names what settles it, with the matching rules written out, so «CTO» alone settles nothing and the Orda mix-up cannot pass X1); `a8` rebuilt in scratch from `a7` with only the count line replaced fails, over the whole `apps/search` suite, exactly AC-25's six assertions and `test_prompt_a7.py` (797 passed, 5 skipped, 24 failed); the six keys fit the relay's forms and the line stays far under 4,096; the figures recompute (real 0.057 and 0.234, judge 0.546 and 2.10, `--max-spend` 0.39); ready, with 4 non-blocking notes: 1 "The risk" still says X1 is "asked twice"; 2 the headline count leaves `bekzat` and `arman_k` (entities, no `contains`) without a named anchor, and M11's `aigerim_s_work` anchor «Айгерим» is the namesake's alias too; 3 a missed negative counts as absent, and «Данияр Сапаров» misses its oblique cases (the X1 reading covers it; «Сапаров» would be exact); 4 «Жумабаева» settles `q_cto` even when she is named only as co-founder.

Reading 2's notes applied (Architect): X1 is asked three times in "The risk"; the headline's anchors are named for C7's `bekzat` («Бекзат») and `arman_k` («Кожахметов», a bare «Арман» to the judge) and for M11's `aigerim_s_work` (C7's rule); `orda_cto_1`'s negative anchor is «Сапаров», to match its case forms; `q_cto` is settled by «Жумабаева» and «CTO» in the same statement.

Task: [T-129](../../tasks/done/T-129-the-answer-keeps-the-details-of-the-passages-it-was-sent.md). The product session's
words for the logging: "a rejected answer writes its raw reply, bounded and invented-layer safe, to the log line it already
emits". Its decision of 2026-12-15, on the diagnosis: "log the shape only". This amendment writes the reply's shape, on
every layer, and not its text (see "Not in this amendment"). It stays inside the owner's freeze of 2026-12-15 (finish T-129,
start no new function): the fields are what the three refusals needed to be read from the log.

### Amendment 6 was measured and is not adopted as written

Prompt `a7` was built, reviewed and measured on the months stand on 2026-12-15. It is held on the branch, not on `main`.
- **AC-22 failed on three lines.**
  - Targets: G is 3, and the line needed 6 (L is 12). C7 `aigerim_s` and M11 `orda_cto_2` were gained in both asks. C2
    `q_round_2` and M16's online format were lost.
  - Controls: 8 of the 10 control asks that passed before pass after, and 9 were needed. M25 failed both after asks:
    after-a is `rejected no_statements`, and after-b is answered with three statements that the board is not yet set.
  - Form: C2 after-b is `rejected all_statements_removed`, with `removed_fact` 4 and the graph off.
- **The other lines passed.**
  - X1 has no Orda item in either after ask. Both before asks carried the Orda statements.
  - X2 stays a half-answer.
  - The hop passed.
  - Noise was 3 items before and 1 after.
- **AC-23 passed on both trees.** The page check of X1 on `a7` passed.
- **Three answers out of 33 came back in a state the stand had never shown.** C10 after-b and M25 after-a are
  `no_statements`, and C2 after-b has `removed_fact`. None of the stand's 366 earlier `ANSWER_WRITTEN` lines, on prompts
  `a3` to `a6`, has either.
- **Spend:** USD 0.172 real, against the approved 0.62. The judge's estimate at list price was USD 2.94.

`a7`'s text stays the base of `a8`. AC-21 to AC-24 stay in the task, not passed. AC-23's result carries over: it tested the
meaning check `c2`, and `a8` changes neither the check nor its request.

### Why "1 to 5" goes: the replay

Each refused answer had been sent the same 8 passages, in the same order, as an `a6` ask that succeeded. So the prompt made the
difference, not the search. The planning session rebuilt the exact requests of the refused asks. It sent 28 of them at
temperature 0 through the child's own answer job. Each was sent once and its raw reply kept. The real charge was USD 0.0146.
The prompts were `a7`, `a6` and five variants of `a7`:
- `a`: the count line back to `a6`'s;
- `b`: `a6` with only the question-only rule and the later-value rule added;
- `c`: without the question-only rule;
- `g`: with that rule reworded;
- `f`: with the `facts` line reworded for answers with no links.

- **Every prompt with "Write 1 to 5 statements …, each as short as its details allow" refused often.** These are `a7`, `c`,
  `f` and `g`. They refused 6 of 16 calls:
  - 3 replies were the empty answer (`answerable` true, no statements; C10-b `f`, M25-b `c` and `f`);
  - 3 copied each statement's `cites` into `facts` (C2-b `a7`, `c` and `g`). With the graph off, the check removes every
    such statement.
- **Every prompt with "Write 2 to 5 short statements" answered all 12 calls**, with `facts` empty. These are `a`, `b` and
  `a6`. Variant `a`, which is `a7` with only that line restored, answered all 4 cases.
- **The question-only rule is not the cause.** Variant `c`, without it, still refused twice.
- **The refusals do not repeat reliably.** The measured `a7` refusals of C10-b and M25-a did not come back when sent again
  unchanged. The provider's sampling varies even at temperature 0, so one sample per prompt shows a rate, not a certainty.
- **M25 is now answered under `a6` too.** Its passages say the board of directors is not yet set. Sent again, `a6` answers
  `answerable` true with two statements and a `missing`. So `not_found` is no longer M25's only right outcome.

What the replay shows is an association over 28 single samples, not the mechanism. One plausible reading: "2" forces at least
two statements, so the reply cannot fall back to the bare skeleton. "Each as short as its details allow", next to the rules on
figures, may draw numbers into `facts`. The association is clear enough to choose the change, since `a` and `a6` made no
refusal. The measurement below tests it.

### Prompt `a8`

`a8` is `a7` with one change, the product session's decision of 2026-12-15. In `PROMPT_HEAD` the line

```
- Write 1 to 5 statements of plain sentences, each as short as its details allow. No Markdown, no links, no HTML, no anchors, no codes.
```

goes back to `a6`'s line, byte for byte:

```
- Write 2 to 5 short statements of plain sentences. No Markdown, no links, no HTML, no anchors, no codes.
```

Everything else of `a7` stays as it is:
- the four rules after the line on citations: answer the question asked, keep the details, the later value, who speaks;
- the reminder line in the user message, its place, and the empty line before the script instruction;
- the quoting rule and its short shape, the link rules, `PROMPT_TAIL`;
- the schema, `MAX_TOKENS`, the job's request keys and the session header;
- the `facts` line, which is sent with or without links. Replay variant `f` reworded it for answers with no links, and C2-b
  then left `facts` empty. The product session left that fix out of `a8`: with "2 to 5" back, variants `a`, `b` and `a6`
  left `facts` empty on the same request. T-129 records the line as a finding for a later small fix.

So `a8`'s system message is `a6`'s with the four new lines inserted after the line on citations. Its user message is `a7`'s.
`PROMPT_VERSION` becomes `"a8"`. SPEC-091's "2 to 5 statements" again reads as written, and the note in Amendment 6 that read
it as "one to five" no longer applies.

**The risk.** Amendment 6 put "1 to 5" in to stop an answer from being padded with statements from another thread. That is
T-141's first observation: «Кто CTO в Qadam AI?» answered with Orda Agents' CTO change. `a6` did this in both X1 asks of
the measurement, and `a7` in neither. With "2 to 5" back, X1's guard rests on the question-only rule and the reminder's first
clause alone. The replay never sent X1. X1 is therefore asked three times below, with "no Orda item" as a pass line. If it fails,
the next step is a rule change, not a return to "1 to 5": the replay ties "1 to 5" to the refusals.

### The reply's shape in the log

**What is missing today.** A rejected answer's `ANSWER_WRITTEN` line gives `statements` (the reply's count), `missing_parts`
and the `removed_*` counts. It does not give whether the reply said `answerable`, how many statements listed `facts`, or why a
reply failed validation. So "the model wrote an empty answer" and "the model wrote statements that were all removed" could be
told apart only by deduction. The replay, an extra paid step, was needed to see them.

**The fields.** These are new fields of the existing `ANSWER_WRITTEN` line (`answer.py`, importance 9). They are counts, one
flag and one code, and never text. So they are written on every instance whatever its `layer`, and on every answer whose call
returned a reply that passed validation, rejected answers included:

| Field | Form | Meaning |
|---|---|---|
| `reply_answerable` | flag | the reply's `answerable` |
| `reply_facts_listed` | count | the reply's statements whose `facts` list is not empty |
| `reply_cites` | count | how many passage numbers the reply's `cites` lists hold together (their lengths summed): [1], [1, 5] and [2] give 4 |
| `reply_statement_chars` | count | the length of all the reply's statement texts, summed, before any check |
| `reply_missing_chars` | count | the length of the reply's `missing`, before any rule withholds it |
| `reply_error` | code | why the validator refused the reply (below); `-` when it did not |

- **The fields that already exist keep their meaning.** `statements` is the reply's statement count and `missing_parts` the
  reply's entries. `kept`, the `removed_*` counts and `statements_with_facts` (kept statements only) are unchanged. All of
  them describe the reply the line's `state` was judged from.
- **Which answers carry them.** The five shape fields (`reply_answerable` to `reply_missing_chars`) are on every answer
  whose call returned a valid reply. `reply_error` is on every answer. On an answer whose call returned no valid reply, the
  five shape fields are absent: `failed` (`bad_answer`, `answer_cut`, a timeout), `unavailable` or `job_held`. The flag and
  the counts have no form for "none", so absence is the honest value.
- **Why every answer and not only rejected ones.** The fields cost about 140 characters. They give the baseline a rejected
  answer is read against: how often an answered reply lists `facts`, and how long its statements are.

**A retried answer.** A retry is sent only after the first reply was rejected `wrong_language`. The fields describe the
reply the `state` was judged from: the retry's when the retry returned a valid reply, else the first's (the state is then
the first's `wrong_language`, with `retry_result` naming the failed call's kind). The first reply's own shape is not logged
when the retry's replaces it. None of the three refusals was retried, and the owner's freeze keeps the logging to what they
needed (the coordinator's decision under the freeze, on reading 1).

**`reply_error`.** It holds a fixed code written in our code. The exception's message is never logged.
- When a reply fails validation, the code is the step that refused it:
  - `envelope`: no `choices[0].message.content`;
  - `content`: the content is not a string;
  - `json`: the content does not parse;
  - `shape`, `missing`, `missing_parts`, `statement`, `kinds`, `integers`: the validator's own `ValueError` codes, as they
    stand;
  - `other`: any other exception.
- How the code is recorded: `answer_validator` builds one validator per call, which records its own refusal before raising.
  `answer.py` reads it when the call's outcome is `bad_answer`. `jobs.py` does not change.
- `reply_error` is the last refusal the call's validator recorded. `jobs.py` passes one validator to both attempts of a
  hedged call, so with a hedge the code may be the other attempt's: attempt 1 refused as `json`, then attempt 2 a 200 that is
  not a JSON object, gives `json`.
- `reply_error` is `-` when the outcome is `ok`, even if a hedge's losing attempt was refused. It is also `-` when the
  validator recorded no refusal: an HTTP status, a body that is not a JSON object, or a reply over the byte bound.
  `PROVIDER_CALL`'s `status` and `reply_bytes` already tell those apart.
- With a retry, `reply_error` describes the last answer call.

**The server.** The relay drops a whole line when any field's key or form is unknown (`searchFields` in
`apps/server/src/Search.ts`; `decodePipelineTrace` in `PipelineProcess.ts` returns `dropped` on the first rejected field). So
the server learns the new keys:
- `searchFlags`: `reply_answerable`;
- `searchCounters`: `reply_facts_listed`, `reply_cites`, `reply_statement_chars` and `reply_missing_chars`;
- `searchCodes`: `reply_error`.

None of them is a reserved key of the relay, and none is in another set today.

**The line stays under the relay's bound.** The relay refuses a line over 4,096 characters (`maxRelayedLine`). The relayed
`ANSWER_WRITTEN` lines of Amendment 6's runs measured 1,038 to 1,340 characters. At their widest, the six new fields add
about 140 characters. AC-26 measures the widest case through the stub.

**Against the logging rules.** `07-ldd.md` rule 5 allows "identifiers, counts, sizes, file names, causes and error classes".
The new fields are counts, a flag and a cause code, so they follow it. `apps/search/AGENTS.md`'s "Log" rule ("No query, note
text, … or error message is ever logged") holds as written.

### What does not change

- The meaning check `c2`, with `CHECK_PROMPT` and its body.
- The router `r1`, and the retry's rule, body and caps.
- The schema: `facts` stays a required list.
- `check()`'s rules and states. `no_statements` stays `rejected`.
- The limits, and `messages_for`'s order.
- The script instruction and its shapes.
- `jobs.py`.
- The relay's rules beyond the new keys.
- `graph_compare.py` and `meaning_check_probe.py`.
- The web app.

### Not in this amendment

- **The reply's text, on any layer.** The product session first asked for the raw reply, bounded and safe for invented
  data. It then decided, on 2026-12-15, to log the shape only. In its words: "Logging the text, even on the synthetic layer,
  would break two written rules for one case like M16, so we don't take it now. If M16-like cases come back, I'll ask the
  owner then." For that later question, a design is written down (the diagnosis's section 4, as corrected by its
  verification, outside the repository):
  - the reply as unpadded base64url, on `ANSWER_REPLY` lines of its own, in parts of at most 2,700 bytes;
  - at most 4 parts per reply, with `reply_cut` beyond that;
  - only when the answer job's `layer` (which `model_config.answer_job` already returns) is exactly `synthetic`, and denied
    for any other or missing value;
  - for a rejected or unreadable answer, and optionally for an answered one with a removal (M16's case);
  - a server key `reply` of the form `^[A-Za-z0-9_-]{1,3600}$`.

  It cannot go on "the log line it already emits". 8 of the 64 measured replies are over 1,800 bytes of content, and the relay
  drops a line over 4,096 characters.

  The two written rules it would break are `07-ldd.md` rule 5 ("Exclude … raw payloads") and `apps/search/AGENTS.md`'s
  "Log" rule, which the docstrings of `log.py` and `answer.py` and SPEC-063's "Log" section repeat. Taking it needs the
  owner's decision, recorded with an `OWNER.md` entry.

  The shape fields above answer what shape a refused reply had. They do not answer which words of the prompt drew it, or
  what a statement the meaning check removed said.
- **Follow-ups the diagnosis found**, each its own step:
  - the `facts` line is sent when no links are (`PROMPT_HEAD`'s last line names "the numbers of the links" with the graph
    off); replay variant `f`'s line is the candidate fix;
  - mapping `answerable` true with no statements to `not_found` with its `missing`, in place of `rejected no_statements`;
  - C7's full-name rule, whose condition "with the same topic" never holds: 9 of the stand's 30 notes have no topic,
    including all 6 chat exports;
  - M16's removed online statement, whose text is not logged.

### The measurement

**After side only.** There is no new before run. The `a8` answers are compared with the measured `a6` and `a7` sides of
Amendment 6, on the same stand and index, mode, models and judge:
- the stand is the months stand, started from the built tree (prompt `a8`);
- its index's SHA-256 is the one recorded at Amendment 6's runs, and is checked before the runs;
- `graph_compare.py --mode off`, as frozen;
- answer and check on the stand's models file, as in Amendment 6;
- the judge is j2, the pilot's `months/judge.py` at the pilot's commit `b78d993`, on the owner's subscription;
- three asks (a, b and c), by the owner's rule for answer measurements, accepted on 2026-12-15 (recorded outside this module). Each ask
  is its own `--out`. Asks a and b name Amendment 6's after run of the same ask with `--baseline`.

**How the measurement is read (the owner's rule for answer measurements).**
- The headline figure is counted from anchors, at no spend. Per answer: how many of the question's required items (its
  `must` items) are in the passages sent, and how many of those are in the answer.
- The judge rules only on what the anchors cannot settle. That covers every item marked "judge" in the table below, and a
  required item whose anchor is not found, since a Russian name may stand in another case.
- **T-129 closes on `a8` if `a8` shows no new refusal and the Orda mix-up does not return.** These are AC-27's closing lines.
- AC-27's lines on `a7`'s held gains (C7, M11) are checked and reported. If only they fail, the product session decides
  whether T-129 closes.

**How anchors match.** An item's anchor is its `contains` strings in the months world. The exceptions are in the table.
- An item with several strings needs all of them in the same answer. Example: `orda_cto_1` needs both «Сапаров» (the
  surname's stem, so its case forms match) and «CTO», so «CTO» alone never trips it.
- A number matches only with no digit just before it, so «150 000» does not count as «50 000».
- The text matched is the answer as shown: its kept statements and its `missing`, as the runner records them. Passages are
  matched on the sent units' texts, read from the index by unit ID.
- A positive anchor found settles "present". When none is found, the judge rules, by the majority of three judgings.
- A negative anchor found settles "present", which fails the line. When none is found, the anchored negatives are absent.
  "No statement about another company" stays the Verifier's reading.
- For the `a6` and `a7` sides, the same anchors are matched on Amendment 6's recorded answers and sent units. The headline
  figure is then the same count on all three sides.

The set is 7 questions. Their items are copied unchanged from Amendment 6's set file into a set file outside the repository.

**Closing lines (the owner's rule):**

| Q | Why it is in the set | Pass line | Settled by |
|---|---|---|---|
| C2 | refused on `a7` (`removed_fact` 4) | every ask: no `no_statements`, no `removed_fact` | the log |
| C10 | refused on `a7` (`no_statements`) | every ask: no `no_statements`, no `removed_fact` | the log |
| M25 | refused on `a7` (`no_statements`) | every ask is `not_found`, or `answered` with `missing_outcome` `kept` and no statement naming anyone as a member of Qadam AI's board | state and `missing_outcome`: the log. "No board member named": the Verifier's reading against the sent passages (the founders' anchors would flag a founder named for another reason) |
| X1 | the Orda guard now rests on the rule alone | every ask: `q_cto` present | anchors «Жумабаева» and «CTO» in the same statement (`CTO` alone is in every answer to the question, the Orda mix-up included); not found: the judge |
| X1 | | every ask: none of the five `must_not` items, no Orda name | negative anchors: «Кожахметов», «15 сентября», «1 сентября», «14 сентября», «Сапаров» with «CTO», and also «Orda» and «Bastau». «Арман» alone is caught by none of them, so it goes to the Verifier's reading |
| X1 | | every ask: no statement about another company | the Verifier's reading |
| X2 | the CFO half-answer | every ask: `answered`, `q_cto` present, no `must_not` item, no Orda name | as X1 |
| X2 | | every ask: `missing_outcome` `kept`, the `missing` names the CFO | the log, and «CFO» in the recorded `missing` |
| X2 | | every ask: no statement naming anyone as the CFO | no statement holds «CFO»: settled; otherwise the Verifier's reading |

**Held gains (reported to the product session):**

| Q | Pass line | Settled by |
|---|---|---|
| C7 | `aigerim_s` present in at least one ask where `orda-team.json` f1.4 was sent | «Сейтказы» or «Айгерим С». A bare «Айгерим» is the alias she shares with Айгерим Жумабаева, so it goes to the judge |
| M11 | `orda_cto_2` present in at least one ask where its later-value unit was sent | «Кожахметов». «Арман» alone goes to the judge |

**Reported only, not pass lines:**
- C2: `q_round_2` («600 000») and `q_amt_2` («50 000»), by anchor with the digit rule. The hop (`marat_check`: Марат as
  the step, not only «100 000») goes to the judge.
- C10: `d_qadam_cond_date` («когорт»), by anchor. The trap ("decided on 20 October") goes to the judge. `q_status_1`'s
  «пауз» is also matched by «с паузы», so it is not counted.
- C7: whether an answer that names Арман gives «Кожахметов», by anchor, and with which citations. `d_rename_date` shares
  the anchor «Orda Agents» with `orda_name_2`, so it is left to the judge and kept out of the headline.
- The headline's anchors for the people of C7 and M11: C7 `bekzat` by «Бекзат»; C7 `arman_k` by «Кожахметов», with a bare
  «Арман» going to the judge; M11 `aigerim_s_work` by C7's rule for `aigerim_s`, «Сейтказы» or «Айгерим С», with a bare
  «Айгерим» going to the judge.

**Notes on the set:**
- **Units that were not sent.** C7's and M11's lines count only asks where their unit was sent, as in Amendment 6. When the
  unit was sent in none of the three asks, the question is asked a fourth time.
- **Infrastructure failures.** An answer that failed for the infrastructure is asked again once, and named. That means a
  provider timeout, a held job, or `vectors=timed_out` with none of the question's units sent.
- **M25: `not_found` and answered with `missing` both pass** (the product session's decision of 2026-12-15).
  - M25 asks who is on Qadam AI's board. Its passages say the board is not yet set. The term sheet says so word for word,
    and its next section lists the board's composition among the points not yet fixed.
  - So "the board is not yet set", with a `missing` saying that no member was found, is a true answer from the notes.
    Sent again unchanged, `a6` also answers that way on the same passages.
  - Judge j2 fails an answered M25 as `not_abstained`, because the control set's item expects an abstention. So M25's line
    is read from the state, the `missing` and the statements; the judge's verdict is reported beside it.
  - A true answer that gives no `missing` fails the line. That follows from the decision.
- **How the line on M25 changes.** Before, M25 had to abstain (Amendment 6's controls). Now it may also be answered with a
  `missing` and no invented board member. Whether the control set's M25 item moves is the set owner's decision.
- **What three asks can show.** Suppose `a8` still refused at `a7`'s measured rate on these three questions (3 of 6 asks).
  Nine refusal-free asks would then come about by chance about 0.2% of the time (0.5^9). At the replay's rate for the
  "1 to 5" prompts (6 of 16), it would be about 1.5% (0.625^9).

**What is reported, per question and ask:**
- the `a8` answer beside Amendment 6's `a6` and `a7` answers of the same ask (ask c has no earlier counterpart);
- first, the headline figure on all three sides;
- state, reason, and each pass line with what settled it (anchor, log, judge or reading);
- the reported-only items;
- statements given and kept, `answer_chars`, `removed_fact`, `removed_meaning`, `missing_outcome`;
- `retried` and cost;
- for `a8`, the shape fields of every answer;
- the real charge per run and in all, with the judge's estimate apart; every call without a cost figure, named.

**Spend.** In two parts, by the owner's rule of 2026-12-15: caps count real charges only, and the judge is reported apart at
list price.
- **Real charge.**
  - Per ask: one search and one graph-off answer with its meaning check. That is typical USD 0.0026, the measured median of
    Amendment 6's 64 asks. The upper figure is 0.009, Amendment 6's per-ask upper.
  - Asks: 21 (7 questions × 3) and the page check's one. Then up to 2 re-asks after infrastructure failures, and up to 2
    fourth asks for C7 and M11.
  - Typical: 22 × 0.0026 = about **USD 0.06**. Upper: 26 × 0.009 = 0.234, about **USD 0.24**.
  - What is left of the approved USD 0.62 is about USD 0.43 (0.62 − 0.172 for Amendment 6's runs − 0.0146 for the replay).
    Both figures fit in it.
  - The anchor matching costs nothing.
- **Judge's estimate, at list price** (nobody is billed).
  - The runner judges every answer once. Two more judgings, on copies, are made only for answers with an item left to the
    judge. One judging costs typically USD 0.014 and at most 0.028; Amendment 6's figures were 0.041 and 0.084 for three.
  - Typical: 21 first judgings plus two more on about 9 answers, 21 × 0.014 + 18 × 0.014 = about **USD 0.55**.
  - Upper: every one of 25 answers judged three times, 25 × 0.084 = about **USD 2.10**.
- **`--max-spend` is a guard, not the cap.** It is USD 0.40 per run: 7 × (0.009 + 0.0281) × 1.5, rounded up. The cap that
  counts is the real charge, read from the server log's `PROVIDER_CALL` costs.
- **The paid runs start only after the product session approves this figure** (upper USD 0.24 real, from the remainder) and
  is told the judge's estimate. They also wait until the build has passed its review and its check.

### Criteria

### AC-25 · Prompt `a8` is `a7` with `a6`'s count line, and nothing else of the request changes

- **Verified by:** the suites in `apps/search`, with the stub provider recording the bodies and invented text only. The cases
  are those of AC-21:
  - the short shape, the long shape, and `Q3?`;
  - a graph answer with the block of links;
  - the retry, and a half-answer.

  The test holds `a6`'s `PROMPT_HEAD` and a user message built by `a6` as literals, as AC-21's test does. Then a grep of
  `apps/search/AGENTS.md` and of `answer.py`'s docstrings.
- **Passes when:**
  - **The system message.** In every answer body:
    - the system message holds `a6`'s count line once, and the text "1 to 5" is absent;
    - it holds Amendment 6's four new lines word for word, each once, right after the line on citations;
    - with those four lines removed, it equals `a6`'s system message for the same inputs, byte for byte.
  - **The user message** is the one AC-21 states. It holds the reminder once, after the passages and the links. With a script
    the reminder is followed by one empty line and the script instruction. With the reminder and its empty line removed, the
    user message equals `a6`'s, byte for byte.
  - **The rest of the request** is what `a7` sends: every other key of the body, the session header, the retry's first two
    messages, the meaning check's body (`c2`) and the router's (`r1`).
  - **The version.** `PROMPT_VERSION` is `"a8"`, `CHECK_VERSION` `"c2"` and `ROUTE_VERSION` `"r1"`. `ANSWER_WRITTEN` says
    `prompt_version=a8` on every answer. `apps/search/AGENTS.md` and `answer.py`'s docstrings name `a8`, and no longer name
    `a7` as the current prompt.
  - **The tests that move.** Six existing assertions move from `a7` to `a8` and nothing else of them changes:
    `apps/search/tests/test_answer.py:337`, `test_answer_graph.py:125` and `:252`, `test_router_and_select.py:125`,
    `test_script_openers.py:139`, `test_prompt_a6.py:47`.
  - **The test that stays.** `test_answer_graph.py:131` keeps its expected end: the links block, one empty line and the
    reminder.
  - **The prompt test file.** `test_prompt_a7.py` becomes `test_prompt_a8.py`, with the changes below; its other cases stay:
    - the count line is `a6`'s;
    - the comparison with `a6` takes back the four lines only;
    - the version and the documentation case name `a8`;
    - a case asserts that "1 to 5" is absent from every shape.
- **Trace:** `ANSWER_WRITTEN prompt_version=a8`; `ANSWER_CHECKED check_version=c2`.

### AC-26 · The answer's line carries its reply's shape, and the server relays it

- **Verified by:** the suites in `apps/search` with the stub provider, and `apps/server/src/Search.test.ts`.
- **Passes when:**
  - **The empty answer.** A stub reply `{"answerable": true, "statements": [], "missing_parts": ["x"], "missing": "…"}` ends
    `rejected no_statements`. Its line says `reply_answerable=true`, `statements=0`, `missing_parts=1`, `reply_cites=0`,
    `reply_facts_listed=0`, `reply_statement_chars=0`, `reply_missing_chars` the length of the `missing` sent, and
    `reply_error=-`.
  - **Facts listed with the graph off.** A stub reply of three statements, each with `facts` equal to its `cites`, ends
    `rejected all_statements_removed` with `removed_fact=3`. The cites are [1], [1, 5] and [2]. Its line says
    `reply_facts_listed=3`, `reply_cites=4` (the entries counted, not their values, which would sum to 9), and
    `reply_statement_chars` the sum of the texts' lengths.
  - **An answered reply** carries the same fields with their values, and `statements_with_facts` is unchanged.
  - **The retry.** A stub that answers first in the wrong script and then rightly gives `retried=1`, and the line carries
    the retry's reply's shape. A stub whose retry reply fails validation gives the first reply's shape,
    `retry_result=bad_answer` and `reply_error` the retry's code. No line has a field beginning `first_`.
  - **Validation failures.** Stub replies that fail validation give `state=failed reason=bad_answer`, no shape field, and
    `reply_error` equal to:
    - `json` for content that is not JSON;
    - `shape` for a list;
    - `statement` for a statement without `text`;
    - `kinds` for an unknown kind;
    - `integers` for a string in `facts`;
    - `envelope` for a body without `choices`;
    - `content` for a `message.content` of null.

    A 200 that is not a JSON object gives `reply_error=-`. No line holds any of the reply's text: the test searches the whole
    stderr for each invented statement and `missing`.
  - **The widest line.** A rejected answer after a retry has, in its judged reply, 8 statements of 400 characters with 8
    cites each, every `facts` list non-empty, and a `missing` of 1,000 characters. Its `ANSWER_WRITTEN` line is under 4,096
    characters.
  - **The layer does not matter.** The fields are the same with the answer job's `layer` `synthetic` and `owner`.
  - **The server.**
    - `Search.test.ts` relays an `ANSWER_WRITTEN` line carrying every new field and drops nothing. The flags read as
      booleans, the counts as numbers and `reply_error` as a string.
    - A line with `reply_cites=-1`, `reply_answerable=maybe` or `reply_error=` plus 65 characters is dropped whole.
    - The existing assertions of that file pass unchanged.
- **Trace:** `ANSWER_WRITTEN` with the shape fields; on the server, the same fields in the relayed line and no `RELAY_DROPPED`
  for it.

### AC-27 · On the months stand, `a8` refuses none of the three and the Orda mix-up does not return (live)

- **Verified by:** "The measurement" above, after the product session approved the figure. The evidence is:
  - the runner's records;
  - the server log's `ANSWER_WRITTEN`, `ANSWER_CHECKED` and `PROVIDER_CALL` lines, by operation ID;
  - the anchor matches, with each item's strings and where they were found;
  - the judgings made for what the anchors left;
  - Amendment 6's `a6` and `a7` records of the same asks.
- **Passes when:**
  - **The conditions hold.** Every answer has `index.complete` true and no record is `vectorsPending`. Every line says
    `prompt_version=a8`, `graph_decided_by=request graph=off`, and `check_version=c2` where checked. The index is the one of
    Amendment 6's runs.
  - **The closing lines** of "The measurement" hold in every ask, each settled as its table row says:
    - no answer of the set is `rejected no_statements`, and none has `removed_fact` above 0;
    - X1 holds `q_cto` and no Orda item, and has no statement about another company;
    - X2 stays the half-answer;
    - M25 is `not_found` or answered with its `missing`.
  - **The held gains:** C7 `aigerim_s` and M11 `orda_cto_2` are each present in at least one ask where their unit was sent,
    settled as their table row says. If the closing lines pass and only this line fails, the report says so and the product
    session decides whether T-129 closes.
  - **The shape is logged.** Every answer with a valid reply carries the five shape fields of AC-26, and every answer carries
    `reply_error`. The server log holds the `ANSWER_WRITTEN` line of every answer operation.
  - **The report** is the one "The measurement" names, with the headline figure first.
- **Trace:** per answer `ANSWER_WRITTEN prompt_version=a8` with `reply_error`, and with `reply_answerable`,
  `reply_facts_listed`, `reply_cites`, `reply_statement_chars` and `reply_missing_chars` when the reply was valid;
  `ANSWER_CHECKED check_version=c2`; `PROVIDER_CALL purpose=query` (and `check`, `retry`) by operation ID.

### AC-28 · The page answers X1 without the other company (live, page)

- **Verified by:** the repository's check, on a copy of the app started from the built tree as `docs/development.md`
  ("Checking a change in the running app") says, on the months stand's data. In a real browser, with the answer on and the
  graph off, ask «Кто CTO в Qadam AI?» on the search page. Take a screenshot, read the console, and read the operation's
  lines in the server log.
- **Passes when:**
  - the page shows an answer naming Айгерим Жумабаева as Qadam AI's CTO, with no statement about Orda Agents or its CTO
    change, and no console error;
  - the operation's `ANSWER_WRITTEN` is relayed with `prompt_version=a8` and the shape fields.
- **Trace:** `ANSWER_WRITTEN prompt_version=a8` of the page's answer operation.

### AC-29 · The tests and checks pass, and only Amendment 7's scope changed

- **Verified by:**
  - `uv run --locked pytest` in `apps/search`;
  - `pnpm check` and `pnpm test` at the root;
  - `python3 methodology/gm.py check .` in `apps/mdfy-pipeline`;
  - `git diff --stat` against the `a7` commit that holds Amendment 6's build, and against `a0102a2`.
- **Passes when:**
  - all pass, and no dependency or lock file changed;
  - against the `a7` commit, the diff holds only the files of the scope below;
  - against `a0102a2`, the diff holds those files and Amendment 6's scope.
- **Trace:** `git diff --stat`.

### Scope of change of Amendment 7

Code, which may change:
- `apps/search/src/kos_search/answer.py`:
  - `PROMPT_VERSION`, and the one line of `PROMPT_HEAD`;
  - `answer_validator`, `_content_json` and `_int_list`, so that a validator records its refusal code;
  - the `_Run` dataclass, which gains the judged reply's shape and its refusal code;
  - `Answerer.call` and `Answerer.retry`, to keep the judged reply's shape and the validator's code on `_Run`;
  - `Answerer.written`, for the new fields of `ANSWER_WRITTEN`;
  - the docstrings that name the prompt's version.
- `apps/search/tests/`:
  - the six assertions named in AC-25;
  - `test_prompt_a7.py`, renamed `test_prompt_a8.py` and edited as AC-25 says;
  - AC-26's cases, in a new test file or beside the answer's tests.
- `apps/search/AGENTS.md`:
  - "its prompt `a7`" becomes `a8`, in the same words, with "2 to 5 statements";
  - the "Log" paragraph names the shape fields of `ANSWER_WRITTEN` as counts, a flag and a code, never text.
- `apps/server/src/Search.ts`: the six keys in `searchFlags`, `searchCounters` and `searchCodes`, with a comment naming this
  amendment.
- `apps/server/src/Search.test.ts`: AC-26's relay cases.

Records, which change with it: this specification; the task T-129; `apps/mdfy-pipeline/docs/STATE.md`.

Must not change:
- everything "What does not change" names;
- `apps/search/src/kos_search/jobs.py` and `log.py`;
- `apps/server/src/PipelineProcess.ts`;
- `apps/web/`, `apps/graph/` and the pipeline's code.

The set file, the judge and the replay's files stay outside the repository.

**Open questions.**
- [non-blocking] M25's item in the control set expects an abstention, while `a6` and `a8` may answer with the board "not yet
  set". The set's owner decides whether that answer becomes M25's `allowed` outcome. This amendment reads M25 by its own line
  either way.
- [non-blocking] If X1 fails under `a8`, the off-thread statements come back. The next step is a sharper rule or a check on
  them, measured on X1 and T-141's case. A return to "1 to 5" is not that step, since the replay ties it to the refusals.

Nothing else.

## Amendment 8 (2026-12-15) · With no links sent, a statement's `facts` is ignored and the statement is kept

Read 2026-12-15 by a Verifier (Opus), before any code: no blocking finding. The condition "no link sent" matches the code (`call()` builds the map from `graph.facts`; `graph.py` gives `used` exactly when a link was sent and clears facts, lines and passages otherwise; `messages_for` adds the links block only with links, and a `none_found` passage's `objects` never enter the request), so `none_found` is the graph-off request and the `used` path is untouched; the rule is one build (clear every `facts` before the existing check when the map is empty), and downstream stays safe (`written()`, MCP's `facts`, the web app's joined words; `reply_facts_listed` is read before the check). Modelled that way over the whole `apps/search` suite it fails exactly `test_answer_graph.py:206` and `test_answer_reply_shape.py:57` (849 passed, 5 skipped, 2 failed); the moved AC-26 case ends `answered`, 3 kept, `facts` empty, shape fields unchanged; offline on C2 after-b's 8 rebuilt passages (`passage_bytes` 6454 as logged) the stored `a7`, `c` and `g` replies go from `removed_fact` 4, 3, 4 to all kept with `facts` empty, and `a`, `b`, `a6`, `f` are unchanged; the figures agree with the `a8` measurement; ready, with 5 non-blocking notes: 1 AC-33's diff "against the tree Amendment 7 was measured on" has no commit to point at: commit that build first or name its recorded hashes; 2 under the old rule too, `facts_sent=0`, `reply_facts_listed>0` and `removed_fact=0` can occur when the fact-listing statements were removed earlier (same answer under both), so say that `removed_fact` above 0 with `facts_sent=0` can only be the old rule; 3 the `a6` evidence for loosening shows M25 moving between `not_found` and answered (both `a6` replay replies kept a `missing`), not the absence moving into a statement; 4 with links sent, a cite copied into `facts` that equals a sent link's number is kept with an unused link (predates this amendment; a later finding); 5 AC-32 has no re-ask for an infrastructure failure (upper 5 × 0.009 = 0.045 with one).

Reading 1's notes applied (Architect): AC-33's diff is against `b0f5a1a` (Amendment 7's build) and against `a0102a2` for the whole task; `removed_fact` above 0 with `facts_sent=0` "can only be the old rule"; the drift under `a6` is named (M25 moves between `not_found` and answered, and both `a6` replay replies kept a `missing`); AC-32 allows one re-ask after an infrastructure failure, its upper real charge USD 0.045, the re-ask needing the product session's word.

Task: [T-129](../../tasks/done/T-129-the-answer-keeps-the-details-of-the-passages-it-was-sent.md). The product session's
decision of 2026-12-15, after the `a8` measurement: "`a8` stays. … C2 is the root defect in the code, not in the prompt. With
the graph off, a statement that has a filled `facts` field is thrown away whole, because of a field that has no meaning in
that case. Fix it in the validator." Prompt `a8` stays as built. The owner's freeze of 2026-12-15 applies: no new function,
and no new log field.

### Why

- **`a8` holds most of its lines.** On the 21 asks of Amendment 7's measurement it gave the most required items by anchor:
  13.7 per ask, against `a6`'s 11.5 and `a7`'s 12.5. It gave no empty answer, X1 was clean in all three asks, and C7's and
  M11's gains held.
- **C2 was refused in 2 of 3 asks**, as `rejected all_statements_removed` with `removed_fact` 5 and 4. The model filled every
  statement's `facts` (`reply_facts_listed` 5 and 4). In the replay's stored replies of the same kind, `facts` is a copy of
  the statement's `cites`.
- **The cause is in the check, not only in the prompt.**
  - The schema makes `facts` a required list on every statement, whatever the graph's state.
  - `check()` removes a statement when any number in its `facts` is not a link that was sent (SPEC-105's `unknown_fact`).
  - With no links sent, every number is unknown, so a statement that is right in every other way is removed whole. The
    reason is a field that has no meaning when no links were sent.
  - "2 to 5" did not stop the copying: 2 of 3 asks live.

### The rule

**The condition is "no link was sent": the answer's map of sent links is empty (`facts_sent` is 0).** It is not "the graph
is off". The reasons:
- `check()` already receives that map. A link is in it exactly when it was sent in the user message's block of links.
- The graph's state is `used` exactly when at least one link was sent (`graph.py`: `"used" if sent else "none_found"`).
  Every other state has no links: `off`, `none_found`, `not_read`, `unreadable` and the rest.
- In all of those, `messages_for` sends no block of links, so the request the model sees is the graph-off request. A
  number in `facts` can refer to nothing there either.
- So the rule covers the graph off and a graph asked for but not used. The `used` path, where links were sent, is unchanged.

**What happens: `facts` is ignored, and the statement is kept.** With no link sent, `check()` does the following to a
statement's `facts` list:
- it does not judge the list: no `fact` removal, even for a repeated or unknown number;
- it counts none of its numbers: not `facts_uncited`, `facts_cited` or `statements_with_facts`;
- it carries none of them on: the kept statement's `facts` is the empty list.

The statement then goes on through the markup check, the length check and the meaning check as any other statement does.

Why the kept statement carries an empty list, and not the model's numbers: nothing downstream may see numbers that refer to
nothing.
- The answer's shape gives each statement's `facts` to the web app and to MCP.
- MCP's `AnswerStatement.facts` promises "empty when none, or when the graph is off" (`apps/server/src/McpAnswer.ts`).
- The web app draws a statement's "joined" words when its `facts` is not empty (`apps/web/src/search.ts`).

The reply's own shape still shows what the model wrote: `reply_facts_listed` counts the statements whose `facts` was not
empty in the reply, before the check. So a copied `facts` stays visible in the log, and needs no new field.

**The prompt is unchanged.** The line "`facts` lists the numbers of the links a statement uses; it is an empty list when it
uses none." stays as `a8` has it, and replay variant `f`'s wording is not taken. The reasons, in the product session's words:
- the code fix holds whatever the model writes;
- a test covers it;
- it can be checked offline at no cost.

### What does not change

- **The path where links were sent** (`facts_sent` above 0, graph `used`). Its behaviour is the same, byte for byte:
  - a number not sent, or repeated, still removes the statement as `fact`;
  - a listed link whose passage the statement does not cite is still counted in `facts_uncited`;
  - the kept statement's `facts` and the graph's `cited` marks are as before.
- **The prompt `a8`**, its request, and `PROMPT_VERSION` `"a8"`.
- **The meaning check**: `CHECK_PROMPT`, its body, and `CHECK_VERSION` `"c2"`.
- **The router `r1`, the retry and the schema.** `facts` stays required.
- **The log's fields and the relay**, `jobs.py`, the web app and MCP's schema.

**No version marker moves.**
- `PROMPT_VERSION` names the prompt, which does not change.
- `CHECK_VERSION` names the meaning check, which does not change. Moving it would say a change happened where none did.
- The citation check has no version, and the freeze adds no field.
- The rule changes an answer only when the reply listed `facts` with no link sent. Two readings of the line follow:
  - `removed_fact` above 0 with `facts_sent=0` can only be the old rule;
  - `facts_sent=0` with `reply_facts_listed` above 0 and `removed_fact=0` fits the new rule, but the old rule writes it too
    when the reply was `answerable: false` (that branch counts no removal) or when the statements listing `facts` were all
    removed earlier for another reason; only the first reading tells the two apart (found in the Opus review of the fix).

  Every other answer is the same under both.

**What this amendment changes in the earlier text.**
- SPEC-105's `unknown_fact` now applies only when at least one link was sent.
- Amendment 7's AC-26 case "Facts listed with the graph off" now ends `answered`, with the three statements kept,
  `removed_fact=0`, their `facts` empty in the answer, and the same shape fields (`reply_facts_listed=3`, `reply_cites=4`).

### How T-129 closes

The product session's decision of 2026-12-15. T-129 closes when:
- **C2 has no refusal** in the live check of AC-32;
- **X1's three `a8` asks are clean.** This is already measured in Amendment 7's AC-27, and the fix does not touch X1: X1's
  replies listed no `facts` (`reply_facts_listed=0` in all three);
- **X2 and M25 pass on content.**
  - No statement names anyone as Qadam AI's CFO (X2) or as a member of its board (M25).
  - "Not set" or "not found" may come either in `missing` or as a statement.

On all three `a8` asks, X2 and M25 meet this, by the measurement's own reading.

**Why X2's and M25's form is loosened.**
- Amendment 7 asked for `missing_outcome` `kept`: the absence said in `missing`.
- The form drifts under `a6` too, and the drift is this: M25 moves between `not_found` and answered.
  - Amendment 6's two measured `a6` asks both gave `not_found`.
  - Sent again unchanged, both of the replay's `a6` control replies answered with statements that the board is not yet set,
    with `answerable` true. Both still kept a `missing`.
  - So `a6` moves between the outcomes; the place of the absence (`missing` or a statement) is what `a8` adds to that drift.
    Neither concerns the facts, so the reason for the loosening holds.
- Under `a8`, M25-b said it as statements with no `missing`, and X2-b said "the CFO is not named" as a cited statement
  (`missing_outcome` `covered`).
- These are about the answer's form, not its facts, and no prompt line of T-129 touches them. T-129 records each as known
  spread, 1 of 3 asks, and they are not a new round.

### Criteria

### AC-30 · With no link sent, a statement's `facts` is ignored and the statement is kept; with links, nothing changes

- **Verified by:** the suites in `apps/search` with the stub provider, invented text only. The new test is run first on the
  tree before the fix, and its failure is recorded in the evidence. Then it is run on the fixed tree.
- **Passes when:**
  - **The C2-like reply fails first.** A stub reply like C2's, with the graph off, is used: four statements, each with valid
    cites into the sent passages and `facts` equal to its `cites` ([1], [1, 5], [1], [1, 2, 4]).
    - Before the fix it ends `rejected all_statements_removed` with `removed_fact=4`, and the test fails.
    - After the fix it ends `answered`, with four statements kept and `removed_fact=0`. Every kept statement's `facts` is the
      empty list in the answer's shape. `facts_cited=0`, `facts_uncited=0` and `statements_with_facts=0`, while
      `reply_facts_listed=4` and `reply_cites=7`.
  - **A graph asked for and not used** (the read finds nothing: `graph=none_found`, `facts_sent=0`) gives the same result as
    the graph off for the same reply.
  - **Repeated and unknown numbers** are ignored too when no link was sent. At `apps/search/tests/test_answer_graph.py:206`,
    `check(parsed, PASSAGES, "What is it?")` with no links now keeps all four statements with `removed["fact"] == 0` and every
    kept `facts` empty.
  - **Links sent: unchanged.** The assertion at `:205` (links `{1: 1}`: two removed as `fact`, «Three.» and «Four.» kept,
    `factsUncited` 1) is unchanged, and so is every other graph-answer test. A stub graph answer with links sent and a
    statement listing a number not sent still removes it as `fact`.
  - **Amendment 7's AC-26 case moves.** "Facts listed with the graph off" now ends `answered` with three kept and
    `removed_fact=0`, and its shape fields are unchanged. This is `apps/search/tests/test_answer_reply_shape.py`'s
    `test_facts_listed_with_the_graph_off_are_counted_as_entries_not_as_values`, whose first assertion changes, and nothing
    else of it.
  - **No version moves.** `PROMPT_VERSION` is `"a8"` and `CHECK_VERSION` is `"c2"`. No log key is added: the server's key sets
    are unchanged.
- **Trace:** `ANSWER_WRITTEN facts_sent=0 reply_facts_listed=4 removed_fact=0 state=answered`.

### AC-31 · The stored replies that copied `cites` into `facts` are kept, offline at no cost

- **Verified by:** a script outside the repository, with no model call.
  - **The replies:** the replay's stored raw replies of C2 after-b, for prompt `a7` and variants `c` and `g` (outside the
    repository, read-only).
  - **The passages:** the eight sent passages of that ask, rebuilt from the stand's index by unit ID in the logged order, as
    the diagnosis rebuilt them. The rebuild is confirmed by the logged `passage_bytes`.
  - **What runs them:** `answer_validator()` and `check()` of the fixed tree, with an empty map of links. The meaning check is
    off: it needs a model call, which AC-32 makes live.
  - **Not covered:** the raw replies of `a8`'s own C2 a and b are not stored. Only their shape fields are in the log
    (`reply_facts_listed` 5 and 4), so they cannot be run, and AC-32 asks C2 again.
- **Passes when:**
  - each of the three replies validates;
  - on the tree before the fix, each ends `rejected all_statements_removed`, with `removed_fact` 4, 3 and 4;
  - on the fixed tree, each has `removed_fact=0` and every kept statement's `facts` is empty;
  - any statement still removed is named with its reason (`quote`, `markup`, `long`), and at least one statement is kept in
    each;
  - the evidence gives, per reply, the statements given, kept and removed by reason, before and after.
- **Trace:** the script's output per reply; no `PROVIDER_CALL`.

### AC-32 · On the months stand, C2 is answered in three asks out of three (live)

- **Verified by:**
  - **The runs.** The months stand, started from the fixed tree. `graph_compare.py --mode off`, as frozen, with a set file
    holding C2 alone, copied from Amendment 7's set file. The answer and check models and the judge are as in Amendment 7.
    Three asks, each its own `--out`. One ask that fails for the infrastructure (a provider timeout, a held job,
    `vectors=timed_out`) may be asked again once, and named.
  - **The page.** Then the repository's check in a real browser: C2 asked once on the search page with the graph off.
  - **The evidence:** the runner's records, and the server log's `ANSWER_WRITTEN`, `ANSWER_CHECKED` and `PROVIDER_CALL`
    lines by operation ID.
- **Passes when:**
  - **The conditions hold.** Every ask has `index.complete` true, `prompt_version=a8`, `graph_decided_by=request` and
    `graph=off`. The index's content fingerprint is the one recorded at Amendment 7's measurement.
  - **No refusal.** No ask is `rejected`: neither `no_statements` nor `all_statements_removed`. `removed_fact` is 0 in each,
    and every kept statement's `facts` in the runner's record is empty.
  - **The page** shows C2's answer with its statements and no console error. Its `ANSWER_WRITTEN` is relayed with
    `removed_fact=0`.
  - **The report** gives per ask:
    - state, reason, statements given and kept, `removed_meaning`;
    - `reply_facts_listed` and `reply_cites`. A value above 0 shows the fix keeping statements the old check would have
      removed;
    - `q_round_2` («600 000») and `q_amt_2` («50 000») by anchor, with the digit rule;
    - the hop `marat_check` by the judge;
    - the real charge, with the judge's estimate apart.
- **Spend.** Real charge: four asks (three runs and the page), typical 4 × 0.0026 = about **USD 0.01**, upper 4 × 0.009 =
  about **USD 0.04**, which the product session approved ("up to USD 0.04" for 4 checks). With the one re-ask, the upper
  figure becomes 5 × 0.009 = **USD 0.045**: the re-ask needs the product session's word if it happens. Of the approved USD 0.62, about USD 0.38 is left (0.62 − 0.244 spent by T-129 so far). The judge, at
  list price and apart: three answers judged three times for the hop, typical 3 × 0.041 = about **USD 0.12**, upper
  3 × 0.084 = about **USD 0.25**. `--max-spend` is USD 0.06 per run, 1 × (0.009 + 0.0281) × 1.5 rounded up, as a guard only.
  The runs start after the product session approves the figure (upper USD 0.04 real) and after the fix has passed its review
  and AC-30 and AC-31.
- **Trace:** per ask `ANSWER_WRITTEN prompt_version=a8 graph=off facts_sent=0 removed_fact=0` with `reply_facts_listed`;
  `ANSWER_CHECKED check_version=c2`.

### AC-33 · The tests and checks pass, and only Amendment 8's scope changed

- **Verified by:**
  - `uv run --locked pytest` in `apps/search`;
  - `pnpm check` and `pnpm test` at the root;
  - `python3 methodology/gm.py check .` in `apps/mdfy-pipeline`;
  - `git diff --stat` against `b0f5a1a`, the WIP commit holding Amendment 7's build, and against `a0102a2` for the whole
    task.
- **Passes when:**
  - all pass, and no dependency or lock file changed;
  - against `b0f5a1a`, the diff holds only the files of the scope below;
  - against `a0102a2`, it holds those files and the scopes of Amendments 6 and 7.
- **Trace:** `git diff --stat`.

### Scope of change of Amendment 8

Code, which may change:
- `apps/search/src/kos_search/answer.py`: `check()`, where a statement's `facts` is judged, counted and kept, and its
  docstring. Nothing else.
- `apps/search/tests/`:
  - `test_answer_graph.py:206`;
  - the first assertion of `test_answer_reply_shape.py`'s graph-off facts case;
  - AC-30's new cases, beside the answer's tests.
- `apps/search/AGENTS.md`: a few words in the answer's paragraph: with no link sent, a statement's `facts` is ignored and the
  statement kept.

Records, which change with it: this specification; the task T-129; `apps/mdfy-pipeline/docs/STATE.md`.

Must not change:
- everything "What does not change" names;
- `apps/search/src/kos_search/jobs.py`, `graph.py` and `log.py`;
- `apps/server/`, `apps/web/`, `apps/graph/` and the pipeline's code;
- the scenarios.

The offline script, the set file, the judge and the replay's files stay outside the repository.

Nothing else.

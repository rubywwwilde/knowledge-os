---
id: DEC-063
title: Search is a Python module of its own, fed by the server, that cuts each note into units with the pipeline's offline readers and keeps one derived SQLite index keyed by content
status: accepted
date: 2026-11-30
decided_by: architect
amended_by: DEC-065
---

## Context

[SPEC-063](../specs/SPEC-063-agents-search-notes-by-words-and-meaning-over-mcp.md) (task [T-081](../../tasks/done/T-081-search-notes-by-words-and-meaning-over-mcp.md)) builds the first slice of search, the next pipeline of R-07. The owner decided on 2026-11-30 (product records, outside this repository):

- search is a separate Python module beside the app, started by the server, with one derived SQLite index in the server's data directory, and its tools on the app's own `/mcp`;
- the note stays in this module's store and is read by content ID through the server; search follows new notes from the pipeline, not from the Lake, and keys notes by file ID, content ID and epoch, so that a later Lake record of the note does not change its contract;
- a new locked Python environment for search is allowed, with `snowballstemmer`, `sentence-transformers` with torch, and the bge-m3 weights on disk given by path, never written into the repository; everything runs locally, queries included.

Checked in the code on 2026-11-30 at `f0611d8`:

- Three offline readers recover a note's units with byte ranges and no model call: `scenarios/compact_note_reader.py` (`read_note`, compact notes v3/v4: text, DOCX, picture, HTML/EPUB and, since T-035/T-036, enriched PPTX, XLSX and CSV), `scenarios/pdf_note_reader.py` (`read_note`, PDF notes with `fact_version: 1`) and `scenarios/speech_note_reader.py` (`read_speech_note`, base and guide v1–v3 speech notes). They need only PyYAML, markdown-it-py and `scenarios/literal_rule.py`; this module's `AGENTS.md` already offers `read_note` to offline consumers. They are not in the installed package. `src/memory_os/speech/guide_wire.py` (`read_note`, line 367) is the package's own speech reader and imports a dozen package modules.
- A compact fragment holds the exact bytes of its source (for office kinds, the base note's escaped body); guide values and speech transcript rows escape ASCII punctuation as `&#NN;`; base converters other than text escape native text with backslashes (`markdown_escape.py`). PDF section bodies are not escaped.
- Fragment and section sizes vary widely: one book note is a single fragment of 13,392 characters; the 285 sections of the PDF notes of one invented development instance have a median of 1,886 and a maximum of 4,930 characters (both re-measured with the readers for this record).
- The host starts and supervises the pipeline through `uv` (`apps/server/src/PipelineProcess.ts`: `uv sync --locked`, a migration step, then `serve` with a bearer token on loopback and a 30-second window to a valid status; restart with backoff). The supervisor is written for the pipeline only: the instance directory `mdfy-pipeline`, the contract `memory-os-door/2`, the status shape and the list of trace fields it relays are fixed in the file.
- Server code reads the pipeline through `PipelineView` (`apps/server/src/PipelineView.ts`): `items` (every content with its note digest and epoch), `changes` (the event feed with `note_written`, naming the service's item IDs) and `note(contentId)` (the whole note, checked by its digest). [DEC-061](DEC-061-mcp-reads-notes-by-content-in-byte-pages-without-the-feed.md) (T-079, at `06517fd`) keeps item IDs and feed positions out of every MCP tool.
- The earlier engine (a separate repository, tag `last-with-graph-and-search`) holds a measured search: SQLite FTS5 over Russian and English Snowball stems, an exact-term engine, bge-m3 vectors in the same file, min-max score fusion with vector weight 2. Its measurement on an invented stand of 30 files (25 questions, plus cross-language, chat, quoted and unanswerable sets) gave merged MRR 0.895 on the stand and, with that fusion, 0.750 on cross-language questions (0.261 with rank fusion of equal weights); a per-note cap that drops the best fragment cost 7 of 18 cross-language questions.

Criteria, from the owner's decision and the module's rules:
1. Torch never enters the conversion service's environment, and the pipeline's lock does not change.
2. The fewest edits in files other sessions work on; no pipeline source changes.
3. One copy of each rule: the cutting reads notes with the readers that define their wire, not with a second parser.
4. The index is derived: deleting it and restarting rebuilds the same units.
5. Units and their identifiers stay stable for the same note bytes, so the graph can later cite them.
6. A hit is citable with the tools that exist: `read_note` reads it by its byte range.
7. Nothing leaves the machine.

## Options

**Where the module lives and how it gets the readers.**

- **A. `apps/search/`, its own `pyproject.toml` and `uv.lock`; it loads the three standalone readers from `apps/mdfy-pipeline/scenarios/` by their path in the repository (chosen).** Its environment pins PyYAML and markdown-it-py at the pipeline's versions and adds `snowballstemmer`, `sentence-transformers` and torch. No pipeline file changes. The readers stay where the pipeline's tests guard them; a test of the search module reads the pipeline's golden fixtures through the loader, so a move or a broken reader fails there. Cost: a load by path instead of an import, and a dependency on the repository layout, which the server already has (`PipelineProcess.ts` finds the module at `../../mdfy-pipeline/`).
- **B. `apps/search/` with a path dependency on the pipeline package, the two scenario readers moved into `src/memory_os/` with shims left in `scenarios/`.** Clean imports, but the search lock then repeats every pinned dependency of the pipeline (Whisper binding, PDFium, Pillow, mammoth): any change to the pipeline's dependencies makes `uv sync --locked` fail for search until its lock is regenerated, which is the owner's step. It also edits three pipeline files and their importers' expectations. Lost on criteria 1–2 and on upkeep.
- **C. A third small distribution holding the readers, used by both.** The right end state for "one copy of each shared rule" (backlog T-044), but the pipeline would have to depend on it, which changes its lock (the owner's step) and every scenario script's path. Lost on criterion 2; it can replace A later without changing the index.
- **D. Inside `apps/mdfy-pipeline` as a second command.** Torch would enter the conversion environment. Lost on criterion 1.

**Who moves the note, and how the index learns of it.**

- **A. The server pushes (chosen).** Only the server knows both the pipeline (through `PipelineView`) and the Lake (which file holds which content now). It reconciles at every start of either child (all notes the pipeline lists against all notes the index lists) and then follows `PipelineView.changes` for `note_written`, reads the note with `PipelineView.note` and sends it with its content ID, note content ID and epoch. It also keeps each content's holders (the files that have it as their current version, neither gone nor in the trash) from its copy of the Lake, by a live query over the files, and sends the contents whose holders changed. The child needs no credentials to the pipeline and no knowledge of the Lake; the pipeline's item IDs and feed positions stay inside the server, as DEC-061 requires. When the note moves to a Lake record of its source version (a product-level backlog task), only the server's source of notes changes.
- **B. The child asks the server.** It needs a server route with its own token, a way to learn file IDs, and its own cursor on a feed whose positions the server promises to no one. More surface, same data.
- **C. The child reads `door.sqlite3`.** Against the decision that notes are read by content ID through the server, and couples search to the pipeline's schema.

**What a unit is keyed by, and how file versions are handled.**

- **A. Units keyed by content: content ID, note content ID, epoch, unit ID, byte range; file IDs attached (chosen).** A content's note is indexed once whatever number of files hold it. The child keeps each content's holders as the server last sent them, and every file ID ever named for it. Which files hold a content is the Lake's fact; the server sends it on every change it sees, so the child can apply `versions` and file filters to the set of contents before any engine ranks, and a filtered answer is never emptied by an engine's cut. Older versions are kept and marked: by default a search returns only contents held now by a file that is neither gone nor in the trash; `versions: "all"` returns the others too, each marked `current: false`. Keeping them costs index space only, and the pipeline keeps their notes anyway (one item per source digest), so a rebuild recovers them.
- **B. Units keyed by file.** One content in five files would be indexed five times, and a file's move to a new version would rewrite its units. Against criterion 5.
- **C. Drop older versions from the index.** Smaller, but a question about what a document said last month could not be asked, and a file that returns to an earlier content would be indexed again.

**How the unit is cut.** No model call; the family's reader gives the outer partition, the kind's own structure the inner one:

| Note | Outer unit (reader) | Inner split (at most 2,000 characters a unit) | Location kept |
|---|---|---|---|
| Compact (F1) | fragment `§N` | slide, sheet or row block where the fragment holds them; then paragraphs, then lines | anchor `mdfy-v3-0-fN`, or the slide or sheet anchor inside it; slide; sheet; rows |
| PDF section map (F2) | section | paragraphs, then lines | anchor `mdfy-smap-0-K`; `first_page..last_page` of the section |
| Speech (F3, base or enriched) | window of consecutive segments, closed before it would pass 60 s or 2,000 characters | — | anchor `speech-sN` of the first segment; `start_ms`, `end_ms`; segments |
| Base PPTX, XLSX, CSV | slide `## Slide N`, sheet `## Sheet N`, the CSV body | a `#` table's rows in blocks (the first block of each note table holds its header in its byte range; later blocks repeat the header and the table's first row in their indexed text only); every other piece of a sheet (its heading, shape and profile lines, column-group lines, long-cell paragraphs, the kept-rows line) in lead units | slide or sheet anchor; slide; sheet; column range; rows from the `#` column |
| Any other note, or a note its reader refuses | Markdown heading sections of the body after the YAML header | paragraphs, then lines | none; the heading path as context |

Every unit keeps its byte range in the note's UTF-8 bytes (what `read_note` pages count), its range in the family's own coordinates (the unmarked body of F1, the section body of F2, the transcript of F3) so that evidence spans of the graph resolve to it, and its decoding (`none` for a text note's own Markdown, `backslash` for base converter output, `entities` for speech rows). Its indexed text is the decoded slice without the pipeline's markers, with a short context line in front (the note's topic and the section or topic title, or the heading path). A unit ID names its place (`f3`, `f3.2`, `s5`, `w12-19`, `slide4`, `sheet2.lead1`, `sheet2.cA-BL.r10-58`, `h3.1`), the column range keeping apart the groups of a sheet wider than 64 columns, which repeat the same row numbers; an ID that would still repeat takes a suffix in note order. The cutting has a version, and a new version rebuilds the index. A note sent again with the same bytes in a new epoch (a full reprocess of a base note) only moves the stored epoch.

The 2,000-character bound follows the measured sizes: most fragments and sections fit unsplit; the earlier engine closed fragments at 1,200 and its measurement found smaller fragments or overlap gave no gain. One minute of speech is about 30 segments of about 27 characters (inventory figures, not re-measured).

**What is indexed besides body units.** Guide rows as cards: Brief, Contents topics, facts, outcomes and credits of F1 and F3; section title, summary and keywords, facts and credits of F2. A card's hit counts for the body unit that holds the first byte of its first evidence span. One note card per enriched note: `topic`, `summary` and `tags`; its hit counts for the note's best unit in that query, or the first unit when no engine ranked one. Left out: the evidence index, markers, digests, the speech timeline and Time Contents, the visible Contents block of F2 (its rows are cards already).

**How the engines are fused.**

- **A. The earlier engine's measured fusion (chosen):** words (FTS5 BM25 over Russian and English Snowball stems), exact literal terms, and bge-m3 vectors each rank up to 50 documents (units and cards); each engine's scores are brought to 0..1 by min-max (a flat list by the earlier rule); within one engine a unit takes the best level among its own document and the cards that cite it, and the note card counts the same way for the note's best unit only; the engines' levels are weighted 1, 1 and 2 and summed. The best, not the sum: the measured fusion had no cards, and a sum would let a passage cited by many guide rows outweigh the vector engine's weight, which carried the measured gain. Results are grouped by note: a note ranks by its best unit and shows its best units in order. The grouping replaces the per-note cap, so a note's best unit is never dropped.
- **B. Reciprocal-rank fusion with equal weights.** Simpler, but measured at cross-language MRR 0.261 against 0.750 on the same stand.
- **C. Add the reranker.** Measured as the largest gain, but a second model of 2.29 GB needs its own decision; left for a later slice.

**Where the index lives and how the child runs.** `<DATA_DIR>/search/index.sqlite3`, WAL, beside the pipeline's instance and never inside the blob store. The server starts the child with the offline flags of the model libraries in its start environment and without the server's model key; the child checks them again before any model import. It starts it with the pipeline's supervisor, made to take the instance directory, contract, status check and relayed trace fields as options whose defaults are the pipeline's: one supervisor, one restart and process-group logic. The child says it is ready before it loads the model, so the 30-second window never waits on torch; words answer at once and vectors join when the model is loaded and the vectors are filled.

## Decision

A in each choice. The search module is `apps/search/` (package `kos_search`, command `kos-search`), with its own lock; it loads the pipeline's three offline readers by path; the server pushes each note to it by content and reconciles at every start; units are keyed by content, note content ID, epoch and unit ID with byte ranges in the note, and file IDs are attached; older versions stay in the index and are filtered at query time; the earlier engine's three engines and score fusion are reused; the bge-m3 weights are a path given in `SEARCH_EMBEDDING_MODEL`.

The module's rule that agents never create or regenerate a lock (`AGENTS.md`, Q-042) is lifted by the owner's word of 2026-11-30 for exactly one file: an agent may create `apps/search/uv.lock` with the dependencies the owner named (`snowballstemmer`, `sentence-transformers`, torch, and the readers' PyYAML and markdown-it-py at the pipeline's pins). Any later change to that dependency set, and any change to the pipeline's lock, is again the owner's step.

## Consequences

- Torch, sentence-transformers and the stemmer live only in `apps/search/.venv`; the conversion service and its lock are untouched.
- No file of the pipeline's Python changes. If a reader moves or changes its result, the search module's test on the golden fixtures fails; moving the readers into a shared distribution (T-044) changes only the search module's loader.
- `PipelineProcess.ts` gains options and keeps its behaviour for the pipeline; its own tests guard that.
- A hit is a citation an agent can check: `read_note` with the hit's content ID, `offset` and `noteContentId` returns the unit's bytes.
- The graph can cite the same units: (content ID, note content ID, unit ID), and family coordinates for its evidence spans.
- The index grows with every version a file ever had. Space, not correctness: it is derived, and a later decision can prune versions no file has held for a long time.
- Search follows the pipeline's feed through the server. When the note gets a Lake record, the server's follower changes; the index and the tool do not.
- The document date is not a filter in this slice: notes hold dates as literal text, and normalising them is the graph's work.
- Units are not merged across notes: two different contents with equal text both appear, which an older version of the same file makes common only under `versions: "all"`.

# Read one host PPTX deck in place, one Markdown part per slide

Stage A of [SPEC-016](../docs/specs/SPEC-016-read-pptx-slides-from-their-xml.md). The steps below are the
native criteria (AC-1, AC-2, AC-6, AC-7, AC-8); the picture criteria (AC-3 to AC-5) are added when the
shared picture input is merged. The Verifier fills in "Observed on" after running them.

1. Write the invented decks with `uv run --locked python -B scenarios/pptx_fixtures.py NEW_DIRECTORY`. It prints
   `name sha256 bytes` for each. Use `main.pptx`, `main_altered.pptx` and the refusal and `hostile_*` decks.
2. With `MEMORY_OS_PAGE_MODEL` and `MEMORY_OS_TEXT_MODEL` unset, run the scenario twice on `main.pptx` and compare
   `markdown`, `spans` and `slides` of the two outputs. Check the note against the fixture: ten slide parts, the hidden
   one marked, tables, charts, relations, SmartArt, the equation and waterfall lines, notes, no layout or footer text,
   `boilerplate` 1, and zero model requests (nothing is configured).
3. Save one output and run `--reverify` on it: unchanged, with one reading in `provenance` altered, and with the saved
   output of `main.pptx` against the bytes of `main_altered.pptx` (give that file's digest). Require a match, then
   `pptx_note_invalid` twice.
4. Run the scenario on each refusal input, in the order of AC-6, and on a wrong digest. Require the listed reasons,
   exit status 1, no Markdown, and one `FAILED` event with `check=` or `limit_kind=` where defined.
5. Run each `hostile_*` deck, `dense.pptx`, `media_ratio.pptx`, `external_links.pptx` and `macro.pptx` under
   `/usr/bin/time -l`. Require the `limit_kind=` or `check=` of AC-7, under 5 s and 400 MiB, and that the external links are
   counted and never fetched (a loopback listener named as a target must see no connection).
6. Reconstruct one successful and one failed run from standard error alone and compare with the JSON result.

## Run the caller

```sh
uv run --locked python -B scenarios/read_host_pptx.py "$DECK_PATH" "$EXPECTED_SHA256" > result.json
uv run --locked python -B scenarios/read_host_pptx.py "$DECK_PATH" "$EXPECTED_SHA256" --reverify result.json
```

Standard output is one JSON object (`operation_id`, `sha256`, `reader`, `markdown`, `reason`, `slides`, `spans`,
`provenance`, `model`); the timestamped trace goes to standard error. The exit status is 1 on any refusal.

## Observed on 2026-11-23 (Verifier, Opus): native criteria of stage A

State checked: base `e210959` plus the uncommitted new files of the `formats/pptx` working copy (SHA-256 prefixes:
`converters/pptx.py` 87928bc108c6, `converters/pptx_package.py` e789c5a052cd, `pptx_reader.py` ef7db8a28deb,
`pptx_fixtures.py` fd349f2d919f, `read_host_pptx.py` b0a55b0b93cc). Python 3.14.4. `git diff` against `e210959`
is empty: only new files; `pyproject.toml` and `uv.lock` unchanged. The SPEC-016 and DEC-016 copies are byte-equal
to the main tree's. No `MEMORY_OS_*` variable was set. Runs used `.venv/bin/python -B scenarios/read_host_pptx.py`
(the locked environment) under `/usr/bin/time -l`, on decks written twice by `pptx_fixtures.py` into two fresh
scratch directories (byte-identical both times).

**Step 2 (AC-1).** `main.pptx` gives 10 slide parts in order; slide 9 is `## Slide 9 (hidden) · Hidden planning`;
the two-line title is one heading line `Harbor Visits Annual Review`. Checked against the deck's XML read
independently with `zipfile`: nested bullets by `lvl`, the text box after the body, the table (`gridSpan` cell then
an empty covered cell, `a\|b`, `back\\slash`, `Heron second` from `a:br`, `Қала` header), chart 1 (title, two axis
titles, `Наурыз…Маусым`, North pier `14 | 22 |  | 31` for the missing idx 2), the scatter pairs, `Report → Inspect`
and `Inspect — Fix`, SmartArt `Plan / Design / Build / Test` in `srcOrd` (point order is Build, Plan, Test, Design),
`Energy relation` with the equation line, the waterfall line, and neither fallback text present. Notes on slides 4
and 10 under `**Speaker notes**` (Kazakh letters intact). Footer text and the layout prompt absent. `slides` equals
the fixture's counts (`boilerplate` 1, `drawn_unread` 1 for the empty box). `ROLES_READY page=0 text=0`, and an
import spy shows `memory_os.visual_input` never imported: no request is possible. Trace: `ROUTE_SELECTED kind=pptx`,
`PPTX_INSPECTED main_type=presentation slides=10 members=32`, ten `PPTX_SLIDE_READ`, `NOTE_RENDERED characters=1595
body_bytes=1454 spans=56`, `FINISHED outcome=success`.

**Defect found with a deck the fixtures did not write.** A five-slide deck made with python-pptx 1.0.2's default
template in a scratch environment (title, nested bullets with `<`, `&`, `*`, `|`, a 3×3 table, a clustered column
chart, a connector with `tailEnd`, an oval without text, notes with Kazakh letters) converts, deterministically,
except its table: slide 3 renders only its heading, `tables` is 0 and `other_unread` is 1, with no disclosure line.
Cause: `pptx.py` recognises a table only by `graphicData/@uri = http://schemas.openxmlformats.org/drawingml/2006/main/table`,
and the fixture writer uses the same URI; the standard URI written by PowerPoint and python-pptx is
`http://schemas.openxmlformats.org/drawingml/2006/table`. Rewriting only that attribute in the scratch deck makes the
table appear (`| Lamp | Status | Hours |`, `a\|b \\ c`, `South annex`). Every real table is therefore lost silently.
The rest of that deck was right: bullets, literal text, chart `| North | 310 | 290 | 305.5 |`, `Spot fault → Replace
lamp`, `drawn_unread` 1, notes, reverify `match`.

**Step 3 (AC-2).** Two processes on each successful deck (`main`, `main_altered`, `pictures`, `dense`, `media_ratio`,
`external_links`, `macro`, `pictures_18`, and the python-pptx deck) give identical `markdown`, `spans`, `slides` and
`provenance`, with different operation IDs. An independent span check (contiguous from byte 0 to the body's end,
UTF-8 boundaries, `slide` on every span, every `## Slide` line starting an eligible span of its own slide, no anchor,
disclosure line, picture heading or delimiter inside an eligible span) passes on all of them. `--reverify` on the saved
`main` result: `PPTX_REVERIFIED outcome=match spans=56`, same object. The saved `main` result against
`main_altered.pptx` and its digest: `pptx_note_invalid`, exit 1. Also `pptx_note_invalid` for a saved result with one
body character changed, one span boundary moved, one provenance span's `eligible` flipped, `{}` and non-JSON, and for
the `pictures` result with a reading added to an unread picture. A result holding two readings was produced through
`read_host_pptx` with a stand-in picture module (SPEC-014 is not in this copy); through the real entry point its
`--reverify` matches with no picture event, and with one reading changed by one letter it gives `mismatch` and
`pptx_note_invalid`. Changing a saved unread *reason* still matches: reasons are not in the body, so re-derivation
cannot bind them (as the specification sets: body and spans).

**Step 4 (AC-6).** In order: `pptx_not_presentation` ×2, `pptx_encrypted`, `pptx_legacy_binary`, `pptx_malformed`
(`check=zip`), `pptx_malformed` (`check=duplicate`), `pptx_strict_unsupported`, `empty_source`, `pptx_malformed`
(`check=xml`), `pptx_malformed` (`check=target`), `empty_source`, and `source_changed` for `main.pptx` with
`main_altered`'s digest. Each exits 1 with `markdown` null, one `FAILED stage=… reason=… error_class=…` and then
`FINISHED outcome=failed`; stages are `route` for the empty and CFB files, `identity` for the digest, `inspect` or
`read` otherwise.

**Step 5 (AC-7).** Time and peak resident memory per run: declared size 0.15 s / 48 MiB `limit_kind=declared_size`;
ratio 0.15 s / 49 MiB `limit_kind=ratio`; members 0.14 s / 50 MiB `limit_kind=members`; xml bytes 0.14 s / 50 MiB
`limit_kind=xml_bytes`; slides 0.15 s / 56 MiB `limit_kind=slides`; depth 0.14 s / 49 MiB `limit_kind=depth`; table cells
0.23 s / 57 MiB `limit_kind=table_cells`; doctype 0.14 s / 49 MiB `check=doctype`; UTF-16 0.14 s / 49 MiB
`check=encoding` (no `boom` anywhere); dense 0.23 s / 111 MiB, read; media ratio 0.15 s / 49 MiB, read; external
links 0.15 s / 48 MiB, read with `linked` 2 and `media` 1; macro 0.17 s / 49 MiB, read. A member spy shows the macro
part, the video and the poster never inflated. A loopback listener named as both external targets saw 0 connections,
with no role and with a page role pointed at it. Deck 11 without a role gives its picture `model_not_configured`
(the specification's no-role rule); `picture_limit` was seen only with the stand-in picture module (decided from the
central directory, the part never inflated), because with a page role and no `visual_input` the reader gives the
interim `visual_input_unavailable` first. The deck-7 table uses the same non-standard URI as above.

**Step 6 (AC-8).** All 912 events of 69 Verifier runs match `tests/fixtures/trace_samples/pptx.txt` (required keys
present, no other keys, one operation ID per run); only `PPTX_PICTURE_READ` was not emitted, as no picture is read
without a role. 85 text values of the decks (`a:t`, `c:v`, `descr`) and every scratch path and file name are absent
from all stderr. Reconstructed from stderr alone:
- success (`main`): stages validate → roles (none) → open → read 15,138 bytes → identity → route `pptx` → inspect
  (10 slides, 32 members) → ten slides → render (56 spans, 1,595 characters) → final identity → success. The JSON
  agrees: `reason` null, `reader pptx-ooxml/1`, 56 spans, 10 slides, 1,595-character Markdown, same operation ID.
- failure (`cut_slide`): the same stages up to `PPTX_INSPECTED slides=1`, no `PPTX_SLIDE_READ`, then
  `FAILED stage=read reason=pptx_malformed check=xml`: the last good boundary is inspection, the first slide part did
  not parse. The JSON agrees: `pptx_malformed`, `reader pptx-ooxml/1`, Markdown null.

`uv run --locked pytest -q -p no:cacheprovider`: 333 passed.

**Verdict.** AC-2, AC-6, AC-8 accepted. AC-1 rejected: real tables are dropped silently (above). AC-7 not ticked:
everything ran within bounds, but deck 7 holds a table only under the non-standard URI and must be rerun after the
fix, and deck 11's `picture_limit` is reachable through the real entry point only once the images core is here.

## Observed on 2026-11-23, re-check after the fix of D-1 (Verifier, Opus)

State checked: base `e210959` plus the working copy after the Implementer's fix (SHA-256 prefixes:
`converters/pptx.py` 4d7675bc2f64, `converters/pptx_package.py` e789c5a052cd, `pptx_reader.py` ef7db8a28deb,
`pptx_fixtures.py` 2434d383b544, `read_host_pptx.py` b0a55b0b93cc, `trace_samples/pptx.txt` 96e7aafa8bab). The SPEC-016
and DEC-016 copies still equal the main tree's, including the five "Clarified 2026-11-23" notes. Only two tracked
files changed: `pyproject.toml` adds `python-pptx==1.0.2` to the `dev` group, and `uv.lock` only adds five packages
(python-pptx 1.0.2, lxml 6.1.3, pillow 13.0.0, typing-extensions 4.16.0, xlsxwriter 3.3.4) and the dev-group lines;
no existing package or runtime dependency changed. A no-role conversion imports none of `PIL`, `lxml`, `pptx`,
`xlsxwriter`, `typing_extensions`. Fixtures regenerated twice into a fresh directory, byte-identical; only `main`,
`main_altered` and `hostile_table_cells` changed digest. Every deck run twice through the entry point with no role.

- **AC-1.** `main.pptx` (69535a71…): same note as before except chart 1, whose two-level axis (outer level `2025` at
  idx 0 and `2026` at idx 2 in `c:multiLvlStrCache`, read with `zipfile`) renders `2025 / Наурыз | 2025 / Сәуір |
  2026 / Мамыр | 2026 / Маусым`, forward-filled as clarified; North pier keeps its empty idx-2 cell. Slide 3's table
  now carries `http://schemas.openxmlformats.org/drawingml/2006/table`. `slides` counts unchanged and equal to the
  fixture's; `NOTE_RENDERED characters=1623 body_bytes=1482 spans=56`. The Verifier's earlier python-pptx deck
  (same bytes, e246b1a3…) now gives its table `| Lamp | Status | Hours |`, `| South annex | a\|b \\ c |  |`,
  `tables` 1, `other_unread` 0; the same deck with the old non-standard URI now gives `*Content (slide 3) — not read*`.
- **AC-7 deck 7.** Its table now uses the standard URI: `pptx_limit limit_kind=table_cells`, 0.22 s, 57 MiB. All other
  hostile and refusal decks give the same reasons as in the first pass, within 0.22 s and 112 MiB. Deck 11 is unchanged:
  `picture_limit` still needs the images core.
- **AC-2 spot check.** Identical `markdown`, `spans`, `slides`, `provenance` across two processes on 8 fixtures and the
  python-pptx deck; the independent span check passes on each. `--reverify` on the new `main`: match, same object;
  against `main_altered` bytes: `pptx_note_invalid`; a stand-in result with two readings matches, with one reading
  changed gives `pptx_note_invalid`.
- **AC-8 spot check.** The trace sample's lines are unchanged. All 806 events of 63 runs match it, with one operation ID
  per run; no deck text, file name or path in any trace line.
- `uv run --locked pytest`: 338 passed.

**Verdict.** AC-1 accepted. AC-2 and AC-8 still hold. AC-7 still not ticked, for deck 11 alone.

## Observed on 2026-11-23: picture criteria with the images core (Verifier, Opus)

State checked: base `e210959` plus the working copy (SHA-256 prefixes: `converters/pptx.py` 4d7675bc2f64,
`converters/pptx_package.py` e789c5a052cd, `pptx_reader.py` f9b4b5c384c3, `visual_input.py` a6fd1f815b13,
`visual_child.py` 1afed80efe43, `pptx_fixtures.py` 67b60341703d, `read_host_pptx.py` b0a55b0b93cc,
`trace_samples/pptx.txt` e9d640c09508). `visual_input.py` and `visual_child.py` are byte-identical to the images working
copy. SPEC-014, DEC-014, SPEC-016 and DEC-016 copies equal the main tree's. The runtime dependencies `Pillow==13.0.0`
and `pillow-heif==1.8.1` are the images working copy's own, with the same locked versions. Fixtures regenerated into a
fresh directory: only `pictures`, `pictures_18` and `external_links` changed digest (14× pictures); their digits
(`4271`, `9035`) exist only in pixels (rendered back to text with Pillow; absent from every XML part).

**Real page model: gpt-6.1-terra at the OpenAI endpoint, 4 requests in all.** No text role. Request counts come from
the trace (`PAGE_MODEL_STARTED`) and, for the restricted runs, from a spy on child processes in an in-process run
(one `model_transport.py` child per request, one `visual_child.py` child per decode). No `model_unreachable` was seen.

- **AC-3.** The picture deck, written with a live loopback listener as its linked target, through the real entry
  point: 2 requests in 12.9 s. Picture 1 reads `4271` and picture 4, the placeholder picture sized by its layout, reads
  `9035`. Each reading sits between its delimiters under `### Picture N (slide K)`, wholly inside a non-eligible span;
  `Alt text: Tide gauge at the north pier` is eligible. Picture 5 is `same picture as Picture 1 (slide 1)`; picture 6
  (EMF) is not read, with `picture_unsupported`; linked and video lines present. Counts `model_read` 2, `decorative` 2,
  `duplicate` 1, `linked` 1, `media` 1, `fills` 1, `visual_unread` 1. The listener saw 0 connections. Trace per read
  picture: `PPTX_PICTURE_DECIDED decision=read`, `PAGE_MODEL_STARTED`, `PAGE_MODEL_ACCEPTED`, `PAGE_EVIDENCE_VALIDATED`,
  `PPTX_PICTURE_READ`. `--reverify` of that result with no role: `match`, no picture or model event; with reading 4
  changed to `9036`: `pptx_note_invalid`.
- **AC-4.** No role: pictures 1, 4, 5, 6 (EMF included) unread with `model_not_configured`, 0 requests;
  `visual_input` and `PIL` never imported. Restricted (`MEMORY_OS_RESTRICT_MODEL_ACCESS=1`, the deck's digest,
  `gpt-6.1-terra`): slide 3 listed → pictures 1, 4, 5 `visual_unit_not_authorized`, 0 decodes, 0 requests (only
  `PAGE_MODEL_REFUSED`, no `PAGE_MODEL_STARTED`); slide 1 listed → 1 decode and exactly 1 request, picture 1 read,
  picture 4 `visual_unit_not_authorized`, picture 5 a repeat (run twice: 1 request each); another digest approved →
  0 decodes, 0 requests.
- **AC-5.** Loopback port refusing connections: `reason` null, pictures 1, 4, 5 `model_unreachable` (5 is tried on
  its own, since 1 was not accepted), 0.5 s. A listener that accepts and never answers: 3 connections,
  `model_timeout` each, 270 s total (3 × 90 s), 49 MiB. In both, the note without its `*Picture` lines equals the
  no-role note, and `FINISHED outcome=success`. The 18-picture deck against a loopback stub that answers validly gives
  16 requests, 16 decodes, and pictures 17 and 18 `model_budget`: 17 is refused by `admit`, 18 is not tried, and
  neither media part is opened.
- **AC-7 deck 11.** With a page role set (loopback stub): `picture_limit`, 0 requests, 0 decodes, the media part
  never opened, 0.15 s, 50 MiB. All refusal and hostile decks still give the same reasons, and the native notes are
  unchanged.
- **AC-8.** The sample has four new lines (`PAGE_MODEL_REFUSED`, `PAGE_MODEL_STARTED`, `PAGE_MODEL_ACCEPTED`,
  `PAGE_EVIDENCE_VALIDATED`). All 628 events of 37 runs (no-role fixtures, the real-model runs, stub runs, reverify)
  match it, every sample line is used, one operation ID per run, and no deck text, reading, file name or path appears.
  Reconstructed from the stderr of the real AC-3 run alone: validate → page role on (`page=1`) → open, read
  7,391 bytes → identity → route `pptx` → inspect (3 slides, 19 members) → three slides → picture 1 decided `read`, one
  model call accepted (4 characters, evidence validated) → pictures 2 and 3 decorative → picture 4 read in the same
  way → 5 duplicate, 6 unread `picture_unsupported`, 7 linked → render (12 spans) → final identity → success in
  12.7 s. The JSON agrees: 2 readings, `unread {6: picture_unsupported}`, `model gpt-6.1-terra`, 12 spans. The
  `picture=` key on `PAGE_MODEL_*` holds the slide ordinal, as the specification sets, so a picture's calls are found
  by order after its `PPTX_PICTURE_DECIDED`.

**Defect D-2.** `--reverify` does not print "the same object": `model` is taken from the roles configured now, not
from the saved result. The real AC-3 result (`model gpt-6.1-terra`) re-derived with no role prints `model null`; with
`MEMORY_OS_PAGE_MODEL=other-model` it prints `model other-model`, though no model read anything in that run.
`markdown`, `spans`, `slides` and `provenance` are equal. Cause: `pptx_reader.py` line 186
`model = roles.page if readings else None` also runs on the re-derivation path.

`uv run --locked pytest`: 336 passed. That is two fewer PPTX tests than in the native pass: one is the removed
`visual_input_unavailable` test. The other cannot be named, because the earlier `test_pptx_pictures.py` is not kept.
The current ten picture tests cover every AC-3 to AC-5 and deck-11 condition above.

**Verdict.** AC-3, AC-4, AC-5, AC-7 and AC-8 accepted. D-2 breaks the scenario rule for `--reverify` and is to be
fixed before the task closes. AC-2's own conditions (markdown and spans) still hold.

## Observed on 2026-11-23: re-check of D-2 (Verifier, Opus)

`pptx_reader.py` 55ec23ddc73d. `--reverify` on the saved real AC-3 result prints `model: gpt-6.1-terra` both with no
role and with `MEMORY_OS_PAGE_MODEL=other-model` (loopback endpoint) configured. Each output equals the saved object
apart from `operation_id`, with no `PAGE_MODEL_*` or picture event. A saved `model: null` with readings gives
`pptx_note_invalid`; a different model name with readings is accepted, since re-derivation cannot bind it. AC-2 spot
check on `main.pptx`: two runs identical, spans pass, reverify `match` and `pptx_note_invalid` against `main_altered`.
`uv run --locked pytest`: 339 passed. D-2 closed.

## Observed on 2026-11-23: re-check of the bullet rule, R-4 (Verifier, Opus)

`ef1ec89` plus the uncommitted change (`converters/pptx.py` 095f5ceecd5a, `pptx_fixtures.py` bec91a1513c6).
`main.pptx` (b56705d6…), two identical runs, checked against its XML:
- The `a:buNone` box gives `Status: green` and `Next review in May` as plain paragraphs.
- The `a:buAutoNum startAt="3"` box gives `3.`, `4.`, `  - a detail`, `5.`.
- The body placeholder inherits `buChar` from the master `p:bodyStyle` and stays a nested list.
- The text box is plain (no `p:defaultTextStyle`).
- Body placeholders of one paragraph and the unmatched subtitle now carry `- `, as rule 3 gives for this fixture.
- Speaker notes are plain paragraphs.

The python-pptx deck: the body is a list, the subtitle and text boxes are plain, and the notes are plain. python-pptx's
notes master has no `a:bu*` in `p:notesStyle` or in its body placeholder.

AC-2 spot check: reverify `match`, and `pptx_note_invalid` against `main_altered`. AC-8 spot check: 428 events of 32
no-role runs match the unchanged sample. Refusal and hostile reasons are unchanged. `uv run --locked pytest`: 341 passed.

## Observed on 2026-11-23: escaping, AC-11 (Verifier, Opus)

`edb8090` plus the uncommitted change (`markdown_escape.py` 183d9f340333, `converters/pptx.py` 0d835e2c1dd3).

The Verifier built its own decks with python-pptx 1.0.2 in a scratch environment:
- a hostile deck with 52 strings: the 27 of AC-11 plus 25 of its own (HTML and link forms, emphasis and code runs,
  line-start markers, backslash cases, Obsidian `%%`/`==`/`^id` variants, Cyrillic and Kazakh). Each string sits in
  the title, body placeholder, text box, two table cells, chart title, both axis titles, a category, the series name,
  both ends of two connectors, alt text and notes of one slide, and a closing slide follows;
- an all-letters twin of the same deck.

Through the entry point with no role: 53 slides, two identical runs. markdown-it (`commonmark` + `table`) checks:
- no structure comes from native text;
- block-token sequences equal the twin's per slide;
- no unescaped Obsidian marker remains;
- unescaped text gives every source string back in every place, apart from whitespace;
- `SectionSource` builds, and the spans pass.

AC-1, AC-2 and AC-8 quick checks hold: the fixture notes are byte-identical to the previous pass, and 591 trace events
match. `uv run --locked pytest`: 604 passed.

Defect D-3: chart series names and categories keep leading and trailing whitespace and tabs inside table cells.
That is harmless for structure, but it departs from SPEC-016's single-line-places rule.

## Observed on 2026-11-23: re-check after D-3 and the escaper rewrite (Verifier, Opus)

`markdown_escape.py` 5c52e179f8d5 against `tests/markdown_escape_reference.py`, which is the accepted 183d9f340333.
Text and map were identical on:
- 260 hostile variants;
- 20,000 random strings;
- 12 long texts across the 64K chunks;
- 3,120 chunk-boundary cases.

Peak memory for 8M characters: 87 MiB without a map and 119 MiB with one when escapable (old: about 1,157 MiB);
61 MiB for letters (old: up to 406 MiB).

AC-7 decks and big-text decks: all within 0.24 s and 101 MiB, with reasons as specified.

Defect D-4: the character limit counts escaped text. 1,010,000 native `*` are refused with `limit_kind=characters`, while
990,000 are read.

AC-11 rerun: all conditions hold; only the chart cells changed, now trimmed (D-3). AC-1, AC-2 and AC-8: unchanged.
`uv run --locked pytest`: 613 passed.


### Acceptance of AC-16 (SPEC-016), 2026-11-24, independent Verifier

PPTX. Reading formed from the specification before the diff: one code from the document's own eligible text, never from
code-written words, link targets, alt text or readings; sent as `hint or visual_language`; computed once per conversion
and only when a picture reaches the reader; no hint and no setting leaves the request byte-identical.

### Replay

```
uv run --locked python scenarios/pptx_fixtures.py "$SCRATCH/fx"
# the fixtures of the criterion: lang-1-russian, lang-2-english, lang-3-short, ...
# a recording loopback endpoint on PORT keeps each raw request body; it answers 503 (no model) or forwards to the provider
MEMORY_OS_PAGE_MODEL=stub MEMORY_OS_PAGE_ENDPOINT=http://127.0.0.1:PORT/v1 \
  uv run --locked python -B scenarios/read_host_pptx.py "$SCRATCH/fx/lang-3-short.pptx" SHA256    # trace: language=none
MEMORY_OS_PAGE_MODEL=gpt-6.1-terra MEMORY_OS_PAGE_ENDPOINT=<https endpoint of the provider, or the loopback forwarder> \
  uv run --locked python -B scenarios/read_host_pptx.py "$SCRATCH/fx/lang-1-russian.pptx" SHA256  > out.json 2> out.err
uv run --locked python -B scenarios/read_host_pptx.py "$SCRATCH/fx/lang-1-russian.pptx" SHA256  --reverify out.json
MEMORY_OS_VISUAL_LANGUAGE=kk ...   # fixture 3: language=kk; fixture 1: still ru
uv run --locked pytest -q
```
The same commands ran on a scratch copy of the code before the amendment (the base) for the byte comparisons. The
provider key came from the environment and was never printed or written.

### Observed

- **Stub endpoint.** Fixture 1 `ru`, 2 `en`, 3 none and `kk` with the setting (fixture 1 stays `ru`), fixture 4 (labels, chart,
  alt text left out) `ru`. `language_hint` once on fixtures 1 to 5, 0 on fixture 6 and with no page role.
- **Real page model**, fixtures 1 and 2 twice each: fixture 1 readings 328 and 302 Cyrillic, 0 Latin; fixture 2 readings 0
  Cyrillic, 163 and 192 Latin. Fixture 5 (real): requests `picture=1` and `picture=3` (slide ordinals), both `language=ru`,
  and the copy `reused=1` with no request; the third reading equals the first. `--reverify` of all four runs: same note,
  spans and provenance, no request.
- **Own invented decks.** Five slides whose titles are `Q3 N` and whose Russian text is only in the speaker notes, plus a
  chart whose names are English and categories Kazakh and the wordless figure: `language=ru`, reading 340 Cyrillic. The same
  in English: `language=en`, 0 Cyrillic. In Kazakh: `language=kk`. A 240-slide deck, 40 Russian then English: the text read is
  16,000 characters, 0 Latin.
- **Byte identity.** Fixture 3's request body is identical to the base's; fixture 6 and the AC-1 decks with no page role equal
  the base (see the DOCX record), with no `PAGE_MODEL_*` line.
- `uv run --locked pytest -q`: 2,373 passed, 2 skipped.

### Verdict

AC-16 met. No defect found.

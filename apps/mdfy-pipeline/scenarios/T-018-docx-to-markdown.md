# Verify DOCX to source-linked Markdown, stage A1

Acceptance of SPEC-015 stage A1 (AC-1, AC-3 runs 1, 3 and 4, AC-5, AC-6, AC-7 local runs) for
task T-018. Checked state: base revision `e210959` plus the uncommitted stage-A1 working tree on
the local branch `formats/docx`; tracked changes only `pyproject.toml` and `uv.lock`. Verifier
(Opus), 2026-11-23. Picture readings (A2) and the watched route (B) are not covered here.

## Setup

Run from the module directory with the locked environment and **no** model variables
(`MEMORY_OS_PAGE_*`, `MEMORY_OS_TEXT_*`, `OPENAI_API_KEY` unset). `$SCRATCH` is a new directory
outside the repository.

```sh
# a loopback listener that only counts TCP connections (port is arbitrary)
python3 -c 'import socket,sys
s=socket.socket(); s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1); s.bind(("127.0.0.1",48731)); s.listen(16); n=0
open(sys.argv[1],"w").write("0")
while True: c,_=s.accept(); n+=1; open(sys.argv[1],"w").write(str(n)); c.close()' "$SCRATCH/listener-count.txt" &

echo "sentinel-SECRET-XXE-7731" > "$SCRATCH/sentinel.txt"
uv run --locked python -B scenarios/docx_fixtures.py "$SCRATCH/fx" \
  --listener http://127.0.0.1:48731 --sentinel "$SCRATCH/sentinel.txt"

# one run: JSON on stdout, trace and /usr/bin/time -l figures on stderr
run() { /usr/bin/time -l .venv/bin/python -B scenarios/read_host_docx.py "$1" "$(shasum -a 256 "$1" | cut -d' ' -f1)" "${@:2}"; }
```

Every fixture below was run through `run FIXTURE > NAME.json 2> NAME.err`. Wall time and peak
memory are `real` and `maximum resident set size` from `/usr/bin/time -l`. The listener count
stayed `0` after all runs.

## AC-1 · structure fixture, two processes

`run fx/structure.docx` twice. Figures as of renderer version 2 (updated 2026-11-24; see the
last section).

| Check | Observed |
|---|---|
| outcome, exit | `done`, 0 (both) |
| body (after `---`, empty line) vs `structure.expected.md` | equal, 1,021 bytes |
| census vs `structure.expected.json` | equal (comments 1, insertions 1, deletions 1, header/footer parts 1, hidden runs 1, chart 1, equation 1, alt chunk 1, numbered paragraphs 5, external relationships 3, warnings 2) |
| `docx_properties` | Kazakh title on one line; created `2026-03-01T10:00:00Z`; modified `+02:00` source written as `2026-03-02T10:30:00Z` |
| header keys | `kind`, `media_type`, `sha256`, `size_bytes`, `converter: mammoth 1.13.0; mdfy-docx 2`, then the two maps |
| author, editor, reviewer, header text, comment text, alt-chunk text, `file:` target in the note | 0 occurrences |
| spans | one span `[0, 1021)` eligible, on UTF-8 boundaries; body ends with one LF; no CR |
| Markdown SHA-256, run A and run B | `1bb4dc3a…0187` both (renderer version 1 gave `7bb87832…b358d`) |
| trace | `ROUTE_SELECTED kind=docx`, `ARCHIVE_CHECKED entries=15`, `PACKAGE_INSPECTED`, `XML_GUARDED parts=14`, `CENSUS_COUNTED`, `FIELDS_UNWRAPPED fields=1`, `NATIVE_LAYER_RENDERED blocks=26 body_bytes=1021 warnings=2`, `NOTE_RENDERED markdown_bytes=1834 spans=1`, `FINISHED outcome=success` |

The expected body was checked line by line against the specification's rendering rules: headings
(Title, `heading 1`, custom `SubSection` → `##` through `w:basedOn`), nested bullets indented by
the marker width, the numbering limit (`### Terms` without "4.", clauses `1.` / `1.` around the
interrupting paragraph), the merged table (row merge → empty slot below, column merge → empty
slot right, `Alpha<br>Beta`, `x\|y`), `[^1]` / `[^e1]` after the last block, the `https` link kept
and the `file:` link reduced to text, the text box once, `forty` present and `thirty` absent,
"As shown in Figure 7 the rows are even.", the escapes (version 2: `\*`, `\<b>`, `\</b>`,
`\&copy;`, `\$x\$`, `\=\=x\=\=`, `\%\%x\%\%`, `\#tag`, line-initial `\#`, `\+`, `3\.`), `A **bold** end`,
`Note:text` without markers, hidden text kept, Kazakh and Hebrew in logical order.

## AC-3 · runs 1, 3 and 4 (no page role)

| Run | Fixture | Observed |
|---|---|---|
| 1 | `pictures.docx` | `done`; placements `[Picture 1: …]` twice, pictures 2–5 once; no reading block; 5 × `PICTURE_FOUND` and 5 × `PICTURE_UNREAD reason=model_not_configured`; `pictures_remote 2`, `pictures_missing 1`, no placement for them; SVG part not parsed as XML (no `docx_malformed`); 13 spans alternating eligible / non-eligible, every placement non-eligible; listener 0 |
| 3 | `pictures-only.docx` | `failed visual_unread`; `FAILED stage=render reason=visual_unread`; exit 1 |
| 4 | `no-content.docx` | `unsupported empty_source`; `FAILED stage=render reason=empty_source`; exit 1 |

No run raised past the entry point. Stage A1 has only the picture stub, so no decoder child exists
to start; run 2 and the decoder-child observation belong to A2.

## AC-5 · refusals

`run` on each `fx/refuse-NN-*.docx`, in order:

`empty_source`, `not_docx`, `not_docx`, `not_docx`, `docx_variant_unsupported` ×3, `docx_encrypted`,
`docx_legacy_binary`, `docx_malformed check=zip`, `not_docx`, `docx_malformed check=xml`
(`ExpatError`), `docx_malformed check=compression`, `docx_malformed check=reader`
(`stage=render error_class=KeyError`). Outcomes `unsupported` for the first nine and fixture 11,
`failed` for 10, 12, 13, 14. Each run: no markdown, exactly one `FAILED`, no `unexpected_error`,
exit 1, about 0.2 s and 57 MB.

## AC-6 · hostile packages

Fixture properties were checked independently with `zipfile` and `expat` (declared size 1 GiB;
2,001 entries; `document.xml` = 16 MiB + 1; guarded parts 24 MiB + 1 with the largest part 12 MiB;
worst case exactly 24 MiB with a 16 MiB `document.xml`; depth 101 and 100; `word/main.bin` with
the main content type override).

| Fixture | Reason | Time | Peak |
|---|---|---|---|
| 1 GiB entry | `docx_archive_limit` | 0.21 s | 56 MB |
| 2,001 entries | `docx_archive_limit` | 0.22 s | 57 MB |
| part 16 MiB + 1 | `docx_xml_limit check=size` | 0.21 s | 66 MB |
| total 24 MiB + 1 | `docx_xml_limit check=size` | 0.55 s | 143 MB |
| worst case 24 MiB | `done` (`XML_GUARDED parts=14 xml_bytes=25165824`) | 11.8 s | 941 MB |
| depth 101 | `docx_xml_limit check=depth` | 0.25 s | 56 MB |
| 31 nested tables, depth 100 | `done` (`max_depth=100`) | 0.25 s | 57 MB |
| billion laughs | `docx_malformed check=dtd` | 0.25 s | 58 MB |
| billion laughs in `word/main.bin` | `docx_malformed check=dtd` | 0.29 s | 57 MB |
| external entity to the sentinel | `docx_malformed check=dtd` | 0.25 s | 57 MB |
| external template, link, picture | `done`; link kept as text and target, picture unplaced, not followed | 0.27 s | 57 MB |

Listener: 0 connections. The sentinel string occurs in no output or trace.

**DTD in UTF-16 and UTF-32 parts** (Verifier's own fixtures, built with the generator's helpers:
the billion-laughs `document.xml` re-encoded, and a UTF-16 `styles.xml` with a DTD behind a UTF-8
main part). UTF-16 LE and BE, each with and without BOM: `docx_malformed check=dtd` (4/4); the
UTF-16 styles part without BOM: `check=dtd`. UTF-32 LE with BOM, LE and BE without: refused
`docx_malformed check=xml error_class=ExpatError` before any DTD handling, since the standard
parser does not read UTF-32; the part never reaches mammoth. A 32-table nest (depth 101):
`docx_xml_limit check=depth`.

## AC-7 · trace, local runs

- All 621 events of the 53 local runs above (conversions, refusals, hostile, UTF-16/32, re-derivation)
  have exactly the keys of their line in `tests/fixtures/trace_samples/docx.txt`.
- 0 occurrences in any stderr of: the Kazakh title, the three invented names, the alt texts, the
  link targets and the listener address, body words (Orchard Cooperative, pear trees, Lake Verin,
  Frost warning, Figure 7, Hebrew and Kazakh paragraphs), the header text, the sentinel, scratch
  paths.
- **Success reconstructed from stderr alone** (structure, operation `6a398583…`): 15 events, one
  operation ID; source opened at 6,755 bytes and identity verified; route `docx`; archive 15
  entries; package inspected; 14 guarded parts, depth 16; census counted (comments 1 … external 3);
  one field unwrapped; 26 blocks, 2 warnings, no pictures; note 1,832 bytes in 1 span; source
  confirmed; success. JSON: `done`, markdown 1,832 bytes, 1 span, same digest and operation ID.
  (Renderer version 1; version 2 writes 1,834 bytes, see the AC-1 table.)
  Pictures run: 5 pictures found, each unread `model_not_configured`, note 923 bytes in 13 spans —
  equal to the JSON `pictures` list and spans.
- **Failure reconstructed** (depth 101): source read and verified, route `docx`, archive 3
  entries, package inspected; last boundary `PACKAGE_INSPECTED`; then
  `FAILED stage=inspect reason=docx_xml_limit check=depth`, `FINISHED outcome=failed`. JSON:
  `failed`, `docx_xml_limit`, check `depth`, no markdown. Reader failure (missing link
  relationship): last boundary `FIELDS_UNWRAPPED fields=0`, then
  `FAILED stage=render reason=docx_malformed error_class=KeyError check=reader`; JSON agrees.

## Re-derivation, local part (informative; AC-4 is stage A2)

On a copy of `pictures.docx` with the run-1 JSON saved: unchanged → `done`, `READINGS_REPLACED
readings=0`, `REVERIFIED`, Markdown and spans equal to the stored ones. A non-picture ordinal `9`
→ `docx_note_invalid check=ordinal`; a census count changed → `check=census`; `converter` changed →
`check=converter`; an added saved reading on a note without one → `check=census` (the reading
changes `pictures_read`; the A2 case with a real reading is still to be run); one byte appended
to the source → `source_changed` at `stage=identity`. No run contacted the listener.

## Verifier's own document

`pandoc` from a Markdown source (Cyrillic title and author, two heading levels, emphasis, a
numbered list of three, a nested bullet list, a 3×3 table with alignment, an `https` link, a
footnote, `*`, `&`, `_`, `%`). Converted `done`: title as `#`, headings, lists, the pipe table,
the link, `[^1]` with its definition, `\*`, `\&`, `\_` all as the rules say; census
`numbered_paragraphs 3` and `external_relationships 2` (the link is related from both
`document.xml.rels` and `footnotes.xml.rels`, so both count, as the rule says); author absent
from the header (it is printed in the body by pandoc's Author paragraph, which the
specification leaves to description). The converter is not tuned to its own fixtures.

## Field in a UTF-16 part (deviation 5)

The field paragraph of AC-1 in a UTF-16 `document.xml` (LE/BE, with and without BOM): `done`, body
`As shown in  the rows are even.` — "Figure 7" is lost, `FIELDS_UNWRAPPED fields=0`, and
`converter_warnings` rises by 1 (mammoth: an unrecognised `w:fldSimple` was ignored). The same
paragraph in UTF-8 gives `As shown in Figure 7 the rows are even.` with 0 warnings. UTF-32 parts
are refused (`check=xml`) and lose nothing.

## Auxiliary

`uv run --locked pytest`: 360 passed, 1 skipped (20 s). `git status`: tracked changes only
`pyproject.toml` (one line, `mammoth==1.13.0`) and `uv.lock` (`mammoth`, `cobble`).

## Verdict

| Criterion | Verdict |
|---|---|
| AC-1 | Scenario passes; **not accepted** because of defect D1 below (the field-unwrapping rule AC-1 exercises is broken for UTF-16 body parts, with field text lost) |
| AC-3 runs 1, 3, 4 | Pass (A1 part); criterion stays open for run 2 (A2) |
| AC-5 | Accepted |
| AC-6 | Accepted, including DTD detection in UTF-16 parts with and without BOM |
| AC-7 local runs | Pass (A1 part); criterion stays open for reading runs (A2) |

**Defect D1** (SPEC-015, "Native layer, before mammoth": "Each `w:fldSimple` in the main,
footnotes and endnotes parts … is unwrapped"). From a fresh fixture directory, a package whose
`word/document.xml` is the UTF-16 encoding of the AC-1 field paragraph: expected body
`As shown in Figure 7 the rows are even.` and `FIELDS_UNWRAPPED fields=1`; observed
`As shown in  the rows are even.` and `FIELDS_UNWRAPPED fields=0`. The first missing event is the
field count. The loss is visible only as one generic `converter_warnings`, not as a field.

**Findings** (do not block):
1. The specification does not say which rule wins when a style named `heading N` inherits a
   different outline level through `w:basedOn` (the fixture's `TermsHead`); the code and the
   expected body let the built-in name win (`###`). For the Architect to state.
2. `NATIVE_LAYER_RENDERED body_bytes` is the sum of block text bytes (968 for the structure
   fixture), not the body's length (1,019); the name suggests the latter.
3. `CENSUS_COUNTED` carries the 14 counts known at admission; the specification says "the census
   keys" (18). The other four appear in later events. Wording or code, for the Architect.
4. An `a:blip r:embed` that names an external relationship is counted in `pictures_remote`
   (deviation 2); the specification's rules do not cover it. For the Architect to record.
5. The Implementer's deviation 5 says the lost field text is "counted nowhere"; it is counted
   once in `converter_warnings`.

## Re-check after the D1 fix (2026-11-23)

Same base, fixed working tree (UTF-16 parts transcoded to UTF-8 before the guard). Fixtures
regenerated into a new directory; the Verifier's UTF-16/32 fixtures rebuilt.

- Field paragraph in a UTF-16 `document.xml`, LE/BE × BOM/no BOM: `done`, body
  `As shown in Figure 7 the rows are even.`, `FIELDS_UNWRAPPED fields=1`, `warnings=0`; body,
  spans, counts and header (except `sha256` and `size_bytes`) equal to the UTF-8 twin.
- Field and Kazakh text in a UTF-16 `footnotes.xml` (LE without BOM, BE with BOM): footnote
  `Сурет 7 бақ.`, `fields=1`.
- UTF-16 DTD (4 main-part variants and the styles part): `docx_malformed check=dtd`. UTF-32:
  `check=xml`. 32 nested tables: `check=depth`.
- AC-1 twice (renderer version 1): body equal to `structure.expected.md`, census equal, Markdown
  SHA-256 `7bb87832…` in both, `NATIVE_LAYER_RENDERED body_bytes=1019`, `NOTE_RENDERED … pictures_read=0
  pictures_unread=0` (pictures fixture: `pictures_unread=5`).
- AC-7 spot check: 351 events of 27 runs match the updated `docx.txt` sample keys; 0 sentinel
  hits in stderr.
- `uv run --locked pytest`: 365 passed, 1 skipped.

Verdict update: **AC-1 accepted** (D1 fixed); finding 2 resolved; finding 3 answered by the
specification's clarification of `NOTE_RENDERED`. Finding 1 still waits for the Architect.
AC-3 and AC-7 remain open for stage A2.

## Stage A2 (2026-11-23)

Checked state: base `e210959` plus the A2 working tree. `visual_input.py` and `visual_child.py`
are byte-identical to the accepted images copy (SHA-256 prefixes `a6fd1f81…`, `1afed80e…`);
SPEC-014 and DEC-014 copies equal the main-tree originals. Tracked changes: `pyproject.toml`
(`mammoth`, `Pillow==13.0.0`, `pillow-heif==1.8.1`) and `uv.lock`. Fixtures regenerated into a new
directory; the three readable pictures were viewed: a bar chart titled "Harvest 4172 kg" (the
number occurs in no XML part), a house scene with "KESTREL-7341", an "Intake — Archive" diagram.
Since 2026-11-24 the JPEG's painted lines are `<!-- x` and `# h` instead of "KESTREL-7341"
(SPEC-015 AC-2 amendment); the AC-2 row and the reading-run reconstruction below give the
figures of the 2026-11-24 real run on the new fixture.

**Observer.** A Verifier-written wrapper runs `scenarios/read_host_docx.py` as `__main__` with
`subprocess.run` wrapped for the model transport and the decoder child only: per request it
records host, scheme, model, the image part's media type, PNG size and digest, and the text
parts' lengths plus which fixture strings (alt texts, body words, "4172") they contain; it never
records the key. It supplies no answer. Page role for the real runs:
`MEMORY_OS_PAGE_MODEL=gpt-6.1-terra`, `MEMORY_OS_PAGE_ENDPOINT=https://api.openai.com/v1`, key
exported from the project-approved location without printing. The loopback listener ran
throughout and counted 0 connections.

| Run | Requests | Result |
|---|---|---|
| AC-2, `pictures.docx`, real model | 3 to `api.openai.com`, model `gpt-6.1-terra`, one PNG each (640×400 chart, 800×520 normalized JPEG, 640×240 SVG fallback); no alt text or body word in any request text | `done` in 18.9 s (2026-11-24 run; 13.4 s on 2026-11-23); reading blocks for pictures 1–3; picture 1's reading contains "4172" and follows its first placement only (one block); picture 2's reading quotes the painted `<!-- x` and `# h`, placed escaped (`\<!-- x`); icon `picture_decorative`, EMF `picture_unsupported`; `pictures_remote 2`, `pictures_missing 1`, unplaced; SVG part not parsed; 19 spans contiguous; 3 reading ranges and 6 placements inside non-eligible spans; "4172", "Intake" and every alt text in no eligible span; trace `PICTURE_FOUND` ×5, `PAGE_MODEL_STARTED mode=mixed` ×3, `PICTURE_UNREAD` ×2, `PICTURE_PLACED` ×3 |
| AC-3 run 1, no role | 0, decoder child started 0 times | `done`, 5 × `model_not_configured` |
| AC-3 run 2, endpoint `http://127.0.0.1:48799/v1` (closed) | 3 dispatches, each `model_unreachable` | `done`, placements, no reading block; pictures 1–3 `model_unreachable`, icon `picture_decorative`, EMF `picture_unsupported` |
| AC-3 runs 3, 4 | 0 | `failed visual_unread`; `unsupported empty_source` |
| AC-4, `--reverify` with the AC-2 output (role set) | 0 in all 6 runs, decoder child 0 | unchanged: `done`, `READINGS_REPLACED readings=3`, `REVERIFIED`, Markdown and spans equal, ranges equal to `picture_readings`; reading changed → `docx_note_invalid check=note`; ordinal 9 → `check=ordinal`; census → `check=census`; converter → `check=converter`; one byte appended → `source_changed` |
| Restricted (local part of AC-11, informative; AC-11 is stage B) — this file's digest, allowed `1` | 1 (picture 1 only) | picture 1 read; pictures 2–5 `visual_unit_not_authorized` (`PAGE_MODEL_REFUSED … picture=2`) |
| Restricted, another file's digest | 0 | every picture `source_not_authorized`, nothing decoded |

Real provider requests in all: **4** (3 for AC-2, 1 restricted). None returned
`model_unreachable`; the known transport defect (T-021) did not appear.

**AC-7, reading runs.** 309 events of 14 A2 runs (real, closed port, no role, re-derivation,
restricted) have exactly the keys of their line in the extended sample, including
`PICTURE_NORMALIZED`, `PAGE_MODEL_STARTED`, `PAGE_MODEL_ACCEPTED`, `PAGE_MODEL_REFUSED` and
`PAGE_EVIDENCE_VALIDATED`. 0 occurrences in stderr of reading text ("4172", "KESTREL" (2026-11-23)
or `<!-- x` (2026-11-24), "Intake", "Harvest"), alt texts, body words, the listener and provider hosts, the model name, key material
or paths.

Reading run reconstructed from stderr alone (AC-2, 2026-11-24 run, renderer version 2): source
verified, route `docx`, 10 entries, 4 guarded parts, 0 fields, 8 blocks with 5 pictures and
6 placements; picture 1 PNG found with 2 placements, normalized 640×400, one mixed request,
accepted (198 characters, 2 claims); picture 2 JPEG normalized to 800×520, accepted
(175 characters, 2 claims); picture 3 PNG 640×240, accepted (162 characters, 2 claims);
pictures 4 and 5 unread (decorative, unsupported); three reading blocks placed at 64–322,
429–669, 707–933; note 1,711 bytes, 19 spans, 3 read, 2 unread; success in 18.9 s. The JSON
agrees on every point (`pictures`, `reading_ranges`, header `picture_readings`, spans, census).
(The 2026-11-23 run on the old fixture and renderer version 1: 165, 164 and 130 characters,
blocks at 64–285, 392–616, 654–848, note 1,626 bytes, 13.2 s.)

AC-1 regression at that time: structure fixture unchanged (renderer version 1, Markdown SHA-256
`7bb87832…`, body equal to the expected). `uv run --locked pytest` then: 374 passed, 1 skipped.

Verdict: **AC-2, AC-3, AC-4, AC-7 accepted.** Finding: the worktree's SPEC-015 differs from the
main-tree original in the stage-B text only (the clarified `eligible_runs` and record fields,
lines 17, 37, 140, 309, 322, 329, 365); nothing A2 accepts depends on it, but the copy should be
refreshed before stage B.

## Shared escaping, renderer version 2 (2026-11-24)

Acceptance of the move of DOCX onto the shared `markdown_escape.py` (SPEC-015 "Escaping", AC-1,
AC-2, AC-12; SPEC-014 "Amended 2026-11-24: two more shared rules"). Verifier (Opus), from the
real entry point, on the uncommitted working tree. `$SCRATCH` is a new directory outside the
repository; `run` is as in "Setup".

```sh
uv run --locked python -B scenarios/docx_fixtures.py "$SCRATCH/fx" --listener http://127.0.0.1:PORT
run "$SCRATCH/fx/structure.docx" > structure.json 2> structure.err            # twice, AC-1
run "$SCRATCH/fx/escaping.docx" > escaping.json 2> escaping.err               # AC-12
run "$SCRATCH/fx/escaping-twin.docx" > twin.json 2> twin.err
# AC-2, with OPENAI_API_KEY in the environment and the loopback listener on PORT running
MEMORY_OS_PAGE_MODEL=gpt-6.1-terra MEMORY_OS_PAGE_ENDPOINT=https://api.openai.com/v1 \
  run "$SCRATCH/fx/pictures.docx" > ac2.json 2> ac2.err
run "$SCRATCH/fx/pictures.docx" --reverify ac2.json > ac2-rev.json 2> ac2-rev.err
```

**AC-12 — accepted.** Both notes `done`, `converter: mammoth 1.13.0; mdfy-docx 2`.
- The Verifier rebuilt the whole expected body from `escape_block` / `escape_inline`, place by
  place, for the 28 strings in their 17 places, the note definitions, `1\. x`, `## Plan \#` and
  the 16 generated-item paragraphs: equal to the note byte for byte.
- markdown-it-py, `MarkdownIt("commonmark", {"inline_definitions": True}).enable("table")`: the
  token-type sequence (children included; `text`, `text_special`, `softbreak` ignored) equals
  the twin's. The only `html_inline` tokens are the generated `<br>`; all 40 `definition`
  tokens are generated `[^N]` / `[^eN]` labels; no image, fence, code, rule, quote or `em`.
- Backslashes beside generated items: `x\![l](…)`, `x \^[Picture 1]`, `[Picture 1]\(…)`,
  `[Picture 1]\: …`, `[^29]\(…)`, `[^30]\: …`, and the same after `a `.
- No Obsidian marker forms; `50%` unchanged; unescaping gives back every string, alt texts
  included; every table row has 3 unescaped `|`, as the twin; spans contiguous on UTF-8
  boundaries, all 36 placements non-eligible; `## Plan \#` decodes to `Plan #`.
- **Verifier's own hostile DOCX and twin** (standard-library zip, invented text): 40 one-run
  paragraphs including `[[wiki]]`, `![[embed]]`, `$$x$$`, `~~~`, `<div>`, `&amp;`, `***`,
  `^[x]`, `* * *`, `<https://…>`, `[x]: http://…`, `[^1]`, `> [!note]`, an author-typed
  U+FFFC, `#tag` after a no-break space and `a ##`; headings `Plan ##`, `#`, `C #`, `x # `,
  `[[h]]`; a link or picture followed by `:` or `(`; `[` / `]` around a link and a picture; a
  bold `#` before a plain `tag`. `done`; token types equal to the twin's (204 each: paragraphs,
  links, headings, hard breaks, two strong pairs); no Obsidian marker; every line unescapes to
  its source; headings decode to `Plan ##`, `#`, `C #`, `x #`, `[[h]]`. Context crosses runs
  (bold `#` + `tag` gives `\#tag`).

**AC-1 — accepted.** Body equal to `structure.expected.md` (1,021 bytes); the fixture line
`Stars * and <b>bold</b> &copy; $x$ ==x== %%x%% tag #tag end.` is written as
`Stars \* and \<b>bold\</b> \&copy; \$x\$ \=\=x\=\= \%\%x\%\% tag \#tag end.`, equal to
`escape_block` of the line; census and `docx_properties` equal the expected JSON; author and
editor 0 times; Markdown SHA-256 `1bb4dc3a…0187` in both processes; `FIELDS_UNWRAPPED fields=1`,
`NOTE_RENDERED markdown_bytes=1834 spans=1`.

**AC-2 — accepted** (real `gpt-6.1-terra`, first attempt). 3 × `PAGE_MODEL_STARTED mode=mixed`
(PNG, JPEG, SVG fallback); listener 0 connections; icon `picture_decorative`, EMF
`picture_unsupported`; `pictures_remote 2`, `pictures_missing 1`. The model quoted `<!-- x`
mid-line; it is placed as `\<!-- x`. No `html_*` or `heading_open` token starts on a line inside
a reading range; each reading equals `escape_block(provenance.visual_answers[N])`; picture 3 and
every later block follow the JPEG's reading. `--reverify` with the saved JSON: `done`,
`READINGS_REPLACED readings=3`, `REVERIFIED`, Markdown and spans equal byte for byte; an answer
with `\n# h` appended → `docx_note_invalid check=note`. The module test with a stub answer holding
every AC-12 string passes.

**SPEC-014's two shared rules — accepted.** `markdown_escape.py` differs from the previous
version only by the two stated alternatives, `(?<![^\s])#(?=[^\s#]|#*[ \t]*$)` and
`[!^](?=￼)|(?<=￼)[(:]`. `tests/test_markdown_escape.py` holds every listed case, the
extended map list and random alphabet, and the memory test. The Verifier's own check: 6,000
random texts with U+FFFC, `!`, `^`, `(`, `:`, `#`, white space and no-break space, both functions,
chunks of 1, 3 and 8 against unchunked: 0 differences in text or map. The PPTX, XLSX and images
copies still carry the earlier file and take this one unchanged.

**Logs.** Success from stderr alone (AC-2 run): see the reading-run reconstruction in "Stage A2".
Refusal (`refuse-12-ill-formed.docx`): source read and verified, route `docx`, archive 3 entries,
last boundary `PACKAGE_INSPECTED`, then `FAILED stage=inspect reason=docx_malformed
error_class=ExpatError check=xml`, `FINISHED outcome=failed`; JSON agrees, exit 1. 0 occurrences
in any stderr of readings, body words, alt texts, the hostile strings, hosts, the model name,
key material or paths.

**Auxiliary.** `uv run --locked pytest`: 571 passed, 1 skipped.
`python3 methodology/gm.py check .`: errors only for records this copy does not hold and for test
files not named in MAP.md "Parts" (MAP.md is not changed in stage A; two of them,
`tests/docx_escaping_support.py` and `tests/test_docx_escaping.py`, are new).

Observation, not blocking: the fixture's "numbered item's continuation paragraph" place is a
second line of the item after a hard break, not a separate paragraph; mammoth gives no
continuation paragraph inside a list item.

## Acceptance of the amended criteria, 2026-11-24 (independent Verifier)

AC-12 (amended), AC-13, AC-14 and AC-15 of SPEC-015, on the combined code at commit `0d8a6e2`. The Verifier wrote its own drivers and read nothing from the Implementer's reports before forming its reading of each criterion. `SCRATCH` is an empty scratch directory.

### Replay

```
uv run --locked python scenarios/docx_fixtures.py "$SCRATCH/fx"
# every fixture, with time and peak memory:
/usr/bin/time -l uv run --locked python scenarios/read_host_docx.py "$SCRATCH/fx/NAME.docx" SHA256 > out.json 2> out.err
# the real page model, on the pictures fixture (key and model name from the environment, never printed):
MEMORY_OS_PAGE_MODEL=<model> MEMORY_OS_PAGE_ENDPOINT=<https endpoint of the provider> read_host_docx.py "$SCRATCH/fx/pictures.docx" SHA256
read_host_docx.py "$SCRATCH/fx/pictures.docx" SHA256 --reverify out.json
uv run --locked pytest -q
```

The Verifier's own checks: `escaping.docx` against its twin parsed with `MarkdownIt("commonmark", {"inline_definitions": True}).enable("table")`; the hostile-place table written from the shared `escape_block` and `escape_inline` as an oracle, plus independent property checks (Obsidian markers, pipe counts, spans); a renderer driver on mammoth-shaped HTML for AC-15's exact bodies; a counter on `zipfile.ZipExtFile.read` for the picture-part reads; a DOCX of its own (below); a stub page role answering with CR and CR LF, indented and block-marker lines.

### Observed

- **AC-12 (amended) — met.** Both outcomes `done`, `converter: mammoth 1.13.0; mdfy-docx 2`. The token-type sequence of the hostile note equals the twin's (2,810 types each). All 28 strings, in every place of the table in "Escaping" (paragraph, line after a hard break, heading, bullet, nested item, numbered item's second line, three table-cell places, cell list item, footnote, endnote, text box, field result, link text, bold run alone, alt text), render as `escape_block` or `escape_inline` of the string, byte for byte: 0 missing of 308 expected lines. Every line before a generated item (`x\![l](…)`, `x \^[Picture 1]`) and after one (`[Picture 1]\(http://example.invalid)`, `[^29]\: http://example.invalid`) carries its backslash. No unescaped `%%`, `==`, tag or block id anywhere. `1\. x` for the three-run paragraph; `## Plan \#`. Every table row has 3 unescaped pipes in both documents. Spans are contiguous to the last body byte (9,494), on UTF-8 boundaries, and all 36 placements lie inside non-eligible spans. The 36 links (18 hostile and valid targets, in a paragraph and in a cell) each parse to one `link_open` whose destination equals the hand-written encoding, byte for byte; no destination holds `%%`, `==`, `\`, `|` or a backtick; their token types equal the twin's.
- **AC-13 — met.** `/usr/bin/time -l`, wall time and peak memory: fixture 1 `docx_xml_limit check=table stage=render`, 0.80 s, 95 MB; 2 `done`, 0.28 s, 75 MB, 1,000 columns and 1,000 rows with the text in the first slot; 3 refused, 0.28 s, 61 MB; 4 refused, 0.37 s, 66 MB; 5 `done`, 0.34 s, 76 MB, 1,001 columns and 999 rows, `b` in column 1,001 of each later row; 6 `done`, 2.17 s, 294 MB, one picture with 10,000 placements, and the part was read from the archive exactly once (20,971,604 bytes in one `read`); 7 `docx_xml_limit check=pictures stage=inspect`, 0.27 s, with `CENSUS_COUNTED` before it and no `FIELDS_UNWRAPPED`; 8 `markdown_limit stage=render`, 2.58 s, 191 MB, no `NATIVE_LAYER_RENDERED` before the `FAILED` line; 9 `done`, 2.91 s, 293 MB, no picture and no placement (before the amendment: 32 s). AC-1's body equals `structure.expected.md` (974 bytes). AC-6's fixture 5 (24 MiB worst case): `done`, 12.1 s, 936 MB, within 60 s and 1.5 GB.
- **AC-14 — met.** Run 1: `PICTURE_FOUND … media_type=image/svg+xml`, outcome `done`, unread `model_not_configured`. Run 3: `image/png`, then `other`, `other`, in the trace and in `pictures[].media_type`. The vocabulary file has the form and sample as stated, `picture_budget` is in `trace_only_reasons` only. Run 2 through the command line ends with picture 65 `model_not_configured` (no page role); the `picture_budget` path is the module test `test_the_sixty_fifth_picture_is_unread_picture_budget…`, which passes. Mutation in a scratch copy: renaming the reason `picture_budget` and adding an unlisted key to `PICTURE_FOUND` makes `test_the_static_scan_finds_only_listed_trace_keys` and `…_reasons` fail, so the extended scan sees DOCX's calls.
- **AC-15 — met.** Renderer on mammoth-shaped HTML, exact bodies: `[one two](https://e.invalid/) after`; `[a \#tag](…)` (also in a heading and in a cell); footnote collision body `a[^1]`, `[^1]: n1[^2]`, `[^2]: n3`, `[^3]: unref`; worklist order `x[^1]`, `[^1]: n2`, `[^2]: n1[^3]`, `[^3]: n3`; definition with paragraph, two-item list and one-row table, and a definition of a list only; `1. x` / `   - p` / `2. y`; `- p` / `- y`; `- a` / `- b`; `- a` / `  - b`. Field fixtures: `Before` / `After` (last child) and `Before tail` / `After` (middle), both `done`. Footnote fixture through the reader: `a[^1]` and `[^1]: n1[^2]`. The module tests for the single assembly pass.
- **Real page model (`gpt-6.1-terra`), the pictures fixture, first attempt, 18 s.** 3 requests (PNG, JPEG, SVG fallback), icon `picture_decorative`, EMF `picture_unsupported`, `pictures_remote 2`, `pictures_missing 1`. The chart reading holds the number 4172; `--reverify` gives `done`. The JPEG reading placed `\<!-- x` and `# h` inert.
- **Hostile model answer (stub page role, no network).** An answer holding CR, CR LF, `# `, `> `, an indented `- `, `1. `, a line `**End of picture 1**`, `<!-- x`, `---`, `%%c%%`, `^id`, `[[w]]`, a fence and `#tag`: the note has no CR byte; every line is escaped; no heading, quote, list, rule, fence or HTML token appears; the blocks after the reading (`Between pictures`) are present; `--reverify` gives `done`.
- **Own hostile DOCX** (18 link targets, each in a paragraph, a heading and a cell, plus span and merge tables): `done`, 48 of 48 valid `http`/`https`/`mailto` links parse, each once per place; targets with `%zz`, `100%`, `&amp`, `&amp;b&#0;&#x26;`, tab and newline, non-ASCII, `))((]]`, quotes, `%%==`, a 5,000-character path, an IPv6 host and a final `]` are encoded or kept as the four steps say; `javascript:` and a target with a leading space leave the text only. `gridSpan` 0, -3, `+2` and 1,001, a `vMerge` continuation with nothing above, a nested table, an empty table and a 3-wide vertical merge render without error.

### Findings

- **Spec text, not blocking.** A non-integer `w:gridSpan` (`abc`, `1.5`, empty, `1e3`) makes mammoth raise `ValueError`, so the conversion ends `docx_malformed` check `reader`; the rule "a span that is not a whole number counts as 1" is reachable only for numbers out of range. The refusal is stable and bounded.
- **Spec text, not blocking.** AC-15 says the footnote fixture holds the collision case and gives the three definitions. Through the real reader, mammoth drops the notes the body does not reference, so the body is `a[^1]` and `[^1]: n1[^2]`, and `[^2]` has no definition (the fixture's own constant says so). Real Word cannot put a footnote reference inside a note; the collision is tested on mammoth-shaped HTML, which is a fair test of the renderer. The criterion's wording should say the reader run shows the shorter body.
- **Observation.** A raw U+2028 or U+FFFC in a link target is written as it is (the four steps list ASCII controls only). markdown-it reads the link; Obsidian was not run.

### Verdict

AC-12 (amended), AC-13, AC-14 and AC-15 are met. `uv run --locked pytest -q`: 2,328 passed, 2 skipped.

### Language of picture readings, checked 2026-11-24 (independent Verifier)

A Russian DOCX (paragraphs of more than 120 letters) with one wordless figure, `read_host_docx.py` with the real page model, two runs and two layouts: `PAGE_MODEL_STARTED picture=1 mode=mixed language=none`, and the readings are in English. `docx.py` passes no language code to the shared picture input, and this specification has no rule for one; SPEC-014 AC-14's DOCX-reader half therefore does not hold. See the finding in SPEC-014's record.


### Acceptance of AC-16 (SPEC-015), 2026-11-24, independent Verifier

DOCX. Reading formed from the specification before the diff: one code from the document's own eligible text, never from
code-written words, link targets, alt text or readings; sent as `hint or visual_language`; computed once per conversion
and only when a picture reaches the reader; no hint and no setting leaves the request byte-identical.

### Replay

```
uv run --locked python scenarios/docx_fixtures.py "$SCRATCH/fx"
# the fixtures of the criterion: lang-1-russian, lang-2-english, lang-3-short, ...
# a recording loopback endpoint on PORT keeps each raw request body; it answers 503 (no model) or forwards to the provider
MEMORY_OS_PAGE_MODEL=stub MEMORY_OS_PAGE_ENDPOINT=http://127.0.0.1:PORT/v1 \
  uv run --locked python -B scenarios/read_host_docx.py "$SCRATCH/fx/lang-3-short.docx" SHA256    # trace: language=none
MEMORY_OS_PAGE_MODEL=gpt-6.1-terra MEMORY_OS_PAGE_ENDPOINT=<https endpoint of the provider, or the loopback forwarder> \
  uv run --locked python -B scenarios/read_host_docx.py "$SCRATCH/fx/lang-1-russian.docx" SHA256  > out.json 2> out.err
uv run --locked python -B scenarios/read_host_docx.py "$SCRATCH/fx/lang-1-russian.docx" SHA256  --reverify out.json
MEMORY_OS_VISUAL_LANGUAGE=kk ...   # fixture 3: language=kk; fixture 1: still ru
uv run --locked pytest -q
```
The same commands ran on a scratch copy of the code before the amendment (the base) for the byte comparisons. The
provider key came from the environment and was never printed or written.

### Observed

- **Stub endpoint, `language` in `PAGE_MODEL_STARTED`.** Fixture 1 `ru`, 2 `en`, 3 none (`language=none`) and `kk` with
  `MEMORY_OS_VISUAL_LANGUAGE=kk`; fixture 1 with the setting `kk` stays `ru` (the hint wins); fixture 4 (links and
  labels) `ru`, fixture 5 (table cells) `ru`, fixture 6 two requests both `ru`. `language_hint` was called once on
  fixtures 1 to 6 and 0 times on fixture 7 and with no page role.
- **Real page model `gpt-6.1-terra`**, fixtures 1 and 2 twice each, no `model_unreachable`: fixture 1 readings 308 and 286
  Cyrillic letters, 0 Latin (the letters a-h, S, K, V aside); fixture 2 readings 0 Cyrillic, 189 and 134 Latin. Fixture 6:
  both readings Russian. Each `--reverify`: same note, spans and provenance, and the request count of the endpoint did not
  change (13 before, 13 after, over all six formats' reverifications).
- **Own invented documents.** Russian prose (324 Cyrillic letters, `ru` by `language_hint`) with five link targets on the
  host `example.invalid`, Russian link text, a one-cell table that holds a paragraph and the wordless figure, one more
  paragraph: `language=ru`, the reading has 412 Cyrillic letters. The same in English: `language=en`, 0 Cyrillic. A
  Kazakh text in Cyrillic (362 letters, `language_hint` gives `kk`): `language=kk`, the reading is in Kazakh (317 Cyrillic).
- **Left out, by a probe of `hint_text`.** A document with a heading, list-like paragraphs, links, a table with two-paragraph
  cells, a hard line break in a cell, a footnote and a text box, all Russian: the hint text holds 0 Latin letters (no link
  target, no `<br>`, no `[^1]`, no alt text, no `Picture`). A 17,000-character Russian text followed by English: the text is
  cut at 16,000 characters with 0 Latin letters, so the code is `ru`.
- **Byte identity against the base.** Fixture 3's request body (17,597 bytes) is identical to the base's. Notes, spans and
  provenance of 111 fixtures (all three kinds, fixture 7 and the AC-1 fixtures among them) with no page role are equal to
  the base's, and no trace holds a `PAGE_MODEL_*` line.
- `uv run --locked pytest -q`: 2,373 passed, 2 skipped.

### Verdict

AC-16 met. No defect found.

# A long text's note carries its parts in the header and a Contents tree

Task T-097, specification SPEC-076 (decision DEC-078). Run on 2026-12-03 by an independent Verifier on the uncommitted
change (SPEC-076 over the accepted, uncommitted SPEC-073 change over `fbc04d2`). Model-free: no model was called; the
describe step was driven by the module's scripted answers. Invented data only: the module's seeded notes, the
Verifier's own invented orchard log, invented decks. Evidence (notes, mutations, scripts, logs, screenshots) is kept
outside the repository, beside the stand. No key, key path, machine path or note text is recorded here.

## Procedure (repeatable)

1. **Independent checker.** The Verifier's own script (it does not import the module's reader): the header parsed by
   PyYAML `safe_load` and by the host's YAML 1.2 parser (`yaml` 2.8 with the host's options) and compared; header key
   order; part ids, part keys and their order, value form; topic `part` right after `id` exactly when `parts` is
   present; membership (non-decreasing, starts at `p1`, steps of one, ends at the last part); each part's anchors
   re-derived as the first and last fragment of its topics; no overlap; the Contents tree re-derived from the header
   (part rows unindented with the part's anchors, topic rows indented under their part, titles unescaped and compared);
   every link active; the index's guide records in `b t p k o` order, one part record per part with kind null, fields
   `title` and `summary` exactly as the header, every bound span inside the part's fragments; no `summary` field in any
   other record.
2. **Notes written by the writer** (`publish_text`, then `enrich_note`): the two committed small goldens; the module's
   seeded long note (600 topics, 65 parts) in PPTX and text kinds; the Verifier's own long text (700 fragments, 553
   topics, 58 parts, 111 topics citing two fragments, 36 fragments cited by no topic between parts, 10 parts without a
   summary, a one-fragment part, every ninth part with separate title and summary evidence, one part carrying a span of
   its neighbour); a 2,048-topic note (128 parts) and a 2,049-topic one; a small 12-topic note for the refusals.
3. **Door route.** The module's describe step (`door_steps.describe`) with the module's scripted model answers; the
   fields synthesis returns are given two parts (as the long route will), once with a neighbour's span in part two,
   once with malformed parts, once with 2,049 chapters.
4. **Hand mutations.** 39 edits of the small text golden (and one of the long note) covering every malformation
   AC-4 lists, re-encoding the index records as the writer does; 12 tree mutations of PPTX parts notes for the panel.
5. **Readers.** The module's compact reader, search's `cut_note`, the host's `verifyNote` (called directly on the
   Verifier's notes), the web panel's `noteContents` (called directly), all on the notes above.
6. **AC-2 comparison.** The module tests re-run with the baseline's capture plugin; fact cases and search's cut
   re-run; the baseline's comparison script run against the new record. The web panel's results on the 60 earlier
   notes and the 34 new version-6 notes of the T-089 re-acceptance compared byte for byte with its record.
7. **Real browser.** The new build (`pnpm build`) served by the stand's server from the launch configuration; the
   Note panel of the stand's PPTX item, with the page's note response substituted in the page by the 600-topic PPTX
   parts note (the note's bytes were served beside the build output for the run and removed after; the store was not
   touched); then by the same note with one topic row unindented.
8. **Static.** Module, search, web and server tests; `pnpm check`.

## Result

| AC | Observed | Result |
|---|---|---|
| 1 | All notes pass the independent checker and the module reader; both parsers read every header alike. Module long note: `p1…p65`, `t1…t600`, 665 Contents rows (600 indented), 7 one-fragment parts, 9 without summary (their records bind `title` only), 228 part spans all inside their parts, title and summary bound to the same spans where only `evidence` was given (56 parts). Own long text: 58 parts, 553 topics, 198 part spans inside, separate bindings distinct; the neighbour's span dropped, the note published. `NOTE_HEADER_WRITTEN family=compact version=6 topics=600 parts=65 part_spans_dropped=0`; own text `topics=553 parts=58 part_spans_dropped=1`; small golden `topics=9 parts=3`. Through the describe step: `parts=2 part_spans_dropped=1` with the neighbour's span, `0` without it, `parts=0 part_spans_dropped=0` without parts. 2,048 topics published (128 parts, read by the reader) | accepted |
| 2 | Baseline comparison: 81 notes, 87 `publish_text` results, 2 fact-case notes and search's cut of 124 notes equal, except the `sha256:` source line of two EPUB notes whose invented zip is built at run time (three runs, three values; nothing else differs). Request pins and the 51 earlier-note results equal (tests pass; both fixtures unchanged since before the baseline). `CUT_VERSION` 4, `store.py` unchanged. The web panel gives byte-identical results on the 60 earlier notes and the 34 version-6 notes of the T-089 re-acceptance | accepted |
| 3 | 28 malformed inputs to `publish_text` (not a list, empty, not a mapping, skipped, overlapping, backwards, reordered, short and past-the-end positions, no chapters, overlapping fragment ranges, evidence not resolving, not a list or wholly outside, title or summary evidence wholly outside, title missing, empty, blank, not a string or with a control character, summary empty, null or not a string): each `SectionMapError` `section_map_invalid`, no note. 2,049 topics: `section_map_limit`. Through the describe step: `DESCRIPTION_FAILED reason=section_map_invalid` (three cases) and `reason=section_map_limit`, no `NOTE_HEADER_WRITTEN` | accepted |
| 4 | Both small goldens, both long notes and the Verifier's notes accepted; the result holds `parts` equal to the header, one part entry per part right after the topics, kind None, indent False, `links` the part's range, `part` on every topic entry. 39 mutations (header 21, Contents 9, index 10, string-ordered anchors on the long note): 39 refused by the reader with a stable reason, 0 accepted; the independent checker refuses all 39 too | accepted |
| 5 | Search: one `contents` card per part (3, 3, 65, 65, 58, 3), text `title · summary` or the title alone (1, 1, 9, 9, 10, 1 parts), the card's unit inside its part, every topic-cited fragment unit's context holds its part's title (600 of 600 for the long note, 664 of 664 for the own text); topic cards unchanged in number; four mutations cut by headings with the refusal named (`valueerror`). Host: `verifyNote` accepts the long text note (and the own long and small texts, the 2,048-topic note and the PPTX notes) with bytes equal; the server's test on the long note runs and passes | accepted |
| 6 | Panel function: 9, 9 and 600 controls on the small, a 10-slide and the long PPTX parts notes, none for part rows, each control's text `"  - {title}"`, every control citing exactly its topic's source line; 0 controls for the text golden, the own text notes and the long text note (no `summary_method`); 12 tree mutations (unindented topic under a part, indented row without parts, topic row before the first part, three links, a last part with no topic, `p2` before `p1`, overlapping ranges, a topic outside its part, backwards links, a link past the fragments, an indented part row, an unindented topic in the long note): 0 controls each, no error. Real browser: the 600-topic PPTX parts note shows 600 controls, 65 part rows as plain text with their topics indented under them; clicks on topic 1 (part 1), topic 284 (part 33) and topic 600 (part 65) each focus the cited slide line; the malformed long note shows as plain text with 0 controls; no console entry | accepted |

## Observations (not deviations)

- `part_spans_dropped` reaches the event as an attribute of the dict `publish_text` returns. On the real describe step
  the count is the true one (1 with a neighbour's span, checked above). Any later copy of that dict before the event
  would read 0 silently; no module test drives the event through the describe step (the module's tests call the event
  function directly).
- The count is of distinct spans per part: one neighbour span cited by both title and summary evidence counts 1, two
  distinct ones count 2.
- Search names a parts-note refusal by the exception class (`valueerror`), as for the other compact refusals.
- The speech version-5 reader refuses `parts` that is not a list and accepts `parts: []`, as the specification words it.
- The server's and search's long-note tests return or skip without `uv`; here both ran.

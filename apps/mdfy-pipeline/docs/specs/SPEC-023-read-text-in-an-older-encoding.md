---
id: SPEC-023
title: Read a TXT or Markdown file in an older encoding instead of refusing it, by one decoding rule shared with CSV
roadmap: R-03
status: ready
created: 2026-11-24
updated: 2026-11-24
---

Task: T-034. Owner's decisions: [Q-047](../archive/OWNER.md) (2026-11-24, «Да, научить»; the requirements below were relayed to him and confirmed, «Yes, I confirm»), [Q-038](../archive/OWNER.md) (2026-11-24, «Читать как 1251»: a text that reads plausibly both ways is read as Windows-1251 and the header says the encoding was guessed) and [Q-039](../archive/OWNER.md) (2026-11-24, «Да, одно правило»: CSV uses the same decoding function as text, and accepted CSV notes stay unchanged). What started it: a 47,535-byte `.txt` of the owner's holding one byte `A9` was refused `invalid_text_encoding`. Builds on [SPEC-007](SPEC-007-watched-text-and-markdown.md) (text route, normalization, reasons), [SPEC-009](SPEC-009-compact-source-linked-markdown.md) (compact note, evidence ranges) and [SPEC-019](SPEC-019-read-xlsx-and-csv-into-addressed-sheet-tables.md) ("CSV, Admission and decoding"). Paths are relative to the repository root; `MOD` is `apps/mdfy-pipeline`, `SRV` is `apps/server/src`. All fixtures are invented; no owner file is read.

The coordinator's product concern of 2026-11-24 (not the owner's word) is answered here: a Western-European text must not turn silently into Cyrillic where the bytes can tell, and the note must say whether an encoding was declared, inferred or guessed. Both guards are specified below ("Choosing between Windows-1251 and Windows-1252", "The note"). Where the bytes cannot tell, the owner chose reading as Windows-1251 with the guess shown (Q-038) over refusing.

## What we build

A `.txt` or `.md` file that is not valid UTF-8 is read, not refused: UTF-16 with a byte-order mark, or a single-byte Windows encoding — Windows-1251 (Cyrillic) or Windows-1252 (Western European) — chosen by a stated rule from the bytes alone. When both Windows readings are plausible, the text is read as Windows-1251 and marked guessed. The note's body is the decoded text in UTF-8, normalized as SPEC-007 says; the note's header names the source encoding and how it was established. The source file is never changed. A text that reads plausibly in neither Windows encoding, or whose bytes are not text in any encoding read here, is refused with `invalid_text_encoding`, a readable phrase and a trace `check=` that says why. CSV uses the same decoding function, so a CSV and a text of the same bytes are decoded the same way.

What the owner gets for his file: its only non-ASCII byte `A9` means `©` in both Windows encodings, so it is read, the body holds `©`, and the header says `source_encoding: windows-1251` with `source_encoding_basis: identical` (both readings give the same text).

### The code as read on 2026-11-24

- `MOD/src/memory_os/converters/text.py` `normalize_text` (`:110-122`): binary signatures (after an optional UTF-8 byte-order mark) → `raw.decode("utf-8-sig")`, any error → `invalid_text_encoding` → C0/C1 controls other than TAB, LF, CR, or structured input → `unsupported_format` → empty → `empty_source` → CRLF and CR folded to LF. `convert_text` renders the note with `converter: utf8`.
- `MOD/src/memory_os/converters/csv_table.py` `legacy_setting` and `decode` (`:56-100`) implement SPEC-019's rows 3–6: UTF-32 mark refused, UTF-16 mark decoded, NUL → `csv_not_text`, UTF-8 mark, strict UTF-8, then Windows-1251 under `MEMORY_OS_CSV_LEGACY_ENCODING` (unset or `windows-1251` on, `none` off, anything else `csv_setting_invalid`, read before decoding); the byte `98`, undefined in Windows-1251, gives `csv_encoding_unsupported`. Control characters are then removed and counted. The header always carries `source_encoding`; the trace `CSV_DECODED encoding=…`.
- `MOD/src/memory_os/reader.py` (`:157-170`) emits `TEXT_NORMALIZED raw_bytes body_bytes local_bytes frontmatter_unclosed`; its `FAILED` carries no `check`.
- Description re-derives the base note from the source and requires it to be equal (`door_steps._verified_text_body`, `:186-193`; otherwise `section_map_invalid`); a source that no longer converts fails the description with the reader's reason (`door_steps.py:248-254`). Promotion of an `unknown` item to `text` runs the same `convert_text` (`door_source.py:188-192`).
- Evidence ranges of text notes (SPEC-007, SPEC-009) are half-open UTF-8 byte offsets in the *unmarked normalized body*, not in the source; for a UTF-8 source with CR LF or a byte-order mark they already differ from source offsets today.
- The host reads the text note header with `Schema.Struct({kind: "text", media_type: "text/plain", sha256, size_bytes, converter: Literal("utf8"), enriched_by?})` (`SRV/PipelineResult.ts:109-112`). Keys outside the struct are not rejected: enriched text notes already carry `section_map_version`, `topic` and others and pass. The host relays trace key `encoding` only with values matching `utf-8|utf-8-bom|utf-16-le|utf-16-be|windows-1251` (`SRV/PipelineProcess.ts:91`); a counter key must be in `counters` (`:43`), and also in `nullableCounters` (`:96`) to take `-`; a line with an unknown key or value is dropped whole (SPEC-021). The host passes its whole environment to the module, so a module setting needs no host change.
- No table of readable phrases covers the text kind; SPEC-022's "Result reasons for the status screen" covers the five newer kinds.

### Choices

**How the single-byte encoding is chosen.**
1. Windows-1251 only, as CSV does today. Cheapest; a French or German file becomes Cyrillic silently (`café` → `cafй`). Rejected: a silently wrong text is worse than a refusal where the bytes can tell.
2. **Windows-1251 or Windows-1252 by a stated rule on the shape of the words (chosen).** Deterministic, no dependency, explainable in the trace by four counts and a veto; reads a text plausible both ways as Windows-1251, marked guessed (Q-038), and refuses one plausible neither way.
3. A detection library (e.g. charset-normalizer). New dependency, results change with its versions and are not explained by a rule a test can state; still guesses on short texts.

Why neither a letter-class share nor `language.py` settles it: every byte `C0`–`FF` is a letter in both readings (Cyrillic in 1251, Latin with a diacritic in 1252), so the share of letters, or of letters of one script, is the same 100 % in each reading and says only which script each reading has. What differs is where the letters stand: a Western text puts its accented letters inside words of ASCII letters (`café`), a Cyrillic text makes whole words of them (`Привет`). `language.py` needs at least 200 letters, names only `ru`, `kk` and `en`, and answers nothing otherwise, so it cannot name French or German and leaves short texts unnamed.

**Where evidence offsets point.**
1. **Into the normalized UTF-8 body, as today (chosen),** with a stated rule that maps a body range back to exact source bytes, given the source and the header's `source_encoding`. Nothing in the note format changes; UTF-8 notes stay byte-identical.
2. Into the source bytes. Breaks the version 3 and 4 wire format, every reader and the host checks.
3. An offset map stored in the note. Grows every note with data that is derivable from the source.

**Outcome classes stay split, deliberately.** The text route's decoding refusal `invalid_text_encoding` is a `failed` outcome (SPEC-007, since T-008); CSV's `csv_encoding_unsupported` is `unsupported` (SPEC-019). The shared function returns a refusal kind and each route maps it to its own reason and outcome. Unifying them would change the host-visible outcome of refusals that exist today in one of the two routes, which the host's results, the status screen and the recorded scenarios already show, and give the user nothing: the readable phrase, the same for both, is what the user reads.

## The decoding rule

One module, `MOD/src/memory_os/converters/text_decoding.py`, used by the text converter and by the CSV converter:

```python
class Decoded(NamedTuple):
    text: str        # the decoded text, byte-order mark removed, line ends as in the source
    encoding: str    # utf-8 | utf-8-bom | utf-16-le | utf-16-be | windows-1251 | windows-1252
    basis: str       # valid_utf8 | byte_order_mark | identical | letters | guessed | setting
    weighed: Weighing | None   # the counts when the Windows rule weighed the two readings

class Weighing(NamedTuple):
    words_1251: int | None; odd_1251: int | None    # None when that reading does not decode
    words_1252: int | None; odd_1252: int | None
    veto_1251: str                                  # none | south_slavic | ukrainian_mix

class DecodeRefusal(ValueError):  # args[0] is the kind: "not_text" or "unsupported"
    check: str                    # one of the checks in the table below
    weighed: Weighing | None

class SettingInvalid(ValueError): ...

def decode_text(data: bytes, environ: Mapping[str, str] | None = None) -> Decoded
```

`decode_text` reads the setting (below) from `environ`, or the process environment, **only when it reaches row 6**: a UTF-8, UTF-16 or byte-order-marked file never reads it, so a bad setting never fails such a file. It does not look at binary signatures, emptiness or control characters: each route keeps its own (text: SPEC-007's signatures, refusal of controls and structured input; CSV: SPEC-019's rows 1, 2 and 7–11). It applies, in order:

| # | Input | Result |
|---|---|---|
| 1 | Starts with `FF FE 00 00` or `00 00 FE FF` (UTF-32 mark) | refused `unsupported`, `check=utf32` |
| 2 | Starts with `FF FE` or `FE FF` (UTF-16 mark): the rest decoded strictly as UTF-16LE or UTF-16BE (an odd byte count or a lone surrogate fails) | `utf-16-le` / `utf-16-be`, basis `byte_order_mark`; on failure refused `unsupported`, `check=bom_invalid` |
| 3 | Otherwise a NUL byte anywhere | refused `not_text`, `check=nul` |
| 4 | Starts with `EF BB BF`: the rest decoded strictly as UTF-8 | `utf-8-bom`, basis `byte_order_mark`; on failure refused `unsupported`, `check=bom_invalid` |
| 5 | Decoded strictly as UTF-8 | `utf-8`, basis `valid_utf8` |
| 6 | The setting is read; an invalid setting raises `SettingInvalid`; mode `none` | refused `unsupported`, `check=legacy_off` |
| 7 | Mode `windows-1251` or `windows-1252`: decoded strictly with Python's `cp1251` or `cp1252` | that encoding, basis `setting`; on failure (`98` in 1251; `81`, `8D`, `8F`, `90`, `9D` in 1252) refused `unsupported`, `check=undefined_byte` |
| 8 | Mode `auto`: the rule below | `windows-1251` with basis `identical`, `letters` or `guessed`, or `windows-1252` with basis `letters`; or refused `unsupported`, `check=encoding_unknown` |
| 9 | After any success: the byte-order mark (if any) followed by `text` encoded with the named codec must equal `data` | otherwise refused `unsupported`, `check=round_trip` (not expected: see "Evidence and source bytes") |

A file that is valid UTF-8 never reaches rows 6–8, so every UTF-8 source decodes exactly as before.

### Choosing between Windows-1251 and Windows-1252 (mode `auto`)

The *1251 reading* is `data.decode("cp1251")`, the *1252 reading* `data.decode("cp1252")`; a reading that raises is *out*. No byte is undefined in both, so at least one reading decodes.

1. If both readings decode to the same string (every non-ASCII byte means the same character in both, as `A9` `©`, `AB` `«`, `B0` `°`, `93` `“`, `96` `–`, `85` `…`, `99` `™`): `windows-1251`, basis `identical`. Windows-1251 is named because it is the configured default (Q-026) and because a CSV read this way keeps its present header.
2. Otherwise each reading that decodes is weighed. A *word* is a maximal run of characters matching `[^\W\d_]` (letters; digits and `_` break words). A word is *marked* when it holds a character at or above U+0080; only marked words are counted. A marked word is *odd* when any of these holds:
   - (a) it holds a Cyrillic letter (U+0400–U+04FF) and a Latin letter (ASCII `A`–`Z`, `a`–`z`, or a letter whose Unicode name begins with `LATIN`) — `cafй`, `StraЯe`;
   - (b) it has two or more letters and every one is a non-ASCII Latin letter — `Ïðèâåò`, the 1252 reading of `Привет`;
   - (c) it is one non-ASCII letter other than `і` and `І` (words in Ukrainian and Belarusian), the other reading decodes, and the other reading's character at the same position is not a letter — `Ђ` where the 1252 reading has `€`, `Ј` where it has `£`, `Ѕ` where it has `½`;
   - (d) it has four or more letters and an uppercase letter follows a lowercase letter somewhere in it — the 1251 reading of capitalized KOI8-R or CP866 words (`рТЙЧЕФ`, `ЏаЁўҐв`). Shorter words are exempt so that unit names such as `кВт` and `мВ` stay plausible.

   `words_X` is the number of marked words of reading X and `odd_X` the number of odd ones.
3. The 1251 reading is *vetoed* when it holds anywhere:
   - one of `Ђ Ѓ Ќ Ћ Џ ђ ѓ ќ ћ џ Љ Њ љ њ Ј ј Ѕ ѕ` (`veto_1251=south_slavic`): letters of Serbian and Macedonian, and what Kazakh letters such as `Қ`, `қ`, `Ң`, `ң`, `Һ`, `һ` written in KZ-1048 become in the 1251 reading; or
   - one of `є ї ґ Є Ї Ґ` (letters only Ukrainian uses) together with one of `ы э ъ ё Ы Э Ъ Ё` (letters Ukrainian lacks) (`veto_1251=ukrainian_mix`): what Kazakh `ғ`, `ү`, `ө` written in KZ-1048 become, beside the `ы` Kazakh uses.

   When both hold, `south_slavic` is reported. Otherwise `veto_1251=none`. A vetoed 1251 reading is not plausible, however few odd words it has.
4. A reading is *plausible* when it decodes, is not vetoed, `20 × odd ≤ words` (at most one odd word in twenty), and either it has at least one marked word or the other reading also decodes. (An undefined byte alone is no evidence: a file whose only non-ASCII byte is `98` is undefined in 1251 and a rare `˜` in 1252, and is not told.)
5. Exactly one plausible reading: that encoding, basis `letters`. Both plausible: `windows-1251`, basis `guessed` (the owner's rule, Q-038). Neither: refused, `check=encoding_unknown`.

The rule is a pure function of the bytes. It was measured by two prototypes on invented texts (2026-11-24, module's Python; the Architect's and the Verifier's): Russian and Ukrainian prose in 1251, a Russian table of `15 кВт, 380 В` lines → `windows-1251`, `letters`; French, German, Spanish, Swedish in 1252, English with `€`, `£`, `½`, `×`, `m²` and English with `José`, `Zoë`, `Émile` → `windows-1252`, `letters`; English with `©`, curly quotes and dashes → identical; `Rendez-vous à 5h`, `Questo è vero`, `Bad \xff`, `я`, `и в с` → `windows-1251`, `guessed`; Russian prose in KOI8-R, CP866 and Mac Cyrillic (both with (d) for every word and with (d) for words of four or more letters), Kazakh prose in KZ-1048, a Russian document holding one Kazakh `Қ`, `Ө` or other special letter in KZ-1048, Polish in Windows-1250, Russian prose with one `98` byte, and `a;b\n\x98;1\n` → `encoding_unknown`. 51,200,000 bytes of Russian prose were decided in 13.8 s with a peak of 311 MiB.

The limits of a single fallback pair, stated:
- Only Windows-1251 and Windows-1252 are read. KOI8-R, CP866, Mac Cyrillic, KZ-1048, Windows-1250 and ISO-8859 texts are refused when the rule sees it (most prose), and may be misread when it does not: KOI8-R and Mac Cyrillic text written entirely in lowercase reads as plausible upper-case Cyrillic, marked `letters`.
- A text plausible both ways is read as Windows-1251 and marked `guessed`, even when it was Western: `Rendez-vous à 5h` becomes `Rendez-vous а 5h` (Cyrillic `а`), `Questo è vero` becomes `Questo и vero`, `Ele é bom` becomes `Ele й bom`, `Bad \xff` becomes `Bad я`, `Volume is 10³ litres` becomes `Volume is 10і litres`. These are short texts whose only evidence is one non-ASCII letter standing alone, or `³` against `і`. The header's `guessed` tells a reader and later checks not to trust the letters.
- Kazakh written in KZ-1048 is refused by the veto, except a text whose only Kazakh-specific letters are `ұ` and `Ұ`: they become Belarusian `ў` and `Ў` in the 1251 reading, no rule tells them apart, and the text is read as Windows-1251 (`letters`) with those letters wrong. No exception is made for `ў`. Kazakh whose special letters are only `ғ`, `ү`, `ө` and which holds none of `ы э ъ ё` would also slip through; Kazakh prose holds `ы`.
- Serbian and Macedonian texts in Windows-1251 are refused (`south_slavic` veto); they are not in the owner's material (Russian, Kazakh, English).
- Belarusian text that uses `ў` as a word by itself (`ў горадзе`) is refused: in the 1252 reading that byte is `¢`, so clause (c) marks it odd; no exception is made for `ў`.
- A Cyrillic text that uses mixed-case names of four or more letters (`МосГорТранс`, `КамАЗ`) needs twenty marked words per such word to stay plausible.
- A Windows-1251 text that begins with `яю` or `юя` (`FF FE`, `FE FF`) is read as UTF-16, as in CSV today.
- What later detection would add: further code pages (KOI8-R, CP866, KZ-1048, Windows-1250) chosen by letter statistics or by `language.py` on each reading, and a better answer for the short texts now marked `guessed`. Each would be a new value of `source_encoding` or `source_encoding_basis`, so notes read by this rule stay valid.

### The setting

One setting, `MEMORY_OS_LEGACY_TEXT_ENCODING`, read from the process environment at row 6, whenever a text or CSV conversion or re-derivation reaches it: unset or `auto` → mode `auto`; `windows-1251`, `windows-1252`, `none` → that mode.

The CSV name keeps working as an alias: when the new name is unset, `MEMORY_OS_CSV_LEGACY_ENCODING` is read with exactly its SPEC-019 meanings — `windows-1251` → mode `windows-1251` (Windows-1251 only, `98` refused, as today) and `none` → mode `none`. When both are set and name different modes, or either holds any other value, the setting is invalid: a text conversion fails with the new reason `text_setting_invalid`, a CSV conversion with `csv_setting_invalid` as before. The alias applies to text as well, since there is one setting.

Two consequences for CSV. The default changes from "Windows-1251 only" to `auto` (Q-039): every CSV that SPEC-019's fixtures read as Windows-1251 is still read so, as `letters` or `guessed` (AC-8); a Western-European CSV that was read as Cyrillic is now read as Windows-1252; a CSV whose 1251 reading is vetoed or not plausible while the 1252 reading is not plausible either is refused where it was read. And an invalid setting now fails a CSV only when the file reaches row 6: a UTF-8 CSV is read under `koi8`, where SPEC-019 refused it before decoding (its own test, `test_an_unknown_legacy_setting_fails_before_decoding`, uses a Windows-1251 file and keeps its result).

## The text route

`normalize_text` keeps its order, with the decoding step replaced:

1. binary signatures (unchanged) → `unsupported_format`;
2. `decode_text(raw)`: `not_text` → `unsupported_format`; `unsupported` → `invalid_text_encoding`; `SettingInvalid` → `text_setting_invalid`;
3. controls and structured input (unchanged) → `unsupported_format`; empty (unchanged) → `empty_source`;
4. CRLF and bare CR folded to LF (unchanged; it now applies to the decoded characters of any encoding).

`convert_text` returns `TextConversion` with two more fields, `encoding` and `basis`. `normalize_text(raw) -> str` keeps its signature for its other caller (`scenarios/check_t023_cuts.py`). `invalid_text_encoding` and `text_setting_invalid` are failed outcomes; `unsupported_format` and `empty_source` stay unsupported (see "Outcome classes stay split").

Changes of reason for inputs refused today: invalid UTF-8 that holds a NUL gave `invalid_text_encoding` and now gives `unsupported_format` (row 3 comes before UTF-8). A text with a UTF-16 mark and a non-UTF-8 text with a plausible Windows reading, both refused today, are now read.

### The note

The base note is `render_note(body, sha256, size_bytes, "utf8", kind="text")` as today, with two more header keys **only when the encoding is not `utf-8` or `utf-8-bom`**, after `converter`:

```yaml
source_encoding: windows-1252
source_encoding_basis: letters
```

- `source_encoding`: `utf-16-le`, `utf-16-be`, `windows-1251` or `windows-1252`.
- `source_encoding_basis`: `byte_order_mark` (the file said it), `letters` (the rule chose the only plausible reading), `identical` (both Windows readings are the same text), `guessed` (both readings were plausible and Windows-1251 was taken by the owner's rule, Q-038; the letters may be wrong), `setting` (the configured single codec, not weighed). Only `byte_order_mark` is declared by the file; the other four are inferred, and a reader can see which.
- A UTF-8 source (with or without a mark) gets neither key, so its note is byte-for-byte what it is today. Where needed, `utf-8` and `utf-8-bom` are told apart by the source's first three bytes.
- `converter` stays `utf8`: it names the note's text form and is what the host requires (`Literal("utf8")`). `sha256` and `size_bytes` stay the source's raw digest and size.

The enriched compact note (section map version 4, evidence version 2) keeps the two keys: `_compact_header` writes them on their own lines after the source group, as any other header key. Nothing else in the note format changes: body, markers, fragments, index records and ranges are as SPEC-009 defines them. Re-derivation at description compares the whole note as today, so a change of setting between conversion and description makes the description fail — `section_map_invalid` when the fresh note differs, or the fresh conversion's reason (`invalid_text_encoding`, `text_setting_invalid`) — with the base note kept and no model request.

The text body of a legacy source goes to the text model like any text body; no other recipient is added.

### Evidence and source bytes

Evidence and section ranges keep pointing into the unmarked normalized UTF-8 body. A reader that holds the source bytes (identified by the header's `sha256`) gets back to exact source bytes by this rule:

1. Decode the source with the encoding the header names; with no `source_encoding`, UTF-8, removing `EF BB BF` when the source starts with it. A UTF-16 source drops its two-byte mark.
2. Walk the decoded characters in order. Each *unit* is one character, or a CR followed by LF; its source bytes are the bytes that encode it (1 byte in Windows-1251/1252, 2 or 4 in UTF-16, 1–4 in UTF-8), starting after the mark. Each unit gives the body one character: itself, or LF for CR LF and for a bare CR.
3. A body range `[start, end)` on character boundaries maps to the source range from the first source byte of the unit holding body byte `start` to the end of the unit holding body byte `end − 1`; an empty range at `start` maps to the first byte of that unit, or to the source end.

It is lossless because each codec is a bijection on what it decodes: Windows-1251 on its 255 defined bytes, Windows-1252 on its 251 (both checked over every byte value on 2026-11-24), strict UTF-16 and UTF-8 on valid input. Row 9 enforces it per file. The mapping is implemented once for consumers in `MOD/scenarios/compact_note_reader.py` as `source_range(header, source: bytes, start, end) -> tuple[int, int]`; the acceptance checks compare against an independent implementation in the check itself.

### Trace

- `TEXT_NORMALIZED raw_bytes body_bytes local_bytes frontmatter_unclosed encoding basis` — every text conversion, UTF-8 included (`encoding=utf-8 basis=valid_utf8`); `basis=guessed` for a text read by Q-038.
- `CSV_DECODED encoding bytes characters controls_removed basis`.
- `ENCODING_WEIGHED words_1251 odd_1251 words_1252 odd_1252 veto_1251 ?encoding ?basis` — once, from either route, whenever step 2 of the rule weighed the readings (the two readings differ), before the route's decoded event or `FAILED`; a reading that does not decode has `-` for its two counts; `encoding` and `basis` (`letters` or `guessed`) are present when the text was read, absent when it was refused.
- Text `FAILED stage reason error_class ?check`: `check` is the decoding check when the refusal came from `decode_text` (`utf32`, `bom_invalid`, `nul`, `legacy_off`, `undefined_byte`, `encoding_unknown`, `round_trip`). CSV's `FAILED … ?check` carries the same checks for `csv_encoding_unsupported` and `csv_not_text`.

No trace value holds text, a word, a letter or a byte of the source: only counts, the fixed encoding, basis and veto words, and checks.

Vocabulary (`MOD/tests/fixtures/host_vocabulary.json`): the form `text_encoding` becomes `(?:utf-8|utf-8-bom|utf-16-le|utf-16-be|windows-1251|windows-1252)`; new keys `basis` and `veto_1251` (form `code`) and `words_1251`, `odd_1251`, `words_1252`, `odd_1252` (form `nullable_counter`); new reason `text_setting_invalid`. The host learns the same: `SRV/PipelineProcess.ts` — the `encoding` pattern gains `windows-1252`; `basis` and `veto_1251` join the code keys; the four counts join both `counters` and `nullableCounters` (a number is accepted through the first, `-` through the second); `SRV/PipelineResult.ts` — `text_setting_invalid` joins the service reasons. Until the host has them, it drops the new lines (`RELAY_DROPPED`), so the host step is part of this task.

### Readable reasons

Rows beside SPEC-022's "Result reasons for the status screen" (the Orchestrator adds them there and replaces the `csv_encoding_unsupported` words, so text and CSV say the same):

| Reason | Stage, kinds | Words |
|---|---|---|
| `invalid_text_encoding` | convert, text | The file's text encoding could not be told, or is not one Knowledge OS reads. Saving the file as UTF-8 makes it readable. |
| `csv_encoding_unsupported` | convert, csv | The file's text encoding could not be told, or is not one Knowledge OS reads. Saving the file as UTF-8 makes it readable. |
| `text_setting_invalid` | convert or describe, text | The service's setting for old text encodings is invalid. |

## Acceptance criteria

Fixtures are invented and written by a new `MOD/scenarios/text_encoding_fixtures.py`, each beside its UTF-8 twin (the same text in UTF-8, CR LF where the fixture has CR LF). The reader scenario is a new `MOD/scenarios/read_host_text.py ABSOLUTE_PATH EXPECTED_SHA256`, built like `read_host_sheet.py`: it calls `read_host_text`, prints one JSON object (reason, markdown, spans) and the trace to standard error, and exits 1 on any refusal. "No model" means no text or page role configured.

### AC-1 · A Russian text in Windows-1251 is read as Windows-1251, as `.txt` and as `.md`

- **Verified by:** `read_host_text.py` on `ru-1251.txt` (about 40 lines of invented Russian prose with `ё`, `«»`, `№` and CR LF line ends) and `ru-1251.md` (headings, a list, a fenced block, LF), then the same files through `check_text_acceptance.py`'s service run with no model.
- **Passes when:** exit 0; the header has `source_encoding: windows-1251`, `source_encoding_basis: letters`, `converter: utf8`, `size_bytes` and `sha256` of the raw file; the body equals the body of the UTF-8 twin's note byte for byte; the item ends `convert done`, `describe skipped model_not_configured`.
- **Trace:** `ROUTE_SELECTED kind=text`, `ENCODING_WEIGHED words_1251=… odd_1251=0 words_1252=… odd_1252=… veto_1251=none encoding=windows-1251 basis=letters`, `TEXT_NORMALIZED … encoding=windows-1251 basis=letters`, `FINISHED outcome=success`.

### AC-2 · French and German texts in Windows-1252 are read as Windows-1252, not as Cyrillic

- **Verified by:** `read_host_text.py` on `fr-1252.txt` (invented French prose with `é è à ç ô œ « »`) and `de-1252.md` (invented German with `ä ö ü ß Ä Ö Ü`), and on `en-1252-symbols.txt` (English with `€`, `£`, `½` and no accented letter).
- **Passes when:** each exits 0 with `source_encoding: windows-1252`, `source_encoding_basis: letters`, a body equal to its UTF-8 twin's, and no Cyrillic letter in the body.
- **Trace:** `ENCODING_WEIGHED … odd_1252=0 … encoding=windows-1252 basis=letters`; `TEXT_NORMALIZED … encoding=windows-1252 basis=letters`.

### AC-3 · An English text whose only non-ASCII byte is `A9` reads `©`

- **Verified by:** `read_host_text.py` on `en-a9.txt`, 47,535 bytes of invented English prose with one `A9` byte in a copyright line, LF line ends; and on `en-shared.txt`, English with `A9`, `93`/`94` quotes, `96` dashes and `85`.
- **Passes when:** both exit 0 with `source_encoding: windows-1251` and `source_encoding_basis: identical`; the body of `en-a9.txt` holds exactly one `©` (U+00A9) and equals its UTF-8 twin's; `en-shared.txt` likewise.
- **Trace:** no `ENCODING_WEIGHED`; `TEXT_NORMALIZED raw_bytes=47535 … encoding=windows-1251 basis=identical`.

### AC-4 · A text with a UTF-16 mark is read; UTF-32 and broken UTF-16 are refused

- **Verified by:** `read_host_text.py` on the invented Russian-and-English text of AC-1 in UTF-16LE and UTF-16BE with their marks; on UTF-32LE and UTF-32BE with marks; on UTF-16LE with a mark and an odd byte count; on UTF-16LE with a mark and a lone surrogate; on UTF-16LE without a mark.
- **Passes when:** the two UTF-16 files give `source_encoding: utf-16-le` / `utf-16-be`, `source_encoding_basis: byte_order_mark` and the UTF-8 twin's body; the UTF-32 and the two broken files give `invalid_text_encoding` (`failed`); the file without a mark gives `unsupported_format` (`unsupported`), as today; refusals exit 1 with no Markdown.
- **Trace:** `TEXT_NORMALIZED … encoding=utf-16-le basis=byte_order_mark`; `FAILED stage=normalize reason=invalid_text_encoding check=utf32` (twice) and `check=bom_invalid` (twice); `FAILED … reason=unsupported_format check=nul`.

### AC-5 · A text plausible in neither Windows encoding is refused with a readable reason and no note

- **Verified by:** `read_host_text.py` and the service run of `check_text_acceptance.py` (with its controlled text model, `provider`) on: Russian prose of AC-1 with one `98` byte appended; that prose in KOI8-R, in CP866 and in Mac Cyrillic; invented Kazakh prose in KZ-1048; the Russian prose of AC-1 with one sentence naming `Қызылорда`, encoded in KZ-1048; invented Polish in Windows-1250; a file `a b ` plus the byte `98`.
- **Passes when:** every one gives `invalid_text_encoding` with `check=encoding_unknown`, is `failed`, exits 1, has no note, and the controlled model receives zero requests; the two KZ-1048 files show `veto_1251=south_slavic` or `ukrainian_mix`; the readable words of `invalid_text_encoding` are those of the table above.
- **Trace:** `ENCODING_WEIGHED` with the counts and veto and no `encoding`, then `FAILED stage=normalize reason=invalid_text_encoding error_class=DecodeRefusal check=encoding_unknown`; `FINISHED outcome=failed`.

### AC-6 · The setting chooses the mode; the CSV name still works; a bad value is refused only where it is read

- **Verified by:** `read_host_text.py` and `read_host_sheet.py --kind csv` on `ru-1251.txt`, `fr-1252.txt`, the `98`-only file, a UTF-8 text and the Windows-1251 CSV of SPEC-019 AC-9, under: `MEMORY_OS_LEGACY_TEXT_ENCODING` unset, `auto`, `windows-1251`, `windows-1252`, `none`, `koi8`; `MEMORY_OS_CSV_LEGACY_ENCODING=windows-1251` and `=none` with the new name unset; the new name `auto` with the CSV name `none`; both `none`.
- **Passes when:** unset and `auto` give AC-1/AC-2 results; `windows-1251` reads `fr-1252.txt` as `windows-1251` with `source_encoding_basis: setting` and refuses the `98` file (`undefined_byte`); `windows-1252` reads `ru-1251.txt` as `windows-1252`, basis `setting`; `none` refuses both with `check=legacy_off`; the CSV name alone gives exactly what SPEC-019 gives for it (the Windows-1251 CSV with `source_encoding: windows-1251`, or `csv_encoding_unsupported`); `koi8` and the conflicting pair give `text_setting_invalid` for the non-UTF-8 texts and `csv_setting_invalid` for the CSV, while the UTF-8 text is read as under `auto`; both `none` agree and refuse with `legacy_off`.
- **Trace:** `TEXT_NORMALIZED … basis=setting`; `FAILED … reason=text_setting_invalid` with no `ENCODING_WEIGHED` before it; for the UTF-8 text under `koi8`, `TEXT_NORMALIZED … encoding=utf-8 basis=valid_utf8`.

### AC-7 · UTF-8 text notes are byte-for-byte unchanged

- **Verified by:** before the change, the Implementer records the SHA-256 of the base note and the span list of every text fixture the module already has — `scenarios/text_watch_fixtures.sources()`, the conversions in `check_text_acceptance.py`'s local boundaries (BOM with CR LF, thematic break, inline examples), `check_text_host_versions.py`'s `original` and `changed`, `line_text_fixtures.py` and `semantic_text_fixtures.py` sources, and the fixtures of `tests/test_text_route.py`; after the change, the same conversions through `read_host_text.py` and the test suite.
- **Passes when:** every note SHA-256 and every span list is identical; no UTF-8 note holds `source_encoding`; the refusals of those fixtures keep their reason, except: invalid UTF-8 with a NUL (now `unsupported_format`); the UTF-16 fixture (`tests/test_text_route.py:55`, `check_text_acceptance.py:113`), now read (AC-4); `b"x\xff"` (`tests/test_text_route.py:54`), now read as `windows-1252`, `letters` (`xÿ`: its 1251 reading `xя` is odd by (a)); and `b"Bad \xff"` (`check_text_acceptance.py:112`), now read as `windows-1251`, `guessed` (`Bad я`; AC-13).
- **Trace:** `TEXT_NORMALIZED … encoding=utf-8 basis=valid_utf8` or `encoding=utf-8-bom basis=byte_order_mark`.

### AC-8 · CSV is decoded by the same function and its notes are unchanged

- **Verified by:** `read_host_sheet.py --kind csv` on every CSV fixture of SPEC-019 AC-9, AC-10 and AC-17 (the 12-record variants, the Windows-1251 semicolon twin, the 16 refusal inputs, the AC-17 files) and on `"а;б\n"` and `"а;б\n1;2\n"` in Windows-1251, with the setting unset, comparing each note SHA-256 with the one recorded before the change; then on `fr-1252.csv` (invented, semicolons, French text) and the `98`-only CSV `a;b\n\x98;1\n`; `pytest tests/test_sheet_*.py`.
- **Passes when:** every SPEC-019 note is byte-identical and every refusal keeps its reason (`csv_encoding_unsupported` for the `98` file, now with `check=encoding_unknown`); `"а;б\n"` and `"а;б\n1;2\n"` stay `source_encoding: windows-1251` with unchanged notes (their trace says `basis=guessed`); `fr-1252.csv` gives `source_encoding: windows-1252` and the body of its UTF-8 twin; the CSV header has no new key; `csv_table.py` holds no decoding of its own (it calls `decode_text`), and the text converter calls the same function. The `koi8` run of SPEC-019 AC-10 keeps `csv_setting_invalid` on a file that is not UTF-8.
- **Trace:** `CSV_DECODED encoding=windows-1251 … basis=letters` for the Windows-1251 twin and `basis=guessed` for `"а;б\n"`; `ENCODING_WEIGHED` before each; `FAILED … reason=csv_encoding_unsupported check=encoding_unknown`.

### AC-9 · Every evidence range leads to the exact source bytes

- **Verified by:** for `ru-1251.txt` (CR LF), `fr-1252.txt`, the UTF-16LE file of AC-4, the UTF-8 BOM + CR LF fixture of `check_text_acceptance.py` and `en-a9.txt`: (1) on the base note, for every character boundary `i` of the body, `source_range` gives an offset whose source prefix, decoded with the named codec and line-folded, equals the body's first `i` bytes; (2) the same files described through the service with the controlled text model of `check_text_acceptance.py`, read with `compact_note_reader.read_note`, and every span of the index mapped with `source_range`; (3) the check's own implementation of the mapping compared with `source_range` on all of these.
- **Passes when:** (1) holds at every boundary; for every span, the mapped source bytes decoded with the named codec and line-folded equal the span's body bytes, and the two implementations agree on every range; for each file, mark + decoded text re-encoded equals the source bytes; the enriched notes keep `source_encoding` and `source_encoding_basis`, `section_map_version: 4`, `evidence_version: 2`, and pass `read_note`.
- **Trace:** `PROVENANCE_VERIFIED`, `RESULT_COMMITTED step=describe outcome=done` for the described files.

### AC-10 · Through the watched folder, legacy texts are read, refused texts are shown, and the host keeps every line

- **Verified by:** `scenarios/check_text_host_versions.py`, extended, with the controlled text model of `check_text_acceptance.py` (`provider`) configured as the text role. Into the watched folder it writes `ru-1251.txt`, `de-1252.md`, `en-a9.txt`, the UTF-16LE file of AC-4 and the KOI8-R file of AC-5, and reads each result through the host and the service API. To hold the description of `ru-1251.txt` across a change of setting, the first host runs with `MEMORY_OS_FAULT=exit:<digest of ru-1251.txt>:describe` (the module's test setting: the service process ends right after that description unit's start is recorded); once the item's feed shows `step_started` for `describe`, the driver stops that host and starts a new `Host` over the same host data directory and blob store with `MEMORY_OS_LEGACY_TEXT_ENCODING=none` and no fault, so the recovered description unit re-reads the source under the new setting. Then it replaces the bytes of `de-1252.md` once.
- **Passes when:** the four readable files end `ok=true` and the host's `verifyNote` accepts each note (header with `converter: utf8` and, for the three non-UTF-8 ones, the two new keys); the KOI8-R file ends `ok=false` with `invalid_text_encoding`; the recovered description of `ru-1251.txt` fails with `invalid_text_encoding`, keeps the base note, and the controlled model received zero requests for that digest; the replaced file gives a new item; the host log has `TEXT_NORMALIZED` with `encoding` and `basis` for every text conversion, and `ENCODING_WEIGHED` for each conversion whose two readings differ (`ru-1251.txt`, `de-1252.md`, the KOI8-R file; not `en-a9.txt` or the UTF-16 file); no `RELAY_DROPPED`; the existing assertions of the scenario still hold.
- **Trace:** `TEXT_CANDIDATE_SELECTED`, `FAULT_ARMED`, `TEXT_NORMALIZED … encoding=windows-1252 basis=letters`; for the recovered description `READER_RETURNED outcome=failed reason=invalid_text_encoding` and no model request; no `RELAY_DROPPED`.

### AC-11 · Every emitted line fits the vocabulary and carries no source text

- **Verified by:** the module's vocabulary collector test over the runs of AC-1 to AC-8 and AC-13; `SRV/PipelineVocabulary.test.ts` with a `TEXT_NORMALIZED … encoding=windows-1252 basis=letters` line, an `ENCODING_WEIGHED words_1251=3 odd_1251=0 words_1252=- odd_1252=- veto_1251=none encoding=windows-1251 basis=letters` line and an `ENCODING_WEIGHED words_1251=12 odd_1251=1 words_1252=14 odd_1252=9 veto_1251=south_slavic` line; `tests/fixtures/trace_samples/csv.txt` updated.
- **Passes when:** every key is listed and every value matches its form; the host relays all three lines with no drop, the counts as numbers and `-`; `text_setting_invalid` is accepted by `serviceReason`; no line holds a word or letter of a fixture.
- **Trace:** as listed under "Trace".

### AC-12 · The choice is deterministic and bounded, at 50 MiB and at the largest notes that fit

- **Verified by:** `read_host_text.py` under `/usr/bin/time -l`, twice in two processes with different `PYTHONHASHSEED`, on: a 52,428,800-byte Windows-1251 Russian fixture and a 52,428,800-byte Windows-1252 French fixture (both decode to notes larger than 16 MiB); an 8,000,000-byte Windows-1251 Russian fixture (body 14,090,910 bytes) and a 14,000,000-byte Windows-1252 French fixture (body 16,366,197 bytes), the largest sizes of these fixtures whose notes fit 16 MiB.
- **Passes when:** each 50 MiB run ends `failed / markdown_limit`, exit 1, with the same `ENCODING_WEIGHED` counts in both processes, in under 60 s and with a peak resident size under 1 GiB; each of the two smaller fixtures gives the same note SHA-256 and the same `ENCODING_WEIGHED` counts in both processes, `windows-1251` and `windows-1252` with basis `letters`.
- **Trace:** `ENCODING_WEIGHED`; `FAILED stage=normalize reason=markdown_limit` for the 50 MiB runs; `FINISHED outcome=success duration_ms=…` for the others.

### AC-13 · A text plausible both ways is read as Windows-1251 and marked guessed

- **Verified by:** `read_host_text.py` and the service run of `check_text_acceptance.py` with no model on: `Rendez-vous à 5h` in Windows-1252; `Questo è vero` in Windows-1252; the existing fixture `b"Bad \xff"`; `я` and `и в с` in Windows-1251.
- **Passes when:** each exits 0 with `source_encoding: windows-1251` and `source_encoding_basis: guessed`; the bodies are `Rendez-vous а 5h` (U+0430), `Questo и vero`, `Bad я`, `я` and `и в с`; each item ends `convert done`.
- **Trace:** `ENCODING_WEIGHED … veto_1251=none encoding=windows-1251 basis=guessed`; `TEXT_NORMALIZED … encoding=windows-1251 basis=guessed`.

## Scope of change

May change:
- `MOD/src/memory_os/converters/text_decoding.py` (new): `decode_text`, `Decoded`, `Weighing`, `DecodeRefusal`, `SettingInvalid` and the reading of the setting.
- `MOD/src/memory_os/converters/text.py`: the decoding step, `TextConversion.encoding` and `.basis`, the two header keys for non-UTF-8 sources; `MOD/src/memory_os/notes.py` `render_note` only to accept those optional keys (output for UTF-8 unchanged).
- `MOD/src/memory_os/reader.py`: `TEXT_NORMALIZED` keys, `ENCODING_WEIGHED`, `check` on `FAILED`, mapping of `DecodeRefusal` and `SettingInvalid` to reasons.
- `MOD/src/memory_os/converters/csv_table.py`: `legacy_setting` and `decode` replaced by calls to the shared module (control removal stays); `SETTING` removed or kept as the alias name; `CSV_DECODED basis`, `ENCODING_WEIGHED`, `check` on its `FAILED`. `MOD/src/memory_os/sheet_reader.py` only for that mapping.
- `MOD/src/memory_os/routes.py` and `door_steps.py` only if `text_setting_invalid` needs listing.
- Tests: `tests/test_text_route.py`, a new `tests/test_text_decoding.py` (every table row; every clause (a)–(d), including (d) at three and at four letters; both vetoes; the `20 × odd ≤ words` boundary at 19/1 and 20/1; the `guessed` case; the round trip over all byte values; the setting matrix, including a bad setting on a UTF-8 file), `tests/test_sheet_csv.py`, `tests/test_sheet_refusals.py`, `tests/test_sheet_review.py`, `tests/test_sheet_determinism.py` where they name the CSV setting or a check, the vocabulary collector test, `tests/fixtures/host_vocabulary.json`, `tests/fixtures/trace_samples/csv.txt`.
- Scenarios: `read_host_text.py` and `text_encoding_fixtures.py` (new), `check_text_acceptance.py`, `check_text_host_versions.py`, `compact_note_reader.py` (`source_range`), `check_t023_cuts.py` if its import changes.
- The host step: `SRV/PipelineProcess.ts` (the `encoding` pattern, `basis` and `veto_1251` as code keys, the four counts in `counters` and `nullableCounters`), `SRV/PipelineResult.ts` (`text_setting_invalid`), `SRV/PipelineVocabulary.test.ts`. Before this step the session building it exchanges its list of files with the session of T-040 (the status screen, which also works in `SRV/Pipeline*.ts`), as the module's `AGENTS.md` requires for shared code, and waits for any of these files that T-040 has named.
- `MOD/docs/architecture/MAP.md`: a row for `converters/text_decoding.py`; the rows of `converters/text.py`, `converters/csv_table.py`, the text scenarios and `compact_note_reader.py` say what changed.

Must not change:
- The note of any UTF-8 text source (AC-7), the CSV header's keys and the note of any CSV that SPEC-019's fixtures cover (AC-8).
- The note format: body normalization, markers, `section_map_version`, `evidence_version`, index records, the meaning of ranges, `converter: utf8`, `sha256` and `size_bytes` of the raw source.
- The outcome class of each existing reason (see "Outcome classes stay split").
- The source file (read-only, as today), the 50 MiB and 16 MiB limits, the binary signature and control rules of SPEC-007, SPEC-019's rows other than 3–6, PDF and the other formats.
- No new dependency; no model call or network use in decoding.

Has to keep working: SPEC-007's AC through `check_text_acceptance.py` and `check_text_host_versions.py` (with the expectations listed in AC-7 updated), SPEC-009's offline reader, SPEC-019's CSV criteria (with the `koi8` run on a non-UTF-8 file), SPEC-021's relay with no dropped line, promotion of an `unknown` item (which now also promotes a text the rule can read).

Specifications the Orchestrator amends when this one is ready: SPEC-007 ("No heuristic legacy decoding" and "`invalid_text_encoding` for invalid UTF-8" now read through this specification); SPEC-019 (rows 3–6 and "The legacy encoding setting" point here; `windows-1252` joins `source_encoding`; the default becomes `auto`; an invalid setting is read only at the fallback); SPEC-022's reason table (the rows above).

## Open questions

- [non-blocking] **For the owner: are there Kazakh texts in KZ-1048, or Russian texts in KOI8-R or DOS (CP866), in his material?** A Kazakh text in KZ-1048 is refused, except one whose only Kazakh-specific letters are `ұ` and `Ұ`, which is read with those letters shown as Belarusian `ў` and `Ў`. KOI8-R and CP866 prose is refused, except KOI8-R written entirely in lowercase, which is misread. If such files matter, a later task adds those code pages to the weighing.
- [non-blocking] The CSV header carries no `source_encoding_basis`, so CSV notes stay byte-identical (Q-039); for CSV the basis is in `CSV_DECODED basis=` (including `guessed`). Add the key when CSV description is built (SPEC-013 slice 3), when stored CSV notes are re-derived anyway.
- [non-blocking] Retiring the alias `MEMORY_OS_CSV_LEGACY_ENCODING` is left for a later change; nothing here depends on it.
- [non-blocking] A Russian text in Windows-1251 that quotes a Ukrainian word holding `є`, `ї` or `ґ` (`Київ`) is refused by the `ukrainian_mix` veto (measured: `encoding_unknown`). Add it to the limits when the text is next touched.
- Read 2026-11-24 by a Verifier (Opus), once, with one confirmation of the corrected lines. The reading raised 13 findings, 3 of them blocking: the ambiguous case against the owner's Q-038, Kazakh in KZ-1048 read silently as Cyrillic, and an AC-12 that a 50 MiB text could never pass under the 16 MiB note limit. All 13 were answered in the text, and I removed them. Measured outside the repository with the module's Python, on the rule as written: 47 invented cases, among them Russian, Ukrainian, Kazakh (KZ-1048), Belarusian, French, German, Italian, Portuguese, Spanish, Swedish, Polish, KOI8-R, CP866 and Mac Cyrillic, and short and CSV texts. Each decided as the spec states. The Windows-1251 CSV fixtures of SPEC-019 still decide `windows-1251`, with `а;б` `guessed`. Weighing, normalizing and rendering 50 MiB took 23 s and 549 MB.

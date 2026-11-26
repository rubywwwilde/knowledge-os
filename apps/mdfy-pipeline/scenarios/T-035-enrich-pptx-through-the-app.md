# Enrich PPTX through the app

Independent acceptance for [SPEC-024](../docs/specs/SPEC-024-enrich-a-presentation-with-source-linked-contents.md)
and [T-035](../tasks/done/T-035-enrich-pptx-through-the-app.md). Use separate empty host
instances, fresh Chrome profiles and fictional data. Use the
[running application procedure](../../../docs/development.md#checking-a-change-in-the-running-app)
and the [standalone reader](../AGENTS.md) for the direct conversion.

## AC-1 · Read the guide and recover its source

1. Prepare a two-slide presentation. Put the asset, measured flow and release minimum in a native
   table on slide 1. Put the decision to hold release until a passing repeat trial on slide 2.
   Put the clogged inlet strainer, cleaning and repeat instruction only in the speaker notes.
   Read the slide and notes XML independently and save the direct reader's base Markdown.
2. Place the deck in an isolated directory. Add that directory through **folder → Add folder**
   in the running app with the real text role configured. Wait for **Ready** in the files table.
   Open the file and save the Note response on its ordinary host route.
3. Read the guide before the original. Check each assertion and its evidence against the deck.
   Run the standalone compact-note decoder, compare the recovered source bytes to the direct
   reader and compare the served and stored notes by full digest. Read SQLite independently
   and correlate the host and worker events by digest, item, epoch and unit.

**Observed 2026-11-26.** In Chrome 158 with a fresh profile, the watched file reached **Ready**.
The guide gave Pump A's 42 L/min measured flow and 50 L/min minimum, the hold decision and
the speaker notes' clogged inlet strainer, cleaning and repeat trial. Every displayed assertion
had supporting source evidence and the release remained conditional on passing the repeat trial.
The decoder recovered all 492 bytes of the base body. The source SHA-256 was
`96fcbf7e0cff23396f45549c7a9203db7cceb5ded4177cb2bafc143034ba9475` and the direct base SHA-256
was `e71d22e3e2bd279993b395890a920b20c97568210f5cfe8ef0cd641f380896ec`. The app read, the
host trace and SQLite gave the enriched SHA-256
`bf34980dc907b1a751903cee523f173375d05fe50115a323a3815c647b893431`.

Receipt and watch operation `19fdc076-d78d-4c09-8853-db4d3a7faa19` led to item
`01a21819-6395-73fb-a676-5ce963909539`, epoch 0. `PPTX_REVERIFIED outcome=match`,
`PROVENANCE_VERIFIED`, four completed `SECTION_MODEL_REQUEST` calls to `gpt-6.1-terra`,
`TEXT_NOTE_PACKAGED` and `RESULT_COMMITTED step=describe outcome=done` correlated to that item.
The last durable event was 9. The host served the same note for the navigation run under
operation `ca5136bc-c471-49f7-91e9-f6c150eac757`.

## AC-2 · Follow Contents inside the Note panel

Open the watched presentation's Note and activate the measurement citation by pointer and
the instruction citation with Enter. Check focus, the visible supporting line and the file
route before and after. Resolve the destination from the compact guide's evidence bindings
and fragment-relative UTF-8 offsets independently of the browser controls.

**Observed.** The pointer on the 42 L/min quantity row took focus to the table data line,
whose citation occupied body bytes `[213,245)`. Enter on the topic row's citation of the full
speaker-notes instruction took focus to its source line at `[405,491)`. The lines started at
vertical positions 815 and 1095 in a 720-pixel viewport. Both ended at position 608 with 15
visible pixels. The file route, hash and note digest stayed fixed.

Supply additional fictional compact notes through the normal note and processing response
shapes to drive the same Chrome panel. In seven such checks, two citations in one fragment
jumped to their different source spans across Unicode offsets. The panel displayed the
literal link and HTML spellings as text. Two citations on a single physically long line
scrolled to their separate wrapped excerpts, each from 0 to 15 visible pixels. A quantity with
a missing Amount kept its reference literal while the valid row retained both controls.
A missing binding and a duplicate anchor stayed literal. The note with its only destination
past 2,000,000 characters retained the display-limit message and literal reference. A DOCX
fixture stayed literal.

## AC-3 · Verify source admission, evidence scope and publication

Use the real Door with an isolated store and a controlled model transport. The fixture has a
picture with a recorded reading, a visible native sentence, a distinct hidden-slide sentence,
a distinct sentence in its notes and an empty slide. Inspect the outbound text bodies in the
harness, decode the eligible UTF-8 runs and check SQLite event writes independently.

**Observed.** The 22-case Door run included these checks.

| Scenario | Outcome |
| --- | --- |
| Unrestricted deck | Three text requests. The eligible runs contained the native titles, visible and hidden sentences and speaker-note text. The body preserved the accepted picture reading, generated anchors and the notes label, all absent from text requests and evidence. |
| Only hidden slide authorized | Three text requests. Only that slide's title, native sentence and note entered eligible runs and text requests. The full body kept the unlisted slides. |
| Only blank, empty-table or picture-only slide authorized | `skipped / no_eligible_text`, zero text requests. The empty table and accepted picture reading remained in their respective base notes. |
| Missing slide authorization or wrong source digest, endpoint or model | Refused before dispatch with `source_not_authorized` or `invalid_model_config`, as applicable. |
| Deliberately changed base bytes, nonmatching epoch, slide span or picture placement | `failed / pptx_note_invalid`, zero text requests and the existing note retained. |
| Pending old provenance, explicit full reprocess | Epoch-zero provenance was reverified in epoch 0 and in later item epoch 10. Full reprocess reached epoch 10 with a newly bound conversion. An earlier standalone saved result reverified with identical Markdown and provenance. |
| Source swap before discovery, after first dispatch, after source review, or just before durable commit | `failed / source_changed` after 0, 1, 3 and 3 text requests respectively. The conversion had the only durable note write and the intact base remained the current note. |

## AC-4 · Read the base after failure and open a historical conversion

Repeat the watched-folder app run with a controlled unreachable text endpoint. Read the
Processing cell, the complete Note, the API response, the live trace and SQLite. Separately,
repeat through Door with the text role disabled and with a picture-only deck. Restart the
upgraded app over the isolated pre-change data and open its original terminal note.

**Observed.** Item `01a21819-61f7-71f0-bde8-42d18baa16fc`, epoch 0, converted successfully.
Two discovery attempts returned transport refusal. The matched `DESCRIPTION_FAILED` and
`RESULT_COMMITTED` records carried `model_unreachable`, with terminal event 8. Chrome showed
**Not enriched** and “Enrichment failed (the model couldn't be reached). The note without
enrichment is shown.” The app and SQLite agreed on all 713 bytes of the direct base, its table
and notes included. The text role disabled and the picture-only fixture finished respectively
with `model_not_configured` and `no_eligible_text`, each with zero text requests.

The upgraded app served historical item `01a21808-9a8e-7377-9e93-5d86bda27de4` under operation
`83dbded5-2b69-4044-8ae7-3c993e94fffe` with its original epoch 0, `description_not_built` state,
base SHA-256 and 8 durable events. Reopening created zero jobs and zero text requests.

## Code state

Accepted against published base `1659baf4694924ff320dfdf3001c8eba03508bbd` and the tested
local runtime changes. The SHA-256 of the manifest of 11 changed runtime files was
`7f66809e42f33f2be65bae357ed5b9c6f41f5e528e71b42c744aca0d04f0c573`. All four criteria passed.


## Final real-model recheck after pre-commit review

Accepted on 2026-11-26 on published base `0a9bb655a7289630eff3916fbb2fcb357eefc38d`
with the local review fixes. The manifest SHA-256 of the 11 runtime files in the
tested copy was `70a9a8e25852ec6e10b0b4d80077d438db0f56606733ff4b62bb917951619e06`
and the files matched the worktree.

The independent Verifier added the isolated watched folder exactly once in Chrome.
The invented PPTX source SHA-256 was
`96fcbf7e0cff23396f45549c7a9203db7cceb5ded4177cb2bafc143034ba9475`.
Only that digest and its two slide ordinals were allowed for the OpenAI text role.
Item `01a21858-6ac8-7786-aa27-fe0a326b4b9d`, epoch 0, had both stages done
and nine durable events. All four requests to `gpt-6.1-terra` returned
without failure or retry. The trace recorded PPTX re-verification, the text
requests, packaging, publication, and the host serving the same note.

Chrome showed Ready. Its response, host log, and read-only SQLite agreed on
note SHA-256 `632e508005a4aebea0be6a6bf8098467527398f02097d84da40ec6fcdada3613`.
The compact decoder recovered the original 492-byte body exactly. The Brief and
Contents were checked against the source table and presenter notes. Pointer
activation for the 42 and 50 L/min references focused the same data row at
body bytes `[213,245)`. Enter on the instruction focused the speaker-notes line
at `[405,491)`. Each target scrolled into view with the file route and note
digest preserved. The already accepted controlled failure check covers fallback.

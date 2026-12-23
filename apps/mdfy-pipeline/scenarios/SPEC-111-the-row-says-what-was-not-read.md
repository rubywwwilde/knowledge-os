# Scenario: the row says what was not read and when the key was refused (SPEC-111, AC-4)

Persona: Dauren Alzhanov. Stand: as in SPEC-110's scenario. Real browser: the web app's folder page and file page.

## (a) Text left out: NOT reached naturally, checked by a labelled injection

Three fresh DOCX files (pandoc from Markdown), each a paragraph "Dauren Alzhanov checked the tide gauge at the north dock at
dawn." followed by a picture printing that line plus "code 46127" (a single line; a sheet of 18 lines; a card with the line
inside a longer one and the paragraph repeated after the picture). In all three the page model put the line in its own text, so
the store's convert stage carried no `text_incomplete` and the log had no `PAGE_TEXT_INCOMPLETE`
(`PAGE_MODEL_ACCEPTED characters=76/659/133`; the 18-line sheet gave `PAGE_TEXT_RECOVERED lines=18`). Tries used: 3 of 3.
The criterion's precondition was therefore not met by a real reading.

To still see the web app's rendering, the third file's stored value was set by hand
(`update items set convert_jobs_not_run='[{"job":"read_pages","reason":"text_incomplete","units":1}]'`), then reset to NULL.
What it showed (not a live result of the pipeline, only of the app on that stored value):
- folder row: "Partly read"; tooltip "Converted and enriched. Part of the text of 1 picture or page reading could not be kept." (since SPEC-337 the sentence reads "Text is missing from the note in 1 place.");
- the file page's Note panel: the same sentence under the note, no "Converted and enriched." in front of it.
The other two files kept "Ready" / "Converted and enriched.".

## (c) A wrong key

Stopped the stand, installed the wrong-key models file, started, placed an invented text file (`c2-text.txt`).
- Log: `HARNESS_MODEL_REFUSED reason=key_refused status=401`; store: description `failed / model_key_refused`. Passed.
- Folder row: "Key refused", `data-tone="warn"`; tooltip "Enrichment failed (the model provider did not accept the key).
  Check the key the models file names for the enrichment jobs. The note without enrichment is shown." Passed.
- Note panel: the same sentence under the note. Passed.
The good models file was restored and the stand stopped.

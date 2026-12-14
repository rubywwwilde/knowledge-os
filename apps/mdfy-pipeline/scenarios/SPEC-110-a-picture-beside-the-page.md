# Scenario: a picture beside a local HTML page is named and counted (SPEC-110, AC-4)

Persona: Dauren Alzhanov (tide-gauge settings of a dock; code 46127). Stand: the line's stand (`$S`), Docling on, the Harness
profile, the good models file (page model with `read_pages`). Watched folder `$S/watched/`.

## Run

1. Invented `plate.png` (PIL, three printed lines) and `c2-plate.html` containing
   `<img src="plate.png" alt="Dock plate">`; both copied into the watched folder (the PNG first).
2. Waited for the stand to convert; read the log, the store (`sqlite3 -readonly <store> "select convert_jobs_not_run ..."`),
   the assets folder of the Docling attempt, and the web app in the browser pane (folder page, file page).
3. Control: `c2-embedded.html`, one `data:` PNG with printed text.

## Results (all as the criterion reads)

- Log for the page's digest (`8ffc20740599`): `PICTURE_FOUND picture=1 bytes=0`, `PICTURE_UNREAD picture=1
  reason=picture_beside`, `MODEL_JOB_NOT_RUN job=read_pages reason=picture_beside units=1`. Passed.
- No asset of the attempt has the PNG's SHA-256 (`84739625683a`): the page has no assets folder; a SHA-256 of every PNG under
  the attempt's `docling/` folder matched 0 times. Passed. (`docling/<png digest>.0.json` is the note of the PNG as its own
  file, not an asset.)
- Note panel: mark reads "[Dock plate] (Picture 1 · the picture is a separate file beside the page and is not read)", no
  image link; the line under the note reads "1 picture was not read: it is a separate file beside the page." Passed.
- Store: `jobs_not_run = [{"job": "read_pages", "reason": "picture_beside", "units": 1}]`. Passed.
- Folder page: label "Partly read"; tooltip "Converted and enriched. 1 picture was not read: it is a separate file beside the
  page." Passed.
- Control `c2-embedded.html` (`7f69853c8610`): label "Ready", tooltip "Converted and enriched.", the mark keeps its image link
  and "model reading", no line under the note, stored `jobs_not_run` empty. Passed.
- The PNG as its own file reads "Ready" (a picture item of its own). Other rows kept their earlier labels.

Note: the folder list is virtualized; scroll it to the bottom to see the newest rows.

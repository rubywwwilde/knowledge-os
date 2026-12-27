---
id: SPEC-110
title: A picture stored as a file beside a local HTML page is named as such and counted in the file's status
roadmap: R-03
status: ready
created: 2026-12-14
updated: 2026-12-14
---

Task [T-125](../../tasks/done/T-125-a-picture-beside-an-html-page-is-read-or-said.md). The owner decided on 2026-12-14,
through the product session, not to read files beside the page ("Not yet, say it clearly";
[Q-062](../archive/OWNER.md#q-062--decision--closed--a-picture-stored-beside-a-local-html-page-read-it-or-say-clearly-that-it-is-not-read)): the reader keeps opening
only the file it is given; the reason is named, counted in the file's status and shown in the web app.

## The current state

- `converters/local_document._html_picture` answers an `<img src>` of a local HTML page: a `data:` URI is decoded; an
  empty source is `picture_missing`; a source with no leading `/` and no `:` (a relative path such as `pic.png`,
  `page_files/a.png`, `../a.png`) is also `picture_missing`; anything else is `picture_external`. Both routes reach it
  through the same sanitizer (`_Sanitizer`, and the Docling route's `AddressedSanitizer`, its subclass), so they give
  the same reason to every `<img>` they keep. They do not keep the same `<img>` elements: the Docling route drops an
  `aria-hidden="true"` subtree of HTML, the earlier reader keeps it.
- The note marks such a picture "(Picture N · the embedded picture is missing)" and the log says
  `PICTURE_UNREAD reason=picture_missing`. Both are wrong for a relative path: the page refers to a separate file.
- Nothing counts it. `not_run.NOT_DUE` holds `picture_missing` and `picture_external`, so the earlier reader's
  `finish` notes them to no effect. The Docling web route (`docling_comparison.prepare_web`) notes no unread picture at
  all, whatever its reason: on that route a picture of HTML or EPUB left unread for `model_not_configured`,
  `egress_not_allowed` or a model refusal is not counted either, against SPEC-064's rule.

## What we build

- **B1 · The reason.** An `<img>` of a local HTML page whose `src`, stripped, is not empty, has no leading `/` and no
  `:` (`pic.png`, `page_files/a.png`, `../a.png`, `a\b.png`, `#x`) is `picture_beside`, with the words "the picture is
  a separate file beside the page and is not read" in `PICTURE_WORDS`, in the note's mark and in `PICTURE_UNREAD`. The
  words do not claim the file exists: nothing is opened to see. An empty `src` stays `picture_missing`; `/a.png`,
  `//host/a.png` and a URL stay `picture_external`. EPUB's own picture function is not changed (a relative source
  there names a member of the package).
- **B2 · The count.** `picture_beside` is not in `NOT_DUE`, and the `NOT_DUE` comment says that the page job also
  counts a picture it could not be given because it is a separate file. One helper of `local_document`
  (`note_unread(outcomes)`) notes every `{"reason"}` outcome of a conversion's pictures; the earlier reader's `finish`
  calls it where it notes today, and `prepare_web` calls it after the body is published and the `visual_unread` check
  has passed, only on the default route (`trial.default`, as `note_unread_crops` does for PDF crops). So on both routes
  each picture slot left unread is counted once in the convert stage's `jobs_not_run` (`{ job: "read_pages", reason,
  units }`) and logged `MODEL_JOB_NOT_RUN`, `picture_beside` among them; the reasons in `NOT_DUE` stay uncounted. A
  unit is one picture slot: the same file named twice counts 2; a hidden picture counts only where the route keeps it.
  A Docling attempt that fails drops its ledger (as today), so a fallback to the earlier reader counts each picture
  once.
- **B3 · The web app** shows it as SPEC-111 says (a loss: the row reads "Partly read").
- **B4 · Stored notes** keep their bytes and their stored stage; `again` writes the new mark and count.

What a page made only of such pictures does: on the earlier reader (and on Docling falling back to it) it fails
`visual_unread` and its failed row carries `jobs_not_run` with `picture_beside` (the reader notes before it fails);
under `MEMORY_OS_DSH_PROFILE` it fails `docling_failed` (`docling_reason=visual_unread`) with no entry. The row reads
"Not read" with the words of `visual_unread`; this specification does not change them.

## Acceptance criteria

### AC-1 · A relative picture is named `picture_beside`

- **Verified by:** unit tests of `_html_picture` and of a local HTML conversion on both routes (the Docling route with
  its worker double, as the existing web-route tests do) with `<img src="pic.png">`, `<img src="page_files/a.png">`,
  `<img src="">`, `<img srcset="a.png 1x">` (no `src`), `<img src="/abs/a.png">`, `<img src="https://example.com/a.png">`,
  and an EPUB naming a member it lacks.
- **Passes when:** the first two are `picture_beside` with the new words in the note and `PICTURE_UNREAD
  reason=picture_beside`; the empty one and the `srcset` one stay `picture_missing`; the next two stay
  `picture_external`; the EPUB one stays `picture_missing`. The assertions that change on purpose are
  `tests/test_local_document.py` (`absent.png`) and `tests/test_docling_web_trial.py` (`outside.png`).
- **Trace:** B1.

### AC-2 · It is counted once on each route

- **Verified by:** conversion tests through `door_steps.convert` with a page of two relative pictures and no hidden
  one: on the earlier reader; on the Docling route with a scripted worker; on the Docling route whose worker fails, with
  the fallback; under the profile with a failing worker; and a page with one `data:` picture and no page model on the
  Docling route.
- **Passes when:** the first three give `jobs_not_run` `[{read_pages, picture_beside, 2}]` and `MODEL_JOB_NOT_RUN
  reason=picture_beside units=2`; the fourth gives no entry; the last gives `[{read_pages, model_not_configured, 1}]`
  (today `[]` on that route). Without B2 the second test fails.
- **Trace:** B2.

### AC-3 · Stored items are kept, `again` counts

- **Verified by:** a service test: an item converted before the change (its stored note holds "the embedded picture is
  missing"), the service started with the new code, then `POST /v1/notes/{sha256}/again`.
- **Passes when:** before `again` the note's bytes are unchanged and `jobs_not_run` is absent; after it the new note
  carries the new words and the stored convert stage, read back through `GET /v1/notes/{sha256}`, carries
  `[{read_pages, picture_beside, 1}]`.
- **Trace:** B4.

### AC-4 · Live: the person sees it

- **Verified by:** the stand of this line, an invented local HTML page with `<img src="plate.png">` and an invented PNG
  `plate.png` beside it in the watched folder, Docling on.
- **Passes when:** the log has `PICTURE_FOUND picture=1 bytes=0`, `PICTURE_UNREAD picture=1 reason=picture_beside` and
  `MODEL_JOB_NOT_RUN reason=picture_beside units=1` for its digest; the attempt's assets folder holds no file whose
  SHA-256 is the PNG's; the note's mark carries the new words and no image link; the service's note shows the
  `jobs_not_run` entry; in a real browser the row reads "Partly read" with SPEC-111's sentence in its tooltip.
- **Trace:** B1, B2, B3.

## Scope of change

May change: `converters/local_document.py` (`_html_picture`, `PICTURE_WORDS`, the helper, `finish`),
`converters/docling_comparison.py` (`prepare_web`), `not_run.py` (`NOT_DUE` and its comment),
`tests/fixtures/host_vocabulary.json` (`picture_beside` in `trace_only_reasons`), the module's tests,
`scenarios/check_docling_web_comparison.py` (the `inert-resources` statuses), the module's `AGENTS.md` (the local HTML
paragraph), SPEC-064 (a dated amendment: `read_pages` also counts `picture_beside`, and the Docling web route counts
its unread pictures). Must not change: what the reader opens, EPUB's picture function, the sanitizers, the Docling
worker, stored notes.

## Open questions

- [non-blocking] A lazy picture (`src` empty with `data-src`, or `srcset` alone) also refers to a separate file but
  stays `picture_missing` and uncounted; CSS backgrounds, `<object>` and SVG `<image>` make no slot at all. Classifying
  them needs the sanitizers to read more attributes; left for a later task.
- [non-blocking] A page saved by a browser as "web page, complete" keeps its pictures beside it and will read "Partly
  read" until reading neighbouring files is decided.

## Reading

Read on 2026-12-14 by a Verifier (Opus): 16 findings (2 blocking: the Docling route counted no unread picture, and
the web words contradicted SPEC-111; 8 should fix; 6 nits). All applied here, except that lazy pictures are left as an
open question (finding 5, option b).

---
id: SPEC-099
title: Harness Enrich with review passes is the only Enrich; the checked route, the earlier Enrich and the direct summary are removed
roadmap: R-04
status: ready
created: 2026-12-10
updated: 2026-12-15
---

> Amendment of 2026-12-15 ([SPEC-113](SPEC-113-the-describing-model-reads-the-files-names-beside-its-text.md)): the
> host's check finds the summary's quotes in the file's names too, and only the summary's: a summary with any found
> quote from the names is marked `summary_from: name` in both formats, and the mark is kept across passes; every other
> value still needs a quote from the file's text.

## What we build

Product decisions 381 (the light path) and 382, item 4, of 2026-12-10. The owner's word, in translation:
"Remove, passes only".

Today Enrich has four routes in the code:
1. the Harness passes route (SPEC-095 and its amendment of 2026-12-09), taken only when
   `MEMORY_OS_DSH_ENRICH_ROUTE=passes`;
2. the Harness checked route (SPEC-081, amendments 1 to 10, and SPEC-093's structure call), taken when
   the profile is set and the variable is absent;
3. the earlier Enrich on a text model (windows, synthesis, source review, editorial, guide) and the speech
   guide, taken when no Harness profile is set;
4. the direct Terra summary (SPEC-058), a branch of route 3.

After this build only route 1 exists, and no variable selects it. Every instance that enriches needs a
Harness profile; one without it converts and searches as before and says plainly that it does not enrich.

The owner's answers of 2026-12-10 to this draft's questions, in translation:
- installs without a profile: "Convert and search, no Enrich" (B2);
- old notes: "Keep as they are": nothing re-describes a stored note (A6).

The `harness_review` job stays required by `authorize` (A1); that is the default, not asked of the owner.

This file is the one current specification of Enrich. Part A describes Enrich as built, with the SPEC-081
amendments that still hold folded in. Part B is the removal. SPEC-081 and SPEC-095 are superseded by this
file and kept as history: the Implementer adds one line under each one's front matter,
`Superseded by SPEC-099 (2026-12-10); kept as history.`, and changes nothing else in them. SPEC-093 keeps
only its units and its code fallback (A6), which this file restates; its structure call goes, and it gets the
line `Its structure call is removed by SPEC-099 (2026-12-10); its units and code fallback stand there.` SPEC-097 (note
format v2, `ready`, not built) is not touched: it applies on top of A6 when it is built.

Code is cited as of 2026-12-10 on the integration branch, paths under `apps/mdfy-pipeline/src/memory_os/`
unless named otherwise.

## Part A · Enrich as built: the passes route

### A1 · Who may enrich

`door_steps.describe` (`door_steps.py:866`) reads `MEMORY_OS_DSH_PROFILE` and asks
`model_config.describe_routes` (`model_config.py:1682`). After this build the answer is `harness` or `none`
for text and for media (B2). On `harness` it calls `_describe_harness` (`door_steps.py:764`), which runs, in
order, before any container starts or any request is made:

| Check | Where | Refusal: result / `harness_reason` |
|---|---|---|
| Profile is `synthetic` or `owner`, the models file is in file mode with a policy, its layer equals the profile | `harness_enrich.authorize` (`harness_enrich.py:274`) | `skipped / egress_not_allowed` / `profile_refused` |
| Jobs `harness_generate` and `harness_review` configured | same | `skipped / model_not_configured` / the job's name |
| The route is the pinned provider route | same | `skipped / egress_not_allowed` / `route_refused` |
| A rule for the material admits the digest, with no page limit | same | `skipped / egress_not_allowed` / `source_refused` |
| A key resolves | same | `skipped / model_not_configured` / the job's name |
| Owner profile: `MEMORY_OS_DSH_PILOT_CAP_USD` set | `harness_enrich.preflight` (`harness_enrich.py:312`) | `skipped / model_not_configured` / `pilot_cap_unset` |
| The pinned container image is verified | `preflight`, `harness_worker.sandbox_checked` (`harness_worker.py:1097`) | `skipped / model_not_configured` / `sandbox_unverified` |

- Media is authorized for the material `transcripts`; any `authorize` refusal of a media item ends
  `skipped / speech_text_not_authorized`, its reason kept in `HARNESS_NOT_PUBLISHED`.
- Media goes to the Harness only when `harness_media_allowed(eff, profile)` (`model_config.py:1673`) is yes:
  a synthetic-layer file under any profile, or an owner-layer file under the profile `owner`
  (SPEC-081 amendment 11, part 3). The customer layer has no profile and cannot name a cloud provider.
- The model is `deepseek/deepseek-v4.1-flash` (`harness_enrich.py:31`, `harness_broker.py:15`) through the
  trusted broker. `harness_review` is required by `authorize` but not called (Open question 2).
- Nothing defaults to sending (amendment 11, part 2): no profile, no rule, no ceiling, no verified
  container each means nothing is sent.

### A2 · The input

- **The base.** Every kind is described from its stored base (amendment 10, part 3).
  - Text kinds (`.txt`, `.md` and the like) use `read_source_text` and `_verified_text_body`.
  - Every other kind needs a Docling receipt (`_has_docling_receipt`); the body is read by
    `read_verified_input` (today `converters/docling_dev.py:57`, moved in B1) and bound to the receipt by
    `harness_structured.load_receipt`, `source_spans` and `publication_map` (`door_steps.py:818–847`). A
    base made by an earlier reader ends `skipped / section_map_unavailable`, `harness_reason=earlier_base`.
  - Media uses the stored whisper base's transcript rows (amendment 10, part 4); the speech header keys
    are left out of the note.
- **The view.** `harness_enrich.source_view(..., size_bound=False)` (`harness_enrich.py:324`) and
  `harness_validation.prepare(..., size_bound=False, line_starts=..., parse_bound=PARSE_BOUND)`
  (`harness_validation.py:1014`) make the base plan: eligible runs, allowed starts, front-matter credits.
- **The size.** No size refusal (SPEC-095 amendment of 2026-12-09, part A). The one hard ceiling is the
  converted note's 16 MiB (`notes.MAX_MARKDOWN_BYTES`), set by every converter. The worker's archive is at
  most `PASSES_ARCHIVE_MAX_BYTES` 18 MiB, the export's view `PASSES_VIEW_MAX_BYTES` 16 MiB
  (`harness_worker.py:42–43`).
- **The parse guard** (part I-1). One parse per body. A body over `PARSE_MAX_LINES` 500,000 lines is not
  parsed, and a parse stops at `PARSE_MAX_TOKENS` 2,000,000 tokens (`harness_validation.py:225–227`). A body
  past the guard is described without the parse: its fragments are cut at line starts (part E). A body
  with a lone CR is never parsed and is one section, logged `parse_skip=-`.
- **The hand-off lines.** `_announce` writes `HARNESS_HANDOFF_VERIFIED` (with `kind`, `reader`, `egress`,
  `layer`, `section_starts`, `map`) and the `HARNESS_FRONT_MATTER` lines once per epoch.

### A3 · The draft and the review passes

`harness_enrich.run` (`harness_enrich.py:1490`) prepares the plan and calls `harness_passes.run`
(`harness_passes.py:754`). Each pass is one `harness_worker.generate` call (`harness_worker.py:1271`) of the
Harness agent in the pinned container.

- **The prompts** are the constants of `harness_passes.py`: `RULES`, `CLASS_CONTRACT`, `FIELD_LIST` and
  `FIELD_LIST_MEDIA`, `EVIDENCE`, `DRAFT` (line 92) and `REVIEW` (line 106), assembled by `draft_prompt`
  (line 199) and `review_prompt` (line 204). They give the task and the answer format only, no reading
  rules and no size limits (decision 373). A review pass also gets `PREVIOUS.json` (the latest description,
  sections included) and `REMARKS.json` (`remarks_json`, line 727).
- **The plan of passes** (`pass_plan`, line 691; at most `PASSES` = 3):

| Step | Rule |
|---|---|
| Draft or review | A pass is a draft while no pass has produced a description, otherwise a review of the latest one |
| Always | The draft and one review, if time and money allow. When pass 1 has no output, pass 2 is a draft and pass 3 its review |
| Third pass | After a review that ended `described` with `"changed": true` or absent, or ended `no_output`; never after `unchanged` |
| A pass ends | `described`, `unchanged` (`"changed": false`: the previous description stands), or `no_output` with the export's or the worker's code |
| Published | The latest description, whole; code merges nothing across passes |

- **Time.** Non-media: the describe deadline grows to `PASSES_SECONDS` 1,800 s
  (`harness_enrich.py:1456`, applied at `door_steps.py:843`). Media keeps `DESCRIBE_SECONDS` 1,200 s
  (`door_steps.py:38`), because the door refuses a media `done` past it. The horizon is the deadline less
  `HORIZON_MARGIN` 30 s. A pass starts only with 180 s (`MIN_PASS_SECONDS`) left; it lasts at most
  `MAX_PASS_SECONDS_TEXT` 600 s, or `MAX_PASS_SECONDS` 480 s for media (`harness_passes.py:26–29`). A pass
  stopped by time ends `no_output` / `harness_timeout`, not the epoch.
- **Money.** Two caps (part F).
  - The day's ceiling `MEMORY_OS_DSH_PILOT_CAP_USD`: required under `owner`, kept per UTC day there, the
    process total under `synthetic`; `ceiling_left()` (`harness_worker.py:673`) and `_reserve` (line 694).
  - `DESCRIPTION_CAP_USD` 0.50 per run of `harness_passes.run` (`harness_passes.py:33`).
  - A pass starts only while `ceiling_left()` ≥ `MIN_CEILING` 0.05 and the cap's remainder ≥
    `MIN_CAP_PASS_USD` 0.10. Its `limit` is `min(PASS_LIMIT_MAX 10.00, ceiling_left(), cap_left)`.
  - An uncertain drain books `max(charge, min(limit, reservation + UNCERTAIN_MARGIN 0.10))`.
  - Reservations are priced from the provider's listed prices, which `authorize` puts in `Keys.prices` and
    the broker reads with `listed_prices` (`harness_broker.py:66`). The broker writes its `request` and
    `denied` rows whole and in order under one `LOCK` (part I-4).
- **Runtime settings** (part D): `passes_runtime=True`, request bound `PASSES_REQUEST_MAX_BYTES` 16 MiB,
  `PASSES_MAX_REQUESTS` 4,000, `PASSES_MAX_MESSAGES` 8,002 (`harness_broker.py:32–35`),
  `PASSES_MAX_STEPS` 40,000 (`harness_worker.py:41`); the overlay is `LONG_OVERLAY` with `LONG_TOOLS`.

### A4 · The host's check: structure and quotes only

`harness_passes.check` (`harness_passes.py:346`) applies, in answer order:

| # | Rule (one line; the code is the wording) | On failure |
|---|---|---|
| S1 | The answer is an object with `fields`; a review may add `changed` | `no_output`; other keys dropped `unknown_key` |
| S2 | `fields` keys among `doc_type`, `title`, `author`, `date`, `summary`, `summary_points`, `topics`, `outcomes` | dropped `unknown_key` |
| S3 | A claim is exactly `value` (nonempty, valid UTF-8, no control characters) and `evidence` | dropped with its code |
| S4 | At least one string quote in `evidence` | dropped `no_quote`; non-strings counted `evidence_not_quote` |
| S5 | At least one quote found (A5) | dropped `quote_not_found` |
| S6 | `doc_type` among the 7 classes; an outcome's `kind` among the 6 kinds | previous class, else `document`; the row dropped |
| S7 | `summary`: line breaks become spaces; cut at 800 characters (`SUMMARY_MAX`) | cut, remark |
| S6–S7 | `doc_type` and `summary` need no found quote | remark `quote_not_found`, kept |
| S8 | Row shapes of summary points, topics (title, description, keywords) and outcomes | the row or claim dropped |
| S9 | A topic title holds no CR, LF, `<!--`, `-->` | dropped `contents_unsafe` |
| S10 | Front-matter credits (`credit_keys`) win over the pass's title and date | the pass's value dropped `front_matter` |
| S11 | At most 120 claims (`MAX_FIELDS`, `harness_validation.py:74`), in document order | the rest dropped `over_limit` |
| S12 | The kept description renders and `read_note` reads it back | pass `no_output` / `render_failed` |
| S13 | `sections` is a list of `{level 1|2, title, start}` | the row dropped |
| S14 | `start` is a found quote, searched from the previous kept section on | dropped `start_not_found` |
| S15 | A section starts at the unit holding its found position | moved to the unit start |
| S16 | The first kept section has level 1 | set to 1, remark `section_level` |
| S17 | The title is one the note reader accepts for `title_from: model` | replaced, remark |
| S18 | At most 64 sections (`harness_sections.MAX_SECTIONS`) | the rest dropped `over_limit` |
| S19 | Title, author, date, actor and due: the value must be in one of its quotes (part I-2) | dropped `value_not_in_quote`, remark |
| S20 | The description is in the source's language (`source_language`, line 294, over at most 262,144 characters) | remark `wrong_language`; the next pass rewrites; a last wrong one is published with `described_language_remark` |

Meaning is judged by the review passes, not by code (decision 370). Each remark goes to the next pass in
`REMARKS.json` and to the log (`HARNESS_CLAIM_REMARK`).

### A5 · Finding a quote

`harness_passes.Quotes` (line 254), built once per run. A quote is found in the eligible text after N: one
normalisation of whitespace, quote marks, dashes, `…`, `**` and `__` markers and the transcript's decimal
references (SPEC-095 part 6, amendment 10's second live correction). A quote across two masked rows is not
found. The first occurrence is used, except where S14 searches onward.

### A6 · The note

`harness_validation.render_note` (`harness_validation.py:1576`) through `_render` (line 1469):
- Front matter: the conversion header plus `enriched_by`, `enrich_format_version: 1`, `source_sha256`,
  `source_bytes`, `eligible_runs`, `credit_ranges` when the front matter gave a title or date, then
  `section_map` and `sections` when there are sections, then the core fields and rows.
- Body: `<!--{ns}guide-->`, `## Contents` with the section rows then the topic rows (each with its
  fragment links), `<!--{ns}guide-end-->`, then the source cut into fragments, each wrapped in
  `open-fN`/`close-fN` comments with an anchor.
- Sections and the map: with kept sections, `section_map: model`; without, SPEC-093's code fallback: the
  headings map (`harness_sections.headings_map`, `section_map: headings`), else the size cut. A fragment
  starts at 0, at each section start, and where a section passes `WINDOW_MAX_CHARS` 10,000 characters
  (`harness_validation.py:565`); a block past that is cut at its line starts (part E). Units are
  `harness_sections.units_of`.
- The note is re-read by `read_note`; the graph, search and the web Note panel read it unchanged.
- Notes of earlier formats already stored (text v4/v6, PDF facts, speech guide v1–v5, Harness v1) stay as
  they are; nothing re-describes them (amendment 11, part 7). The server and search keep reading them.

### A7 · Statuses and reasons

| Outcome | Result / detail |
|---|---|
| Published | `done`; `described`, `described_capped` (the cap stopped a later pass, what is done is published), `described_language_remark` (`harness_enrich.Described`, line 1441) |
| No description, ceiling stopped or prevented pass 1 | `failed / model_budget`, `harness_budget` |
| No description, the 0.50 cap | `failed / description_cap`, `harness_description_cap` |
| No time for pass 1 | `failed / model_budget`, `deadline` |
| No description otherwise | `failed / model_answer_invalid`, `harness_no_description` |
| Bad ceiling value | `model_not_configured`, `harness_budget_config` |
| Service stopping | `stopping` (`harness_cancelled`) |
| Epoch stops `harness_deadline`, `harness_task_budget`, `harness_overlay_inactive` (`EPOCH_STOPS`, line 745) | `model_budget` |
| Refusals of A1 | `skipped` with the table's reason |
| Base problems | `skipped / section_map_unavailable` (`earlier_base`, receipt not ready), `failed / section_map_invalid` (`ValidationError`) |
| No eligible text | `skipped / no_eligible_text` |

### A8 · The log

Per describe on this route, all relay-valid code lines with counts, codes, digests, ranges and USD only:
`HARNESS_ROUTE_SELECTED` (B3), `HARNESS_HANDOFF_VERIFIED`, `HARNESS_FRONT_MATTER`, `HARNESS_SANDBOX_CHECKED`,
`HARNESS_CONVERSION_BOUND`, `HARNESS_PASS_STARTED` (line 800), `HARNESS_PASS_CHECKED` (861),
`HARNESS_SECTIONS_CHECKED` (868), `HARNESS_CLAIM_REMARK` (873), `HARNESS_PASS_ENDED` (891, with
`budget_permanent`, `uncertain`), `HARNESS_PASSES_DECIDED` (909, with `parse_skipped`, `parse_skip`,
`peak_rss_mib`, `language_remark`), the broker's `PILOT_CHARGED` and `HARNESS_RESERVATION_SHORT`, and
`HARNESS_NOT_PUBLISHED` for any refusal or failure. On the owner layer no line holds text, a quote, a
title, a prompt, a file name, a path or a key (amendment 11, part 6).

### A9 · Diagnostics, the container and the sweep

- Diagnostics (amendment 12): `harness_enrich.diagnostics_mode(layer, environ)` (line 907). Synthetic layer:
  14 days, 256 MiB. Owner layer: only with profile `owner` and `MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS` of one
  digit 1–7, N days, 1 GiB; any other value turns the writer off with a reason and changes no result.
  `Keeper` (line 1027) writes; `sweep` (line 987, called from `door.py:213`) deletes after the days.
- The container (amendment 11, part 4): a pinned image digest (`harness_worker.IMAGE`), frozen flags,
  checked by `sandbox_checked` before the first run.

### A10 · Conversion under the profile: only Docling

Amendment 10, part 7, unchanged. Under the profile a switched kind is converted by Docling or not at all:
a Docling attempt that would fall back ends the unit `failed` with `docling_held`, `docling_failed`,
`docling_timeout` or `docling_unavailable` (`door_steps._default_docling`, `door_steps.py:446`, and
`_convert`, line 382), logged `UNIT_FAILED` with `docling_reason`, no `DOCLING_FALLBACK`. Without the
profile the default route keeps its fallback (SPEC-090).

### A11 · Host vocabulary

`tests/fixtures/host_vocabulary.json`, `apps/server/src/PipelineResult.ts` (`serviceReasons`,
`descriptionSkipped`) and `apps/web/src/processingWords.ts` hold every reason above. The host accepts
`skipped / model_not_configured` for every kind and `skipped / speech_text_not_authorized` for media
(`PipelineResult.ts:260`). `harness_reason` values have the `reason_code` form and need no list entry.

## Part B · The removal

### B1 · What goes

**Whole modules (6,379 lines):**

| Module | Lines | Inventory |
|---|---|---|
| `text_fragments.py`, `text_synthesis.py`, `text_editorial.py`, `text_guide.py`, `text_source_review.py`, `text_type.py` | 3,005 | E3 |
| `section_models.py`, `section_map.py`, `section_render.py` | 1,122 | E3 |
| `direct_summary.py` | 177 | E4 |
| `speech/guide.py`, `speech/brief.py`, `speech/brief_rules.py`, `speech/guide_wire.py` | 947 | P2 |
| `converters/docling_child.py` | 73 | C5 |
| `compact_index.py`, `facts.py`, `literal.py`, `sheet_describe.py`, `speech/timecodes.py` (reached only from the above) | 1,055 | new |

**Parts of kept modules** (names; about 4,800 lines in all, 4,060 of them found by a static reachability
scan and the rest by reading, so the build confirms each by deleting and running the tests):

| Module | What goes | What stays |
|---|---|---|
| `door_steps.py` | The earlier branch of `describe` (about lines 890–1167: `text_allowed_of`, the direct summary, fragments, synthesis, `publish_text`, `build_section_map`, `finish_pdf`, `pdf_records`); `BUDGET_CEILING_SECONDS`, `BUDGET_TERMS`, `description_budget`, `_verified_body`, `_read_converted_for_description`, `_stored_base_for_description`, `_read_pptx_for_description`, `_read_sheet_for_description`, `_transcription_spans`, `_docling_base`, `_is_docling_base`, `_harness_media`; the imports of lines 15–16, 22–31 that serve them | `describe` as the dispatch of B2, `_describe_harness`, conversion, `_not_run`, `DESCRIBE_SECONDS`. The comparison-trial guards in conversion change: at lines 198–200 and 233–234 the clauses `text_role`, `direct_role`, `speech_role`, `speech_endpoint`, `speech_automatic` drop (`whisper`, `page_role` and the policy stay), and line 206's `if roles.text or text_limit_of(roles, digest) is not None` becomes `if text_limit_of(roles, digest) is not None` |
| `harness_enrich.py` | The checked route (about 796 lines): `route_mode`, `ROUTE_ENV`, the attempt loop after line 1529, `structure_step`, `STRUCTURE_STOPS`, and SPEC-095 part 9's list (`LEAN` … `reduce_reviewed`, `QUOTE_LIMIT`) | `authorize`, `preflight`, `source_view` (the `structured=` and `size_bound` paths reduce to the passes one), `Keeper`, `Diagnostics`, `diagnostics_mode`, `sweep`, `_harness_call`, `Described`, `run`, `_announce`, `PASSES_SECONDS` |
| `harness_validation.py` | The checked-route review, re-check, reduce and window code (about 1,850 lines by the scan: `_context_block` line 1633 to the end, `build`, `Candidate`, `resolve_text_proposal`, `chunk_range`, `parts_table`, `quote_facts`, `find_quote` and the like) | `prepare`, `_render`, `render_note`, the N helpers, `ValidationError`, the constants `harness_passes` imports, `PARSE_BOUND` |
| `harness_sections.py` | SPEC-093's call: `INSTRUCTION`, `request`, `check_reply`, the `title_*` checks, `accept`, `MapRefused` (about 257) | `MAX_SECTIONS`, `headings_map`, `units_of` |
| `harness_structured.py` | `WINDOW_TARGET`, `SOURCE_LIMIT`, `QUOTE_LIMIT`, `worker_chunks`, `protected_windows`, `segment_protected_windows`, `evidence_catalog`, `resolve_proposal` (about 114) | `ReceiptNotReady`, `load_receipt`, `source_spans`, `publication_map` and their helpers. **Inventory row E2 is wrong to delete this file whole.** |
| `harness_worker.py` | `review`, `structure`, `MAX_REVIEW_SECONDS`, `MAX_STRUCTURE_SECONDS`, `block_name`, `index_markdown`, the chunks branch of `_archive`, `EXPORT` and `OVERLAY` paths used only by the checked route | `generate`, `ceiling_left`, `_reserve`, `sandbox_checked`, the passes constants; **`IMAGE` and `PASSES_MAX_STEPS` unchanged** (the graph pins them, B7) |
| `harness_broker.py` | `_review`, `_structure`, `REVIEW_LIMIT`, `STRUCTURE_LIMIT`, `STRUCTURE_OUTPUT`, `REVIEW_OUTPUT`, `MAX_GENERATION_REQUESTS` and `MAX_MESSAGES` where only the checked route reads them | generation, the passes bounds, `LOCK`, `listed_prices`; **unchanged in name and value, because the graph pins them (B7): `MODEL`, `PROVIDER`, `MAX_BYTES`, `MAX_OUTPUT`, `MAX_RESPONSE`, `PROVIDERS`, `MAX_IO_SECONDS`, `MAX_STREAM`, `PASSES_REQUEST_MAX_BYTES`, `PASSES_MAX_REQUESTS`, `PASSES_MAX_MESSAGES`, `CONTEXT_REFUSAL`, `CONTEXT_WORDS`** |
| `converters/docling_dev.py` | Everything but `read_verified_input` (about 159): `interpreter`, `extract`, `read_pictures`, `assemble`, `_valid_pdf_location`, `_CHILD` | `read_verified_input`, moved to `converters/docling_input.py` with its callers re-pointed (`door_steps`, `docling_comparison.py:17`, `docling_image_trial.py:345`); `docling_dev.py` is then deleted |
| `converters/docling_route.py` | `earlier_describe` (line 139) and `decide`'s `earlier_describe_route`; `page_limited` loops over the page role only | the rest |
| `model_config.py` | B4 | the rest, including every name search and the graph load by path: `embed_job`, `rerank_job`, `resolve_key`, `extract_graph_job`, `answer_job`, `extract_graph_allows` |
| `model_roles.py` | B5 | the page role, `text_limit_of`, the policy |
| `door.py` | `UnitCancelled` (line 27, lines 1125–1129); the speech-role check of line 506 (B5); `bool(self.roles.text)` at lines 181 and 564, replaced by `model_config.describe_routes(eff, os.environ)["text"] == "harness"` (B2) | the rest |
| Reverify family, reached only from the earlier describe | `converters/docx.reverify_docx`, `local_document.reverify`, `image_reader.reverify_image`, `pptx_reader.reverify_pptx` and `_description_source`, `sheet_reader.reverify_xlsx`/`reverify_csv`, `provenance.scan_ocr_spans`, `visual_evidence.attach_visual_evidence`, the dead parts of `description.py`, `compact_wire.py` (with its top-level import of `compact_index`, line 6, and `fact_parts` and the guide rows), `section_evidence.py`, `section_windows.py`, `header_items.py`, `fragment_metadata.build_fragment_metadata` | the readers themselves, `compact_wire.literal`/`_literal` (used by `speech/timeline.py:10`), `section_evidence.document_credits` and `credit_role_supported`, `header_items.ITEM_KEYS`, `visual_evidence`'s picture validation and `read_describe` (its tests are picture tests) |

Not touched: the readers and parsers (inventory C2), `local_document`, the Docling trials and comparison
(C6–C8), speech transcription (`recognizer`, `runtime`, `child`, `windows`, `timeline`, `probe_decode`), the
graph and search modules.

**Server and web** (`apps/server/src`, `apps/web/src`):
- `ModelsRoutes.ts:30–37` drops the stage `speech_summary` and the jobs `enrich_text` and `direct_summary`
  from `enrich`; `inUse` (lines 66–75) drops their cases.
- `ModelConfigCheck.ts:114–117` and `270–274`: `text` is `"harness" | "none"`, `media` is `"harness" | "none"`.
- `web/src/models.ts:105` and `246` drop `speech_summary`.
- `web/src/processingWords.ts:56`, `57` and `164`: B2's words.
- The server's readers of stored note formats (`PipelineResult.ts`, `PipelineSpeech`) do not change.

### B2 · No Harness profile: a stated refusal, never a fallback

The owner's answer: "Convert and search, no Enrich". Such an install starts, converts and is searchable;
every describe is skipped with the reason below.

`describe_routes` (`model_config.py:1682`) answers:
- `text`: `harness` when `MEMORY_OS_DSH_PROFILE` is present, else `none`;
- `media`: `harness` when the profile is present and `harness_media_allowed(eff, profile)`, else `none`.

`describe` then, for a kind whose route is `none`, sends nothing and returns `skipped /
model_not_configured`, after two lines:
- `HARNESS_NOT_PUBLISHED reason=model_not_configured harness_reason=profile_missing` (no profile), or
  `harness_reason=media_not_allowed` (a profile, but the layer does not admit media);
- `MODEL_JOB_NOT_RUN job=harness_generate reason=model_not_configured`.

The start line `STORE_OPENED` keeps `text_configured`, which now means "the text route is `harness`";
`status.models.text` (`door.py:564`, read by `PipelineProcess.ts:581–584`) means the same.

The words (`processingWords.ts`): `model_not_configured` and `not_described` read "enrichment is not set up on
this server"; the note's title reads "Enrichment is not set up on this server, so it isn't enriched." The
reason code is unchanged, so the host vocabulary gains nothing here. The same words also cover the refusals
of A1 that end `model_not_configured` with a profile present (a missing Harness job, `pilot_cap_unset`,
`sandbox_unverified`): each is a setup gap too.

Conversion without the profile is SPEC-090's default route with its fallback, now for every instance with the
Docling runtime (B5).

### B3 · `MEMORY_OS_DSH_ENRICH_ROUTE`

Removed from the code: `ROUTE_ENV` and `route_mode` go, and every describe takes the passes route, with
`PASSES_SECONDS` for every non-media item. The variable refuses nothing and changes nothing.
`HARNESS_ROUTE_SELECTED` stays, once per describe, with `mode=passes` and `reason=-`, or
`reason=route_variable_ignored` when the variable is present with any value (so a launch entry that still
carries it is visible). `route_invalid` leaves the code; `route_variable_ignored` joins
`trace_only_reasons` in the fixture. Launch settings that still set the variable drop it:
that is the orchestrator's change, outside this repository, not the Implementer's.

### B4 · The models file

- `model_config.JOBS` (line 25), `MATERIAL_OF` (line 29) and `CHAT_JOBS` (line 43) lose `enrich_text`,
  `summarize_speech` and `direct_summary`. The material `transcripts` stays (the Harness authorizes media
  for it).
- A new `RETIRED_JOBS` holds those three names. `_shape_jobs` (line 567) checks it before `job_unknown`, as it checks
  `RESERVED_JOBS`: a retired job's table (with its `request` table) is skipped, is not an error, and the
  file stays valid. The names skipped are kept on the effective configuration (`eff.retired`), so the start
  log and `config check` can name them. The start logs
  `MODEL_JOB_NOT_CONFIGURED job=NAME reason=job_retired` for each one present. `config check` says, in its
  words, that the job is retired and ignored; its JSON gets no row for it.
- An egress rule names material, not jobs, so no rule becomes invalid.
- Gone with the jobs: `same_as` for those jobs (lines 948–968, 1011–1025), `direct_summary_needs_text_job`
  (lines 1000–1006), `legacy_pair_mismatch`, the legacy text and speech roles (lines 1341–1364), the
  variables of lines 76–80 that only fed them, and every other reference to the three jobs (for example
  lines 1155–1160, 1498–1507, 1573, 1627, 1657, 1839).
- `report`'s `models_configured` (`model_config.py:1721`, read by `ModelConfigCheck.ts:24,188`) becomes:
  `read_pages` configured, or both Harness jobs configured.
- The retired variables:
  - `MEMORY_OS_TEXT_MODEL` and `MEMORY_OS_TEXT_ENDPOINT` override `enrich_text` today, with or without a file
    (`_apply_environment`, `model_config.py:1084–1089`, which runs only with a models file; without one,
    `legacy_settings` at `model_config.py:1285–1325` reads them and must stop refusing a bad pair). The pair `("enrich_text", "TEXT")` leaves that loop.
    With or without a file they are ignored and logged once at start as
    `MODEL_JOB_NOT_CONFIGURED job=enrich_text variable=MEMORY_OS_TEXT_MODEL reason=job_retired origin=env`
    (one line per variable set). They never refuse the start.
  - `MEMORY_OS_SPEECH_TEXT_*` and `MEMORY_OS_DIRECT_TERRA_SUMMARY`: with a file the existing
    `legacy_variable_with_file` refusal stays (`VARIABLES_REPLACED_BY_FILE`, lines 74–77; `0` counts as
    unset, as now). Without a file they are ignored and logged the same way, with `job=summarize_speech` or
    `job=direct_summary`.
  - `MEMORY_OS_PAGE_*` and the restriction variables stay.
- `job_retired` is added to `model_config.REASONS` (line 85), the fixture's `reasons`, `serviceReasons` and
  the web's models words. `direct_summary_needs_text_job` and `legacy_pair_mismatch` leave all three.
- `docs/models.example.toml` (repository root) drops `[jobs.enrich_text]`, its `request` table,
  `[jobs.direct_summary]` and the `summarize_speech` comment; `tests/test_model_config.py:489–510`, which
  asserts those sections, changes with it.

### B5 · Roles, door and the Docling route

- `ModelRoles` (`model_roles.py:225`) loses `text_role`, `direct_role`, `speech_role`, the `speech_*`
  fields, `direct_terra_summary`, and the methods `text`, `direct_terra_configured`,
  `direct_summary_role`, `speech_text`, `authorized_text_role`, `authorized_direct_role`,
  `authorized_speech_role`, `describe` (line 542, the earlier text catalog, with its use of
  `DESCRIPTION_SCHEMA` and `validate_description`), `text_allowed_of`, `direct_allowed_of`, `speech_text_of`
  and the import of `direct_summary.MODEL` (line 18). **`DESCRIBE_PROMPT` (line 38) stays**: it is the
  picture reader's prompt, used by the page role's `read(..., mode="describe")` (line 487), which
  `converters/image.py` and `docling_image_trial.py` call. `_from_file` and `from_effective` stop
  reading the retired jobs.
- `sheet_reader.py:124` and `pptx_reader.py:108` log `ROLES_READY` without `text=`; the guards of
  `docling_media_trial.py:44–62` and `docling_image_trial.py:352` drop the retired roles.
- `door.py:506` (`again step=describe` for media): `describe_routes`'s media must be `harness`, else 409
  `model_not_configured`; then `harness_enrich.authorize(roles, profile, digest, "transcripts")`, whose refusal
  is 409 `speech_text_not_authorized`. No container starts for this check.
- `docling_route.decide` never answers `earlier_describe_route`; `page_limited` checks the page role only.
  A text rule that lists pages is still refused by `authorize` (`source_refused`).

### B6 · Tests and scenarios

Test lines today: 54,409 in 179 files.

Rule: tests only to the point. Delete what tests removed code; re-point only the cases that fail after the
deletion; add no case beyond the new ones below.

- `tests/conftest.py:66–76`: the autouse fixture `structure_falls_back` goes (it patches the removed
  `structure`). Without this every test errors.
- **Deleted whole** (about 23,000 lines): `test_text_synthesis`, `test_text_fragments`,
  `test_text_editorial`, `test_text_guide`, `test_text_source_review`, `test_doc_type`,
  `test_section_models`, `test_section_map`, `test_synthesis_retry`, `test_review_withholding`,
  `test_source_review_runaway`, `test_text_route`, `test_text_progress_stream`, `test_description_budget`,
  `test_direct_summary`, `test_header_facts`, `test_discovery_recovery`, `test_discovery_timeout`,
  `test_unit_runner`, `test_note_header`, `test_parts`, `test_line_cuts`, `test_speech_guide_v2`,
  `test_speech_golden_notes`, `test_speech_guide_reader`, `test_speech_row_selectors`,
  `test_speech_native_unchanged`, `test_speech_trace_sample`, `test_docx_enrich`, `test_image_enrich`,
  `test_pptx_describe`, `test_sheet_describe`, `test_hybrid_pdf_enrich`, `test_pdf_scan_enrich`,
  `test_docling_dev`, `test_harness_timed_recordings`, `test_speech_timecodes`; `request_pins.py` and
  `fixtures/request_pins.json` (used only by `test_note_header`); the helpers `header_fact_cases`, `parts_cases`,
  `speech_golden_cases`, `speech_guide_harness`, `earlier_notes`; and the checked-route Harness files
  `test_harness_amendment3` to `amendment9`, `_class_and_windows`, `_fixes`, `_long_source`,
  `_review_and_causes`. A kept behaviour that only these files test (authorize and profile refusals,
  `preflight`, the frozen container flags) is re-pointed only if no kept file already covers it.
- **Changed** (14,195 lines in 34 files, about 3,000–5,000 of them removed):
  - Harness files that run the checked route because the variable is absent (`test_harness_amendment10`,
    `_amendment10_kinds`, `_amendment11`, `_amendment12`, `_sections`, `_second_live_correction`,
    `_budget_scope_a10`): checked-route cases are deleted; a case of kept behaviour that fails after the
    deletion is re-pointed at the passes route (authorize, profile and layer refusals, `preflight`, the
    container flags, `diagnostics_mode`, `Keeper`, `sweep`, the Docling receipt binding, media consent, the
    `docling_*` reasons, N on decimal references).
  - `test_harness_spec095`, `_part_i`, `_size`: their route-variable fixtures go; AC-1's route-switch
    cases go.
  - `test_door`, `test_door_models`, `test_door_http`, `test_local_document`, `test_smaller_corrections`,
    `test_section_evidence`, `test_speech_seam_note`, `test_speech_wire`, `test_docling_default`,
    `test_model_config*`, `test_model_roles`, `test_scenario_helpers`, `test_describe_request`,
    `test_host_vocabulary`: cases of the removed routes go; the rest stay.
  - Files that import or call removed names, where only those cases go: the reverify family
    (`test_docx_pictures`, `test_docx_readings`, `test_docx_trace_sample`, `test_docx_review`,
    `test_image_inert`, `test_image_review`, `test_image_reader`, `test_pptx_native`, `test_sheet_trace`,
    `test_visual_structure`), `test_visual_evidence` (`attach_visual_evidence`), `test_fragment_metadata`
    (`build_fragment_metadata`), `test_compact_wire` (`compact_index`), `test_docling_media_trial`
    (`speech_role`), `test_status_routes` (`text_role`).
- **Fixtures.** Deleted: `harness_a5` to `harness_a9` (about 86,900 lines of recorded data),
  `earlier_v4`, `earlier_results.json`, `parts_refusals.json`, `line_cut_windows.json`,
  `literal_rule_cases.json`, `pdf_fact1`. **Kept**, because search's and the graph's tests read them:
  `speech_v2`, `speech_v3`, `speech_v5`, `text_v4`, `text_v6`, `pdf_facts`, `pdf_facts_v2`, `pptx_v6`.
  They become frozen bytes: nothing writes them again. `harness_a10` and `harness_a11` stay
  (`test_docling_holds_a10`, `test_harness_amendment10`, `_amendment11` read them).
- **New tests** (few, to the point): AC-2, AC-3, AC-4, AC-5, AC-6 below.
- **Scenarios** (`scenarios/`): the drivers that import removed modules, `check_sections.py`,
  `semantic_text_audit.py` and `speech_egress_audit.py`, are deleted; `check_t021_selftest.py` (imports
  `text_fragments` at lines 276 and 288) and `check_text_acceptance.py` (patches `door_steps.BUDGET_TERMS`,
  line 517) are deleted too, or lose those cases. Drivers that pass a retired variable
  keep running, because B4 ignores it. Recorded scenario files (`*.md`) are records and stay.

### B7 · What must keep working

Conversion of every kind by its reader or by Docling (the readers import Docling's parsers), speech
transcription and the stored whisper base, the passes route on text and media, the graph's extraction and
its loading of `model_config` by path, search (embedding, rerank, answer) and its reading of every stored note
format, the server's and the web's processing words, and the Models page.

The graph's `apps/graph/tests/test_harness_runtime.py` loads this module's `harness_broker.py` and
`harness_worker.py` by path when `KOS_GRAPH_ENRICH_RUNTIME` is set and asserts the constants B1 marks as
pinned. Without the variable it skips, so AC-9 runs it with the variable set.

### B8 · The live check

On the deployed instance (profile `owner`, layer `owner`, ceiling USD 2.00), started from its launch
settings after the orchestrator removed `MEMORY_OS_DSH_ENRICH_ROUTE` from them.

Precondition: the instance's `text` egress rule to the pinned provider has `sources = "all"`. If it lists
sources instead, the item ends `skipped / egress_not_allowed` (`source_refused`) for a reason that is not the
build's, and adding the digest needs the owner's word for that models-file change. The invented file's note
stays in the owner's store.

1. Restart the instance on the built code.
2. Place one invented text file of about 2 KB (synthetic content, no names of real people) in its watched
   folder.
3. Read the service log for that item and the note over the door.

Expected: `HARNESS_ROUTE_SELECTED mode=passes reason=-`, at least one `HARNESS_PASS_ENDED`, one
`HARNESS_PASSES_DECIDED`, a `done` result with `described`, and a note with `enrich_format_version: 1`. No
`HARNESS_ROUTE_SELECTED mode=checked`, no `STRUCTURE_*`, `HARNESS_ATTEMPT_*`, `HARNESS_REVIEW_*`,
`DESCRIPTION_BUDGET`, `DIRECT_SUMMARY_*`, `TEXT_SYNTHESIS_*`, `TEXT_SOURCE_REVIEW_*`, `TEXT_EDITORIAL_*`,
`TEXT_GUIDE_*`, `TEXT_NOTE_PACKAGED`, `SECTION_MODEL_*` or `SPEECH_GUIDE_*` line anywhere in the log since the
restart. (`TEXT_NORMALIZED` and `TEXT_EXTRACTED` are the kept TXT reader's and do appear; so does
`HARNESS_ATTEMPT_MEASURED`, the passes route's measurement of each pass, kept by SPEC-095 part I — the
`HARNESS_ATTEMPT_*` above means the checked route's attempt lines.) Cost: about USD 0.01–0.07, within the task's USD 3. Evidence: counts, codes and the
file's digest only.

### B9 · Records the Implementer updates

- The module's `AGENTS.md`, sections "The passes route of the Harness describe" (the only route, no
  variable), "Read visual pages and enrich the header" (text-role requests, the structure call), "Read TXT
  and Markdown through the watcher" (the text role, the direct summary), "Read watched speech" (the
  speech-text variables and `guide_wire.read_note`), "The models file" (the job list, the retired
  variables) and "The Docling default route" (the earlier-Enrich exception).
- `docs/architecture/MAP.md`: the removed modules and the moved `read_verified_input`.
- The one-line notes on SPEC-081, SPEC-095 and SPEC-093 (What we build).

**Amendment 2026-12-10 (build finding, SPEC-097 round 3).** A top-level header text value (`title`, `author`, `date`, `summary`) that holds U+0085, U+2028 or U+2029 is written as a JSON string, because YAML reads those characters back as a space and the note failed to restore. A note without them is written byte for byte as before.

## Acceptance criteria

The offline criteria use the stub of `test_harness_spec095.py` (its class `Run`, whose `generate` returns a
given answer and cost); the Implementer lifts it into a support module if a second file needs it.
Fail-before means the criterion's test fails on today's code.

### AC-1 · The removed code is gone and nothing imports it

- **Verified by:** a one-off command recorded in the task's work log, not a kept test: a `python -c` that
  imports every module under `src/memory_os`, and a `grep` for the names below.
- **Passes when:** no file of B1's "whole modules" exists; no module under `src/` names `route_mode`,
  `ROUTE_ENV`, `structure_step`, `text_role`, `direct_role`, `speech_role`, `UnitCancelled`,
  `earlier_describe`, `summarize_speech`, `enrich_text` or `direct_summary` (the retired-job list of B4
  excepted); every remaining module imports.
- **Trace:** none.

### AC-2 · Without a profile every kind is skipped with a stated reason, and nothing is sent

- **Verified by:** a door test with no `MEMORY_OS_DSH_PROFILE`, a models file that also declares
  `enrich_text` and `summarize_speech`, and one text, one PDF (Docling receipt) and one media item; the
  transport and `generate` stubbed to fail if called.
- **Passes when:** each item ends `skipped / model_not_configured`; zero model requests and zero container
  starts; `status.models.text` is false. Fail-before: yes (today text takes the earlier route).
- **Trace:** per item `HARNESS_NOT_PUBLISHED reason=model_not_configured harness_reason=profile_missing` and
  `MODEL_JOB_NOT_RUN job=harness_generate`.

### AC-3 · Media a profile does not admit is skipped, and its `again` is refused

- **Verified by:** profile `synthetic` on an owner-layer file with a transcript rule; one media item; then
  `again step=describe`.
- **Passes when:** `skipped / model_not_configured`, `harness_reason=media_not_allowed`, nothing sent; the
  `again` answers 409 `model_not_configured`. With profile and layer `owner` and no `transcripts` rule, the
  item ends `skipped / speech_text_not_authorized` and the `again` answers 409
  `speech_text_not_authorized`. Fail-before: yes (today the speech guide runs).
- **Trace:** `HARNESS_NOT_PUBLISHED` with that `harness_reason`; `again` `REFUSED` with that `reason`.

### AC-4 · Every describe takes the passes route, whatever the route variable says

- **Verified by:** one 3 KB invented text described under profile `synthetic` with the variable absent,
  `passes`, `checked` and empty.
- **Passes when:** all four run `harness_passes.run` (the stub records the call), with a 1,800 s deadline, and
  publish the same note bytes. Fail-before: yes (absent and `checked` take the checked route today).
- **Trace:** `HARNESS_ROUTE_SELECTED mode=passes`, `reason=-` when absent, `route_variable_ignored` otherwise.

### AC-5 · An old models file still loads; the retired jobs are named

- **Verified by:** `config check` on a file that declares all three retired jobs (with `same_as` on one) and
  on a file without them; `config check` with `MEMORY_OS_TEXT_MODEL` set, once with that file and once with
  no file; once with `MEMORY_OS_DIRECT_TERRA_SUMMARY=1` and the file.
- **Passes when:** both files are valid (exit 0); the first names three retired jobs (`job_retired`) and its
  JSON has no row for them; `MEMORY_OS_TEXT_MODEL` is named `job_retired` with `variable=` and does not make
  the check fail, with or without the file; `MEMORY_OS_DIRECT_TERRA_SUMMARY=1` with the file is still refused
  `legacy_variable_with_file`. Fail-before: yes (today the retired jobs are configured and
  `MEMORY_OS_TEXT_MODEL` overrides `enrich_text`).
- **Trace:** the start's `MODEL_JOB_*` lines.

### AC-6 · The app says it in its words

- **Verified by:** the web unit tests of `processingWords` and the Models page; the server's
  `ModelConfigCheck` tests with `routes` of `none`.
- **Passes when:** `model_not_configured` reads "Enrichment is not set up on this server, so it isn't
  enriched."; no row or word for `speech_summary`, `enrich_text` or `direct_summary`; `job_retired` has a
  models word; a check answer with `text: "enrich_text"` or `media: "speech_guide"` is read as unknown.
- **Trace:** none.

### AC-7 · The passes route behaves as A describes

- **Verified by:** the kept passes tests (`test_harness_spec095`, `_part_i`, `_size`) with their route
  fixtures removed, and the re-pointed cases of B6.
- **Passes when:** all pass unchanged in their assertions, and `git diff` shows no change to
  `harness_passes.py`'s prompt constants (`RULES`, `CLASS_CONTRACT`, `FIELD_LIST`, `FIELD_LIST_MEDIA`,
  `EVIDENCE`, `DRAFT`, `REVIEW`) or to `draft_prompt` and `review_prompt`.
- **Trace:** as A8.

### AC-8 · The host vocabulary matches the code

- **Verified by:** `test_host_vocabulary` (its static scan) and the server's `PipelineResult` tests.
- **Passes when:** every reason the code emits is listed and none is listed that no code emits:
  `job_retired` added to `reasons`, `serviceReasons` and the words; `route_variable_ignored` added to
  `trace_only_reasons`; `direct_summary_needs_text_job` and `legacy_pair_mismatch` removed from `reasons`,
  `serviceReasons` and the words; `route_invalid` and `earlier_describe_route` removed from
  `trace_only_reasons`.
- **Trace:** none.

### AC-9 · What must keep working still works

- **Verified by:** the full module suite once before the live check (tests only to the point otherwise); the
  graph's suite with `KOS_GRAPH_ENRICH_RUNTIME` naming the built `src/memory_os`, and search's suite; the
  server and web suites.
- **Passes when:** all pass. In particular conversion of every kind, Docling's `docling_*` failures under the
  profile, picture conversion through the page role's describe mode, speech transcription, the graph's
  `extract_graph_allows` and its pins of the broker and worker constants (B7), and search's reading of
  `speech_v5`, `text_v6` and `pdf_facts_v2`.
- **Trace:** none.

### AC-10 · Live: one invented file is enriched by passes on the deployed instance

- **Verified by:** B8, by a separate Verifier, through the door and the log.
- **Passes when:** as B8's "Expected"; spend within USD 0.10.
- **Trace:** B8's lines, quoted as counts and codes.


## Scope of change

May change:
- `apps/mdfy-pipeline/src/memory_os/`: the files of B1 and B4–B5; new `converters/docling_input.py`.
- `apps/mdfy-pipeline/tests/` and `tests/fixtures/` as B6, `tests/conftest.py` included;
  `apps/mdfy-pipeline/scenarios/` the five drivers of B6.
- `docs/models.example.toml` at the repository root (B4).
- `apps/server/src/ModelsRoutes.ts`, `ModelConfigCheck.ts`, `PipelineResult.ts` (`serviceReasons` only) and
  their tests; `apps/web/src/models.ts`, `processingWords.ts` and their tests.
- The module's `AGENTS.md`, `docs/architecture/MAP.md`, and the one-line notes in SPEC-081, SPEC-095 and
  SPEC-093.

Must not change:
- The passes route's prompts, checks, bounds, caps and note bytes (A3–A6); the broker and worker constants
  the graph pins (B1, B7); `DESCRIBE_PROMPT`.
- The graph and search modules; the server's note readers; the stored notes of any workspace.
- The models-file format apart from B4; egress, consent and layers.
- Any launch setting outside this repository (the orchestrator's).

## Estimate

- Source: about 11,200 lines of 45,837 (6,379 in whole modules, about 4,800 in kept ones); a range of
  10,000–11,500 until the build confirms the parts of `harness_validation.py`.
- Tests: about 25,000–27,000 lines of 54,409, plus about 86,900 lines of recorded fixtures.
- This is a target, not a criterion and not a test: the Implementer records `wc -l` of `src/` and `tests/`
  before and after in the work log. Below 9,000 source lines or 20,000 test lines removed, the work log
  names what was kept and why.

## Open questions

2026-12-10: read by a Verifier (Opus) and corrected for 16 findings, 6 of them blocking
(the evidence kept outside the repository); the delta check (`READING-2.md`) set it ready.

None open. The three questions of the draft are closed:
- [non-blocking] **1. Installs without a Harness profile.** Answered by the owner on 2026-12-10, in
  translation: "Convert and search, no Enrich". Built as B2.
- [non-blocking] **2. The `harness_review` job.** Default kept: `authorize` still requires it, though no
  pass calls it, so no models file changes. Not asked of the owner.
- [non-blocking] **3. Old notes.** Answered by the owner on 2026-12-10, in translation: "Keep as they are".
  Stored notes of the earlier Enrich, the speech guide and the checked route are not re-described; the
  server and search keep reading them; the Python offline reader `guide_wire.read_note` goes.

## Amendment 2026-12-12 · The Enrich broker sends to the provider the models file declares, settles on that provider's declared cost, and reports a 403 and an exhausted allowance

The owner moved DeepSeek V4.1 Flash to the OpenCode Go subscription (product decision 392, 2026-12-12).
[DEC-085](../decisions/DEC-085-flash-jobs-follow-the-provider-the-models-file-declares-and-caps-settle-on-its-declared-cost.md)
records how. [SPEC-064's sixth amendment](SPEC-064-one-models-file-per-instance-with-keys-by-reference-and-declared-egress.md)
gives the rest:
- the provider fields `session_header`, `settled_cost` and `drawn_allowance`, and the zero rule;
- the `messages` protocol;
- the user agent `knowledge-os/1.0`;
- the route rule `harness_recipient(eff, name)`, and the recipients `serve` stores at its start.

This amendment is the Enrich side: `harness_enrich`, `harness_worker`, `harness_broker` and `harness_passes`. It was
checked in the code at `d95d090`; line numbers are of that revision.

Architect's corrections of 2026-12-12, after the Verifier's reading of the draft:
- Blocking 2: E1 calls `harness_route(environ, name)`.
- Blocking 3: every new refusal rule applies only to a recipient without the upstream pin. On OpenRouter a 403 stays
  `502 upstream` with the Harness's retry, as today; AC-12 and AC-14 check that.
- Non-blocking 5: the pinned branch is OpenRouter's exact URL (SPEC-064).
- Non-blocking 6: `cause` takes the relays' code form.
- Non-blocking 7: exhaustion is decided by a known code or a `Retry-After` over 60 s, with one resend before the latch.
  A 429 with neither is a rate limit.
- Non-blocking 8: the worker mapping (a) to (c).
- Non-blocking 9: a refusal answered before any body settles at 0.
- Non-blocking 10: the doubled-hours claim and AC-15's inequality are dropped.
- Non-blocking 11: AC-13 is decidable and drives the settlement.
- Non-blocking 14: the broker's dead `review` and `structure` modes are removed.
- Non-blocking 16: an exhausted allowance has its own reason and plain words.
- Live check, AC-15: the booked spend is compared with the rows' sum within their rounding, not for equality. A
  live description of 46 rows settled 0.028441 against a logged sum of 0.028438.
- Pre-commit review, AC-16: the route rule refuses loopback stubs, so AC-16 is decided offline, at `serve`'s start
  and `authorize`, on two invented HTTPS hosts, with a recording upstream at the broker.
- Pre-commit review, the 429 race: the latch is per request. Only a request's own resend failing with another
  exhaustion signal latches, under the broker's lock, so a lead and a helper signalled at once never latch each other.
  The latch is checked before sending and after the wait, and a request it stops settles at 0. AC-14 gains runs 6
  and 7.
- Pre-commit review: E1 no longer calls the route rule per description. The recipients are computed once at start,
  from the load that resolved the keys, and AC-16 checks that an edit of the file after the start changes neither the
  recipient nor the key.
- Second reading, blocking 1: the first exhaustion signal is logged under its own reason,
  `provider_allowance_signal`, which is never an attempt's cause. A resend that succeeds therefore never ends an
  attempt as `harness_provider_allowance`; AC-14 gains that case.

### E1 · Who may enrich: the route row of A1

A1's row "The route is the pinned provider route" now reads:
- **At start.** `serve`, from the one load that resolves the keys and judges the egress (`roles.effective`),
  computes `model_config.harness_recipient(eff, "harness_generate")` and `(eff, "harness_review")` once, and stores
  both answers with that configuration (SPEC-064's sixth amendment).
- **Per description.** `authorize` reads the two stored answers; it never reads the models file or calls
  `harness_route`.
  - Both must be admitted and give the same recipient, else the item is `skipped / egress_not_allowed`,
    `route_refused`, as before.
  - The key is `eff.keys[recipient["provider"]]`, from that same load; egress and consent are judged on that load
    too. So one provider's key can only go to the address the same load gave that provider.
- **A changed file** takes effect only at the next start.

`Keys` carries the recipient beside the key and `prices`. `harness_enrich.ENDPOINT` and `ROUTE` go: the table now
lives in `model_config.HARNESS_PINNED_REQUEST`. `harness_enrich.MODEL` stays, and is still the model a note records
(`render_note`, the stage's `describe_model`), so no note byte changes. The log names the provider (E5).

### E2 · The broker's recipient

- **The control line.** The host puts `recipient` (the `harness_route` answer, unchanged) on the broker's control
  line, beside the key.
  - The broker refuses a control line without one, or with a value outside these forms, with `error reason=input`:
    - `provider`: the models file's provider-name form;
    - `scheme`: `https`, or `http` only to `127.0.0.1` or `::1` (the host never sends that; tests use it);
    - `host`: a DNS name of at most 253 characters;
    - `port`: 1 to 65535;
    - `path`: printable ASCII of at most 256 characters, ending `/messages`;
    - `model`: the models file's model form;
    - `session_header`: `x-[a-z0-9-]{1,40}` or null;
    - the two path lists: 1 to 3 segments of `[a-z_]{1,32}`.
  - The attempt then ends `harness_broker_unavailable` as today.
- **The broker's one mode.** The broker's only mode is `generation`. The modes `review` and `structure` (`_review`,
  `_structure`, `REVIEW_LIMIT`, `STRUCTURE_LIMIT`) have no caller at `d95d090` and still name `openrouter.ai`; they are
  removed. A control line for either now exits `error reason=input`.
- **The worker never sees the recipient**, and the recipient is fixed for the attempt. The broker still accepts from
  the worker only the models `deepseek/deepseek-v4.1-flash` and `deepseek-flash`, and rewrites them.
- **The request.** As today (A3, the passes runtime), with these changes:
  - `model` is the recipient's;
  - `provider` (the constant `PROVIDER`, with `only` and `max_price`) is sent only when `upstream_pin` is true;
  - the session goes in the body as `session_id` only when `session_header` is null; otherwise it goes in that header
    and not in the body;
  - `thinking: {"type": "disabled"}` and `max_tokens` as today.

  Headers: `Authorization: Bearer <key>`, `Content-Type`, `anthropic-version: 2023-06-01`, `User-Agent:
  knowledge-os/1.0`, and the session header when declared. Nothing else.
- **The session** is today's: one random UUID per `generate` call, that is per pass, the same on every request of the
  pass (lead and helpers).
- **The answer.**
  - The upstream claim (`provider` in an event) is judged against `PROVIDERS` only when `upstream_pin` is true, as
    today. Otherwise it is not judged, and the outcome row's `provider` is null.
  - The usage fields are read from every event's `usage`, the last value seen winning, as today.
  - `cost` is now the number at the recipient's `settled_cost` path (`["cost"]` is today's `usage.cost`), and
    `allowance` the number at `drawn_allowance`. Each is taken only when it is a finite number from 0 to below 10, as
    `_number` does now. For a recipient whose `settled_cost` is not `["cost"]`, a `cost` of 0 while `output_tokens` is
    above 0 is not taken (SPEC-064's zero rule).

### E3 · Money

- **A completed request** settles at its `settled_cost` figure.
- **A request answered 200 whose figure is missing**, out of form, or not taken (above) is charged the ceiling
  formula, as an answer without a cost is today. The broker never reads `usage.cost` for a recipient whose
  `settled_cost` names another field: on Go `usage.cost` is 0.
- **A recipient without the upstream pin, answered before any body.** A request it answers with a status other than
  200 and no body streamed settles at 0: the outcome row has `cost_usd` 0 and `charged_upper_usd` 0. Nothing was
  generated, so an exhausted allowance cannot spend the day's ceiling. On OpenRouter (`upstream_pin` true) such a
  request settles as today.
- **A request refused by a latch (E4)** is refused before its reservation: it writes no `request` row and is charged
  nothing.
- **What settles on that figure.** Everything that settles on the broker's outcome rows does:
  - the attempt's limit;
  - the description's cap of USD 0.50 (`DESCRIPTION_CAP_USD`);
  - the day's ceiling `MEMORY_OS_DSH_PILOT_CAP_USD` (`_reserve`, `ceiling_left`).

  Under Go it is the list price of the work, so the caps bound the same work as on OpenRouter. The allowance drawn is
  logged and bounds nothing here (Go's own limits do, E4).
- **Reservations.** A recipient with `upstream_pin` false has no `listed_prices` (the models file cannot declare
  them, SPEC-064's sixth amendment). So every request is reserved at the ceiling price (`CEILING_PRICE`, USD 0.30 and
  1.20 per million), as today without the table. A settled figure above its reservation is logged
  `reservation_short`, as today.

### E4 · Refusals: stable reasons, and what fails

**Upstream pin true (today's OpenRouter route).** Unchanged. Every status other than 200 is `denied reason=upstream`
with a reply of 502, or R6's context refusal; nothing is latched and nothing is resent. A 403 and a 429 included.

**Upstream pin false.** Each upstream answer is read in this order:
- A **short 429** has a `Retry-After` that is an integer of 1 to 60 seconds.
- An **exhaustion signal** is a 429 from a recipient that declares `drawn_allowance`, with either a `Retry-After`
  integer above 60, or a `cause` in `ALLOWANCE_CAUSES` (`insufficient_quota`, `billing_hard_limit_reached`,
  `credit_balance_exhausted`: the graph's `QUOTA_CODES`, kept equal by the runtime pins test).

| Upstream answer | Broker row | Broker's reply to the worker | The attempt | The description |
|---|---|---|---|---|
| HTTP 403 | `denied reason=provider_refused status=403 permanent=true`; latched | 403 `provider_refused`; every later request of the attempt is refused the same way before its reservation, not forwarded | ends `harness_provider_refused` | ends at once, no further pass, nothing published: `failed / model_refused`, `harness_reason=harness_provider_refused` |
| a short 429 | `denied reason=rate_limited status=429 permanent=false` | 429 with that `Retry-After`; not latched | goes on; the Harness's own retry may succeed; if the attempt ends on it, `harness_upstream` as today | as today |
| an exhaustion signal on a request's first send | `denied reason=provider_allowance_signal status=429 permanent=false` | none yet: the broker holds that request, waits `ALLOWANCE_RETRY_SECONDS` (30 s), checks the latch, and sends the same body once more under the same reservation; it then answers the worker by this table for that resend's answer. With fewer than 30 s left before the attempt's deadline it does not resend, and the signal latches as a failed resend's would | goes on | as today |
| an exhaustion signal on that request's own resend | `denied reason=provider_allowance status=429 permanent=true`; latched, under the broker's lock | 400 `provider_allowance` (`invalid_request_error`, so the Harness does not retry); every later request is refused the same way | ends `harness_provider_allowance` | ends at once, nothing published: `failed / model_allowance`, `harness_reason=harness_provider_allowance` |
| any other 429 (no `Retry-After`, or an unreadable one, and no known code; or any 429 from a recipient without `drawn_allowance` that is not short) | `denied reason=rate_limited status=429 permanent=false` | 429 without `Retry-After`; not latched | as a short 429 | as today |
| 5xx, anything else | as today: `upstream` | 502 | as today | as today |

- **The latch is per request.** Each request that meets an exhaustion signal gets its own one wait and resend.
  - Only that request's own resend failing with another exhaustion signal sets the latch, under the broker's lock.
    A signal on another request's first send never counts toward it, so a lead and a helper signalled at the same
    moment each wait and resend, and neither latches the other.
  - The latch is checked under the lock before every send, a resend included, and again after the 30 s wait.
  - A request the latch stops is not sent and is answered `provider_allowance`. It settles at 0: before its
    reservation it writes no `request` row; held through a wait, its reservation settles at 0.
- **`cause`.** Each `denied` row of a 403 or a 429 carries `cause`. It is read from at most 16 KiB of the upstream
  body, never the message: the body's `error.code` when it is a string, else `error.type`, lower-cased, kept when it
  matches `[a-z][a-z0-9_]{0,29}`, else `-`. That form fits the pipeline relay's codes (`[A-Za-z][A-Za-z0-9_]{0,29}`)
  and the graph relay's (`[a-z][a-z0-9_.:-]{0,63}`), so no line is dropped.
- **The worker** (`harness_worker.py`):
  - (a) `BROKER_CAUSES` gains `provider_refused`, `provider_allowance` and `rate_limited`. The attempt's end table maps
    `rate_limited` to `harness_upstream` (as today's `upstream` maps a 429), `provider_refused` to
    `harness_provider_refused` and `provider_allowance` to `harness_provider_allowance`. The broker writes
    `provider_allowance` only with `permanent` true, that is only for a latch.
  - (a′) `provider_allowance_signal`, the first exhaustion signal, is not in `BROKER_CAUSES`. `_PilotBudget.receive`
    logs it and returns no reason for it, so it never becomes the attempt's `broker_reason`. A resend that succeeds
    leaves the attempt to end exactly as it would have without the signal: an unrelated non-zero exit ends as on
    `d95d090`, and never as `harness_provider_allowance`.
  - (b) The first `denied` row with reason `provider_refused` or `provider_allowance` and `permanent` true is kept as
    the attempt's **latched cause**, and no later row replaces it. A latched cause ends the attempt whatever the
    worker's exit status: it is checked after the worker ends and before `state.finish`, so a Harness that exits 0
    after the refusal still ends the attempt by it. Other causes keep today's rule: they end the attempt only on a
    non-zero exit.
  - (c) A latched refusal is refused before reservation (E3): no `request` row and no charge. Each such refusal still
    writes its `denied` row.
  - `_PilotBudget.receive` accepts the three new reasons and logs each as `HARNESS_MODEL_REFUSED` with `cause`.
- **The passes** (`harness_passes.py`). `EPOCH_STOPS` gains `harness_provider_refused` and
  `harness_provider_allowance`:
  - the first raises `HarnessFailure("model_refused", "harness_provider_refused")`;
  - the second raises `HarnessFailure("model_allowance", "harness_provider_allowance")`.

  Like the other epoch stops, a description already made by an earlier pass is not published. This is an accepted
  loss: the item is redone with `again`.
- **The new reason `model_allowance`** is a failure of enrichment. It joins:
  - `tests/fixtures/host_vocabulary.json`;
  - the server's reasons in `apps/server/src/PipelineResult.ts`;
  - the web's `processingWords.ts`, in `enrichmentFailed`, with the owner's words "the subscription's allowance for
    this period is used up; it resets later".
- **Not built: holding the queue** until an allowance resets. Every description that starts while it is exhausted
  fails the same way after its request and one resend, at no charge (E3), as descriptions do today once the day's
  ceiling is spent.

### E5 · The log

- `HARNESS_LEAD_INPUT` gains `provider`: the recipient's `provider`, the models file's name of `harness_generate`'s
  provider.
- `HARNESS_MODEL_OUTCOME` changes:
  - `cost_usd` is the settled figure (Go: the list cost);
  - `provider` is null where the upstream is not judged;
  - a new `allowance_usd`: six decimals, `-` when the recipient declares none or the answer gave none.
- `HARNESS_MODEL_REFUSED` gains the reasons `provider_refused`, `provider_allowance_signal`, `provider_allowance` and
  `rate_limited`, with `cause`.
- `HARNESS_NOT_PUBLISHED` gains `harness_reason=harness_provider_refused` or `harness_provider_allowance`.
- The new key `allowance_usd` joins the host relay's forms (`apps/server/src/PipelineProcess.ts`) with `cost_usd`'s
  form, and `tests/fixtures/host_vocabulary.json`. `cause` and `provider` are already codes there.

### E6 · What stays

- The graph's pins of B7 keep their names and values (`MODEL`, `PROVIDER`, `PROVIDERS`, the size and count bounds).
  `MODEL` and `PROVIDER` are now the OpenRouter route's values.
- The passes' prompts, checks, bounds, caps, times and note bytes.
- The worker's sandbox and image.
- `CEILING_PRICE`.
- The context refusal (R6).
- Every behaviour toward an OpenRouter recipient, apart from the `User-Agent` header.

### Acceptance criteria of the amendment of 2026-12-12

- **Offline criteria** drive the broker directly with a control line pointing at a loopback recording stub (the stub
  of SPEC-064's AC-7, made to stream Messages events), or the door with `generate` stubbed as AC-7 above does. A test
  may set `ALLOWANCE_RETRY_SECONDS` to 0.
- **Live criteria** use the synthetic stand of SPEC-064's sixth amendment, with the owner's Go key by file reference.

### AC-11 · Enrich admits the Go route and today's OpenRouter route, and nothing in between

- **Verified by:** door tests on invented text under profile `synthetic`, `generate` stubbed, with these models files
  of SPEC-064's AC-16:
  - (a);
  - (f);
  - (a) with `opencode_go_messages`'s `settled_cost` removed;
  - (f) with `request` removed;
  - (f) with `openrouter`'s `base_url` set to `https://openrouter.example/api/v1`;
  - (f) with `harness_generate`'s table replaced by the graph's lower-case table;
  - (a) with `harness_review` on another provider.
- **Passes when:**
  - (a) and (f) run the passes, and the stub saw a `recipient` equal to `harness_route`'s answer on the same file,
    with `upstream_pin` false and true respectively.
  - The other five end `skipped / egress_not_allowed` with `harness_reason=route_refused`, and the stub was never
    called.
  - The note of (a) records `deepseek/deepseek-v4.1-flash` as its model, byte-identical to (f)'s note of the same
    stubbed answer.
- **Trace:** `HARNESS_NOT_PUBLISHED reason=egress_not_allowed harness_reason=route_refused`; for (a),
  `HARNESS_LEAD_INPUT provider=opencode_go_messages`.

### AC-12 · The broker sends each request to the declared recipient with the declared headers and body, and OpenRouter as today

- **Verified by:** the broker in `generation` mode with a loopback stub recipient, run twice:
  - once with the Go form: `upstream_pin` false, `session_header` `x-opencode-session`, model `deepseek-v4.1-flash`;
  - once with the OpenRouter form.

  In each run a worker double sends two requests with model `deepseek-flash`. Then the OpenRouter form against a stub
  answering 403 to the first request and 200 to the second. Then control lines with mode `review` and `structure`.
- **Passes when:**
  - The Go form's requests reach the stub's path ending `/messages`, each with:
    - `User-Agent` `knowledge-os/1.0`;
    - one `x-opencode-session` equal to the control's session;
    - `anthropic-version`;
    - the key's SHA-256 as `Bearer`;
    - a body with `model` `deepseek-v4.1-flash`, no `provider` and no `session_id` key, and `thinking`
      `{"type":"disabled"}`.
  - The OpenRouter form's bodies equal, byte for byte, what `d95d090`'s broker builds from the same worker requests
    (`provider` with `only` and `max_price`, `session_id` in the body). Its headers are today's plus `User-Agent`.
  - The OpenRouter 403 gives `denied reason=upstream` and a 502 reply, as on `d95d090`, and the second request is
    forwarded and succeeds.
  - A control line without `recipient`, with `path` not ending `/messages`, or with mode `review` or `structure`,
    exits with `error reason=input`.
- **Trace:** the broker's `ready`, `request`, `outcome` and `denied` rows.

### AC-13 · Spend settles on the declared figure, never on Go's zero `usage.cost`, and the caps bind on it

- **Verified by:**
  1. The broker with the Go form against stubs streaming `message_delta` usage, in separate runs:
     - (a) `{output_tokens: 40, cost: 0, opencode: {list_cost: 0.0123, allowance: 0.0074}}`;
     - (b) `{output_tokens: 40, cost: 0}` with no `opencode`;
     - (c) `{output_tokens: 40, cost: 0, opencode: {list_cost: 0, allowance: 0}}`;
     - (d) a 403 before any body, followed by a second worker request.
  2. The OpenRouter form with `{cost: 0.0042, opencode: {list_cost: 9}}`, then with a 403 before any body.
  3. (e) The `request` and `outcome` rows of (a) fed to `_PilotBudget.receive` inside `_reserve` under profile `owner` with
     `MEMORY_OS_DSH_PILOT_CAP_USD=0.20`, as `tests/test_harness_budget_scope_a10.py` drives it.
  4. (f) `harness_passes.run` on an invented text, with `generate` replaced by a double. Per pass, the double enters
     `_reserve`, feeds `_PilotBudget.receive` one Go-form `request` row and its `outcome` row carrying the pass's list
     cost (the row shapes of (a)), and returns a valid changed description. Two runs:
     - profile `owner`, cap 0.20, each pass 0.16, then a second item in the same process;
     - profile `synthetic`, cap 10, each pass 0.24.
- **Passes when:**
  - (a): `cost_usd` 0.0123, `allowance_usd` 0.0074, `charged_upper_usd` 0.0123.
  - (b) and (c): `cost_usd` null and `charged_upper_usd` equal to the ceiling formula of the request's size and
    `max_tokens`.
  - (d): the 403's outcome has `cost_usd` 0 and `charged_upper_usd` 0, and the second request writes no `request`
    row.
  - The OpenRouter rows: `cost_usd` 0.0042 with `allowance_usd` `-`, and for the 403 the ceiling formula, as on
    `d95d090`.
  - (e): the process total `PILOT_CHARGED` after the block is 0.0123.
  - (f), owner run: pass 1 describes, pass 2 does not start (0.03 of the ceiling left, below `MIN_CEILING`), and the
    description is published with `HARNESS_PASSES_DECIDED reason=ceiling_low passes=1 settled_usd=0.160000`. The second
    item ends `failed / model_budget`, `harness_budget`, with `passes=0`.
  - (f), synthetic run: passes 1 and 2 describe, pass 3 does not start (USD 0.02 of the cap left), and the item is
    published as `described_capped` with `HARNESS_PASSES_DECIDED reason=description_cap passes=2 settled_usd=0.480000`.
- **Trace:** `HARNESS_MODEL_OUTCOME cost_usd=0.012300 allowance_usd=0.007400`, `HARNESS_PASSES_DECIDED`.

### AC-14 · A 403, a short 429, a rate limit and an exhausted allowance are told apart and end as E4 says, and OpenRouter keeps today's handling

- **Verified by:** the broker with the Go form against a stub, in separate runs:
  1. 403 with body `{"error":{"type":"forbidden"}}`, then a second worker request;
  2. 429 with `Retry-After: 5`, then 200;
  3. 429 with no `Retry-After` and body `{"error":{"type":"rate_limit_error","message":"…"}}` twice, then 200;
  4. 429 with `Retry-After: 3600`, then 200 to the resend;
  5. 429 with body `{"error":{"code":"insufficient_quota"}}` to the request and to its resend, then a second worker
     request;
  6. two worker requests at once (a lead's and a helper's), each answered 429 `Retry-After: 3600`, and each resend
     answered 200;
  7. two worker requests at once, each answered 429 `insufficient_quota`; the first one's resend is answered
     `insufficient_quota` again, and the second one's wait ends after that.

  Then runs 1 and 5 against a Go-form recipient without `drawn_allowance`, and against the OpenRouter form. Then door
  runs of one invented text under profile `synthetic`: with the stub of run 1, once with the worker double exiting 1
  and once exiting 0; with the stub of run 5; and with the stub of run 4 whose worker double, after the resend has
  succeeded, exits 1 with no other broker refusal. Then the web's words test for `model_allowance`.
- **Passes when:**
  - Run 1: `provider_refused` latched, `cause=forbidden`; the second request is refused 403 with no `request` row and
    no upstream request.
  - Run 2: `rate_limited`, `permanent=false`, reply `Retry-After: 5`; the next request is forwarded and succeeds.
  - Run 3: two `rate_limited` rows with `cause=rate_limit_error`, no resend by the broker, and the third request
    succeeds.
  - Run 4: one `provider_allowance_signal permanent=false` row; the stub records the resend; the worker gets the 200
    stream; one `outcome` row.
  - Run 5: `provider_allowance_signal permanent=false`, then, when the request's own resend fails with the same
    code, `provider_allowance permanent=true`; both rows `cause=insufficient_quota`. The reply is 400, and the second
    worker request is refused with no upstream request and no `request` row.
  - Run 6: two `provider_allowance_signal` rows, two resends recorded, no `provider_allowance` row, no latch; both
    requests get the 200 stream.
  - Run 7: the first request's resend latches (`provider_allowance permanent=true`). The second request, checked
    after its wait, is not resent and is answered `provider_allowance`. Its outcome row has `cost_usd` 0 and
    `charged_upper_usd` 0, and the stub records exactly three requests.
  - No row holds message text.
  - Without `drawn_allowance`: run 1 is as above; run 5 gives two `rate_limited` rows, no resend and no latch.
  - On the OpenRouter form, runs 1 and 5 give `denied reason=upstream` with 502, no latch and no resend, as on
    `d95d090`.
  - The 403 door runs both end `failed / model_refused` (`harness_provider_refused`) after one pass. The run-5 door
    run ends `failed / model_allowance` (`harness_provider_allowance`). None of them starts pass 2 or publishes a
    note.
  - The run-4 door run with the later exit 1 ends that attempt as `d95d090` ends a non-zero exit with no broker cause.
    No `harness_provider_allowance` and no `model_allowance` appear in its log or its stage.
  - The web shows "the subscription's allowance for this period is used up; it resets later" for `model_allowance`.
- **Trace:** `HARNESS_MODEL_REFUSED reason=provider_refused|rate_limited|provider_allowance_signal|provider_allowance
  cause=…`,
  `HARNESS_NOT_PUBLISHED`.

### AC-15 · Live on Go: an invented text and an invented recording are described on the synthetic stand

- **Verified by:** a separate Verifier on the synthetic stand with the Flash jobs on Go (SPEC-064's sixth amendment,
  layer `synthetic`, a `transcripts` rule naming `opencode_go_messages`). Place one invented Markdown of about 3 KB,
  then one invented short recording; follow both through the door and the log.
- **Passes when:**
  - both end `done` with a description;
  - every `HARNESS_MODEL_OUTCOME` has status 200, `provider` null, `cost_usd` above 0, `allowance_usd` above 0, and
    `output_capped` false;
  - there is no `HARNESS_MODEL_REFUSED provider_refused`;
  - the description's booked spend (`HARNESS_PASSES_DECIDED settled_usd`) differs from the sum of its outcome rows'
    `cost_usd`, as logged, by at most (n + 1) × 0.0000005 in absolute value, where n is the number of rows. That is
    half of 0.000001 for each row's rounding and for the settled figure's own: the settled figure sums unrounded
    values. For example, 46 rows allow 0.0000235.

  Spend within USD 0.10 at list price.
- **Trace:** `HARNESS_LEAD_INPUT provider=opencode_go_messages`, `HARNESS_MODEL_REQUEST`, `HARNESS_MODEL_OUTCOME`,
  `HARNESS_PASSES_DECIDED`.

### AC-16 · The recipient and its key are fixed at start; an edit of the file takes effect only at the next start

- **Verified by:** offline, at the level of `serve`'s start and `authorize`, on two declared-branch models files of
  the synthetic layer:
  - F1: SPEC-064's AC-16 file (a), with `opencode_go_messages`'s `base_url` `https://a.example/v1` and a key file
    holding invented key K1;
  - F2: the same provider name, its `base_url` `https://b.example/v1`, and a key file holding invented key K2.

  The steps:
  1. Load F1 as `serve`'s start does, and call `authorize` for one invented text.
  2. Replace the file in place with F2, without a new load, and call `authorize` for a second text.
  3. Load again, as a restart does, and call `authorize` for a third.
  4. At the broker, run each of the three descriptions' control lines in `generation` mode with a recording upstream
     (the broker's connection patched to record, never to connect). It records each request's host and the SHA-256
     of its `Authorization` value.
- **Passes when:**
  - The first two `authorize` calls give the recipient host `a.example` and K1's key (equal SHA-256), and the third
    gives `b.example` and K2's key.
  - The recording upstream shows `a.example` with K1's SHA-256 for the first two descriptions, and `b.example` with
    K2's for the third. No request pairs a host with the other file's key.
  - `MODEL_CONFIG_LOADED` appears once per load (twice in all), and never on an `authorize` call.
- **Trace:** `MODEL_CONFIG_LOADED` once per load; `HARNESS_LEAD_INPUT provider=opencode_go_messages` per description.

### Scope of change of the amendment

**May change:**
- `src/memory_os/harness_enrich.py`: `authorize`, `Keys`; `ENDPOINT` and `ROUTE` removed;
- `harness_worker.py`: the control line's `recipient`, `BROKER_CAUSES`, the end table, the latched cause,
  `_PilotBudget.receive`, the lead-input event;
- `harness_broker.py`: E2 to E4; the `review` and `structure` modes removed;
- `harness_passes.py`: `EPOCH_STOPS` and their mapping;
- `tests/fixtures/host_vocabulary.json`: `allowance_usd`, `model_allowance`;
- in the server, `apps/server/src/PipelineProcess.ts` (the form for `allowance_usd`) and `PipelineResult.ts`
  (`model_allowance`), with their tests;
- in the web, `apps/web/src/processingWords.ts` and its test;
- tests, `tests/test_harness_spec095_part_i.py`'s AC28-4 test among them: it drops its calls of the two removed modes
  and keeps the rest;
- the module's `AGENTS.md` ("The passes route of the Harness describe") and map.

`model_config.harness_recipient` and the stored recipients are SPEC-064's sixth amendment; `serve`'s start, where
they are stored, may change with them (`src/memory_os/model_roles.py` or the module that holds `roles.effective`).

**Must not change:**
- the graph's pins of B7 (names and values);
- the passes' prompts, checks, bounds, caps, times and note bytes;
- the image and the sandbox flags;
- the broker's behaviour toward a recipient with `upstream_pin` true, apart from the `User-Agent` header.

### Open questions of the amendment

- [non-blocking] 1. Closed by measurement, 2026-12-12, with the owner's key on invented text.
  - Go's Messages root (`/inference/go/anthropic/v1/messages`) honours `thinking: {"type": "disabled"}`: the answer
    was one text block with `usage.opencode.tokens.reasoning` 0.
  - Without the field it returned only a `thinking` block, all 60 of 60 output tokens spent on reasoning and no text.
  - So E2's rebuild, which always sends `thinking` disabled, is enough; nothing here changes. A rebuild that ever drops
    the field would let reasoning eat the lead's 16,384 output tokens.
- [non-blocking] 2. The body and headers of a 429 for an exhausted allowance are not measured.
  - E4 decides exhaustion only by a long `Retry-After` or a code already known from other providers, and gives a 429
    with neither the rate-limit treatment. If Go's exhaustion carries neither, every request of a description is a
    rate limit: the Harness's retries run out, and the item fails `harness_upstream` at no charge, without the
    allowance words.
  - `cause` records the first real one; Go's own code then joins `ALLOWANCE_CAUSES` (one constant in each broker and
    in the graph's `QUOTA_CODES`).
- [non-blocking] 3. Whether Go's list cost doubles in its doubled hours is not measured. The caps settle on what Go
  reports; a figure above the ceiling-price reservation shows as `reservation_short`.
- [non-blocking] 4. Tool-use blocks, `cache_control` and the Harness's longest requests through Go's Messages root
  are not measured. AC-15 is their first live check.
- [non-blocking] 5. The broker holds the worker's request for up to 30 s before its one resend. Whether the Harness
  client's read timeout allows that is not measured.
  - If the client gives up, the broker still sends the resend and settles it, and the Harness retries.
  - The resend's own answer still decides: another exhaustion signal latches as E4 says, and the Harness's next
    request is then refused by the latch. So the outcome is the same, one request later.

## Amendment 2026-12-14 · A 401 is a refused key on every route (SPEC-109, part K)

E4 changes for status 401 only, on both routes: an upstream 401 is written `denied reason=key_refused status=401
permanent=true`, settles at USD 0, is latched like a declared provider's 403 (no later request of the attempt is
forwarded), and ends the description `failed / model_key_refused` (`harness_reason=harness_key_refused`), an epoch stop.
On the upstream pin every other status keeps E4's row "Unchanged". A run in which every pass that ran ended without output
on `harness_upstream` or `harness_upstream_stream` ends `failed / model_unreachable`, no longer `model_answer_invalid`.
[SPEC-109](SPEC-109-a-refused-key-is-named-and-no-harness-container-outlives-the-service.md),
[DEC-098](../decisions/DEC-098-a-refused-key-is-latched-and-named-and-upstream-faults-are-not-an-invalid-answer.md).

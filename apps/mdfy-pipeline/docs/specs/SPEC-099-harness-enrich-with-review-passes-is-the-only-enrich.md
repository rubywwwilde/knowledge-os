---
id: SPEC-099
title: Harness Enrich with review passes is the only Enrich; the checked route, the earlier Enrich and the direct summary are removed
roadmap: R-04
status: ready
created: 2026-12-10
updated: 2026-12-10
---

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

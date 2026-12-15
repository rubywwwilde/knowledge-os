# SPEC-114 AC-10: Enrich again from the stored base, live

Recorded scenario of the independent live check of AC-10 of
[SPEC-114](../docs/specs/SPEC-114-enrich-again-from-the-stored-base.md). Invented data only (the persona Dauren
Alzhanov), synthetic layer, DeepSeek V4.1 Flash on OpenRouter for the Harness jobs `harness_generate` and
`harness_review`, no `read_pages` job. Run on 2026-12-15 by an agent that did not write the change.

## Stand

- `$STAND`: a new data directory; `$STAND/root/models.toml` (mode 600, `layer = "synthetic"`, the key by file reference)
  with `mcp_enrich_again = true` and `mcp_spend_per_day = 0.50` on `harness_generate`; the second workspace made with
  `POST /workspaces` (`id` `second`) and no models file.
- Server on one port from the working copy of the change, web app built from the same copy into `$STAND/web`,
  `MEMORY_OS_DSH_PROFILE=synthetic`, `MEMORY_OS_DSH_PILOT_CAP_USD=0.20`, the Docling variables set, search off.
- Files (each under 2 KB of text) in `$STAND/watch`, added with `POST /folders`:
  A a DOCX, B and D TXT, C a 64 by 64 PNG of one colour.
- One configuration serves the four starts; the per-start fault is read from `$STAND/fault.env`.

## Steps and result

1. Start 1, `MEMORY_OS_FAULT=raise:<A>:describe`. Place A and C.
   - A: convert `done`, describe `failed / unexpected` (`FAULT_FIRED mode=raise`), no pass sent.
   - C: **not** `skipped / no_eligible_text`. Its base holds the notice "Picture 1 was not read" (58 eligible bytes), so
     it was described in 3 passes (USD 0.0064, `described`). The step's expectation for C did not hold on this stand.
2. Start 2, `raise:<D>:describe`. Place D. D: `ready_base / unexpected`. A and C stayed at epoch 0, not described again.
3. Start 3, `cap:<B>:describe`. Place B. `FAULT_FIRED mode=cap`, one pass (USD 0.0018), `ready / described_capped`,
   `base_kept=1`.
4. Start 4, no fault.
   - MCP, default workspace: `processing` shows `enrichAgain` on A, B and D and not on C. `enrich_again` on C is refused
     `not_allowed`. On D it is accepted (`epoch` null, `acknowledged` true); while D ran, `enrich_again` on A is refused
     `mcp_daily_limit` (limit 0.5, spent 0.5). D ended `described`.
   - MCP, second workspace: `enrich_again` naming A is refused `mcp_enrich_again_off`.
   - Browser: A's page shows the button; the click moves the panel to "Enriching; this is the note before enrichment.";
     a `fetch` of the same request got `409 digest_busy`; a request to `/w/second/processing/enrich-again` got
     `404 unknown_file`. B's page shows the button with the capped tooltip; after the click the panel showed the old
     capped note until the service opened B's epoch (it waited behind A's description in the single worker), then the
     plain base with the same sentence; both ended `described`. C's page shows no button.

## Checked in the store and the log (read-only)

- A, B, D: one `restarted step=describe` each; its convert unit ended `done` with route `reused`; no
  `CONVERT_ROUTE_SELECTED` after epoch 0; the new epochs are numbered from the store's event sequence (A 44, B 53,
  D 35), not 1.
- B's `BASE_REUSED` `base_note_sha256` equals B's provenance `note_sha256` before the click.
- A, B, D: `RESULT_COMMITTED reason=described`, `RESULT_VERIFIED`, `OUTCOME ok=true`.
- Ledger `enrich-again-mcp.sqlite3`: one row of 0.5, for D. No row from the clicks on A and B or from the refusals.
- C, the refused requests and the second workspace added no epoch; the second workspace's store holds no item.
- Summed `settled_usd` of every `HARNESS_PASSES_DECIDED`: USD 0.0517. No description ended `model_budget`.

## Recheck of 2026-12-15

Independent recheck of S4 after the fix (a capped version waiting behind another description is `queued`; the status line
sits in the Note head row; the recording tooltip omits the plain-base sentences). Stand `<stand>`, web app rebuilt from the
working copy into the stand's `WEB_DIR`, a real browser, invented TXT files only.

1. Two starts, `MEMORY_OS_FAULT=cap:<E>:describe` and then `cap:<F>:describe` (one digest per start). E and F each ended
   `ready / described_capped` after one pass (`FAULT_FIRED mode=cap`, `base_kept=1`). (A first F, placed under a digest
   computed before a last edit of its text, was not capped and was described in full; it was left unused.)
2. Start with no fault. E's page: "Enrich again" clicked; at once F's page: clicked. While F waited behind E, F's Note head
   row showed "Waiting to be enriched again. The note below is the current one until the description starts.", the capped
   note stayed below it, and there was no button. When F's epoch opened (about 40 s later) the head row said "Converted;
   enriching now." over the plain base, with the base's own remark "Enriching; this is the note before enrichment." at the
   foot; E showed the same pair. After the outcome the head row held only the title.
3. Store and log (read-only): E and F each have one new epoch (`restarted step=describe`; convert unit `reused`, no
   `CONVERT_ROUTE_SELECTED` after epoch 0), end `described`, `RESULT_VERIFIED`, `OUTCOME mode=again ok=true`. E's passes ended
   `unchanged`, F's `three_passes`. The second workspace's store holds no item.
4. Spend of the recheck: about USD 0.057 including the unused first F; no description ended `model_budget`.

## Second recheck

After the host kept the ask itself (waiting only for a version this host's click was accepted for), two new invented TXT
files G and H were capped (`cap:<G>:describe`, then `cap:<H>:describe`), the stand restarted with no fault and G then H
asked at once in one browser.
- H waiting behind G: the Note panel showed, right under its head, "Waiting to be enriched again. The note below is the
  current one until the description starts."; the capped note stayed below; no button. The folder's Processing column
  showed "Queued" with the cell title "Waiting to be enriched again."; G showed "Enriching"; every other file kept "Ready"
  and its usual title throughout. A second browser tab that had not asked showed H as "Ready" while it waited.
- H enriching: the column showed "Enriching"; the Note panel showed the plain base with the remark "Enriching; this is the
  note before enrichment." (the panel was re-opened by in-app navigation, so no head status line). Done: "Ready".
- Store and log: G and H each one new epoch (`restarted step=describe`, convert unit `reused`), `described`,
  `RESULT_VERIFIED`, `OUTCOME mode=again ok=true`. Spend about USD 0.032; no `model_budget`.

## Third recheck

After the host's record of an accepted ask moved to live by the service's epoch and job, two more invented capped TXT files
I and J were asked at once (I, then J).
- J waiting behind I: the Note panel's status line under the head read the long waiting sentence over the capped note, no
  button; the folder column showed J "Queued" (title "Waiting to be enriched again.") and I "Enriching". J's enriching
  state was not captured by screenshot (the poll came after its epoch had opened and closed).
- Store and log: I and J each one new epoch (`restarted step=describe`, convert unit `reused`), `described`,
  `RESULT_VERIFIED`, `OUTCOME mode=again ok=true`.
- After both ended, a full reload of the folder page showed all files "Ready" with no waiting text.
- One MCP `enrich_again` on a picture whose state is `ready` was refused `not_allowed`; no file showed waiting.
- Spend about USD 0.022; no `model_budget`.

---
id: T-040
title: Show every file and stage of the pipeline to a status screen
status: active
roadmap: R-05
created: 2026-11-24
updated: 2026-11-24
---

## Goal

An application screen can show, from the pipeline's contract alone, which files are in processing, which stage each is at, what is done and what still waits in the queue. The owner's direction on 2026-11-24 (his words): «выбрать … папку, подключить ее … запустить … конвейер по парсингу, чтобы можно было видеть, какие этапы, какие файлы в обработке, что сделано, что еще в очереди, какие этапы проходят файлы», and «предоставить Даниилу контракты именно». Found missing when the contract for the host maintainer was written from the code:
- no request lists all items with their state (five routes today, none lists);
- the queue's contents are not visible (`/v1/status` gives only a count; a queued submission is in memory and leaves no event);
- an item's state does not tell waiting from running (`convert.state = waiting / intake_unfinished` and `describe.state = waiting` cover both; only `workers` tells);
- a PDF converted with no text model is `final` with `describe` waiting `not_described`, while text and media in the same case are `skipped / model_not_configured`;
- the per-item log (`GET /v1/notes/{ref}/log`, planned in the design) does not exist.

## Acceptance criteria

Provisional until a short specification is written.

- [ ] One request lists every item with its stage states, including what is queued and in what order.
- [ ] Waiting and running are different states; a route without a model ends the same way on every route.
- [ ] One request returns one item's log.
- [ ] Checked live: a screen-like client (a script or the browser) follows a watched folder of invented files from queued to done.

## Evidence

## Work log

- 2026-11-24 · Orchestrator. Opened from the owner's direction and a contract review (contract kept outside the repository). A file the host filters out before the service is the format converters' part (converter contract).
- 2026-11-25 · Orchestrator. Started: the owner's priority for these days is the whole pipeline from intake to the enriched note, with status and errors on the screen and over an API, and the agreed set of formats (relayed, his words: «необходимо, естественно, отображать статус и иметь возможность отдавать его по API … Ошибки, падения тоже отображать»). Builds on T-041's view.
- 2026-11-25 · Architect (Claude Opus 5.5). Wrote [SPEC-031](../../docs/specs/SPEC-031-a-status-screen-sees-every-item-queue-and-log.md) (draft, 9 criteria, AC-8 live without a browser) and [DEC-031](../../docs/decisions/DEC-031-the-service-lists-its-own-work-and-reads-quietly.md): the service gains four body-less read routes (`/v1/items`, `/v1/items/lookup`, `/v1/queue`, `/v1/notes/{ref}/log`) with one row shape that tells queued, waiting, running and idle apart and gives the worker's order, attempts and lost units; a quiet header (`X-Log: failures`) drops a successful read's log lines; a PDF without a text role ends `skipped / model_not_configured` like the other routes; `PipelineView` gains `health`, `items`, `queue`, `log`, `changes`, `reprocess`, `recover`, and `states` costs one request. No new HTTP API: the owner's meaning of "по API" is the open question. Next: one Verifier reading.
- 2026-11-25 · Verifier (Claude Opus 5.5). Read SPEC-031 and DEC-031 once against the working tree: 2 blocking findings (the no-model rule's condition `describe NULL` also covers legacy PDF items and contradicts four kept checks; a submission being taken in vanishes from items, queue and lookup) and 6 non-blocking (SPEC-030 pointer; `lost` excludes the running unit and pre-schema-5 units; reprocess when not ready and its acknowledgment; `counts.failed`; AC-8 counts and attribution; file overlap with the format converters' work). Owner's answer Q-044 noted. Status stays `draft`.
- 2026-11-25 · Architect (Claude Opus 5.5). Answered the Verifier's reading of SPEC-031 (2 blocking, 6 non-blocking) in the text: a description is due after every done conversion (no rewrite of stored rows; changed checks listed); `taking_in` for the submission being hashed, `lookup` uses pending digests; `lost` excludes the running unit, pre-schema-5 units `unknown`; `reprocess` refused when not ready, returns at an acknowledgment hook; `counts` defined; AC-8 numbers and line count corrected; overlap with the format converters' work stated. Owner's Q-044 («Экран + MCP») recorded in SPEC-031 E and DEC-031. Correction in place: a pointer line under SPEC-030's title. Still `draft`.
- 2026-11-25 · Verifier (Claude Opus 5.5). Checked SPEC-031's corrected lines against the code: both blocking findings answered (a describe unit after every done conversion, ending `skipped / model_not_configured` before any source read, stored NULL rows unchanged; `taking_in` from the take-in until receipt, `lookup` reads pending digests), all six non-blocking answered. One non-blocking note left (the label of an existing final item re-submitted with the same content). SPEC-031 set `ready`.

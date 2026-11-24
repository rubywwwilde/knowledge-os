---
id: T-040
title: Show every file and stage of the pipeline to a status screen
status: backlog
roadmap: R-05
created: 2026-11-24
updated: 2026-11-24
---

## Goal

An application screen can show, from the pipeline's contract alone, which files are in processing, which stage each is at, what is done and what still waits in the queue. The owner's direction on 2026-11-24 (relayed by the product session, his words): «выбрать … папку, подключить ее … запустить … конвейер по парсингу, чтобы можно было видеть, какие этапы, какие файлы в обработке, что сделано, что еще в очереди, какие этапы проходят файлы», and «предоставить Даниилу контракты именно». Found missing when the contract for the host maintainer was written from the code:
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

- 2026-11-24 · Orchestrator. Opened from the product session's relay of the owner's direction and its contract review (contract kept outside the repository). A file the host filters out before the service is the formats session's part (converter contract).

---
id: T-084
title: A person searches the notes from the console and from the web app
status: done
roadmap: R-07
spec: SPEC-066
created: 2026-12-01
updated: 2026-12-01
---

## Goal

A person tries search by hand. In the console, `pnpm --silent run search "question"` asks a running instance and prints the notes and passages it found; `--json` prints the raw answer. In the web app, a search window takes a question, shows the passages grouped by note with their score and which engines answered, and a click opens the note at that passage. Both use the one request and answer of the MCP `search` tool ([T-081](../done/T-081-search-notes-by-words-and-meaning-over-mcp.md)), written down once in `docs/mcp-schema.md` with one example (SPEC-066).

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3
- [x] AC-4
- [x] AC-5
- [x] AC-6
- [x] AC-7
- [x] AC-8
- [x] AC-9
- [x] AC-10
- [x] AC-11
- [x] AC-12
- [x] AC-13
- [x] AC-14
- [x] AC-15

## Evidence

- Published: `5b14a64` on `main`, on top of `c722929`; CI passed ([run 46653539620](https://github.com/rubywwwilde/knowledge-os/actions/runs/46653539620), 2026-12-01).

Verifier (Sonnet), 2026-12-01: an independent pass on the running app, in installed Chrome and in the console. It used three stands: words only, cloud jobs on invented data, and search turned off. Code state: the uncommitted working copy of `app/search-ui` on base `2721fb9`. Recorded scenario with expected and observed per criterion: [T-084](../../scenarios/T-084-a-person-searches-the-notes-from-the-console-and-the-web-app.md). Scripts, logs and screenshots are outside the repository, with the stand.

Verdict: **accepted**; all 15 criteria passed (12 at the first pass, AC-6, AC-8 and AC-12 after a stand with search turned off and a dated correction of the specification). Final run (auxiliary): lake 131, server 643, web 166 unit and 79 browser tests passed; `pnpm check` and `pnpm build` exit 0. A separate read-only checker (Sonnet) matched these figures with their files.

## Work log

### 2026-12-01 · Orchestrator

Opened on the owner's decision of 2026-12-01 (structured question in the product session, translation): "Yes, both", a console command and a search window in the web app, as one task. Added the same day, translation: "think through the contracts too": one request and one answer for MCP, the console and the web window, written once with an example, and a list of what an agent cannot do yet, each marked in or out of this slice. The web app's author gets a notice of what changes in the web app, and no step waits for his answer. Worktree `app/search-ui` from `main` at `2721fb9`.

### 2026-12-01 · Verifier

Live acceptance on a words-only stand and a cloud-jobs stand (invented data), in installed Chrome and in the console. Accepted: AC-1, 2, 3, 4, 5, 7, 9, 10, 11, 13, 14, 15. Not accepted: AC-6 and AC-8, because the disabled stand could not be started (the launch configuration has a disabled entry only for an older working copy), so the console and the window were not run live against a server with search turned off; their cases are in the unit tests and the e2e, and a live run is still to be done. A live `starting` answer was not caught (unit test only). AC-12 not accepted: `apps/mdfy-pipeline/docs/STATE.md` is changed and is not in "May change"; add it to the list or revert it. Findings: plain `pnpm run search` prints "[ELIFECYCLE] Command failed with exit code N." on stdout (exit 3 tried, not 1), so `docs/development.md` and "Current state" should name that prefix; in AC-5 one PPTX passage's `read_note` page starts with the same heading but with the note's anchor markup the passage text leaves out; `COMMAND_STARTED` and `SESSION_OPENED` carry no `operation_id` (only `SEARCH_ANSWERED` does), while AC-4's wording can be read to expect it on all three; at 375 px the sidebar does not collapse and squeezes the page (no sideways scroll, so the criterion holds). Remaining: the live disabled-stand run for AC-6 and AC-8, and the AC-12 scope decision.

### 2026-12-01 · Verifier (second pass)

After the Orchestrator's changes (a disabled launch entry, the amended "May change", the quoted pnpm line). On the disabled stand: the console exits 1 with "Search is turned off on this server."; with `--json` it exits 1 and prints the `down`/`disabled` answer; plain `pnpm run search` exits 1 with pnpm's command line on stderr and "[ELIFECYCLE] Command failed with exit code 1." on stdout; the page says "Search is turned off on this server." with no results or error and keeps `q` through a reload. AC-6, AC-8 and AC-12 accepted. A live `starting` answer stays not caught (unit test, as the spec allows). No instance of `main` can be started through the launch configuration, so `tools/list` was not compared live; the tool's schemas and `Tool.make("search")` block were compared in source against `main` and are identical apart from `export`. All 15 criteria are now ticked.

### 2026-12-01 · Orchestrator, after acceptance

- Built by two implementers (Sonnet), one per half. Two reviews: Opus and Sonnet. The first round found 2 blocking defects. One was the new `refusal` field reaching agents through the MCP tool's refusal. The other was the Note panel re-marking the passage on every processing poll, taking back scroll and focus. Both were fixed at their root with tests, and both reviewers found nothing blocking on the next pass. Later small fixes (plurals, the words for an empty question, documentation) each had their own review.
- The live check accepted 12 of 15 at first. The other three were missing a stand with search turned off (AC-6, AC-8) and the module's records missing from the specification's "May change" (AC-12). After a disabled stand entry and a dated correction of the specification, all 15 are accepted.
- Accepted deviations are recorded in SPEC-066's dated lines.
- Workspace writes during the acceptance: `git status` equals the record made before it, plus the scenario.
- Left as notes, not defects:
  - the hint for an empty question stays while the person types;
  - at 375 px the sidebar squeezes the page;
  - the favicon 404 is older than this change.
- Remains: the owner's word on a commit. The models-file wiring for search is its own slice.

### 2026-12-01 · Orchestrator, the owner's decision on the commit

- The owner answered "Yes, commit and push" (2026-12-01) to a structured question in the search session, "Commit the console and web search and push it to main?". Scope: this slice's files, committed on `main` and pushed to `origin`.
- Deviations: none from SPEC-066's behaviour as corrected. The specification's dated lines record the deviations the reviews accepted: the full content ID on the console's `read_note` line, `--` and exit 130, exit 4 for a JSON-RPC error that is not the tool's refusal, the place in the status line only from this tab's answers, the wording of single rows and segments, and answers kept only for Back and Forward. They also record the module's records added to "May change".

### 2026-12-01 · Orchestrator, publication

- On the owner's words "Yes, commit and push", `main` took the commit. `origin` had gained `c722929` (T-083) meanwhile, so the commit was put on top of it as `5b14a64`. The check and tests were run again after that (server 643, web 166 unit and 79 browser), then it was pushed; CI passed on it. The owner first answered "Yes, add and push" for this record alone. Asked again in a structured question when another answer came through the product session, the owner chose (2026-12-01) "Together with models.toml": the record goes in the same push as T-085.

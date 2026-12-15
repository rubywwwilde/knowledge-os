# SPEC-050 amendment 2026-12-15: terminal-row sweep, recorded live scenario

Stand `<stand>`, invented TXT note K (persona Dauren), web app built from the working copy, a real browser.

## Steps and result
1. `MEMORY_OS_FAULT=cap:<K sha>:describe`: K ended `ready / described_capped` (note sha `<old>`). Restart with no fault.
2. K's page opened in tab A and tab B (both visible) and tab C (hidden: the pane reports background tabs as visible, so
   `visibilityState` was overridden and `visibilitychange` dispatched). `POST /processing` counted with a fetch hook.
3. "Enrich again" clicked in tab A only. Tab A showed "Enriching" at once (the one worker was free).
   - Tab B (never clicked) showed the enriching state with the plain base within 10.7 s at the latest (it sent a request at
     5 s, then every 2 s). When the description ended it showed "Ready" with the new note 0.8 s after the service's
     `OUTCOME`, with no reload; the SHA-256 of its note text equals the service's `note.sha256` for the digest and differs
     from `<old>`.
   - Tab C sent no `POST /processing` in 66 s while hidden; shown again, it sent one within 53 ms and its note became the
     new one.
4. Folder page, all rows "Ready": the visible tab sent requests at about 25, 55 and 85 s (one per 30 s); the hidden tab sent none in 97 s.
5. Store and log: one new epoch, `described`, `RESULT_VERIFIED`, `OUTCOME mode=again ok=true`. Spend about USD 0.021.

Not shown: the waiting sentence in tab B (the worker was free, so no queue).

## Recheck

After two review rounds on `processing.ts`; web rebuilt; two new invented capped TXT notes L and M. Tabs, not windows
(A clicks, B never clicks, both visible; C hidden by emulation, since background tabs report visible).
- Points 5, 6, 7 on L: B showed the enriching state 29.5 s after the click (A: about 1 s), and "Ready" with the new note
  0.25 s after the service's `OUTCOME`, no reload; the SHA-256 of B's note text equals the store's `note_sha256` and
  differs from the earlier note. C sent no `POST /processing` in 109 s hidden and one within 51 ms of being shown, its note
  updating then. A hidden folder tab sent none in 190 s.
- Case 8 on M: B sat on the folder page (all rows "Ready", more than 60 s idle), then navigated inside the app, no reload,
  to M's page 11 s after its last request. A clicked "Enrich again". B showed the enriching state 15.4 s after the click
  (A: about 1 s) and the new note 0.4 s after `OUTCOME`; its note digest equals the store's `note_sha256`.
- Case 9: a visible folder page with every row "Ready" sent requests at 23.7, 53.7 and 83.7 s (30.0 s apart).
- Store and log: one new epoch each (L 215, M 224), `described`, `RESULT_VERIFIED`, `OUTCOME mode=again ok=true`.
  Spend about USD 0.031.

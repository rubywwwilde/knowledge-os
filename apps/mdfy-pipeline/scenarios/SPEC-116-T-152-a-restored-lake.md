# SPEC-116 / T-152, criteria 5, 6 and the plain restart of 7: a Lake restored from a copy, live

Recorded scenario of the independent live check on 2026-12-15 (times below are UTC, from the server's trace). Invented data
only (the persona Dauren Alzhanov). No model key, `PIPELINE_DISABLED=1`, `SEARCH_DISABLED=1`: no model call is possible.
Servers started with the built-in browser's preview tools from the `t152-*` entries of `.claude/launch.json`; stderr
teed to `<stand>/logs/server.log`, the folder watch's sentences read from the tool's own log (stdout). The MCP calls were
made with a small script that opens a session at `/mcp` and calls `list_types` and `list_objects`.

The measured Lake is the **fallback** one (the stage-1a copy was not available): an invented stand of the same shape.

## Stand of AC-6 (the fallback Lake)

1. A new data directory `<stand>/measure/root`, a watched folder `<stand>/measure/watch` of 100 invented Markdown files
   (about 4 KB each, all about Dauren Alzhanov).
2. Server started, folder added with `POST /folders`. The folder watch's one pass: "100 files in the folder; 100 new, 0
   moved or back, 0 new versions" (2.9 s), 100 `HANDOFF_ENQUEUED`. Server stopped.
3. `sqlite3 sync.sqlite "SELECT count(*) FROM events"` gives **327**. `cp -a root pristine`; each run below re-copied
   `pristine` to a new `root` (the old one moved aside), so every run began with a new inode of `sync.sqlite`.

## AC-6: three starts on copies

| Run | Start | `SYNC_HISTORY_OPENED` | `SERVER_LAKE_READY` | Order |
|---|---|---|---|---|
| 1 | as copied | `identity=copied`, one `SYNC_BACKEND_ID_NEW reason=file_copied` | `from=carried start=327 applied=327 duration_ms=33` | 20:45:53.036, before `PIPELINE_DISABLED`, `WORKSPACE_STARTED` (20:45:53.071) and the folder watch's line (20:45:55.07) |
| 2 | `lake/` removed | `identity=copied`, one `file_copied` | `from=new start=0 applied=327 duration_ms=155` | 20:47:02.748, `WORKSPACE_STARTED` 20:47:02.786, folder watch 20:47:04.78 |
| 3 | plain restart of run 2's result | `identity=unchanged`, no `SYNC_BACKEND_ID_NEW` | `from=kept start=327 applied=327 duration_ms=32` | 20:47:30.055, `WORKSPACE_STARTED` 20:47:30.092, folder watch 20:47:32.09 |

- Every folder pass after a start: "100 files in the folder; 0 new, 0 moved or back, 0 new versions, 0 gone"; no
  `HANDOFF_ENQUEUED` in any of the three logs.
- No `SERVER_LAKE_SYNCING` line: no replay lasted 10 s.
- After each start MCP `list_objects` gave 101 objects (the folder and 100 files) and `list_types` 15 types; the lists' ids and
  names hashed to the same value in all three runs. `sync.sqlite` still held 327 events after the third run.
- Full replay: 327 events in 155 ms, about 2,100 events per second.
- One `SYNC_REFUSED reason=backend_id` followed each start: the preview tool's own tab, which held a copy from another stand
  on the same origin (the port was used by earlier stands).

## AC-5, run 1 (`<stand>/a`, port 8913, the copy's watched folder list emptied to `{"folders": []}`)

Before the run the browser's site data of the origin was cleared (an earlier stand's copy was still there and stopped
the tab at once, correctly): its private file system emptied, the page reloaded: no message.

1. 20:48:00: first start on the copy of the measured Lake: `identity=copied`, `file_copied`, `from=new applied=327
   duration_ms=164`; backend `...b359`. Type `Alpha` made in the web app (Library, New type). MCP `list_types` shows `Alpha`;
   `events` 328.
2. Server stopped, `cp -a root backup` (328 events, backend `...b359` in `lake/`), started again 20:48:40:
   `identity=unchanged`, `from=kept start=328 applied=328 duration_ms=34`; the open page showed no message.
3. A second tab was opened on the app (this is the tab that is watched through step 5, as the preview tool navigates its
   own tab on each start). `Beta` made in the first tab; `list_types` showed `Alpha`, `Beta`; `events` 329.
4. Server stopped, `mv root root.before-restore`, `cp -a backup root`, started at 20:49:10:
   - `SYNC_HISTORY_OPENED identity=copied`; one `SYNC_BACKEND_ID_NEW reason=file_copied from=...b359` (new backend `...8d08`);
   - `SERVER_LAKE_READY from=carried start=328 applied=328 duration_ms=33`;
   - `SYNC_REFUSED rpc=pull reason=backend_id` at 20:49:12.83 and 20:49:13.20 (the second tab and the preview tool's tab).
5. The second tab, not reloaded, showed "The server's history was replaced, so this browser stopped syncing. Its changes are
   kept; clear the site's data to sync again." with `Alpha` and `Beta` still listed under it. MCP `list_types`: `Alpha`, not
   `Beta`; `events` 328; `lake/` holds one directory, `...8d08` (before the restore: `...b359`).
6. Write in the stopped tab: the type `Beta` renamed to `BetaRenamed` in the Library. The tab showed the new name at once,
   the message stayed, nothing reached the server (`events` 328, `list_types` unchanged, no `SYNC_REFUSED` for a push), and
   nothing hung without a word. After a reload of the tab (20:49:28) the message showed again, `Alpha` and `Beta` were
   listed (the rename was not in the reloaded copy), one more `SYNC_REFUSED reason=backend_id`; `lake/` unchanged.

## AC-5, run 2 (`<stand>/b`, port 8914, a new origin)

1. First start on a copy of the same measured Lake; `Alpha` made, `list_types` shows it; stop; `cp -a root backup`; start;
   `Beta` made in a second tab; `list_types` shows `Alpha`, `Beta`; `events` 329.
2. Stop. In the backup `sqlite3 backup/sync.sqlite "DELETE FROM history_file"` (0 rows left, 328 events). `mv root
   root.before-restore`, `cp -a backup root`, start at 20:50:13:
   - `SYNC_HISTORY_OPENED identity=recorded`; no `SYNC_BACKEND_ID_NEW`;
   - `SERVER_LAKE_READY from=kept start=328 applied=328 duration_ms=33`, backend `...fb2` as before the restore;
   - `SYNC_REFUSED rpc=pull reason=beyond_head at=329 head=328` at 20:50:16.04 (one refusal; none of kind `backend_id`).
3. The open tab (not reloaded) shows the same message, `Alpha` and `Beta` under it. `list_types`: `Alpha`, not `Beta`;
   `lake/` holds one directory, `...fb2`, the old name.
4. A rename of `Beta` in the stopped tab: the name did not change in the page, the message stayed, `events` stayed 328, no
   push refusal, no hang. A reload (20:50:32) showed the message again and one more `SYNC_REFUSED reason=beyond_head at=329
   head=328`; `list_types` still `Alpha` without `Beta`.

## Notes

- A plain restart with the tab open (run 1 step 2) gave no message, `unchanged`, `kept`, no `SYNC_REFUSED`: the first
  half of the plain-restart check of AC-7; `Gamma` was not made.
- The rename made in the stopped tab of run 1 showed on the page but was not in the copy after a reload.

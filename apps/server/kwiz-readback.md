# Local file history and word search

Every workspace has History, also on the ordinary install; there the answer says, for each version, whether the search index and the graph hold its note,
and the history of a file is read from that file's own events, so work on other files does not refuse it. In
`read_file` the optional `version` opens an earlier original (ordinary install only).

Open a file and expand **History**. The version number is a sync event
sequence in this workspace. It may skip numbers. Current means the version
chosen by the Lake clock. An older and newer version can share bytes.
Refresh checks the selected original again. The worker receipt is separate
from that check. A link in Graph does not imply extraction.

On a bound profile, POST JSON to `/files/versions` or discover
`file_versions` on `/mcp`. Send `{"fileId":"<id>"}` for the current
version or include the positive integer `version` from `history`.
Read `current` for today's name and placement. Download the selected
original with `GET /content/<selected.contentId>` when verified. The
`read_file` tool of this profile keeps reading only the current version. If refused, check
the file identity, trash and sync then try again. Look up the operation
ID in `KWIZ_FILE_VERSIONS` and the original operation in `BLOB_VERIFIED`.

For an offline check, start an already bound [text profile](kwiz-setup.md)
with `KWIZ_READBACK=words`, `KWIZ_CONVERSION=text`, `PIPELINE_DISABLED=false`
and `SEARCH_DISABLED=true`. Unset `KWIZ_READBACK` before turning conversion
off. The ordinary search process stays off. Web Search, `POST /notes/search`
and MCP `search` use a fresh SQLite FTS5 index of verified converted text
bodies. Queries are literal token phrases. A historical search with
`versions: "all"` returns matching `occurrences` separately from the IDs
of current holders in `fileIds`. Offsets are UTF-8 bytes from the start
of the Markdown including its header.

This mode is for a small rehearsal. Each build accepts up to 50,000 sync
events, 128 distinct contents and 8 MiB of Markdown with at most 1 MiB per
note. An empty or incomplete build returns no hits and `index.complete=false`.
Inspect the `words` summary and correlate its build ID with `KWIZ_WORD_INDEX`
and `KWIZ_WORD_MEMBER`. Retry once the worker, notes and Lake are available.
There are no vectors, model answers or graph jobs in this mode.

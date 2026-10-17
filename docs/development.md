# Development

How to run Knowledge OS on your machine. You need Node 24 or later and pnpm (the version is in `package.json`). Run `pnpm install` once after cloning.

## Start and restart the server

```sh
pnpm dev     # the server on http://127.0.0.1:8100 and the web app on http://localhost:5173
pnpm start   # only the server, without file watching
```

`pnpm dev` restarts the server when a server file changes. To restart it by hand, stop it with Ctrl+C and run the command again. The data stays: it lives in the SQLite file, not in the process.

Open the web app at http://localhost:5173. Vite forwards `/api` to the server.

The server listens on `127.0.0.1` only, because there is no authentication yet. `PORT` changes the port, and Vite's `/api` proxy follows it, so `PORT=8101 pnpm dev` moves both.

A web page open in your browser can still send requests to `127.0.0.1`, so the server also refuses (HTTP 403) every request addressed to a host name other than `localhost`, `127.0.0.1` or `[::1]`, and every request from a web page on another host. This blocks other sites and DNS rebinding (a site pointing its own domain at `127.0.0.1`). The rule is in `apps/server/src/LocalOnly.ts`.

## Data

The server keeps everything in one SQLite file, `knowledge-os.sqlite`, in the data directory. The data directory is `data/` at the repository root, which is gitignored. `DATA_DIR` sets another one; the server creates it on first start.

```sh
DATA_DIR=/tmp/demo-a pnpm dev
```

To reset the data, stop the server and delete the data directory (`rm -r data`). The next start creates an empty database.

Migrations live in `apps/server/src/Database.ts` and run on every start; each runs once. Never edit a migration that has been committed. Add a new one instead.

## Export

The export prints the Knowledge Lake as text that two runs can be compared with `diff`. Every ID is replaced by a key built from the item's kind and name (`type:books`), timestamps are left out, and everything is sorted. The change log is left out too, because two demo runs write it through different channels. If two items would get the same key, the export fails and names them.

```sh
DATA_DIR=/tmp/demo-a pnpm export > a.json
DATA_DIR=/tmp/demo-b pnpm export > b.json
diff a.json b.json
```

The export reads the SQLite file directly, so the server can be running or stopped. Without `DATA_DIR` it reads `data/`.

## Connect Claude Code

The MCP server is at `http://127.0.0.1:8100/mcp` while the server runs. Add it to Claude Code once:

```sh
claude mcp add --transport http knowledge-os http://127.0.0.1:8100/mcp
```

Then start the server and, in Claude Code, ask for example "create the type resources and a subtype books" or "show me the schema". `claude mcp list` shows whether Claude Code can reach the server.

The MCP endpoint refuses every request that carries an `Origin` header (HTTP 403). Browsers always send one, command-line clients such as Claude Code don't, so a web page can't call the tools.

Every change made over MCP is logged with the channel `mcp` and the client name that Claude Code reports. Changes from the web app are logged with the channel `ui`.

## Checks

```sh
pnpm check   # type check and the Effect language service
pnpm test    # tests
```

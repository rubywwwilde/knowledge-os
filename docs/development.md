# Development

How to run Knowledge OS on your machine. You need Node 24 or later and pnpm (the version is in `package.json`). Run `pnpm install` once after cloning.

## Start and restart

```sh
pnpm dev     # the server on http://127.0.0.1:8100 and the web app on http://localhost:5173
pnpm start   # only the server, without file watching
```

`pnpm dev` restarts the server when a server file changes. To restart it by hand, stop it with Ctrl+C and run the command again.

Open the web app at http://localhost:5173. The web app doesn't call the server: it keeps the Knowledge Lake in the browser (see Data).

The server listens on `127.0.0.1` only, because there is no authentication yet. `PORT` changes the port.

A web page open in your browser can still send requests to `127.0.0.1`, so the server also refuses (HTTP 403) every request addressed to a host name other than `localhost`, `127.0.0.1` or `[::1]`, and every request from a web page on another host. This blocks other sites and DNS rebinding (a site pointing its own domain at `127.0.0.1`). The rule is in `apps/server/src/LocalOnly.ts`.

## Data

Knowledge OS is moving to LiveStore (MAR-117): every device keeps the history of changes and builds its tables from it. For now there are two separate stores, and they don't see each other's data.

**The web app** runs `packages/lake` in the browser. LiveStore keeps the history and the tables in the browser's private file system (OPFS) for the page's origin, so `http://localhost:5173` has its own Lake, and every tab of it shares that Lake. Nothing syncs yet, so this browser's copy is the only one. Clearing the site's data in the browser (Chrome: DevTools › Application › Storage › Clear site data) deletes it. A private window keeps the Lake in memory only, and the app says so on every page.

**The server and MCP** still keep the old model in one SQLite file, `knowledge-os.sqlite`, in the data directory. The data directory is `data/` at the repository root, which is gitignored. `DATA_DIR` sets another one; the server creates it on first start.

```sh
DATA_DIR=/tmp/demo-a pnpm dev
```

To reset the server's data, stop the server and delete the data directory (`rm -r data`). The next start creates an empty database.

Migrations live in `apps/server/src/Database.ts` and run on every start; each runs once. Never edit a migration that has been committed. Add a new one instead.

The name-key migration preserves names and IDs. If correcting Unicode case comparison reveals colliding type names or same-property option names, startup stops and lists the conflicting items. The migration rolls back rather than renaming or merging them. Open the database with the previous working app, rename one of the conflicting items, then retry. Repeated property names remain allowed.

On every start, the server also checks that stored name keys match the current runtime's comparison. A mismatch stops startup before serving; use the previously working Node runtime or an explicit migration instead of editing keys by hand. A database missing property-creation history cannot recover its original catalogue order automatically; restore a complete backup with its change log.

## Export

The export prints the server's Knowledge Lake as text that two runs can be compared with `diff`. Type IDs are replaced by keys built from their names (`type:books`). Properties are a deterministically sorted list of complete records, without property keys: names may repeat, and even identical records remain separate entries. Each property record contains its definition, options in creation order, and direct attachments with their relative order within each type. Attachment ranks describe the current order, not raw sequence numbers left over from earlier changes.

IDs, timestamps and the change log are left out, because they differ between independent demo runs. The comparison checks current schema content, not identity across time. A changed property record may move in the textual diff. This is not an identity-preserving backup or import format. It does not compare individual objects or property values.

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

Every change made over MCP is logged with the channel `mcp` and the client name that Claude Code reports. MCP works on the server's store, not on the web app's Lake in the browser, until MCP moves to `packages/lake`.

The tool inputs, success and error results, duplicate-name warnings, and retry rules are in [mcp-schema.md](mcp-schema.md).

## Checks

```sh
pnpm check   # type check and the Effect language service
pnpm test    # tests
```

CI ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) runs `pnpm install --frozen-lockfile`, `pnpm check`, `pnpm test` and `pnpm build` on every push to `main` and every pull request, on the oldest Node major that `engines.node` in `package.json` allows.

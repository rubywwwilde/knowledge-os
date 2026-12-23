# Knowledge OS

A personal knowledge system for one person's files. Every file in a watched folder becomes a Markdown note with a description, the notes are found by words and by meaning, and people, organisations, tasks and products in them become objects with links. People use it in the browser; agents reach the same Lake over MCP.

## Where to start

| You want to | Read |
|---|---|
| Install it on a Mac from scratch | [docs/install.md](docs/install.md) |
| Run, update or move an installed copy | [docs/deployment.md](docs/deployment.md) and [docs/operations.md](docs/operations.md) |
| Develop it | [docs/development.md](docs/development.md) and [AGENTS.md](AGENTS.md) |
| Understand what it holds | [docs/concept-of-use.md](docs/concept-of-use.md), [docs/model.md](docs/model.md), [docs/ontology.md](docs/ontology.md) |
| See how it is built | [docs/architecture.md](docs/architecture.md) |
| Connect an agent | [docs/mcp-schema.md](docs/mcp-schema.md) |

## What is in the repository

| Folder | What it is |
|---|---|
| `apps/server` | The server: sync, the folder watch, the MCP endpoint, and the start of the modules below |
| `apps/web` | The web app |
| `packages/` | The model of the Lake shared by the server and the web app |
| `apps/mdfy-pipeline` | Any file to Markdown: Docling and the earlier readers, pictures, speech, and the description written by the Harness ([its instructions](apps/mdfy-pipeline/AGENTS.md)) |
| `apps/search` | Search by words and by meaning, and the short answer ([its instructions](apps/search/AGENTS.md)) |
| `apps/graph` | Objects and links from the notes, and the inbox of new types ([its instructions](apps/graph/AGENTS.md)) |

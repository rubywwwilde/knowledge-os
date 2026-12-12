# Knowledge OS concept of use

## Functionality
Knowledge OS is a personal knowledge base made of typed objects, in the style of Tana and Capacities. Every individual object has a name and property values defined by a schema. Written content, such as a note about a book, is a document of its own, a text, linked to the book by a property. People, AI agents and other applications create, read, link and find objects. Every operation available in the web app is also available to AI agents over MCP.

The app has two facets, switched at the top of the sidebar, under the workspace name:

- **Knowledge Lake**, the core. It holds the objects and the schema that types them. You browse objects by type, from the type tree in the sidebar, and find them through search. You keep the schema in the Library, the first item in the sidebar, which has a tab for types and a tab for properties.
- **Quarries**, the intake. A quarry connects deposits through connectors, processes what arrives, and submits new objects to the Knowledge Lake or updates existing ones. Examples are a personal quarry with a Telegram bot connector, and a Telegram Chat quarry.

The Knowledge Lake is the source of truth. Quarries change it only through the same operations the web app and MCP use.

Terms, and the rules that come with them, are defined in [model.md](model.md).

## Implementation
In use, Knowledge OS runs as an application deployed on a remote server.

- **Storage.** The history of changes is the source of truth ([events.md](events.md)). Every device keeps a copy in LiveStore and builds its tables from it: the web app keeps one in the browser, and the server is one more device that is always running and answers MCP agents and quarries.
- **Search.** Planned: a search index derived from the tables, which can be rebuilt from them at any time. Built today: search over the pipeline's Markdown notes with an index of its own, derived from the notes and rebuilt from them ([architecture.md](architecture.md), "The search module").

The system's interfaces with the outside world:

- Frontend. Used to work with the Knowledge Lake and its schema, and to configure the system.
- MCP for AI agents. Every operation is available here.
- HTTP API. Used by the frontend and by external consumers.
- Telegram. An entry point for resources, through quarry connectors.
- Language models. A local embedding model for semantic search; LLM providers for advanced processing in quarries.
- Deposits. External systems that quarries draw resources from.


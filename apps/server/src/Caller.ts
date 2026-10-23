// Who is calling an operation. Every write records it in the change log
// (see "History" and "Channel" in docs/model.md).
import { Context } from "effect"

export type Channel = "ui" | "mcp"

export class Caller extends Context.Service<Caller, {
  readonly channel: Channel
  // The MCP client's name as the client reports it; null for the web app.
  readonly client: string | null
}>()("knowledge-os/server/Caller") {}

// Who is calling an operation. Every event records it (docs/events.md, "Rules
// for every event"), the way today's server records it in the change log.
import { Context } from "effect"

export type Channel = "ui" | "mcp"

export class Caller extends Context.Service<Caller, {
  readonly channel: Channel
  // The MCP client's name as the client reports it; null for the web app.
  readonly client: string | null
}>()("knowledge-os/lake/Caller") {}

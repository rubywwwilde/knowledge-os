// Who is calling an operation. Every event records it (docs/events.md, "Rules
// for every event"), the way today's server records it in the change log.
import { Context } from "effect"

export type Channel = "ui" | "mcp"

export class Caller extends Context.Service<Caller, {
  readonly channel: Channel
  // The MCP client's name as the client reports it; null for the web app.
  readonly client: string | null
  // The ID of the person the change is made by or for. An agent acting for a
  // person gives that person.
  readonly person: string
}>()("knowledge-os/lake/Caller") {}

// The workspace's owner. Until there is sign-in, every operation acts on the
// owner's behalf (docs/model.md, "Owner"), so every change made by a person or
// an agent carries this ID.
export const owner = "person:owner"

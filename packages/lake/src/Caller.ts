// Who is calling an operation. Every event records it (docs/events.md, "Rules
// for every event").
import { Context } from "effect"

// "folder" is the server's folder watch.
export type Channel = "ui" | "mcp" | "folder"

export class Caller extends Context.Service<Caller, {
  readonly channel: Channel
  // The name of the access key an agent came with or, without one, the MCP client's name as the
  // client reports it; null for the web app.
  readonly client: string | null
  // The ID of the person the change is made by or for. An agent acting for a
  // person gives that person.
  readonly person: string
  // One pass of a folder watch, or a keyed upload's versioned receipt tag
  // on the server UI channel. Null for other operations.
  readonly run: string | null
}>()("knowledge-os/lake/Caller") {}

// The workspace's owner. An access key says which program asks and not which person,
// so until there are several people every operation acts on the owner's behalf (docs/model.md, "Owner"), so every change made by a person or
// an agent carries this ID.
export const owner = "person:owner"

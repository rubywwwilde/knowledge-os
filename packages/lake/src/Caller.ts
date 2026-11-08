// Who is calling an operation. Every event records it (docs/events.md, "Rules
// for every event").
import { Context } from "effect"

// "folder" is the server's folder watch.
export type Channel = "ui" | "mcp" | "folder"

export class Caller extends Context.Service<Caller, {
  readonly channel: Channel
  // The MCP client's name as the client reports it; null for the web app.
  readonly client: string | null
  // The ID of the person the change is made by or for. An agent acting for a
  // person gives that person.
  readonly person: string
  // The ID of the run the change is part of, shared by every operation of that run. For now only
  // the channel "folder" has runs: one run is one reconcile pass, or one batch of changes the
  // watch noticed. Null for "ui" and "mcp".
  readonly run: string | null
}>()("knowledge-os/lake/Caller") {}

// The workspace's owner. Until there is sign-in, every operation acts on the
// owner's behalf (docs/model.md, "Owner"), so every change made by a person or
// an agent carries this ID.
export const owner = "person:owner"

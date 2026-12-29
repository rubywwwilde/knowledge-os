// The workspace a piece of the server belongs to (SPEC-102, DEC-087). One server holds several workspaces, each today's
// whole stack built on its own data directory (Workspaces.ts); every layer of a stack is built with `CurrentWorkspace`
// provided, and every request of a workspace runs with it, so a layer or a handler that needs to know whose it is asks
// this reference instead of the process.
//
// Its default value is the default workspace as the server was before workspaces, so code and tests that never provide it
// behave as they always did, with one mark: its ID is `-`, so a log line of code that runs without it says it belongs to
// no workspace instead of passing for the default's. `Workspaces.ts` provides it explicitly for every workspace, the
// default included, and no decision of the server reads the ID of the default value.
//
// This file stays free of the server's layers: `PipelineProcess.ts` reads it for every log line.
import { firstSpaceId } from "@knowledge-os/lake/LakeStore"
import type { WatchPolicy } from "./KwizProfile.ts"
import { Context, Fiber } from "effect"

// The default workspace: today's data directory and addresses, adopted in place.
export const defaultWorkspaceId = "default"
export const defaultWorkspaceName = "Knowledge OS"

export interface Workspace {
  readonly replica?: string | undefined
  readonly checkInput?: WatchPolicy | undefined
  // `default`, or the ID of another workspace: `[a-z0-9-]`, as Workspaces.ts checks.
  readonly id: string
  // What the web app's switcher shows. Never written to the log.
  readonly name: string
  // The Lake's store ID: `firstSpaceId` for the default, `workspaceStoreId(id)` for another.
  readonly storeId: string
  // The workspace's data directory: the root data directory for the default, `<root>/workspaces/<id>` for another. Empty
  // in the default value: code that runs without the reference provided reads DATA_DIR through `Config`, as it always did.
  readonly dataDir: string
  // The prefix of the workspace's addresses: "" for the default, `/w/<id>` for another.
  readonly base: string
  // The environment its children are built from (WorkspaceEnvironment.ts): the server's own for the default.
  readonly env: NodeJS.ProcessEnv
  // The folders a watched folder of this workspace may neither be inside nor hold (FolderWatch.ts): the other workspaces'
  // stores, so that no workspace's folder watch takes in another's files.
  readonly apart: ReadonlyArray<string>
}

// The ID of the default value: no workspace was provided.
export const unprovidedWorkspaceId = "-"

export const CurrentWorkspace = Context.Reference<Workspace>("knowledge-os/server/CurrentWorkspace", {
  defaultValue: () => ({
    id: unprovidedWorkspaceId,
    name: defaultWorkspaceName,
    storeId: firstSpaceId,
    dataDir: "",
    base: "",
    // The default workspace's children are built from the server's own environment, as before workspaces.
    env: process.env,
    apart: []
  })
})

// The ID of the workspace whose fiber is running now, `-` for a fiber that runs without one, or undefined outside any
// fiber: a callback of a child's stream or a timer runs in none, so the layers pass their workspace's ID to such code
// explicitly (PipelineProcess.ts, `traceFor`).
export const runningWorkspaceId = (): string | undefined => Fiber.getCurrent()?.getRef(CurrentWorkspace).id

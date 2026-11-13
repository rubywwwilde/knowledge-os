// The operations: the only way to change the Lake, for the web app, MCP and the folder watch
// alike. Each checks the rules against this device's tables, then commits its events in one
// commit, or refuses and commits nothing (docs/architecture.md). One file per operation, in a
// folder per kind of thing.
//
// Exported because the web app's screen commands, the server's MCP tools and its folder watch
// call them. They need a `Caller` (Caller.ts) and the Lake, which LakeStore.layer provides.
export * as Files from "./Files/index.ts"
export * as Folders from "./Folders/index.ts"
export * as Objects from "./Objects/index.ts"
export * as Properties from "./Properties/index.ts"
export * as RelationClasses from "./RelationClasses/index.ts"
export * as Relations from "./Relations/index.ts"
export * as Texts from "./Texts/index.ts"
export * as Types from "./Types/index.ts"
export * as Values from "./Values/index.ts"

// What the operations fail with, each with a message for people and agents.
export { ChangeRefused, InvalidName, InvalidValue, ObjectNotFound } from "../Errors.ts"

// The service the operations run on, as a type only: callers provide it through LakeStore.layer
// and can't reach its `commit`.
export type { Lake } from "../Lake.ts"

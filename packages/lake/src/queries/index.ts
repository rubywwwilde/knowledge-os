// The queries: what the web app and MCP read from the Lake. Each runs the reads in Read.ts, so the
// rules for reading what a merge left behind are in one place. The web app subscribes to them
// (LakeStore.ts, `live`); MCP runs them once, or through Reads, which refuse what isn't there.
//
// Exported because the web app's components and the server's MCP tools read through them.
export { assertionsAbout } from "./assertions.ts"
export { allFiles, file, fileVersionAt, filesIn, folders } from "./files.ts"
export { elementsOf, individual, object, valuesOf, valuesOfPropertyOnAll } from "./objects.ts"
export { expectedTypesOf, properties } from "./properties.ts"
export type { Argument, Query } from "./query.ts"
export * as Reads from "./reads.ts"
export { fieldsOf, recordsOn, thingTypes } from "./types.ts"

export type { ExtraField, FileFacts, LakeObject, Named, ObjectValues, PropertyValues, TypeRow, Value } from "../Read.ts"

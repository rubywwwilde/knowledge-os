// Files: documents whose bytes are kept outside the Lake, in the blob store, one version at a
// time, with where each is in the watched folder (docs/model.md, "File"). The folder watch and
// uploads call these, so the rules are the same for both.
export type { VersionInput } from "../internal/files.ts"
export { markGone, type MarkGoneInput } from "./markGone.ts"
export { newVersion, type NewVersionInput } from "./newVersion.ts"
export { place, type PlaceInput } from "./place.ts"
export { record, type RecordInput } from "./record.ts"

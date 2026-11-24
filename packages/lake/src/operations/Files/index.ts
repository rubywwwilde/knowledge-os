// Files: documents whose bytes are kept outside the Lake, in the blob store, each with its
// versions and its placements in a watched folder (docs/model.md, "File"). The folder watch
// calls these, and so will whatever else records files, so the rules are the same for all.
export type { PlacementInput, VersionInput } from "../internal/files.ts"
export { markGone, type MarkGoneInput } from "./markGone.ts"
export { newPlacement, type NewPlacementInput } from "./newPlacement.ts"
export { newVersion, newVersionWithOutcome, type NewVersionInput } from "./newVersion.ts"
export { record, recordWithOutcome, type RecordInput } from "./record.ts"

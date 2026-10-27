// Objects: creating, naming, typing and trashing them. Types, properties and relations are
// objects too, so renaming and the trash work on them here as well.
export type { TrashInput } from "../internal/trash.ts"
export type { TypeInput } from "../internal/types.ts"
export { addType } from "./addType.ts"
export { create, type CreateInput } from "./create.ts"
export { removeType } from "./removeType.ts"
export { rename, type RenameInput } from "./rename.ts"
export { restore } from "./restore.ts"
export { setType } from "./setType.ts"
export { trash } from "./trash.ts"

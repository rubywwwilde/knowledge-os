// Files: each one's current version and where it is in the watched folder.
import type { FileState } from "../Read.ts"
import { query } from "./query.ts"

// The file's current version and place; undefined when the object isn't a file.
export const file = query("file", (read, id: string): FileState | undefined => read.fileOf(id))

// Every file, in no order, those whose object is in the trash included. The folder watch compares
// them with what is in the folder.
export const files = query("files", (read): ReadonlyArray<FileState> => read.allFiles())

// Files: each one's current version and its current placement in the watched folder.
import type { FileFacts } from "../Read.ts"
import { query } from "./query.ts"

// The file's current version and placement; undefined when the Lake has neither for this ID.
export const file = query("file", (read, id: string): FileFacts | undefined => read.fileOf(id))

// Every file, in no order, those whose object is in the trash included. The folder watch compares
// them with what is in the folder.
export const files = query("files", (read): ReadonlyArray<FileFacts> => read.allFiles())

// Files: each one's current version and its current placement in a watched folder. And the
// folders themselves.
import type { FileFacts, LakeObject } from "../Read.ts"
import { query } from "./query.ts"

// The file's current version and placement; undefined when the Lake has neither for this ID.
export const file = query("file", (read, id: string): FileFacts | undefined => read.fileOf(id))

// A file returning to earlier bytes has a different version event.
export const fileVersionAt = query("fileVersionAt", (read, id: string, contentId: string) => read.fileVersionAt(id, contentId))

// Every file that is in the folder or was last seen in it, in no order, those whose object is in
// the trash included. The folder watch compares them with what is in the folder on the disk.
export const filesIn = query("filesIn", (read, folderId: string): ReadonlyArray<FileFacts> => read.filesIn(folderId))

// Every file the Lake has facts about, in no order, those whose object is in the trash included:
// what a table sorts by when it sorts by one of a file's facts, read once for all its rows.
export const allFiles = query("allFiles", (read): ReadonlyArray<FileFacts> => read.allFiles())

// Every folder the server watches or watched, in no order, those in the trash included: a folder
// in the trash still has its files.
export const folders = query("folders", (read): ReadonlyArray<LakeObject> => read.folders())

// Why a watched folder isn't read now, or not in full, as the web app and MCP say it (FolderWatches.ts, `states`): a code,
// and words that come from the code alone. So no path of this computer gets into them, whatever the error said, and a fault of
// the app's own storage is never told as one of the folder. The server's log has what the error itself was.
import { Effect, Schema } from "effect"
import * as fs from "node:fs/promises"
import { type StorageFault, storageFault, storageWords } from "./Intake.ts"
import { attempt, type Unreadable, whyNot } from "./Unreadable.ts"

const inTheLog = " The server's log has the reason."
// Why a file isn't taken in that the listing and the reading have no fault with.
export const datedAhead = "Its date is ahead of this Mac's clock. It comes in once that time has passed, or correct the date."
const words = {
  library_stopped: "The library has stopped saving. Restart the app.",
  list_unusable: `The list of folders can't be used.${inTheLog}`,
  app_error: `An error in the app stopped the reading.${inTheLog}`,
  ended: `The watch of this folder ended.${inTheLog}`,
  not_started: `The app didn't start reading it.${inTheLog}`,
  overlaps: "It overlaps the app's own storage, its copies or another library. Choose a separate folder.",
  not_approved: "It is outside the approved inventory, or the inventory could not be checked.",
  not_asked: "It is in the list, but nobody asked the app to read it.",
  not_there: "It isn't at its place."
}
type OwnFault = keyof typeof words
export type FaultCode = StorageFault | OwnFault | "folder_denied" | "folder_unreadable" | "not_opened" | "no_answer"

export const Fault = Schema.Struct({
  code: Schema.declare((code): code is FaultCode => typeof code === "string"),
  reason: Schema.String,
  // The file that was being copied then, when it is known.
  file: Schema.optional(Schema.Struct({ path: Schema.String, size: Schema.Finite }))
})
export interface Fault extends Schema.Schema.Type<typeof Fault> {}

export const fault = (code: OwnFault): Fault => ({ code, reason: words[code] })

// The folder itself couldn't be read. Its disk may be out, the folder may be elsewhere, or an empty folder may be at its place.
export const emptyInstead = "EMPTY_INSTEAD"
export const folderFault = (code: string | null): Fault =>
  code === "ENOENT" || code === "ENOTDIR" || code === emptyInstead
    ? fault("not_there")
    : { code: code === "EACCES" || code === "EPERM" ? "folder_denied" : "folder_unreadable", reason: whyNot(code) }

// Why a pass failed that could read nothing more.
export const faultOf = ({ code, path, size, store }: Unreadable): Fault => {
  if (store === undefined) return folderFault(code)
  if (store === "list") return fault("list_unusable")
  return {
    code: storageFault(code), reason: storageWords(code), file: path === undefined || size === undefined ? undefined : { path, size }
  }
}

// Whether a file that couldn't be copied is what failed: it is opened once more. What fails with the file at its place and open
// to the server is the app's own storage.
export const sourceFault = (path: string): Effect.Effect<Unreadable | undefined> =>
  attempt(async () => (await fs.open(path, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK)).close()).pipe(
    Effect.match({ onFailure: (error) => error, onSuccess: () => undefined })
  )

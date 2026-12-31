// What the page says of a folder that the server watches: how it is doing, why files of it may be missing here, and what a
// person can do (apps/server/src/FolderWatches.ts, `FolderReport`). The server gives the reasons in words of its own.
import { Option, Schema } from "effect"
import { modifiedTime, roundSize } from "./files.ts"

const FolderReport = Schema.Struct({
  folderId: Schema.String,
  path: Schema.NullOr(Schema.String),
  state: Schema.Literals(["stopped", "waiting", "away", "failing", "partly", "reading", "watching"]),
  code: Schema.NullOr(Schema.String),
  reason: Schema.NullOr(Schema.String),
  slow: Schema.NullOr(Schema.String),
  file: Schema.NullOr(Schema.Struct({ path: Schema.String, size: Schema.Finite })),
  looking: Schema.Boolean,
  lastPass: Schema.NullOr(Schema.Struct({ at: Schema.String, files: Schema.Int })),
  waitingCount: Schema.Int,
  notRead: Schema.Array(Schema.Struct({
    path: Schema.String, kind: Schema.Literals(["file", "folder", "refused", "left_out"]), reason: Schema.String
  })),
  notReadCount: Schema.Int,
  leftOutCount: Schema.Int
})
export type FolderReport = typeof FolderReport.Type

const decode = Schema.decodeUnknownOption(Schema.Struct({ folders: Schema.Array(FolderReport) }))
// The folders in the server's answer, or undefined for anything else, such as the page itself that an earlier server gives.
export const readFolders = (answer: unknown): ReadonlyArray<FolderReport> | undefined =>
  Option.getOrUndefined(Option.map(decode(answer), ({ folders }) => folders))

// Whether files of the folder may be missing here.
export const isTroubled = ({ state }: FolderReport): boolean => state !== "reading" && state !== "watching"

export interface FolderWords {
  // The sentences, then what couldn't be read, then the sentences after it.
  readonly before: string
  readonly entries: ReadonlyArray<{ readonly path: string; readonly words: string }>
  readonly more: string | undefined
  readonly after: string
  // Whether a look now can change anything.
  readonly canLook: boolean
}

const needsRestart = new Set(["storage_changed", "library_stopped"])
const sentences = (...each: ReadonlyArray<string | false | null | undefined>): string => each.filter(Boolean).join(" ")
const lowerFirst = (words: string): string => `${words.slice(0, 1).toLowerCase()}${words.slice(1)}`

const entryWords = ({ kind, reason }: FolderReport["notRead"][number]): string => {
  switch (kind) {
    case "left_out": return `: Left out: ${lowerFirst(reason)}`
    case "refused": return `: ${reason} Rename it in its folder.`
    case "folder": return ` (folder, with everything in it): ${reason}`
    case "file": return `: ${reason}`
  }
}

export const folderWords = (folder: FolderReport, name: string): FolderWords => {
  const { code, file, lastPass, leftOutCount, looking, notRead, notReadCount, path, reason, slow, waitingCount } = folder
  const called = `“${name}”`
  const read = lastPass === null ? "" : modifiedTime(lastPass.at)
  // A list of the first: what couldn't be read stands before what is left out.
  const more = notReadCount + leftOutCount - notRead.length
  const listed = {
    entries: notRead.map((each) => ({ path: each.path, words: entryWords(each) })),
    more: more > 0 ? `… and ${more} more.` : undefined
  }
  const none = { entries: [], more: undefined }
  const [are, them] = waitingCount === 1 ? ["is", "it"] : ["are", "them"]
  const waiting = waitingCount > 0 && `${waitingCount} more ${are} taken in once nothing has written to ${them} for a few seconds.`
  const again = "It is being read again now."
  const canLook = path !== null && !(code !== null && needsRestart.has(code))
  switch (folder.state) {
    case "stopped": return { before: sentences(`${called} isn't being read.`, reason), ...none, after: "", canLook }
    case "waiting":
      return { before: sentences(`${called} can't be opened yet.`, reason, "It goes on by itself once it opens."), ...none, after: "", canLook: false }
    case "away": return {
      before: sentences(
        `${called} isn't at its place. Connect its disk. If you moved the folder, add its new place and, if the app asks, choose Same folder.`,
        "Its files here stay as they are.", looking && "The app is looking for it again now.", slow
      ),
      ...none, after: "", canLook
    }
    case "failing": return {
      before: sentences(
        `New and changed files from ${called} may be missing here.`, reason,
        file !== null && `The app was copying ${file.path} (${roundSize(file.size)}) then.`,
        looking ? again : canLook && "It tries again every minute.",
        lastPass !== null && `${notReadCount + waitingCount === 0 ? "Last read in full" : "Last read"} ${read}.`,
        slow
      ),
      ...none, after: "", canLook
    }
    case "partly": return {
      before: `${notReadCount} ${notReadCount === 1 ? "file or folder" : "files or folders"} in ${called} could not be read. ` +
        `What the library has of ${notReadCount === 1 ? "it" : "them"} stays as it was.`,
      ...listed, after: sentences(waiting, looking ? again : "The app tries again by itself, within about 10 minutes.", slow), canLook
    }
    case "reading":
      return {
        before: sentences(`${called} is being read ${lastPass === null ? "for the first time since the app started" : "again"}.`, slow),
        ...none, after: "", canLook: false
      }
    case "watching": return {
      before: sentences(
        `Last read ${read} · ${lastPass?.files ?? 0} ${lastPass?.files === 1 ? "file" : "files"}${waiting ? "." : ""}`,
        waiting, slow !== null && (waiting ? slow : `· ${slow}`)
      ),
      ...listed, after: "", canLook: false
    }
  }
}

// The MCP tools about the folders the server watches: how each is doing, as the web app shows it (FolderWatches.ts, `states`),
// and a look at one of them now.
//
// An agent gets no path of this computer: a folder has its ID and its name, a file its path in the folder, and every reason is
// words that come from a code (FolderFaults.ts), never what an error said. It connects no folder either: a path on the server's
// disk is a person's to give, so a look is only for a folder that a person asked for in the web app.
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Context, Effect, Schema, Struct } from "effect"
import { Tool, Toolkit } from "effect/ai"
import { fault, faultOf } from "./FolderFaults.ts"
import { notOpened } from "./FolderWatchAccess.ts"
import { type CantWatch, FolderReport, FolderWatches } from "./FolderWatches.ts"
import { whyNot } from "./Unreadable.ts"
import { updatePaused, updatingMessage } from "./UpdatePause.ts"

export class FolderRefused extends Schema.TaggedError<FolderRefused>()("FolderRefused", {
  reason: Schema.String,
  message: Schema.String
}) {}

const Folder = Schema.Struct({ ...Struct.omit(FolderReport.fields, ["path"]), name: Schema.String })
const FolderId = Schema.String.annotate({ description: "The folder's object, from watched_folders." })

const closed = Context.make(Tool.Strict, true).pipe(Context.add(Tool.OpenWorld, false), Context.add(Tool.Destructive, false))

const WatchedFoldersTool = Tool.make("watched_folders", {
  description: "How the folders are doing that the server takes the owner's files from. state is the first of these that fits: stopped (nothing " +
    "reads it), waiting (it hasn't opened, or its disk doesn't answer), away (it isn't at its place), failing (no reading succeeds now), partly " +
    "(read, but not all of it), reading (not read yet since the server started, or being read again after what was wrong is over), watching (all " +
    "well). code and reason say why, slow what takes long. looking is true while the server reads the folder or is about to, as a look was " +
    "asked for. In stopped, waiting, away, failing and partly, files of the folder may be missing here or be older than on its disk, so say so when " +
    "an answer depends on them. notRead has the first files and folders that could not be read (kind file, folder, or refused for a name the " +
    "library doesn't take) and what is left out on purpose (left_out, such as a link: no trouble); notReadCount and leftOutCount count all of " +
    "each. A file dated ahead of the server's clock is among those not read until that time has passed. lastPass is the last reading that " +
    "was made, with the number of files the library has from it, and triedAt the last try, both since the server started. waitingCount counts " +
    "the files that reading left to a later one, because they were written a moment before: the library doesn't have them yet, or not as " +
    "they are now. Paths are inside the folder.",
  parameters: Tool.EmptyParams,
  success: Schema.Struct({ folders: Schema.Array(Folder) }), failure: FolderRefused
}).annotateMerge(closed.pipe(Context.add(Tool.Readonly, true), Context.add(Tool.Idempotent, true)))

const LookInFolder = Tool.make("look_in_folder", {
  description: "Have the server look into a watched folder now instead of at its next turn, after the person has put right what watched_folders " +
    "names. A reading that runs is not cut short. The answer is the folder as it is at this moment: call watched_folders again until its " +
    "looking is false. Only the person connects a folder, in the app, so a folder nobody asked for there is refused.",
  parameters: Schema.Struct({ folderId: FolderId }),
  success: Folder, failure: FolderRefused
}).annotateMerge(closed.pipe(Context.add(Tool.Readonly, false), Context.add(Tool.Idempotent, true)))

export const FolderTools = Toolkit.make(WatchedFoldersTool, LookInFolder)

// Why the server didn't look, in words of its own: those for the person name the folder's path.
const refusal = (error: CantWatch): FolderRefused => {
  const reason = error.reason ?? "check_failed"
  const words = reason === "not_asked" ? "Nobody asked the app to read this folder. Only the person connects a folder, in the app."
    : reason === "not_opened" ? notOpened
    : reason === "missing_root" ? `${fault("not_there").reason} The person can connect its disk, or add its new place in the app.`
    : reason === "access_denied" ? whyNot("EACCES")
    : reason.endsWith("_overlap") ? fault("overlaps").reason
    : "The server can't look into it now. watched_folders says how it is doing."
  return new FolderRefused({ reason, message: words })
}

export const FolderToolHandlers = FolderTools.toLayer(Effect.gen(function*() {
  const watches = yield* FolderWatches
  const store = yield* LakeStore
  const folders = Effect.map(watches.states, (all) => {
    const names = new Map(store.isStopped() ? [] : store.run(Queries.folders).map(({ id, name }) => [id, name]))
    return all.map(({ path: _, ...folder }): typeof Folder.Type => ({ ...folder, name: names.get(folder.folderId) ?? "" }))
  })
  return FolderTools.of({
    watched_folders: () => Effect.map(folders, (all) => ({ folders: all })),
    look_in_folder: ({ folderId }) => Effect.gen(function*() {
      if (updatePaused()) return yield* new FolderRefused({ reason: "updating", message: updatingMessage })
      yield* watches.look(folderId).pipe(Effect.catchTags({
        CantWatch: (error) => Effect.fail(refusal(error)),
        Unreadable: (error) => {
          const { code, reason } = faultOf(error)
          return Effect.fail(new FolderRefused({ reason: code, message: reason }))
        }
      }))
      const folder = (yield* folders).find((each) => each.folderId === folderId)
      return folder ?? (yield* new FolderRefused({ reason: "check_failed", message: "The server can't look into it now." }))
    })
  })
}))

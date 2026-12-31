// Why the server couldn't read a file or a directory, in words a person can act on. The folder
// watch lists what it couldn't read with the reason instead of skipping it (FolderWatch.ts).
import { Effect, Predicate, Schema } from "effect"

export class Unreadable extends Schema.TaggedError<Unreadable>()("Unreadable", {
  // The file system's error code, such as `EACCES`; null when the error had none.
  code: Schema.NullOr(Schema.String),
  reason: Schema.String,
  // The same for the server's log, where the reason names a folder or a place on this computer.
  logged: Schema.optionalKey(Schema.String),
  // Set when it is the app's own storage that failed, and not what a person gave it to read: the files it keeps (Intake.ts),
  // or its list of the watched folders (WatchedFolders.ts).
  store: Schema.optionalKey(Schema.Literals(["files", "list"])),
  // The file in the watched folder that was being copied then, and its size in bytes.
  path: Schema.optionalKey(Schema.String),
  size: Schema.optionalKey(Schema.Finite)
}) {}

const notAllowed = "The server isn't allowed to read it."
const reasons: Record<string, string> = {
  EACCES: notAllowed,
  // On a Mac this is what a refusal in its privacy settings gives.
  EPERM: `${notAllowed} On a Mac, allow it in System Settings › Privacy & Security, under Files & Folders or Full Disk Access.`,
  ENAMETOOLONG: "Its path is too long to open.",
  ENOENT: "It isn't there.",
  ENOTDIR: "It isn't a folder.",
  ENOSPC: "The disk that holds the blob store is full."
}

// The words for an error code of the file system: they name no path.
export const whyNot = (code: string | null): string =>
  code === null ? "Reading it failed." : reasons[code] ?? `Reading it failed (${code}).`

// Runs a call to Node's file system, and says in words why it failed.
export const attempt = <A>(run: () => Promise<A>): Effect.Effect<A, Unreadable> =>
  Effect.tryPromise({
    try: run,
    catch: (cause) => {
      const code = Predicate.hasProperty(cause, "code") && Predicate.isString(cause.code) ? cause.code : null
      return new Unreadable({ code, reason: whyNot(code) })
    }
  })

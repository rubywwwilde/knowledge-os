// Why the server couldn't read a file or a directory, in words a person can act on. The folder
// watch lists what it couldn't read with the reason instead of skipping it (FolderWatch.ts).
import { Effect, Predicate, Schema } from "effect"

export class Unreadable extends Schema.TaggedError<Unreadable>()("Unreadable", {
  // The file system's error code, such as `EACCES`; null when the error had none.
  code: Schema.NullOr(Schema.String),
  reason: Schema.String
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

// Runs a call to Node's file system, and says in words why it failed.
export const attempt = <A>(run: () => Promise<A>): Effect.Effect<A, Unreadable> =>
  Effect.tryPromise({
    try: run,
    catch: (cause) => {
      const code = Predicate.hasProperty(cause, "code") && Predicate.isString(cause.code) ? cause.code : null
      const reason = code === null ? "Reading it failed." : reasons[code] ?? `Reading it failed (${code}).`
      return new Unreadable({ code, reason })
    }
  })

// The rules for a file's path and for one version of it (docs/model.md, "File"). Only the
// operations apply them, before commit; the file events check only their shape, so these rules
// can change without a new event version (see Schema.ts).
import { DateTime, Option, Schema } from "effect"

// The ID of a file's content (docs/model.md, "Content"): `sha256:` and the SHA-256 of its bytes
// in lowercase hex. Computed from the bytes, as a number's ID is from the number, so every device
// names the same bytes alike. The content is not an object of the Lake: the ID names it and
// nothing more.
export const contentId = (sha256Hex: string): string => `sha256:${sha256Hex}`

// The hash in a content ID, which also names the bytes in the blob store.
export const contentHash = (id: string): string | undefined => /^sha256:([0-9a-f]{64})$/.exec(id)?.[1]

// A path is where a file is in the watched folder: names joined by `/`, relative to the folder,
// never starting at the root of a disk, with no empty, `.` or `..` name. `\` is an ordinary
// character in a name, as on macOS. It is kept exactly as the file system gives it, with no
// trimming and no Unicode normalisation: Finder writes names in NFD, and the path has to find the
// file again.
export const Path = Schema.String.check(
  Schema.isNonEmpty({ message: "A path names a file, so it can't be empty." }),
  Schema.makeFilter((path: string) => !path.includes("\u0000") && path.isWellFormed(), {
    message: "A path can't contain the NUL character or a lone surrogate.",
    expected: "a well-formed path without NUL"
  }),
  Schema.makeFilter((path: string) => !path.startsWith("/"), {
    message: "A path is relative to the watched folder, so it doesn't start with /.",
    expected: "a relative path"
  }),
  Schema.makeFilter((path: string) => path.split("/").every((name) => name !== "" && name !== "." && name !== ".."), {
    message: "A path is names joined by /, none of them empty, . or ...",
    expected: "a path without empty, . or .. names"
  })
)

// The last name in a path: the file's own name.
export const lastName = (path: string): string => path.split("/").at(-1) ?? ""

// A modification time as a version keeps it: UTC to the second, such as `2026-11-08T14:03:12Z`.
export const modifiedAt = (time: DateTime.DateTime): string => DateTime.formatIso(time).replace(/\.\d+Z$/, "Z")

// Whether the text is such a time, of a moment that exists.
const isModifiedAt = (text: string): boolean =>
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$/.test(text) &&
  Option.match(DateTime.make(text), { onNone: () => false, onSome: (time) => modifiedAt(time) === text })

// One version of a file: the file during a stretch when its bytes don't change. Only other bytes
// start another version: a new modification time or a new name doesn't.
export const Version = Schema.Struct({
  contentId: Schema.String.check(Schema.makeFilter((id: string) => contentHash(id) !== undefined, {
    message: "A content ID is sha256: and 64 lowercase hex digits.",
    expected: "a content ID"
  })),
  // The number of bytes.
  size: Schema.Int.check(Schema.makeFilter((size: number) => size >= 0 && Number.isSafeInteger(size), {
    message: "A file's size is a whole number of bytes, 0 or more.",
    expected: "a size in bytes"
  })),
  // The file's modification time as the file system reports it. A version keeps the one it was
  // first seen with. That is usually when its bytes changed in the world, but a program can set
  // it, so it can be earlier than the version before it. It is never when the Lake learned of
  // the version, which is the event's `at`.
  modifiedAt: Schema.String.check(Schema.makeFilter(isModifiedAt, {
    message: "A modification time is written in UTC to the second, such as 2026-11-08T14:03:12Z.",
    expected: "a modification time"
  }))
})
export type Version = typeof Version.Type

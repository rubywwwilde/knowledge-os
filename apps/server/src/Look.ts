// How a file looked at one moment: what the file system says of it that is different after any
// change to it. Two looks that are the same say that nothing wrote to the file between them, so
// the folder watch knows whether a file changed while it copied the bytes (BlobStore.ts),
// whether it changed since the server last read it (WatchedFiles.ts), and how long ago a file
// was last written to (FolderWatch.ts).
//
// For whether a file changed between two looks, the change time is what tells: the file system
// moves it at every write, and at a rename or a change of permissions on most file systems, and
// no program can set it. A modification time can be put back after a write. A file saved by
// writing another one and renaming it over this one has another inode number. For when a file's
// bytes were last written, neither time is enough alone (`writtenAt`).
//
// The times are in nanoseconds, as the file system keeps them: two writes can be a few
// microseconds apart.
import { Schema } from "effect"
import type { BigIntStats } from "node:fs"

export const Look = Schema.Struct({
  inode: Schema.BigInt,
  // In bytes.
  size: Schema.BigInt,
  // The modification time and the change time, in nanoseconds since 1970.
  modified: Schema.BigInt,
  changed: Schema.BigInt
})
export interface Look extends Schema.Schema.Type<typeof Look> {}

// How the file that `lstat` was asked about looks.
export const of = (stats: BigIntStats): Look => ({
  inode: stats.ino,
  size: stats.size,
  modified: stats.mtimeNs,
  changed: stats.ctimeNs
})

export const same = (a: Look, b: Look): boolean =>
  a.inode === b.inode && a.size === b.size && a.modified === b.modified && a.changed === b.changed

// When the file's bytes were last written, as far as its two times tell, in milliseconds since
// 1970, rounded down: the earlier of its change time and its modification time. A write moves
// both to the moment of the write. A rename, a tag or a change of permissions moves only the
// change time, and leaves the bytes as they were. A program that sets the modification time, as
// one that unpacks an archive does once it has written a file, moves the change time to that
// moment and the modification time wherever it likes, so neither time alone says when the bytes
// were written.
//
// It is fooled by a program that sets a file's modification time back and goes on writing later:
// between the two the file looks as if it was written long ago.
export const writtenAt = (look: Look): number =>
  Number((look.changed < look.modified ? look.changed : look.modified) / 1_000_000n)

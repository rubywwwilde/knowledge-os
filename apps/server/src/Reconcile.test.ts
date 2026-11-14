// What changed in the watched folder, worked out from plain values: the files the Lake has and
// the files in the folder (MAR-153).
import { contentId, type Version } from "@knowledge-os/lake/File"
import type { FileFacts } from "@knowledge-os/lake/queries"
import { assert, describe, it } from "@effect/vitest"
import { type Change, type Entry, knownContent, plan } from "./Reconcile.ts"

// A version whose content is named by one hex digit repeated.
const version = (digit: string, more: Partial<Version> = {}): Version => ({
  contentId: contentId(digit.repeat(64)),
  size: 12,
  modifiedAt: "2026-11-08T14:03:12Z",
  ...more
})
const empty = version("e", { size: 0 })

const inFolder = (path: string, digit: string | Version): Entry => ({
  path,
  version: typeof digit === "string" ? version(digit) : digit
})
// A file the Lake has in the folder, with its path as its ID.
const inLake = (path: string, digit: string | Version, more: Partial<FileFacts> = {}): FileFacts => ({
  id: path,
  version: typeof digit === "string" ? version(digit) : digit,
  folderId: "folder",
  path,
  gone: false,
  mediaType: "text/markdown",
  ...more
})
const gone = (path: string, digit: string | Version): FileFacts => inLake(path, digit, { gone: true })

const record = (path: string, digit: string | Version): Change => ({ _tag: "Record", ...inFolder(path, digit) })
const newPlacement = (id: string, path: string): Change => ({ _tag: "NewPlacement", id, path })
const newVersion = (id: string, digit: string | Version): Change => ({
  _tag: "NewVersion",
  id,
  version: typeof digit === "string" ? version(digit) : digit
})
const markGone = (id: string): Change => ({ _tag: "MarkGone", id })

// Finder writes Cyrillic names decomposed (NFD); typing gives them composed (NFC).
const nfd = "Дюна и ёж.epub".normalize("NFD")
const nfc = nfd.normalize("NFC")

describe("What changed in the watched folder", () => {
  it("records what the Lake doesn't have, and changes nothing that is the same", () => {
    assert.deepStrictEqual(plan([], [inFolder("b.md", "b"), inFolder("a/a.md", "a")], []), [
      record("a/a.md", "a"),
      record("b.md", "b")
    ])
    assert.deepStrictEqual(plan([inLake("a/a.md", "a"), inLake("b.md", "b")], [inFolder("b.md", "b"), inFolder("a/a.md", "a")], []), [])
  })

  it("an uploaded file, which has no path, is left alone", () => {
    const upload: FileFacts = {
      id: "upload",
      version: version("a"),
      folderId: null,
      path: null,
      gone: false,
      mediaType: "application/octet-stream"
    }
    assert.deepStrictEqual(plan([upload], [], []), [])
    // The same bytes in the folder are another file.
    assert.deepStrictEqual(plan([upload], [inFolder("a.md", "a")], []), [record("a.md", "a")])
  })

  it("other content at the same path is a new version, and another modification time alone is not", () => {
    assert.deepStrictEqual(plan([inLake("a.md", "a")], [inFolder("a.md", "b")], []), [newVersion("a.md", "b")])
    const touched = version("a", { modifiedAt: "2026-11-09T00:00:00Z" })
    assert.deepStrictEqual(plan([inLake("a.md", "a")], [inFolder("a.md", touched)], []), [])
  })

  it("the same content at another path is the same file, moved", () => {
    assert.deepStrictEqual(plan([inLake("a.md", "a")], [inFolder("archive/a.md", "a")], []), [newPlacement("a.md", "archive/a.md")])
    // A copy isn't a move: the file is still where it was.
    assert.deepStrictEqual(plan([inLake("a.md", "a")], [inFolder("a.md", "a"), inFolder("copy.md", "a")], []), [
      record("copy.md", "a")
    ])
    // Moved and touched on the way: still the version it had.
    const touched = version("a", { modifiedAt: "2026-11-09T00:00:00Z" })
    assert.deepStrictEqual(plan([inLake("a.md", "a")], [inFolder("b.md", touched)], []), [newPlacement("a.md", "b.md")])
    // Renamed to another extension: a move, and no version.
    assert.deepStrictEqual(plan([inLake("a.txt", "a")], [inFolder("a.md", "a")], []), [newPlacement("a.txt", "a.md")])
  })

  it("of two files with the same content, each move goes to the one that kept its name", () => {
    const lake = [inLake("a/x.md", "a"), inLake("a/y.md", "a")]
    assert.deepStrictEqual(plan(lake, [inFolder("b/y.md", "a"), inFolder("c/x.md", "a")], []), [
      newPlacement("a/y.md", "b/y.md"),
      newPlacement("a/x.md", "c/x.md")
    ])
  })

  it("new content at a new path is a new file, and the old one is gone", () => {
    assert.deepStrictEqual(plan([inLake("a.md", "a")], [inFolder("b.md", "b")], []), [markGone("a.md"), record("b.md", "b")])
    assert.deepStrictEqual(plan([inLake("a.md", "a")], [], []), [markGone("a.md")])
    assert.deepStrictEqual(plan([gone("a.md", "a")], [], []), [])
  })

  it("an empty file is never taken for another empty file that moved", () => {
    assert.deepStrictEqual(plan([inLake("a.md", empty)], [inFolder("b.md", empty)], []), [
      markGone("a.md"),
      record("b.md", empty)
    ])
    // It does come back to its own path.
    assert.deepStrictEqual(plan([gone("a.md", empty)], [inFolder("a.md", empty)], []), [newPlacement("a.md", "a.md")])
    assert.deepStrictEqual(plan([gone("a.md", empty)], [inFolder("b.md", empty)], []), [record("b.md", empty)])
  })

  it("a file that was gone comes back with the same content, at its path or another", () => {
    assert.deepStrictEqual(plan([gone("a.md", "a")], [inFolder("a.md", "a")], []), [newPlacement("a.md", "a.md")])
    assert.deepStrictEqual(plan([gone("a.md", "a")], [inFolder("b/a.md", "a")], []), [newPlacement("a.md", "b/a.md")])
    // Other content at the path of a file that is gone is a new file.
    assert.deepStrictEqual(plan([gone("a.md", "a")], [inFolder("a.md", "b")], []), [record("a.md", "b")])
    // A file still in the folder is the one that moved, before one that was gone.
    assert.deepStrictEqual(plan([gone("a.md", "a"), inLake("b.md", "a")], [inFolder("c.md", "a")], []), [
      newPlacement("b.md", "c.md")
    ])
    // Of two that were gone, the one that was at this path.
    assert.deepStrictEqual(plan([gone("a.md", "a"), gone("b.md", "a")], [inFolder("b.md", "a")], []), [
      newPlacement("b.md", "b.md")
    ])
  })

  it("a rename that changes only the case of letters is a move, with or without an edit", () => {
    assert.deepStrictEqual(plan([inLake("Дюна.epub", "a")], [inFolder("дюна.epub", "a")], []), [
      newPlacement("Дюна.epub", "дюна.epub")
    ])
    assert.deepStrictEqual(plan([inLake("Дюна.epub", "a")], [inFolder("дюна.epub", "b")], []), [
      newPlacement("Дюна.epub", "дюна.epub"),
      newVersion("Дюна.epub", "b")
    ])
  })

  it("the same name in the other Unicode form is the same file", () => {
    assert.notStrictEqual(nfd, nfc)
    assert.deepStrictEqual(plan([inLake(nfd, "a")], [inFolder(nfd, "a")], []), [])
    // The folder was copied by a tool that composes names, and the file was edited.
    assert.deepStrictEqual(plan([inLake(`books/${nfd}`, "a")], [inFolder(`books/${nfc}`, "b")], []), [
      newPlacement(`books/${nfd}`, `books/${nfc}`),
      newVersion(`books/${nfd}`, "b")
    ])
  })

  it("a volume that tells a.md from A.md keeps them as two files", () => {
    const lake = [inLake("A.md", "a"), inLake("a.md", "b")]
    assert.deepStrictEqual(plan(lake, [inFolder("A.md", "a"), inFolder("a.md", "b")], []), [])
    // With two spellings in the folder and one in the Lake, the spelling decides nothing.
    assert.deepStrictEqual(plan([inLake("a.MD", "c")], [inFolder("A.md", "a"), inFolder("a.md", "b")], []), [
      markGone("a.MD"),
      record("A.md", "a"),
      record("a.md", "b")
    ])
  })

  it("the path decides before the content does", () => {
    // Two files swapped their paths: each path has a new version.
    const lake = [inLake("a.md", "a"), inLake("b.md", "b")]
    assert.deepStrictEqual(plan(lake, [inFolder("a.md", "b"), inFolder("b.md", "a")], []), [
      newVersion("a.md", "b"),
      newVersion("b.md", "a")
    ])
    // a.md was renamed to b.md, whose own file was renamed to c.md.
    assert.deepStrictEqual(plan(lake, [inFolder("b.md", "a"), inFolder("c.md", "b")], []), [
      markGone("a.md"),
      newVersion("b.md", "a"),
      record("c.md", "b")
    ])
  })

  it("a file whose path couldn't be read, or where the file isn't settled, stays as it is", () => {
    const lake = [inLake("a.md", "a"), inLake("locked/b.md", "b"), inLake("locked/deep/c.md", "c"), inLake("lockedx.md", "d")]
    assert.deepStrictEqual(plan(lake, [], [{ path: "a.md", directory: false }, { path: "locked", directory: true }]), [
      markGone("lockedx.md")
    ])
    // Its content elsewhere is another file, not a move: nobody saw it leave.
    assert.deepStrictEqual(plan([inLake("a.md", "a")], [inFolder("b.md", "a")], [{ path: "a.md", directory: false }]), [
      record("b.md", "a")
    ])
    // A file that was gone and is being written again at its path isn't back yet.
    assert.deepStrictEqual(plan([gone("a.md", "a")], [], [{ path: "a.md", directory: false }]), [])
  })

  it("on a volume that tells a.md from A.md, a file that isn't settled or can't be read leaves the other as it is", () => {
    const lake = [inLake("A.md", "a"), inLake("a.md", "b")]
    // `A.md` is hidden, and `a.md` was read: edited, or as it was.
    assert.deepStrictEqual(plan(lake, [inFolder("a.md", "c")], [{ path: "A.md", directory: false }]), [newVersion("a.md", "c")])
    assert.deepStrictEqual(plan(lake, [inFolder("a.md", "b")], [{ path: "A.md", directory: false }]), [])
    // So with the files of a folder that can't be read, beside one spelled differently that can.
    const folders = [inLake("Locked/a.md", "a"), inLake("locked/a.md", "b")]
    assert.deepStrictEqual(plan(folders, [inFolder("locked/a.md", "b")], [{ path: "Locked", directory: true }]), [])
  })

  it("two files the Lake has at one path, which only a merge can leave, end as one", () => {
    const lake = [inLake("a.md", "a", { id: "1" }), inLake("a.md", "b", { id: "2" })]
    assert.deepStrictEqual(plan(lake, [inFolder("a.md", "a")], []), [markGone("2")])
  })
})

describe("The content the Lake already knows", () => {
  const found = (path: string, more: { size?: number; modifiedAt?: string } = {}) => ({
    path,
    size: 12,
    modifiedAt: "2026-11-08T14:03:12Z",
    ...more
  })

  it("is that of the file at exactly this path with the same size and modification time", () => {
    const known = knownContent([inLake("a.md", "a"), gone("b.md", "b")])
    assert.strictEqual(known(found("a.md")), version("a").contentId)
    // A file that was gone and is back as it was.
    assert.strictEqual(known(found("b.md")), version("b").contentId)
    assert.strictEqual(known(found("a.md", { size: 13 })), undefined)
    assert.strictEqual(known(found("a.md", { modifiedAt: "2026-11-08T14:03:13Z" })), undefined)
    assert.strictEqual(known(found("A.md")), undefined)
    assert.strictEqual(known(found("c.md")), undefined)
  })

  it("is that of the file there now rather than of one that was there once", () => {
    const known = knownContent([gone("a.md", "a"), inLake("a.md", "b", { id: "now" })])
    assert.strictEqual(known(found("a.md")), version("b").contentId)
  })
})

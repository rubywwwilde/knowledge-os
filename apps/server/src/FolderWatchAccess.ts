// Whether a watched folder opens, found out by a program of its own before the server opens the folder itself.
//
// Opening a folder can take any time. macOS holds the call back until someone at the Mac's screen has said whether the
// server may read Documents, Desktop, Downloads or another disk, and a network disk that went away may never answer. In
// the server such a call takes one of the four threads Node has for files, and starting a native watch takes the one
// thread that serves everything. A child that waits holds up nobody. macOS asks about the program that is responsible for
// the child, which is responsible for the server too, so one answer holds for both.
//
// The child only finds out that there is an answer. What the answer is, such as a refusal or a folder that isn't there,
// the server's own call then says.

// The turns of the folders are Effect's `PartitionedSemaphore`, which it calls unstable. The version of Effect is pinned.
// @effect-diagnostics unstableApiUsage:off
import { Context, Duration, Effect, Fiber, Option, PartitionedSemaphore, Semaphore } from "effect"
import { spawn } from "node:child_process"
import * as fs from "node:fs/promises"

// How much of the folder has to answer: the folder's entry (0), the folder itself (1), or, when left out, everything the
// folder watch lists (FolderListing.ts), because macOS asks about a folder inside a watched one apart.
export type Depth = 0 | 1

// The children that haven't ended, by what they were asked. A question on the Mac's screen stays there when nobody waits
// for the child any more, and whoever asks the same again waits for the same child.
const asked = new Map<string, Promise<void>>()

const ask = (path: string, depth?: Depth) =>
  Effect.promise(() => {
    // Only a whole path: any other could be read as an option of `find`.
    if (!path.startsWith("/")) return Promise.resolve()
    const key = `${depth ?? "-"}${path}`
    const waiting = asked.get(key)
    if (waiting !== undefined) return waiting
    const child = new Promise<void>((resolve) => {
      const limit = depth === undefined ? [] : ["-maxdepth", String(depth)]
      // It lists folders and prints nothing that is read. `-prune` leaves out what the folder watch leaves out.
      const find = spawn("/usr/bin/find", ["-H", path, "-mindepth", "1", ...limit, "-name", ".*", "-prune"], {
        cwd: "/", env: {}, stdio: "ignore"
      })
      find.once("error", () => resolve())
      find.once("close", () => resolve())
      find.unref()
    }).catch(() => undefined).finally(() => { asked.delete(key) })
    asked.set(key, child)
    return child
  })

export const FolderAccess = Context.Reference<{
  // Ends when the folder has answered, whatever it answered.
  readonly ask: (path: string, depth?: Depth) => Effect.Effect<void>
  // How long a folder may take before a person is told. The tests shorten it.
  readonly patience: Duration.Input
}>("knowledge-os/server/FolderAccess", { defaultValue: () => ({ ask, patience: Duration.seconds(10) }) })

// Why a folder can't be read now, and what a person can do. macOS names the program that was started first: the updater's
// `python3` in an installation with the updater, or else `node`.
const ifAsked = (what: string) => `If the server's Mac asks whether \`python3\` or \`node\` may access ${what}, allow it there.`
const whatToDo = `${ifAsked("it or a folder in it")} If it is on a network disk, check that the disk answers.`
// Nothing can be said of the folder yet.
export const notOpened = `It hasn't opened yet. ${whatToDo}`
// It had opened, and passes were made over it.
export const stopped = `It has stopped answering. ${whatToDo}`
// It opens. A folder in it may not, or there is only much to look through: the child doesn't tell the two apart.
export const slowWalk =
  `Looking through it takes long. ${ifAsked("a folder in it")} If a network disk is in it, check that the disk answers.`
export const slowRead = "Reading it takes long. If it, or a part of it, is on a network disk or in iCloud Drive, check that it answers."
export const slowSave = "Saving to the app's own storage takes long. Check that its disk answers."
export const othersFirst =
  "It waits for its turn: other watched folders are being read. If one of them is on a network disk or in iCloud Drive, check that it answers."

// What was asked, had no answer before the patience ended, and still has none: asked again, nobody waits for it anew.
const unanswered = new Set<string>()

// Whether the folder answers before the patience ends.
export const opens = Effect.fnUntraced(function*(path: string, depth: Depth) {
  const { ask, patience } = yield* FolderAccess
  const key = `${depth}${path}`
  if (unanswered.has(key)) return false
  if (Option.isSome(yield* Effect.timeoutOption(ask(path, depth), patience))) return true
  unanswered.add(key)
  yield* Effect.forkDetach(Effect.ensuring(ask(path, depth), Effect.sync(() => unanswered.delete(key))))
  return false
})

// Told why a watch is held up, for as long as it is: interrupted when that is over. A pass that nobody watches tells nobody.
export const HeldUp = Context.Reference<(reason: string) => Effect.Effect<never>>("knowledge-os/server/HeldUp", {
  defaultValue: () => () => Effect.never
})

// Tells why, once the patience ends and until it is interrupted.
const telling = <R>(why: Effect.Effect<string, never, R>) =>
  Effect.gen(function*() {
    const { patience } = yield* FolderAccess
    const tell = yield* HeldUp
    return yield* Effect.sleep(patience).pipe(
      Effect.andThen(why),
      Effect.flatMap(tell),
      Effect.forkChild
    )
  })

// Runs `effect` for as long as it takes, and tells why when it takes longer than the patience.
export const patiently = <A, E, R, R2>(effect: Effect.Effect<A, E, R>, why: Effect.Effect<string, never, R2>) =>
  Effect.flatMap(telling(why), (told) => Effect.ensuring(effect, Fiber.interrupt(told)))

// A disk can also stop answering in the middle of a pass, and each call on it then keeps a thread. So all work on watched
// folders together takes at most three of Node's four threads for files, and the pages, the originals and the notes can still
// be read. The work on one disk takes at most two of the three, so the folders on another disk go on. The work on one folder
// takes one of those two, because a disk that answers can have files that don't, such as those that iCloud Drive has yet to
// bring. That holds for a folder alone on its disk too: another may be added while its files hang, and a pass that fails at one
// file gives back the turns of all, though a call that hangs keeps its thread. Whoever waits is served in turn: the folders of
// a disk, and the disks.
const everywhere = PartitionedSemaphore.makeUnsafe<number | undefined>({ permits: 3 })
const onOneDisk = new Map<number | undefined, PartitionedSemaphore.PartitionedSemaphore<string>>()
const inOneFolder = new Map<string, Semaphore.Semaphore>()
const kept = <K, V>(all: Map<K, V>, key: K, make: () => V) => {
  const known = all.get(key) ?? make()
  all.set(key, known)
  return known
}

// The device number of the disk each watched folder is on, once it is known. The others count as on one disk together.
const disks = new Map<string, number | undefined>()

// Gives the turn back and waits for the next, so that others needn't wait for the whole of a large file.
export const GiveWay = Context.Reference<Effect.Effect<void>>("knowledge-os/server/GiveWay", { defaultValue: () => Effect.void })

// Work on the disk of the folder at `root`, in its turn. `slow` is why it takes longer than the patience when the folder answers,
// asked for only then.
export const onDisk = (root: string, slow: () => string = () => slowRead) => <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.suspend(() => {
    const disk = disks.get(root)
    const turns = kept(onOneDisk, disk, () => PartitionedSemaphore.makeUnsafe<string>({ permits: 2 }))
    const why = Effect.map(opens(root, 1), (isOpen) => isOpen ? slow() : stopped)
    let isMine = false
    let isOver = false
    const end = Effect.suspend(() => {
      if (!isMine) return Effect.void
      isMine = false
      return Effect.andThen(everywhere.release(1), turns.release(1))
    })
    const take = Effect.flatMap(telling(Effect.succeed(othersFirst)), (told) =>
      Effect.uninterruptibleMask((restore) =>
        restore(turns.take(root, 1)).pipe(
          Effect.andThen(restore(everywhere.take(disk, 1)).pipe(Effect.onInterrupt(() => turns.release(1)))),
          Effect.andThen(Effect.suspend(() => {
            isMine = true
            // Nobody waits for the work any more, though a call it made goes on.
            return isOver ? end : Effect.void
          }))
        )
      ).pipe(Effect.ensuring(Fiber.interrupt(told))))
    const giveWay = Effect.suspend(() => isOver ? Effect.void : Effect.andThen(end, take))
    return Effect.andThen(take, patiently(Effect.provideService(effect, GiveWay, giveWay), why)).pipe(
      Effect.ensuring(Effect.suspend(() => {
        isOver = true
        return end
      }))
    )
  }).pipe(kept(inOneFolder, root, () => Semaphore.makeUnsafe(1)).withPermit)

// Finds out on which disk the folder is, which can be another each time it is plugged in. Asked once the child has had an
// answer, so what still hangs here is a disk that stopped at that moment.
export const findDisk = (root: string) =>
  Effect.promise(() => fs.stat(root).then(({ dev }) => dev, () => undefined)).pipe(
    onDisk(root),
    Effect.map((disk) => { disks.set(root, disk) })
  )

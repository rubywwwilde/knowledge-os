// How old the last copy of the library is and why there is no newer one, in words (SPEC-357, AC-3), and when the page asks for it.
// The server says when the notice is due and which cause holds the copies back (apps/server/src/StorageHealth.ts): the number of days is
// the installation's setting and is not written here. No words promise that a copy can be opened on another Mac.
import type { Health } from "./models.ts"

type Backup = Health["backup"]

const dayMs = 86_400_000
const moment = (iso: string) => new Date(iso).toLocaleString([], { dateStyle: "long", timeStyle: "short" })
const again = ({ press }: Told) => `It is tried again by itself${press}.`
/** Where the person chooses the disk and makes a copy now: the page (SPEC-359). The window «Копия на диск» is still there, but the words send here. */
export const copyPlace = "Models, Storage and backup"
const byWindow = `in ${copyPlace}.`
const lookThere = "Open «Состояние»."

/** What a sentence can tell: since when the cause holds, if that is known (for `schedule_silent`, when the schedule last ran), the code of a
 * copy that failed, what becomes of the next copy when nothing holds it any more, and the press that needs no waiting, where its button is. */
interface Told { readonly since: string | undefined; readonly reason: string | undefined; readonly next: string; readonly press: string }
type Words = Readonly<Record<string, (told: Told) => string>>
const wordsOf = (words: Words, code: string | null | undefined) => typeof code === "string" && Object.hasOwn(words, code) ? words[code] : undefined

const anyFailure = ({ reason }: Told) => `the last attempt failed${reason === undefined ? "" : ` with the code ${reason}`}. Check that the backup disk is ` +
  `connected, then make a copy now ${byWindow} If it fails again, ${reason === undefined ? "tell" : "give this code to"} whoever helps you.`

/** Why a copy failed or was not tried, by the updater's code: all of `REASONS` in apps/updater/care.py. "By itself" only where another try can go
 * well without the person. After a failure that had closed the app it comes only hours later, so none of those says how soon. */
const failedWords: Words = {
  update_incomplete: () => "an update or restore of Knowledge OS hasn't ended, and no copy is made until it has. Open «Состояние» to see what it waits for.",
  busy: ({ next }) => `an update, a restore or another copy was at work when it was time for this one. When it has ended, ${next}`,
  disk_not_chosen: () => `no disk is chosen for the copies. Connect an external disk and choose it in ${copyPlace}.`,
  not_set_up: () => "this installation isn't set up for copies and updates. Run setup, as the installation guide says.",
  pointer_unreadable: () => "the record of where the library is can't be read, and without it Knowledge OS won't start again. " +
    'The command "store restore" with the number of the last copy brings it back.',
  backup_folder_missing: () => `the folder with the copies isn't on the backup disk. Put it back, or choose the disk again ${byWindow}`,
  backup_folder_unsuitable: () => `the folder on the backup disk isn't suitable for the copies of this library. Choose another disk ${byWindow}`,
  io_error: ({ press }) => `at the last attempt a file or a disk couldn't be read or written. Check that the backup disk is connected: then it is tried again by itself${press}.`,
  store_in_use: (told) => `at the last attempt the library's data was still open in a program. ${again(told)}`,
  port_in_use: (told) => `at the last attempt another program was using the address of Knowledge OS. ${again(told)}`,
  interrupted: (told) => `the last attempt was interrupted. ${again(told)}`,
  launch_label_unknown: () => "the file macOS starts Knowledge OS with can't be read. Give the code launch_label_unknown to whoever helps you.",
  // What the program refuses a press with (SPEC-359): the page's own request, before any copy.
  disk_not_found: () => "that disk isn't connected any more. Connect it and look for the disks again, or choose another one.",
  disk_not_encrypted: () => "that disk is not encrypted, and the copies of the library on it could be read by anyone who has the disk. Choose it again and confirm, or choose another disk.",
  app_failed: () => "macOS did not let Knowledge OS set up the program that makes the copies. Give the code app_failed to whoever helps you."
}

/** Each cause in its own sentence. */
const causeWords: Words = {
  disk_away: ({ reason, next }) => reason === "disk_not_mounted"
    ? `the backup disk is connected but not open. Enter its password if macOS asks for it, or unplug the disk and connect it again. Then ${next}`
    : `the backup disk wasn't connected when it was last looked for. Connect it, and ${next} If you have erased or replaced it, choose the disk again ${byWindow}`,
  disk_refused: () => "macOS doesn't let Knowledge OS use the backup disk. Allow it in System Settings → Privacy & Security → Files & Folders → " +
    "Knowledge OS → Removable Volumes. macOS asks for this Mac's password there.",
  disk_silent: () => "the backup disk doesn't answer. macOS may be waiting for your answer on the screen of this Mac. If there is no question, " +
    "unplug the disk and connect it again.",
  no_room: () => `the backup disk hasn't enough free space for another copy. Free some space on it, or choose another disk ${byWindow}`,
  disk_rights: () => `this user of the Mac may not write to the backup disk. Choose another disk ${byWindow}`,
  disk_readonly: () => `the backup disk is read-only. Choose another disk ${byWindow}`,
  graph_running: ({ since, next }) => `the graph has been running${since === undefined ? "" : ` since ${since}`}. When it ends, ${next}`,
  tab_open: ({ next }) => `Knowledge OS is open in a browser. Close all its pages, and ${next}`,
  // The schedule had no answer from it: it was closed, still starting or too busy.
  app_not_running: ({ next }) => `Knowledge OS didn't answer when it was time for a copy. Now that it runs, ${next}`,
  copy_failed: (told) => (wordsOf(failedWords, told.reason) ?? anyFailure)(told),
  // The server knows only that nothing has looked for a while: sleep is named first, and the switch after it. That look may have made no copy.
  schedule_silent: ({ since }) => `the schedule for copies hasn't run${since === undefined ? "" : ` since ${since}`}. ` +
    "If this Mac was asleep or off, it runs again within an hour. Otherwise check that this Mac's own disk isn't full and that Knowledge OS " +
    "is switched on in System Settings → General → Login Items.",
  cause_unknown: () => `the reason isn't known. ${lookThere}`
}

/** What keeps the next copy from being made, by the health's one reading, or undefined when nothing does or its code has no words here. */
const causeSentence = (backup: Pick<Backup, "cause" | "causeReason" | "causeSince" | "nextWaits">, format: (iso: string) => string, press = "") =>
  wordsOf(causeWords, backup.cause)?.({ since: backup.causeSince ? format(backup.causeSince) : undefined, reason: backup.causeReason, press,
    // The schedule looks every hour, and closes the app again only hours after a copy that failed.
    next: `the next copy is made by itself, usually within ${backup.nextWaits === true ? "a day" : "an hour"}${press}.` })

/** Why a press was refused, by the program's code, for the page that pressed. */
export const refusalSentence = (code: string): string =>
  (wordsOf(failedWords, code) ?? anyFailure)({ since: undefined, reason: code, next: "the next copy is made by itself.", press: "" })

const switchedOn = "Knowledge OS is switched on in System Settings → General → Login Items, then press again."

/** The same cause beside the button on the Models page (SPEC-359). While that page is open the schedule waits for it to be closed, so each
 * "by itself" also names the press. `interrupted`: the last look was killed, of which the health learns only with the next one. A look is cut
 * also when the person switches the agent off, and then no other one comes; a press loads it again. */
export const causeByButton = (backup: Backup, interrupted: boolean, format: (iso: string) => string = moment): string | undefined => {
  const press = "; “Make a copy now” makes one at once"
  return interrupted ? `${causeSentence({ cause: "copy_failed", causeReason: "interrupted" }, format, press)} If no copy comes, check that ${switchedOn}`
    : causeSentence(backup, format, press)
}

/** A request that no look has taken for this long: the agent that takes it does not run. */
export const notTakenAfterMs = 2 * 60_000
export const notTakenSentence = `Nothing has taken the request for two minutes. Check that ${switchedOn}`

const age = (ms: number) => {
  const days = Math.floor(ms / dayMs)
  return days < 1 ? "less than a day" : days === 1 ? "1 day" : `${days} days`
}

/** How old the last copy is and the cause, as one text; `format` says a time in words. */
export const copySentence = (backup: Backup, format: (iso: string) => string = moment): string => {
  const cause = causeSentence(backup, format)
  const free = backup.cause === null ? " The next one is made by itself." : ""
  const known = backup.ageMs !== null ? `The last copy of this library is ${age(backup.ageMs)} old`
    : backup.reason === "no_copy" ? "This library has no copy yet" : undefined
  if (known !== undefined) return cause !== undefined ? `${known}: ${cause}` : `${known}.${free}`
  const head = backup.verifiedAt === null ? "The record of the last copy of this library can't be read, so its age isn't known."
    : `The last copy of this library is dated ${format(backup.verifiedAt)}, later than this Mac's clock, so its age isn't known.`
  return backup.cause === "cause_unknown" ? `${head} ${lookThere}` : cause === undefined ? head + free : `${head} The next one waits: ${cause}`
}

/** The originals the last copy lacks, apart from its age, or undefined when it has them all. */
export const lostSentence = (backup: Backup): string | undefined => {
  const files = (count: number) => count === 1 ? "1 original file" : `${count} original files`
  const missing = backup.originalsMissing ?? 0
  const damaged = backup.originalsDamaged ?? 0
  const lines = [
    ...(missing > 0 ? [`The last copy lacks ${files(missing)}: the library had already lost ${missing === 1 ? "it" : "them"}.`] : []),
    ...(damaged > 0 ? [`In the last copy ${files(damaged)} ${damaged === 1 ? "is" : "are"} damaged, as in the library.`] : [])
  ]
  return lines.length === 0 ? undefined : lines.join(" ")
}

/** What stands above every page: nothing until the server says that the notice is due. Lost originals alone call for no notice. */
export const noticeLines = (backup: Backup): ReadonlyArray<string> =>
  backup.noticeDue === true ? [copySentence(backup), lostSentence(backup)].filter((line) => line !== undefined) : []

// ---- When the page asks ---------------------------------------------------------------------------------------------------------------

// The cause changes with the schedule's look, once an hour. After a copy the notice goes with the next answer.
export const askEvery = 5 * 60_000

export interface CopyWatchDeps {
  /** One reading of the health answer; undefined when none came. */
  readonly read: () => Promise<Backup | undefined>
  readonly setTimeout: (callback: () => void, ms: number) => unknown
  readonly clearTimeout: (handle: unknown) => void
  readonly hidden: () => boolean
  /** Calls back when the page becomes visible; answers how to stop. */
  readonly onVisible: (callback: () => void) => () => void
  /** Whether the person is typing in a field now, and a call back when that has ended; it answers how to stop. */
  readonly typing: () => boolean
  readonly onTyped: (callback: () => void) => () => void
}

/** Asks at once, every `askEvery` while the page is visible and when it becomes visible. `show` gets the lines only when they change, so
 * a screen reader says them once, and never while the person types: the notice would push the field away. No answer keeps the last lines. */
export const createCopyWatch = (deps: CopyWatchDeps, show: (lines: ReadonlyArray<string>) => void) => {
  let shown: ReadonlyArray<string> = []
  let latest: ReadonlyArray<string> = []
  let timer: unknown
  let opened = false
  let asking = false
  let answers = 0

  const settle = () => {
    if (!opened || deps.typing() || latest.join("\n") === shown.join("\n")) return
    shown = latest
    show(shown)
  }
  const schedule = () => {
    if (timer !== undefined) deps.clearTimeout(timer)
    timer = !opened || deps.hidden() ? undefined : deps.setTimeout(() => void ask(), askEvery)
  }
  /** A reading that somebody else made, such as the Models page: it counts as this one's. */
  const seen = (backup: Backup) => {
    answers += 1
    latest = noticeLines(backup)
    settle()
    schedule()
  }
  const ask = async () => {
    if (!opened || asking) return
    asking = true
    const before = answers
    const backup = await deps.read().catch(() => undefined)
    asking = false
    if (backup !== undefined && answers === before) seen(backup)     // a newer reading came meanwhile: this one is the older
    else schedule()
  }
  const open = (): (() => void) => {
    opened = true
    const stops = [deps.onVisible(() => void ask()), deps.onTyped(settle)]
    void ask()
    return () => {
      opened = false
      schedule()
      stops.forEach((stop) => stop())
    }
  }
  return { open, seen }
}

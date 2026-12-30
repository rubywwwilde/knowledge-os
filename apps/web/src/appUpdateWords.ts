// The updates of Knowledge OS on the page (SPEC-360): where one stands, in words, and when the page asks. There is one state, `Known`: the server's
// latest answer and the one request this page follows. `stepOf` says where the update stands from it alone, and `said` puts that into words. The
// notice above every page and the section on the Models page (appUpdate.tsx) are two views of the same step, so they cannot contradict each other.
//
//   step       when                                                                what the person reads
//   nothing    no newer version is ready, or none for this page                    (nothing)
//   ready      a newer version is ready                                            Knowledge OS 1.0.3 is ready. … [Update now] [What's new] [Later]
//   starting   pressed, and the app is not closed yet                              Starting the update…
//   untaken    pressed, and nothing has taken the request for two minutes          Nothing has taken the request … [Try again]
//   closed     the server does not answer                                          Knowledge OS is closed for the update…
//   under_way  it was closed and answers again as the former version               The update is under way…
//   checking   the new version answers and is not accepted yet                     Checking the new version…
//   waits      the launcher answers in place of the server: it needs a person      Knowledge OS can't open by itself now. …
//   long       half an hour has passed without an end                              … Open «Состояние» …
//   failed     returned, refused or stuck, or the press was refused                why, what is true now and what to do [Try again]
//              on every page, while the last try of the ready version was cut or   the same
//              taken back (`lastTry`)
//   done       the new version is in use, and this page is still of the former one Knowledge OS is updated. … [Reload]
//   updated    the page that pressed has loaded itself again                       Knowledge OS is updated to 1.0.3. [Close]
//   other      another version is in use than when this page was opened            Knowledge OS is now … [Reload]
import { Schema } from "effect"
import { notTakenAfterMs, notTakenSentence } from "./copyAge.ts"

const Id = Schema.String.check(Schema.isPattern(/^[0-9A-Za-z-]{1,64}$/))
const Outcome = Schema.Literals(["done", "returned", "refused", "stuck"])
const Answer = Schema.Struct({
  available: Schema.Boolean,
  installed: Schema.NullOr(Schema.Struct({ commit: Schema.String, version: Schema.NullOr(Schema.String) })),
  checkedAt: Schema.NullOr(Schema.String),
  failed: Schema.NullOr(Schema.String),
  looking: Schema.Boolean,
  ready: Schema.NullOr(Schema.Struct({
    version: Schema.String, commit: Schema.String, notes: Schema.NullOr(Schema.String.check(Schema.isPattern(/^https:\/\/github\.com\//))), minutes: Schema.Finite, byHand: Schema.Boolean
  })),
  pending: Schema.NullOr(Schema.Struct({ id: Id, commit: Schema.NullOr(Schema.String), taken: Schema.Boolean })),
  answer: Schema.NullOr(Schema.Struct({ id: Id, commit: Schema.NullOr(Schema.String), outcome: Outcome, reason: Schema.NullOr(Schema.String) }))
})
export type Answer = typeof Answer.Type
export const decodeAnswer = Schema.decodeUnknownOption(Answer)

/** One reading: the server's answer, no answer (`closed`), or the launcher's, which answers for a server that it cannot start (`waits`). */
export type Reading = Answer | "closed" | "waits"

/** The request this page follows. Kept for a reload. */
const Followed = Schema.Struct({
  /** What the server calls it: null while the press is on its way, and after a press whose answer never came. */
  id: Schema.NullOr(Id),
  commit: Schema.NullOr(Schema.String),
  version: Schema.NullOr(Schema.String),
  /** This page pressed. Only such a page loads itself again. */
  pressed: Schema.Boolean,
  /** Why the press was refused: the server's code. */
  refused: Schema.NullOr(Schema.String),
  /** How long the page has been looking since the press. A computer that slept does not add its sleep. */
  waited: Schema.Finite,
  /** The server has been away since the press. */
  away: Schema.Boolean,
  /** The last request that the server had told the end of when this page pressed: what it says of that one is no answer to the press. */
  former: Schema.NullOr(Id),
  /** It is over, and this is what the server said then (`stateOf`). Its end is told only as long as the server says the same. */
  over: Schema.NullOr(Schema.String)
})
export type Followed = typeof Followed.Type
export const decodeFollowed = Schema.decodeUnknownOption(Followed)

export interface Known {
  /** The server's last answer. It stays while the server is away. */
  readonly answer: Answer | undefined
  readonly contact: "answers" | "closed" | "waits"
  /** The commit that was installed when this page was opened. */
  readonly opened: string | undefined
  readonly followed: Followed | undefined
  /** The press on **Check now**: on its way, or refused with a code. The end of a look is in the answer. */
  readonly look: "asked" | "busy" | "unavailable" | undefined
}
export const nothingKnown: Known = { answer: undefined, contact: "answers", opened: undefined, followed: undefined, look: undefined }

const longAfterMs = 30 * 60_000

/** What can make the end of a request old: another version in use or ready, or a later request. */
const stateOf = ({ answer, installed, ready }: Answer) => [installed?.commit, ready?.commit, answer?.id].join(" ")

/** What a reading changes. `elapsed`: how long after the last one it was made. */
export const heard = (known: Known, reading: Reading, elapsed: number): Known => {
  const waiting = known.followed === undefined || known.followed.refused !== null || known.followed.over !== null ? known.followed
    : { ...known.followed, waited: known.followed.waited + elapsed, away: known.followed.away || reading === "closed" }
  if (typeof reading === "string") return { ...known, contact: reading, followed: waiting }
  const news = reading.looking || reading.checkedAt !== known.answer?.checkedAt || reading.failed !== known.answer.failed
  return {
    answer: reading, contact: "answers", opened: known.opened ?? reading.installed?.commit,
    // The first answer after the press says itself whether a look is at work. A refusal stays until there is something newer.
    look: known.look === "asked" || news ? undefined : known.look,
    followed: reading.available ? follow(waiting, reading) : waiting
  }
}

/** The request to follow after an answer of the server. */
const follow = (followed: Followed | undefined, reading: Answer): Followed | undefined => {
  const { answer, installed, pending, ready } = reading
  if (pending !== null && pending.id !== followed?.id) {
    // Asked for in another tab, or by the press of this one whose answer never came.
    const mine = followed !== undefined && followed.commit === pending.commit
    return { id: pending.id, commit: pending.commit, version: mine ? followed.version : ready?.commit === pending.commit ? ready.version : null,
      pressed: mine && followed.pressed, refused: null, waited: 0, away: false, former: null, over: null }
  }
  if (followed === undefined || pending !== null) return followed
  const over = stateOf(reading)
  if (followed.over !== null) return followed.over === over ? followed : undefined
  // Refused, and the version it was for is not the one that is ready any more.
  if (followed.refused !== null) return ready !== null && ready.commit !== followed.commit ? undefined : { ...followed, over }
  const told = answer !== null && (answer.id === followed.id || followed.id === null && answer.id !== followed.former && answer.commit === followed.commit)
  const changed = followed.commit !== null && installed?.commit === followed.commit
  if (told || changed) return { ...followed, id: told ? answer.id : followed.id, over }
  // Nothing came of the press, or nothing is left of the request and nothing was installed by it.
  return followed.id === null ? { ...followed, refused: "no_answer", over } : undefined
}

export type Step =
  | { readonly kind: "nothing" | "starting" | "untaken" | "closed" | "under_way" | "checking" | "waits" | "long" }
  | { readonly kind: "ready"; readonly ready: NonNullable<Answer["ready"]> }
  | { readonly kind: "failed"; readonly outcome: "returned" | "refused" | "stuck"; readonly reason: string | null; readonly version: string | null; readonly installed: string | null
      /** The commit of the ready version, when this is told in place of its offer and not of the request that this page follows. */
      readonly offered?: string }
  | { readonly kind: "done" | "updated" | "other"; readonly version: string | null }

/** How the last try of the version that is ready has ended, where every page has to tell it in place of the offer: the app was closed for it, and the
 * former version came back. Offered as if nothing had happened, a version that did not pass its check would close the app again for the same end. Any
 * other refusal is told only where it was asked for: nothing was closed, and what stood in the way may be over. A version that needs a step by hand
 * stays an offer: its words and its link say what to do. */
const lastTry = ({ answer, ready }: Answer) =>
  ready !== null && !ready.byHand && answer !== null && answer.outcome !== "done" && answer.commit === ready.commit
    && (answer.outcome !== "refused" || answer.reason?.startsWith("interrupted") === true) ? answer : undefined

/** Where the update stands. */
export const stepOf = ({ answer, contact, followed, opened }: Known): Step => {
  const installed = answer?.installed ?? null
  // Whoever asked for it: this page is of the version that was replaced.
  const replaced = installed !== null && opened !== undefined && installed.commit !== opened
  if (followed !== undefined) {
    const about = { version: followed.version, installed: installed?.version ?? null }
    if (followed.refused !== null) return { kind: "failed", outcome: "refused", reason: followed.refused, ...about }
    // Once it is over, a server that does not answer is closed for something else, such as a copy.
    if (followed.over !== null) {
      const end = answer?.answer?.id === followed.id ? answer?.answer : undefined
      if (end && end.outcome !== "done") return { kind: "failed", outcome: end.outcome, reason: end.reason, ...about }
      // The request is gone and the new version is there: it is done, also where its journal could not be read.
      const version = installed?.version ?? followed.version
      return replaced ? { kind: followed.pressed ? "done" : "other", version } : followed.pressed ? { kind: "updated", version } : { kind: "nothing" }
    }
    const long = followed.waited > longAfterMs
    if (contact === "waits") return { kind: "waits" }
    if (contact === "closed") return { kind: long ? "long" : "closed" }
    if (long) return { kind: "long" }
    if (installed !== null && installed.commit === followed.commit) return { kind: "checking" }
    if (followed.away) return { kind: "under_way" }
    return { kind: followed.waited > notTakenAfterMs && answer?.pending?.taken === false ? "untaken" : "starting" }
  }
  if (replaced) return { kind: "other", version: installed.version }
  if (answer?.available !== true || answer.ready === null) return { kind: "nothing" }
  const { ready } = answer
  const end = lastTry(answer)
  return end === undefined || end.outcome === "done" ? { kind: "ready", ready }
    : { kind: "failed", outcome: end.outcome, reason: end.reason, version: ready.version, installed: installed?.version ?? null, offered: ready.commit }
}

/** Whether the page has to look again soon. */
export const goesOn = (known: Known): boolean =>
  known.answer?.looking === true || known.followed !== undefined && ["starting", "untaken", "closed", "under_way", "checking", "waits", "long"].includes(stepOf(known).kind)

// ---- Words -----------------------------------------------------------------------------------------------------------------------------------

const name = (version: string | null) => version === null ? "Knowledge OS" : `Knowledge OS ${version}`
const statusFile = "Open «Состояние» in the folder “Knowledge OS” in your home folder"
const switchedOn = "Check that Knowledge OS is switched on in System Settings → General → Login Items"
const giveCode = (code: string) => `Give the code ${code} to whoever helps you.`

/** Why an update was not made or was taken back, and what to do. `press`: what can help when that is done. `models`: it is done on the Models page. */
interface Cause { readonly text: string; readonly press?: "again" | "reload"; readonly models?: true }
const again = (text: string): Cause => ({ text, press: "again" })
const checkNow = "Press “Check now” in Models, Updates, and update when it is ready again."
const unfit: Cause = { text: `The files of the new version are not whole or don't fit the installed one. ${checkNow}`, models: true }
const unfinished = again(`An earlier update or restore has not ended. ${statusFile} to see what it waits for, then try again.`)
const network = again("A file for the new version could not be fetched. Check the network, then try again.")
const code = again("The code of the new version could not be put in place. Check the free space on this Mac, then try again.")
const build = again("The new version could not be built on this Mac. Check the network and the free space, then try again.")
const silent = again("Knowledge OS did not say whether it is at work. Try again in a few minutes.")
const unwritable: Cause = { ...again("Nothing can be written to the disk with the copies. Choose another disk in Models, Storage and backup, then try again."), models: true }
const cut = again("It was cut, for example because this Mac went off. Try again.")
const settings = (reason: string): Cause => ({ text: `The file macOS starts Knowledge OS with can't be read or changed. ${giveCode(reason)}` })
const helper = (what: string) => (reason: string): Cause => ({ text: `${what} ${giveCode(reason)}` })

const causes: Readonly<Record<string, Cause | ((reason: string) => Cause)>> = {
  // What the press is refused with: by the page itself, by the server, by the program (SPEC-360).
  no_answer: again("Knowledge OS did not answer when you pressed. Try again."),
  old_page: { text: "Knowledge OS was set up anew after this page was opened. Reload the page, then update.", press: "reload" },
  unavailable: again("The program that installs updates did not answer. Try again."),
  not_taken: again(`Nothing has taken the request for ten minutes. ${switchedOn}, then try again.`),
  not_ready: { text: `The new version is not ready for the installed one any more. ${checkNow}`, models: true },
  by_hand: { text: "This version needs a step that no button can do. Ask whoever helps you with it." },
  graph_running: again("The graph is running, and the update would cut it. Wait until it has finished, then try again."),
  busy: again("Another update, a copy or a restore is at work. When it has ended, try again."),
  update_incomplete: unfinished,
  intake_paused: unfinished,
  not_set_up: { text: "This installation isn't set up for copies and updates. Run setup, as the installation guide says." },
  launch_label_unknown: settings,
  launch_config_failed: settings,
  launch_change_declined: { text: "This update has to change how macOS starts Knowledge OS, and that is asked only when a version is installed from files. Install this one from files, as the installation guide says, or ask whoever helps you." },
  app_failed: helper("macOS did not let Knowledge OS set up the program that installs updates."),
  // What the disk with the copies is refused with, before the update begins (care.py).
  disk_refused: again("macOS doesn't let Knowledge OS use the disk with the copies. Allow it in System Settings → Privacy & Security → Files & Folders → Knowledge OS → Removable Volumes, then try again."),
  disk_silent: again("The disk with the copies doesn't answer. macOS may be waiting for your answer on the screen of this Mac. If there is no question, unplug the disk, connect it again and try again."),
  disk_rights: unwritable,
  disk_readonly: unwritable,
  // What the updater ends with: the codes of docs/operations.md, "Updating".
  already_installed: { text: "This version, or a newer one, is installed already." },
  package_empty: unfit,
  manifest: unfit,
  checksum_mismatch: unfit,
  prerequisite_missing: unfit,
  tool_missing: again("A program that builds the new version is missing. Put the folder “KWIZ Releases” back as it was, then try again."),
  tool_broken: again("A program that builds the new version does not start. Put the folder “KWIZ Releases” back as it was, then try again."),
  tool_download: network,
  download: network,
  tool_unsuitable: helper("The new version needs other programs than this installation has. Keep using the installed one."),
  git_missing: again("git does not run on this Mac. Type xcode-select --install in Terminal, press Install in the window, wait for its end, then try again."),
  git: code,
  insufficient_space: again("There is not enough free space for the new version and the copy before it. Free some on the disk with the library and on the one with the copies, then try again."),
  store_missing: again("The disk with the library is not connected. Connect it, then try again."),
  backup_folder_missing: again("The folder with the copies can't be reached. Connect its disk, then try again."),
  history_missing: again(`A part of the library can't be reached. ${statusFile}: it names the file. Then try again.`),
  originals_lost: again("Some files of the library have lost their originals. Upload the same files again, then try again. If you can't bring them back, tell whoever helps you."),
  snapshot_incomplete: helper("The copy before the update is not complete: files are lost, or a database can't be read."),
  snapshot_failed: { ...again("The copy before the update could not be made. Make a copy in Models, Storage and backup to see why, then try again."), models: true },
  snapshot_unverified: again("The copy before the update did not pass its check. Check the disk with the copies, then try again."),
  clients_still_open: again("A page of Knowledge OS was still open somewhere. Close the others, then try again."),
  clients_unknown: silent,
  app_not_running: silent,
  processes_remain: again("Knowledge OS did not close within a minute. Restart this Mac, then try again."),
  quiesce_failed: again("Knowledge OS could not be closed for the update. Try again."),
  store_in_use: again("Another program has the library open. Quit it, then try again."),
  port_in_use: again("Another program uses the address of Knowledge OS. Quit it, then try again."),
  io_error: again("A file or a disk could not be read or written. Check that the disks are connected, then try again."),
  os_error: again("A file or a disk could not be read or written. Check that the disks are connected, then try again."),
  install: build,
  unexpected: { ...helper("Something went wrong that the updater did not expect. Try again.")("unexpected"), press: "again" },
  check_failed: helper("The new version did not pass its check on this Mac. Keep using the installed one."),
  interrupted: cut,
  interrupted_before_install: cut
}
// Codes of one family end differently, such as `manifest_signature` or `download_checksum`: these have the words of the family.
const families = ["manifest", "download", "git", "install"]

const causeOf = (reason: string | null): Cause => {
  if (reason === null) return again("The reason was not recorded. Try again.")
  const known = Object.hasOwn(causes, reason) ? causes[reason] : causes[families.find((family) => reason.startsWith(`${family}_`)) ?? ""]
  return known === undefined ? { text: `The updater gave the code ${reason}. Give it to whoever helps you.`, press: "again" } : typeof known === "function" ? known(reason) : known
}

export type Press = "update" | "again" | "reload" | "later" | "close"
export interface Said {
  readonly lines: ReadonlyArray<string>
  readonly presses: ReadonlyArray<Press>
  /** The page of the release on GitHub. */
  readonly link?: { readonly to: string; readonly text: string } | undefined
  /** What to do is on the Models page. */
  readonly models?: boolean
  /** Something has gone wrong. */
  readonly trouble: boolean
}
export const pressNames: Readonly<Record<Press, string>> = {
  update: "Update now", again: "Try again", reload: "Reload", later: "Later", close: "Close"
}

const plain = (text: string, ...presses: ReadonlyArray<Press>): Said => ({ lines: [text], presses, trouble: false })

/** What the person reads at a step, and what can be pressed there. */
export const said = (step: Step): Said => {
  switch (step.kind) {
    case "nothing": return { lines: [], presses: [], trouble: false }
    case "ready": {
      const { byHand, minutes, notes, version } = step.ready
      if (byHand) {
        const how = notes === null ? "Ask whoever helps you with it." : "The page of the release says which."
        return { ...plain(`${name(version)} is ready, but it needs a step that no button can do. ${how}`, "later"), link: notes === null ? undefined : { to: notes, text: "Open the release" } }
      }
      return { ...plain(`${name(version)} is ready. It closes for about ${minutes} minutes, makes a copy of the library and opens again by itself. Keep this page open.`, "update", "later"),
        link: notes === null ? undefined : { to: notes, text: "What's new" } }
    }
    case "starting": return plain("Starting the update…")
    case "untaken": return { ...plain(notTakenSentence, "again"), trouble: true }
    case "closed": return plain("Knowledge OS is closed for the update… It opens again by itself. Keep this page open.")
    case "under_way": return plain("The update is under way… Keep this page open.")
    case "checking": return plain("Checking the new version…")
    case "waits": return { ...plain(`Knowledge OS can't open by itself now. ${statusFile}: it says what is needed. Keep this page open.`), trouble: true }
    case "long": return { ...plain(`The update has been going on for more than half an hour. ${statusFile}: it says how it stands.`), trouble: true }
    case "failed": {
      const { models = false, press, text } = causeOf(step.reason)
      const to = step.version === null ? "" : ` to ${step.version}`
      const lines = step.outcome === "stuck" ? [`The update${to} has not ended, and Knowledge OS can't put it right by itself. ${statusFile}: it says what to do.`,
          ...(step.reason === null ? [] : [`The updater gave the code ${step.reason}.`])]
        : step.outcome === "returned" ? [`The update${to} was taken back. ${step.installed === null ? "The former version" : name(step.installed)} is in use again, and the library is as it was.`, text]
        : [`The update${to} was not made, and nothing was changed.${step.installed === null ? "" : ` ${name(step.installed)} is in use.`}`, text]
      return { lines, presses: [...(step.outcome === "stuck" || press === undefined ? [] : [press]), "close"], models, trouble: true }
    }
    case "done": return plain(`${name(null)} is updated${step.version === null ? "" : ` to ${step.version}`}. This page did not reload by itself, so that nothing you typed here is lost. Save or copy it, then reload.`, "reload")
    case "updated": return plain(`${name(null)} is updated${step.version === null ? "" : ` to ${step.version}`}.`, "close")
    // Also after a return, on a page that was opened while the new version was checked.
    case "other": return plain(`${name(null)} is now ${step.version === null ? "in another version" : `version ${step.version}`}. Reload this page to use it.`, "reload")
  }
}

/** Why the last look for a newer version found nothing out, by its code in the look's record. */
const lookCauses: Readonly<Record<string, string>> = {
  offline: "GitHub, where the new versions are, could not be reached. Check the network, then press “Check now”.",
  github: "GitHub, where the new versions are, gave no usable answer. Try again later.",
  metadata: "What GitHub says of the latest version could not be understood. Try again later.",
  git_missing: "git does not run on this Mac. Type xcode-select --install in Terminal, press Install in the window, wait for its end, then press “Check now”.",
  prepare_failed: "The newer version could not be got ready. Check the free space on this Mac, then press “Check now”. If it stays so, give the code prepare_failed to whoever helps you.",
  busy: "An update, a copy or a restore was at work. Press “Check now” when it has ended.",
  not_set_up: "This installation isn't set up for copies and updates. Run setup, as the installation guide says."
}
const when = (iso: string) => new Date(iso).toLocaleString()

/** The lines of the section beside the step: what is installed, and how the last look went. `status` is said when it changes. */
export const sectionLines = (known: Known, format: (iso: string) => string = when): { readonly installed: string; readonly checked: string; readonly status: string; readonly looking: boolean } => {
  const { answer, look } = known
  const version = answer?.installed?.version ?? null
  const looking = answer?.looking === true || look === "asked"
  const failed = answer?.failed ?? null
  return {
    // The number is known only from a look that was made since, and a version between two releases has none.
    installed: version !== null ? `Knowledge OS ${version} is installed.` : answer?.installed ? `The installed version is ${answer.installed.commit.slice(0, 12)}.` : "The installed version is not known.",
    checked: answer?.checkedAt ? `Last checked for a newer version · ${format(answer.checkedAt)}` : "Not checked for a newer version yet.",
    status: looking ? "Looking for a newer version. This can take a few minutes."
      : look === "busy" ? "Nothing was checked: an update or another check is at work. Try again when it has ended."
      : look === "unavailable" ? "Nothing was checked: Knowledge OS did not answer. Try again."
      : failed !== null ? `The last check did not succeed. ${lookCauses[failed] ?? `The updater gave the code ${failed}. Give it to whoever helps you.`}`
      : answer?.checkedAt && answer.ready === null && stepOf(known).kind === "nothing" ? "There is no newer version."
      : "",
    looking
  }
}

// ---- When the page asks ----------------------------------------------------------------------------------------------------------------------

/** While an update or a look goes on, and otherwise. */
export const soonMs = 3000
export const seldomMs = 5 * 60_000
/** A turn of the page takes at most this long, also in a tab that the browser slows down. A longer one was slept through. */
const turnMs = 60_000

export interface PressAnswer { readonly status: number | undefined; readonly id?: unknown; readonly reason?: unknown }

/** What the answer to the press on **Update now** makes of the followed request. */
export const afterPress = (followed: Followed, { id, reason, status }: PressAnswer): Followed =>
  status === undefined ? followed                                          // no answer: what the server says next tells whether it was taken
  : status === 202 && typeof id === "string" ? { ...followed, id }
  : { ...followed, refused: (status === 409 || status === 422) && typeof reason === "string" ? reason : status === 409 ? "old_page" : "unavailable" }

export interface UpdateWatchDeps {
  readonly read: () => Promise<Reading>
  readonly post: (path: string, body: object) => Promise<PressAnswer>
  readonly now: () => number
  readonly setTimeout: (callback: () => void, ms: number) => unknown
  readonly clearTimeout: (handle: unknown) => void
  readonly hidden: () => boolean
  /** Calls back when the page becomes visible; answers how to stop. */
  readonly onVisible: (callback: () => void) => () => void
  /** The request kept for a reload of this tab. */
  readonly kept: () => Followed | undefined
  readonly keep: (followed: Followed | undefined) => void
  /** Loads the page again, or says no because something typed there would be lost. */
  readonly reload: () => boolean
}

/** Asks at once, soon while something goes on, else seldom and only while the page is visible, and when it becomes visible. `show` gets what is
 * known after every reading and every press. */
export const createUpdateWatch = (deps: UpdateWatchDeps, show: (known: Known) => void) => {
  let known = nothingKnown
  let timer: unknown
  let opened = false
  let asking = false
  let pressing = false
  let presses = 0             // a reading that was begun before a press or before its answer is older than it
  let last = 0

  const set = (next: Known) => {
    const before = stepOf(known).kind
    known = next
    const step = stepOf(known).kind
    // The words after the reload are for once: they are not kept for the next one.
    deps.keep(step === "updated" || step === "nothing" ? undefined : known.followed)
    // Once: the person may have typed since, or stay on purpose.
    if (step === "done" && before !== "done" && deps.reload()) return
    show(known)
  }
  const schedule = () => {
    if (timer !== undefined) deps.clearTimeout(timer)
    const soon = goesOn(known)
    timer = !opened || !soon && deps.hidden() ? undefined : deps.setTimeout(() => void ask(), soon ? soonMs : seldomMs)
  }
  const ask = async () => {
    if (!opened || asking || pressing) return
    asking = true
    const before = presses
    const reading = await deps.read()
    asking = false
    if (!opened) return
    if (before === presses) {
      const now = deps.now()
      set(heard(known, reading, Math.min(Math.max(0, now - last), turnMs)))
      last = now
    }
    schedule()
  }
  /** One press at a time. `take` puts its answer into what is known. */
  const press = async (path: string, body: object, begun: Known, take: (answer: PressAnswer) => Known) => {
    if (pressing) return
    pressing = true
    presses += 1
    set(begun)
    const answer = await deps.post(path, body)
    pressing = false
    presses += 1
    last = deps.now()
    set(take(answer))
    await ask()
    schedule()
  }

  return {
    /** Asks for the update: of the version that is ready now, else of the one that was asked for before. */
    update: () => {
      const { answer, followed } = known
      const wanted = answer?.ready ?? followed
      if (wanted === undefined || wanted.commit === null || !["ready", "failed", "untaken"].includes(stepOf(known).kind)) return Promise.resolve()
      const asked: Followed = { id: null, commit: wanted.commit, version: wanted.version, pressed: true, refused: null, waited: 0, away: false, former: answer?.answer?.id ?? null, over: null }
      return press("/operations/update/install", { commit: wanted.commit }, { ...known, followed: asked }, (got) => ({ ...known, followed: afterPress(asked, got) }))
    },
    /** Asks for a look. It is also an answer to a request that failed: that is not told any more. */
    look: () => press("/operations/update/look", {}, { ...known, look: "asked", followed: goesOn(known) ? known.followed : undefined }, ({ reason, status }) =>
      ({ ...known, look: status === 202 ? "asked" : status === 409 && reason === "busy" ? "busy" : "unavailable" })),
    /** Asks now: another page of this browser has pressed. */
    ask: () => void ask(),
    /** The end of a request was read. */
    close: () => { set({ ...known, followed: undefined }) },
    open: (): (() => void) => {
      opened = true
      last = deps.now()
      known = { ...known, followed: deps.kept() }
      const stop = deps.onVisible(() => void ask())
      void ask()
      return () => {
        opened = false
        schedule()
        stop()
      }
    }
  }
}

// ---- Later -----------------------------------------------------------------------------------------------------------------------------------

/** The offer that was put off in this browser, and until when. */
export interface Later { readonly commit: string; readonly until: number }
const dayMs = 86_400_000
export const putOff = (commit: string, now: number): Later => ({ commit, until: now + dayMs })

/** What the notice shows: the step, but not the offer that was put off, nor what is told in its place. A newer version has another commit and shows
 * again. A clock that was set back does not hide the offer for longer than the day. */
export const noticed = (step: Step, later: Later | undefined, now: number): Step => {
  const offered = step.kind === "ready" ? step.ready.commit : step.kind === "failed" ? step.offered : undefined
  return offered !== undefined && later?.commit === offered && now < later.until && later.until - now <= dayMs ? { kind: "nothing" } : step
}

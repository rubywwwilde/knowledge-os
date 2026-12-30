// The words of a restore from a copy (SPEC-361) for somebody who is not technical: what stands in the list of the copies, what is asked before the
// library changes, how a request stands and how it ended. A code stands in no sentence, except in brackets where the page does not know it.
import { pressWords as copyPressWords } from "./copyDisk.tsx"
import type { Copy, End, Former, Status } from "./restoreCopy.tsx"

export const when = (iso: string) => new Date(iso).toLocaleString()
const files = (count: number) => count === 1 ? "1 original file" : `${count} original files`
const size = (bytes: number) => bytes >= 1e12 ? `${(bytes / 1e12).toFixed(1)} TB` : bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB`
  : bytes >= 1e6 ? `${Math.round(bytes / 1e6)} MB` : "less than 1 MB"

const openStatus = "Open «Состояние» in the folder “Knowledge OS” in your home folder"
const switchedOn = "Check that Knowledge OS is switched on in System Settings → General → Login Items"
const helper = "ask whoever helps you"
const again = `Try again; if it comes back, ${helper}.`
const updateFirst = "Update Knowledge OS first"

// ---- Why something was not done ------------------------------------------------------------------------------------------------------------------

const cantUse = "This user of the Mac may not read and write on the disk with the copies. In Finder select the disk, choose File → Get Info, allow it under Sharing & Permissions, then try again."
const noFolder = "The folder with the copies isn't on its disk or can't be read. Connect the disk that holds it, then try again."

/** By the code of the program that writes the request down, of the agent that runs it (care.py) and of the updater (`MESSAGES` in store_copy.py). Each
 * stands after "Nothing was changed." and the like, for a list, a restore and a way back alike. */
const causes: Readonly<Record<string, string>> = {
  not_set_up: "This installation isn't set up for copies. Run setup, as the installation guide says.",
  pointer_unreadable: `The record of where the library is can't be read, and without it Knowledge OS may not open again. Before you restart this Mac, ${helper}: the command “store restore” puts it right.`,
  launch_label_unknown: `The file macOS starts Knowledge OS with can't be read. To have it repaired, ${helper}.`,
  app_failed: `macOS did not let Knowledge OS set up the program that restores copies. ${again}`,
  busy: "An update, a copy or another request is at work. When it has ended, try again.",
  graph_running: "The graph is running, and closing Knowledge OS would cut it. Wait until it has finished, then try again.",
  update_incomplete: `An earlier update or restore has not ended. ${openStatus} to see what it waits for, then try again.`,
  not_taken: `Nothing has taken the request for ten minutes, so it was given up. ${switchedOn}, then try again.`,
  interrupted: "It was interrupted, for example because this Mac went off. Try again.",
  // The disk with the copies.
  disk_away: "The disk with the copies isn't connected. Connect it, enter its password if macOS asks for it, then try again.",
  disk_refused: "macOS doesn't let Knowledge OS use the disk with the copies. Allow it in System Settings → Privacy & Security → Files & Folders → Knowledge OS → Removable Volumes, then try again.",
  disk_silent: "The disk with the copies doesn't answer. macOS may be waiting for your answer on the screen of this Mac. If there is no question, unplug the disk, connect it again and try again.",
  disk_rights: cantUse,
  disk_readonly: cantUse,
  no_room: "The disk with the copies is full. Free some space on it, then try again.",
  copies_away: noFolder,
  backup_folder_missing: noFolder,
  // The copy.
  copy_not_found: "This copy is not in the list any more. Look for the copies again and choose another one.",
  copy_damaged: "This copy is damaged and can't be restored. Choose another one.",
  copy_unreadable: "What this copy says of itself can't be read, so it can't be restored. Choose another one.",
  copy_not_read: "This copy can't be read now. Check that its disk is connected, then look for the copies again.",
  copy_of_another_form: `This copy was made by another version of Knowledge OS, and the installed one can't read it. ${updateFirst}, then restore it.`,
  copy_newer_than_app: `This copy was made by a newer version of Knowledge OS than the installed one. ${updateFirst}, then restore it.`,
  copy_version_unknown: `The version of Knowledge OS that made this copy is not known on this Mac. Choose another copy, or ${helper}.`,
  // The library of before.
  no_former_store: "There is no library of before to go back to.",
  no_former_store_after_failed_update: "There is no library of before to go back to: an update failed after its newer version had already changed that library.",
  former_store_newer: `The library of before was last used by a newer version of Knowledge OS than the installed one. ${updateFirst}, then go back.`,
  former_store_version_unknown: `The version of Knowledge OS that last used the library of before is not known on this Mac. To go back to it, ${helper}.`,
  store_missing: "A folder of the library is not in its place. Connect the disk it is on, then try again.",
  place_missing: "The place for the restored library, beside the library of now, is not there. Connect the disk with the library, then try again.",
  insufficient_space: "This Mac hasn't enough free space. The restored library is written beside the library of now and needs its full size. Free some space on this Mac, then try again.",
  // Closing Knowledge OS and opening it on the other library.
  app_not_running: "Knowledge OS did not say whether it is at work, so it was not closed. Try again in a few minutes.",
  stop_not_proved: `It was not certain that Knowledge OS had closed, so the library was not touched. ${again}`,
  store_in_use: "Another program has the library open. Quit it, then try again.",
  port_in_use: "Another program uses the address of Knowledge OS. Quit it, then try again.",
  app_not_started: `macOS could not start Knowledge OS on the other library. ${again}`,
  restore_check_failed: `Knowledge OS did not pass its check on the other library. ${again}`,
  io_error: "A file or a disk could not be read or written. Check that the disks are connected, then try again.",
  unexpected: `Something went wrong that Knowledge OS did not expect. ${again}`
}
export const causeSentence = (code: string | null): string => code === null ? "The reason was not recorded. Try again."
  : Object.hasOwn(causes, code) ? causes[code]! : `Try again; if it comes back, give the code in brackets to whoever helps you (${code}).`

// ---- The list and the questions ------------------------------------------------------------------------------------------------------------------

export const purpose = "Bring the whole library back to how it was when a copy was made."

/** What stands beside the date of a copy. One that can't be restored has the reason alone, in the place of its button. */
export const copyFacts = ({ bytes, complete, missing, problem }: Copy): string => problem !== null ? causeSentence(problem) : [
  ...(bytes === null ? [] : [size(bytes)]),
  ...((missing ?? 0) > 0 ? [`lacks ${files(missing!)}`] : complete ? [] : ["may lack some original files"])
].join(" · ")

const closes = "Knowledge OS closes and opens again by itself."
const unsent = "Changes typed in another browser or on another device that were not sent yet can be lost."

/** `former`: the library that the page leads back to now. It knows one step back, and this restore takes that place. */
export const restoreQuestion = (copy: Copy, former: Former | null): ReadonlyArray<string> => [
  `The whole library, in all workspaces, goes back to how it was on ${when(copy.date)}. What was added or changed since then is not in it.`,
  "Workspaces made since then leave the list. What is in them stays in the library of now.",
  "Files deleted since then are there again, and so are consents withdrawn since then: withdraw them again.",
  ...((copy.missing ?? 0) > 0 ? [`This copy lacks ${files(copy.missing!)}.`] : []),
  `${closes} The library of now stays on this Mac, and this place then offers the way back to it.`,
  ...(former === null ? [] : former.kind === "back"
    ? [`The other library, which was in use until ${when(former.at)}, can then no longer be opened from this page. If you still need it, cancel and open it first.`]
    : [`The library from before ${when(former.at)} can then no longer be opened from this page. To keep the way to it, cancel and go back to it first.`]),
  unsent
]
/** After a way back the other library is the restored one, and after the next way back it is the own one again: the page can't tell which, and says so. */
export const backName = (former: Former) => former.kind === "back" ? "Open the other library again" : "Go back to the library before that"
export const backYes = (former: Former) => former.kind === "back" ? "Open it" : "Go back"
export const backQuestion = (former: Former): ReadonlyArray<string> => [
  former.kind === "back"
    ? `This opens the library that was in use until ${when(former.at)}. What was added or changed since then is not in it. It stays on this Mac, and this place then leads back to it.`
    : `What was added or changed since ${when(former.at)} is not in the library before that. It stays on this Mac, and this place then leads back to it.`,
  closes,
  unsent
]

export const formerSentence = (former: Former): string => former.kind === "back" ? `You went back to this library on ${when(former.at)}.`
  : `This library was restored on ${when(former.at)}${former.copyDate === null ? " from a copy" : ` from the copy of ${when(former.copyDate)}`}.`

// ---- How a request stands ------------------------------------------------------------------------------------------------------------------------

/** What to do in this browser once the library has changed. After a restore its copy is always of another history: "Load restored history" stands at the
 * top of the page (Layout.tsx) from the moment the page has heard of it from the server, which is `replaced`. After a way back it may be there in vain:
 * whoever has not pressed it since the restore still has the library of before in this browser, and a reload is enough. Pressing it then would delete
 * that copy for nothing, so the page is loaded again first. */
const inBrowser = (what: "restore" | "back", replaced: boolean) =>
  what === "back" ? "Reload this page. If “Load restored history” then stands at the top of the page, press it: this browser still holds the other library."
  : replaced ? "This browser still holds the former one: press “Load restored history” at the top of the page."
  : "If “Load restored history” appears at the top of the page, press it: this browser then still holds the former one."

const running = {
  waiting: { list: "Looking for the copies…", restore: "The request is made. Waiting for macOS to start the program that restores copies.",
    back: "The request is made. Waiting for macOS to start the program that changes the library." },
  working: { list: "Looking for the copies… If macOS asks whether Knowledge OS may use the disk, answer Allow on this Mac.",
    restore: "The restore is at work: the copy is checked, then Knowledge OS closes, opens again by itself and is checked too. This can take some minutes.",
    back: "The change is at work: Knowledge OS closes, opens again by itself on the other library and is checked. This can take some minutes." },
  closed: { list: "Knowledge OS doesn't answer. It opens again by itself. This page keeps looking.",
    restore: "Knowledge OS is closed for the restore and opens again by itself. This page keeps looking.",
    back: "Knowledge OS is closed for the change of the library and opens again by itself. This page keeps looking." }
} as const

/** What stands beside `closed` when that takes long: a switch that can't be ended leaves Knowledge OS closed, and only «Состояние» says so. */
const long = {
  list: `It has not answered for more than half an hour. ${openStatus}: it says how it stands.`,
  restore: `It has been closed for more than half an hour. A large library can take longer. ${openStatus}: it says whether the restore still goes on.`,
  back: `It has been closed for more than half an hour. A large library can take longer. ${openStatus}: it says whether the change of the library still goes on.`
} as const

const endLines = ({ copyDate, outcome, reason, what }: End, replaced: boolean): ReadonlyArray<string> => {
  if (what === "list") {
    return outcome === "done" ? [] : [`The copies could not be listed. ${causeSentence(outcome === "cut" ? "interrupted" : reason)}`]
  }
  switch (outcome) {
    case "done": return [what === "back" ? "The library that was in use before is in use again." : `The library is as it was ${copyDate === null ? "when the copy was made" : `on ${when(copyDate)}`}.`,
      inBrowser(what, replaced)]
    case "refused": return [`Nothing was changed. ${causeSentence(reason)}`]
    case "returned": return [`${what === "back" ? "The library was not changed" : "The copy was not restored"}: the library you had is in use again.`, causeSentence(reason)]
    // Mostly read when «Состояние» or the next start has put it right already: until then Knowledge OS stays closed.
    case "stuck": return [`${what === "back" ? "The change of the library" : "The restore"} did not end as it should, and Knowledge OS could not put it right at once.`,
      `${openStatus}. If it speaks of a restore, do what it says. If not, that has been put right since: reload this page, and if “Load restored history” then stands at the top of the page, press it, for this browser still holds the other library. Then look whether this is the library you want, and if it isn't, try again.`]
    // The press is refused, and has the agent look now (care.py): `pressWords` says so.
    case "cut": return [`${what === "back" ? "The change of the library" : "The restore"} was interrupted, for example because this Mac went off. Nothing is lost.`,
      "Press “Restore from a copy” to have it looked at now, or wait: how it ended stands here after the next look, usually within an hour."]
  }
}

/** `replaced`: this page has stopped because the server has another history than this browser. */
export const statusLines = (status: Status, replaced: boolean): ReadonlyArray<string> => {
  switch (status.kind) {
    case "idle": case "untold": return []
    case "silent": return [noAnswer, ...(status.long ? [long.list] : [])]
    // Of a way back, or of a change that this page has not followed, it is not known which of the two libraries is the older one.
    case "gone": return [status.restored
      ? "Knowledge OS is open again. This workspace is not in the copy: it was made later. Its data is kept on this Mac, in the library of before. If you need it, open the main page and go back to that library there."
      : "This workspace is not in the library that is in use now. Its data is kept on this Mac, in the library used before. If you need it, open the main page and go back to that library there."]
    case "untaken": return [`Nothing has taken the request for two minutes. ${switchedOn}. If nothing takes it within ten minutes, it is given up and nothing is changed.`]
    case "waiting": case "working": return [running[status.kind][status.what]]
    case "closed": return [running.closed[status.what], ...(status.long ? [long[status.what]] : [])]
    case "ended": return endLines(status, replaced)
    case "last": return [status.what === "back" ? `The change to the other library was last asked for on ${when(status.at)}.`
      : `The last restore${status.copyDate === null ? "" : `, from the copy of ${when(status.copyDate)},`} was asked for on ${when(status.at)}.`, ...endLines(status, replaced)]
  }
}

// ---- What a press says ---------------------------------------------------------------------------------------------------------------------------

/** A press without an answer, and what else is not of this section alone, is said as the disk of the copies says it. */
const noAnswer = copyPressWords(undefined, undefined)

/** `cut`: the last request was interrupted, and it is this press that has it looked at. A full disk here means the disk of this Mac and one small file: the
 * cause of the same name after a restore speaks of the room for a whole library. */
export const pressWords = (status: number, reason: unknown, cut: boolean): string =>
  cut && reason === "busy" ? "The interrupted request is being looked at now. How it ended stands here after that."
  : reason === "insufficient_space" || reason === "io_error" ? copyPressWords(status, reason)
  : (status === 409 || status === 422) && typeof reason === "string" ? `Nothing was started. ${causeSentence(reason)}`
  : status === 503 ? "The program that restores copies did not answer. Try again; if it stays so, update Knowledge OS."
  : copyPressWords(status, undefined)

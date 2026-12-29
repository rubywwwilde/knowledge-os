// What a store that stopped, or never opened, says about why, for people. It lives apart from
// runtime.ts, which opens a worker and LiveStore on import, so that a test can read the texts.
import type * as LakeStore from "@knowledge-os/lake/LakeStore"
import { Predicate } from "effect"
import type { Notice } from "./oldCopy.ts"

// An error and what caused it, from the outside in.
const chainOf = (error: unknown): ReadonlyArray<unknown> => {
  const chain: Array<unknown> = []
  for (let value = error; value !== undefined && value !== null && chain.length < 8; ) {
    chain.push(value)
    value = Predicate.hasProperty(value, "cause") ? value.cause : undefined
  }
  return chain
}

const text = (value: unknown, key: string) =>
  Predicate.hasProperty(value, key) && typeof value[key] === "string" ? value[key].trim() : ""

// What an error says for people: the first message down its chain, as LiveStore's errors often carry none of their own (its
// UnknownError), only a cause, which may itself have one; then LiveStore's note; then the error's tag.
const detailOf = (error: unknown): string =>
  chainOf(error).map((value) => text(value, "message")).find((said) => said !== "") ||
  text(error, "note") || text(error, "_tag") || (typeof error === "string" ? error.trim() : "")

const isNamed = (name: string) => (value: unknown) => Predicate.hasProperty(value, "name") && value.name === name

// Whether the disk refused a write or a read. A browser that gives the site no more room arrives here as SQLite's "disk I/O
// error" (Chrome, with a quota): LiveStore's file layer keeps nothing else of the refusal. So the text says what is most likely.
const isRefusedByDisk = (stopped: unknown): boolean =>
  chainOf(stopped).some((value) => isNamed("QuotaExceededError")(value) || /disk I\/O error|disk is full/i.test(text(value, "message")))

/**
 * Whether this page stopped at a change of a newer version. Either the server can't read one the page sent
 * (apps/server/src/SyncServer.ts, `unreadable`): LiveStore has one error that stops a page and keeps its copy, so the server
 * answers with the one of a replaced history, and only `received` tells the two apart. Or this version can't read one that a
 * pull brought, or one of this browser's own that the pull puts on top of what it brought: a SchemaError.
 */
export const isUnreadableChange = (stopped: unknown): boolean =>
  (Predicate.hasProperty(stopped, "received") && stopped.received === "event_unreadable") || chainOf(stopped).some(isNamed("SchemaError"))

// Whether the page stopped because this browser's leading tab couldn't bring it up to date: what the page missed is no longer
// at hand (patches/@livestore__common@0.5.0.patch, `makePullQueueSet`). Nothing that this browser saved is touched by it.
const isLeftBehind = (stopped: unknown): boolean => chainOf(stopped).some((value) => text(value, "message").includes("PULL_REFUSED"))

const lastChanges = (unsaved: number): string =>
  `The last ${unsaved === 1 ? "change made on this page is" : `${unsaved} changes made on this page are`} not saved in this browser`

// The changes made on this page that the stop left unsaved (LakeStore, `unsaved`). They exist only in the page, so they are
// told first, and the browser asks before the page is left (runtime.ts). A change counts until the page was told that it is
// saved, so one saved at the very moment of the stop can be among them.
const notSaved = (unsaved: number): string =>
  unsaved === 0 ? "" : ` ${lastChanges(unsaved)} and ${
    unsaved === 1 ? "is lost when you reload, so copy it" : "are lost when you reload, so copy them"} first.`

const TAKES_NONE = "This page takes no more changes."

// What a page that runs says of changes that have waited too long to be saved (unsaved.ts). It doesn't say why: the page only
// knows that no word came.
export const whyWaiting = (unsaved: number): string =>
  `${lastChanges(unsaved)} yet. Keep this tab open: this message goes away once ${unsaved === 1 ? "it is" : "they are"} saved. If it stays, copy ${
    unsaved === 1 ? "it" : "them"} before you reload or close the tab, or ${unsaved === 1 ? "it is" : "they are"} lost.`

// Whatever stopped it, the page takes no change after that: the operation fails (packages/lake, Lake.ts, `CommitNotApplied`),
// nothing of it shows, and what was typed into a field before stays there. The text says so, and what to do next.
//
// At a change of a newer version nothing that this browser saved is lost by a reload: a pull is saved whole or not at all
// (patches/@livestore__common@0.5.0.patch), so an unsent change stays in this browser's copy until a version that can read it
// opens that copy and sends it. A page older than the server gets the server's version with the reload. A change that was
// not saved yet is lost, so "keeps every change" is said only when there is none.
export const whyStopped = (stopped: LakeStore.Stopped, unsaved: number): string => {
  if (isUnreadableChange(stopped)) {
    return `This page stopped syncing: it met a change made in a newer version of the app, and this page's version can't read it.${notSaved(unsaved)} ${TAKES_NONE} Reload it when the newer version is running, and syncing goes on. Until then this browser keeps every ${unsaved === 0 ? "change it holds" : "other change"}.`
  }
  if (text(stopped, "_tag").includes("BackendIdMismatch")) {
    return `The server's history was replaced, so this browser stopped syncing.${notSaved(unsaved)} What it holds stays readable here but can't reach the server, and this page takes no more changes. Copy anything you need, then load the restored history. This replaces this installation's local copy after a restore.`
  }
  if (isRefusedByDisk(stopped)) {
    return `This browser stopped saving the Knowledge Lake: the disk refused it, most likely because there is no room left (${detailOf(stopped)}).${notSaved(unsaved)} ${TAKES_NONE} Free some space on this device, then reload it: until there is room, it stops again.`
  }
  if (isLeftBehind(stopped)) {
    return `This page stopped syncing: this browser's copy went on without it, and the page can't catch up with it.${notSaved(unsaved)} ${TAKES_NONE} Reload it, and it shows everything this browser has.`
  }
  const detail = detailOf(stopped)
  return `This browser stopped saving the Knowledge Lake${detail === "" ? "" : ` (${detail})`}.${notSaved(unsaved)} ${TAKES_NONE} Reload it to go on.`
}

// The same stop in a tab left open while the server became another installation: there is nothing to restore, and the button
// under it only reloads (restored.ts), so the text above would ask for care over a copy that isn't touched.
export const anotherInstallation = (unsaved: number): string =>
  `The app now serves another installation, so this page stopped syncing.${notSaved(unsaved)} ${TAKES_NONE} Reload to open the other one: this copy stays in this browser.`

type Unsent = Pick<Notice, "unsent" | "doubtful">

const atLeast = (unsent: Unsent) => `At least ${unsent.unsent === 1 ? "1 change" : `${unsent.unsent} changes`}`

const nothingUnsent = (unsent: Unsent) => unsent.unsent === 0 && !unsent.doubtful

// What the page adds when this browser's copy holds changes the server never took, or may (restored.ts, `unsentHere`):
// they exist nowhere else, and "Load restored history" deletes that copy.
export const whyUnsent = (unsent: Unsent): string | undefined =>
  nothingUnsent(unsent) ? undefined : unsent.unsent === 0
    ? "This page can't tell whether every change made in this browser reached the server. Loading the restored history deletes those that did not, so copy what you need first."
    : `${atLeast(unsent)} made in this browser never reached the server. Loading the restored history deletes ${unsent.unsent === 1 ? "it" : "them"}, so copy what you need first.`

// What the person confirms before that copy is deleted. With nothing unsent it still asks: the restored history can be older
// than what this copy had sent, and a copy can hold unsent changes it doesn't show (oldCopy.ts, at the top). Neither is
// known here, so the words don't say that anything is missing.
export const confirmLoss = (unsent: Unsent): string =>
  nothingUnsent(unsent)
    ? "This deletes this browser's copy and loads the server's restored history. If that history lacks a change, this copy may be the only one that has it, so copy what you need first. This can't be undone."
    : `${unsent.unsent === 0 ? "Changes that never reached the server may be" : `${atLeast(unsent)} that never reached the server will be`} deleted from this browser. This can't be undone.`

// Why this browser couldn't open the Lake, never empty: the page shows this text in place of the
// pages, and an empty one showed nothing at all (`detailOf`). A file the browser refused
// to read (NotReadableError) anywhere in the chain is what LiveStore reported when a tab opened
// while another tab of the site wrote the Lake (T-164); reloading at once would meet the same
// refusal, so the text says to wait for that tab.
//
// A SchemaError anywhere in the chain is what LiveStore reported when it rebuilt the tables from this browser's history, as a
// version with other tables does, and couldn't read a change there. A newer version made it, or the copy is damaged: both came
// alike in Chrome, without LiveStore's note about it, so the text is true of both.
export const whyFailed = (error: unknown): string => {
  const chain = chainOf(error)
  if (chain.some(isNamed("NotReadableError"))) {
    return "Can't open the Knowledge Lake in this browser: it couldn't read the Lake's saved copy, which another tab of this site was probably writing at that moment. Wait until that tab has finished, then reload this page, or keep working in that tab."
  }
  if (chain.some(isNamed("SchemaError"))) {
    return "Can't open the Knowledge Lake in this browser: its copy holds a change that this version of the app can't read. If a newer version made that change, the copy opens again once the app is updated. Until then use another browser. Do not clear this site's data: the change may be nowhere else."
  }
  const detail = detailOf(error)
  return `Can't open the Knowledge Lake in this browser${detail === "" ? "" : ` (${detail})`}. Reload the page to try again.`
}

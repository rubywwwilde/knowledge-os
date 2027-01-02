// "Load restored history" (SPEC-324, B5). After a restore the server's history has a new identity, so a tab's own copy of the
// Lake stops syncing (a replaced history, stopped.ts). The button here removes this workspace's copy from the browser's private
// file system and reloads, so the tab receives the restored history from the server. Only entries that belong to this
// workspace's store are touched; site data is never cleared as a whole. That copy can be the only place a change is in: one
// the server never took, or one it took after the backup that was restored. So nothing is deleted before the person confirms it.
import { Predicate } from "effect"
import { browserFetch, browserStore, sameInstallation } from "../replica.ts"
import type { Workspace } from "../workspace.ts"
import { assess, close, type Deps, isClosed, type Memory, type Notice, type OldCopy, openWithWaSqlite, type Root, storageRefused } from "./oldCopy.ts"
import { isUnreadableChange } from "./stopped.ts"

/**
 * Whether a stop is the one a restore causes: the server's history has another identity than the tab's. A change the server
 * can't read stops the page with the same error, and the button that deletes this copy is not for it (stopped.ts).
 */
export const isReplacedHistory = (stopped: unknown): boolean =>
  Predicate.hasProperty(stopped, "_tag") && String(stopped._tag).includes("BackendIdMismatch") && !isUnreadableChange(stopped)

interface Directory {
  entries(): AsyncIterable<[string, unknown]>
  removeEntry(name: string, options?: { recursive?: boolean }): Promise<void>
}

// The adapter names directories livestore-<store>@<format>. Substring
// matches also select similarly named workspaces and unrelated files.
const storeOf = (name: string) => /^livestore-([a-zA-Z0-9_-]+)@[0-9]+$/.exec(name)?.[1]

/** The old copies of this workspace's Lake in the browser: the folders of another store of the same workspace. */
export const otherCopies = async (root: Directory, workspace: Workspace, current: string): Promise<ReadonlyArray<OldCopy>> => {
  const found: Array<OldCopy> = []
  for await (const [name] of root.entries()) {
    const id = storeOf(name)
    if (id === undefined || id === current) continue
    if (id === workspace.storeId || id.startsWith(`replica_${workspace.id}_`)) found.push({ name, storeId: id })
  }
  return found
}

export const otherCopy = async (root: Directory, workspace: Workspace, current: string): Promise<boolean> =>
  (await otherCopies(root, workspace, current)).length > 0

// Whether a Web Lock of the old store's shared worker is held: another tab still has that copy open.
const heldByATab = async (storeId: string): Promise<boolean> => {
  const { held } = await navigator.locks.query()
  return (held ?? []).some((lock) => lock.name === `livestore-shared-worker-termination-lock-${storeId}`)
}

const memory = (): Memory | undefined => {
  try {
    return localStorage
  } catch {
    return undefined
  }
}

/**
 * What to tell the person about the old copies in this browser, or nothing: no old copy, none with changes the server
 * never took, or the person closed the notice for these very copies. Reads the copies only when there is one (oldCopy.ts).
 */
export const oldCopyNotice = async (
  workspace: Workspace,
  deps: Partial<Deps> = {}
): Promise<Notice | undefined> => {
  const current = browserStore(workspace).storeId
  if (current === workspace.storeId) return undefined
  const remembered = deps.memory ?? memory()
  const look = async (): Promise<Notice | undefined> => {
    try {
      const root = await navigator.storage.getDirectory() as unknown as Directory & Root
      const copies = await otherCopies(root, workspace, current)
      return await assess(root, copies, { open: openWithWaSqlite, held: heldByATab, memory: remembered, ...deps })
    } catch {
      // In a private window the browser can refuse this storage, and the adapter then keeps the Lake in memory.
      return storageRefused
    }
  }
  const notice = await look()
  return notice === undefined || isClosed(notice, remembered) ? undefined : notice
}

export const closeOldCopyNotice = (notice: Notice) => close(notice, memory())

const isNamed = (error: unknown, ...names: ReadonlyArray<string>) =>
  Predicate.hasProperty(error, "name") && names.includes(String(error.name))

/** Removes the entries of `root` whose names carry the workspace's store ID. Returns their names, for the log. */
export const removeStoreCopy = async (root: Directory, storeId: string): Promise<ReadonlyArray<string>> => {
  const names: Array<string> = []
  for await (const [name] of root.entries()) if (storeOf(name) === storeId) names.push(name)
  for (const name of names) {
    try {
      await root.removeEntry(name, { recursive: true })
    } catch (error) {
      // Another tab removed it since it was listed.
      if (!isNamed(error, "NotFoundError")) throw error
    }
  }
  return names
}

const nothingUnsent: Notice = { unsent: 0, doubtful: false, unchecked: false, seen: [] }

/**
 * What this workspace's own copy holds that the server never took, read anew each time. It is for a store that has stopped,
 * in every tab of the workspace: LiveStore's worker that wrote the copy has ended. The store's lock can still be held then,
 * by the shared worker of these very tabs, so it is no reason to doubt what is read. Where another tab opens and writes the
 * copy at this moment, a journal is left or the read is refused, and the answer is a doubtful one (oldCopy.ts).
 */
export const unsentHere = async (workspace: Workspace, deps: Partial<Deps> = {}): Promise<Notice> => {
  const { storeId } = browserStore(workspace)
  try {
    const root = await navigator.storage.getDirectory() as unknown as Directory & Root
    const copies: Array<OldCopy> = []
    for await (const [name] of root.entries()) if (storeOf(name) === storeId) copies.push({ name, storeId })
    // No copy on disk: the Lake is in this page's memory alone, where nothing can be counted.
    if (copies.length === 0) return storageRefused
    return await assess(root, copies, { open: openWithWaSqlite, held: async () => false, memory: undefined, ...deps }) ?? nothingUnsent
  } catch {
    return storageRefused
  }
}

/** Whether the server behind this page still belongs to the page's installation. Unknown when it can't be asked. */
export const servedInstallation = async (): Promise<"same" | "another" | "unknown"> => {
  try {
    const registry = await browserFetch("/workspaces", { cache: "no-store", redirect: "error" })
    if (!registry.ok) return "unknown"
    return sameInstallation(registry) ? "same" : "another"
  } catch {
    return "unknown"
  }
}

/**
 * Without `confirmed` nothing is deleted: it returns what the copy holds unsent, for the caller to ask the person about, and
 * the caller calls again with what was confirmed. The copy is read again then, and returned to be asked about once more when
 * it holds unsent changes other than those. Returns "reload" when the copy is gone, or "busy" when another tab still holds it.
 * Fails when the browser can't remove the copy for another reason; a part of it can be gone then.
 */
export const loadRestoredHistory = async (
  workspace: Workspace,
  confirmed?: Notice,
  deps: Partial<Deps> = {}
): Promise<"reload" | "busy" | "offline" | Notice> => {
  const served = await servedInstallation()
  if (served === "unknown") return "offline"
  // After an installation switch, reload into a separate copy. Even this
  // explicit button should not discard the previous installation's edits.
  if (served === "another") return "reload"
  const unsent = await unsentHere(workspace, deps)
  if (confirmed === undefined || unsent.seen.some((entry) => !confirmed.seen.includes(entry))) return unsent
  // Nothing on disk to delete: a reload alone starts afresh.
  if (unsent.unchecked) return "reload"
  try {
    const root = await navigator.storage.getDirectory() as unknown as Directory
    await removeStoreCopy(root, browserStore(workspace).storeId)
    return "reload"
  } catch (error) {
    if (isNamed(error, "NoModificationAllowedError", "InvalidStateError")) return "busy"
    throw error
  }
}

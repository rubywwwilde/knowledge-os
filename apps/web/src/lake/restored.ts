// "Load restored history" (SPEC-324, B5). After a restore the server's history has a new identity, so a tab's own copy of the
// Lake stops syncing (a replaced history, stopped.ts). The button here removes this workspace's copy from the browser's private
// file system and reloads, so the tab receives the restored history from the server. Only entries that belong to this
// workspace's store are touched; site data is never cleared as a whole.
import { Predicate } from "effect"

/** Whether a stop is the one a restore causes: the server's history has another identity than the tab's. */
export const isReplacedHistory = (stopped: unknown): boolean =>
  Predicate.hasProperty(stopped, "_tag") && String(stopped._tag).includes("BackendIdMismatch")

interface Directory {
  entries(): AsyncIterable<[string, unknown]>
  removeEntry(name: string, options?: { recursive?: boolean }): Promise<void>
}

/** Removes the entries of `root` whose names carry the workspace's store ID. Returns their names, for the log. */
export const removeStoreCopy = async (root: Directory, storeId: string): Promise<ReadonlyArray<string>> => {
  const names: Array<string> = []
  for await (const [name] of root.entries()) if (name.includes(storeId)) names.push(name)
  for (const name of names) await root.removeEntry(name, { recursive: true })
  return names
}

/** Returns "reload" when the copy is gone, or "busy" when another tab still holds it. */
export const loadRestoredHistory = async (storeId: string): Promise<"reload" | "busy"> => {
  try {
    const root = await navigator.storage.getDirectory() as unknown as Directory
    await removeStoreCopy(root, storeId)
    return "reload"
  } catch (error) {
    if (Predicate.hasProperty(error, "name") && (error.name === "NoModificationAllowedError" || error.name === "InvalidStateError")) return "busy"
    throw error
  }
}

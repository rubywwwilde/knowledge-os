// Pin one installation for the lifetime of a page. An earlier tab must never
// adopt a different installation just because it checks the registry again.
import { keyedFetch, readKey } from "./accessKey.ts"
import type { Workspace } from "./workspace.ts"

let pinned: string | undefined

export const replicaOf = (response: Response): string | undefined => {
  const value = response.headers.get("x-kwiz-replica")
  if (value === "unmanaged") return undefined
  if (!value || !/^[a-f0-9]{64}$/.test(value)) throw new Error("Cannot identify this installation.")
  return value
}

// The page's first request. This browser's access key is read before it, for it and for every later one.
export const pinRegistry = async (url: string) => {
  await readKey()
  const response = await keyedFetch(url, { cache: "no-store", redirect: "error" })
  if (response.ok) pinned = replicaOf(response)
  return response
}

export const sameInstallation = (response: Response) => response.ok && replicaOf(response) === pinned

// Every request of the page to the server goes through here, so each carries this browser's access key when it has one.
export const browserFetch = (url: string, init: RequestInit = {}) => {
  if (!pinned || init.method !== "POST") return keyedFetch(url, init)
  const headers = new Headers(init.headers)
  headers.set("x-kwiz-replica", pinned)
  return keyedFetch(url, { ...init, headers, redirect: "error" })
}

// LiveStore names its OPFS directory, SharedWorker, locks and client ID by
// store ID. Keep the original ID on the wire and in the server's history.
export const browserStore = (workspace: Workspace, replica = pinned) => replica === undefined
  ? { storeId: workspace.storeId, syncPayload: workspace.syncPayload }
  : {
    storeId: `replica_${workspace.id}_${replica}`,
    syncPayload: { ...workspace.syncPayload, replica, store: workspace.storeId }
  }

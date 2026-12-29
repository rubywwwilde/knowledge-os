// What the web app asks the server about its folders (apps/server/src/FolderRoutes.ts): which
// folders are on its disk, and to watch one of them. The folders of the server's disk are not in
// the Lake, so the window that adds a folder (src/addFolder.tsx) has them only while the app
// reaches the server. The folder a person adds is in the Lake, with its files.

import { browserFetch } from "./replica.ts"
import { api } from "./workspace.ts"

// The folders inside one folder of the server's disk.
export interface Browsed {
  readonly path: string
  readonly parent: string | null
  readonly folders: ReadonlyArray<{ readonly name: string; readonly path: string }>
}

const unreachable = "The server can't be reached."

// The server's answer, or an error with its reason in words for the person.
const ask = async <A>(address: string, body?: unknown): Promise<A> => {
  const response = await browserFetch(api(address), {
    ...(body === undefined ? {} : {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body)
    })
  }).catch(() => {
    throw new Error(unreachable)
  })
  const answer: unknown = await response.json().catch(() => undefined)
  if (response.ok && answer !== undefined) return answer as A
  const message = typeof answer === "object" && answer !== null && "message" in answer ? answer.message : undefined
  throw new Error(typeof message === "string" ? message : unreachable)
}

export const browseFolders = (path?: string): Promise<Browsed> =>
  ask(`/folders/browse${path === undefined ? "" : `?path=${encodeURIComponent(path)}`}`)

// Has the server watch the folder at this path on its disk. The folder's object comes to this
// device by sync, as every change made on the server does, and its files after it.
export const watchFolder = async (path: string): Promise<void> => {
  await ask("/folders", { path })
}

// The last name in a path of the server's disk, such as `Library`; the whole path for a root.
export const folderName = (path: string): string => path.split(/[\\/]/).filter((name) => name !== "").at(-1) ?? path

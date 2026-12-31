// What the web app asks the server about its folders (apps/server/src/FolderRoutes.ts): which
// folders are on its disk, and to watch one of them. The folders of the server's disk are not in
// the Lake, so the window that adds a folder (src/addFolder.tsx) has them only while the app
// reaches the server. The folder a person adds is in the Lake, with its files.

import { Option, Schema } from "effect"
import { browserFetch } from "./replica.ts"
import { api } from "./workspace.ts"

// The folders inside one folder of the server's disk.
export interface Browsed {
  readonly path: string
  readonly parent: string | null
  readonly folders: ReadonlyArray<{ readonly name: string; readonly path: string }>
}

const unreachable = "The server can't be reached."

// The server's answer, or an error with its reason in words for the person, which has the status and the whole answer
// as its cause.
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
  throw new Error(typeof message === "string" ? message : unreachable, { cause: { status: response.status, body: answer } })
}

export const browseFolders = (path?: string): Promise<Browsed> =>
  ask(`/folders/browse${path === undefined ? "" : `?path=${encodeURIComponent(path)}`}`)

// A watched folder that isn't at its place, `path`, and how many of its known files are at the path that was asked for.
const Away = Schema.Struct({ folderId: Schema.String, path: Schema.String, known: Schema.Finite, found: Schema.Finite })
export type Away = typeof Away.Type
const decodeAway = Schema.decodeUnknownOption(
  Schema.Struct({ status: Schema.Literal(409), body: Schema.Struct({ away: Schema.NonEmptyArray(Away) }) })
)

// The folders that the one asked for may be, when the server refused to go on before a person says which.
export const awayIn = (error: unknown): ReadonlyArray<Away> | undefined =>
  error instanceof Error ? Option.getOrUndefined(Option.map(decodeAway(error.cause), ({ body }) => body.away)) : undefined

// Whether a refused "Same folder" can't be the answer any more: that folder is at its place again, or the one asked for was
// added meanwhile.
const decodeOver = Schema.decodeUnknownOption(
  Schema.Struct({ status: Schema.Literal(409), body: Schema.Struct({ code: Schema.Literal("question_over") }) })
)
export const isQuestionOver = (error: unknown): boolean => error instanceof Error && Option.isSome(decodeOver(error.cause))

// What a new, empty library asks for before its first folder: what is still missing, and what the commands of the setup
// are to name, the folder of the graph and the address of this library.
const Setup = Schema.Struct({
  code: Schema.Literal("setup_first"), missing: Schema.Array(Schema.String), graphFolder: Schema.String, mcp: Schema.String
})
export type Setup = typeof Setup.Type
const decodeSetup = Schema.decodeUnknownOption(Schema.Struct({ status: Schema.Literal(409), body: Setup }))
export const setupIn = (error: unknown): Setup | undefined =>
  error instanceof Error ? Option.getOrUndefined(Option.map(decodeSetup(error.cause), ({ body }) => body)) : undefined

// Has the server watch the folder at this path on its disk. The folder's object comes to this
// device by sync, as every change made on the server does, and its files after it. `sameAs` says
// which watched folder it is, or null for none, once the server asked (`awayIn`).
export const watchFolder = async (path: string, sameAs?: string | null): Promise<void> => {
  await ask("/folders", { path, ...(sameAs === undefined ? {} : { sameAs }) })
}

// The last name in a path of the server's disk, such as `Library`; the whole path for a root.
export const folderName = (path: string): string => path.split(/[\\/]/).filter((name) => name !== "").at(-1) ?? path

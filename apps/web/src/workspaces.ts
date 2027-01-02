// What the web app asks the server about its workspaces (SPEC-102): which exist, and to make a
// new one. These two routes are the server's own, not a workspace's, so they are not prefixed
// (src/workspace.ts, `api`).

import { browserFetch, pinRegistry } from "./replica.ts"

export interface WorkspaceEntry {
  readonly id: string
  readonly name: string
  readonly default: boolean
  // Where the workspace's web app is: `/` or `/w/<id>/`.
  readonly address: string
  // Where its MCP endpoint is: `/mcp` or `/w/<id>/mcp`.
  readonly mcp: string
  readonly fileVersions?: boolean
}

const isRecord = (value: unknown): value is Record<string, unknown> => typeof value === "object" && value !== null

const entryOf = (value: unknown): WorkspaceEntry | undefined => {
  if (!isRecord(value)) return undefined
  const { id, name, address, mcp } = value
  if (typeof id !== "string" || typeof name !== "string" || typeof address !== "string" || typeof mcp !== "string") {
    return undefined
  }
  return { id, name, default: value["default"] === true, address, mcp, ...(value["fileVersions"] === true ? { fileVersions: true } : {}) }
}

// The server's workspaces, the default first, or undefined when the answer can't be read.
export const readWorkspaces = (body: unknown): ReadonlyArray<WorkspaceEntry> | undefined => {
  if (!isRecord(body) || !Array.isArray(body["workspaces"])) return undefined
  const entries = body["workspaces"].map(entryOf)
  return entries.every((entry) => entry !== undefined) ? entries : undefined
}

// Why the server lets this browser in nowhere once access keys are on (SPEC-362). `other_key` is an agent's key.
const refusals = ["key_needed", "key_unknown", "keys_unreadable", "other_key"] as const
export type Refusal = typeof refusals[number]

// The list, the reason why this browser may not have it, or undefined when the answer can't be read.
export const askWorkspaces = async (
  fetcher: (input: string) => Promise<Response>
): Promise<ReadonlyArray<WorkspaceEntry> | Refusal | undefined> => {
  try {
    const response = await fetcher("/workspaces")
    const answer: unknown = await response.json().catch(() => undefined)
    if (response.ok) return readWorkspaces(answer)
    const reason = isRecord(answer) ? answer["reason"] : undefined
    return refusals.find((known) => known === reason) ?? (response.status === 401 ? "key_needed" : undefined)
  } catch {
    return undefined
  }
}

const listIn = (answer: ReadonlyArray<WorkspaceEntry> | Refusal | undefined) => typeof answer === "string" ? undefined : answer

export const fetchWorkspaces = async (
  fetcher: (input: string) => Promise<Response> = (input) => browserFetch(input)
): Promise<ReadonlyArray<WorkspaceEntry> | undefined> => listIn(await askWorkspaces(fetcher))

// What a page of a workspace other than the default does with the server's list: it opens the
// Lake only when the list names the workspace. A list that can't be read opens nothing either, so
// no store is made in the browser for a mistyped or foreign ID.
export const verdictOn = (list: ReadonlyArray<WorkspaceEntry> | undefined, id: string): "open" | "missing" | "unreadable" =>
  list === undefined ? "unreadable" : list.some((entry) => entry.id === id) ? "open" : "missing"

// One answer for the page's life: the switcher and the check of the page's own workspace share it.
let asked: ReturnType<typeof askWorkspaces> | undefined
export const askedWorkspaces = (): ReturnType<typeof askWorkspaces> => {
  asked ??= askWorkspaces(pinRegistry)
  return asked
}
export const workspaceList = async (): Promise<ReadonlyArray<WorkspaceEntry> | undefined> => listIn(await askedWorkspaces())

export interface Made {
  readonly id: string
  readonly name: string
  readonly address: string
  readonly mcp: string
}

const notMade = "The server can't be reached."

// Makes a workspace. Answers with the new one, or throws an error with the server's reason in
// words for the person.
export const makeWorkspaceOnServer = async (
  name: string,
  id: string,
  fetcher: (input: string, init: RequestInit) => Promise<Response> = (input, init) => browserFetch(input, init)
): Promise<Made> => {
  const response = await fetcher("/workspaces", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(id === "" ? { name } : { name, id })
  }).catch(() => {
    throw new Error(notMade)
  })
  const answer: unknown = await response.json().catch(() => undefined)
  if (response.status === 201 && isRecord(answer)) {
    const { id: madeId, name: madeName, address, mcp } = answer
    if (typeof madeId === "string" && typeof madeName === "string" && typeof address === "string" && typeof mcp === "string") {
      return { id: madeId, name: madeName, address, mcp }
    }
  }
  const message = isRecord(answer) ? answer["message"] : undefined
  throw new Error(typeof message === "string" ? message : notMade)
}

const graphemes = new Intl.Segmenter(undefined, { granularity: "grapheme" })

// The first character a person sees in a name, upper-cased, for the logo: a letter with its marks,
// or a whole emoji, never half of a surrogate pair. Empty for an empty name.
export const logoLetter = (name: string): string => {
  const first = graphemes.segment(name.trim())[Symbol.iterator]().next()
  return first.done ? "" : first.value.segment.toUpperCase()
}

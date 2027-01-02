// Access keys (SPEC-362). Once the owner has turned them on, every address of the server asks for a key: the owner's key opens
// everything, an agent's key one workspace by MCP, with the bytes of its files. Until then nothing here changes an answer.
//
// - Closed by default. Workspaces.ts asks `mayAsk` before it looks anything up, so a route that is added later is closed without
//   anyone thinking of it. Two things answer without a key: the files of the built page, where a person signs in, and a short
//   `GET /operations/status`, which the updater asks after an update.
// - The file `access.json` in the updater's state folder holds the keys, as their SHA-256 alone. No file: keys are off. A file that
//   can't be read closes everything and never means "off". It is looked at on every request, so a change acts at once, by whatever
//   hand.
// - Only this server writes the file, a change being one step without a wait: nothing comes between reading it, judging who asks
//   and the rename.
// - No key gets into the log, the history or a diagnostic. `Authorization: Bearer <key>` is the one way to show one, but for
//   `/sync`: a browser's WebSocket carries no header, so the key is in its query, where LiveStore puts its payload.
//
// Keys close the address and not the disk: a program of the owner's own account can read the library's files and this one.
import { SearchParamsSchema } from "@livestore/sync-cf/common"
import { Context, Effect, Option, Predicate, Schema } from "effect"
import { HttpServerRequest, HttpServerResponse } from "effect/http"
import { createHash, randomBytes, randomUUID, timingSafeEqual } from "node:crypto"
import { closeSync, fsyncSync, lstatSync, openSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs"
import type { IncomingMessage } from "node:http"
import { join } from "node:path"
import * as LocalOnly from "./LocalOnly.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { connections } from "./Shutdown.ts"
import { updatePaused, updatingMessage } from "./UpdatePause.ts"
import { defaultWorkspaceId } from "./Workspace.ts"

// ---- Who asks -----------------------------------------------------------------------------------------------------------

type NobodyReason = "key_needed" | "key_unknown" | "keys_unreadable"

/** Who a request comes from. `graph` is a program of ours that writes the graph's objects; `files` is a browser's cookie, which opens files alone. */
export type Asker =
  | { readonly who: "off" | "owner" | "files" }
  | { readonly who: "agent"; readonly workspace: string; readonly name: string }
  | { readonly who: "graph"; readonly workspace: string }
  | { readonly who: "nobody"; readonly reason: NobodyReason }

/** Who asked for what runs now. Workspaces.ts provides it around each request; code that runs without it is as with keys off. */
export const CurrentAsker = Context.Reference<Asker>("knowledge-os/server/CurrentAsker", { defaultValue: () => ({ who: "off" }) })

/** The name of whoever changes something by MCP: of the agent's key where it has one, else what the client calls itself. */
export const callerName = (reported: string | undefined) =>
  Effect.map(CurrentAsker, (asker) => asker.who === "agent" ? asker.name : reported)

/** Whether an address answers as it does with keys off. */
export const isOpen = (asker: Asker): boolean => asker.who === "off" || asker.who === "owner"

// The workspace an address names and the address inside it. The address is compared as it was sent, never decoded: `/%6dcp` is not
// `/mcp`, though the router would take it for that.
export const inWorkspace = (url: string): { readonly workspace: string; readonly inner: string } => {
  const named = /^\/w\/([^/?]+)(.*)$/.exec(url)
  return named === null ? { workspace: defaultWorkspaceId, inner: url } : { workspace: named[1]!, inner: named[2]! }
}
const isMcp = (inner: string) => /^\/mcp(?:\?|$)/.test(inner)
// The colon of a content ID comes encoded from the page and plain from an agent.
const isContent = (inner: string) => /^\/content\/sha256(?::|%3[Aa])[0-9a-f]{64}(?:\?|$)/.test(inner)
const isStatus = (inner: string) => /^\/operations\/status(?:\?|$)/.test(inner)
const isSync = (inner: string) => /^\/sync(?:\?|$)/.test(inner)

/** Whether `asker` may have this address. What is not named here is refused. */
export const mayAsk = (asker: Asker, method: string, url: string): boolean => {
  if (isOpen(asker)) return true
  const { inner, workspace } = inWorkspace(url)
  if (method === "GET" && isStatus(inner)) return true
  switch (asker.who) {
    case "agent": return workspace === asker.workspace && (isMcp(inner) || method === "GET" && isContent(inner))
    case "graph": return workspace === asker.workspace && isMcp(inner)
    case "files": return method === "GET" && isContent(inner)
    default: return false
  }
}

/** Whether the built page may be given in place of a refusal. Never for a file's bytes: a download would keep the page under the file's name. */
export const mayBePage = (method: string, url: string): boolean =>
  (method === "GET" || method === "HEAD") && !isContent(inWorkspace(url).inner)

// ---- The keys -----------------------------------------------------------------------------------------------------------

const digest = (text: string) => createHash("sha256").update(text).digest("hex")
const same = (one: string, other: string) => timingSafeEqual(Buffer.from(one, "hex"), Buffer.from(other, "hex"))
const newKey = (kind: "owner" | "agent" | "graph") => `kos_${kind}_${randomBytes(32).toString("base64url")}`
// The value of the files' cookie: another secret, from which nobody gets the key.
const filesSecret = (key: string) => digest(`files:${key}`)

// The keys of the graph runs under way, by their hash. They are in no file.
const runs = new Map<string, string>()

/** A key for one graph run: it opens `/mcp` of `workspace` until `forget`. */
export const openRun = (workspace: string) => {
  const key = newKey("graph")
  const hash = digest(key)
  runs.set(hash, workspace)
  return { key, forget: () => { runs.delete(hash) } }
}

const SyncPayload = Schema.decodeUnknownOption(SearchParamsSchema)
const keyIn = (header: string | undefined, url: string): string | undefined => {
  if (header !== undefined) return /^Bearer +(\S+)$/i.exec(header.trim())?.[1]
  if (!isSync(inWorkspace(url).inner)) return undefined
  const query = Object.fromEntries(new URLSearchParams(url.slice(url.indexOf("?") + 1)))
  const payload = Option.getOrUndefined(SyncPayload(query))?.payload
  return Predicate.hasProperty(payload, "key") && Predicate.isString(payload.key) ? payload.key : undefined
}

// ---- The file ----------------------------------------------------------------------------------------------------------

const hashPattern = /^[0-9a-f]{64}$/
const Hash = Schema.String.check(Schema.isPattern(hashPattern))
const KeysFile = Schema.Struct({
  version: Schema.Literal(1),
  // Names the files' cookie, so that two installations at two ports of one Mac don't overwrite each other's.
  id: Schema.String.check(Schema.isPattern(/^[0-9a-f]{8}$/)),
  made: Schema.String,
  owner: Schema.Struct({ hash: Hash, files: Hash, made: Schema.String }),
  agents: Schema.Array(Schema.Struct({ id: Schema.String, name: Schema.String, workspace: Schema.String, hash: Hash, made: Schema.String }))
})
type KeysFile = typeof KeysFile.Type
const decodeFile = Schema.decodeUnknownOption(Schema.fromJsonString(KeysFile))

const OnlyNothing = Schema.Record(Schema.String, Schema.Never)
const NewKey = Schema.Struct({ name: Schema.String, workspace: Schema.String })
const OldKey = Schema.Struct({ id: Schema.String })

// A name as kept: 1 to 60 characters that can be seen, or undefined.
const validName = (name: string): string | undefined => {
  const trimmed = name.trim()
  return trimmed !== "" && [...trimmed].length <= 60 && !/[\p{C}\p{Zl}\p{Zp}]/u.test(trimmed) ? trimmed : undefined
}

const reply = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  HttpServerResponse.jsonUnsafe(body, { status, headers: { "cache-control": "no-store", ...headers } })

const words: Readonly<Record<NobodyReason, string>> = {
  key_needed: "This Knowledge OS is closed with an access key. Send it as Authorization: Bearer <key>.",
  key_unknown: "This key does not open Knowledge OS.",
  keys_unreadable: "The file of the access keys can't be read, so nobody is let in."
}

/** The answer to a request that may not have its address. It doesn't say what is there. */
export const refusal = (asker: Asker) => {
  if (asker.who === "agent" || asker.who === "graph") return reply({ reason: "other_key", message: "This key does not open this address." }, 403)
  const reason = asker.who === "nobody" ? asker.reason : "key_needed"
  return reply({ reason, message: words[reason] }, 401, { "www-authenticate": "Bearer" })
}

/** The keys of the installation whose state folder is `state`, or "" for none: keys are then off and can't be turned on. */
export const make = (state: string) => {
  const path = join(state, "access.json")
  // What the server last found: `seen` is which file it was, and "" when there was none or it couldn't be read.
  let kept: { readonly seen: string; readonly file: KeysFile | "unreadable" | undefined } = { seen: "", file: undefined }

  const read = (): typeof kept => {
    if (state === "") return { seen: "", file: undefined }
    try {
      const entry = lstatSync(path, { bigint: true })
      const seen = [entry.ino, entry.size, entry.mtimeNs, entry.ctimeNs].join(":")
      if (seen === kept.seen) return kept
      // A link could lead to no file, and then mean "off", or to one that changes without the link changing.
      if (!entry.isFile()) return { seen: "", file: "unreadable" }
      return { seen, file: Option.getOrElse(decodeFile(readFileSync(path, "utf8")), () => "unreadable" as const) }
    } catch (error) {
      // Only the look itself says that there is no file: one that goes between the look and the reading is missed by the next look.
      const gone = (error as NodeJS.ErrnoException).code === "ENOENT" && (error as NodeJS.ErrnoException).syscall === "lstat"
      return { seen: "", file: gone ? undefined : "unreadable" }
    }
  }
  const stateOf = (file: typeof kept.file) => file === undefined ? "off" : file === "unreadable" ? file : "on"
  const look = () => {
    const found = read()
    const changed = found.seen !== kept.seen || stateOf(found.file) !== stateOf(kept.file)
    kept = found
    if (changed) {
      pipelineTrace("Access", "ACCESS_CHANGED", {
        state: stateOf(found.file), keys: Predicate.isObject(found.file) ? found.file.agents.length : undefined
      }, 9)
    }
    return found.file
  }

  // Written beside and synced to the disk, then renamed over the old one, as the workspaces' list is (Workspaces.ts). What fails is thrown.
  const write = (file: KeysFile) => {
    const temporary = `${path}.${randomUUID()}.tmp`
    try {
      const handle = openSync(temporary, "wx", 0o600)
      try {
        writeFileSync(handle, JSON.stringify(file, null, 2) + "\n")
        fsyncSync(handle)
      } finally {
        closeSync(handle)
      }
      renameSync(temporary, path)
    } catch (error) {
      rmSync(temporary, { force: true })
      throw error
    }
    syncFolder()
    look()
    connections().cutHeld(stays(file))
  }
  const syncFolder = () => {
    try {
      const handle = openSync(state, "r")
      try { fsyncSync(handle) } finally { closeSync(handle) }
    } catch { /* not every file system takes it */ }
  }

  // The key of a setup of the graph that runs now (apps/updater/graph_setup.py), which writes its hash here and never into `access.json`.
  const isSetup = (hash: string) => {
    const file = join(state, "access-setup")
    try {
      if (!lstatSync(file).isFile()) return false
      const given = readFileSync(file, "utf8").trim()
      return hashPattern.test(given) && same(given, hash)
    } catch {
      return false
    }
  }

  const cookieName = (file: KeysFile) => `kos_files_${file.id}`

  const ask = (request: HttpServerRequest.HttpServerRequest): Asker => {
    const file = look()
    if (file === undefined) return { who: "off" }
    if (file === "unreadable") return { who: "nobody", reason: "keys_unreadable" }
    const key = keyIn(request.headers["authorization"], request.url)
    if (key === undefined) {
      const cookie = request.headers["cookie"] === undefined ? undefined : request.cookies[cookieName(file)]
      return cookie !== undefined && same(digest(cookie), file.owner.files) ? { who: "files" } : { who: "nobody", reason: "key_needed" }
    }
    return whose(key, file)
  }

  const whose = (key: string, file: KeysFile): Asker => {
    const hash = digest(key)
    if (same(hash, file.owner.hash)) return { who: "owner" }
    const agent = file.agents.find((each) => same(hash, each.hash))
    if (agent !== undefined) return { who: "agent", workspace: agent.workspace, name: agent.name }
    const run = [...runs].find(([each]) => same(hash, each))
    if (run !== undefined) return { who: "graph", workspace: run[1] }
    if (isSetup(hash)) return { who: "graph", workspace: defaultWorkspaceId }
    return { who: "nobody", reason: "key_unknown" }
  }

  // Whether a request that is still on its way, let in by the keys of before, may have its address by these.
  const stays = (file: KeysFile) => ({ headers, method = "", url = "" }: IncomingMessage) => {
    const key = keyIn(headers.authorization, url)
    return key !== undefined && mayAsk(whose(key, file), method, url)
  }

  // The cookie of the files, for what a browser fetches by itself: pictures, PDF, sound, video and downloads. `GET /workspaces` with the
  // owner's key gives it at each opening of the page, and a key that doesn't open takes it back. A request without a key doesn't: a page of
  // another local server can send one from this browser.
  const withCookie = (request: HttpServerRequest.HttpServerRequest, response: HttpServerResponse.HttpServerResponse) => {
    const key = keyIn(request.headers["authorization"], request.url)
    const opens = ask(request).who === "owner"
    if (key === undefined || !Predicate.isObject(kept.file)) return response
    return HttpServerResponse.setHeader(response, "set-cookie",
      `${cookieName(kept.file)}=${opens ? filesSecret(key) : ""}; HttpOnly; SameSite=Strict; Path=/${opens ? "" : "; Max-Age=0"}`)
  }

  const ready = () => {
    try { return state !== "" && statSync(state).isDirectory() } catch { return false }
  }
  const ownerOf = (key: string, made: string) => ({ hash: digest(key), files: digest(filesSecret(key)), made })

  const turnOn = () => {
    if (look() !== undefined) return reply({ reason: "already_on", message: "Access keys are on already." }, 409)
    if (!ready()) return reply({ reason: "not_ready", message: "Access keys need an installation where setup was run." }, 409)
    // The version before this one could come back, and it knows no keys: it would be open after the owner was told that it is closed.
    if (updatePaused()) return reply({ reason: "update_in_progress", message: updatingMessage }, 503)
    const key = newKey("owner")
    const made = new Date().toISOString()
    write({ version: 1, id: randomBytes(4).toString("hex"), made, owner: ownerOf(key, made), agents: [] })
    connections().cutSync()
    return reply({ key }, 201)
  }

  // A change of the file as it is now, by whoever has the owner's key now: both may have changed since the request came. `off` is the answer
  // when the file is gone meanwhile, and nothing is written then.
  const change = (
    request: HttpServerRequest.HttpServerRequest,
    off: HttpServerResponse.HttpServerResponse,
    work: (file: KeysFile) => HttpServerResponse.HttpServerResponse
  ) => {
    const asker = ask(request)
    if (asker.who === "off") return off
    return asker.who === "owner" && Predicate.isObject(kept.file) ? work(kept.file) : refusal(asker)
  }
  const isOff = () => reply({ reason: "keys_off", message: "Access keys are off." }, 409)

  const replaceOwner = (request: HttpServerRequest.HttpServerRequest) => change(request, isOff(), (file) => {
    const key = newKey("owner")
    write({ ...file, owner: ownerOf(key, new Date().toISOString()) })
    connections().cutSync()
    return reply({ key }, 201)
  })
  const turnOff = (request: HttpServerRequest.HttpServerRequest) => change(request, reply({}), () => {
    rmSync(path, { force: true })
    syncFolder()
    look()
    return reply({})
  })
  const addKey = (
    request: HttpServerRequest.HttpServerRequest, asked: typeof NewKey.Type, isServed: (workspace: string) => boolean
  ) => change(request, isOff(), (file) => {
    const name = validName(asked.name)
    if (name === undefined) return reply({ reason: "name_invalid", message: "A key's name is 1 to 60 visible characters." }, 422)
    if (!isServed(asked.workspace)) return reply({ reason: "no_such_workspace", message: "The server has no such workspace." }, 422)
    if (file.agents.some((each) => each.name === name)) return reply({ reason: "name_taken", message: "Another key has this name." }, 422)
    const key = newKey("agent")
    const id = randomUUID()
    write({ ...file, agents: [...file.agents, { id, name, workspace: asked.workspace, hash: digest(key), made: new Date().toISOString() }] })
    return reply({ id, key }, 201)
  })
  const removeKey = (request: HttpServerRequest.HttpServerRequest, id: string) => change(request, reply({}), (file) => {
    const agents = file.agents.filter((each) => each.id !== id)
    if (agents.length < file.agents.length) write({ ...file, agents })
    return reply({})
  })

  // Takes away the keys that name `workspace`, before one is made under that ID: a restore may have taken away the workspace they were made for.
  // Whether none is left.
  const forgetWorkspace = (workspace: string): boolean => {
    const file = look()
    if (file === "unreadable") return false
    if (file === undefined || file.agents.every((each) => each.workspace !== workspace)) return true
    try {
      write({ ...file, agents: file.agents.filter((each) => each.workspace !== workspace) })
      return true
    } catch {
      return false
    }
  }

  const list = () => {
    const file = look()
    const on = Predicate.isObject(file)
    return reply({
      state: on ? "on" : "off", ready: ready(), made: on ? file.made : null,
      keys: on ? file.agents.map(({ id, made, name, workspace }) => ({ id, name, workspace, made })) : []
    })
  }

  // `/access` and what is below it, for this Mac alone. Who may ask is settled before: while keys are on, the owner's key. `isServed` says
  // whether the server has a workspace with this ID.
  const routes = (request: HttpServerRequest.HttpServerRequest, isServed: (workspace: string) => boolean) => {
    const posted = <A>(body: Schema.ConstraintDecoder<A>, work: (asked: A) => HttpServerResponse.HttpServerResponse) => Effect.gen(function*() {
      if (request.method !== "POST") return reply({ message: "Only POST is taken here." }, 405, { allow: "POST" })
      const isJson = (request.headers["content-type"] ?? "").toLowerCase().startsWith("application/json")
      const asked = isJson ? yield* HttpServerRequest.schemaBodyJson(body, { onExcessProperty: "error" }).pipe(Effect.option) : Option.none()
      if (Option.isNone(asked)) return reply({ reason: "body_invalid", message: "Send JSON with exactly the fields of this address." }, 400)
      return yield* Effect.try({ try: () => work(asked.value), catch: () => "not_written" as const }).pipe(
        Effect.orElseSucceed(() => reply({ reason: "not_written", message: "The file of the access keys can't be written." }, 500))
      )
    })
    if (!LocalOnly.isAllowedRequest(request.headers)) return Effect.succeed(LocalOnly.forbidden)
    switch (request.url.split("?", 1)[0]) {
      case "/access":
        return Effect.sync(() => request.method === "GET" || request.method === "HEAD"
          ? list()
          : reply({ message: "Only GET is taken here." }, 405, { allow: "GET" }))
      case "/access/on": return posted(OnlyNothing, turnOn)
      case "/access/off": return posted(OnlyNothing, () => turnOff(request))
      case "/access/owner": return posted(OnlyNothing, () => replaceOwner(request))
      case "/access/keys": return posted(NewKey, (asked) => addKey(request, asked, isServed))
      case "/access/keys/remove": return posted(OldKey, ({ id }) => removeKey(request, id))
      default: return Effect.succeed(reply({ message: "Nothing is here." }, 404))
    }
  }

  return { ask, withCookie, forgetWorkspace, routes }
}

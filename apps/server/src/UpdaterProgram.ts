// How the server talks to the updater of this install (SPEC-359, SPEC-360): it finds the program through `setup.json` → `commands` and that
// folder's `update.conf`, starts `updater.py` with fixed words and reads the one line it answers. CopyDisk.ts and AppUpdate.ts share it, with
// the reading of the small files that the updater leaves in its state folder and the rules for the body of a press.
import { Effect, Schema, Stream } from "effect"
import { HttpServerRequest, HttpServerResponse } from "effect/http"
import { spawn } from "node:child_process"
import { readFile } from "node:fs/promises"
import type { Socket } from "node:net"
import { isAbsolute, join } from "node:path"

const maxBody = 1024
const maxState = 64 * 1024
const maxLine = 64 * 1024

// ---- The state folder ------------------------------------------------------------------------------------------------------------------------
// Its files are written by another program, each replaced as a whole. One that is missing, half old or unreadable says nothing, and every
// field is read by itself, so that the rest of the answer stays.

/** An identifier out of a file or a line. Its letters can be a part of a path: no dot and no slash. */
export const RequestId = Schema.String.check(Schema.isPattern(/^[0-9A-Za-z-]{1,64}$/))
export const Moment = Schema.String.check(Schema.isPattern(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?Z$/))
const decodeSetup = Schema.decodeUnknownOption(Schema.Struct({ commands: Schema.String }))

/** The JSON of a small file, or undefined for one that is missing, too big or not JSON. */
export const readState = async (path: string): Promise<unknown> => {
  try {
    const text = await readFile(path, "utf8")
    return text.length > maxState ? undefined : JSON.parse(text)
  } catch { return undefined }
}

export type Commands = { readonly folder: string } | { readonly reason: "not_set_up" | "programs_old" }

/** The small folder of the commands when this install has a program that knows the asked ones; else why not. `mark`: a text of `updater.py`
 * that only such a program has. An update that was cut can have gone back to a version that has not. */
export const findCommands = async (stateDir: string, mark: string): Promise<Commands> => {
  if (stateDir === "") return { reason: "not_set_up" }
  const setup = decodeSetup(await readState(join(stateDir, "setup.json")))
  if (setup._tag === "None" || !isAbsolute(setup.value.commands)) return { reason: "not_set_up" }
  const folder = setup.value.commands
  const [conf, program] = await Promise.all([readFile(join(folder, "update.conf")).then(() => true, () => false), readFile(join(folder, "updater.py"), "utf8").catch(() => undefined)])
  if (!conf || program === undefined) return { reason: "not_set_up" }
  return program.includes(mark) ? { folder } : { reason: "programs_old" }
}

// ---- The program ----------------------------------------------------------------------------------------------------------------------------
// A fixed text of the shell: the paths come out of `update.conf` (shell-quoted, with spaces and any letters) and only the words after the
// commands folder are passed on, as arguments and never as a part of the text.
const script = '. "$1/update.conf" && p="$1" && shift && exec "$KWIZ_PYTHON" "$p/updater.py" "$@" --clone "$KWIZ_CLONE" --state "$KWIZ_STATE" --plist "$KWIZ_PLIST"'

const programEnvironment = () => ({
  // @effect-diagnostics-next-line processEnv:off
  HOME: process.env.HOME ?? "", PATH: "/usr/bin:/bin:/usr/sbin:/sbin", PYTHONUTF8: "1", LC_ALL: "en_US.UTF-8"
})

export type Line = { readonly kind: "line"; readonly value: unknown } | { readonly kind: "none" }

/** Starts `updater.py <words>` and reads its first line of stdout within `limitMs`. `leave`: the program is in a group of its own and goes on by
 * itself after the line, and neither this server's end nor its shutdown waits for it or ends it. Else it is ended with the line. At the limit
 * it is ended in both cases, and with a group of its own also what it has started. */
export const runProgram = (folder: string, words: ReadonlyArray<string>, limitMs: number, leave: boolean): Promise<Line> => new Promise((resolve) => {
  let done = false
  let text = ""
  const finish = (line: Line) => {
    if (done) return
    done = true
    clearTimeout(timer)
    child.stdout?.removeAllListeners()
    child.stdout?.destroy()
    if (!leave || line.kind === "none") end()
    resolve(line)
  }
  let child: ReturnType<typeof spawn>
  const end = () => {
    if (child.exitCode !== null || child.signalCode !== null) return
    try {
      if (leave && child.pid !== undefined) process.kill(-child.pid, "SIGKILL")
      else child.kill("SIGKILL")
    } catch { /* it has ended */ }
  }
  try {
    child = spawn("/bin/sh", ["-c", script, "sh", folder, ...words], { detached: leave, env: programEnvironment(), stdio: ["ignore", "pipe", "ignore"] })
  } catch { resolve({ kind: "none" }); return }
  const timer = setTimeout(() => finish({ kind: "none" }), limitMs)
  if (leave) {
    child.unref()
    ;(child.stdout as Socket | null)?.unref()
    timer.unref()
  }
  child.on("error", () => finish({ kind: "none" }))
  child.on("close", () => {
    const first = text.split("\n")[0]
    finish(first !== undefined && first !== "" ? parseLine(first) : { kind: "none" })
  })
  child.stdout?.setEncoding("utf8")
  child.stdout?.on("data", (chunk: string) => {
    text += chunk
    const lineEnd = text.indexOf("\n")
    if (lineEnd >= 0) finish(parseLine(text.slice(0, lineEnd)))
    else if (text.length > maxLine) finish({ kind: "none" })
  })
})

const parseLine = (text: string): Line => {
  try { return { kind: "line", value: JSON.parse(text) } } catch { return { kind: "none" } }
}

/** The line of a request that the program has written down. */
export const decodeTaken = Schema.decodeUnknownOption(Schema.Struct({ format: Schema.Literal(1), id: RequestId }), { onExcessProperty: "ignore" })
/** The line of a refusal, whose code is one of `codes`: a text the server does not know never reaches a page or the log. */
export const decodeRefusal = <const Codes extends ReadonlyArray<string>>(codes: Codes) =>
  Schema.decodeUnknownOption(Schema.Struct({ format: Schema.Literal(1), refused: Schema.Literals(codes) }), { onExcessProperty: "ignore" })

// ---- A press ---------------------------------------------------------------------------------------------------------------------------------

export const reply = (operationId: string, body: unknown, status = 200) =>
  HttpServerResponse.jsonUnsafe(body, { status, headers: { "cache-control": "no-store", "x-operation-id": operationId } })

/** The body `{}`. */
export const Nothing = Schema.Record(Schema.String, Schema.Never)
const decodeJson = Schema.decodeUnknownEffect(Schema.fromJsonString(Schema.Unknown))

/** The JSON of a request by the body rules of OperationsRoutes.ts, or the status that refuses it. */
export const jsonBody = Effect.gen(function*() {
  const request = yield* HttpServerRequest.HttpServerRequest
  const type = request.headers["content-type"]
  if (type === undefined || type.split(";")[0]!.trim().toLowerCase() !== "application/json") return { status: 415 as const }
  const chunks: Array<Uint8Array> = []
  let size = 0
  yield* Stream.runForEachWhile(request.stream, (chunk) => Effect.sync(() => {
    size += chunk.length
    if (size <= maxBody) chunks.push(chunk)
    return true
  })).pipe(Effect.orElseSucceed(() => undefined))
  if (size > maxBody) return { status: 400 as const }
  const json = yield* decodeJson(new TextDecoder().decode(Buffer.concat(chunks))).pipe(Effect.option)
  return json._tag === "Some" ? { status: 200 as const, json: json.value } : { status: 400 as const }
})

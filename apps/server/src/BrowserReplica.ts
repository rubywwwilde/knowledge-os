// Every ordinary installation has a random, stable setup ID. A copy of a legacy
// library can share even the backend and the last sequence number with another
// installation. Neither is a suitable key for the browser's replica.
import { Schema } from "effect"
import { createHash } from "node:crypto"
import { constants } from "node:fs"
import { lstat, open } from "node:fs/promises"
import { join } from "node:path"

const installation = Schema.String.check(Schema.isPattern(/^[a-f0-9]{32}$/))
const setup = Schema.decodeUnknownSync(Schema.Struct({ format: Schema.Literal(1), install: installation }))
const marker = Schema.decodeUnknownSync(Schema.Struct({ format: Schema.Literal(1), install: installation, role: Schema.Literal("data") }))

async function read(path: string): Promise<unknown> {
  const file = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK).catch((error) => {
    if (error.code === "ENOENT") return undefined
    throw error
  })
  if (!file) return undefined
  try {
    const info = await file.stat()
    if (!info.isFile() || info.size > 65536) throw new Error("Invalid installation record")
    return JSON.parse(await file.readFile("utf8"))
  } finally {
    await file.close()
  }
}

const key = (source: string) => createHash("sha256").update("browser:" + source).digest("hex")
const launcherConfig = Schema.decodeUnknownSync(Schema.Struct({
  clone: Schema.String.check(Schema.isNonEmpty()), plist: Schema.NullOr(Schema.String)
}))

// A launcher installed before ordinary setup can legitimately have neither
// record. Require a positive launcher binding and no evidence of a lost
// ordinary installation. Never let an empty state fall back to the old cache.
async function standalone(state: string): Promise<string> {
  launcherConfig(await read(join(state, "launcher-config.json")))
  for (const name of ["generation.json", "adoption.json", "stores.json", "last-copy.json"]) {
    if (await read(join(state, name)) !== undefined) throw new Error("Missing installation records")
  }
  const directory = await lstat(state, { bigint: true })
  if (!directory.isDirectory()) throw new Error("Invalid launcher state")
  // Not by the disk's number: macOS gives another one at some starts, and each browser would take the library for a new one.
  return key(`launcher:${directory.ino}:${directory.birthtimeNs}`)
}

export function protectedReplica(setupId: string | undefined) {
  // Restoring a protected snapshot keeps its setup ID and rotates its backend.
  return key("profile:" + Schema.decodeUnknownSync(Schema.String.check(Schema.isUUID()))(setupId))
}

export async function browserReplica(root: string, state: string): Promise<string | undefined> {
  const record = await read(join(root, "knowledge-os-store.json"))
  const configured = state ? await read(join(state, "setup.json")) : undefined
  if (record === undefined && configured === undefined) return state ? standalone(state) : undefined
  const { install } = marker(record)
  if (state && setup(configured).install !== install) throw new Error("Installation mismatch")
  return key(install)
}

// Native Node fetch also sends Sec-Fetch-Mode: cors, on its own.
export function fromBrowser(headers: Readonly<Record<string, string | undefined>>) {
  return headers["origin"] !== undefined || headers["sec-fetch-site"] !== undefined ||
    headers["sec-fetch-dest"] !== undefined || headers["sec-fetch-user"] !== undefined ||
    (headers["sec-fetch-mode"] !== undefined && headers["sec-fetch-mode"] !== "cors")
}

// This is a consistency check for tabs, not authentication.
export function acceptsBrowserWrite(replica: string | undefined, headers: Readonly<Record<string, string | undefined>>) {
  const claimed = headers["x-kwiz-replica"]
  if (claimed !== undefined) return claimed === replica
  return replica === undefined || !fromBrowser(headers)
}

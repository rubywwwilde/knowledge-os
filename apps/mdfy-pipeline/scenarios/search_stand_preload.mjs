// The stand's preload for SPEC-063's acceptance (T-081): a test-only file, loaded by the stand's launch entries with
//
//   node --import <repository>/apps/mdfy-pipeline/scenarios/search_stand_preload.mjs src/main.ts
//
// It lets a Verifier ask the pipeline to process a content again, which has no HTTP route: it subscribes to the
// diagnostics channel `knowledge-os.pipeline.driver` (apps/server/src/Pipeline.ts), where the server publishes the
// pipeline's service every time a worker is ready, and takes commands as JSON files from the directory named by
// KOS_SEARCH_STAND_COMMANDS:
//
//   <name>.json            {"contentId": "sha256:…", "step": "full" | "describe"}
//   <name>.answer.json     written beside it, once: {"ok": true, "accepted": {…}} or
//                          {"ok": false, "error": "<reason>", "tag": "…", "retryable": …} (the view's refusal)
//
// A command is answered once; a file that is not valid JSON or not that shape is answered with an error. It opens no
// port, reads nothing but the commands, and changes nothing but its answers. Without the variable it does nothing.
import { subscribe } from "node:diagnostics_channel"
import { existsSync, readdirSync, readFileSync, renameSync, writeFileSync } from "node:fs"
import { join } from "node:path"

const directory = process.env.KOS_SEARCH_STAND_COMMANDS
if (directory !== undefined && directory !== "") {
  // The service of the latest worker that was ready; a restart publishes a new one.
  let driver
  subscribe("knowledge-os.pipeline.driver", (message) => {
    driver = message
  })

  const answer = (name, body) => {
    const target = join(directory, name.replace(/\.json$/, ".answer.json"))
    // Written whole, then moved into place, so a reader never sees half of it.
    writeFileSync(`${target}.partial`, JSON.stringify(body, null, 2) + "\n")
    renameSync(`${target}.partial`, target)
  }

  const handle = async (name) => {
    let command
    try {
      command = JSON.parse(readFileSync(join(directory, name), "utf8"))
    } catch {
      return answer(name, { ok: false, error: "not_json" })
    }
    if (typeof command?.contentId !== "string" || (command.step !== "full" && command.step !== "describe")) {
      return answer(name, { ok: false, error: "bad_command" })
    }
    try {
      const accepted = await driver.view.reprocess(command.contentId, command.step)
      answer(name, { ok: true, accepted })
    } catch (error) {
      answer(name, { ok: false, ...refusal(error) })
    }
  }

  // The view refuses with a tagged error ({_tag, reason, retryable}); the promise may carry it itself or as its cause,
  // and its message is often empty, so the reason is read from the fields.
  const refusal = (error) => {
    for (const candidate of [error, error?.cause, error?.cause?.failure, error?.error]) {
      if (candidate !== null && typeof candidate === "object" && typeof candidate.reason === "string") {
        return { error: candidate.reason, tag: candidate._tag ?? null, retryable: candidate.retryable ?? null }
      }
    }
    const message = String(error?.message ?? error)
    return { error: message === "" ? "unknown" : message.slice(0, 300) }
  }

  const answering = new Set()
  setInterval(() => {
    // Nothing to ask until a worker has been ready once.
    if (driver === undefined) return
    let names
    try {
      names = readdirSync(directory)
    } catch {
      return
    }
    for (const name of names) {
      if (!name.endsWith(".json") || name.endsWith(".answer.json") || answering.has(name)) continue
      if (existsSync(join(directory, name.replace(/\.json$/, ".answer.json")))) continue
      answering.add(name)
      void handle(name).finally(() => answering.delete(name))
    }
  }, 250).unref()
}

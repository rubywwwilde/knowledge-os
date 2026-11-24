// Opt-in preload for the isolated acceptance process. No application routes are added.
import { subscribe } from "node:diagnostics_channel"
import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, renameSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { setTimeout as sleep } from "node:timers/promises"

const root = process.env.PIPELINE_ACCEPTANCE_DIR
if (!root) throw new Error("Missing acceptance control directory")

const append = (label, fields) => {
  appendFileSync(join(root, "driver.jsonl"), JSON.stringify({ label, ...fields }) + "\n", { mode: 0o600 })
}

subscribe("knowledge-os.pipeline.driver", (driver) => {
  const ready = join(root, "ready.json")
  writeFileSync(ready + ".tmp", JSON.stringify({
    origin: driver.origin,
    token: driver.token,
    pid: driver.pid,
    launcherPid: driver.launcherPid,
    nodePid: process.pid
  }), { mode: 0o600 })
  renameSync(ready + ".tmp", ready)

  const queue = join(root, "commands")
  mkdirSync(queue, { recursive: true })
  const interval = setInterval(() => {
    for (const name of readdirSync(queue).filter((entry) => entry.endsWith(".request"))) {
      const target = join(queue, name)
      renameSync(target, target + ".started")
      const finish = (outcome) => {
        const answer = join(queue, name.replace(/\.request$/, ".answer"))
        writeFileSync(answer + ".tmp", JSON.stringify(outcome), { mode: 0o600 })
        renameSync(answer + ".tmp", answer)
      }
      const command = JSON.parse(readFileSync(target + ".started", "utf8"))
      Promise.resolve().then(() => {
        if (command.method === "again") return driver.again(command.contentId)
        if (command.method === "recover") return driver.recover(command.contentId, command.baseline)
        if (command.method === "recoverWatch") return driver.recoverWatch(command.registration)
        // The pipeline's view for other server code, as the process holds it (SPEC-022 reads each note three ways).
        if (command.method === "states") return driver.view.states(command.versions)
        if (command.method === "note") return driver.view.note(command.contentId)
        throw new Error("Unknown acceptance action")
      }).then(finish, (error) => finish({ driverError: error.constructor.name }))
    }
  }, 25)
  interval.unref()
})

subscribe("knowledge-os.pipeline.before-submit", ({ digest, waitUntil }) => {
  const marker = join(root, "hold-" + digest)
  if (existsSync(marker)) {
    append("before-submit", { digest })
    waitUntil((async () => {
      const deadline = Date.now() + 30_000
      while (existsSync(marker) && Date.now() < deadline) await sleep(20)
      if (existsSync(marker)) throw new Error("Acceptance held request timed out")
    })())
  }
})

subscribe("knowledge-os.pipeline.result", ({ operationId, result, registration }) => {
  append("result", { operationId, result, registration })
})

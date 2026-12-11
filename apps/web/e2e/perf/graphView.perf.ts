// The speed check of SPEC-098, run with `pnpm -F @knowledge-os/web perf graphView`: the Graph page on invented
// worlds (seed 1, full density, "All"). docs/architecture.md has the protocol and the results.
//
// KOS_GRAPH_PERF_MASTER names a folder that holds one data directory per world, `<master>/<nodes>/data`. The test
// skips when it is unset. A world that is absent is seeded first: the test starts `apps/server` on it and writes
// the world over MCP with `e2e/seedGraphWorld.ts`, which refuses anything but a loopback server with an empty Lake.
// KOS_GRAPH_PERF_WORLDS lists the worlds to measure, `1000` by default; `1000,10000` adds the large one.
//
// Each world is measured on a `cp -c` clone of its master (a copy-on-write clone on APFS), taken while no server
// uses the master, with a server of its own on the clone. The browser first holds the whole history (it opens the
// page once and waits until the model has every object), then the page is opened afresh and measured. The report
// holds the machine, the browser, every busy process, each number, and the main thread's long tasks (over 50 ms).
//
// The bars: the first draw within 2 s on 1,000 nodes and 6 s on 10,000; `kos-graph:model` at most 1.5 s on 10,000;
// no long task over 500 ms after the first draw while the layout runs; and a rename of one drawn node over MCP
// gives `kos-graph:update` `ms` of at most 300 (on 10,000), with the mark within 3 s of the call's return.
import { execFileSync, spawn } from "node:child_process"
import { mkdir, mkdtemp, rm, stat, writeFile } from "node:fs/promises"
import { createServer } from "node:net"
import { cpus, platform, release, tmpdir, totalmem } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"
import { expect, test } from "@playwright/test"
import { outDir, vite } from "../build.ts"
import { childEnv, pipelineEnv } from "../childEnv.ts"
import { inventedWorld, worldCounts } from "../../src/graphView/inventedWorld.ts"
import { mcpClient, seedGraphWorld } from "../seedGraphWorld.ts"

const webDir = fileURLToPath(new URL("../..", import.meta.url))
const serverDir = fileURLToPath(new URL("../../../server", import.meta.url))
// @effect-diagnostics-next-line processEnv:off
const master = process.env["KOS_GRAPH_PERF_MASTER"]
// @effect-diagnostics-next-line processEnv:off
const profileTo = process.env["PROFILE"]
// @effect-diagnostics-next-line processEnv:off
const worlds = (process.env["KOS_GRAPH_PERF_WORLDS"] ?? "1000").split(",").map(Number)

const freePort = async (): Promise<number> => {
  const server = createServer()
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve))
  const port = (server.address() as { port: number }).port
  await new Promise((resolve) => server.close(resolve))
  return port
}

const reachable = async (url: string) => {
  for (let attempt = 0; attempt < 200; attempt++) {
    try {
      if ((await fetch(url)).ok) return
    } catch { /* not yet */ }
    await new Promise((resolve) => setTimeout(resolve, 100))
  }
  throw new Error(`${url} did not come up`)
}

const report = (line: string) => {
  console.log(line)
  test.info().annotations.push({ type: "result", description: line })
}

interface Mark {
  readonly name: string
  readonly start: number
  readonly detail: Record<string, number | string> | null
}

const startServer = (dataDir: string, port: number, withWeb: boolean) =>
  spawn("node", ["src/main.ts"], {
    cwd: serverDir,
    env: childEnv({ PORT: String(port), DATA_DIR: dataDir, ...(withWeb ? { WEB_DIR: outDir } : {}), ...pipelineEnv(false) }),
    stdio: "ignore"
  })

const exists = (path: string) => stat(path).then(() => true, () => false)

// Seeds the master of a world that is absent, on a server of its own, which stops when it is done.
const seedMaster = async (nodes: number, dataDir: string) => {
  await mkdir(dataDir, { recursive: true })
  const port = await freePort()
  const server = startServer(dataDir, port, false)
  try {
    await reachable(`http://127.0.0.1:${port}/`)
    const { seeded } = await seedGraphWorld(`http://127.0.0.1:${port}/mcp`, nodes, 1)
    report(`Seeded ${nodes} nodes in ${(seeded.ms / 1000).toFixed(0)} s with ${seeded.calls} MCP calls`)
    // Let the server settle its writes before it stops.
    await new Promise((resolve) => setTimeout(resolve, 3_000))
  } finally {
    server.kill()
    await new Promise((resolve) => server.once("exit", resolve))
  }
}

for (const nodes of worlds) {
  test(`the Graph page of ${nodes} nodes draws and settles within the bars`, async ({ page }) => {
    test.skip(master === undefined, "Set KOS_GRAPH_PERF_MASTER to a folder for the worlds' data directories")
    test.setTimeout(4_200_000)
    const masterData = join(master!, String(nodes), "data")
    if (!(await exists(masterData))) await seedMaster(nodes, masterData)
    const root = await mkdtemp(join(tmpdir(), "kos-graph-perf-"))
    const dataDir = join(root, "data")
    execFileSync("cp", ["-c", "-R", masterData, dataDir])
    const serverPort = await freePort()
    const webPort = await freePort()
    const server = startServer(dataDir, serverPort, true)
    const preview = spawn(process.execPath, [vite, "preview", "--outDir", outDir, "--port", String(webPort), "--strictPort"], {
      cwd: webDir,
      env: childEnv({ PORT: String(serverPort) }),
      stdio: "ignore"
    })
    try {
      await reachable(`http://127.0.0.1:${serverPort}/`)
      await reachable(`http://localhost:${webPort}/`)
      const url = `http://localhost:${webPort}/links`
      const call = mcpClient(`http://127.0.0.1:${serverPort}/mcp`)
      // The first visit: the browser pulls the whole history.
      await page.goto(url)
      // Every individual of the world, the texts of its Assertions included.
      const counts = worldCounts(inventedWorld({ nodes, seed: 1 }))
      const wanted = counts.objects + counts.texts
      // "Refresh" reads the snapshot again, so the model counts every individual once the browser holds them all.
      await expect.poll(async () => {
        await page.getByRole("button", { name: "Refresh", exact: true }).click()
        return page.evaluate(() => (performance.getEntriesByName("kos-graph:model").at(-1) as PerformanceMark | undefined)?.detail?.candidates ?? 0)
      }, { timeout: 1_800_000, intervals: [3_000] }).toBe(wanted)
      await page.waitForTimeout(10_000)

      // The measured visit, on the history the browser now holds.
      await page.addInitScript(() => {
        ;(window as any).__tasks = []
        new PerformanceObserver((list) => {
          for (const entry of list.getEntries()) (window as any).__tasks.push({ start: entry.startTime, duration: entry.duration })
        }).observe({ type: "longtask", buffered: true })
      })
      await page.goto(url)
      const view = page.locator("[data-graph-view]")
      await expect.poll(() => page.evaluate(() => performance.getEntriesByName("kos-graph:first-draw").some((m) => Number((m as PerformanceMark).detail?.nodes) > 0)), { timeout: 120_000 }).toBe(true)
      await expect(view).toHaveAttribute("data-layout", "stopped", { timeout: 120_000 })
      const marks: Array<Mark> = await page.evaluate(() =>
        performance.getEntriesByType("mark").filter((entry) => entry.name.startsWith("kos-graph:")).map((entry) => ({
          name: entry.name, start: entry.startTime, detail: (entry as PerformanceMark).detail
        }))
      )
      const models = marks.filter((mark) => mark.name === "kos-graph:model")
      const lastModel = models.at(-1)!
      const firstDraw = marks.find((mark) => mark.name === "kos-graph:first-draw" && Number(mark.detail?.["nodes"]) > 0)!
      const stops = marks.filter((mark) => mark.name === "kos-graph:layout-stopped")
      report(`${nodes}: drawn ${JSON.stringify(await page.evaluate(() => (window as any).__kosGraphView.counts()))}; model build ${lastModel.detail?.["ms"]} ms over ${lastModel.detail?.["candidates"]} candidates`)
      report(`${nodes}: first draw ${firstDraw.start.toFixed(0)} ms after the navigation started (${firstDraw.detail?.["nodes"]} nodes)`)
      for (const stop of stops) report(`${nodes}: layout stopped at ${stop.start.toFixed(0)} ms (${JSON.stringify(stop.detail)})`)
      const tasks: Array<{ start: number; duration: number }> = await page.evaluate(() => (window as any).__tasks)
      const layoutTo = stops.at(-1)!.start
      const during = tasks.filter((task) => task.start >= firstDraw.start && task.start <= layoutTo)
      const longest = Math.max(0, ...during.map((task) => task.duration))
      report(`${nodes}: long tasks after the first draw while the layout ran (${(layoutTo - firstDraw.start).toFixed(0)} ms): ${during.length}, longest ${longest.toFixed(0)} ms, ${during.reduce((s, t) => s + t.duration, 0).toFixed(0)} ms in them; in all ${tasks.length}, longest ${Math.max(0, ...tasks.map((task) => task.duration)).toFixed(0)} ms`)

      // "All": every node that passes the filters is drawn, laid out from the start set's positions.
      const beforeAll = await page.evaluate(() => performance.now())
      await page.getByLabel("Start with").selectOption({ label: "All" })
      await expect.poll(async () => (await page.evaluate(() => (window as any).__kosGraphView.counts().nodes as number)), { timeout: 60_000 }).toBeGreaterThan(nodes - 1)
      const allMarks: Array<Mark> = await page.evaluate((from) =>
        performance.getEntriesByType("mark").filter((entry) => entry.name.startsWith("kos-graph:") && entry.startTime >= from).map((entry) => ({
          name: entry.name, start: entry.startTime, detail: (entry as PerformanceMark).detail
        })), beforeAll)
      const allUpdate = allMarks.find((mark) => mark.name === "kos-graph:update")
      report(`${nodes}: "All" drawn ${JSON.stringify(await page.evaluate(() => (window as any).__kosGraphView.counts()))}; update ${allUpdate?.detail?.["ms"]} ms (${JSON.stringify(allUpdate?.detail)})`)
      await expect(view).toHaveAttribute("data-layout", "stopped", { timeout: 120_000 })
      const allStops = await page.evaluate((from) => performance.getEntriesByName("kos-graph:layout-stopped").filter((e) => e.startTime >= from).map((e) => [e.startTime - from, (e as PerformanceMark).detail]), beforeAll)
      report(`${nodes}: "All" layout stopped ${JSON.stringify(allStops)} after the choice`)
      const allTasks = (await page.evaluate(() => (window as any).__tasks as Array<{ start: number; duration: number }>)).filter((task) => task.start >= beforeAll)
      const allLongest = Math.max(0, ...allTasks.map((task) => task.duration))
      report(`${nodes}: "All": long tasks ${allTasks.length}, longest ${allLongest.toFixed(0)} ms`)

      // The time of each read the page makes, run once each outside LiveStore's rerun: with the ten Assertion reads live (step A
      // alone) and as taken at the opening (step B).
      for (const assertionsLive of [true, false]) {
        const times = (await page.evaluate((live) => (window as any).__kosGraphView.readTimes(live), assertionsLive)) as Array<{ read: string; ms: number }>
        const total = times.reduce((sum, entry) => sum + entry.ms, 0)
        const top = [...times].sort((a, b) => b.ms - a.ms).slice(0, 8).map((entry) => `${entry.read} ${entry.ms.toFixed(1)}`).join("; ")
        report(`${nodes}: reads with the Assertion reads ${assertionsLive ? "live (step A alone)" : "taken at the opening (step B)"}: ${times.length} reads, ${total.toFixed(0)} ms in all; the slowest: ${top}`)
      }

      // One change, three times: a rename of a drawn node over MCP, each of a different node. With PROFILE=<file> a
      // CPU profile of the three windows is written there, for Chrome's DevTools.
      const cdp = profileTo === undefined ? undefined : await page.context().newCDPSession(page)
      if (cdp !== undefined) {
        await cdp.send("Profiler.enable")
        await cdp.send("Profiler.setSamplingInterval", { interval: 1000 })
        await cdp.send("Profiler.start")
      }
      const origin = await page.evaluate(() => performance.timeOrigin)
      const renames: Array<{ update: { ms: number; added: number; removed: number; changed: number }; sinceReturn: number; longestTask: number }> = []
      const drawnIds = (await page.evaluate(() => (window as any).__kosGraphView.nodeIds())) as Array<string>
      for (const [index, id] of [drawnIds[0]!, drawnIds[Math.floor(drawnIds.length / 3)]!, drawnIds[Math.floor((2 * drawnIds.length) / 3)]!].entries()) {
        // The page rests between changes: let it settle before the next one.
        await page.waitForTimeout(8_000)
        const updatesBefore = await page.evaluate(() => performance.getEntriesByName("kos-graph:update").length)
        await call("rename", { id, name: `Renamed by the speed check ${index}` })
        const returned = Date.now()
        await expect.poll(() => page.evaluate(() => performance.getEntriesByName("kos-graph:update").length), { timeout: 15_000 }).toBeGreaterThan(updatesBefore)
        const update = await page.evaluate(() => {
          const last = performance.getEntriesByName("kos-graph:update").at(-1) as PerformanceMark
          return { start: last.startTime, ...(last.detail as { ms: number; added: number; removed: number; changed: number }) }
        })
        const sinceReturn = origin + update.start - returned
        const windowTasks = (await page.evaluate(() => (window as any).__tasks as Array<{ start: number; duration: number }>))
          .filter((task) => origin + task.start >= returned - 50 && origin + task.start <= origin + update.start)
        const longestTask = Math.max(0, ...windowTasks.map((t) => t.duration))
        renames.push({ update, sinceReturn, longestTask })
        report(`${nodes}: rename ${index + 1}: update drawn in ${update.ms} ms (${JSON.stringify({ added: update.added, removed: update.removed, changed: update.changed })}); ${sinceReturn.toFixed(0)} ms from the call's return to the mark; longest task in that window ${longestTask.toFixed(0)} ms`)
      }
      if (cdp !== undefined && profileTo !== undefined) {
        const { profile } = await cdp.send("Profiler.stop")
        await writeFile(profileTo, JSON.stringify(profile))
        await cdp.detach()
      }

      const chrome = page.context().browser()?.version() ?? "unknown"
      const busy = execFileSync("ps", ["-A", "-o", "pcpu=,comm="], { encoding: "utf8" })
        .split("\n").map((line) => line.trim().split(/\s+/, 2)).filter(([cpu]) => Number(cpu) >= 10).map(([cpu, name]) => `${name?.split("/").at(-1)} ${cpu}%`)
      report(`Machine: ${platform()} ${release()}, ${cpus().length} x ${cpus()[0]?.model}, ${(totalmem() / 2 ** 30).toFixed(0)} GB; Chrome ${chrome}; busy processes (10% CPU or more): ${busy.join(", ") || "none"}`)

      expect(firstDraw.start).toBeLessThan(nodes >= 10_000 ? 6_000 : 2_000)
      if (nodes >= 10_000) expect(Number(lastModel.detail?.["ms"])).toBeLessThan(1_500)
      expect(longest).toBeLessThan(500)
      expect(allLongest).toBeLessThan(500)
      expect(Number(allUpdate?.detail?.["ms"])).toBeLessThan(nodes >= 10_000 ? 6_000 : 2_000)
      for (const rename of renames) {
        expect(rename.update.ms).toBeLessThanOrEqual(300)
        expect(rename.sinceReturn).toBeLessThan(3_000)
        expect(rename.longestTask).toBeLessThanOrEqual(500)
      }
    } finally {
      preview.kill()
      server.kill()
      await rm(root, { recursive: true, force: true })
    }
  })
}

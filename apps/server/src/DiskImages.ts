// For tests: a disk that leaves, comes back or is another one, as macOS gives them. Used by StorageReturns.test.ts and StorageWatch.test.ts.
import { execFileSync } from "node:child_process"
import { copyFileSync, mkdirSync } from "node:fs"
import { join } from "node:path"

/** Small disks at mount points of the test's own folder, never in the Finder. */
export const diskImages = (base: string) => {
  const run = (...words: ReadonlyArray<string>) => execFileSync("hdiutil", [...words, "-quiet"], { stdio: ["ignore", "ignore", "pipe"] })
  const at = new Set<string>()
  const image = (name: string) => join(base, `${name}.sparseimage`)
  return {
    make: (name: string) => run("create", "-size", "200m", "-type", "SPARSE", "-fs", "APFS", "-volname", "Invented", image(name)),
    copy: (from: string, to: string) => copyFileSync(image(from), image(to)),
    attach: (name: string, place: string) => {
      mkdirSync(place, { recursive: true })
      run("attach", "-nobrowse", "-mountpoint", place, image(name))
      at.add(place)
    },
    detach: (place: string) => {
      run("detach", "-force", place)
      at.delete(place)
    },
    detachAll: () => { for (const place of at) { try { run("detach", "-force", place) } catch { /* it left already */ } } }
  }
}

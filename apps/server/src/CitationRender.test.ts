// SPEC-328, B1: the worker is given the verified descriptor as number 3 and the request alone on standard input.
// Real worker, real ffmpeg, invented sound.
import { assert, describe, it } from "@effect/vitest"
import { execFileSync, spawnSync } from "node:child_process"
import { closeSync, mkdtempSync, openSync, rmSync, statSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { runCitationPreview } from "./PipelineProcess.ts"

const ffmpeg = spawnSync("ffmpeg", ["-version"]).status === 0
const path = execFileSync("/bin/sh", ["-c", "printf %s \"$PATH\""]).toString()

// A tone that changes every second, 16 kHz mono: 11 MB in about six minutes, over the 10,000,000 bytes that stopped a citation before.
const tone = (directory: string) => {
  const file = join(directory, "tone.wav")
  execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.5*sin(2*PI*(300+40*floor(t))*t):s=16000:d=345", "-c:a", "pcm_s16le", file])
  return file
}
const samples = (data: Buffer) => data.subarray(44)

describe.skipIf(!ffmpeg)("the worker reads the verified descriptor", () => {
  it("opens a clip near the end of a recording over 10 MB, and the bytes are those of the second it names", async () => {
    const directory = mkdtempSync(join(tmpdir(), "render-"))
    try {
      const file = tone(directory)
      assert.isAbove(statSync(file).size, 10_000_000)
      const descriptor = openSync(file, "r")
      try {
        const request = { kind: "media", segment: 1, startMs: 330_000, endMs: 331_000, audioStream: 0 }
        const output = await runCitationPreview(request, descriptor, path, new AbortController().signal)
        const clip = JSON.parse(output!)
        assert.deepInclude(clip, { kind: "time", startMs: 330_000, endMs: 331_000, sampleCount: 16_000, clipMethod: "seek" })
        const decoded = execFileSync("ffmpeg", ["-v", "error", "-i", file, "-ss", "330", "-t", "1", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"],
          { maxBuffer: 10_000_000 })
        assert.isTrue(samples(Buffer.from(clip.data, "base64")).equals(decoded))
      } finally {
        closeSync(descriptor)
      }
    } finally {
      rmSync(directory, { recursive: true })
    }
  }, 60_000)

  it("ends when its request is cancelled while a worker decodes, and leaves no worker", async () => {
    const directory = mkdtempSync(join(tmpdir(), "render-"))
    try {
      // Two hours of block-compressed sound: the clip near the end is decoded from the start, about a second of work.
      const file = join(directory, "long.wav")
      execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "anoisesrc=r=22050:seed=5:a=0.4:d=7150", "-c:a", "adpcm_ima_wav", file])
      const descriptor = openSync(file, "r")
      try {
        const workers = () => spawnSync("pgrep", ["-f", "memory_os/citation.py"]).stdout.toString().split("\n").filter(Boolean)
        const before = new Set(workers())
        const stop = new AbortController()
        const pending = runCitationPreview({ kind: "media", segment: 1, startMs: 7_100_000, endMs: 7_101_000, audioStream: 0 }, descriptor, path, stop.signal)
        let mine: Array<string> = []
        for (let i = 0; i < 250 && mine.length === 0; i++) {
          mine = workers().filter((pid) => !before.has(pid))
          if (mine.length === 0) await new Promise((resolve) => setTimeout(resolve, 10))
        }
        assert.isAbove(mine.length, 0, "no worker started")
        stop.abort()
        assert.isUndefined(await pending)
        await new Promise((resolve) => setTimeout(resolve, 500))
        assert.deepStrictEqual(workers().filter((pid) => mine.includes(pid)), [])
      } finally {
        closeSync(descriptor)
      }
    } finally {
      rmSync(directory, { recursive: true })
    }
  }, 60_000)
})

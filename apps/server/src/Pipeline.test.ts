import { readdirSync, readFileSync } from "node:fs"
import { NodeCrypto, NodeServices } from "@effect/platform-node"
import { assert, it } from "@effect/vitest"
import { vi } from "vitest"
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { Files, type Lake } from "@knowledge-os/lake/operations"
import { inMemory } from "@knowledge-os/lake/testing"
import { Duration, Effect, FileSystem, Layer } from "effect"
import { BlobStore } from "./BlobStore.ts"
import * as FolderWatch from "./FolderWatch.ts"
import { pipelineStderr, pipelineTrace } from "./PipelineProcess.ts"
import type { Registration } from "./PipelineQueue.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { WatchedFolders } from "./WatchedFolders.ts"

it.live("offers neither branch when another write has already committed the candidate", () =>
  Effect.gen(function*() {
    const fs = yield* FileSystem.FileSystem
    const root = yield* fs.realPath(yield* fs.makeTempDirectoryScoped())
    const store = yield* fs.makeTempDirectoryScoped()
    const watch = yield* fs.makeTempDirectoryScoped()
    const layers = Layer.mergeAll(
      BlobStore.layer(store),
      WatchedFolders.layer(`${watch}/folders.json`),
      WatchedFiles.layer(`${watch}/files.sqlite`)
    ).pipe(Layer.provideMerge(Layer.mergeAll(NodeServices.layer, NodeCrypto.layer)))

    yield* inMemory(Effect.gen(function*() {
      const blobs = yield* BlobStore
      const folders = yield* WatchedFolders
      const caller = { channel: "folder" as const, client: null, person: owner, run: "concurrent-writer" }
      const folderId = yield* folders.folderAt(root).pipe(Effect.provideService(Caller, caller))
      const lake = yield* Effect.context<Lake>()
      const offers: Array<Registration> = []
      let fileId: string | undefined
      let committed = 0
      let race = true
      // The pass has already read its snapshot of the Lake. Commit just before the
      // pass uses that snapshot to choose Record on the first pass and NewVersion on the second.
      const racingBlobStore = BlobStore.of({
        ...blobs,
        put: (path, listed) => blobs.put(path, listed).pipe(Effect.tap((blob) => {
          if (!race) return Effect.void
          const version = { ...blob, modifiedAt: "2026-11-20T00:00:00Z" }
          const write = fileId === undefined
            ? Files.recordWithOutcome({ placement: { folderId, path: "fixture" }, version })
            : Files.newVersionWithOutcome({ id: fileId, version })
          return write.pipe(
            Effect.provideService(Caller, caller),
            Effect.provideContext(lake),
            Effect.orDie,
            Effect.tap((result) => Effect.sync(() => {
              assert.isTrue(result.versionStarted)
              fileId = result.object.id
              committed += 1
            }))
          )
        }))
      })
      const pass = FolderWatch.pass(root, Duration.zero).pipe(
        Effect.provideService(BlobStore, racingBlobStore),
        Effect.provideService(FolderWatch.PipelineHandoff, (registration) => Effect.sync(() => { offers.push(registration) }))
      )
      yield* fs.writeFileString(`${root}/fixture`, "%PDF-first")
      const first = yield* pass
      assert.equal(first.recorded, 1)
      assert.deepEqual(first.notRead, [])
      yield* fs.writeFileString(`${root}/fixture`, "%PDF-second")
      const second = yield* pass
      assert.equal(second.newVersions, 1)
      assert.deepEqual(second.notRead, [])
      assert.equal(committed, 2)
      assert.deepEqual(offers, [])

      race = false
      yield* fs.writeFileString(`${root}/fixture`, "%PDF-third")
      const third = yield* pass
      assert.equal(third.newVersions, 1)
      assert.lengthOf(offers, 1)
      assert.equal(offers[0]?.fileId, fileId)
      assert.isFalse(offers[0]?.textCandidate)

      yield* fs.rename(`${root}/fixture`, `${root}/fixture.TXT`)
      assert.equal((yield* pass).moved, 1)
      assert.lengthOf(offers, 1)
      yield* fs.writeFileString(`${root}/fixture.TXT`, "Text in its new placement.")
      assert.equal((yield* pass).newVersions, 1)
      assert.lengthOf(offers, 2)
      assert.equal(offers[1]?.fileId, fileId)
      assert.isTrue(offers[1]?.textCandidate)

      yield* fs.writeFileString(`${root}/other.md.bak`, "Unrelated final suffix.")
      assert.equal((yield* pass).recorded, 1)
      assert.lengthOf(offers, 3)
      assert.isFalse(offers[2]?.textCandidate)

      for (const extension of ["OGG", "OGA", "OPUS", "WAV", "MP3", "M4A", "AAC", "FLAC", "MP4", "M4V", "MOV", "MKV", "WEBM"]) {
        yield* fs.writeFileString(`${root}/fictional.${extension}`, `Fixture for ${extension}`)
      }
      yield* fs.writeFileString(`${root}/fictional.ogg.tmp`, "An unfinished fictional recording.")
      assert.equal((yield* pass).recorded, 14)
      assert.lengthOf(offers.slice(3).filter((offer) => offer.mediaCandidate), 13)
      assert.lengthOf(offers.slice(3).filter((offer) => !offer.mediaCandidate), 1)
    }).pipe(Effect.provide(layers)))
  }).pipe(Effect.scoped, Effect.provide(Layer.mergeAll(NodeServices.layer, NodeCrypto.layer))))

it("forwards vetted Python reader events and drops launcher output", () => {
  const token = "a".repeat(64)
  const operation = "b".repeat(32)
  const records: unknown[] = []
  const write = pipelineStderr(token, (fn, block, fields) => records.push({ fn, block, fields }))
  // A line in the trace format that is not relayed is counted: the first at once (SPEC-021, F).
  const counted = () => records.filter((record) => (record as { block: string }).block === "RELAY_DROPPED")
  const timestamp = "2026-11-20 00:00:00,000"
  const failure = `${timestamp} [IMP:10][read_host_pdf][FAILED] operation_id=${operation} sha256=- reader=pdfium stage=extract reason=malformed_pdf error_class=PdfiumError\n`
  write(Buffer.from("uv: could not open /fictional/private/file\n"))
  write(Buffer.from(failure.slice(0, 60)))
  write(Buffer.from(failure.slice(60) + `${timestamp} [IMP:8][submit][LEAK] operation=${operation} sha256=${token}\n`))
  write(Buffer.from(`${timestamp} [IMP:8][submit][LEAK] operation=${operation} path=/fictional/private/file\n`))
  write(Buffer.from("x".repeat(4100) + failure))
  write(Buffer.from(`${timestamp} [IMP:9][convert][MEDIA_STREAM_SELECTED] operation=${operation} stream=0 streams=1 container=ogg media_kind=audio origin=opus_packet_clock duration_ms=None ffprobe_version=8.0 ffmpeg_version=8.0\n`))
  write(Buffer.from(`${timestamp} [IMP:9][convert][SPEECH_CORE_READY] operation=${operation} core=0 start_ms=0 end_ms=22000 start_us=0 end_us=22000040 context_start_ms=0 context_end_ms=24000 voiced=True recovered=False segments=2 suppressed=1\n`))
  write(Buffer.from(`${timestamp} [IMP:8][convert][SPEECH_CHECKPOINT_COMMITTED] operation=${operation} core=0 segments=2\n`))
  write(Buffer.from(`${timestamp} [IMP:9][convert][SPEECH_CHECKPOINT_RESTORED] operation=${operation} cores=1 segments=2 end_ms=22000\n`))
  write(Buffer.from(`${timestamp} [IMP:9][convert][SPEECH_RECOGNITION_COMPLETED] operation=${operation} cores=3 segments=4 recognition_calls=4 seam_rereads=1\n`))
  assert.deepEqual(counted().map((record) => (record as { fields: unknown }).fields), [{ dropped_lines: 1, dropped_block: "LEAK" }])
  records.splice(0, records.length, ...records.filter((record) => (record as { block: string }).block !== "RELAY_DROPPED"))
  assert.deepEqual(records, [{
    fn: "read_host_pdf", block: "FAILED", fields: {
      source: "python", child_timestamp: timestamp, operation_id: operation, sha256: "-", reader: "pdfium",
      stage: "extract", reason: "malformed_pdf", error_class: "PdfiumError"
    }
  }, {
    fn: "convert", block: "MEDIA_STREAM_SELECTED", fields: {
      source: "python", child_timestamp: timestamp, operation, stream: 0, streams: 1, container: "ogg",
      media_kind: "audio", origin: "opus_packet_clock", duration_ms: null, ffprobe_version: "8.0", ffmpeg_version: "8.0"
    }
  }, {
    fn: "convert", block: "SPEECH_CORE_READY", fields: {
      source: "python", child_timestamp: timestamp, operation, core: 0, start_ms: 0, end_ms: 22000,
      start_us: 0, end_us: 22000040,
      context_start_ms: 0, context_end_ms: 24000, voiced: true, recovered: false, segments: 2, suppressed: 1
    }
  }, {
    fn: "convert", block: "SPEECH_CHECKPOINT_COMMITTED", fields: {
      source: "python", child_timestamp: timestamp, operation, core: 0, segments: 2
    }
  }, {
    fn: "convert", block: "SPEECH_CHECKPOINT_RESTORED", fields: {
      source: "python", child_timestamp: timestamp, operation, cores: 1, segments: 2, end_ms: 22000
    }
  }, {
    fn: "convert", block: "SPEECH_RECOGNITION_COMPLETED", fields: {
      source: "python", child_timestamp: timestamp, operation, cores: 3, segments: 4,
      recognition_calls: 4, seam_rereads: 1
    }
  }])
})

// The decision of the document type (SPEC-071): every key is relayed, and a text key still drops the line.
it("relays the document type decision with its codes and counters", () => {
  const records: Array<{ block: string; fields: Record<string, unknown> }> = []
  const write = pipelineStderr("a".repeat(64), (_fn, block, fields) => records.push({ block, fields }))
  const timestamp = "2026-12-02 00:00:00,000"
  const operation = "b".repeat(32)
  const line = `${timestamp} [IMP:9][describe][DOC_TYPE_DECIDED] operation_id=${operation} sha256=${"c".repeat(64)} level=1 editorial=0 proposed=note decided=meeting_notes reason=meeting_grounded meeting_refs=2 meeting_refs_dropped=1 evidence_gathering=1 evidence_people=1 evidence_date=0 basis=type_request rows=40 rows_cut=3`
  write(Buffer.from(line + "\n"))
  write(Buffer.from(line + " ids=f1:1\n"))
  assert.deepEqual(records.filter((record) => record.block === "DOC_TYPE_DECIDED").map((record) => record.fields), [{
    source: "python", child_timestamp: timestamp, operation_id: operation, sha256: "c".repeat(64), level: 1, editorial: 0,
    proposed: "note", decided: "meeting_notes", reason: "meeting_grounded", meeting_refs: 2, meeting_refs_dropped: 1,
    evidence_gathering: 1, evidence_people: 1, evidence_date: 0, basis: "type_request", rows: 40, rows_cut: 3
  }])
  assert.lengthOf(records.filter((record) => record.block === "RELAY_DROPPED"), 1)
})

// One line per event, in the module's stderr trace format, shared with the Python tests: the relay must keep every key.
// Every file of the trace-sample folder is relayed, so a new sample cannot be left out of this test.
const sampleFiles = ["speech_v2/trace_events.txt", ...readdirSync(new URL("../../mdfy-pipeline/tests/fixtures/trace_samples/", import.meta.url))
  .filter((name) => name.endsWith(".txt")).sort().map((name) => "trace_samples/" + name)]
// The samples the converters wrote are templates, not lines (SPEC-022): they have comment lines, no timestamp, the
// placeholders `OP` and `SHA`, optional keys marked `?key=` or `key?=`, empty values, and no `operation_id`, `sha256`
// or `reader`. Each line is turned into a line of the trace format before it is relayed, in this order.
const vocabulary = JSON.parse(readFileSync(
  new URL("../../mdfy-pipeline/tests/fixtures/host_vocabulary.json", import.meta.url), "utf8"
)) as { forms: Record<string, { sample: string }>; keys: Record<string, string> }
const sampleOf = (key: string) => {
  const form = vocabulary.keys[key]
  if (form === undefined) throw new Error("a sample key is not in the vocabulary: " + key)
  return vocabulary.forms[form]!.sample
}
const expandSample = (template: string) => {
  // 1 (empty and comment lines are dropped by the caller); 2: a timestamp.
  const line = template.startsWith("[IMP") ? "2026-01-01 00:00:00,000 " + template : template
  const [, head = "", rest = ""] = /^(.*?\]\[[A-Z_]+\])(?: (.*))?$/.exec(line) ?? []
  const facts = rest.split(" ").filter((fact) => fact !== "").map((fact) => {
    // 4: the optional marker in either spelling.
    const [rawKey, ...value] = fact.split("=")
    const key = rawKey!.replace(/^\?/, "").replace(/\?$/, "")
    // 3: the placeholders; 5: an empty value takes the sample of its key's form.
    const text = value.join("=")
    return [key, text === "OP" ? sampleOf("operation_id") : text === "SHA" ? sampleOf("sha256") : text === "" ? sampleOf(key) : text] as const
  })
  // 6: the identifiers every converter line carries.
  const have = new Set(facts.map(([key]) => key))
  const added = (["operation_id", "sha256", "reader"] as const).filter((key) => !have.has(key)
    && !(key === "operation_id" && have.has("operation"))).map((key) => [key, key === "reader" ? "-" : sampleOf(key)] as const)
  return `${head} ${[...added, ...facts].map(([key, value]) => `${key}=${value}`).join(" ")}`
}
const sampleEvents = () => sampleFiles.flatMap((file) =>
  readFileSync(new URL("../../mdfy-pipeline/tests/fixtures/" + file, import.meta.url), "utf8")
    .split("\n").filter((line) => line.trim() !== "" && !line.startsWith("#")).map(expandSample))
const traceFacts = (line: string) => line.replace(/^.*?\]\[[A-Z_]+\] /, "").split(" ").map((fact) => fact.split("=") as [string, string])

it("relays every key and value of the shared sample trace events", () => {
  const lines = sampleEvents()
  assert.isAbove(lines.length, 0)
  for (const line of lines) {
    const facts = traceFacts(line)
    const models = new Set(facts.filter(([key]) => key === "model").map(([, value]) => value))
    const records: Array<{fields: Record<string, unknown>}> = []
    pipelineStderr("a".repeat(64), (_fn, _block, fields) => records.push({fields}), models)(Buffer.from(line + "\n"))
    assert.lengthOf(records, 1, line)
    const {source, child_timestamp, ...relayed} = records[0]!.fields
    assert.equal(source, "python")
    assert.isString(child_timestamp)
    assert.deepEqual(Object.keys(relayed).sort(), facts.map(([key]) => key).sort(), line)
    for (const [key, value] of facts) {
      const got = relayed[key]
      const text = got === null ? value : typeof got === "boolean" ? (got ? "True" : "False") : String(got)
      assert.equal(text, value, key)
    }
  }
})

// The real writer: a sample line must come out as one JSON record whose own keys are the line's, with every fact present.
const written = (run: () => void) => {
  const out: string[] = []
  const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    out.push(String(chunk))
    return true
  })
  try {
    run()
  } finally {
    spy.mockRestore()
  }
  return out.flatMap((text) => text.split("\n").filter((entry) => entry !== "")).map((entry) => JSON.parse(entry) as Record<string, unknown>)
}

it("writes every sample trace event with the real writer, keeping the event's own keys and every fact", () => {
  for (const line of sampleEvents()) {
    const [, importance, fn, block] = /\[IMP:(\d+)\]\[([a-z_]+)\]\[([A-Z_]+)\]/.exec(line)!
    const facts = traceFacts(line)
    const models = new Set(facts.filter(([key]) => key === "model").map(([, value]) => value))
    const records = written(() => pipelineStderr("a".repeat(64), pipelineTrace, models)(Buffer.from(line + "\n")))
    assert.lengthOf(records, 1, line)
    const record = records[0]!
    assert.equal(record.block, block, line)
    assert.equal(record.function, fn, line)
    assert.equal(record.importance, Number(importance), line)
    assert.equal(record.source, "python")
    for (const [key, value] of facts) {
      const got = record[key]
      assert.equal(got === null ? value : typeof got === "boolean" ? (got ? "True" : "False") : String(got), value, key)
    }
  }
})

it("lets neither a host call nor a child fact replace the record's own keys", () => {
  const [record] = written(() => pipelineTrace("fn", "EVENT", {block: "x", function: "y", importance: 1, timestamp: "z", note: "n"}, 8))
  assert.equal(record!.block, "EVENT")
  assert.equal(record!.function, "fn")
  assert.equal(record!.importance, 8)
  assert.notEqual(record!.timestamp, "z")
  assert.equal(record!.note, "n")
  for (const line of sampleEvents()) {
    for (const reserved of ["block=x", "function=x", "importance=1", "timestamp=x", "source=x", "child_timestamp=x"]) {
      const records = written(() => pipelineStderr("a".repeat(64))(Buffer.from(line + " " + reserved + "\n")))
      // Nothing is relayed; the line is only counted.
      assert.deepEqual(records.filter((record) => record.block !== "RELAY_DROPPED"), [], line + " " + reserved)
    }
  }
})

it("drops a sample trace event whole when one key is unknown", () => {
  for (const line of sampleEvents()) {
    for (const extra of ["unlisted_key=1", "path=/fictional/file"]) {
      const records: unknown[] = []
      const counted: unknown[] = []
      pipelineStderr("a".repeat(64), (_fn, block, fields) => (block === "RELAY_DROPPED" ? counted : records).push(fields))(
        Buffer.from(line + " " + extra + "\n")
      )
      assert.lengthOf(records, 0, line)
      assert.lengthOf(counted, 1, line)
    }
  }
})

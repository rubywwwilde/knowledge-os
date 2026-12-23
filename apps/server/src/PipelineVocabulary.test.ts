import { readFileSync } from "node:fs"
import { describe, expect, it } from "vitest"
import { pipelineStderr } from "./PipelineProcess.ts"
import { PipelineFailure, serviceReason } from "./PipelineResult.ts"

// The vocabulary the module shares with the host (SPEC-021, F): `tests/fixtures/host_vocabulary.json` of the
// module is read by the module's own collectors and here. Every listed key must be relayed with a sample value
// of its form; every listed reason must be accepted.
const vocabulary = JSON.parse(readFileSync(
  new URL("../../mdfy-pipeline/tests/fixtures/host_vocabulary.json", import.meta.url), "utf8"
)) as {
  forms: Record<string, { pattern: string; sample: string }>
  keys: Record<string, string>
  reasons: Array<string>
  trace_only_reasons: Array<string>
}

const token = "a".repeat(64)
const stamp = "2026-11-24 00:00:00,000"
const operation = "0192f5a47a2b7c3d8e9f0a1b2c3d4e5f"

// A provider field must be valid on its own event and invalid on an unrelated one.
const providerSample = new Map<string, string>([
  ...["request_id", "provider_stage", "vision_call", "vision_mode", "vision_unit", "diagram_retry", "occurrence", "pass_role"]
    .map((key) => [key, "PROVIDER_REQUESTED"] as const),
  ...["attempt_id", "parent_attempt_id", "attempt_kind"].map((key) => [key, "PROVIDER_DISPATCHED"] as const),
  ...["provider_outcome", "provider_reason", "http_status"].map((key) => [key, "PROVIDER_FINISHED"] as const),
  ...["winner_id", "pending_attempt_id", "dispatch_count"].map((key) => [key, "PROVIDER_CLOSED"] as const)
])

const relay = (facts: string, models: ReadonlyArray<string> = [], name = "SOME_BLOCK") => {
  const relayed: Array<{ fields: Record<string, unknown> }> = []
  const dropped: Array<Record<string, unknown>> = []
  pipelineStderr(token, (_fn, block, fields) => {
    if (block === "RELAY_DROPPED") dropped.push(fields)
    else relayed.push({ fields })
  }, new Set(models))(Buffer.from(`${stamp} [IMP:8][fn][${name}] ${facts}\n`))
  return { relayed, dropped }
}

const asText = (value: unknown) => value === null ? "None" : typeof value === "boolean" ? (value ? "True" : "False") : String(value)

describe("the dependencies the worker names in its trace (SPEC-324, Amendment 1, C1)", () => {
  // The register's names: the container runtime, Docling, and the speech weights, and one model endpoint per local recipient of a job
  // (a job's name is part of it).
  const names = ["container_runtime", "docling_runtime", "model_endpoint_harness_generate", "model_endpoint_harness_review", "model_endpoint_extract_graph", "model_endpoint_read_pages", "speech_weights"]
  it("relays each real name in every event that carries it, the longer ones included", () => {
    for (const block of ["DEPENDENCY_CHECKED", "UNITS_HELD", "UNITS_RELEASED", "MODEL_ENDPOINT_CHECKED"]) {
      for (const name of names) {
        const { relayed, dropped } = relay(`operation_id=${operation} dependency=${name}`, [], block)
        expect(dropped, `${block} ${name}`).toEqual([])
        expect(relayed[0]?.fields["dependency"], `${block} ${name}`).toBe(name)
      }
    }
  })
})

describe("the module's vocabulary of trace keys", () => {
  it("lists keys with forms that exist, and samples that fit them", () => {
    expect(Object.keys(vocabulary.keys).length).toBeGreaterThan(200)
    for (const form of new Set(Object.values(vocabulary.keys))) expect(vocabulary.forms[form], form).toBeDefined()
    for (const [name, { pattern, sample }] of Object.entries(vocabulary.forms)) {
      expect(new RegExp(`^(?:${pattern})$`).test(sample), name).toBe(true)
    }
  })

  it("relays every listed key with a sample value of its form", () => {
    for (const [key, form] of Object.entries(vocabulary.keys)) {
      const sample = vocabulary.forms[form]!.sample
      const facts = key === "operation_id" || key === "operation" ? `${key}=${operation}` : `operation_id=${operation} ${key}=${sample}`
      const block = providerSample.get(key)
      if (block) expect(relay(facts).dropped, key).toHaveLength(1)
      const { relayed, dropped } = relay(facts, key === "model" ? [sample] : [], block)
      expect(dropped, key).toEqual([])
      expect(relayed, key).toHaveLength(1)
      const got = relayed[0]!.fields[key]
      expect(asText(got), key).toBe(key === "operation_id" || key === "operation" ? operation : sample)
    }
  })

  it("relays one line of each block of the note format 2 (SPEC-097 part 11), and drops an unlisted key", () => {
    const lines = [
      "mode=passes reason=- note_format=2 format_reason=-",
      "mode=passes reason=- note_format=1 format_reason=format_invalid",
      "types=2 reason=-",
      "types=0 reason=file_absent",
      "types=0 reason=file_invalid",
      "family=harness version=2 summary_points=3 topics=2 outcomes=1 mentions=4 sections=5 anchors=5 gists=2 ranges=11 " +
        "mentions_typed=3 header_bytes=2199 header_lines=90 note_bytes=9741",
      "harness_attempt=1 proposed=3 kept=3 map=headings fragments=3 map_refused=0 incomplete=2 rows_cut=7",
      "harness_attempt=1 field=t1.title reason=single_section kept=0",
      "harness_attempt=1 field=o1.kind reason=outcome_class kept=0",
      "harness_attempt=1 field=sections.1.gist reason=gist_not_needed kept=0",
      "harness_attempt=1 field=m3.name reason=duplicate_mention kept=0",
      "harness_attempt=1 field=m2.type reason=type_not_registered kept=1",
      "harness_attempt=1 field=sections reason=sections_incomplete kept=0"
    ]
    for (const facts of lines) {
      const { relayed, dropped } = relay(`operation_id=${operation} ${facts}`)
      expect(dropped, facts).toEqual([])
      expect(relayed, facts).toHaveLength(1)
    }
    expect(relay(`operation_id=${operation} note_format=2 unlisted_format_key=1`).dropped).toHaveLength(1)
  })

  it("relays one line of each block of the Granite reading (SPEC-115 part 7)", () => {
    const lines = [
      "outcome=available reason=-",
      "outcome=unavailable reason=interpreter_missing",
      "kind=pdf pages=3 kept_ocr=1 budget_ms=220000",
      "page=2 outcome=read items=7 tokens=357 uncertain=1 disagreed=1 dropped=0 unaligned=2 scaled=0 class=- duration_ms=3800",
      "picture=1 outcome=invalid items=0 tokens=0 uncertain=0 disagreed=0 dropped=0 unaligned=0 scaled=1 class=worker_ValueError duration_ms=12",
      "outcome=done count=3 granite_reason=- class=- duration_ms=9000 peak_mib=1900",
      "outcome=failed count=0 granite_reason=granite_worker_failed class=load_failed duration_ms=90 peak_mib=0",
      "pages=0 items=3 unread=0 local=1",
      "sha256=" + "0123456789abcdef".repeat(4) + " step=granite mode=raise"
    ]
    for (const facts of lines) {
      const { relayed, dropped } = relay(`operation_id=${operation} ${facts}`)
      expect(dropped, facts).toEqual([])
      expect(relayed, facts).toHaveLength(1)
    }
    expect(relay(`operation_id=${operation} class=has.dot`).dropped).toHaveLength(1)
  })

  it("relays the lines of a PDF page read at a reduced size, and refuses a copy fact of another form (SPEC-117 part 3)", () => {
    const lines = [
      "pages=2 smallest_factor=0.552 largest_side_pt=1584",
      "reason=docling_held docling_reason=comparison_office_pdf_raster_limit worker_starts=0 copy=unbuilt",
      "reason=docling_held docling_reason=comparison_office_pdf_raster_limit worker_starts=0 copy=over_limit",
      "reason=docling_held docling_reason=comparison_office_pdf_raster_limit worker_starts=0 copy=over_input"
    ]
    for (const facts of lines) {
      const { relayed, dropped } = relay(`operation_id=${operation} ${facts}`)
      expect(dropped, facts).toEqual([])
      expect(relayed, facts).toHaveLength(1)
    }
    const { relayed } = relay(`operation_id=${operation} pages=1 smallest_factor=0.552 largest_side_pt=1584`)
    expect(relayed[0]!.fields).toMatchObject({ pages: 1, smallest_factor: "0.552", largest_side_pt: 1584 })
    for (const bad of ["copy=other", "copy=", "smallest_factor=1.5", "smallest_factor=-0.5", "largest_side_pt=wide"]) {
      expect(relay(`operation_id=${operation} ${bad}`).dropped, bad).toHaveLength(1)
    }
  })

  it("relays the lines of a picture read at a lower OCR scale and of frames a limit left unread, and refuses another form (SPEC-118 part 3 and 6)", () => {
    const lines = [
      "pictures=1 smallest_scale=2.254 largest_side_px=2048",
      "pictures=3 smallest_scale=2.000 largest_side_px=2000",
      "first_picture=17 pictures=4 reason=frame_limit",
      "first_picture=3 pictures=4 reason=frame_bytes_limit",
      "first_picture=3 pictures=3 reason=frame_time_limit"
    ]
    for (const facts of lines) {
      const { relayed, dropped } = relay(`operation_id=${operation} ${facts}`)
      expect(dropped, facts).toEqual([])
      expect(relayed, facts).toHaveLength(1)
    }
    expect(relay(`operation_id=${operation} ${lines[0]}`).relayed[0]!.fields).toMatchObject({
      pictures: 1, smallest_scale: "2.254", largest_side_px: 2048
    })
    expect(relay(`operation_id=${operation} ${lines[2]}`).relayed[0]!.fields).toMatchObject({
      first_picture: 17, pictures: 4, reason: "frame_limit"
    })
    for (const bad of ["smallest_scale=3.000", "smallest_scale=0.900", "smallest_scale=2.25", "smallest_scale=wide", "largest_side_px=wide"]) {
      expect(relay(`operation_id=${operation} ${bad}`).dropped, bad).toHaveLength(1)
    }
  })

  it("drops a line whole for a value outside its key's form, and counts it", () => {
    for (const [key, form] of Object.entries(vocabulary.keys)) {
      if (key === "operation_id" || key === "operation" || form === "model") continue
      const block = providerSample.get(key) ?? "SOME_BLOCK"
      const { relayed, dropped } = relay(`operation_id=${operation} ${key}=not.a.value!`, [], block)
      expect(relayed, key).toEqual([])
      expect(dropped, key).toEqual([{ dropped_lines: 1, dropped_block: block }])
    }
  })

  it("drops a line with a key that is not listed, counts it, and does not name the key", () => {
    const { relayed, dropped } = relay(`operation_id=${operation} count=3 not_in_the_vocabulary=1`)
    expect(relayed).toEqual([])
    expect(dropped).toEqual([{ dropped_lines: 1, dropped_block: "SOME_BLOCK" }])
    expect(JSON.stringify(dropped)).not.toContain("not_in_the_vocabulary")
  })

  it("relays TEXT_NORMALIZED with the two counters the module emits", () => {
    const { relayed, dropped } = relay(
      `operation_id=${operation} sha256=${"0123456789abcdef".repeat(4)} reader=utf8 raw_bytes=24 body_bytes=24 local_bytes=0 frontmatter_unclosed=0`
    )
    expect(dropped).toEqual([])
    expect(relayed[0]!.fields).toMatchObject({ raw_bytes: 24, frontmatter_unclosed: 0 })
  })

  it("relays the encoding lines of an older text (SPEC-023): the encoding and basis, and the weighing with `-`", () => {
    const sha = `sha256=${"0123456789abcdef".repeat(4)} reader=utf8`
    const normalized = relay(
      `operation_id=${operation} ${sha} raw_bytes=24 body_bytes=24 local_bytes=0 frontmatter_unclosed=0 encoding=windows-1252 basis=letters`
    )
    expect(normalized.dropped).toEqual([])
    expect(normalized.relayed[0]!.fields).toMatchObject({ encoding: "windows-1252", basis: "letters" })
    const weighed = relay(
      `operation_id=${operation} ${sha} words_1251=3 odd_1251=0 words_1252=- odd_1252=- veto_1251=none encoding=windows-1251 basis=letters`
    )
    expect(weighed.dropped).toEqual([])
    expect(weighed.relayed[0]!.fields).toMatchObject({
      words_1251: 3, odd_1251: 0, words_1252: null, odd_1252: null, veto_1251: "none", encoding: "windows-1251", basis: "letters"
    })
    const refused = relay(
      `operation_id=${operation} ${sha} words_1251=12 odd_1251=1 words_1252=14 odd_1252=9 veto_1251=south_slavic`
    )
    expect(refused.dropped).toEqual([])
    expect(refused.relayed[0]!.fields).toMatchObject({ words_1251: 12, odd_1252: 9, veto_1251: "south_slavic" })
    expect(relay(`operation_id=${operation} encoding=koi8-r`).dropped).toHaveLength(1)
  })

  it("accepts the reason of an invalid older-encoding setting", () => {
    expect(vocabulary.reasons).toContain("text_setting_invalid")
    expect(serviceReason("text_setting_invalid")).toBe("text_setting_invalid")
  })
})

describe("the module's failure reasons", () => {
  it("accepts every listed reason and keeps its name", () => {
    expect(vocabulary.reasons.length).toBeGreaterThan(70)
    for (const reason of vocabulary.reasons) expect(serviceReason(reason), reason).toBe(reason)
  })

  it("names the reasons that SPEC-021 added to the host's set", () => {
    for (const reason of [
      "invalid_model_config", "invalid_language", "step_not_supported", "epoch_not_final", "base_unavailable",
      "attempts_exhausted", "model_request_invalid"
    ]) {
      expect(vocabulary.reasons).toContain(reason)
    }
  })

  it("names the four reasons under which a file Docling does not take ends without a note (SPEC-081 amendment 10)", () => {
    for (const reason of ["docling_held", "docling_failed", "docling_timeout", "docling_unavailable"]) {
      expect(vocabulary.reasons).toContain(reason)
      expect(vocabulary.trace_only_reasons).not.toContain(reason)
      expect(serviceReason(reason), reason).toBe(reason)
    }
  })

  it("turns a reason that is not listed into invalid_response, and leaves the trace-only ones out of the set", () => {
    expect(() => serviceReason("a_reason_nobody_listed")).toThrow(PipelineFailure)
    for (const reason of vocabulary.trace_only_reasons) {
      expect(vocabulary.reasons).not.toContain(reason)
      expect(() => serviceReason(reason), reason).toThrow()
    }
  })
})

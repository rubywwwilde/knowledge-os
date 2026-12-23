import { describe, expect, it } from "vitest"
import { readFileSync } from "node:fs"
import { answerWaitMs, searchFields, vectorReasonOf } from "./Search.ts"

describe("the server's wait for a search answer", () => {
  it("holds the local answer, its check and the search before them: 195 seconds", () => {
    expect(answerWaitMs).toBe(195_000)
  })

  it("is the wait the answer call itself passes: the call site, not only the constant, holds 195 seconds", () => {
    const source = readFileSync(new URL("./Search.ts", import.meta.url), "utf8")
    const site = source.slice(source.indexOf('"/v1/answer"'))
    const call = site.slice(0, site.indexOf(".pipe(Effect.result)"))
    expect(call).toContain("}, answerWaitMs)")
    expect(call).not.toMatch(/70_?000/)
  })
})

describe("the search child's lines of SPEC-327 reach the host log whole", () => {
  // The fields the Python code writes: the answer job's start line and the embedder's retry line.
  const lines: ReadonlyArray<[string, ReadonlyArray<[string, string]>]> = [
    ["ANSWER_JOB_CONFIGURED", [["provider", "mac_chat"], ["model", "stub-answer"], ["locality", "local"], ["answer_key", "none"],
      ["transcripts", "False"], ["transcripts_listed", "2"], ["cap_answer", "0.02"], ["cap_day", "1"]]],
    ["MODEL_RETRY_SCHEDULED", [["reason", "model_unreadable"], ["delay_seconds", "300"]]],
    ["QUERY_ANSWERED", [["rerank_withheld", "3"]]], ["GRAPH_READ", [["facts_rerank_withheld", "2"]]]
  ]
  it("admits every field of each line, and refuses a form that is not a count", () => {
    for (const [block, fields] of lines) {
      for (const [key, value] of fields) expect(typeof searchFields(key, value, block), `${block} ${key}`).not.toBe("symbol")
    }
    expect(typeof searchFields("transcripts_listed", "two", "ANSWER_JOB_CONFIGURED")).toBe("symbol")
    expect(typeof searchFields("delay_seconds", "-1", "MODEL_RETRY_SCHEDULED")).toBe("symbol")
    expect(typeof searchFields("rerank_withheld", "some", "QUERY_ANSWERED")).toBe("symbol")
  })

  it("passes on why the meaning index failed only as a code", () => {
    expect(vectorReasonOf("model_unreadable")).toBe("model_unreadable")
    expect(vectorReasonOf(undefined)).toBeNull()
    expect(vectorReasonOf("The file /Users/x/model.bin could not be read")).toBeNull()
    expect(vectorReasonOf("x".repeat(41))).toBeNull()
  })
})

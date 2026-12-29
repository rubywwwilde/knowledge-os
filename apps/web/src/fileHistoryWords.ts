import { Schema } from "effect"
import { modifiedTime } from "./files.ts"
import { reasonWords } from "./graphRunWords.ts"

/** One stage of a file's history as the server sends it; `at` is the day a graph run read the note. */
export const Stage = Schema.Struct({
  state: Schema.String, reason: Schema.optionalKey(Schema.String), at: Schema.optionalKey(Schema.String)
})

// The words for the index and graph rows of a file's history, chosen by state and reason together. A pair without words
// (the protected profile's rows) gets none, so the page draws it as the bare code, as before.
const receipt = "Not known: the pipeline gives no receipt for this file."
const vectors: Record<string, string> = {
  vectors_pending: "some passages are not prepared", vectors_not_configured: "it is not set up",
  vectors_unavailable: "its model does not answer", vectors_failed: "its model failed"
}
const index: Record<string, string> = {
  "unknown:receipt_unavailable": receipt, "no_note": "No note to index.",
  "unknown:search_unavailable": "Not known: the search gives no answer.",
  "ready": "In the index, for words and for meaning.",
  "waiting:retry": "The last sending to the index failed; it is tried again.",
  "waiting:earlier_note": "The index holds another note of this file, not the present one.",
  "waiting": "Not in the index yet."
}
const left: Record<string, string> = {
  transcripts_not_allowed: "no consent for recordings", attempts_exhausted: "three attempts had failed",
  reader_not_supported: "its format is not supported", source_content_mismatch: "it does not match the original",
  not_enriched: "it had no description", not_watched: "the file was not in a watched folder"
}
const graph: Record<string, string> = {
  "off:graph_not_set_up": "The graph is not set up.", "unknown:receipt_unavailable": receipt, "no_note": "No note for the graph to read.",
  "unknown:store_unreadable": "Not known: the graph's store cannot be read.",
  "started": "A graph run began with this note; no end is recorded.",
  "waiting:note_changed": "The graph was made from another note of this file; no finished run has read the present one.",
  "waiting": "No graph run has read this note."
}

export const stageWords = (key: string, stage: { state: string; reason?: string | undefined; at?: string | undefined }): string | undefined => {
  const pair = stage.reason ? `${stage.state}:${stage.reason}` : stage.state
  if (key === "index") {
    if (stage.state === "words_only" && stage.reason && vectors[stage.reason])
      return `In the index for words. For meaning: ${vectors[stage.reason]}.`
    return stage.state === "failed" ? "The index refused the present note." : index[pair]
  }
  if (key !== "graph") return undefined
  if (stage.state === "processed") return "Read into the graph" + (stage.at ? ` on ${modifiedTime(stage.at)}.` : ".")
  if (stage.state === "failed") return `Not read into the graph: ${reasonWords(stage.reason ?? "unknown")}.`
  if (stage.state === "skipped" && stage.reason && left[stage.reason]) return `The last run left it out: ${left[stage.reason]}.`
  return graph[pair]
}

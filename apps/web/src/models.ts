// The read-only Models page's reading of `GET /configuration/models` and the words it says (SPEC-092): for each stage of
// processing, the model, the provider, where it runs and which material may leave the machine under which rule. The server sends
// only codes, counts, names and times; the words are fixed here, and a code this table doesn't know is shown as the code itself.
// The page changes nothing and holds no secret: the server's answer carries no key, path or URL.
import { Option, Schema } from "effect"
import { api, workspace } from "./workspace.ts"

// ---- The answer ---------------------------------------------------------------------------------

const Codes = Schema.Array(Schema.String)
const Job = Schema.Struct({
  job: Schema.String,
  state: Schema.NullOr(Schema.String),
  reason: Schema.NullOr(Schema.String),
  inUse: Schema.Boolean,
  provider: Schema.NullOr(Schema.String),
  model: Schema.NullOr(Schema.String),
  locality: Schema.NullOr(Schema.String),
  protocol: Schema.NullOr(Schema.String),
  order: Schema.NullOr(Codes),
  key: Schema.NullOr(Schema.Struct({ source: Schema.String, state: Schema.String })),
  egress: Schema.NullOr(Schema.String),
  listed: Schema.NullOr(Schema.Int),
  material: Codes,
  rules: Schema.Array(Schema.Int)
})
const Rule = Schema.Struct({
  to: Schema.String,
  layers: Codes,
  material: Codes,
  models: Schema.NullOr(Codes),
  sources: Schema.String,
  listed: Schema.NullOr(Schema.Int),
  recorded: Schema.NullOr(Schema.String)
})
const code = Schema.String.check(Schema.isPattern(/^[a-z][a-z0-9_]{0,47}$/))
const time = Schema.String.check(Schema.isPattern(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/))
const count = Schema.Int.check(Schema.isGreaterThanOrEqualTo(0))
const reason = Schema.NullOr(code)
const incident = Schema.NullOr(Schema.Struct({ reason: code, at: time }))
const service = { state: code, phase: reason, reason, latestError: incident }
const supervisor = { ...service, starts: Schema.NullOr(count) }
const group = Schema.Struct({
  stage: code, count, attempts: count, state: code, reason: code,
  oldestWaitMs: Schema.NullOr(count), retryInMs: Schema.NullOr(count)
})
const WorkspaceHealth = Schema.Struct({
  operationId: Schema.String.check(Schema.isPattern(/^[0-9a-f-]{36}$/)),
  workspace: Schema.String.check(Schema.isPattern(/^[a-z0-9-]{1,32}$/)),
  observedAt: time, completeness: code, reason, latestError: incident, errorReason: reason,
  services: Schema.Struct({
    pipeline: Schema.Struct(supervisor),
    search: Schema.Struct({ ...supervisor, activeRequests: Schema.NullOr(count), vectors: Schema.NullOr(Schema.Struct({
      state: code, pending: count, retryInMs: Schema.NullOr(count)
    })) }),
    graph: Schema.Struct(service)
  }),
  attemptLimit: Schema.NullOr(count),
  queues: Schema.Array(Schema.Struct({
    stage: code, count: Schema.NullOr(count), oldestWaitMs: Schema.NullOr(count), reason,
    groups: Schema.Array(group).check(Schema.isMaxLength(128))
  })).check(Schema.isMaxLength(16)),
  storage: Schema.Array(Schema.Struct({ role: code, freeBytes: Schema.NullOr(count), reason })).check(Schema.isMaxLength(16)),
  backup: Schema.Struct({
    source: code, capturedAt: Schema.NullOr(time), verifiedAt: Schema.NullOr(time), ageMs: Schema.NullOr(count),
    freshness: code, freshnessReason: reason, restorability: code, restoreReason: reason, reason
  }),
  models: Schema.Struct({
    freshness: code, reason, checkedAt: Schema.NullOr(time),
    roles: Schema.Array(Schema.Struct({
      role: code, configured: Schema.Boolean, model: Schema.NullOr(Schema.String.check(Schema.isPattern(/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/))),
      reason, version: Schema.NullOr(Schema.String.check(Schema.isPattern(/^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/))), versionReason: reason
    })).check(Schema.isMaxLength(64))
  })
})
export type Health = typeof WorkspaceHealth.Type
export function readHealth(answer: Models): Health | undefined {
  const result = Schema.decodeUnknownOption(WorkspaceHealth, { onExcessProperty: "error" })(answer.health)
  if (Option.isSome(result) && result.value.workspace === workspace.id && result.value.operationId === answer.operationId) return result.value
  return undefined
}

export const ModelsAnswer = Schema.Struct({
  health: Schema.optionalKey(Schema.Unknown),
  operationId: Schema.String,
  state: Schema.String,
  reason: Schema.optionalKey(Schema.String),
  checkedAt: Schema.NullOr(Schema.String),
  file: Schema.Struct({
    origin: Schema.NullOr(Schema.String),
    sha256: Schema.NullOr(Schema.String),
    changedSinceCheck: Schema.NullOr(Schema.Boolean)
  }),
  layer: Schema.NullOr(Schema.String),
  routes: Schema.NullOr(Schema.Struct({ text: Schema.String, media: Schema.String })),
  nothingLeaves: Schema.NullOr(Schema.Boolean),
  stages: Schema.Array(Schema.Struct({ stage: Schema.String, jobs: Schema.Array(Job) })),
  rules: Schema.Array(Rule)
})

export type Models = typeof ModelsAnswer["Type"]
export type ModelsJob = Models["stages"][number]["jobs"][number]
export type ModelsRule = Models["rules"][number]

export const readModels = (body: unknown): Option.Option<Models> => Schema.decodeUnknownOption(ModelsAnswer)(body)

export type Outcome =
  | { readonly kind: "answer"; readonly answer: Models }
  | { readonly kind: "failed" }
  | { readonly kind: "silent" }

export const modelsPath = "/configuration/models"

export const fetchModels = async (
  cancel: AbortSignal,
  fetcher: (input: string, init: RequestInit) => Promise<Response> = (input, init) => fetch(api(input), init),
  limit = 15_000
): Promise<Outcome> => {
  try {
    const response = await fetcher(modelsPath, { signal: AbortSignal.any([cancel, AbortSignal.timeout(limit)]) })
    let body: unknown
    try {
      body = await response.json()
    } catch {
      return { kind: "failed" }
    }
    if (response.status !== 200) return { kind: "failed" }
    const answer = readModels(body)
    return Option.isSome(answer) ? { kind: "answer", answer: answer.value } : { kind: "failed" }
  } catch {
    return { kind: "silent" }
  }
}

// ---- The words ----------------------------------------------------------------------------------

/** A code's words, or the code itself when the table has none. */
export const wordsOf = (table: Readonly<Record<string, string>>, code: string): string => table[code] ?? code

export const stateWords: Readonly<Record<string, string>> = {
  configured: "Configured",
  not_configured: "Not set",
  off: "Turned off"
}

export const reasonWords: Readonly<Record<string, string>> = {
  model_not_configured: "no model is set",
  job_retired: "retired: the earlier Enrich was removed",
  off: "turned off"
}

export const stageWords: Readonly<Record<string, string>> = {
  page_reading: "Reading pages and pictures",
  speech_recognition: "Speech recognition",
  enrich: "Enrich (the note's description)",
  graph: "Graph extraction",
  search: "Search",
  answer: "Answers",
  other: "Other jobs"
}

export const localityWords: Readonly<Record<string, string>> = {
  cloud: "in the cloud",
  local: "on this machine",
  undeclared: "in the cloud (locality not declared)"
}

export const egressWords: Readonly<Record<string, string>> = {
  local: "Stays on this machine",
  unrestricted: "No egress rule: the instance is set from the environment",
  none: "No rule lets it leave: the job will not send",
  all: "A rule lets it leave",
  listed: "A rule lets listed sources leave"
}

export const materialWords: Readonly<Record<string, string>> = {
  pages: "pages",
  text: "text",
  transcripts: "transcripts",
  queries: "queries"
}

export const keyWords: Readonly<Record<string, string>> = {
  found: "found",
  missing: "missing",
  deferred: "checked at start",
  unsafe: "unsafe",
  none: "none"
}

export const keySourceWords: Readonly<Record<string, string>> = {
  env: "the environment",
  file: "a file",
  keychain: "the keychain"
}

export const layerWords: Readonly<Record<string, string>> = {
  owner: "owner (your own data)",
  synthetic: "synthetic (invented data)",
  customer: "customer"
}

export const failureWords: Readonly<Record<string, string>> = {
  invalid_model_config: "invalid_model_config",
  model_config_check_failed: "model_config_check_failed"
}

export const serverSilent = "The server didn't answer"
export const notChecked = "The pipeline has not started yet."
export const disabledWords = "The pipeline is turned off on this server."
export const nothingLeaves = "Nothing leaves this machine."
export const changedWords = "The models file changed after this start. The pipeline uses it as shown here until it restarts."
export const refusedWords = (code: string): string =>
  `The models file was refused at the last start (${wordsOf(failureWords, code)}). Run \`memory-os config check\` for the reason.`

export const layerLine = (layer: string | null): string | undefined =>
  layer === null ? undefined : `The instance's layer: ${wordsOf(layerWords, layer)}`

export const readLine = (checkedAt: string | null, format: (iso: string) => string = (iso) => new Date(iso).toLocaleString()): string | undefined =>
  checkedAt === null ? undefined : `Read from the models file at the pipeline's start, ${format(checkedAt)}.`

// ---- What each stage and job says --------------------------------------------------------------

/** The lines of the page's head, for a state that was read. */
export const headLines = (answer: Models, format?: (iso: string) => string): ReadonlyArray<string> => {
  const lines: Array<string> = []
  const layer = layerLine(answer.layer)
  if (layer !== undefined) lines.push(layer)
  const read = readLine(answer.checkedAt, format)
  if (read !== undefined) lines.push(read)
  if (answer.file.changedSinceCheck === true) lines.push(changedWords)
  if (answer.nothingLeaves === true) lines.push(nothingLeaves)
  return lines
}

/** The sentence a state other than `read` says, or undefined for `read`. */
export const stateSentence = (answer: Models): string | undefined => {
  switch (answer.state) {
    case "read": return undefined
    case "not_checked": return notChecked
    case "check_failed": return refusedWords(answer.reason ?? "invalid_model_config")
    case "disabled": return disabledWords
    default: return answer.state
  }
}

export const ruleLine = (rule: ModelsRule): string => {
  const sources = rule.sources === "all" ? "sources all" : `sources: ${rule.listed ?? 0} listed`
  const material = rule.material.map((code) => wordsOf(materialWords, code)).join(", ")
  const line = `rule: layers ${rule.layers.join(", ")}, material ${material}, ${sources}`
  return rule.recorded === null ? line : `${line} · recorded ${rule.recorded}`
}

export interface JobView {
  readonly name: string
  /** The headline: "<model> · <provider> · in the cloud", or "Not set". */
  readonly head: string
  readonly lines: ReadonlyArray<string>
  /** Greyed: the job is not in use now. */
  readonly muted: boolean
}

export const jobView = (job: ModelsJob, answer: Models): JobView => {
  const muted = !job.inUse
  if (job.state !== "configured") {
    const why = job.reason ?? (job.state === "off" ? "off" : "model_not_configured")
    return { name: job.job, head: "Not set", lines: [wordsOf(reasonWords, why)], muted: true }
  }
  const where = wordsOf(localityWords, job.locality ?? "cloud")
  const head = [job.model, job.provider, where].filter((part) => part !== null).join(" · ")
  const lines: Array<string> = []
  if (job.order !== null && job.order.length > 0) lines.push(`providers in order: ${job.order.join(", ")}`)
  if (job.locality !== "local" && job.egress !== "local" && job.material.length > 0 && job.provider !== null) {
    const layer = answer.layer ?? "the instance's layer"
    lines.push(`May leave: ${job.material.map((code) => wordsOf(materialWords, code)).join(", ")} of layer ${layer} to ${job.provider}`)
    for (const position of job.rules) {
      const rule = answer.rules[position]
      if (rule !== undefined) lines.push(ruleLine(rule))
    }
  }
  if (job.egress === "local" || job.egress === "unrestricted" || job.egress === "none") lines.push(wordsOf(egressWords, job.egress))
  if (job.key !== null && job.key.source !== "none") {
    lines.push(`key from ${wordsOf(keySourceWords, job.key.source)}: ${wordsOf(keyWords, job.key.state)}`)
  }
  if (muted) lines.push("not used now")
  return { name: job.job, head, lines, muted }
}

const isSet = (job: ModelsJob): boolean => job.state === "configured"

/** A line for the stage as a whole: what an unset stage means, or where nothing is set. */
export const stageNote = (stage: Models["stages"][number]): string | undefined => {
  if (stage.stage === "search" && !stage.jobs.some(isSet)) return "Not set: search answers by words only"
  if (stage.stage === "graph" && !stage.jobs.some(isSet)) return "Not set: the Graph button is unavailable"
  return undefined
}

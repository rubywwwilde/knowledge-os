// The read-only Models page's reading of `GET /configuration/models` and the words it says (SPEC-092): for each stage of
// processing, the model, the provider, where it runs and which material may leave the machine under which rule. The server sends
// only codes, counts, names and times; the words are fixed here, and a code this table doesn't know is shown as the code itself.
// The page changes nothing and holds no secret: the server's answer carries no key and no URL. A path or a name is in it only as the
// place where the pipeline waits for a key that is not there.
import { Option, Schema } from "effect"
import { browserFetch } from "./replica.ts"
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
import { WorkspaceHealth } from "./healthSchema.ts"
export type Health = typeof WorkspaceHealth.Type
export function readHealth(answer: Models): Health | undefined {
  const result = Schema.decodeUnknownOption(WorkspaceHealth, { onExcessProperty: "error" })(answer.health)
  if (Option.isSome(result) && result.value.workspace === workspace.id && result.value.operationId === answer.operationId) return result.value
  return undefined
}

const WaitingKey = Schema.Struct({
  provider: Schema.String,
  reason: Schema.String,
  jobs: Codes,
  place: Schema.Union([
    Schema.Struct({ source: Schema.Literal("file"), path: Schema.String, name: Schema.String }),
    Schema.Struct({ source: Schema.Literal("keychain"), service: Schema.String, account: Schema.String }),
    Schema.Struct({ source: Schema.Literal("env"), name: Schema.String })
  ])
})

export const ModelsAnswer = Schema.Struct({
  health: Schema.optionalKey(Schema.Unknown),
  operationId: Schema.String,
  state: Schema.String,
  reason: Schema.optionalKey(Schema.String),
  refusals: Schema.optionalKey(Schema.Array(Schema.Struct({ reason: Schema.String, provider: Schema.NullOr(Schema.String) }))),
  checkedAt: Schema.NullOr(Schema.String),
  file: Schema.Struct({
    origin: Schema.NullOr(Schema.String),
    sha256: Schema.NullOr(Schema.String),
    changedSinceCheck: Schema.NullOr(Schema.Boolean)
  }),
  layer: Schema.NullOr(Schema.String),
  routes: Schema.NullOr(Schema.Struct({ text: Schema.String, media: Schema.String })),
  nothingLeaves: Schema.NullOr(Schema.Boolean),
  localOnly: Schema.optionalKey(Schema.Boolean),
  stages: Schema.Array(Schema.Struct({ stage: Schema.String, jobs: Schema.Array(Job) })),
  rules: Schema.Array(Rule),
  waitingKeys: Schema.optionalKey(Schema.Array(WaitingKey))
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
  fetcher: (input: string, init: RequestInit) => Promise<Response> = (input, init) => browserFetch(api(input), init),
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
  waiting: "not used now",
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
export const cloudForbidden = "Cloud models: forbidden on this instance"
export const changedWords = "The models file changed after this start. The pipeline uses it as shown here until it restarts."
export const refusedWords = (code: string): string =>
  `The models file was refused at the last start (${wordsOf(failureWords, code)}). Run \`memory-os config check\` for the reason.`

/** The codes that refuse a provider because it is not on this computer (SPEC-327 B1). */
const cloudRefusals: ReadonlySet<string> = new Set(["cloud_forbidden", "customer_layer_cloud"])

/** Why the models file was refused: the cloud providers by name, then any other reason by its code; the reason of the start when the
 * pipeline gave none. */
export const refusalSentence = (reason: string, refusals: Models["refusals"]): string => {
  if (refusals === undefined || refusals.length === 0) return refusedWords(reason)
  const once = (items: ReadonlyArray<string>) => [...new Set(items)]
  const cloud = refusals.filter((item) => cloudRefusals.has(item.reason))
  const others = once(refusals.filter((item) => !cloudRefusals.has(item.reason))
    .map((item) => item.provider === null ? item.reason : `${item.reason}, ${item.provider}`))
  const named = once(cloud.flatMap((item) => item.provider === null ? [] : [item.provider]))
  return [
    ...(cloud.length === 0 ? [] : ["The models file was refused at the last start: this server allows only models on this computer, and the file names " +
      `a cloud provider${named.length === 0 ? "" : ` (${named.join(", ")})`}. Remove it from the file and give its jobs a local model.`]),
    ...(others.length === 0 ? [] : [refusedWords(others.join("; "))])
  ].join(" ")
}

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
  if (answer.localOnly === true) lines.push(cloudForbidden)
  if (answer.nothingLeaves === true) lines.push(nothingLeaves)
  return lines
}

const placeWords = (place: (typeof WaitingKey.Type)["place"]): string => {
  switch (place.source) {
    case "file": return `the file ${place.path}, under the name ${place.name}`
    case "keychain": return `the Keychain entry ${place.service}, account ${place.account}`
    case "env": return `the variable ${place.name}`
  }
}

// Said wherever such a key stops something, in these words (`operationsWords.ts`, `graphRunWords.ts`, the server's `EnrichAgain.ts`): the
// pipeline does not tell which of the conditions fails.
const unusableKeyFile = "The key's file is not used: it must be an ordinary file, not a link, that belongs to you and that only you can read (chmod 600)."

/** How the jobs go on once the key is there. A graph run starts at a press or at its own interval, and a file that has its description by
 * then is not read again by itself. `edited`: the models file is another one since the start, and the pipeline takes no key before the
 * next. The graph and search look for theirs at each run, by the file as it is then. */
const goOn = (jobs: ReadonlyArray<string>, edited: boolean): string => {
  const others = jobs.filter((job) => !job.startsWith("extract_graph"))
  const changed = edited && others.some((job) => !["embed", "rerank", "answer"].includes(job))
  const restart = "After that start the app again, because the models file changed after it started."
  if (others.length === 0) return "Start the graph again after that."
  return (changed ? `${restart} They then go on by themselves` : "They go on by themselves within a minute after that") +
    (others.length < jobs.length ? ", but not the graph: start it again yourself." : ".") +
    (jobs.includes("read_pages") ? " Files already described keep their unread pictures until Retry now." : "")
}

// A file that ended with the refused key, or was read in part before the refusal, is not started again by itself in every case.
const triedFiles = (jobs: ReadonlyArray<string>): string =>
  jobs.every((job) => job.startsWith("extract_graph")) ? "" : " Files already tried with a refused key may wait for Retry now."

const waitingLine = (key: typeof WaitingKey.Type, changed: boolean): string => {
  const place = placeWords(key.place)
  const [start, end] = ((): readonly [string, string] => {
    switch (key.reason) {
      case "models_file_changed":
        return ["not used, because the models file changed after the app started.", "Start the app again: they then go by the file as it is now."]
      case "key_unreadable":
        return [`${place}, is there, but the app may not read it.`, "Unlock the Keychain or let /usr/bin/security read the entry, then start the app again."]
      case "key_refused":
        return [`the provider did not accept it. It is in ${place}.`, (key.place.source === "file"
          ? `Put the right key there. ${goOn(key.jobs, changed)}`
          : "Put the right key there, then start the app again.") + triedFiles(key.jobs) +
          (key.place.source === "file" && !changed ? " If this key is right by now, start the app again." : "")]
      default:
        return [key.reason === "key_file_unsafe" ? `it is in ${place}. ${unusableKeyFile}` : `not there. It is expected in ${place}.`,
          key.place.source === "env" ? "Set it for the app, then start the app again." : goOn(key.jobs, changed)]
    }
  })()
  return `Key of ${key.provider}: ${start} Jobs that wait: ${key.jobs.join(", ")}. ${end}`
}

/** For each key that is waited for: where it is expected, the jobs that wait and how they go on. Nothing when no key is missing. */
export const waitingLines = (answer: Models): ReadonlyArray<string> => {
  const keys = answer.waitingKeys ?? []
  if (keys.length === 0) return []
  return ["Some jobs wait for a key. Everything that needs no key goes on: notes, new files and search by words.", ...keys.map((key) => waitingLine(key, answer.file.changedSinceCheck === true))]
}

/** The sentence a state other than `read` says, or undefined for `read`. */
export const stateSentence = (answer: Models): string | undefined => {
  switch (answer.state) {
    case "read": return undefined
    case "not_checked": return notChecked
    case "check_failed": return refusalSentence(answer.reason ?? "invalid_model_config", answer.refusals)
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

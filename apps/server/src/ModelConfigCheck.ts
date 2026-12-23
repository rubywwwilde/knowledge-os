import { Option, Predicate, Schema } from "effect"

/**
 * What the host learns from the pipeline's `config check --json --defer-env-keys` step (SPEC-064): the model names the
 * relay may show, whether a page or text job is configured (the queue's document limit) and the names of the
 * environment variables `serve` must receive. The host never parses the models file and never resolves a key; the
 * pipeline's answer is the only source. Fields the host does not use are ignored.
 */

/** The most stdout a check may print before the host stops reading and calls the step failed. */
export const checkOutputLimit = 256 * 1024

/** A model name, in the form the pipeline accepts and the relay shows. */
export const modelNamePattern = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/
/** An environment variable name. */
export const variableNamePattern = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/

const ModelName = Schema.String.check(Schema.isPattern(modelNamePattern))
const VariableName = Schema.String.check(Schema.isPattern(variableNamePattern))

const ModelConfigCheckBody = Schema.Struct({
  version: Schema.Literal(1),
  valid: Schema.Literal(true),
  models_configured: Schema.Boolean,
  models: Schema.Array(ModelName).check(Schema.isMaxLength(32)),
  env_names: Schema.Array(VariableName).check(Schema.isMaxLength(32)),
  // Read apart (`decodeRow`, row by row): a `jobs` that is not a list, or a row that does not fit, never refuses a check.
  jobs: Schema.optionalKey(Schema.Unknown),
  // The instance's layer, a code; read apart like `jobs` (SPEC-089, Amendment 1).
  layer: Schema.optionalKey(Schema.Unknown)
})

/** A code of the models check: a lower-case word with digits and underscores. */
const Code = Schema.String.check(Schema.isPattern(/^[a-z][a-z0-9_]{0,39}$/))
const MaybeCode = Schema.optionalKey(Schema.NullOr(Code))

/**
 * The row of the graph module's job in the check's `jobs` (SPEC-069, amendment 32): what the button's availability rests
 * on. Each field is a code; any other field of the row is ignored.
 */
const ExtractGraphRow = Schema.Struct({
  job: Schema.Literal("extract_graph"),
  // Decode separately so an invalid locality closes only the schedule.
  locality: Schema.optionalKey(Schema.Unknown),
  state: MaybeCode,
  reason: MaybeCode,
  key_source: MaybeCode,
  key: MaybeCode,
  egress: MaybeCode
})
const decodeRow = Schema.decodeUnknownOption(ExtractGraphRow)

/** The row of the Harness job (SPEC-089, Amendment 1): the same codes. `app_spend_cap` is read apart, so it never depends on them. */
const HarnessRow = Schema.Struct({ ...ExtractGraphRow.fields, job: Schema.Literal("extract_graph_harness") })
const decodeHarnessRow = Schema.decodeUnknownOption(HarnessRow)
const decodeCode = Schema.decodeUnknownOption(Code)

export interface ExtractGraphJob {
  readonly locality?: "local" | "cloud" | "undeclared" | undefined
  readonly state?: string | undefined
  readonly reason?: string | undefined
  readonly keySource?: string | undefined
  readonly key?: string | undefined
  readonly egress?: string | undefined
  /** The check's top-level `layer`, a code. */
  readonly layer?: string | undefined
  /** The `extract_graph_harness` row; undefined when the check has none. */
  readonly harness?: HarnessJob | undefined
}

/** The `extract_graph_harness` row. */
export interface HarnessJob {
  /** The row holds an `app_spend_cap` that is not null: the file chose the Harness route for the button. */
  readonly chosen: boolean
  /** The cap, when it is a finite number; undefined when absent or not a number (then `chosen` may still be true). */
  readonly appSpendCap?: number | undefined
  /** The row's codes decoded. */
  readonly decoded: boolean
  readonly state?: string | undefined
  readonly reason?: string | undefined
  readonly keySource?: string | undefined
  readonly key?: string | undefined
  readonly egress?: string | undefined
}

/**
 * What the Models page shows (SPEC-092): the check's answer decoded field by field, each field kept only if it fits its form.
 * Nothing here is a key, a variable name, a path, a base URL or a request field other than `provider.order`.
 */
export type CheckedKey = { readonly source: "env" | "file" | "keychain" | "none"; readonly state: "found" | "missing" | "deferred" | "unsafe" | "none" }

export interface CheckedJob {
  readonly job: string
  readonly state: string | null
  readonly reason: string | null
  readonly provider: string | null
  readonly model: string | null
  readonly locality: "local" | "cloud" | "undeclared" | null
  readonly protocol: string | null
  readonly order: ReadonlyArray<string> | null
  readonly key: CheckedKey | null
  readonly egress: "all" | "listed" | "local" | "none" | "unrestricted" | null
  readonly listed: number | null
  readonly material: ReadonlyArray<string>
  readonly rules: ReadonlyArray<number>
}

export interface CheckedRule {
  readonly to: string
  readonly layers: ReadonlyArray<string>
  readonly material: ReadonlyArray<string>
  readonly models: ReadonlyArray<string> | null
  readonly sources: "all" | "listed"
  readonly listed: number | null
  readonly recorded: string | null
}

export interface CheckedRoutes {
  readonly text: "harness" | "none"
  readonly media: "harness" | "none"
}

/**
 * What the check's `harness_generate` row says of the agents' "Enrich again" tool (SPEC-114, S3): whether the workspace's models
 * file turns it on, and the day's limit in USD for runs no person asked for (null when off). It is read from the row whatever the
 * job's state, as `app_spend_cap` is, and is off when the row is absent or its fields do not fit.
 */
export interface McpEnrichAgainSetting {
  readonly enabled: boolean
  readonly limitUsd: number | null
}

/** The limit when the file turns the tool on and gives none (SPEC-114, S3). */
export const defaultMcpSpendPerDay = 2

export interface ModelsCheck {
  readonly origin: "file" | "env" | "built_in" | null
  readonly sha256: string | null
  readonly layer: "synthetic" | "owner" | "customer" | null
  readonly routes: CheckedRoutes | null
  readonly nothingLeaves: boolean | null
  /** SPEC-327 B1: `KOS_LOCAL_MODELS_ONLY=1` was in force at the check. */
  readonly localOnly: boolean
  readonly jobs: ReadonlyArray<CheckedJob>
  readonly leaves: ReadonlyArray<CheckedRule>
  /** The `extract_graph_harness` row holds an `app_spend_cap` that is not null: the rule the graph button follows. Not in any answer. */
  readonly graphHarnessChosen: boolean
  /** The agents' "Enrich again" setting from the `harness_generate` row (SPEC-114). Not in any answer of the Models page. */
  readonly mcpEnrichAgain: McpEnrichAgainSetting
}

export interface ModelConfigCheck {
  readonly modelsConfigured: boolean
  readonly models: ReadonlySet<string>
  readonly envNames: ReadonlyArray<string>
  /** The `extract_graph` row of the check's `jobs`; undefined when the check has none or it does not decode. */
  readonly extractGraph: ExtractGraphJob | undefined
  /** Every row, `leaves`, `routes`, `origin` and `config_sha256`, for the Models page (SPEC-092). */
  readonly page: ModelsCheck
}

const decode = Schema.decodeUnknownOption(ModelConfigCheckBody)

// Names the host never passes on at a check's word (an answer that lists one is refused): the base of every step, the host's own
// settings and the pipeline's (the pipeline refuses them in a key reference; the host does not rely on that).
const reservedName = /^(?:MEMORY_OS_|KOS_|UV_|HF_|PYTHON|SEARCH_)|^(?:PATH|HOME|USER|LOGNAME|TMPDIR|LANG|LC_[A-Z]+)$/

/**
 * The check's stdout as the host uses it, or undefined for anything that is not the one valid JSON object of the
 * specified shape: oversized, malformed, another version, or `valid` false (a refusal has exit status 2 and is read
 * from the exit, not from here).
 */
export function decodeModelConfigCheck(stdout: string): ModelConfigCheck | undefined {
  if (Buffer.byteLength(stdout, "utf8") > checkOutputLimit) return undefined
  let parsed: unknown
  try {
    parsed = JSON.parse(stdout)
  } catch {
    return undefined
  }
  const body = decode(parsed)
  if (Option.isNone(body)) return undefined
  // A reserved name in the list is a fault of the check, not something to pass on or to skip quietly.
  if (body.value.env_names.some((name) => reservedName.test(name))) return undefined
  const jobs: ReadonlyArray<unknown> = Array.isArray(body.value.jobs) ? body.value.jobs : []
  const row = jobs.map((each) => decodeRow(each)).find(Option.isSome)
  const layer = decodeCode(body.value.layer)
  const harnessRaw = jobs.find((each) => Predicate.isObject(each) && each["job"] === "extract_graph_harness")
  let harness: HarnessJob | undefined
  if (Predicate.isObject(harnessRaw)) {
    const cap = harnessRaw["app_spend_cap"]
    const codes = decodeHarnessRow(harnessRaw)
    harness = {
      chosen: cap !== undefined && cap !== null,
      appSpendCap: Predicate.isNumber(cap) && Number.isFinite(cap) ? cap : undefined,
      decoded: Option.isSome(codes),
      ...(Option.isSome(codes) ? {
        state: codes.value.state ?? undefined,
        reason: codes.value.reason ?? undefined,
        keySource: codes.value.key_source ?? undefined,
        key: codes.value.key ?? undefined,
        egress: codes.value.egress ?? undefined
      } : {})
    }
  }
  return {
    page: decodePage(parsed),
    modelsConfigured: body.value.models_configured,
    models: new Set(body.value.models),
    envNames: [...new Set(body.value.env_names)],
    extractGraph: row === undefined ? undefined : {
      // A valid local provider in this check must be on loopback, without a forward.
      // Conflicting job selections cannot establish a local route.
      locality: jobs.filter(j => Predicate.isObject(j) && j["job"] === "extract_graph").length === 1 &&
          jobs.filter(j => Predicate.isObject(j) && j["job"] === "extract_graph_harness").length <= 1
        ? oneOf(row.value.locality, ["local", "cloud", "undeclared"] as const) ?? undefined : undefined,
      state: row.value.state ?? undefined,
      reason: row.value.reason ?? undefined,
      keySource: row.value.key_source ?? undefined,
      key: row.value.key ?? undefined,
      egress: row.value.egress ?? undefined,
      layer: Option.isSome(layer) ? layer.value : undefined,
      harness
    }
  }
}

// ---- the Models page's reading of the check (SPEC-092) ----------------------------------------------------------------

const namePattern = /^[a-z][a-z0-9_]{0,29}$/
const codePattern = /^[a-z][a-z0-9_]{0,39}$/
const orderPattern = /^[A-Za-z0-9][A-Za-z0-9._/-]{0,63}$/
const datePattern = /^\d{4}-\d{2}-\d{2}$/
const hexPattern = /^[0-9a-f]{64}$/

const text = (value: unknown, pattern: RegExp): string | null =>
  typeof value === "string" && pattern.test(value) ? value : null
const oneOf = <T extends string>(value: unknown, allowed: ReadonlyArray<T>): T | null =>
  typeof value === "string" && (allowed as ReadonlyArray<string>).includes(value) ? value as T : null
const count = (value: unknown): number | null =>
  typeof value === "number" && Number.isInteger(value) && value >= 0 && value <= 1_000_000 ? value : null
const list = <T>(value: unknown, each: (item: unknown) => T | null, max: number): ReadonlyArray<T> =>
  Array.isArray(value) ? value.slice(0, max).map(each).filter((item): item is T => item !== null) : []

/** Why the pipeline refused the models file: a reason's code and the provider it names (SPEC-327 B1). */
export interface ConfigRefusal {
  readonly reason: string
  readonly provider: string | null
}

/** The reasons in a refused check's answer, at most 16; anything that is not a code is dropped, as is an answer that is no JSON object. */
export function decodeRefusals(stdout: string): ReadonlyArray<ConfigRefusal> {
  let parsed: unknown
  try {
    parsed = JSON.parse(stdout)
  } catch {
    return []
  }
  return list(Predicate.isObject(parsed) ? parsed["errors"] : undefined, (item) => {
    const reason = Predicate.isObject(item) ? text(item["reason"], codePattern) : null
    return reason === null || !Predicate.isObject(item) ? null : { reason, provider: text(item["provider"], namePattern) }
  }, 16)
}

function decodeJob(raw: unknown): CheckedJob | undefined {
  if (!Predicate.isObject(raw)) return undefined
  const job = text(raw["job"], namePattern)
  if (job === null) return undefined
  const source = oneOf(raw["key_source"], ["env", "file", "keychain", "none"] as const)
  const state = oneOf(raw["key"], ["found", "missing", "deferred", "unsafe", "none"] as const)
  const request = raw["request"]
  const provider = Predicate.isObject(request) ? request["provider"] : undefined
  const order = Predicate.isObject(provider) && Array.isArray(provider["order"])
    ? list(provider["order"], (item) => text(item, orderPattern), 16) : null
  const model = raw["model"]
  return {
    job,
    state: text(raw["state"], codePattern),
    reason: text(raw["reason"], codePattern),
    provider: text(raw["provider"], namePattern),
    model: typeof model === "string" && modelNamePattern.test(model) ? model : null,
    locality: oneOf(raw["locality"], ["local", "cloud", "undeclared"] as const),
    protocol: text(raw["protocol"], codePattern),
    order: order !== null && order.length > 0 ? order : null,
    key: source !== null && state !== null ? { source, state } : null,
    egress: oneOf(raw["egress"], ["all", "listed", "local", "none", "unrestricted"] as const),
    listed: count(raw["listed"]),
    material: list(raw["material"], (item) => text(item, codePattern), 8),
    rules: list(raw["rules"], count, 64)
  }
}

function decodeRule(raw: unknown): CheckedRule | undefined {
  if (!Predicate.isObject(raw)) return undefined
  const to = text(raw["to"], namePattern)
  const sources = oneOf(raw["sources"], ["all", "listed"] as const)
  if (to === null || sources === null) return undefined
  const models = Array.isArray(raw["models"])
    ? list(raw["models"], (item) => typeof item === "string" && modelNamePattern.test(item) ? item : null, 64) : null
  return {
    to,
    layers: list(raw["layers"], (item) => text(item, codePattern), 8),
    material: list(raw["material"], (item) => text(item, codePattern), 8),
    models,
    sources,
    listed: count(raw["listed"]),
    recorded: text(raw["recorded"], datePattern)
  }
}

const mcpSettingOf = (jobs: unknown): McpEnrichAgainSetting => {
  const row = Array.isArray(jobs) ? jobs.find((job) => Predicate.isObject(job) && job["job"] === "harness_generate") : undefined
  if (!Predicate.isObject(row) || row["mcp_enrich_again"] !== true) return { enabled: false, limitUsd: null }
  const limit = row["mcp_spend_per_day"]
  return {
    enabled: true,
    limitUsd: Predicate.isNumber(limit) && Number.isFinite(limit) && limit >= 0.5 && limit <= 10 ? limit : defaultMcpSpendPerDay
  }
}

const defined = <T>(items: ReadonlyArray<T | undefined>): ReadonlyArray<T> => items.filter((item): item is T => item !== undefined)

/** The whole check read for the page: `valid` has been checked by the caller; every field that does not fit is dropped. */
export function decodePage(parsed: unknown): ModelsCheck {
  const body = Predicate.isObject(parsed) ? parsed : {}
  const routes = body["routes"]
  const text_ = Predicate.isObject(routes) ? oneOf(routes["text"], ["harness", "none"] as const) : null
  const media = Predicate.isObject(routes) ? oneOf(routes["media"], ["harness", "none"] as const) : null
  // A rule that does not fit is dropped; the jobs' positions follow the rules that stay.
  const decoded = Array.isArray(body["leaves"]) ? body["leaves"].slice(0, 64).map(decodeRule) : []
  const moved = new Map<number, number>()
  decoded.forEach((rule, position) => { if (rule !== undefined) moved.set(position, moved.size) })
  return {
    origin: oneOf(body["origin"], ["file", "env", "built_in"] as const),
    sha256: text(body["config_sha256"], hexPattern),
    layer: oneOf(body["layer"], ["synthetic", "owner", "customer"] as const),
    routes: text_ !== null && media !== null ? { text: text_, media } : null,
    nothingLeaves: typeof body["nothing_leaves"] === "boolean" ? body["nothing_leaves"] : null,
    localOnly: body["local_only"] === true,
    jobs: Array.isArray(body["jobs"])
      ? defined(body["jobs"].slice(0, 64).map(decodeJob)).map((job) => ({
        ...job, rules: job.rules.flatMap((position) => moved.has(position) ? [moved.get(position)!] : [])
      }))
      : [],
    leaves: defined(decoded),
    graphHarnessChosen: Array.isArray(body["jobs"]) && body["jobs"].some((job) =>
      Predicate.isObject(job) && job["job"] === "extract_graph_harness" && job["app_spend_cap"] !== undefined && job["app_spend_cap"] !== null),
    mcpEnrichAgain: mcpSettingOf(body["jobs"])
  }
}

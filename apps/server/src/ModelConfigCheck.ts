import { Option, Schema } from "effect"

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
  env_names: Schema.Array(VariableName).check(Schema.isMaxLength(32))
})

export interface ModelConfigCheck {
  readonly modelsConfigured: boolean
  readonly models: ReadonlySet<string>
  readonly envNames: ReadonlyArray<string>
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
  return {
    modelsConfigured: body.value.models_configured,
    models: new Set(body.value.models),
    envNames: [...new Set(body.value.env_names)]
  }
}

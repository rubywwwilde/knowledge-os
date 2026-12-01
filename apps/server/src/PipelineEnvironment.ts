/**
 * The environment of each step the host starts for the pipeline (SPEC-064): built from the host's own environment by
 * one pure function, never the whole of it. A step holds only the names it needs, so the install steps hold no model
 * key and no model setting.
 */

export type Step = "sync" | "config_check" | "migrate" | "serve"

export interface StepExtras {
  /** The models file's absolute path (the check and `serve`). */
  readonly configPath?: string | undefined
  /** The service's door token (`serve`). */
  readonly doorToken?: string | undefined
  /** The names the check said `serve` must receive: the models file's `env` key references. */
  readonly envNames?: ReadonlyArray<string> | undefined
}

const baseNames = ["PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE"]
const installNames = [
  "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy",
  "SSL_CERT_FILE", "SSL_CERT_DIR"
]

// uv's own settings, minus anything that carries a credential (`UV_PUBLISH_*`, a name holding PASSWORD or TOKEN).
const isUvSetting = (name: string) => name.startsWith("UV_") && !name.startsWith("UV_PUBLISH_") && !/PASSWORD|TOKEN/.test(name)
// The door token is the host's to set for `serve`, never a value taken from the host's own environment.
const isPipelineSetting = (name: string) => name.startsWith("MEMORY_OS_") && name !== "MEMORY_OS_DOOR_TOKEN"

/** The base alone: where programs and the home are, the user, the temporary folder and the locale. Nothing else of the host's. */
export function baseEnvironment(source: NodeJS.ProcessEnv): Record<string, string> {
  const env: Record<string, string> = {}
  for (const name of baseNames) {
    const value = source[name]
    if (value !== undefined) env[name] = value
  }
  return env
}

export function stepEnvironment(
  step: Step, source: NodeJS.ProcessEnv, extras: StepExtras = {}
): { readonly env: Record<string, string>; readonly names: ReadonlyArray<string> } {
  const env: Record<string, string> = {}
  const take = (name: string) => {
    const value = source[name]
    if (value !== undefined) env[name] = value
  }
  for (const name of baseNames) take(name)
  for (const name of Object.keys(source)) if (isUvSetting(name)) take(name)
  env.PYTHONDONTWRITEBYTECODE = "1"
  if (step === "sync") for (const name of installNames) take(name)
  if (step === "config_check" || step === "serve") {
    if (extras.configPath !== undefined) env.KOS_MODELS_CONFIG = extras.configPath
    for (const name of Object.keys(source)) if (isPipelineSetting(name)) take(name)
  }
  if (step === "serve") {
    if (extras.doorToken !== undefined) env.MEMORY_OS_DOOR_TOKEN = extras.doorToken
    take("HF_HUB_CACHE")
    for (const name of extras.envNames ?? []) take(name)
  }
  return { env, names: Object.keys(env).sort() }
}

/**
 * The environment of each step the host starts for the pipeline (SPEC-064): built from the host's own environment by
 * one pure function, never the whole of it. A step holds only the names it needs, so the install steps hold no model
 * key and no model setting, and only the sync holds uv's own settings (DEC-082).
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

/**
 * SPEC-327 B1: the one setting that forbids every cloud recipient. It is read from the process environment by the models loader,
 * which refuses a value other than `1`, so it is passed as typed (an empty or wrong value included) to every child that loads
 * the models file, and to none that does not.
 */
export const localModelsOnlyName = "KOS_LOCAL_MODELS_ONLY"
/** The value for the children: as typed when the server was given one, else `1` for an installed profile (`KWIZ_PROFILE`), else none. */
export const localModelsOnlyOf = (source: NodeJS.ProcessEnv): string | undefined =>
  source[localModelsOnlyName] ?? (source["KWIZ_PROFILE"] ? "1" : undefined)
export const takeLocalModelsOnly = (source: NodeJS.ProcessEnv, env: Record<string, string | undefined>) => {
  const value = localModelsOnlyOf(source)
  if (value !== undefined) env[localModelsOnlyName] = value
}

const baseNames = ["PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE"]
const installNames = [
  "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy",
  "SSL_CERT_FILE", "SSL_CERT_DIR"
]

// uv's own settings, for the sync alone (DEC-082): the run steps use the synced environment with `--no-sync` and need
// none, and a setting there could carry an index URL's credentials or steer uv. Never anything that carries a credential
// (`UV_PUBLISH_*`, a name holding PASSWORD or TOKEN), `UV_ENV_FILE` (uv would load that file's variables, keys included)
// or `UV_PROJECT_ENVIRONMENT` (each module syncs into and runs from its own `.venv`). uv itself still reads its own
// config files and adds `UV`, `VIRTUAL_ENV` and `UV_RUN_RECURSION_DEPTH` to a run's child.
const excludedUvNames = new Set(["UV_ENV_FILE", "UV_PROJECT_ENVIRONMENT"])
const isUvSetting = (name: string) =>
  name.startsWith("UV_") && !excludedUvNames.has(name) && !name.startsWith("UV_PUBLISH_") && !/PASSWORD|TOKEN/.test(name)
// The door token is the host's to set for `serve`, never a value taken from the host's own environment.
const isPipelineSetting = (name: string) => name.startsWith("MEMORY_OS_") && name !== "MEMORY_OS_DOOR_TOKEN" &&
  name !== "MEMORY_OS_GRAPH_INTERVAL_MINUTES"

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
  env.PYTHONDONTWRITEBYTECODE = "1"
  if (step === "sync") {
    for (const name of Object.keys(source)) if (isUvSetting(name)) take(name)
    for (const name of installNames) take(name)
  }
  if (step === "config_check" || step === "serve") {
    if (extras.configPath !== undefined) env.KOS_MODELS_CONFIG = extras.configPath
    for (const name of Object.keys(source)) if (isPipelineSetting(name)) take(name)
    takeLocalModelsOnly(source, env)
  }
  if (step === "serve") {
    if (extras.doorToken !== undefined) env.MEMORY_OS_DOOR_TOKEN = extras.doorToken
    take("HF_HUB_CACHE")
    // SPEC-324: the retry settings the worker reads, how long a description waits for its pictures (SPEC-327), and the Docker client's configuration folder: its current context is
    // how the worker finds the container runtime, so a private folder reaches the worker's own checks unchanged.
    for (const name of ["KWIZ_RETRY_FIRST_MS", "KWIZ_RETRY_SECOND_MS", "KWIZ_DEPENDENCY_RECHECK_MS", "KWIZ_PICTURES_WAIT_MS", "DOCKER_CONFIG"]) take(name)
    // The update pause marker: the profile refuses any `MEMORY_OS_*` name in the server's own environment, so the server derives the
    // worker's variable from the updater state folder it was given (`KWIZ_UPDATER_STATE`).
    const updaterState = source.KWIZ_UPDATER_STATE
    if (updaterState !== undefined && updaterState !== "") env.MEMORY_OS_PAUSE_FILE = `${updaterState}/intake-paused`
    for (const name of extras.envNames ?? []) take(name)
  }
  return { env, names: Object.keys(env).sort() }
}

/** What the server adds to the graph run's environment: its own values, none of the server's. */
export interface GraphExtras {
  /** The absolute path of `apps/graph/src` in this checkout. */
  readonly pythonPath: string
  /** The models file's absolute path: `realpath(DATA_DIR)/models.toml`. */
  readonly configPath: string
  /** The Harness route (SPEC-089, Amendment 1): the child's `docker` must reach the Docker the server's shell reaches. */
  readonly harness?: boolean
}

/**
 * The environment of the graph module's `process` run (SPEC-069 amendment 32): the base and three names the server sets
 * (`PYTHONDONTWRITEBYTECODE`, `PYTHONPATH`, `KOS_MODELS_CONFIG`), each taken only when the server's own value is set and not empty. No key variable, no `MEMORY_OS_*`, no
 * `SEARCH_*`, no `KOS_GRAPH_*`, no proxy or certificate variable and no `UV_*` name at all passes, even when the server has it: the module resolves its
 * key from the models file itself. On the Harness route (SPEC-089, Amendment 1) it also takes `DOCKER_HOST` and `DOCKER_CONTEXT` when set and not empty. `stepEnvironment` is another function and is unchanged.
 */
export function graphEnvironment(
  source: NodeJS.ProcessEnv, extras: GraphExtras
): { readonly env: Record<string, string>; readonly names: ReadonlyArray<string> } {
  const env: Record<string, string> = {}
  const take = (name: string) => {
    const value = source[name]
    if (value !== undefined && value !== "") env[name] = value
  }
  for (const name of baseNames) take(name)
  if (extras.harness === true) for (const name of ["DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG"]) take(name)   // never a key variable
  env.PYTHONDONTWRITEBYTECODE = "1"
  env.PYTHONPATH = extras.pythonPath
  env.KOS_MODELS_CONFIG = extras.configPath
  takeLocalModelsOnly(source, env)
  return { env, names: Object.keys(env).sort() }
}

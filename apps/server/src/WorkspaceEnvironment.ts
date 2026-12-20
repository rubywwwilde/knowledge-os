// The environment a workspace's children are built from (SPEC-102, "Every process-wide value and how it is scoped"). The
// children's own step functions (PipelineEnvironment.ts, Search.ts) then take what each step needs from it, as they always
// took it from the server's.
//
// - The default workspace: the server's environment, unchanged.
// - Another workspace: the server's environment without any `MEMORY_OS_*` name except the shared ones (runtime paths, no
//   money), plus the workspace's own `settings` from the registry. So the Harness profile and its cap, the switches that
//   restrict models and every other model setting of the server stay the default workspace's: another workspace's models
//   come from its own `models.toml` alone, and without its own settings its Harness sends nothing.

// Runtime paths and switches that cost nothing: shared by every workspace.
export const sharedNames: ReadonlyArray<string> = [
  "MEMORY_OS_DOCLING_PYTHON",
  "MEMORY_OS_DOCLING_TOKENIZER",
  "MEMORY_OS_DOCLING_TIMEOUT_SECONDS",
  "MEMORY_OS_GRANITE_PYTHON",
  "MEMORY_OS_GRANITE_WEIGHTS",
  "MEMORY_OS_LOCAL_DOCUMENT_PANDOC",
  "MEMORY_OS_WHISPER_MODEL",
  "MEMORY_OS_WHISPER_GPU",
  "MEMORY_OS_HARNESS_NOTE_FORMAT"
]

// The names an entry of the registry may set for its workspace, and nothing else (Workspaces.ts checks them).
export const settingNames: ReadonlyArray<string> = [
  "MEMORY_OS_GRAPH_INTERVAL_MINUTES",
  "MEMORY_OS_DSH_PROFILE",
  "MEMORY_OS_DSH_PILOT_CAP_USD",
  "MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS",
  "MEMORY_OS_MENTION_TYPES_FILE",
  "MEMORY_OS_HARNESS_NOTE_FORMAT"
]

const shared = new Set(sharedNames)

// The environment of another workspace's children: `source` (the server's) without the `MEMORY_OS_*` names that are not
// shared, then the workspace's `settings` over it.
export const workspaceEnvironment = (
  source: NodeJS.ProcessEnv,
  settings: Readonly<Record<string, string>>
): NodeJS.ProcessEnv => {
  const env: NodeJS.ProcessEnv = {}
  for (const [name, value] of Object.entries(source)) {
    if (name.startsWith("MEMORY_OS_") && !shared.has(name)) continue
    env[name] = value
  }
  for (const [name, value] of Object.entries(settings)) env[name] = value
  return env
}

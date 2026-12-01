// The environment for the servers the tests start: the tests' own, without the options Playwright gives its
// workers (its TypeScript loader in NODE_OPTIONS), which the server's Node would load too, and without the
// developer's `OPENAI_API_KEY` and `MEMORY_OS_*` settings: the server starts the pipeline, which would send the
// invented files of a test to the model those name. The search module's variables (the local weights, and the four retired
// ones that named its jobs and key file, which the server would only report) are dropped the same way, so no test calls a
// provider or loads a model.
const dropped = new Set(["NODE_OPTIONS", "OPENAI_API_KEY"])
const searchVariables = new Set([
  "SEARCH_EMBED_JOB", "SEARCH_RERANK_JOB", "SEARCH_KEY_FILE", "SEARCH_KEY_NAME", "SEARCH_EMBEDDING_MODEL", "SEARCH_RERANKER_MODEL"
])

export const childEnv = (extra: Record<string, string>, base: NodeJS.ProcessEnv = process.env) => {
  const env: Record<string, string> = {}
  for (const [name, value] of Object.entries(base)) {
    if (value === undefined || dropped.has(name) || name.startsWith("MEMORY_OS_") || searchVariables.has(name)) continue
    env[name] = value
  }
  return { ...env, ...extra }
}

// The server's own switch for the pipeline (docs/development.md). A test server of the web app has no use for the
// pipeline, so it runs without one: no child process, no `uv` (a runner may not have it, and where it has it the
// first environment sync takes minutes), no restarts and none of their log lines. A test that wants the pipeline says
// so with `test.use({ pipeline: true })`.
//
// The search module is a second child of the same kind (apps/server/src/Search.ts). No web test needs it, even one that
// wants the pipeline, so it is always off: a test server never runs a `uv` sync of its environment or loads a model.
export const pipelineEnv = (pipeline: boolean) => ({
  PIPELINE_DISABLED: pipeline ? "false" : "true",
  SEARCH_DISABLED: "true"
})

// The environment for the servers the tests start: the tests' own, without the options Playwright gives its
// workers (its TypeScript loader in NODE_OPTIONS), which the server's Node would load too, and without the
// developer's `OPENAI_API_KEY` and `MEMORY_OS_*` settings: the server starts the pipeline, which would send the
// invented files of a test to the model those name.
export const childEnv = (extra: Record<string, string>, base: NodeJS.ProcessEnv = process.env) => {
  const env: Record<string, string> = {}
  for (const [name, value] of Object.entries(base)) {
    if (value === undefined || name === "NODE_OPTIONS" || name === "OPENAI_API_KEY" || name.startsWith("MEMORY_OS_")) continue
    env[name] = value
  }
  return { ...env, ...extra }
}

// The server's own switch for the pipeline (docs/development.md). A test server of the web app has no use for the
// pipeline, so it runs without one: no child process, no `uv` (a runner may not have it, and where it has it the
// first environment sync takes minutes), no restarts and none of their log lines. A test that wants the pipeline says
// so with `test.use({ pipeline: true })`.
export const pipelineEnv = (pipeline: boolean) => ({ PIPELINE_DISABLED: pipeline ? "false" : "true" })

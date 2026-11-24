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

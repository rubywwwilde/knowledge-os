import { describe, expect, it } from "vitest"
import { graphEnvironment, stepEnvironment } from "./PipelineEnvironment.ts"

// Invented names and values throughout.
const host: NodeJS.ProcessEnv = {
  PATH: "/usr/bin", HOME: "/home/example", USER: "example", LOGNAME: "example", TMPDIR: "/tmp", LANG: "C", LC_ALL: "C", LC_CTYPE: "C",
  UV_CACHE_DIR: "/c", UV_ENV_FILE: "/elsewhere/.env", UV_INDEX_URL: "https://user:invented-secret@index.example/simple",
  UV_PYTHON: "3.14", UV_PROJECT_ENVIRONMENT: "/elsewhere/venv", UV_PUBLISH_USERNAME: "x", UV_PUBLISH_TOKEN: "x", UV_INDEX_PASSWORD: "x", UV_AUTH_TOKEN: "x",
  PYTHONDONTWRITEBYTECODE: "0", PYTHONPATH: "/elsewhere", OPENAI_API_KEY: "k", UNRELATED_SECRET: "s",
  HTTP_PROXY: "p", https_proxy: "p", NO_PROXY: "n", SSL_CERT_FILE: "f", SSL_CERT_DIR: "d",
  MEMORY_OS_TEXT_MODEL: "m", MEMORY_OS_LOCAL_DOCUMENT_PANDOC: "/p", MEMORY_OS_DOOR_TOKEN: "host-token", KOS_MODELS_CONFIG: "/other.toml", HF_HUB_CACHE: "/h", HF_TOKEN: "t"
}
const base = ["HOME", "LANG", "LC_ALL", "LC_CTYPE", "LOGNAME", "PATH", "PYTHONDONTWRITEBYTECODE", "TMPDIR", "USER"]
// uv's settings the sync keeps (DEC-082): not the credentials, `UV_ENV_FILE` or `UV_PROJECT_ENVIRONMENT`.
const syncUv = ["UV_CACHE_DIR", "UV_INDEX_URL", "UV_PYTHON"]

describe("stepEnvironment", () => {
  it("derives the worker's pause marker from the updater folder, over any value of the host's", () => {
    const withState = { ...host, KWIZ_UPDATER_STATE: "/state", MEMORY_OS_PAUSE_FILE: "/elsewhere/marker" }
    expect(stepEnvironment("serve", withState, { configPath: "/c.toml" }).env.MEMORY_OS_PAUSE_FILE).toBe("/state/intake-paused")
  })

  it("gives the worker the waits a person may set, and no other step", () => {
    const waits = { KWIZ_RETRY_FIRST_MS: "1", KWIZ_RETRY_SECOND_MS: "2", KWIZ_DEPENDENCY_RECHECK_MS: "3", KWIZ_PICTURES_WAIT_MS: "4" }
    expect(stepEnvironment("serve", { ...host, ...waits }, { configPath: "/c.toml" }).env).toMatchObject(waits)
    for (const step of ["sync", "config_check", "migrate"] as const) {
      expect(stepEnvironment(step, { ...host, ...waits }, { configPath: "/c.toml" }).names.filter((name) => name.startsWith("KWIZ_"))).toEqual([])
    }
  })

  it("gives migrate the base only: no uv setting, and bytecode off", () => {
    const { env, names } = stepEnvironment("migrate", host, { configPath: "/data/models.toml", envNames: ["OPENAI_API_KEY"] })
    expect(names).toEqual(base)
    expect(env.PYTHONDONTWRITEBYTECODE).toBe("1")
  })

  it("gives sync the base, uv's settings without credentials, and the network settings of an install", () => {
    const { names } = stepEnvironment("sync", host, { configPath: "/data/models.toml" })
    expect(names).toEqual([...base, ...syncUv, "HTTP_PROXY", "NO_PROXY", "SSL_CERT_DIR", "SSL_CERT_FILE", "https_proxy"].sort())
  })

  it("gives the check the file's path and every MEMORY_OS_* but never a key or the host's door token", () => {
    const { env, names } = stepEnvironment("config_check", host, { configPath: "/data/models.toml", envNames: ["OPENAI_API_KEY"] })
    expect(names).toEqual([...base, "KOS_MODELS_CONFIG", "MEMORY_OS_LOCAL_DOCUMENT_PANDOC", "MEMORY_OS_TEXT_MODEL"].sort())
    expect(env.KOS_MODELS_CONFIG).toBe("/data/models.toml")
  })

  it("gives the service exactly base, its token, the file, MEMORY_OS_*, the cache and the names the check asked for", () => {
    const { env, names } = stepEnvironment("serve", host, { configPath: "/data/models.toml", doorToken: "fresh", envNames: ["OPENAI_API_KEY", "NOT_SET_ANYWHERE"] })
    expect(names).toEqual([...base, "HF_HUB_CACHE", "KOS_MODELS_CONFIG", "MEMORY_OS_DOOR_TOKEN", "MEMORY_OS_LOCAL_DOCUMENT_PANDOC", "MEMORY_OS_TEXT_MODEL", "OPENAI_API_KEY"].sort())
    expect(env.MEMORY_OS_DOOR_TOKEN).toBe("fresh")
    expect(env.KOS_MODELS_CONFIG).toBe("/data/models.toml")
  })

  it("passes no SEARCH_* variable to any step: search's settings never reach the pipeline's child", () => {
    const source = { ...host, SEARCH_KEY_FILE: "a", SEARCH_KEY_NAME: "b", SEARCH_EMBED_JOB: "c", SEARCH_RERANK_JOB: "d", SEARCH_EMBEDDING_MODEL: "e" }
    for (const step of ["sync", "config_check", "migrate", "serve"] as const) {
      const { env, names } = stepEnvironment(step, source, { configPath: "/data/models.toml", doorToken: "t", envNames: ["OPENAI_API_KEY"] })
      expect(names.filter((name) => name.startsWith("SEARCH_")), step).toEqual([])
      expect(Object.keys(env).filter((name) => name.startsWith("SEARCH_")), step).toEqual([])
    }
  })

  it("gives uv's settings to the sync alone, never UV_ENV_FILE, UV_PROJECT_ENVIRONMENT or a credential name (DEC-082)", () => {
    const uvNames = (step: "sync" | "config_check" | "migrate" | "serve") =>
      stepEnvironment(step, host, { configPath: "/data/models.toml", doorToken: "t", envNames: ["OPENAI_API_KEY"] }).names
        .filter((name) => name.startsWith("UV_"))
    expect(uvNames("sync")).toEqual(syncUv)
    for (const step of ["config_check", "migrate", "serve"] as const) expect(uvNames(step), step).toEqual([])
  })

  it("treats uv's names as upper case only, and an empty UV_* value leaks nothing (DEC-082)", () => {
    const names = (step: "sync" | "config_check" | "migrate" | "serve", source: NodeJS.ProcessEnv) =>
      stepEnvironment(step, source, { configPath: "/data/models.toml", doorToken: "t" }).names
    // uv reads only the upper-case name, so a lower-case one is no setting of uv's and no step gets it.
    for (const step of ["sync", "config_check", "migrate", "serve"] as const) {
      expect(names(step, { ...host, uv_env_file: "/f", uv_project_environment: "/e" }), step).not.toContain("uv_env_file")
      expect(names(step, { ...host, uv_env_file: "/f", uv_project_environment: "/e" }), step).not.toContain("uv_project_environment")
    }
    // An empty value of a name that is passed stays empty and goes to the sync alone; an empty excluded name goes nowhere.
    const empty = { PATH: "/usr/bin", UV_CACHE_DIR: "", UV_INDEX_URL: "", UV_ENV_FILE: "", UV_PROJECT_ENVIRONMENT: "" }
    expect(stepEnvironment("sync", empty).env).toMatchObject({ UV_CACHE_DIR: "", UV_INDEX_URL: "" })
    expect(names("sync", empty).filter((name) => name.startsWith("UV_"))).toEqual(["UV_CACHE_DIR", "UV_INDEX_URL"])
    for (const step of ["config_check", "migrate", "serve"] as const) {
      expect(names(step, empty).filter((name) => name.toLowerCase().startsWith("uv_")), step).toEqual([])
    }
  })

  it("lists names sorted, and holds nothing for a step whose names are missing from the host", () => {
    const { names } = stepEnvironment("migrate", {}, {})
    expect(names).toEqual(["PYTHONDONTWRITEBYTECODE"])
  })
})

describe("graphEnvironment (the graph run's, SPEC-069 amendment 32)", () => {
  const extras = { pythonPath: "/checkout/apps/graph/src", configPath: "/data/models.toml" }

  it("holds the base and the three names the server sets, and no UV_* name at all", () => {
    const { env, names } = graphEnvironment({ ...host, UV_ENV_FILE: "/f", UV_PYTHON: "3.14" }, extras)
    expect(names).toEqual(["HOME", "KOS_MODELS_CONFIG", "LANG", "LC_ALL", "LC_CTYPE", "LOGNAME", "PATH", "PYTHONDONTWRITEBYTECODE", "PYTHONPATH", "TMPDIR", "USER"])
    expect(env.PYTHONDONTWRITEBYTECODE).toBe("1")
    expect(env.PYTHONPATH).toBe("/checkout/apps/graph/src")
    expect(env.KOS_MODELS_CONFIG).toBe("/data/models.toml")
  })

  it("takes DOCKER_HOST and DOCKER_CONTEXT on the Harness route only, when they are set and not empty, and never a key variable (SPEC-089, Amendment 1)", () => {
    const source = { ...host, DOCKER_HOST: "unix:///run/example.sock", DOCKER_CONTEXT: "example", INVENTED_KEY_VAR: "v", OPENROUTER_API_KEY: "k" }
    const direct = graphEnvironment(source, extras)
    expect(direct.names).not.toContain("DOCKER_HOST")
    expect(direct.names).not.toContain("DOCKER_CONTEXT")
    const harness = graphEnvironment(source, { ...extras, harness: true })
    expect(harness.names).toEqual([...direct.names, "DOCKER_CONTEXT", "DOCKER_HOST"].sort())
    expect(harness.env.DOCKER_HOST).toBe("unix:///run/example.sock")
    expect(harness.env.DOCKER_CONTEXT).toBe("example")
    expect(harness.env.INVENTED_KEY_VAR).toBeUndefined()
    expect(harness.env.OPENROUTER_API_KEY).toBeUndefined()
    expect(graphEnvironment({ ...source, DOCKER_HOST: "", DOCKER_CONTEXT: undefined }, { ...extras, harness: true }).names).toEqual(direct.names)
    expect(graphEnvironment(source, { ...extras, harness: false }).names).toEqual(direct.names)
  })

  it("never passes a key, MEMORY_OS_*, SEARCH_*, KOS_GRAPH_*, a proxy or certificate variable, a credential of uv's, or the server's own Python settings", () => {
    const source = {
      ...host, UV_PYTHON: "3.14", SEARCH_EMBEDDING_MODEL: "e", KOS_GRAPH_MCP_URL: "u", KOS_GRAPH_FAULT: "f", KOS_GRAPH_CHECKING: "1", OPENROUTER_API_KEY: "k",
      INVENTED_KEY_VAR: "v", UV_ENV_FILE: "/f"
    }
    const { env, names } = graphEnvironment(source, extras)
    for (const name of [
      "OPENAI_API_KEY", "OPENROUTER_API_KEY", "INVENTED_KEY_VAR", "MEMORY_OS_TEXT_MODEL", "MEMORY_OS_DOOR_TOKEN", "SEARCH_EMBEDDING_MODEL",
      "KOS_GRAPH_MCP_URL", "KOS_GRAPH_FAULT", "KOS_GRAPH_CHECKING", "HTTP_PROXY", "https_proxy", "NO_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR",
      "UV_PUBLISH_TOKEN", "UV_PUBLISH_USERNAME", "UV_INDEX_PASSWORD", "UV_AUTH_TOKEN", "UV_ENV_FILE", "UV_CACHE_DIR", "UV_INDEX_URL", "UV_PYTHON", "HF_HUB_CACHE", "HF_TOKEN", "UNRELATED_SECRET"
    ]) {
      expect(names, name).not.toContain(name)
      expect(env[name], name).toBeUndefined()
    }
    // The server's own values for the names it sets are replaced, not passed.
    expect(env.PYTHONPATH).toBe("/checkout/apps/graph/src")
    expect(env.KOS_MODELS_CONFIG).toBe("/data/models.toml")
    expect(Object.keys(env).filter((name) => name.startsWith("UV_"))).toEqual([])
  })

  it("passes none of several UV_* names, UV_ENV_FILE and UV_PROJECT_ENVIRONMENT among them", () => {
    const { env, names } = graphEnvironment({
      ...host, UV_ENV_FILE: "/f", UV_PROJECT_ENVIRONMENT: "/elsewhere/venv", UV_NO_SYNC: "1", UV_FROZEN: "1", UV_PYTHON: "3.14", UV_NO_ENV_FILE: "1"
    }, extras)
    expect(names.filter((name) => name.startsWith("UV_"))).toEqual([])
    expect(Object.keys(env).filter((name) => name.startsWith("UV_"))).toEqual([])
  })

  it("takes a name only when the server's value is set and not empty", () => {
    const { names } = graphEnvironment({ PATH: "/bin", HOME: "", LANG: undefined, UV_CACHE_DIR: "" }, extras)
    expect(names).toEqual(["KOS_MODELS_CONFIG", "PATH", "PYTHONDONTWRITEBYTECODE", "PYTHONPATH"])
  })

  it("passes UV_ENV_FILE to no step of stepEnvironment either (DEC-082): uv's settings reach the sync alone, without it", () => {
    for (const step of ["sync", "config_check", "migrate", "serve"] as const) {
      expect(stepEnvironment(step, { ...host, UV_ENV_FILE: "/f" }).names, step).not.toContain("UV_ENV_FILE")
    }
  })
})

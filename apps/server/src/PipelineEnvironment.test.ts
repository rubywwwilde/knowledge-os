import { describe, expect, it } from "vitest"
import { stepEnvironment } from "./PipelineEnvironment.ts"

// Invented names and values throughout.
const host: NodeJS.ProcessEnv = {
  PATH: "/usr/bin", HOME: "/home/example", USER: "example", LOGNAME: "example", TMPDIR: "/tmp", LANG: "C", LC_ALL: "C", LC_CTYPE: "C",
  UV_CACHE_DIR: "/c", UV_INDEX_URL: "https://index.example/simple", UV_PUBLISH_USERNAME: "x", UV_PUBLISH_TOKEN: "x", UV_INDEX_PASSWORD: "x", UV_AUTH_TOKEN: "x",
  PYTHONDONTWRITEBYTECODE: "0", PYTHONPATH: "/elsewhere", OPENAI_API_KEY: "k", UNRELATED_SECRET: "s",
  HTTP_PROXY: "p", https_proxy: "p", NO_PROXY: "n", SSL_CERT_FILE: "f", SSL_CERT_DIR: "d",
  MEMORY_OS_TEXT_MODEL: "m", MEMORY_OS_LOCAL_DOCUMENT_PANDOC: "/p", MEMORY_OS_DOOR_TOKEN: "host-token", KOS_MODELS_CONFIG: "/other.toml", HF_HUB_CACHE: "/h", HF_TOKEN: "t"
}
const base = ["HOME", "LANG", "LC_ALL", "LC_CTYPE", "LOGNAME", "PATH", "PYTHONDONTWRITEBYTECODE", "TMPDIR", "USER", "UV_CACHE_DIR", "UV_INDEX_URL"]

describe("stepEnvironment", () => {
  it("gives migrate the base only: uv's settings without credentials, and bytecode off", () => {
    const { env, names } = stepEnvironment("migrate", host, { configPath: "/data/models.toml", envNames: ["OPENAI_API_KEY"] })
    expect(names).toEqual(base)
    expect(env.PYTHONDONTWRITEBYTECODE).toBe("1")
  })

  it("gives sync the base and the network settings of an install", () => {
    const { names } = stepEnvironment("sync", host, { configPath: "/data/models.toml" })
    expect(names).toEqual([...base, "HTTP_PROXY", "NO_PROXY", "SSL_CERT_DIR", "SSL_CERT_FILE", "https_proxy"].sort())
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

  it("lists names sorted, and holds nothing for a step whose names are missing from the host", () => {
    const { names } = stepEnvironment("migrate", {}, {})
    expect(names).toEqual(["PYTHONDONTWRITEBYTECODE"])
  })
})

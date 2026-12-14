import { describe, expect, it } from "vitest"
import { fetchWorkspaces, makeWorkspaceOnServer, logoLetter, readWorkspaces, verdictOn } from "./workspaces.ts"

const json = (body: unknown, status = 200) => Promise.resolve(new Response(JSON.stringify(body), { status }))

describe("the server's workspaces", () => {
  it("reads the list, the default first", async () => {
    const list = await fetchWorkspaces(() =>
      json({
        workspaces: [
          { id: "default", name: "Knowledge OS", default: true, address: "/", mcp: "/mcp" },
          { id: "a", name: "A", default: false, address: "/w/a/", mcp: "/w/a/mcp" }
        ]
      })
    )
    expect(list?.map((entry) => entry.id)).toEqual(["default", "a"])
    expect(list?.[0]?.default).toBe(true)
    expect(list?.[1]?.mcp).toBe("/w/a/mcp")
  })

  it("answers undefined for what it can't read", async () => {
    expect(readWorkspaces({ workspaces: [{ id: 1 }] })).toBeUndefined()
    expect(readWorkspaces(null)).toBeUndefined()
    expect(await fetchWorkspaces(() => json({}, 500))).toBeUndefined()
    expect(await fetchWorkspaces(() => Promise.reject(new Error("down")))).toBeUndefined()
  })

  it("posts a new workspace as JSON and returns the 201 answer", async () => {
    let seen: { input: string; init: RequestInit } | undefined
    const made = await makeWorkspaceOnServer("Team", "", (input, init) => {
      seen = { input, init }
      return json({ id: "team", name: "Team", address: "/w/team/", mcp: "/w/team/mcp" }, 201)
    })
    expect(made.address).toBe("/w/team/")
    expect(seen?.input).toBe("/workspaces")
    expect(seen?.init.method).toBe("POST")
    expect(seen?.init.headers).toEqual({ "content-type": "application/json" })
    expect(JSON.parse(String(seen?.init.body))).toEqual({ name: "Team" })
  })

  it("sends the ID when one is typed, and shows the server's message on a refusal", async () => {
    let body = ""
    await expect(makeWorkspaceOnServer("Team", "t", (_input, init) => {
      body = String(init.body)
      return json({ message: "That ID is taken.", reason: "exists" }, 409)
    })).rejects.toThrow("That ID is taken.")
    expect(JSON.parse(body)).toEqual({ name: "Team", id: "t" })
    await expect(makeWorkspaceOnServer("", "", () => json({ message: "A name is needed." }, 400))).rejects.toThrow("A name is needed.")
    await expect(makeWorkspaceOnServer("x", "", () => Promise.reject(new Error("down")))).rejects.toThrow("The server can't be reached.")
  })

  it("opens a workspace's page only when the list names it; an unreadable list opens nothing", () => {
    const list = [{ id: "a", name: "A", default: false, address: "/w/a/", mcp: "/w/a/mcp" }]
    expect(verdictOn(list, "a")).toBe("open")
    expect(verdictOn(list, "b")).toBe("missing")
    expect(verdictOn(undefined, "a")).toBe("unreadable")
  })

  it("takes the logo's letter as the first whole character of the name", () => {
    expect(logoLetter("research")).toBe("R")
    expect(logoLetter("  team")).toBe("T")
    expect(logoLetter("😀 fun")).toBe("😀")
    expect(logoLetter("👩‍👩‍👧 family")).toBe("👩‍👩‍👧")
    expect(logoLetter("")).toBe("")
  })
})

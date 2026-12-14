import { firstSpaceId } from "@knowledge-os/lake/LakeStore"
import { describe, expect, it } from "vitest"
import { makeWorkspace } from "./workspace.ts"

describe("the workspace of a page", () => {
  it("is the default at `/` and keeps today's store, no sync payload and no base", () => {
    const here = makeWorkspace("/library/types")
    expect(here.id).toBe("default")
    expect(here.isDefault).toBe(true)
    expect(here.base).toBe("")
    expect(here.api("/content/x")).toBe("/content/x")
    expect(here.pathInWorkspace("/library/types")).toBe("/library/types")
    expect(here.storeId).toBe(firstSpaceId)
    expect(here.syncPayload).toBeUndefined()
  })

  it("is the default too at `/w/default/`, under its base", () => {
    for (const path of ["/w/default", "/w/default/", "/w/default/search"]) {
      const here = makeWorkspace(path)
      expect(here.isDefault).toBe(true)
      expect(here.base).toBe("/w/default")
      expect(here.storeId).toBe(firstSpaceId)
      expect(here.syncPayload).toBeUndefined()
    }
    expect(makeWorkspace("/w/default/").api("/files?x=1")).toBe("/w/default/files?x=1")
  })

  it("is another workspace under `/w/<id>/`, with its own store, payload and addresses", () => {
    const here = makeWorkspace("/w/team-1/objects/abc")
    expect(here.id).toBe("team-1")
    expect(here.isDefault).toBe(false)
    expect(here.base).toBe("/w/team-1")
    expect(here.api("/notes/search")).toBe("/w/team-1/notes/search")
    expect(here.storeId).toBe("workspace-team-1")
    expect(here.syncPayload).toEqual({ workspace: "team-1" })
  })

  it("cuts the base off a pathname", () => {
    const here = makeWorkspace("/w/a/")
    expect(here.pathInWorkspace("/w/a")).toBe("/")
    expect(here.pathInWorkspace("/w/a/")).toBe("/")
    expect(here.pathInWorkspace("/w/a/library/types")).toBe("/library/types")
    expect(here.pathInWorkspace("/w/ab/library")).toBe("/w/ab/library")
  })

  it("reads only a well-formed ID from the address", () => {
    expect(makeWorkspace("/w/Upper/").id).toBe("default")
    expect(makeWorkspace("/w/a_b/").id).toBe("default")
    expect(makeWorkspace("/w/%61/").id).toBe("default")
    expect(makeWorkspace("/w/" + "a".repeat(33) + "/").id).toBe("default")
    expect(makeWorkspace("/w/" + "a".repeat(32) + "/").id).toBe("a".repeat(32))
    expect(makeWorkspace("/wx/a/").id).toBe("default")
    expect(makeWorkspace("/library/w/a/").id).toBe("default")
  })

  it("marks an address under `/w` that names no possible workspace, and only such an address", () => {
    for (const path of ["/w", "/w/", "/w/Default/", "/w/%61/", "/w/a_b/x", "/w/" + "a".repeat(33)]) {
      expect(makeWorkspace(path).malformed, path).toBe(true)
    }
    for (const path of ["/", "/library", "/wx/a/", "/library/w/a/", "/w/a", "/w/a/", "/w/default/"]) {
      expect(makeWorkspace(path).malformed, path).toBe(false)
    }
  })
})

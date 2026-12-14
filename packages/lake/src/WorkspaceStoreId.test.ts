// A workspace's store ID (LakeStore.ts, `workspaceStoreId`): it names the workspace's Lake on
// every device, so it must be one LiveStore accepts and never the default workspace's.
import { describe, expect, it } from "vitest"
import { firstSpaceId, workspaceStoreId } from "./LakeStore.ts"

describe("workspaceStoreId", () => {
  it("is the workspace's ID after a fixed prefix", () => {
    expect(workspaceStoreId("a")).toBe("workspace-a")
    expect(workspaceStoreId("project-2026")).toBe("workspace-project-2026")
  })

  it("is a store ID LiveStore accepts, distinct per workspace and from the default's", () => {
    const ids = ["a", "b", "x-1", "0"].map(workspaceStoreId)
    for (const id of ids) {
      expect(id).toMatch(/^[a-zA-Z0-9_-]+$/)
      expect(id).not.toBe(firstSpaceId)
    }
    expect(new Set(ids).size).toBe(ids.length)
  })
})

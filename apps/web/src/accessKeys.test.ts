import { assert, describe, it } from "@effect/vitest"
import { createComponent } from "solid-js"
import { renderToString } from "solid-js/web"
import { type Access, AccessKeysView, type AccessKeysViewProps, agentLines } from "./accessKeys.tsx"

const nothing = () => undefined
const team = { id: "team", name: "Team", default: false, address: "/w/team/", mcp: "/w/team/mcp" }
const key = { id: "k1", name: "Invented agent", workspace: "team", made: "2027-01-01T10:00:00.000Z" }
const off: Access = { state: "off", ready: true, made: null, keys: [] }
const on: Access = { state: "on", ready: true, made: "2027-01-01T09:00:00.000Z", keys: [key] }
const shown = (access: Access, over: Partial<AccessKeysViewProps> = {}) =>
  renderToString(() => createComponent(AccessKeysView, {
    access, workspaces: [team], question: undefined, others: 0, note: "", busy: false,
    onAsk: nothing, onYes: nothing, onCancel: nothing, onNew: nothing, ...over
  })).replaceAll(/<[^>]*>/g, "").replaceAll(/\s+/g, " ")

describe("the access keys on the Models page", () => {
  it("offers the switch while keys are off, and no button where setup was not run; what keys do not stop is there always", () => {
    assert.include(shown(off), "Turn on access keys…")
    const unready = shown({ ...off, ready: false })
    assert.include(unready, "Access keys need an installation where setup was run.")
    assert.notInclude(unready, "Turn on access keys…")
    for (const text of [shown(off), unready, shown(off, { question: { kind: "on" } })]) assert.include(text, "Keys close the address, not the disk.")
  })

  it("asks before a change, and then for the other pages to be closed", () => {
    assert.include(shown(off, { question: { kind: "on" } }), "Agents that are connected now stop until you give each a key.")
    const waits = shown(off, { question: { kind: "on" }, others: 2 })
    assert.include(waits, "Close the other 2 pages of Knowledge OS in this browser first. What you changed there is kept.")
    assert.include(waits, "Look again")
    assert.include(shown(on, { question: { kind: "remove", key } }), "Invented agent stops at once. What it has read, it keeps.")
  })

  it("names each key's workspace, also one that the library has no more, but says so only when the list could be read", () => {
    assert.include(shown(on), "Invented agent · Team · ")
    assert.include(shown(on, { workspaces: [] }), "team: this workspace is not in the library now")
    assert.notInclude(shown(on, { workspaces: undefined }), "not in the library")
    assert.include(shown({ ...on, keys: [] }), "No agent has a key yet.")
  })

  it("gives an agent its address by number, its header and the line for Claude Code", () => {
    assert.deepStrictEqual(agentLines("kos_agent_x", team, "8110"), {
      address: "http://127.0.0.1:8110/w/team/mcp",
      header: "Authorization: Bearer kos_agent_x",
      command: `claude mcp add --transport http knowledge-os-team http://127.0.0.1:8110/w/team/mcp --header "Authorization: Bearer kos_agent_x"`
    })
    assert.include(agentLines("k", { id: "default", default: true, mcp: "/mcp" }, "8110").command, "knowledge-os http://127.0.0.1:8110/mcp ")
  })
})

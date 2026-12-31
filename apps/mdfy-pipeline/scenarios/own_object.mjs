// Puts one invented object into the library at `base`, over its MCP: a new, empty library whose pipeline is on takes no
// folder before its owner and graph are set up (apps/server/src/FirstFolder.ts), and these checks need no graph.
export const ownObject = async (base) => {
  let session
  const post = (message) => fetch(`${base}/mcp`, {
    method: "POST",
    headers: {
      "content-type": "application/json", accept: "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18",
      ...(session === undefined ? {} : { "mcp-session-id": session })
    },
    body: JSON.stringify({ jsonrpc: "2.0", ...message })
  })
  const started = await post({
    id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "scenario", version: "1" } }
  })
  session = started.headers.get("mcp-session-id")
  await post({ method: "notifications/initialized" })
  const made = await (await post({ id: 2, method: "tools/call", params: { name: "create_object", arguments: { name: "An invented book" } } })).json()
  if (made.result?.isError !== false) throw new Error("the invented object was refused")
}

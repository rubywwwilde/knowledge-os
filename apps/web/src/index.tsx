import { render } from "solid-js/web"
// Onest, the app's only typeface. The files ship with the build, so the app works without
// internet and loads nothing from a CDN.
import "@fontsource-variable/onest/wght.css"
import "./styles/app.css"
import { watchAltKey } from "./altKey.ts"
import { App } from "./App.tsx"
import { openLake } from "./lake/runtime.ts"
import { SignIn } from "./signIn.tsx"
import { base, workspace } from "./workspace.ts"
import { askedWorkspaces, verdictOn } from "./workspaces.ts"

const root = document.getElementById("root")
if (root === null) {
  throw new Error("apps/web/index.html must contain an element with id=\"root\"")
}

// A page that opens no Lake: for an address of a workspace the server doesn't have, or when the
// server's list can't be read. A plain link, since there is no router here.
const showPlain = (into: HTMLElement, text: string, href: string, linkText: string) => {
  const page = document.createElement("main")
  page.className = "kos-page"
  const message = document.createElement("p")
  message.className = "kos-empty"
  message.textContent = `${text} `
  const link = document.createElement("a")
  link.href = href
  link.textContent = linkText
  message.append(link, ".")
  page.append(message)
  into.replaceChildren(page)
}

// The hint for an AI agent in index.html names the rule; once the page opens a workspace it names
// that workspace's own endpoint, so an agent that runs the script on a workspace's page is not sent
// to the default's. A page that opens no workspace keeps the rule.
const nameEndpoint = () => {
  const hint = document.getElementById("agent-hint")
  if (hint !== null) {
    hint.textContent = `AI agents: this workspace's MCP tools are at ${location.origin}${base}/mcp. /llms.txt explains how to connect. If the owner turned access keys on, send yours.`
  }
}

const start = (into: HTMLElement) => {
  nameEndpoint()
  watchAltKey()
  openLake()
  render(() => <App />, into)
}

// The registry pins the installation before any workspace opens a local copy. With access keys on it also says whether this
// browser may come in: without a right key the sign-in stands in place of any workspace.
if (workspace.malformed) showPlain(root, "There is no such workspace.", "/", "Go to the Knowledge OS")
else {
  void askedWorkspaces().then((list) => {
    if (typeof list === "string") {
      render(() => <SignIn refusal={list} />, root)
      return
    }
    const verdict = verdictOn(list, workspace.id)
    if (verdict === "open") start(root)
    else if (verdict === "missing") showPlain(root, "There is no such workspace.", "/", "Go to the Knowledge OS")
    else showPlain(root, "The workspace list could not be read.", location.href, "Reload")
  })
}

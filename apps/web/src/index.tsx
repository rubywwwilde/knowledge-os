import { render } from "solid-js/web"
import { App } from "./App.tsx"

const root = document.getElementById("root")
if (root === null) {
  throw new Error("apps/web/index.html must contain an element with id=\"root\"")
}

render(() => <App />, root)

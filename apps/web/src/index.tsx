import { render } from "solid-js/web"
// Onest, the app's only typeface. The files ship with the build, so the app works without
// internet and loads nothing from a CDN.
import "@fontsource-variable/onest/wght.css"
import "./styles/app.css"
import { App } from "./App.tsx"

const root = document.getElementById("root")
if (root === null) {
  throw new Error("apps/web/index.html must contain an element with id=\"root\"")
}

render(() => <App />, root)

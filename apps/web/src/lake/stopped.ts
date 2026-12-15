// What a stopped store says about why, for people. It lives apart from runtime.ts, which opens a
// worker and LiveStore on import, so that a test can read the texts.
import type * as LakeStore from "@knowledge-os/lake/LakeStore"
import { Predicate } from "effect"

// After a replaced history this browser keeps taking edits, but its changes can't reach the server
// and aren't saved: they show on the page and are gone after a reload. The text says so, because
// "its changes are kept" was true only of what the browser held before the stop.
export const whyStopped = (stopped: LakeStore.Stopped): string => {
  const tag = Predicate.hasProperty(stopped, "_tag") ? String(stopped._tag) : ""
  if (tag.includes("BackendIdMismatch")) {
    return "The server's history was replaced, so this browser stopped syncing. What it holds stays readable here but can't reach the server, and changes made from now on are lost when you reload. Copy anything you need, then clear the site's data to sync again."
  }
  const detail = Predicate.hasProperty(stopped, "message") ? String(stopped.message) : tag
  return `This browser stopped saving the Knowledge Lake${detail === "" ? "" : ` (${detail})`}. Changes made from now on aren't saved; reload the page.`
}

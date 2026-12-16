// What a store that stopped, or never opened, says about why, for people. It lives apart from
// runtime.ts, which opens a worker and LiveStore on import, so that a test can read the texts.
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

// Why this browser couldn't open the Lake, never empty: the page shows this text in place of the
// pages, and an empty one showed nothing at all. LiveStore's errors often carry no message of
// their own (its UnknownError), only a cause, which may itself have one, so the first message
// down that chain speaks, then LiveStore's note, then the error's tag. A file the browser refused
// to read (NotReadableError) anywhere in the chain is what LiveStore reported when a tab opened
// while another tab of the site wrote the Lake (T-164); reloading at once would meet the same
// refusal, so the text says to wait for that tab.
export const whyFailed = (error: unknown): string => {
  const chain: Array<unknown> = []
  for (let value = error; value !== undefined && value !== null && chain.length < 8; ) {
    chain.push(value)
    value = Predicate.hasProperty(value, "cause") ? value.cause : undefined
  }
  if (chain.some((value) => Predicate.hasProperty(value, "name") && value.name === "NotReadableError")) {
    return "Can't open the Knowledge Lake in this browser: it couldn't read the Lake's saved copy, which another tab of this site was probably writing at that moment. Wait until that tab has finished, then reload this page, or keep working in that tab."
  }
  const text = (value: unknown, key: string) =>
    Predicate.hasProperty(value, key) && typeof value[key] === "string" ? value[key].trim() : ""
  const detail = chain.map((value) => text(value, "message")).find((said) => said !== "") ||
    text(error, "note") || text(error, "_tag") || (typeof error === "string" ? error.trim() : "")
  return `Can't open the Knowledge Lake in this browser${detail === "" ? "" : ` (${detail})`}. Reload the page to try again.`
}

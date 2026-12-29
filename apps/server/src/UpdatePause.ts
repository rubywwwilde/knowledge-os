// SPEC-324, B5 and SPEC-348, AC-1: from the moment an update closes the app until its outcome is decided, the updater may still return
// the copy it made of the store. The updater writes `intake-paused` in its state directory (`KWIZ_UPDATER_STATE`) before it asks the
// agent to stop and removes it after the decision; the server reads it per request. While it stands the server starts nothing new
// (uploads, folder passes, graph runs, index deliveries, written answers) and acknowledges nothing the copy's return would take back: a
// browser's push waits (SyncServer.ts), and every other request that stores something is refused. Reading goes on: the updater's check
// needs it.
// Running units end as on a requested stop when the agent is closed next. The pipeline worker reads its own copy of the marker.
// A server without the state directory is never paused.
import { Effect } from "effect"
import { existsSync } from "node:fs"
import { join } from "node:path"

export const pausedIn = (state: string | undefined): boolean =>
  state !== undefined && state !== "" && existsSync(join(state, "intake-paused"))

// @effect-diagnostics-next-line processEnv:off
export const updatePaused = (): boolean => pausedIn(process.env.KWIZ_UPDATER_STATE)

/** What a person is told of a request refused for the update; the status beside it is 503. */
export const updatingMessage = "The app is being updated. Try again in a few minutes."

/** Ends when no update is under way, at once when there is none. A stop of the server or a lost connection interrupts it. */
export const updateEnded = Effect.gen(function*() {
  while (updatePaused()) yield* Effect.sleep("250 millis")
})

// SPEC-324, B5: while an update closes the app, intake and graph runs are paused. The updater writes `intake-paused` in its state
// directory (`KWIZ_UPDATER_STATE`) before it asks the agent to stop; the server reads it per request and starts nothing new while it
// stands. Running units end as on a requested stop when the agent is closed next. The pipeline worker reads its own copy of the marker.
import { existsSync } from "node:fs"
import { join } from "node:path"

export const pausedIn = (state: string | undefined): boolean =>
  state !== undefined && state !== "" && existsSync(join(state, "intake-paused"))

// @effect-diagnostics-next-line processEnv:off
export const updatePaused = (): boolean => pausedIn(process.env.KWIZ_UPDATER_STATE)

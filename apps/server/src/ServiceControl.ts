// What the operations tools (SPEC-324) may do to a workspace's services: look at whether one is stopped for a repeating
// failure, and resume it. Each service registers itself under its workspace and name when it starts, and removes itself
// when it ends; the tools find it here, so no layer has to carry them.
export type ServiceName = "pipeline" | "search" | "graph"

export interface StoppedState {
  readonly code: string
  readonly at: string
  readonly count: number
}

export interface ControlledService {
  /** Why it is stopped, or null. */
  readonly stopped: () => StoppedState | null
  /** Clears the stop and allows one new start; false when it was not stopped. */
  readonly resume: () => boolean
}

const registry = new Map<string, ControlledService>()
const key = (workspace: string, service: ServiceName) => `${workspace}\u0000${service}`

export function registerService(workspace: string, service: ServiceName, control: ControlledService): () => void {
  registry.set(key(workspace, service), control)
  return () => { if (registry.get(key(workspace, service)) === control) registry.delete(key(workspace, service)) }
}

export const findService = (workspace: string, service: ServiceName): ControlledService | undefined =>
  registry.get(key(workspace, service))

/**
 * The bound of a scheduled run (SPEC-324, B2): after `limit` consecutive scheduled runs that ended with the same
 * reversible code the schedule is `stopped`/`repeating_failure` until resumed. A run that ends any other way, or with
 * another code, starts the count again. A manual start is not affected.
 */
export function consecutiveFailureBound(limit: number) {
  let code: string | null = null
  let count = 0
  let stopped: StoppedState | null = null
  return {
    /** `reversibleCode` is the run's code when it ended with a reversible failure, else null. True when this run stopped the schedule. */
    record(reversibleCode: string | null, at = new Date().toISOString()): boolean {
      if (reversibleCode === null) {
        code = null
        count = 0
        return false
      }
      count = code === reversibleCode ? count + 1 : 1
      code = reversibleCode
      if (count >= limit && stopped === null) {
        stopped = { code: reversibleCode, at, count }
        return true
      }
      return false
    },
    stopped: (): StoppedState | null => stopped,
    resume(): boolean {
      if (stopped === null) return false
      stopped = null
      code = null
      count = 0
      return true
    }
  }
}

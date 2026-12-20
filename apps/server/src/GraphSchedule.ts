// A one-shot elapsed-time clock for each workspace. Admission may take time. Arm
// the next interval after it settles, never replay missed ticks or wait for a child.
export interface GraphTimer {
  readonly now: () => number
  readonly after: (ms: number, fire: () => Promise<void>) => () => void
}

const elapsed: GraphTimer = {
  now: () => performance.now(),
  after(ms, fire) {
    const handle = setTimeout(() => { void fire() }, Math.ceil(ms)).unref()
    return () => clearTimeout(handle)
  }
}

export function graphInterval(raw: string | undefined, disabled: boolean) {
  if (disabled) return { minutes: 0, reason: "pipeline_disabled" }
  if (raw === undefined || /^0+$/.test(raw)) return { minutes: 0, reason: "off" }
  if (!/^[0-9]+$/.test(raw) || Number(raw) > 1440) return { minutes: 0, reason: "interval_invalid" }
  return { minutes: Number(raw), reason: "enabled" }
}

export function scheduleGraph(minutes: number, admit: () => Promise<void>, clock = elapsed) {
  const interval = minutes * 60_000
  let closed = false
  let due = clock.now() + interval
  let cancel: () => void
  const deliver = async () => {
    if (closed) return
    const remaining = due - clock.now()
    if (remaining > 0) {
      cancel = clock.after(remaining, deliver)
      return
    }
    await admit()
    if (closed) return
    due = clock.now() + interval
    cancel = clock.after(interval, deliver)
  }
  cancel = clock.after(interval, deliver)
  return () => {
    closed = true
    cancel()
  }
}

// This tab's session ID. LiveStore keeps one per tab in sessionStorage, which survives a reload,
// but the browser copies sessionStorage when a tab is duplicated, so two tabs would share it: the
// same screen state (src/screen/) and the same device ID in the Lake's clock
// (packages/lake, Lake.ts). So the app keeps its own, and a tab holds it with an exclusive Web
// Lock for as long as the page lives. A reloaded page takes its ID back once the page before it
// has let go of the lock; a duplicated tab finds its copied ID held by the original and starts a
// new one.
const STORAGE_KEY = "knowledge-os-session"

// How long a page waits for the page it replaces (a reload) to let go of the lock.
const HANDOVER_MS = 500

// Takes the lock on `id` and keeps it until the page goes. Resolves to whether it got it within
// `waitMs`.
const hold = (id: string, waitMs: number): Promise<boolean> =>
  new Promise((resolve) => {
    const gaveUp = new AbortController()
    const timer = setTimeout(() => gaveUp.abort(), waitMs)
    navigator.locks.request(`${STORAGE_KEY}/${id}`, { mode: "exclusive", signal: gaveUp.signal }, () => {
      clearTimeout(timer)
      resolve(true)
      return new Promise<never>(() => {})
    }).catch(() => resolve(false))
  })

export const claimSession = async (): Promise<string> => {
  const stored = sessionStorage.getItem(STORAGE_KEY)
  if (stored !== null && await hold(stored, HANDOVER_MS)) return stored
  const fresh = crypto.randomUUID()
  sessionStorage.setItem(STORAGE_KEY, fresh)
  await hold(fresh, HANDOVER_MS)
  return fresh
}

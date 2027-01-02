// The access key of this browser (SPEC-362). It lies in the browser's Cache Storage, which belongs to the address with its port and which the
// sync worker can read too, unlike localStorage. Every request of the page to the server goes through `keyedFetch`, mostly by way of
// `browserFetch` (src/replica.ts); the sync worker puts the key into its own address (src/lake/worker.ts). While the browser has no key, a request
// goes out as it is, and at once: the page reads the key when it opens and keeps it, as its worker does. The worker imports this file, so nothing
// here needs the page.
const cacheName = "knowledge-os-access"
/** Where the key lies in that storage. Nothing is ever asked for at this address. */
const place = "/access-key"

/** The key this page sends. */
let sent: string | undefined

// A page of another local server may show this one in a frame and lay its own buttons over it. X-Frame-Options (apps/server/src/Workspaces.ts) is
// not enough: a browser that keeps the page from before the keys goes on with the headers it had then. So a page in a frame has no key. The sync
// worker has no `window`.
const framed = () => typeof window !== "undefined" && window.top !== window

/** In this tab alone, beside the key until the page has read it: a window that keeps nothing, as a private one of WebKit, has it after the reload, and not the key. */
const mark = "knowledge-os-access-kept"

/** The key this browser has, or undefined. From now on the page sends it. */
export const readKey = async (): Promise<string | undefined> => {
  try {
    sent = framed() ? undefined : await (await caches.match(place, { cacheName }))?.text()
  } catch {
    sent = undefined        // no such storage here, as at a plain http address of another Mac
  }
  if (sent !== undefined && typeof sessionStorage !== "undefined") sessionStorage.removeItem(mark)        // the sync worker has none
  return sent
}

export const keepKey = async (key: string): Promise<void> => {
  sent = key
  const cache = await caches.open(cacheName)
  await cache.put(place, new Response(key))
  sessionStorage.setItem(mark, "")
}

/** Whether this tab was given a key that is gone without a turning off. Asked where the page has no key. */
export const keyWasLost = (): boolean => {
  try { return sessionStorage.getItem(mark) !== null } catch { return false }
}

export const forgetKey = async (): Promise<void> => {
  sent = undefined
  await caches.delete(cacheName)
  sessionStorage.removeItem(mark)
}

export const fetchWithKey = (key: string, url: string, init: RequestInit = {}): Promise<Response> => {
  const headers = new Headers(init.headers)
  headers.set("authorization", `Bearer ${key}`)
  return fetch(url, { ...init, headers })
}

export const keyedFetch = (url: string, init: RequestInit = {}): Promise<Response> =>
  sent === undefined ? fetch(url, init) : fetchWithKey(sent, url, init)

/**
 * How many other pages of Knowledge OS this browser has open, those of an earlier version too: each holds a lock of its own (src/lake/session.ts).
 * All tabs of a workspace sync through the worker of one of them, which builds its address once, so the key changes only while there is no other.
 * This page is known by the lock it takes to ask, because a duplicated tab carries the session ID of another one.
 */
export const otherPages = (): Promise<number> =>
  navigator.locks.request("knowledge-os-access", async (mine) => {
    const { held = [] } = await navigator.locks.query()
    const own = held.find(({ name }) => name === mine?.name)?.clientId
    return held.filter(({ name, clientId }) => name?.startsWith("knowledge-os-session/") && clientId !== own).length
  })

/** Said while there are others. The text is the same for the turn-on, a new owner's key and the sign-in. */
export const closeOthers = (others: number): string =>
  `Close the other ${others === 1 ? "page" : `${others} pages`} of Knowledge OS in this browser first. What you changed there is kept.`

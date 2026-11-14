// How a file's page writes a version's size and modification time, and where it gets the
// version's bytes to download and to show (src/fileRows.tsx).
import { lastName } from "@knowledge-os/lake/File"

const units = ["kilobyte", "megabyte", "gigabyte", "terabyte"] as const

const whole = new Intl.NumberFormat("en")

// The size to one decimal in the largest unit that keeps it at 1 or more, in powers of 1000 as
// Finder counts: "1.2 MB". Under 1 kB it is the number of bytes.
export const roundSize = (bytes: number): string => {
  if (bytes < 1000) return exactSize(bytes)
  const power = Math.min(Math.floor(Math.log10(bytes) / 3), units.length)
  const unit = units[power - 1]!
  return new Intl.NumberFormat("en", { style: "unit", unit, maximumFractionDigits: 1 }).format(bytes / 1000 ** power)
}

// "1,234,567 bytes".
export const exactSize = (bytes: number): string => `${whole.format(bytes)} ${bytes === 1 ? "byte" : "bytes"}`

// Where the server gives the bytes of a content (apps/server/src/Content.ts). The address is on
// the web app's own origin, and names the content, so the page gets the version it shows.
// Without `type` the bytes come as a download. With the file's media type they come under that
// type, to show in the page; the server answers so only for pictures, PDF, sound and video.
export const contentAddress = (contentId: string, type?: string): string =>
  `/content/${encodeURIComponent(contentId)}${type === undefined ? "" : `?type=${encodeURIComponent(type)}`}`

// How much of a text file a page reads to show it, in bytes.
export const textShown = 64_000

// The start of a text file's bytes, read as UTF-8. `size` is the version's size, which says
// whether that is the whole file. A character cut in two at the end is left out; bytes that
// are no UTF-8 show as the replacement character.
export const readText = async (contentId: string, size: number): Promise<{ text: string; whole: boolean }> => {
  const whole = size <= textShown
  // An empty file has no first byte to ask for.
  if (size === 0) return { text: "", whole }
  const response = await fetch(contentAddress(contentId), { headers: { range: `bytes=0-${textShown - 1}` } })
  if (!response.ok) throw new Error(`The server answered ${response.status}.`)
  const bytes = new Uint8Array(await response.arrayBuffer()).subarray(0, textShown)
  return { text: new TextDecoder().decode(bytes, { stream: !whole }), whole }
}

// The name a downloaded file gets: the file's own name, the last in its path, exactly as the
// folder has it. The object's name can differ, since a person can rename the object in the app.
// A file that was never in a folder has only its object's name.
export const downloadName = (path: string | null, objectName: string): string =>
  path === null ? objectName : lastName(path)

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" })

// A version's modification time (UTC, to the second) in the reader's time zone.
export const modifiedTime = (modifiedAt: string): string => {
  const time = new Date(modifiedAt)
  return Number.isNaN(time.getTime()) ? modifiedAt : dateTime.format(time)
}

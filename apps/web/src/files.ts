// How a file's page writes a version's size and modification time, where it gets the version's
// bytes to download and to show (src/fileRows.tsx), and how a file is uploaded
// (src/uploadFile.tsx).
import { browserFetch } from "./replica.ts"
import { lastName } from "@knowledge-os/lake/File"
import { Predicate, Schema } from "effect"
import { api } from "./workspace.ts"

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
  api(`/content/${encodeURIComponent(contentId)}${type === undefined ? "" : `?type=${encodeURIComponent(type)}`}`)

// How much of a text file a page reads to show it, in bytes.
export const textShown = 64_000

// The start of a text file's bytes, read as UTF-8. `size` is the version's size, which says
// whether that is the whole file. A character cut in two at the end is left out; bytes that
// are no UTF-8 show as the replacement character.
export const readText = async (contentId: string, size: number): Promise<{ text: string; whole: boolean }> => {
  const whole = size <= textShown
  // An empty file has no first byte to ask for.
  if (size === 0) return { text: "", whole }
  const response = await browserFetch(contentAddress(contentId), { headers: { range: `bytes=0-${textShown - 1}` } })
  if (!response.ok) throw new Error(`The server answered ${response.status}.`)
  const bytes = new Uint8Array(await response.arrayBuffer()).subarray(0, textShown)
  return { text: new TextDecoder().decode(bytes, { stream: !whole }), whole }
}

// The name a downloaded file gets: the file's own name, the last in its path, exactly as the
// folder has it. The object's name can differ, since a person can rename the object in the app.
// A file that was never in a folder has only its object's name.
export const downloadName = (path: string | null, objectName: string): string =>
  path === null ? objectName : lastName(path)

const notSent = "The file didn't reach the server. Check that the server is running and the file is still where you picked it."

// What the server answers when an upload may repeat a file it has (apps/server/src/Upload.ts): up to five files,
// those with the same bytes first, and how many more there are.
export const Repeat = Schema.Struct({
  code: Schema.Literal("choice_required"),
  expectedContentId: Schema.String,
  more: Schema.Int,
  // Present, and true, only when the stored original of these bytes was lost or damaged and this upload put it back.
  originalRestored: Schema.optionalKey(Schema.Boolean),
  candidates: Schema.Array(Schema.Struct({
    id: Schema.String, name: Schema.String, path: Schema.NullOr(Schema.String), gone: Schema.Boolean, trashed: Schema.Boolean,
    contentId: Schema.String, size: Schema.Int, modifiedAt: Schema.String, sameContent: Schema.Boolean, earlierMatch: Schema.Boolean
  }))
})
export type Repeat = typeof Repeat.Type

// The first words of the question about a repeated upload: which case it is. When the upload brought back an original the
// server had lost, they say which original, what to choose, and where it may not be enough (the pipeline may have given up
// on the file while the original was missing, and is asked again in Operations).
export const repeatLead = (question: Repeat): string => {
  const first = question.candidates[0]
  if (!question.originalRestored) {
    return first?.sameContent ? "The same content is already here."
      : first?.earlierMatch ? "This content was here in an earlier version."
      : "A file of this name has other content."
  }
  const named = first?.name || "Untitled"
  const hint = " If the file still shows that its original could not be found, or that it changed while it was read, press Retry now in Operations."
  if (first?.sameContent || first?.earlierMatch) {
    const lost = first.sameContent ? `The stored original of ${named}` : `The stored original of an earlier version of ${named}`
    const back = first.sameContent ? "it" : "that version"
    // A retry reads the current original again, so it helps only when that one came back.
    const retry = first.sameContent ? hint : ""
    return first.trashed
      ? `${lost}, which is in the trash, was lost. This upload put ${back} back. The file is in the trash: press Cancel to leave it there.${retry}`
      : `${lost} was lost. This upload put ${back} back. Choose Keep existing to leave the file as it is.${retry}`
  }
  return "These bytes are the current or an earlier version of a file in the trash. Their stored original was lost, and this upload put it back. A file of this name has other content."
}

// Sends one file of this device to the server, which keeps its bytes and records it as a file of
// the Lake (apps/server/src/Upload.ts). Answers with the new file's ID once the server has
// recorded it; the file itself comes to this device by sync, as every change made on the server
// does. Where the server holds the same bytes, or a file first uploaded under this name, it records
// nothing and answers with the question instead; the person's choice goes back as `confirmed`
// (`action`, `expectedContentId`, and for a new version `fileId` and `baseContentId`). The browser
// reads the file from the disk as it sends it, with its name and its modification time. A failure
// is an error with its reason in words for the person.
export const uploadFile = async (file: File, confirmed: Readonly<Record<string, string>> = {}): Promise<{ readonly id: string } | { readonly repeat: Repeat }> => {
  const asked = new URLSearchParams({ name: file.name, modified: String(file.lastModified), ...confirmed })
  const response = await browserFetch(api(`/files?${asked}`), { method: "POST", body: file }).catch(() => {
    throw new Error(notSent)
  })
  const answer: unknown = await response.json().catch(() => undefined)
  if (response.ok && Predicate.hasProperty(answer, "id") && Predicate.isString(answer.id)) return { id: answer.id }
  if (response.status === 409 && Schema.is(Repeat)(answer)) return { repeat: answer }
  // A refusal of the server is retried by the person where the server says it is only busy (5xx).
  throw Object.assign(
    new Error(Predicate.hasProperty(answer, "message") && Predicate.isString(answer.message) ? answer.message : notSent),
    { status: response.status }
  )
}

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" })

// A version's modification time (UTC, to the second) in the reader's time zone.
export const modifiedTime = (modifiedAt: string): string => {
  const time = new Date(modifiedAt)
  return Number.isNaN(time.getTime()) ? modifiedAt : dateTime.format(time)
}

// What the page says above itself while the library cannot be written, and until when (T-436): the disk with the app's data or with the
// originals is away, is another one, is full or is closed to the app. The server answers `GET /configuration/storage`
// (apps/server/src/StorageWatch.ts); while the data's own disk is away no server runs, and the launcher answers the same (apps/updater).
import { Option, Schema } from "effect"

const Answer = Schema.Struct({
  troubles: Schema.Array(Schema.Struct({
    role: Schema.Literals(["data", "originals", "graph"]),
    reason: Schema.String,
    disk: Schema.NullOr(Schema.String),
    freeBytes: Schema.NullOr(Schema.Finite)
  })),
  restart: Schema.NullOr(Schema.Literals(["by_itself", "needed"]))
})
export type StorageAnswer = typeof Answer.Type
type Trouble = StorageAnswer["troubles"][number]

/** The answer, or undefined for anything else, such as the page itself that an earlier server gives at an address it does not know. */
export const readStorage = (value: unknown): StorageAnswer | undefined => Option.getOrUndefined(Schema.decodeUnknownOption(Answer)(value))

const holds: Record<Trouble["role"], string> = { data: "the app's data", originals: "your original files", graph: "the graph" }
const listed = (names: ReadonlyArray<string>) => names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`

const line = (trouble: Trouble, roles: ReadonlyArray<Trouble["role"]>): string => {
  const what = `with ${listed(roles.map((role) => holds[role]))}`
  const place = trouble.disk === null ? `The folder ${what}` : `The disk “${trouble.disk}” ${what}`
  const free = trouble.freeBytes === null ? "" : `: ${Math.floor(trouble.freeBytes / 1_000_000)} MB free`
  switch (trouble.reason) {
    case "missing": return `${place} is ${trouble.disk === null ? "not there. Put it back" : "not connected. Connect it"}, and the app goes on by itself.`
    case "another": return `Something else is in the place of ${place[0]!.toLowerCase()}${place.slice(1)}. The app writes nothing there. Connect the right disk, and the app goes on by itself.`
    case "older": return `An older copy of the library is in the place of ${place[0]!.toLowerCase()}${place.slice(1)}. The app writes nothing to it. Connect the right disk, and the app goes on by itself.`
    case "closed": return `The app is not allowed to write to ${place[0]!.toLowerCase()}${place.slice(1)}. Allow it again, and the app goes on by itself.`
    case "full": return `The disk ${trouble.disk === null ? "" : `“${trouble.disk}” `}${what} is full${free}. Make room on it, and the app goes on by itself.`
    case "silent": return `${place} does not answer. The app goes on by itself when it does.`
    default: return `${place} can't be used now. The app goes on by itself when it can.`
  }
}

/** One line for each thing that is wrong; two folders on one disk that is wrong are one. */
export const storageLines = (answer: StorageAnswer | undefined): ReadonlyArray<string> => {
  if (answer === undefined) return []
  const groups = new Map<string, Array<Trouble>>()
  for (const trouble of answer.troubles) {
    // Two folders of this Mac's own disk are named as such only for what is the disk's, its room.
    const key = trouble.disk === null && trouble.reason !== "full" ? trouble.role : JSON.stringify([trouble.disk, trouble.reason])
    groups.set(key, [...groups.get(key) ?? [], trouble])
  }
  const lines = [...groups.values()].map((group) => line(group[0]!, group.map((trouble) => trouble.role)))
  if (answer.troubles.some((trouble) => trouble.role !== "graph")) lines.push("New files wait until then.")
  if (answer.restart === "needed") return [...lines, "The app stopped saving when its disk could not be written. Start the app again once the disk is in order."]
  return answer.restart === "by_itself" && lines.length === 0 ? ["The app is starting again by itself, to go on saving. This takes a moment."] : lines
}

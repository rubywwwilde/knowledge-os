// The words and the shapes of the Inbox page (SPEC-101): what the server answers at `/graph/inbox` and `/graph/types/preview` is codes and
// numbers, and this file turns them into the page's sentences. A code the tables don't know is shown as the code itself, never dropped.
//
// The readers name the fields the server's contract has and ignore a field they don't know, so a field the server adds later doesn't
// break the page. Names, definitions and quotes are the owner's own text: the page shows them, nothing here logs them.
import { Schema } from "effect"
import { endedWords, reasonWords, unavailableWords } from "./graphRunWords.ts"

const Count = Schema.Finite

// ---- The inbox view -----------------------------------------------------------------------------------------------------------------

const End = Schema.Struct({ name: Schema.String, type: Schema.optionalKey(Schema.NullOr(Schema.String)) })

const Quote = Schema.Struct({
  text: Schema.String,
  name: Schema.optionalKey(Schema.NullOr(Schema.String)),
  endpoints: Schema.optionalKey(Schema.NullOr(Schema.Struct({ from: End, to: End }))),
  // From an earlier reading of its note: the entry has none in the latest readings, and the note may have changed since.
  earlier: Schema.optionalKey(Schema.Boolean)
})

const Similar = Schema.Struct({
  key: Schema.String,
  name: Schema.String,
  similarity: Schema.optionalKey(Schema.NullOr(Schema.Finite)),
  ruleHits: Schema.optionalKey(Schema.NullOr(Schema.Unknown))
})

export const Entry = Schema.Struct({
  entry: Schema.String,
  kind: Schema.String,
  level: Schema.optionalKey(Schema.NullOr(Schema.String)),
  parent: Schema.optionalKey(Schema.NullOr(Schema.String)),
  name: Schema.String,
  definition: Schema.optionalKey(Schema.NullOr(Schema.String)),
  forms: Schema.optionalKey(Schema.NullOr(Schema.Array(Schema.String))),
  origin: Schema.String,
  status: Schema.String,
  notes: Count,
  instances: Count,
  // The same counts over any earlier reading of each note, and the app's built-in type the entry's name meets (`file`, `folder`, `text`, `thing`).
  notesEver: Schema.optionalKey(Count),
  instancesEver: Schema.optionalKey(Count),
  builtin: Schema.optionalKey(Schema.NullOr(Schema.String)),
  mergedInto: Schema.optionalKey(Schema.NullOr(Schema.String)),
  quotes: Schema.optionalKey(Schema.NullOr(Schema.Array(Quote))),
  similar: Schema.optionalKey(Schema.NullOr(Schema.Array(Similar)))
})
export type Entry = typeof Entry.Type
export type QuoteOf = typeof Quote.Type
export type SimilarOf = typeof Similar.Type

const RegistryType = Schema.Struct({
  key: Schema.String,
  name: Schema.String,
  parent: Schema.optionalKey(Schema.NullOr(Schema.String)),
  // A system type, which a merge refuses (`merge_target_unknown`): the server leaves them out; one that comes marked is left out here.
  system: Schema.optionalKey(Schema.Boolean)
})

const RegistryLink = Schema.Struct({
  key: Schema.String,
  name: Schema.String,
  domain: Schema.optionalKey(Schema.NullOr(Schema.Array(Schema.String))),
  range: Schema.optionalKey(Schema.NullOr(Schema.Array(Schema.String))),
  system: Schema.optionalKey(Schema.Boolean)
})

/** The body of `GET /graph/inbox`: the view, or `available: false` with the reason. */
export const InboxAnswer = Schema.Struct({
  available: Schema.Boolean,
  reason: Schema.optionalKey(Schema.String),
  counts: Schema.optionalKey(Schema.Struct({
    pending: Count,
    deferred: Count,
    accepted: Count,
    mergedIntoType: Count
  })),
  entries: Schema.optionalKey(Schema.Array(Entry)),
  registry: Schema.optionalKey(Schema.Struct({
    version: Schema.optionalKey(Schema.NullOr(Schema.Union([Schema.String, Schema.Finite]))),
    objectTypes: Schema.Array(RegistryType),
    linkClasses: Schema.Array(RegistryLink)
  })),
  // The graph job in hand, if any: a decision waits for it.
  running: Schema.optionalKey(Schema.NullOr(Schema.String))
})
export type InboxAnswer = typeof InboxAnswer.Type

/** The body of `GET /graph/inbox/summary`. */
export const SummaryAnswer = Schema.Struct({
  available: Schema.Boolean,
  reason: Schema.optionalKey(Schema.String),
  pending: Schema.optionalKey(Count)
})
export type SummaryAnswer = typeof SummaryAnswer.Type

/** The body of `GET /graph/inbox/entries/:entry`: one entry of the view with its quotes and similar types, in an envelope. */
export const EntryAnswer = Schema.Struct({
  available: Schema.Boolean,
  reason: Schema.optionalKey(Schema.String),
  entry: Schema.optionalKey(Entry)
})

/** `200` of `POST /graph/inbox/decision`. */
export const DecisionDone = Schema.Struct({
  entry: Schema.String,
  status: Schema.String,
  openRelease: Schema.optionalKey(Schema.NullOr(Schema.Finite)),
  // Set by the server when the decision was written but the count of the open release could not be read after it: the page reads again.
  summaryStale: Schema.optionalKey(Schema.Boolean)
})

/** A refusal: `409` (or `400`, `502`) with the reason and what the server says of it. */
export const Refusal = Schema.Struct({
  reason: Schema.optionalKey(Schema.String),
  message: Schema.optionalKey(Schema.String),
  field: Schema.optionalKey(Schema.String),
  entry: Schema.optionalKey(Schema.String),
  usedBy: Schema.optionalKey(Schema.Unknown),
  operationId: Schema.optionalKey(Schema.String)
})
export type Refusal = typeof Refusal.Type

// ---- The price view -----------------------------------------------------------------------------------------------------------------

const ReleaseEntry = Schema.Struct({
  kind: Schema.String,
  key: Schema.optionalKey(Schema.NullOr(Schema.String)),
  name: Schema.optionalKey(Schema.NullOr(Schema.String)),
  alias: Schema.optionalKey(Schema.NullOr(Schema.String))
})

const Price = Schema.Struct({
  notes: Count,
  calls: Schema.optionalKey(Count),
  covers: Schema.optionalKey(Count),
  minutes: Schema.optionalKey(Schema.NullOr(Schema.Finite)),
  costUsd: Schema.NullOr(Schema.Finite),
  costFrom: Schema.optionalKey(Schema.NullOr(Schema.String))
})
export type Price = typeof Price.Type

/** The body of `GET /graph/types/preview`: the release, the fill from what was read and both prices, or `available: false`. */
export const PreviewAnswer = Schema.Struct({
  available: Schema.Boolean,
  reason: Schema.optionalKey(Schema.String),
  digest: Schema.optionalKey(Schema.String),
  route: Schema.optionalKey(Schema.String),
  spendCap: Schema.optionalKey(Schema.NullOr(Schema.Finite)),
  minLeftUsd: Schema.optionalKey(Schema.NullOr(Schema.Finite)),
  release: Schema.optionalKey(Schema.NullOr(Schema.Struct({
    number: Schema.optionalKey(Count),
    version: Schema.optionalKey(Schema.NullOr(Schema.Union([Schema.String, Schema.Finite]))),
    objectTypes: Schema.optionalKey(Count),
    linkClasses: Schema.optionalKey(Count),
    widens: Schema.optionalKey(Count),
    aliases: Schema.optionalKey(Count),
    byCode: Schema.optionalKey(Count),
    entries: Schema.optionalKey(Schema.Array(ReleaseEntry))
  }))),
  fill: Schema.optionalKey(Schema.Struct({
    contents: Schema.optionalKey(Count),
    objectsNew: Count,
    objectsUnsure: Schema.optionalKey(Count),
    objectsMatched: Count,
    links: Count,
    dates: Schema.optionalKey(Count)
  })),
  backfill: Schema.optionalKey(Price),
  press: Schema.optionalKey(Price),
  retypePool: Schema.optionalKey(Count),
  nothingToApply: Schema.optionalKey(Schema.Boolean)
})
export type PreviewAnswer = typeof PreviewAnswer.Type

// ---- Words for the cards ------------------------------------------------------------------------------------------------------------

const plural = (n: number, one: string, many: string): string => `${n} ${n === 1 ? one : many}`

/** The kind of an entry in words; a subtype names its parent when the registry gives the parent's name. */
export const kindWords = (entry: Pick<Entry, "kind" | "level" | "parent">, parentName?: string): string => {
  if (entry.kind === "link_type") return "link between things"
  if (entry.level === "subtype") return `subtype of ${parentName ?? entry.parent ?? "another type"}`
  return "type of thing"
}

/**
 * "Seen 5 times in 3 notes"; for an entry at zero in the latest readings, what the earlier readings saw, or that no note ever did.
 */
export const seenLine = (entry: Pick<Entry, "instances" | "notes" | "instancesEver" | "notesEver">): string => {
  if (entry.instances > 0) return `Seen ${plural(entry.instances, "time", "times")} in ${plural(entry.notes, "note", "notes")}`
  const notesEver = entry.notesEver ?? 0
  if (notesEver === 0) return "Not seen in any note so far."
  return `Not seen in the latest reading of any note. Earlier readings saw it ${plural(entry.instancesEver ?? 0, "time", "times")} in ${plural(notesEver, "note", "notes")}.`
}

/** Above the quotes of an entry at zero, when they come from earlier readings. */
export const earlierQuotesLine = "From earlier readings; the notes may have changed since:"

/** Whether an entry's quotes are from earlier readings (the module marks each one). */
export const quotesEarlier = (quotes: ReadonlyArray<QuoteOf> | null | undefined): boolean =>
  quotes !== null && quotes !== undefined && quotes.length > 0 && quotes.every((quote) => quote.earlier === true)

/** What an accepted entry waits for, and what a merged one adds. */
export const acceptedWords = "Accepted. It appears in your types after Apply."
export const mergedWords = (target: string): string => `Merged into ${target}. Its names are added to that type after Apply.`

/**
 * What a settled card (Ready to apply, Later) says (A3): under the name the seen line alone for an accepted or merged entry, with "for later · "
 * before it for a deferred one; below it, for an accepted or merged entry, what it waits for. The status is said once.
 */
export const settledWords = (
  entry: Pick<Entry, "status" | "instances" | "notes" | "instancesEver" | "notesEver">, target: string
): { readonly line: string; readonly after: string | undefined } => {
  const seen = seenLine(entry)
  if (entry.status === "accepted") return { line: seen, after: acceptedWords }
  if (entry.status === "merged") return { line: seen, after: mergedWords(target) }
  return { line: `for later · ${seen}`, after: undefined }
}

/** The built-in advice shows on a pending card only: once the owner has decided, it is gone. */
export const showsBuiltinAdvice = (entry: Pick<Entry, "status" | "builtin">): boolean =>
  entry.status === "pending" && typeof entry.builtin === "string" && entry.builtin !== ""

/** The advice on a card whose name is one of the app's built-in types. */
export const builtinAdvice = (builtin: string): string =>
  `The app already has the built-in type “${builtin}”. Things of this type come from the app itself, not from your notes, so we suggest Reject.`

/** Where an entry came from, when it is not the model; nothing for the model's own. */
export const originWords = (origin: string): string | undefined => {
  if (origin === "model") return undefined
  if (origin === "pack") return "from a pack"
  if (origin === "owner") return "added by you"
  if (origin === "code") return "suggested by the graph itself: an existing link type that no longer fits"
  return origin
}

/** An entry's quote line for a link: "from → to" above the quote. */
export const endpointsLine = (quote: QuoteOf): string | undefined =>
  quote.endpoints === undefined || quote.endpoints === null ? undefined : `${quote.endpoints.from.name} → ${quote.endpoints.to.name}`

/** Rejecting an entry of origin `code` withdraws Lake links: it needs the command line for now (SPEC-101, out of scope). */
export const rejectDisabledWords = "Rejecting this needs the command line for now"

export const rejectedNotice = (name: string): string => `Rejected ${name}. The model won't propose it again.`

/** An Undo of a reject that did not go through: the reason in words, on the notice itself. */
export const undoFailedWords = (words: string): string => `Could not undo the rejection. ${words}`

export const refreshFailedWords = "Could not refresh. The list may be out of date."

/** A read the server refused `graph_busy` (the graph's one slot was in use for the whole wait): busy, not unanswered. */
export const graphBusyReadWords = "The graph is busy for a moment. Try again shortly."
export const refreshBusyWords = "The graph is busy. The list may be a moment out of date."

export const graphRunningLine = "The graph is being updated. Decisions wait until it ends."

export const graphDidNotAnswer = "The graph didn't answer. Try again."

// A refusal of a decision, in words. `name_taken`, `definition_missing` and `domain_unknown` are the ones the card's Edit fields answer
// (SPEC-101, section 6).
const refusals: Readonly<Record<string, string>> = {
  name_taken: "A type with this name exists: rename it, or say it is the same as that type.",
  key_taken: "A type with this key exists: rename it, or say it is the same as that type.",
  definition_missing: "Give it a definition.",
  definition_too_long: "The definition is too long: at most 400 characters.",
  domain_unknown: "The examples don't say yet what this link connects. Decide later, or accept the types it connects first.",
  range_unknown: "The examples don't say yet what this link connects. Decide later, or accept the types it connects first.",
  parent_unknown: "The type this one belongs under isn't known yet. Accept that type first, or decide later.",
  entry_unknown: "This entry is no longer in the inbox.",
  entry_not_open: "This entry was decided already. The page is being refreshed.",
  entry_in_use: "Other entries depend on this one. Decide those first.",
  merge_target_unknown: "That type isn't there any more or can't be merged into.",
  merge_kind_mismatch: "A type of thing can't be merged into a link, or the other way round.",
  merge_into_itself: "An entry can't be merged into itself.",
  lake_needed: "This needs the command line for now.",
  preview_stale: "Something changed since these prices were shown.",
  backfill_over_limit: "More notes need reading than the price shown. Look at the new prices.",
  nothing_to_apply: "Nothing to apply.",
  in_use: "The graph is busy. Try again in a moment.",
  graph_busy: "The graph is busy. Try again in a moment.",
  graph_timeout: graphDidNotAnswer,
  graph_failed: graphDidNotAnswer,
  basis_too_long: "The reason is too long: at most 200 characters.",
  already_running: graphRunningLine,
  store_in_use: "Another graph job is using the store. Try again in a moment.",
  invalid_arguments: "The page sent something the graph could not read. Nothing was changed.",
  basis_missing: "Say why, in a few words.",
  person_not_asked: "The person was not asked first, so nothing was applied.",
  person_declined: "The person said no, so nothing was applied.",
  cap_too_small: "The spending limit is too small to read any note again. Apply without re-reading."
}

const generalRefusal = "The graph did not accept this. Nothing was changed."

/**
 * A refusal in words. The decision's own table first, then the graph run's words for the same codes (`graphRunWords.ts`), then one general
 * sentence: a raw code never reaches the person.
 */
export const refusalWords = (reason: string): string => {
  const own = refusals[reason]
  if (own !== undefined) return own
  const known = unavailableWords(reason)
  if (known !== reason) return known
  const ended = endedWords(reason)
  if (ended !== reason) return `The graph stopped this: ${ended}.`
  return generalRefusal
}

/** Whether a refusal means the graph is busy with a run: the page shows the run line. */
export const isBusy = (reason: string): boolean => reason === "graph_busy" || reason === "already_running" || reason === "in_use"

/** Why the inbox can't be read, in words; the graph's own reasons are the Update graph panel's. */
const unavailable: Readonly<Record<string, string>> = {
  graph_not_set_up: "The graph isn't set up for this workspace. Set it up with the four commands of the install guide, \"First start\", step 2; the files already here stay as they are, and the inbox will show what the graph proposes.",
  module_missing: "The graph module isn't installed with this server.",
  graph_data_dir_not_absolute: "The graph folder's setting must be a full path.",
  graph_timeout: graphDidNotAnswer,
  graph_failed: graphDidNotAnswer
}
export const unavailableLine = (reason: string): string => {
  const own = unavailable[reason]
  if (own !== undefined) return own
  const known = unavailableWords(reason)
  return known !== reason ? known : "The inbox can't be shown right now."
}

/** The Accept button's tooltip and the merge question. */
export const mergeQuestion = (name: string, target: string): string => `Merge ${name} into ${target}?`

/** The decision's own basis is the person's words; this is the line shown after one. */
export const countsLine = (counts: NonNullable<InboxAnswer["counts"]>): string =>
  `${counts.pending} to decide, ${counts.accepted + counts.mergedIntoType} ready to apply, ${counts.deferred} for later`

// ---- Words for Apply ----------------------------------------------------------------------------------------------------------------

export const dollars = (usd: number): string => {
  if (usd <= 0) return "$0.00"
  if (usd < 0.01) return "less than $0.01"
  return `$${usd.toFixed(2)}`
}

export const aboutDollars = (usd: number): string => (usd > 0 && usd < 0.01 ? dollars(usd) : `about ${dollars(usd)}`)

/** "at most $0.08"; a cap under one cent reads "less than $0.01" alone. */
export const atMostDollars = (usd: number): string => (usd > 0 && usd < 0.01 ? dollars(usd) : `at most ${dollars(usd)}`)

export const minutesWords = (minutes: number): string => {
  if (minutes < 1) return "under a minute"
  const rounded = Math.round(minutes)
  return `about ${rounded} ${rounded === 1 ? "minute" : "minutes"}`
}

/** What the release adds, one line per kind of change; nothing for what it doesn't touch. */
export const releaseLines = (release: NonNullable<PreviewAnswer["release"]>): ReadonlyArray<string> => {
  const lines: Array<string> = []
  const entries = release.entries ?? []
  const named = (kind: string): ReadonlyArray<string> =>
    entries.filter((e) => e.kind === kind).map((e) => e.name ?? e.key ?? "?")
  const types = named("object_type")
  const links = named("link_class")
  const aliases = entries.filter((e) => e.kind === "type_alias").map((e) => `${e.alias ?? "?"} (for ${e.key ?? "a type"})`)
  // One entry per new type of a link type's range, so the same link type comes many times: each name once.
  const widens = [...new Set(entries.filter((e) => e.kind === "widen").map((e) => e.key ?? "a link type"))]
  if (types.length > 0) lines.push(`New types: ${types.join(", ")}`)
  else if ((release.objectTypes ?? 0) > 0) lines.push(`${plural(release.objectTypes ?? 0, "new type", "new types")}`)
  if (links.length > 0) lines.push(`New link types: ${links.join(", ")}`)
  else if ((release.linkClasses ?? 0) > 0) lines.push(`${plural(release.linkClasses ?? 0, "new link type", "new link types")}`)
  if (aliases.length > 0) lines.push(`Other names from merges: ${aliases.join(", ")}`)
  else if ((release.aliases ?? 0) > 0) lines.push(`${plural(release.aliases ?? 0, "other name", "other names")} from merges`)
  if (widens.length > 0) lines.push(`Link types the graph made wider: ${widens.join(", ")}`)
  else if ((release.widens ?? 0) > 0) lines.push(`${plural(release.widens ?? 0, "link type", "link types")} the graph made wider`)
  return lines
}

/** What the fill from what was already read does: free, no model call. */
export const fillLine = (fill: NonNullable<PreviewAnswer["fill"]>): string =>
  `From what was already read: ${plural(fill.objectsNew, "new object", "new objects")}, ${fill.objectsMatched} matched, ` +
  `${plural(fill.links, "link", "links")}. No model calls, free.`

/** Way (a): no re-reading. Free now; what the next Update graph reads anyway; what stays as it was. */
export const noBackfillLines = (preview: PreviewAnswer): ReadonlyArray<string> => {
  const lines = ["Free now."]
  const press = preview.press
  const backfill = preview.backfill
  if (press !== undefined && press.notes > 0) {
    const covers = press.covers ?? 0
    const figures = [
      press.costUsd === null ? "price unknown" : aboutDollars(press.costUsd),
      ...(press.minutes === null || press.minutes === undefined ? [] : [minutesWords(press.minutes)])
    ]
    lines.push(
      `The next Update graph reads ${plural(press.notes, "note", "notes")} again anyway (${figures.join(", ")}). ` +
      `Of the ${backfill?.notes ?? 0} notes that need the new types, ${covers} will be read again then.`
    )
  }
  if (backfill !== undefined) {
    const stays = backfill.notes - (press?.covers ?? 0)
    if (stays > 0) lines.push(`${plural(stays, "note", "notes")} keep their old reading until they change.`)
  }
  return lines
}

/** True when the route is Harness and the apply's cap is below the least one pass needs: no note can be read again. */
export const capTooSmall = (preview: { readonly route?: string | null | undefined; readonly spendCap?: number | null | undefined; readonly minLeftUsd?: number | null | undefined }): boolean => {
  const least = preview.minLeftUsd ?? 0
  return preview.route === "harness" && preview.spendCap !== undefined && preview.spendCap !== null && least > 0 && preview.spendCap < least
}

/** Way (b): re-read the notes that miss the new types. About N model calls, the price, the time. */
export const backfillLines = (preview: PreviewAnswer): ReadonlyArray<string> => {
  const backfill = preview.backfill
  if (backfill === undefined) return []
  const lines: Array<string> = []
  const calls = backfill.calls ?? backfill.notes
  const time = backfill.minutes === null || backfill.minutes === undefined ? "" : `, ${minutesWords(backfill.minutes)}`
  lines.push(
    `About ${plural(calls, "model call", "model calls")} (more with retries), ` +
    `${backfill.costUsd === null ? "price unknown: this graph has no earlier run to estimate from" : `${aboutDollars(backfill.costUsd)}, estimated from this graph's earlier runs`}${time}.`
  )
  if (preview.route === "harness" && preview.spendCap !== undefined && preview.spendCap !== null) {
    // The cap is the whole apply's, all notes together.
    const cap = preview.spendCap
    lines.push(`${atMostDollars(cap).replace(/^./, (c) => c.toUpperCase())} for this apply.`)
    // `minLeftUsd`: the least of the cap that must be left for one pass to start, from the module's pins (the page does not copy it).
    const least = preview.minLeftUsd ?? 0
    const cost = backfill.costUsd
    if (least > 0 && cap < least) {
      lines.push(`The limit (${dollars(cap)}) is too small to read any note again.`)
    } else if (cost !== null && cost > cap - least) {
      const all = backfill.notes === 1 ? "the note is" : `all ${backfill.notes} notes are`
      lines.push(`The limit (${dollars(cap)}) may stop the apply before ${all} read again.`)
    }
  }
  if ((preview.press?.covers ?? 0) > 0) {
    lines.push(`${preview.press?.covers} of them will be read again by the next Update graph anyway.`)
  }
  return lines
}

export const noBackfillTitle = "Apply without re-reading"
export const backfillTitle = (notes: number): string => `Apply and re-read ${plural(notes, "note", "notes")}`

export const chooseWayButton = "Choose how to apply"
export const chooseWayHint = "Choose one of the ways above. Nothing is spent until you confirm."

/** The confirming button, naming the price. */
export const applyButtonWords = (way: "no_backfill" | "backfill" | undefined, preview: PreviewAnswer): string => {
  if (way === undefined) return chooseWayButton
  if (way === "no_backfill") return "Apply (free)"
  if (capTooSmall(preview)) return "Apply"
  const cost = preview.backfill?.costUsd
  if (cost === null || cost === undefined) return "Apply and spend (price unknown)"
  // A cap below the estimate is what can be spent, not the estimate.
  const cap = preview.route === "harness" ? preview.spendCap : undefined
  return cap !== undefined && cap !== null && cap < cost ? `Apply and spend ${atMostDollars(cap)}` : `Apply and spend ${aboutDollars(cost)}`
}

export const staleWords = "Something changed since these prices were shown."

// The apply job's run, as `GET /graph/run` reports it (SPEC-101, sections 3 and 4).
const applyPhases: Readonly<Record<string, string>> = {
  starting: "Starting",
  checking: "Checking what is to be applied",
  applying: "Writing the new types",
  backfilling: "Reading notes again"
}
export const applyPhaseWords = (phase: string): string => applyPhases[phase] ?? phase

/** The line after an apply: its outcome and, when there is one, the reason. */
export const applyOutcomeWords = (outcome: string): string => {
  const table: Readonly<Record<string, string>> = {
    done: "Done",
    done_with_refusals: "Done, some links were not accepted",
    not_done: "Done, some notes were not read again",
    stopped: "Stopped",
    refused: "Refused",
    failed: "Failed"
  }
  return table[outcome] ?? outcome
}

/** The figures of a finished apply (`last.counts` of `GET /graph/run`), in words, one per line; a figure the run didn't give is left out. */
export const applyResultLines = (counts: Readonly<Record<string, number>> | undefined, stopped?: string): ReadonlyArray<string> => {
  const lines: Array<string> = []
  if (counts !== undefined) {
    const n = (name: string): number | undefined => counts[name]
    const release = n("release")
    if (release !== undefined) lines.push(`Version ${release} of your types applied`)
    const added = n("fillsNew")
    const links = n("fillsLinks")
    const parts = [
      ...(added === undefined ? [] : [plural(added, "new object", "new objects")]),
      ...(links === undefined ? [] : [plural(links, "link", "links")])
    ]
    if (parts.length > 0) lines.push(`Filled from what was read: ${parts.join(", ")}`)
    const done = n("backfillsDone")
    if (done !== undefined) {
      const notDone = n("backfillsNotDone") ?? 0
      lines.push(`${plural(done, "note", "notes")} read again${notDone > 0 ? `, ${notDone} not done` : ""}`)
    }
    const requests = n("backfillRequests")
    if (requests !== undefined && requests > 0) lines.push(plural(requests, "model call", "model calls"))
    const refused = n("claimsRefused")
    if (refused !== undefined && refused > 0) lines.push(`${plural(refused, "link", "links")} the graph did not accept`)
    const cost = n("costUsd")
    if (cost !== undefined) lines.push(`Cost ${dollars(cost)}`)
  }
  if (stopped !== undefined) lines.push(`Stopped: ${reasonWords(stopped)}`)
  return lines
}

// ---- Grouping and the merge picker --------------------------------------------------------------------------------------------------

export interface Groups {
  readonly decide: ReadonlyArray<Entry>
  readonly ready: ReadonlyArray<Entry>
  readonly later: ReadonlyArray<Entry>
}

const byId = (a: Entry, b: Entry): number => (a.entry < b.entry ? -1 : a.entry > b.entry ? 1 : 0)

/** Entries with a sighting in the latest readings first (most notes, then entry ID), then those at zero (most notes ever, then entry ID). */
const byNotes = (a: Entry, b: Entry): number => {
  const seenA = a.instances > 0
  const seenB = b.instances > 0
  if (seenA !== seenB) return seenA ? -1 : 1
  if (seenA) return b.notes - a.notes || byId(a, b)
  return (b.notesEver ?? 0) - (a.notesEver ?? 0) || byId(a, b)
}

// An entry merged into another entry is part of that entry now; the server leaves it out, and so does the page.
const mergedIntoEntry = (e: Entry): boolean => e.status === "merged" && /^P-/.test(e.mergedInto ?? "")

/** The three sections of the page: to decide (pending, most notes first), ready to apply (accepted, or merged into a type), later. */
export const groupEntries = (entries: ReadonlyArray<Entry>): Groups => ({
  decide: entries.filter((e) => e.status === "pending").sort(byNotes),
  ready: entries.filter((e) => (e.status === "accepted" || e.status === "merged") && !mergedIntoEntry(e)).sort(byNotes),
  later: entries.filter((e) => e.status === "deferred").sort(byNotes)
})

export interface MergeOption {
  /** The registry key or the entry ID the merge sends. */
  readonly target: string
  readonly name: string
  readonly note: "similar" | "in the inbox" | undefined
}

const keep = (name: string, filter: string): boolean => filter === "" || name.toLowerCase().includes(filter.toLowerCase())

/**
 * The targets of "This is the same as…" for an entry: its similar types first, then every registry type of its kind, then the other open
 * entries of that kind. System types are left out (a merge into one is refused), and so is anything the entry's own kind can't take.
 */
export const mergeOptions = (
  entry: Pick<Entry, "entry" | "kind"> & { readonly similar?: Entry["similar"] | undefined },
  registry: NonNullable<InboxAnswer["registry"]> | undefined,
  entries: ReadonlyArray<Entry>,
  filter: string
): ReadonlyArray<MergeOption> => {
  const seen = new Set<string>()
  const out: Array<MergeOption> = []
  const add = (option: MergeOption) => {
    if (seen.has(option.target) || !keep(option.name, filter)) return
    seen.add(option.target)
    out.push(option)
  }
  const pool = registry === undefined
    ? []
    : entry.kind === "link_type"
    ? registry.linkClasses.filter((t) => t.system !== true).map((t) => ({ key: t.key, name: t.name }))
    : registry.objectTypes.filter((t) => t.system !== true).map((t) => ({ key: t.key, name: t.name }))
  const known = new Set(pool.map((t) => t.key))
  for (const s of entry.similar ?? []) if (known.has(s.key)) add({ target: s.key, name: s.name, note: "similar" })
  for (const t of pool) add({ target: t.key, name: t.name, note: undefined })
  for (const e of entries) {
    if (e.entry === entry.entry || e.kind !== entry.kind || e.status === "merged" || e.status === "rejected") continue
    add({ target: e.entry, name: e.name, note: "in the inbox" })
  }
  return out
}

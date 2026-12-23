// Where the year of a day comes from (SPEC-330, point 1). An assertion of the graph module stores the date as written, the reference
// date and its rule, and the quote; a day that an assertion made is shown with them, so that a year the graph computed is never taken for
// the author's. Pure: the web app (the graph's page, an object's page, a type's table) and the MCP tool `get_object` both decide here.

// What one assertion says of one day, as the queries read it. The four stored fields after `timeKind` are optional: a store without them
// has none, and the day is shown as it always was.
export interface DateAssertion {
  readonly assertionId: string
  // The property the day is a value of (the assertion's Relation).
  readonly propertyId: string | undefined
  readonly day: string
  readonly status: string
  readonly timeKind: string | undefined
  readonly validFrom: string | undefined
  readonly validTo: string | undefined
  readonly written: string | undefined
  readonly referenceDate: string | undefined
  // The stored name of the reference rule, such as "modified time (weak)".
  readonly rule: string | undefined
  readonly quote: string | undefined
}

// The stored name of a reference rule, turned into its code ("modified time (weak)" is `modified_time_weak`).
export const ruleCode = (name: string): string =>
  name.trim().toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "_").replace(/^_+|_+$/g, "")

// The code of what a year was inferred from, as a phrase a reader can follow; a code unknown here is shown as its words.
export const basisWords = (basis: string): string => {
  const known: Record<string, string> = {
    modified_time_weak: "from the file's last-change date, which is a weak guide",
    modified_time: "from the file's last-change date",
    document_date: "from a date written in the document",
    explicit: "from the text"
  }
  return known[basis] ?? `from ${basis.replaceAll("_", " ")}`
}

export const yearWords = (q: { readonly written: string; readonly year: number; readonly basis: string }): string =>
  `${q.written} · year ${q.year} inferred ${basisWords(q.basis)}`

const yearOf = (day: string | undefined): number | undefined => {
  const year = day === undefined ? undefined : /^(\d{4})-/.exec(day)?.[1]
  return year === undefined ? undefined : Number(year)
}

// The year is stated when a digit run of the date as written is that year, as the graph module reads it.
export const yearStated = (written: string, year: number): boolean =>
  (written.match(/\d+/g) ?? []).some((run) => Number(run) === year)

// The sentence gives no time: time kind "holds at", and "Valid from" equal to "Reference date". Its date as written then belongs to the
// row's date value; in every other row it belongs to the range.
export const noTimeInSentence = (a: DateAssertion): boolean =>
  a.timeKind === "holds at" && a.validFrom !== undefined && a.validFrom === a.referenceDate

const shortQuote = (quote: string): string => {
  const chars = [...quote.replace(/\s+/g, " ").trim()]
  return chars.length > 80 ? `${chars.slice(0, 80).join("")}…` : chars.join("")
}

// The writing of a date, and what to say of the years its days stand in. A year that no digit run of the writing states is computed:
// from the reference date when the rule names one, else the words say only that it is computed.
const writing = (written: string, years: ReadonlyArray<number>, rule: string | undefined): string => {
  const computed = [...new Set(years)].filter((year) => !yearStated(written, year))
  if (computed.length === 0) return written
  const code = rule === undefined ? "none" : ruleCode(rule)
  const label = computed.length > 1 ? `years ${computed.join(" and ")}` : `year ${computed[0]}`
  return code === "none" ? `${written} · ${label} computed` : `${written} · ${label} inferred ${basisWords(code)}`
}

// A stored text is its words; any other stored value is its name. The one reader of the date fields, for the graph's page and the queries.
export const fieldText = (object: { readonly name: string; readonly text: string | null } | undefined): string | undefined =>
  object === undefined ? undefined : object.text ?? (object.name === "" ? undefined : object.name)

const yearsOf = (...days: Array<string | undefined>): Array<number> =>
  days.map(yearOf).filter((year): year is number => year !== undefined)

// The words after a day that is the date value of an assertion; undefined when the assertion has nothing to say.
export const valueWords = (a: DateAssertion): string | undefined => {
  if (noTimeInSentence(a)) return a.written === undefined ? undefined : writing(a.written, yearsOf(a.day), a.rule)
  // The writing belongs to the range: the value's own is not stored. The page shows the quote, and does not guess.
  if (a.written === undefined && a.quote === undefined) return undefined
  const year = yearOf(a.day)
  return [a.quote === undefined ? undefined : `“${shortQuote(a.quote)}”`, year === undefined ? undefined : `year ${year} may be inferred`]
    .filter((part) => part !== undefined).join(" · ") || undefined
}

// The words after the range of the assertion's row; undefined when it has nothing to say.
export const rangeWords = (a: DateAssertion): string | undefined => {
  if (noTimeInSentence(a)) return a.rule === undefined || ruleCode(a.rule) === "none" ? undefined : basisWords(ruleCode(a.rule))
  return a.written === undefined ? undefined : writing(a.written, yearsOf(a.validFrom, a.validTo), a.rule)
}

// The assertions that make one day of one property: not withdrawn, of that property and of that day.
export const supporting = (
  assertions: ReadonlyArray<DateAssertion>,
  propertyId: string,
  day: string
): ReadonlyArray<DateAssertion> =>
  assertions.filter((a) => a.status !== "withdrawn" && a.propertyId === propertyId && a.day === day)

// The words of a day, each once, in the order of the assertions; empty when no assertion supports it or none has anything to say.
export const dayWords = (assertions: ReadonlyArray<DateAssertion>, propertyId: string, day: string): ReadonlyArray<string> => {
  const words: Array<string> = []
  for (const a of supporting(assertions, propertyId, day)) {
    const text = valueWords(a)
    if (text !== undefined && !words.includes(text)) words.push(text)
  }
  return words
}

export type YearComputed = "yes" | "no" | "unknown"

export interface DayBasis {
  readonly written?: string
  readonly rule?: string
  readonly yearComputed: YearComputed
}

// What `get_object` gives beside a day: one entry for each different (date as written, rule, year computed) of the assertions that
// support it; empty where none does.
export const dayBasis = (assertions: ReadonlyArray<DateAssertion>, propertyId: string, day: string): ReadonlyArray<DayBasis> => {
  const entries: Array<DayBasis> = []
  for (const a of supporting(assertions, propertyId, day)) {
    const year = yearOf(day)
    const yearComputed: YearComputed = !noTimeInSentence(a) || a.written === undefined || year === undefined
      ? "unknown"
      : yearStated(a.written, year)
      ? "no"
      : "yes"
    // The writing is the day's own only in a sentence with no time; otherwise it belongs to the range.
    const entry: DayBasis = {
      ...(a.written === undefined || !noTimeInSentence(a) ? {} : { written: a.written }),
      ...(a.rule === undefined ? {} : { rule: ruleCode(a.rule) }),
      yearComputed
    }
    if (a.written === undefined && a.rule === undefined) continue
    if (!entries.some((known) => known.written === entry.written && known.rule === entry.rule && known.yearComputed === yearComputed)) {
      entries.push(entry)
    }
  }
  return entries
}

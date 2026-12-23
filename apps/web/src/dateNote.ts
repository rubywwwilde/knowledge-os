// The words beside a date value in a field (SPEC-330, point 1): where its year comes from, when an assertion of the graph made the day.
// A day that a person typed or changed has no such assertion and has no words. In a table cell the words may be cut by its width, and
// the whole text stands in the cell's title.
import { type DateAssertion, dayWords } from "@knowledge-os/lake/DateBasis"

export interface DateNote {
  readonly text: string
  readonly title: string
  readonly clipped: boolean
}

export const dateNote = (
  assertions: ReadonlyArray<DateAssertion>,
  propertyId: string,
  day: string,
  place: "sheet" | "cell"
): DateNote | undefined => {
  const text = dayWords(assertions, propertyId, day).join(" · ")
  return text === "" ? undefined : { text, title: text, clipped: place === "cell" }
}

// The assertions that made a day (SPEC-330, point 1).
import { type DateAssertion, fieldText } from "../DateBasis.ts"
import { query } from "./query.ts"

const ASSERTION_TYPE = "Assertion"
// The Assertion fields read; the last four are stored by newer runs only.
const REQUIRED = ["Subject", "Relation", "Date"] as const
const OPTIONAL = ["Assertion status", "Time kind", "Valid from", "Valid to", "Date as written", "Reference date", "Reference rule", "Quote"] as const

// Every assertion about the object that has a date value, with what it stored of that date. Empty when the Lake has no Assertion type,
// or none about the object. Pure reads of this device's tables, like the other queries.
export const assertionsAbout = query("assertionsAbout", (read, subjectId: string): ReadonlyArray<DateAssertion> => {
  const type = read.thingTypes().find((each) => each.name === ASSERTION_TYPE)
  if (type === undefined) return []
  const fields = new Map(read.fieldsOf([type.id]).map((field) => [field.name, field.id]))
  if (REQUIRED.some((name) => !fields.has(name))) return []
  const place = read.placeOf(fields.get("Subject")!)
  if (place === undefined) return []
  // The Subject property names the place of the subjects; seen from a subject, the assertions are listed by its partner.
  const partner = read.placesOf(place.relationClassId)[1 - place.place]
  if (partner === undefined) return []
  const found: Array<DateAssertion> = []
  for (const { object: assertion } of read.valuesOfProperty(subjectId, partner)) {
    if (assertion.trashed) continue
    // One read of the assertion's values, then each field by its property.
    const shown = read.valuesOf(assertion)
    const byProperty = new Map([...shown.fields, ...shown.extra].map((entry) => [entry.property.id, entry.values]))
    const first = (name: string) => {
      const id = fields.get(name)
      return id === undefined ? undefined : byProperty.get(id)?.[0]?.object
    }
    const day = first("Date")
    if (day === undefined || day.trashed) continue
    const get = (name: (typeof OPTIONAL)[number]) => fieldText(first(name))
    found.push({
      assertionId: assertion.id,
      propertyId: first("Relation")?.id,
      day: day.name,
      status: get("Assertion status") ?? "current",
      timeKind: get("Time kind"),
      validFrom: get("Valid from"),
      validTo: get("Valid to"),
      written: get("Date as written"),
      referenceDate: get("Reference date"),
      rule: get("Reference rule"),
      quote: get("Quote")
    })
  }
  return found
})

// The graph view's model (SPEC-098, "The model"): a pure function over the results of exported Lake
// queries. The page feeds it from `live()` (graphPage.tsx); vitest feeds it from `store.run` in Node
// (model.test.ts). It touches no runtime and writes nothing.
//
// A node is an individual object; an edge is a link between two of them. Assertions are not nodes:
// the dates and states of a link's assertions ride on its edge, and each node's dated history lists
// the assertions whose Subject it is.
import * as Queries from "@knowledge-os/lake/queries"
import type { LakeObject, Named, TypeRow, Value } from "@knowledge-os/lake/queries"
import { type DateAssertion, dayWords, fieldText, rangeWords, valueWords } from "@knowledge-os/lake/DateBasis"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import type { live } from "../lake/live.ts"

// How a read goes: `live` in the page, `store.run` in Node. The two have the same shape.
export type Reader = typeof live

export type Reads = ReadonlyArray<{ readonly id: string; readonly values: ReadonlyArray<Value> }>

export const ASSERTION_TYPE_NAME = "Assertion"
// The ten fields of an Assertion that the view reads, found by name within the type's own fields.
export const ASSERTION_FIELDS = [
  "Subject", "Relation", "Object", "Number", "Date", "Text", "Valid from", "Valid to", "Time kind", "Assertion status"
] as const
// SPEC-330: the four fields that say where a day's year comes from. A store of an older run has none of them, and keeps its History as it was.
export const ASSERTION_DATE_FIELDS = ["Date as written", "Reference date", "Reference rule", "Quote"] as const
export type AssertionField = typeof ASSERTION_FIELDS[number] | typeof ASSERTION_DATE_FIELDS[number]

// The types the graph module writes for its own use: hidden by default (group "System").
export const SYSTEM_TYPE_NAMES: ReadonlySet<string> = new Set([
  "Assertion", "State", "Assertion status", "Time kind", "Date precision", "Reference rule", "System work",
  "kos-graph test lake", "kos-graph separate test lake"
])

// Hidden by default (group "System"): the built-in text, file and folder types, every type under one of
// them, and the types of `SYSTEM_TYPE_NAMES`. The page's type filter and the model use this one rule.
export const hiddenRule = (thingTypes: ReadonlyArray<TypeRow>): ((typeId: string) => boolean) => {
  const byId = new Map(thingTypes.map((type) => [type.id, type]))
  const known = new Map<string, boolean>()
  const compute = (typeId: string): boolean => {
    const seen = new Set<string>()
    for (let id: string | null | undefined = typeId; id !== undefined && id !== null && !seen.has(id); id = byId.get(id)?.supertypeId) {
      seen.add(id)
      if (id === SystemTypeId.text || id === SystemTypeId.file || id === SystemTypeId.folder) return true
      if (SYSTEM_TYPE_NAMES.has(byId.get(id)?.name ?? "")) return true
    }
    return false
  }
  return (typeId) => {
    let hidden = known.get(typeId)
    if (hidden === undefined) known.set(typeId, (hidden = compute(typeId)))
    return hidden
  }
}

export const hiddenByDefault = (typeId: string, thingTypes: ReadonlyArray<TypeRow>): boolean => hiddenRule(thingTypes)(typeId)

// The focus object, read live: an individual object not in the trash, whatever its type.
export const readFocus = (read: Reader, id: string): LakeObject | undefined => {
  const focus = read(Queries.individual, id)
  return focus !== undefined && !focus.trashed ? focus : undefined
}

export type ValueKind = "objects" | "numbers" | "dates" | "texts"

export const valueKindFrom = (expected: ReadonlyArray<string>): ValueKind =>
  expected.includes(SystemTypeId.number)
    ? "numbers"
    : expected.includes(SystemTypeId.date)
    ? "dates"
    : expected.includes(SystemTypeId.text)
    ? "texts"
    : "objects"

// ---------------------------------------------------------------------------------------------
// What the model is given.

export interface ModelInput {
  readonly individuals: ReadonlyArray<LakeObject>
  readonly thingTypes: ReadonlyArray<TypeRow>
  readonly properties: ReadonlyArray<Named>
  // The expected types of each property.
  readonly expected: ReadonlyMap<string, ReadonlyArray<string>>
  // `valuesOfPropertyOnAll` of each property of objects that the relation reads cover.
  readonly relationReads: ReadonlyMap<string, Reads>
  // The same for each property of dates that is not an Assertion field.
  readonly dateReads: ReadonlyMap<string, Reads>
  // The Assertion type, when the Lake has it with all its fields.
  readonly assertion: { readonly typeId: string; readonly reads: ReadonlyMap<AssertionField, Reads> } | undefined
  // What was read, for the tests: the properties of the relation reads.
  readonly relationProperties: ReadonlyArray<string>
  // The live (not trashed) individuals of the snapshot. An Assertion that is not among them is gone,
  // and its claim is left out: trashing an object does not trash its relations, so its field values stay.
  readonly alive: ReadonlySet<string>
}

// The properties to read, decided from what comes before them (the page reads in two steps).
export interface ReadPlan {
  readonly relationProperties: ReadonlyArray<string>
  readonly dateProperties: ReadonlyArray<string>
  readonly assertionType: string | undefined
  readonly assertionFields: ReadonlyMap<AssertionField, string>
}

export const planReads = (
  thingTypes: ReadonlyArray<TypeRow>,
  properties: ReadonlyArray<Named>,
  expected: ReadonlyMap<string, ReadonlyArray<string>>,
  assertionRecords: ReadonlyArray<string>,
  assertionFieldObjects: ReadonlyArray<Named>,
  assertionType: string | undefined
): ReadPlan => {
  const kindOf = (id: string) => valueKindFrom(expected.get(id) ?? [])
  const own = new Set(assertionRecords)
  const ownNames = new Set(assertionFieldObjects.filter((field) => own.has(field.id)).map((field) => field.name))
  const fields = new Map<AssertionField, string>()
  for (const name of [...ASSERTION_FIELDS, ...ASSERTION_DATE_FIELDS]) {
    // A field recorded on the type itself comes before one that it inherits: a person may have their own "Subject" on every thing.
    const named = assertionFieldObjects.filter((field) => field.name === name)
    // The four date fields were added later: a store from an older run has none of its own, and then a person's field of the
    // same name stays the person's.
    const mine = named.find((field) => own.has(field.id))
    const found = (ASSERTION_DATE_FIELDS as ReadonlyArray<string>).includes(name) ? mine : mine ?? named[0]
    if (found !== undefined) fields.set(name, found.id)
  }
  const complete = assertionType !== undefined && ASSERTION_FIELDS.every((name) => fields.has(name))
  const kindByName = new Map<string, ValueKind>()
  for (const property of properties) if (!kindByName.has(property.name)) kindByName.set(property.name, kindOf(property.id))
  const relationProperties: Array<string> = []
  const dateProperties: Array<string> = []
  const ownIds = new Set([...own, ...fields.values()])
  for (const property of properties) {
    const kind = kindOf(property.id)
    if (kind === "dates") {
      if (!ownIds.has(property.id)) dateProperties.push(property.id)
      continue
    }
    if (kind !== "objects") continue
    if (ownIds.has(property.id)) continue
    if (property.name.endsWith(" of")) {
      const base = property.name.slice(0, -3)
      if (ownNames.has(base) && assertionType !== undefined) continue
      const baseKind = kindByName.get(base)
      if (baseKind !== undefined && baseKind !== "objects") continue
    }
    relationProperties.push(property.id)
  }
  void thingTypes
  return { relationProperties, dateProperties, assertionType: complete ? assertionType : undefined, assertionFields: fields }
}

// Where the nodes come from (Amendment 1). The page never reads `elementsOf(#thing)` live: on the
// assertion density that is mostly the Assertions' text values, and every Lake change reruns it.
export interface NodeSource {
  // Whether the type with this key is switched on in the type filter: only those are read live.
  readonly isOn: (typeKey: string) => boolean
  // `elementsOf(#thing)` as read once, at the page's opening or at "Refresh". It gives the objects of
  // the switched-off types and of no type.
  readonly snapshot: ReadonlyArray<LakeObject>
  // The focus object, read live.
  readonly focus: LakeObject | undefined
  // Step B (Amendment 1): the ten Assertion field reads, as read once at the opening or at "Refresh"
  // (see `readAssertionSnapshot`). Absent, they are read live.
  readonly assertionReads?: ReadonlyMap<AssertionField, Reads> | undefined
  // Called with each read's label and its time in ms, for the speed check.
  readonly timed?: ((label: string, ms: number) => void) | undefined
}

const BUILT_INS: ReadonlyMap<string, string> = new Map([
  [SystemTypeId.text, "Text"], [SystemTypeId.file, "File"], [SystemTypeId.folder, "Folder"]
])

// The type an object shows: the first type people made, else a built-in one, else none.
export const shownTypeKey = (object: LakeObject, madeTypes: ReadonlySet<string>): string =>
  object.typeIds.find((typeId) => madeTypes.has(typeId)) ?? object.typeIds.find((typeId) => BUILT_INS.has(typeId)) ?? NO_TYPE

// Reads everything the model needs through `read`.
export const readModelInput = (baseRead: Reader, source: NodeSource): ModelInput => {
  const timed = source.timed
  const read = (timed === undefined ? baseRead : ((query: { key: string }, ...args: Array<unknown>) => {
    const started = performance.now()
    const result = (baseRead as (...all: Array<unknown>) => unknown)(query, ...args)
    timed(`${query.key}${args.length > 0 ? ` ${String(args[0]).slice(-6)}` : ""}`, performance.now() - started)
    return result
  })) as Reader
  const thingTypes = read(Queries.thingTypes)
  const madeTypes = new Set(thingTypes.map((type) => type.id))
  // The types read live: each switched-on type that has no switched-on type above it, since
  // `elementsOf(T)` holds T's subtypes too.
  const parentOf = new Map(thingTypes.map((type) => [type.id, type.supertypeId]))
  const candidates = [...thingTypes.map((type) => type.id), ...BUILT_INS.keys()].filter(source.isOn)
  const readSet = new Set(candidates)
  const aboveRead = (id: string): boolean => {
    for (let up = parentOf.get(id); up !== undefined && up !== null; up = parentOf.get(up)) if (readSet.has(up)) return true
    return false
  }
  const live = new Map<string, LakeObject>()
  for (const id of candidates) {
    if (aboveRead(id)) continue
    for (const object of read(Queries.elementsOf, id)) if (!live.has(object.id)) live.set(object.id, object)
  }
  // The objects of no type come from the snapshot (and from live relation reads, below).
  const liveOn = (key: string) => key !== NO_TYPE && source.isOn(key)
  const individuals = new Map<string, LakeObject>()
  const alive = new Set<string>()
  // Placed by shown type: an object whose shown type is switched off is dropped.
  for (const object of live.values()) alive.add(object.id)
  for (const object of live.values()) if (liveOn(shownTypeKey(object, madeTypes))) individuals.set(object.id, object)
  // The snapshot fills in the types that are off, and the objects of no type.
  for (const object of source.snapshot) {
    if (!object.trashed) alive.add(object.id)
    if (individuals.has(object.id)) continue
    if (!liveOn(shownTypeKey(object, madeTypes))) individuals.set(object.id, object)
  }
  if (source.focus !== undefined && !individuals.has(source.focus.id)) individuals.set(source.focus.id, source.focus)
  const properties = read(Queries.properties)
  const expected = new Map<string, ReadonlyArray<string>>()
  for (const property of properties) expected.set(property.id, read(Queries.expectedTypesOf, property.id))
  const assertionTypeRow = thingTypes.find((type) => type.name === ASSERTION_TYPE_NAME)
  const assertionTypeId = assertionTypeRow?.id
  const records = assertionTypeId === undefined ? [] : read(Queries.recordsOn, assertionTypeId).map((record) => record.object.id)
  const fieldObjects: ReadonlyArray<Named> = assertionTypeId === undefined ? [] : read(Queries.fieldsOf, assertionTypeId)
  const plan = planReads(thingTypes, properties, expected, records, fieldObjects, assertionTypeId)
  const relationReads = new Map<string, Reads>()
  for (const id of plan.relationProperties) relationReads.set(id, read(Queries.valuesOfPropertyOnAll, id))
  const dateReads = new Map<string, Reads>()
  for (const id of plan.dateProperties) dateReads.set(id, read(Queries.valuesOfPropertyOnAll, id))
  let assertion: ModelInput["assertion"]
  if (plan.assertionType !== undefined) {
    const reads = new Map<AssertionField, Reads>()
    for (const [name, id] of plan.assertionFields) {
      reads.set(name, source.assertionReads === undefined ? read(Queries.valuesOfPropertyOnAll, id) : (source.assertionReads.get(name) ?? []))
    }
    assertion = { typeId: plan.assertionType, reads }
  }
  // An object of no type that a live relation read gives as a value appears at once.
  for (const reads of relationReads.values()) {
    for (const entry of reads) {
      for (const value of entry.values) {
        const object = value.object
        if (individuals.has(object.id) || object.trashed || !object.typeIds.includes(SystemTypeId.thing)) continue
        if (shownTypeKey(object, madeTypes) === NO_TYPE) individuals.set(object.id, object)
      }
    }
  }
  return {
    individuals: [...individuals.values()], thingTypes, properties, expected, relationReads, dateReads, assertion,
    relationProperties: plan.relationProperties, alive
  }
}

// The ten Assertion field reads, once (step B): the page takes them at its opening and at "Refresh", outside
// any computation, so a Lake change does not rerun them.
export const readAssertionSnapshot = (read: Reader): ReadonlyMap<AssertionField, Reads> => {
  const thingTypes = read(Queries.thingTypes)
  const properties = read(Queries.properties)
  const expected = new Map<string, ReadonlyArray<string>>()
  for (const property of properties) expected.set(property.id, read(Queries.expectedTypesOf, property.id))
  const assertionTypeId = thingTypes.find((type) => type.name === ASSERTION_TYPE_NAME)?.id
  const records = assertionTypeId === undefined ? [] : read(Queries.recordsOn, assertionTypeId).map((record) => record.object.id)
  const fieldObjects: ReadonlyArray<Named> = assertionTypeId === undefined ? [] : read(Queries.fieldsOf, assertionTypeId)
  const plan = planReads(thingTypes, properties, expected, records, fieldObjects, assertionTypeId)
  const reads = new Map<AssertionField, Reads>()
  if (plan.assertionType !== undefined) {
    for (const [name, id] of plan.assertionFields) reads.set(name, read(Queries.valuesOfPropertyOnAll, id))
  }
  return reads
}

// ---------------------------------------------------------------------------------------------
// What the model gives.

export type EdgeState = "current" | "contradicted" | "ended"

export interface GraphNode {
  readonly id: string
  readonly label: string
  // The type it shows: a type's ID, "#text", "#file" or "#folder", or NO_TYPE.
  readonly typeKey: string
  // Hidden by default: group "System".
  readonly system: boolean
  // Its dates, sorted; empty when it has none.
  readonly dates: ReadonlyArray<string>
  // SPEC-330: for a date that assertions made, where its year comes from, as words; a day no assertion made is not here.
  readonly dateWords?: Readonly<Record<string, ReadonlyArray<string>>>
  // A date of it is contradicted: the panel marks it "in dispute".
  readonly inDispute: boolean
}

export interface Interval {
  // YYYY-MM-DD, or null for an open end.
  readonly from: string | null
  readonly to: string | null
}

export interface GraphEdge {
  readonly id: string
  readonly source: string
  readonly target: string
  readonly linkType: string
  readonly state: EdgeState
  readonly relationBacked: boolean
  // Null when the edge has no non-withdrawn assertion.
  readonly interval: Interval | null
}

export interface LinkType {
  readonly key: string
  readonly name: string
  readonly count: number
}

export interface TypeEntry {
  readonly key: string
  readonly name: string
  readonly system: boolean
  readonly count: number
}

export interface HistoryRow {
  readonly assertionId: string
  // The link or value class, or "type: <name>" for a membership.
  readonly what: string
  readonly value: string
  readonly interval: Interval | null
  readonly status: string
  readonly withdrawn: boolean
  readonly validFrom: string | null
  // SPEC-330: where the year of the row's date value, and of its range, comes from; absent when the store says nothing of it.
  readonly valueWords?: string
  readonly rangeWords?: string
}

export const NO_TYPE = "#none"
export const NO_TYPE_NAME = "No type"

export interface GraphModel {
  readonly nodes: ReadonlyMap<string, GraphNode>
  readonly edges: ReadonlyArray<GraphEdge>
  readonly linkTypes: ReadonlyArray<LinkType>
  readonly types: ReadonlyArray<TypeEntry>
  readonly history: ReadonlyMap<string, ReadonlyArray<HistoryRow>>
  // The link-type name of each property it reads, for the tests and the panel.
  readonly hasAssertions: boolean
  // Counts for the invented world's checks.
  readonly relationEdges: number
  readonly assertionEdges: { readonly contradicted: number; readonly ended: number }
}

const cmp = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0)

interface Fact {
  readonly id: string
  readonly subject: string | undefined
  readonly relation: LakeObject | undefined
  readonly object: string | undefined
  readonly objectName: string
  readonly number: string | undefined
  readonly date: string | undefined
  readonly text: string | undefined
  readonly validFrom: string | undefined
  readonly validTo: string | undefined
  readonly timeKind: string | undefined
  readonly status: string
  readonly written: string | undefined
  readonly referenceDate: string | undefined
  readonly rule: string | undefined
  readonly quote: string | undefined
}

const firstOf = (map: Map<string, ReadonlyArray<Value>>, id: string) => map.get(id)?.[0]?.object

const indexReads = (reads: Reads | undefined): Map<string, ReadonlyArray<Value>> => {
  const map = new Map<string, ReadonlyArray<Value>>()
  if (reads !== undefined) for (const entry of reads) map.set(entry.id, entry.values)
  return map
}

interface PropertyInfo {
  readonly id: string
  readonly name: string
  readonly index: number
  readonly hasExpected: boolean
}

interface LinkInfo {
  readonly key: string
  readonly name: string
  // The property whose holder is the edge's source.
  readonly named: string
  readonly properties: ReadonlyArray<string>
}

const intervalOf = (facts: ReadonlyArray<Fact>): Interval | null => {
  const live = facts.filter((fact) => fact.status !== "withdrawn")
  if (live.length === 0) return null
  let from: string | null = null
  let to: string | null = null
  let openFrom = false
  let openTo = false
  for (const fact of live) {
    if (fact.validFrom === undefined) openFrom = true
    else if (from === null || fact.validFrom < from) from = fact.validFrom
    if (fact.validTo === undefined) openTo = true
    else if (to === null || fact.validTo > to) to = fact.validTo
  }
  return { from: openFrom ? null : from, to: openTo ? null : to }
}

const shortText = (text: string): string => {
  const chars = [...text]
  return chars.length > 80 ? `${chars.slice(0, 80).join("")}…` : text
}

export const nameOfObject = (object: LakeObject): string => object.name || object.text || "Untitled"

export const buildGraphModel = (input: ModelInput): GraphModel => {
  // Nodes.
  const thingTypeNames = new Map(input.thingTypes.map((type) => [type.id, type.name]))
  const nodes = new Map<string, GraphNode>()
  const typeCounts = new Map<string, { name: string; system: boolean; count: number }>()
  const hiddenType = hiddenRule(input.thingTypes)
  const builtIns = new Map<string, string>([[SystemTypeId.text, "Text"], [SystemTypeId.file, "File"], [SystemTypeId.folder, "Folder"]])
  for (const object of input.individuals) {
    if (object.trashed) continue
    const made = object.typeIds.find((typeId) => thingTypeNames.has(typeId))
    const builtIn = object.typeIds.find((typeId) => builtIns.has(typeId))
    const typeKey = made ?? builtIn ?? NO_TYPE
    const typeName = made !== undefined ? thingTypeNames.get(made)! : builtIn !== undefined ? builtIns.get(builtIn)! : NO_TYPE_NAME
    const system = typeKey !== NO_TYPE && hiddenType(typeKey)
    nodes.set(object.id, { id: object.id, label: nameOfObject(object), typeKey, system, dates: [], dateWords: {}, inDispute: false })
    const entry = typeCounts.get(typeKey)
    if (entry === undefined) typeCounts.set(typeKey, { name: typeName, system, count: 1 })
    else {
      entry.count++
      entry.system ||= system
    }
  }

  // Properties and link types.
  const expectedOf = (id: string) => input.expected.get(id) ?? []
  const infos = new Map<string, PropertyInfo>()
  input.properties.forEach((property, index) =>
    infos.set(property.id, { id: property.id, name: property.name, index, hasExpected: expectedOf(property.id).length > 0 })
  )
  // Partners: two properties that share relation IDs.
  const readsOfRelations = new Map<string, Map<string, { holder: string; value: string }>>()
  const firstRelation = new Map<string, string>()
  for (const [propertyId, reads] of input.relationReads) {
    const byRelation = new Map<string, { holder: string; value: string }>()
    for (const entry of reads) {
      for (const value of entry.values) {
        if (value.object.trashed) continue
        byRelation.set(value.relationId, { holder: entry.id, value: value.object.id })
        if (!firstRelation.has(propertyId)) firstRelation.set(propertyId, value.relationId)
      }
    }
    readsOfRelations.set(propertyId, byRelation)
  }
  const partnerOf = new Map<string, string>()
  for (const [propertyId] of readsOfRelations) {
    if (partnerOf.has(propertyId)) continue
    const relation = firstRelation.get(propertyId)
    if (relation === undefined) continue
    for (const [other, byRelation] of readsOfRelations) {
      if (other !== propertyId && byRelation.has(relation)) {
        partnerOf.set(propertyId, other)
        partnerOf.set(other, propertyId)
        break
      }
    }
  }
  // A property that has no relation to pair by (read but empty) pairs by name.
  const byName = new Map<string, string>()
  for (const property of input.properties) if (!byName.has(property.name)) byName.set(property.name, property.id)
  const pairByName = (id: string): string | undefined => {
    const info = infos.get(id)
    if (info === undefined) return undefined
    const partner = info.name.endsWith(" of") ? byName.get(info.name.slice(0, -3)) : byName.get(`${info.name} of`)
    return partner !== undefined && partner !== id ? partner : undefined
  }
  const links = new Map<string, LinkInfo>()
  const linkOfProperty = new Map<string, LinkInfo>()
  const makeLink = (a: string, b: string | undefined): LinkInfo => {
    const first = infos.get(a)!
    if (b === undefined || infos.get(b) === undefined) {
      return { key: a, name: first.name, named: a, properties: [a] }
    }
    const second = infos.get(b)!
    let named: PropertyInfo
    let name: string
    if (second.name === `${first.name} of`) {
      named = first
      name = first.name
    } else if (first.name === `${second.name} of`) {
      named = second
      name = second.name
    } else {
      // The names don't fit the rule: the side with an expected type, else the one made first.
      named = first.hasExpected !== second.hasExpected
        ? first.hasExpected ? first : second
        : first.index < second.index
        ? first
        : first.index > second.index
        ? second
        : first.id < second.id
        ? first
        : second
      name = named.name
    }
    const key = first.id < second.id ? first.id : second.id
    return { key, name, named: named.id, properties: [first.id, second.id] }
  }
  const linkFor = (propertyId: string): LinkInfo | undefined => {
    const cached = linkOfProperty.get(propertyId)
    if (cached !== undefined) return cached
    if (!infos.has(propertyId)) return undefined
    const partner = partnerOf.get(propertyId) ?? pairByName(propertyId)
    const link = makeLink(propertyId, partner)
    for (const id of link.properties) linkOfProperty.set(id, link)
    links.set(link.key, link)
    return link
  }
  for (const propertyId of readsOfRelations.keys()) linkFor(propertyId)

  // Assertions.
  const facts: Array<Fact> = []
  const factsBySubject = new Map<string, Array<Fact>>()
  if (input.assertion !== undefined) {
    const field = (name: AssertionField) => indexReads(input.assertion!.reads.get(name))
    const subject = field("Subject")
    const relation = field("Relation")
    const object = field("Object")
    const number = field("Number")
    const date = field("Date")
    const text = field("Text")
    const validFrom = field("Valid from")
    const validTo = field("Valid to")
    const timeKind = field("Time kind")
    const status = field("Assertion status")
    const written = field("Date as written")
    const referenceDate = field("Reference date")
    const rule = field("Reference rule")
    const quote = field("Quote")
    // The Assertions are the holders of the field reads, whatever the type filter draws: their nodes
    // may be switched off, and so not read live.
    const holders = new Set<string>()
    for (const reads of input.assertion.reads.values()) for (const entry of reads) holders.add(entry.id)
    for (const id of holders) {
      if (!input.alive.has(id)) continue
      const objectEnd = firstOf(object, id)
      const fact: Fact = {
        id,
        subject: firstOf(subject, id)?.id,
        relation: firstOf(relation, id),
        object: objectEnd?.id,
        objectName: objectEnd === undefined ? "" : nameOfObject(objectEnd),
        number: firstOf(number, id)?.name,
        date: firstOf(date, id)?.name,
        text: firstOf(text, id)?.text ?? undefined,
        validFrom: firstOf(validFrom, id)?.name,
        validTo: firstOf(validTo, id)?.name,
        timeKind: firstOf(timeKind, id)?.name,
        status: firstOf(status, id)?.name ?? "current",
        written: fieldText(firstOf(written, id)),
        referenceDate: firstOf(referenceDate, id)?.name,
        rule: firstOf(rule, id)?.name,
        quote: fieldText(firstOf(quote, id))
      }
      facts.push(fact)
      if (fact.subject !== undefined) {
        const held = factsBySubject.get(fact.subject)
        if (held === undefined) factsBySubject.set(fact.subject, [fact])
        else held.push(fact)
      }
    }
  }

  // Relation-backed edges: one per relationId, oriented from the holder of the named property.
  const edges: Array<GraphEdge & { support?: Array<Fact> }> = []
  const edgeByKey = new Map<string, number>()
  const seenRelations = new Set<string>()
  const supportKey = (property: string, holder: string, value: string) => `${property}|${holder}|${value}`
  const pending: Array<{ relationId: string; link: LinkInfo; source: string; target: string; reads: Array<[string, string, string]> }> = []
  for (const [propertyId, byRelation] of readsOfRelations) {
    const link = linkOfProperty.get(propertyId)!
    for (const [relationId, ends] of byRelation) {
      if (propertyId !== link.named) {
        // Read under the partner: only the named side builds the edge, unless the named side
        // didn't read it (an excluded or empty partner).
        if (readsOfRelations.get(link.named)?.has(relationId) === true) continue
      }
      if (seenRelations.has(relationId)) continue
      seenRelations.add(relationId)
      const fromNamed = propertyId === link.named
      const source = fromNamed ? ends.holder : ends.value
      const target = fromNamed ? ends.value : ends.holder
      if (!nodes.has(source) || !nodes.has(target)) continue
      pending.push({ relationId, link, source, target, reads: [] })
    }
  }
  for (const item of pending) {
    const index = edges.length
    edges.push({
      id: item.relationId,
      source: item.source,
      target: item.target,
      linkType: item.link.key,
      state: "current",
      relationBacked: true,
      interval: null,
      support: []
    })
    // Every property of the pair reads the relation, from its own side.
    for (const propertyId of item.link.properties) {
      const holder = propertyId === item.link.named ? item.source : item.target
      const value = propertyId === item.link.named ? item.target : item.source
      edgeByKey.set(supportKey(propertyId, holder, value), index)
    }
  }
  const relationEdges = edges.length

  // Assertion-backed facts.
  const propertyIds = new Set(input.properties.map((property) => property.id))
  const onlyGroups = new Map<string, { subject: string; property: string; object: string; facts: Array<Fact> }>()
  for (const fact of facts) {
    const relation = fact.relation
    if (relation === undefined || fact.subject === undefined || !propertyIds.has(relation.id)) continue
    if (fact.object === undefined) continue
    const key = supportKey(relation.id, fact.subject, fact.object)
    const index = edgeByKey.get(key)
    if (index !== undefined) {
      edges[index]!.support!.push(fact)
      continue
    }
    const group = onlyGroups.get(key)
    if (group === undefined) onlyGroups.set(key, { subject: fact.subject, property: relation.id, object: fact.object, facts: [fact] })
    else group.facts.push(fact)
  }
  for (const edge of edges) {
    const support = edge.support!
    const contradicted = support.some((fact) => fact.status === "contradicted")
    const mutable = edge as { state: EdgeState; interval: Interval | null }
    mutable.state = contradicted ? "contradicted" : "current"
    mutable.interval = intervalOf(support)
  }
  let contradictedOnly = 0
  let endedOnly = 0
  for (const [key, group] of onlyGroups) {
    const live = group.facts.filter((fact) => fact.status !== "withdrawn")
    if (live.length === 0) continue
    const contradicted = live.some((fact) => fact.status === "contradicted")
    const ended = live.every((fact) => fact.status === "superseded")
    if (!contradicted && !ended) continue
    const link = linkFor(group.property)
    if (link === undefined) continue
    const named = group.property === link.named
    const source = named ? group.subject : group.object
    const target = named ? group.object : group.subject
    if (!nodes.has(source) || !nodes.has(target)) continue
    if (contradicted) contradictedOnly++
    else endedOnly++
    edges.push({
      id: `a:${key}`,
      source,
      target,
      linkType: link.key,
      state: contradicted ? "contradicted" : "ended",
      relationBacked: false,
      interval: intervalOf(group.facts)
    })
  }

  // Link type counts.
  const linkCounts = new Map<string, number>()
  for (const edge of edges) linkCounts.set(edge.linkType, (linkCounts.get(edge.linkType) ?? 0) + 1)
  const linkTypes = [...links.values()]
    .map((link) => ({ key: link.key, name: link.name, count: linkCounts.get(link.key) ?? 0 }))
    .filter((link) => link.count > 0)
    .sort((a, b) => cmp(a.name, b.name) || cmp(a.key, b.key))
  const types: Array<TypeEntry> = [...typeCounts].map(([key, entry]) => ({ key, ...entry })).sort((a, b) =>
    b.count - a.count || cmp(a.name, b.name) || cmp(a.key, b.key)
  )

  // Node dates.
  const dateSets = new Map<string, Set<string>>()
  const dayProperties = new Map<string, Map<string, Set<string>>>()
  const dateProperties = new Set<string>()
  for (const [propertyId, reads] of input.dateReads) {
    dateProperties.add(propertyId)
    for (const entry of reads) {
      if (!nodes.has(entry.id)) continue
      for (const value of entry.values) {
        if (value.object.trashed) continue
        let set = dateSets.get(entry.id)
        if (set === undefined) dateSets.set(entry.id, (set = new Set()))
        set.add(value.object.name)
        let days = dayProperties.get(entry.id)
        if (days === undefined) dayProperties.set(entry.id, (days = new Map()))
        let held = days.get(value.object.name)
        if (held === undefined) days.set(value.object.name, (held = new Set()))
        held.add(propertyId)
      }
    }
  }
  const disputed = new Set<string>()
  for (const fact of facts) {
    if (fact.status === "contradicted" && fact.subject !== undefined && fact.relation !== undefined && dateProperties.has(fact.relation.id)) {
      disputed.add(fact.subject)
    }
  }
  // What an assertion stored of its date, as the shared rules read it (SPEC-330).
  const dateAssertion = (fact: Fact): DateAssertion => ({
    assertionId: fact.id, propertyId: fact.relation?.id, day: fact.date ?? "", status: fact.status, timeKind: fact.timeKind,
    validFrom: fact.validFrom, validTo: fact.validTo, written: fact.written, referenceDate: fact.referenceDate, rule: fact.rule, quote: fact.quote
  })
  for (const [id, dates] of dateSets) {
    const node = nodes.get(id)!
    const assertions = (factsBySubject.get(id) ?? []).filter((fact) => fact.date !== undefined).map(dateAssertion)
    const dateWords: Record<string, ReadonlyArray<string>> = {}
    for (const [day, propertyIds] of dayProperties.get(id) ?? []) {
      const words: Array<string> = []
      for (const propertyId of propertyIds) for (const word of dayWords(assertions, propertyId, day)) if (!words.includes(word)) words.push(word)
      if (words.length > 0) dateWords[day] = words
    }
    nodes.set(id, { ...node, dates: [...dates].sort(), dateWords, inDispute: disputed.has(id) })
  }

  // History: the assertions whose Subject is the node, newest Valid from first.
  const history = new Map<string, ReadonlyArray<HistoryRow>>()
  for (const [subject, held] of factsBySubject) {
    if (!nodes.has(subject)) continue
    const rows = held.map((fact): HistoryRow => {
      const membership = fact.relation !== undefined && !propertyIds.has(fact.relation.id)
      const what = fact.relation === undefined
        ? ""
        : membership
        ? `type: ${fact.relation.name}`
        : linkFor(fact.relation.id)?.name ?? fact.relation.name
      const value = fact.object !== undefined
        ? fact.objectName
        : fact.number !== undefined
        ? fact.number
        : fact.date !== undefined
        ? fact.date
        : fact.text !== undefined
        ? shortText(fact.text)
        : ""
      const shown = dateAssertion(fact)
      const valueNote = fact.date !== undefined && fact.object === undefined && fact.number === undefined ? valueWords(shown) : undefined
      const rangeNote = rangeWords(shown)
      return {
        assertionId: fact.id,
        what,
        value,
        ...(valueNote === undefined ? {} : { valueWords: valueNote }),
        ...(rangeNote === undefined ? {} : { rangeWords: rangeNote }),
        interval: fact.validFrom === undefined && fact.validTo === undefined
          ? null
          : { from: fact.validFrom ?? null, to: fact.validTo ?? null },
        status: fact.status,
        withdrawn: fact.status === "withdrawn",
        validFrom: fact.validFrom ?? null
      }
    })
    rows.sort((a, b) => {
      if (a.validFrom === b.validFrom) return cmp(a.assertionId, b.assertionId)
      if (a.validFrom === null) return 1
      if (b.validFrom === null) return -1
      return a.validFrom < b.validFrom ? 1 : -1
    })
    history.set(subject, rows)
  }

  const clean = edges.map(({ support: _support, ...edge }) => edge as GraphEdge)
  return {
    nodes,
    edges: clean,
    linkTypes,
    types,
    history,
    hasAssertions: input.assertion !== undefined,
    relationEdges,
    assertionEdges: { contradicted: contradictedOnly, ended: endedOnly }
  }
}

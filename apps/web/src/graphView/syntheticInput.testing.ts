// A `ModelInput` made straight from an invented world's operations, with no Lake: what the page's
// reads would return for that world. It lets the model be timed at 10,000 nodes without writing
// them (SPEC-098, AC-14). Imported only by tests.
import type { LakeObject, Named, TypeRow, Value } from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import type { World } from "./inventedWorld.ts"
import { ASSERTION_FIELDS, type AssertionField, type ModelInput, planReads, type Reads, valueKindFrom } from "./model.ts"

const object = (id: string, name: string, extra: Partial<LakeObject> = {}): LakeObject =>
  ({ id, name, typeIds: [], text: null, trashed: false, ...extra }) as unknown as LakeObject

export const syntheticInput = (world: World): ModelInput => {
  const types: Array<TypeRow> = []
  const properties: Array<Named> = []
  const expected = new Map<string, ReadonlyArray<string>>()
  const individuals: Array<LakeObject> = []
  const byKey = new Map<string, LakeObject>()
  const assertionFieldProps: Array<Named> = []
  for (const stage of world.stages) {
    for (const op of stage) {
      if (op.op === "type") types.push({ id: op.key, name: op.name, supertypeId: op.parent })
      else if (op.op === "property") {
        const kind = op.kind
        properties.push({ id: op.key, name: op.name, } as Named, { id: `${op.key}~`, name: `${op.name} of` })
        expected.set(
          op.key,
          kind === "numbers" ? [SystemTypeId.number] : kind === "dates" ? [SystemTypeId.date] : kind === "texts" ? [SystemTypeId.text] : op.expected === null ? [] : [op.expected]
        )
        expected.set(`${op.key}~`, [op.holder])
        byKey.set(op.key, object(op.key, op.name))
        if (op.key.startsWith("p:a.")) assertionFieldProps.push({ id: op.key, name: op.name })
      } else if (op.op === "object") {
        const made = object(op.key, op.name, { typeIds: [op.type] })
        individuals.push(made)
        byKey.set(op.key, made)
      }
    }
  }
  // Values by property, then by holder, with partner reads for links.
  const held = new Map<string, Map<string, Array<Value>>>()
  const push = (property: string, holder: string, value: Value) => {
    let byHolder = held.get(property)
    if (byHolder === undefined) held.set(property, (byHolder = new Map()))
    const list = byHolder.get(holder)
    if (list === undefined) byHolder.set(holder, [value])
    else list.push(value)
  }
  let counter = 0
  for (const stage of world.stages) {
    for (const op of stage) {
      if (op.op !== "value") continue
      const id = `r:${counter++}`
      const value = op.value
      if ("ref" in value) {
        const target = byKey.get(value.ref)!
        push(op.property, op.holder, { relationId: id, object: target })
        push(`${op.property}~`, value.ref, { relationId: id, object: byKey.get(op.holder)! })
      } else if ("date" in value) push(op.property, op.holder, { relationId: id, object: object(`v:${id}`, value.date) })
      else if ("number" in value) push(op.property, op.holder, { relationId: id, object: object(`v:${id}`, value.number) })
      else push(op.property, op.holder, { relationId: id, object: object(`v:${id}`, "", { text: value.text }) })
    }
  }
  const readsOf = (property: string): Reads =>
    [...(held.get(property) ?? new Map<string, Array<Value>>())].map(([id, values]) => ({ id, values }))
  const assertionType = types.find((type) => type.name === "Assertion")?.id
  const plan = planReads(types, properties, expected, assertionFieldProps.map((field) => field.id), assertionFieldProps, assertionType)
  const relationReads = new Map<string, Reads>()
  for (const id of plan.relationProperties) relationReads.set(id, readsOf(id))
  const dateReads = new Map<string, Reads>()
  for (const id of plan.dateProperties) dateReads.set(id, readsOf(id))
  let assertion: ModelInput["assertion"]
  if (plan.assertionType !== undefined) {
    const reads = new Map<AssertionField, Reads>()
    for (const [name, id] of plan.assertionFields) reads.set(name, readsOf(id))
    assertion = { typeId: plan.assertionType, reads }
  }
  void ASSERTION_FIELDS
  void valueKindFrom
  return { individuals, thingTypes: types, properties, expected, relationReads, dateReads, assertion, relationProperties: plan.relationProperties, alive: new Set([...individuals.map((o) => o.id), ...[...(assertion?.reads.values() ?? [])].flatMap((r) => r.map((e) => e.id))]) }
}

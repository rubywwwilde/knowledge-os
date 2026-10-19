import { assert, it } from "@effect/vitest"
import { nameKey } from "@knowledge-os/domain/Type"
import { Crypto, Effect, Layer } from "effect"
import * as Database from "./Database.ts"
import { Lake } from "./Lake.ts"
import { asWebApp, lakeAt } from "./testing.ts"

it("closes JavaScript casing equivalence and is idempotent for every scalar and sigma context", () => {
  for (let cp = 0; cp <= 0x10ffff; cp++) {
    if (cp >= 0xd800 && cp <= 0xdfff) continue
    const scalar = String.fromCodePoint(cp)
    for (const value of [scalar, `A${scalar}Σ`, `${scalar}ΟΣ`]) {
      const key = nameKey(value)
      for (const equivalent of [key, value.toLowerCase(), value.toUpperCase()]) {
        if (nameKey(equivalent) !== key) {
          assert.fail(`Casing closure failed at U+${cp.toString(16)} for ${JSON.stringify(value)}`)
        }
      }
    }
  }
}, 60_000)

it.effect("shares sharp-S equivalence across types, options and property warnings", () =>
  Effect.gen(function*() {
    const lake = yield* Lake
    const type = yield* lake.createType({ name: "Straße" })
    const otherType = yield* lake.createType({ name: "other" })
    const select = (yield* lake.createProperty({ name: "Straße", valueKind: "select", cardinality: "one" })).property
    const option = yield* lake.addOption({ propertyId: select.id, name: "Straße" })
    const otherOption = yield* lake.addOption({ propertyId: select.id, name: "other" })
    for (const name of ["STRASSE", "STRAẞE"]) {
      assert.strictEqual((yield* lake.createType({ name }).pipe(Effect.flip))._tag, "TypeNameTaken")
      assert.strictEqual((yield* lake.renameType({ id: otherType.id, name }).pipe(Effect.flip))._tag, "TypeNameTaken")
      assert.strictEqual((yield* lake.addOption({ propertyId: select.id, name }).pipe(Effect.flip))._tag, "OptionNameTaken")
      assert.strictEqual((yield* lake.renameOption({ id: otherOption.id, name }).pipe(Effect.flip))._tag, "OptionNameTaken")
      const result = yield* lake.createProperty({ name, valueKind: "text", cardinality: "one" })
      assert.include(result.warnings[0]?.duplicates ?? [], select.id)
    }
    assert.deepStrictEqual((yield* lake.getSchema).types, [otherType, type])
    assert.deepStrictEqual((yield* lake.getSchema).options, [option, otherOption])
  }).pipe(asWebApp, Effect.provide(lakeAt(":memory:"))))

it.effect("keeps service creation order for identical names with opposite-lexical UUIDs", () => {
  let calls = 0
  const crypto = Crypto.make({
    randomBytes: (size) => new Uint8Array(size).fill(calls++ === 0 ? 255 : 0),
    digest: (_algorithm, bytes) => Effect.succeed(bytes)
  })
  return Effect.gen(function*() {
    const lake = yield* Lake
    const first = (yield* lake.createProperty({ name: "same", valueKind: "text", cardinality: "one" })).property
    const second = (yield* lake.createProperty({ name: "same", valueKind: "text", cardinality: "one" })).property
    assert.isTrue(first.id > second.id)
    assert.deepStrictEqual((yield* lake.getSchema).properties, [first, second])
  }).pipe(asWebApp, Effect.provide(Lake.layerNoDeps.pipe(
    Layer.provide(Database.layer(":memory:")),
    Layer.provide(Layer.succeed(Crypto.Crypto, crypto))
  )))
})

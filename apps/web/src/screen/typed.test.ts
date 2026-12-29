import { expect, it } from "vitest"
import { typedMark } from "./typed.ts"

it("marks text that was typed, not a blank and not what the field held", () => {
  expect(typedMark("Dune")).toBe("")
  expect(typedMark("Dune Messiah", "Dune")).toBe("")
  expect(typedMark("", "Dune")).toBe("")
  expect(typedMark("")).toBeUndefined()
  expect(typedMark("  ")).toBeUndefined()
  expect(typedMark("Dune ", "Dune")).toBeUndefined()
})

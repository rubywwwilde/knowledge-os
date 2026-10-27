// The number with this value, such as 412, created if this device doesn't have it. Values.add
// creates one too, in the same commit as the value's relation.
import { ensureLiteral } from "../internal/literals.ts"
import { operation } from "../internal/operation.ts"

export const number = operation("Values.number", ensureLiteral("number"))

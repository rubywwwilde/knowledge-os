// What saving a type's name means, for the inline fields (src/inlineText.tsx) that edit it:
// renaming a type, or creating one from a new row. Each resolves to the refusal's message, or
// to undefined once the schema has reloaded.
//
// The name is checked with the same schema the server decodes it with (TypeName), so it is
// trimmed and refused by the same rules, with the same messages, before any call.
import type { Type, TypeId } from "@knowledge-os/domain/Type"
import { TypeName } from "@knowledge-os/domain/Type"
import { Result, Schema } from "effect"
import { callApi } from "./api.ts"
import { reloadSchema } from "./schema.ts"

const decodeName = Schema.decodeUnknownResult(TypeName)

export const renameType = (type: () => Type) => async (text: string): Promise<string | undefined> => {
  const decoded = decodeName(text)
  if (Result.isFailure(decoded)) return decoded.failure.message
  // The same name changes nothing; the server would write no row either.
  if (decoded.success === type().name) return undefined
  const result = await callApi((client) =>
    client.schema.rename_type({ payload: { id: type().id, name: decoded.success } })
  )
  if (!result.ok) return result.message
  await reloadSchema()
  return undefined
}

// A new type's row is saved only once it has a name, so a press that's never named creates
// nothing: an empty or blank row isn't a refused name, it's a row with nothing to create.
// `parentId` is null for a top-level type.
export const createType = (parentId: TypeId | null) => async (text: string): Promise<string | undefined> => {
  if (text.trim() === "") return undefined
  const decoded = decodeName(text)
  if (Result.isFailure(decoded)) return decoded.failure.message
  const name = decoded.success
  const result = await callApi((client) =>
    client.schema.create_type({ payload: parentId === null ? { name } : { name, parentId } })
  )
  if (!result.ok) return result.message
  await reloadSchema()
  return undefined
}


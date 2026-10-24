// What saving a type's name means, for the inline fields (src/inlineText.tsx) that edit it:
// renaming a type, or creating one from a new row. Each resolves to the refusal's message, or
// to undefined once saved. The Lake checks the name and writes the message.
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { change } from "./lake.ts"
import type { Type, TypeId } from "./schema.ts"

export const renameType = (type: () => Type) => async (text: string): Promise<string | undefined> => {
  const result = await change((lake) => lake.rename({ id: type().id, name: text }))
  return result.ok ? undefined : result.message
}

// A new type's row is saved only once it has a name, so a press that's never named creates
// nothing: an empty or blank row isn't a refused name, it's a row with nothing to create.
// `parentId` is null for a top-level type, which goes under `#thing`.
export const createType = (parentId: TypeId | null) => async (text: string): Promise<string | undefined> => {
  if (text.trim() === "") return undefined
  const result = await change((lake) => lake.createType({ name: text, supertypeId: parentId ?? SystemTypeId.thing }))
  return result.ok ? undefined : result.message
}

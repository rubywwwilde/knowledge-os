// The schema forms as state and handlers without markup, so the pages only decide how the forms
// look.
//
// A form checks the name with the same schema the server decodes it with (TypeName), so it
// trims and refuses names by the same rules, with the same messages. While a form saves,
// `pending` is true and the form ignores another submit: the page keeps the field
// read-only, so nothing typed meanwhile is lost.
import type { Type, TypeId } from "@knowledge-os/domain/Type"
import { TypeName } from "@knowledge-os/domain/Type"
import { Result, Schema } from "effect"
import { createSignal } from "solid-js"
import { callApi } from "./api.ts"
import { reloadSchema, types } from "./schema.ts"

const decodeName = Schema.decodeUnknownResult(TypeName)

// Runs `save` unless a save is already running, and marks the form pending meanwhile.
const createPending = () => {
  const [pending, setPending] = createSignal(false)
  const run = async (save: () => Promise<void>) => {
    if (pending()) return
    setPending(true)
    try {
      await save()
    } finally {
      setPending(false)
    }
  }
  return { pending, run }
}

// "Untitled", or "Untitled 2", "Untitled 3" and so on: the first one no type has yet. Names
// are unique ignoring case; this ASCII name needs no more folding than lower-casing.
const freeUntitledName = (): string => {
  const taken = new Set(types().map((type) => type.name.toLowerCase()))
  let name = "Untitled"
  for (let n = 2; taken.has(name.toLowerCase()); n++) name = `Untitled ${n}`
  return name
}

// Creating a type in one press: `create` saves a type named "Untitled" (see above) under
// `parentId`, or at the top level for null, and resolves to its ID once the schema has
// reloaded, so the page can open the new row's name for editing. A parent can't change
// after creation, so it comes from where the press was. On failure `error` holds the
// server's message and `create` resolves to undefined.
export const createTypeCreator = () => {
  const [error, setError] = createSignal<string | null>(null)
  const { pending, run } = createPending()

  const create = async (parentId: TypeId | null): Promise<TypeId | undefined> => {
    let created: TypeId | undefined
    await run(async () => {
      const decoded = decodeName(freeUntitledName())
      if (Result.isFailure(decoded)) {
        setError(decoded.failure.message)
        return
      }
      const name = decoded.success
      const result = await callApi((client) =>
        client.schema.create_type({ payload: parentId === null ? { name } : { name, parentId } })
      )
      if (result.ok) {
        await reloadSchema()
        setError(null)
        created = result.value.id
      } else {
        setError(result.message)
      }
    })
    return created
  }

  return { create, error, pending }
}

// Renaming one type in place. `onClose` runs when the editor closes, by Save, Cancel or
// Escape, so the page can put focus back on the button that opened it. A save closes the
// editor only after the schema has reloaded, so the row is already in its new place.
export const createRenameForm = (type: () => Type, onClose: () => void = () => {}) => {
  const [editing, setEditing] = createSignal(false)
  const [name, setName] = createSignal("")
  const [error, setError] = createSignal<string | null>(null)
  const { pending, run } = createPending()

  const start = () => {
    setName(type().name)
    setError(null)
    setEditing(true)
  }

  const close = () => {
    setEditing(false)
    onClose()
  }

  const submit = (event: SubmitEvent) => {
    event.preventDefault()
    return run(async () => {
      const decoded = decodeName(name())
      if (Result.isFailure(decoded)) {
        setError(decoded.failure.message)
        return
      }
      const result = await callApi((client) =>
        client.schema.rename_type({ payload: { id: type().id, name: decoded.success } })
      )
      if (result.ok) {
        await reloadSchema()
        close()
      } else {
        setError(result.message)
      }
    })
  }

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === "Escape") {
      event.preventDefault()
      close()
    }
  }

  return { editing, name, setName, error, pending, start, cancel: close, submit, onKeyDown }
}

// For `ref`: focuses a field once it is in the page and selects its text, so a rename starts
// with the old name ready to be typed over.
export const focusOnMount = (element: HTMLInputElement) => {
  queueMicrotask(() => {
    element.focus()
    element.select()
  })
}

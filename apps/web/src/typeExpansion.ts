// Which types are expanded in the Library's Types tab (src/library.tsx). A type the user hasn't
// expanded or collapsed is expanded when it has subtypes. A type without any starts collapsed:
// it has nothing to show, and a "+ New subtype" line under every such type would crowd the
// table, as it would in Notion.
//
// The user's choice is remembered in this browser by type ID, so it survives a reload and holds
// whether or not the type gains subtypes: a type expanded while it had none stays expanded once
// it gets one. The IDs of types that are gone are kept: they cost a few bytes, and a type
// restored from the trash comes back as it was left. A tab writes only the choice it changes
// into what is stored, so two open tabs don't erase each other's choices; each tab shows the
// choices it loaded with until it reloads.
import type { Type } from "@knowledge-os/domain/Type"
import { createSignal } from "solid-js"
import { subtypesOf } from "./schema.ts"
import { browserStorage } from "./storage.ts"

const EXPANDED_KEY = "knowledge-os-library-expanded"

// `storage` is a parameter, as in src/theme.ts, so the rule can be tried without a browser.
export const createExpansion = (storage = browserStorage()) => {
  const [chosen, setChosen] = createSignal(readChoices(storage))
  const isExpanded = (type: Type): boolean => chosen().get(type.id) ?? subtypesOf(type.id).length > 0
  const toggle = (type: Type) => {
    const expanded = !isExpanded(type)
    setChosen(new Map(chosen()).set(type.id, expanded))
    try {
      const stored = new Map(readChoices(storage)).set(type.id, expanded)
      storage?.setItem(EXPANDED_KEY, JSON.stringify(Object.fromEntries(stored)))
    } catch {
      // Storage is full or forbidden: the choice holds until the page reloads.
    }
  }
  return { isExpanded, toggle }
}

// The stored choices. An entry whose value isn't true or false is dropped, and a stored value
// that isn't an object of such entries counts as no choices at all, so damage only ever puts
// defaults back.
const readChoices = (storage: Storage | undefined): ReadonlyMap<string, boolean> => {
  try {
    const value: unknown = JSON.parse(storage?.getItem(EXPANDED_KEY) ?? "{}")
    if (typeof value !== "object" || value === null) return new Map()
    return new Map(
      Object.entries(value).filter((entry): entry is [string, boolean] => typeof entry[1] === "boolean")
    )
  } catch {
    return new Map()
  }
}

// Which types are expanded in the Library's Types tab (src/library.tsx). A type the person hasn't
// expanded or collapsed is expanded when it has subtypes. A type without any starts collapsed:
// it has nothing to show, and a "+ New subtype" line under every such type would crowd the
// table, as it would in Notion.
//
// The person's choice is remembered for the whole browser by type ID (src/screen/tables.ts,
// `expandedTypes`), so it survives a reload, shows at once in every tab, and holds whether or not
// the type gains subtypes: a type expanded while it had none stays expanded once it gets one.
// The IDs of types that are gone are kept: they cost a few bytes, and a type restored from the
// trash comes back as it was left. Each type's choice is a document of its own, so two tabs
// toggling two types don't erase each other's choice.
import { Toggle } from "./commands/library/index.ts"
import type { Type } from "./schema.ts"
import { subtypesOf } from "./schema.ts"
import { dispatch } from "./screen/CommandBus.ts"
import { expandedChoice } from "./screen/tab.ts"

export const isExpanded = (type: Type): boolean => expandedChoice(type.id) ?? subtypesOf(type.id).length > 0

export const toggle = (type: Type): void => {
  dispatch(new Toggle({ typeId: type.id, expanded: !isExpanded(type) }))
}

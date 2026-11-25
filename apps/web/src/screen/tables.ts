// The client documents that hold what the screen shows (docs/architecture.md, "Screen state").
// They stay in this browser: LiveStore never syncs them to other devices, and shares them
// between this browser's tabs. Only the screen service writes them (Screen.ts).
import { State } from "@livestore/livestore"
import { Schema } from "effect"

// What a tab is doing, one document per tab, under the tab's session ID (src/lake/session.ts):
// a reload keeps it, a duplicated tab starts with an empty one. Every key names a place on the
// page (docs/architecture.md, "Keys").
export const TabState = Schema.Struct({
  // The pickers open in this tab, by key, each with where focus goes once it closes with focus
  // in it: Escape, or a choice that worked.
  pickers: Schema.Record(Schema.String, Schema.Struct({ returnTo: Schema.NullOr(Schema.String) })),
  // Refused saves, by the key of the field or picker that made them: the text refused and why.
  // What is being typed stays in the field itself; only a refusal outlives it.
  refusals: Schema.Record(Schema.String, Schema.Struct({ text: Schema.String, message: Schema.String })),
  // The Library's unsaved rows of new types, in the order they were added. `parentId` is null for
  // a top-level type.
  newTypes: Schema.Array(Schema.Struct({ id: Schema.String, parentId: Schema.NullOr(Schema.String) })),
  // The types whose Objects table has its unsaved "new object" row open.
  newObjects: Schema.Array(Schema.String),
  // The key of the element the app wants focused (screen/focus.ts), or null.
  focus: Schema.NullOr(Schema.String),
  // A message the shell shows above the page: a refusal no field can show, or a bug.
  alert: Schema.NullOr(Schema.String)
})
export type TabState = typeof TabState.Type

// Also the defaults LiveStore fills in when it reads a document written before a field was added,
// so a new field needs its default here. It is frozen, every part of it (tables.test.ts), so
// nothing can change it: LiveStore writes this very value into each `tabsSet` it applies, in the
// page and in its worker, and in development stops saving the Lake when the two differ.
export const emptyTab: TabState = Object.freeze({
  pickers: Object.freeze({}),
  refusals: Object.freeze({}),
  newTypes: Object.freeze([]),
  newObjects: Object.freeze([]),
  focus: null,
  alert: null
})

export const tabs = State.SQLite.clientDocument({
  name: "tabs",
  schema: TabState,
  default: { value: emptyTab }
})

// Whether a type is expanded in the Library's Types tab, one row per type the person expanded or
// collapsed, for the whole browser: every tab shows the same, and two tabs toggling two types
// don't overwrite each other's choice (src/typeExpansion.ts).
export const expandedTypes = State.SQLite.clientDocument({
  name: "expandedTypes",
  schema: Schema.Struct({ expanded: Schema.Boolean }),
  default: { value: { expanded: false } }
})

export const screenTables = { tabs, expandedTypes }

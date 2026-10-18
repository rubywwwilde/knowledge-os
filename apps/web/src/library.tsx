// The Library: the page where the schema is kept, with a tab for types and a tab for properties.
// Each tab has its own address (src/paths.ts), and the tabs are links drawn as the sidebar's
// section switcher draws its segments. The behaviour of the forms lives in src/schemaForms.ts.
import type { Type, TypeId } from "@knowledge-os/domain/Type"
import { A, type RouteSectionProps } from "@solidjs/router"
import { CornerLeftUp, Hash, KeyRound, List, Pencil, Plus } from "lucide-solid"
import { createEffect, createSignal, For, Show } from "solid-js"
import { cx } from "./lib/cva.ts"
import { LIBRARY_PROPERTIES_PATH, LIBRARY_TYPES_PATH, typePath } from "./paths.ts"
import { types } from "./schema.ts"
import { createRenameForm, createTypeCreator, focusOnMount } from "./schemaForms.ts"
import { ancestorsOf, parentOf, schemaLoaded, treeRows } from "./typeTree.ts"
import { TypeChip, TypeTile } from "./typeMarks.tsx"
import { Button, buttonVariants } from "./ui/button.tsx"
import { inputClass } from "./ui/input.ts"

export function LibraryPage(props: RouteSectionProps) {
  return (
    <>
      <h1 class="kos-title">Library</h1>
      <p class="kos-lede">Types and properties give objects their structure.</p>
      <nav aria-label="Library" class="kos-segments kos-tabs">
        <A href={LIBRARY_TYPES_PATH} end class="kos-segment kos-tab" activeClass="kos-segment-on" inactiveClass="">
          <Hash size={15} aria-hidden="true" />
          Types
          <Show when={schemaLoaded()}>
            <span class="kos-count">{types().length}</span>
          </Show>
        </A>
        <A href={LIBRARY_PROPERTIES_PATH} end class="kos-segment kos-tab" activeClass="kos-segment-on" inactiveClass="">
          <List size={15} aria-hidden="true" />
          Properties
        </A>
      </nav>
      {props.children}
    </>
  )
}

// Every type in tree order: each type is followed by its subtypes, indented one step per level
// as in the sidebar. The Parent column says the same for screen readers, which don't see the
// indent. The rows are keyed by the type objects, which a reload keeps (src/schema.ts), so a
// row being renamed keeps its draft and focus; tree rows are rebuilt on every read.
//
// "+ New type" at the end and "+" on a row create a type at once, at the top level or under
// that row, and open the new row's name for editing, so typing the real name is the next step.
export function TypesTab() {
  const creator = createTypeCreator()
  const [justCreated, setJustCreated] = createSignal<TypeId | undefined>()
  const create = async (parentId: TypeId | null) => {
    const id = await creator.create(parentId)
    if (id !== undefined) setJustCreated(id)
  }
  const rowProps = { create, pending: creator.pending, justCreated, done: () => setJustCreated(undefined) }
  return (
    <table class="kos-grid">
      <caption class="sr-only">Types</caption>
      <thead>
        <tr>
          <th scope="col" class="kos-col-name">
            <span class="kos-th">
              <Hash size={14} aria-hidden="true" />
              Name
            </span>
          </th>
          <th scope="col" class="kos-col-parent">
            <span class="kos-th">
              <CornerLeftUp size={14} aria-hidden="true" />
              Parent
            </span>
          </th>
          <th scope="col">
            <span class="kos-th">
              <KeyRound size={14} aria-hidden="true" />
              ID
            </span>
          </th>
          <th scope="col" class="kos-col-actions">
            <span class="sr-only">Actions</span>
          </th>
        </tr>
      </thead>
      <tbody>
        <For each={treeRows().map((row) => row.type)}>{(type) => <TypeRow type={type} {...rowProps} />}</For>
        <Show when={schemaLoaded() && types().length === 0}>
          <tr>
            <td colSpan={4} class="kos-grid-empty">No types yet. A type is a class of objects, such as #books.</td>
          </tr>
        </Show>
        <tr class="kos-new-row">
          <td colSpan={4}>
            <button
              type="button"
              class="kos-new"
              aria-disabled={creator.pending()}
              onClick={() => void create(null)}
            >
              <Plus size={16} aria-hidden="true" />
              New type
            </button>
            <Show when={creator.error()}>
              {(message) => <p role="alert" class="kos-error kos-create-error">{message()}</p>}
            </Show>
          </td>
        </tr>
      </tbody>
    </table>
  )
}

function TypeRow(props: {
  readonly type: Type
  readonly create: (parentId: TypeId) => Promise<void>
  readonly pending: () => boolean
  readonly justCreated: () => TypeId | undefined
  readonly done: () => void
}) {
  let renameButton: HTMLButtonElement | undefined
  const type = (): Type => props.type
  const rename = createRenameForm(type, () => queueMicrotask(() => renameButton?.focus()))
  const parent = () => parentOf(type())
  // The row of a type that was just created opens its name for editing.
  createEffect(() => {
    if (props.justCreated() === type().id) {
      props.done()
      rename.start()
    }
  })
  return (
    <tr class="kos-row">
      <td class="kos-tree-cell" style={{ "--depth": ancestorsOf(type()).length }}>
        <Show
          when={rename.editing()}
          fallback={
            <A href={typePath(type().id)} class="kos-row-name">
              <TypeTile type={type()} size="sm" />
              <span class="sr-only">#</span>
              <span class="kos-truncate" title={type().name}>{type().name}</span>
            </A>
          }
        >
          <form class="kos-rename" onSubmit={rename.submit}>
            <input
              ref={focusOnMount}
              aria-label={`New name for #${type().name}`}
              value={rename.name()}
              readOnly={rename.pending()}
              onInput={(event) => rename.setName(event.currentTarget.value)}
              onKeyDown={rename.onKeyDown}
              class={cx(inputClass, "h-7")}
            />
            <Button type="submit" size="sm" aria-disabled={rename.pending()}>Save</Button>
            <Button type="button" size="sm" variant="ghost" onClick={rename.cancel}>Cancel</Button>
          </form>
          <Show when={rename.error()}>{(message) => <p role="alert" class="kos-error">{message()}</p>}</Show>
        </Show>
      </td>
      <td>
        <Show when={parent()}>{(parent) => <TypeChip type={parent()} />}</Show>
      </td>
      <td class="kos-id">
        <span title={type().id}>{type().id}</span>
      </td>
      <td class="kos-actions">
        <Show when={!rename.editing()}>
          <button
            type="button"
            aria-label={`New subtype of #${type().name}`}
            title={`New subtype of #${type().name}`}
            aria-disabled={props.pending()}
            onClick={() => void props.create(type().id)}
            class={cx(buttonVariants({ variant: "ghost", size: "sm" }), "kos-row-action w-7 px-0")}
          >
            <Plus size={15} aria-hidden="true" />
          </button>
          <button
            ref={renameButton}
            type="button"
            aria-label={`Rename #${type().name}`}
            onClick={rename.start}
            class={cx(buttonVariants({ variant: "ghost", size: "sm" }), "kos-row-action")}
          >
            <Pencil size={13} aria-hidden="true" />
            Rename
          </button>
        </Show>
      </td>
    </tr>
  )
}

// Properties are defined and attached to types in MAR-103, which also decides how this tab
// shows them. Until then it only says what a property is.
export function PropertiesTab() {
  return (
    <p class="kos-empty kos-tab-empty">
      Properties aren't available yet. A property is a field, such as Published or Status, that is defined once and
      attached to types.
    </p>
  )
}

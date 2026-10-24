// The Lake page, a type's page with its tabs, and the not-found page. The Library, where types are created, is
// in src/library.tsx. A type is renamed in place in either (src/inlineText.tsx).
import type { Type } from "./schema.ts"
import { A, type RouteSectionProps, useParams } from "@solidjs/router"
import { Hash, List, Plus, Search, Settings, Type as TextIcon } from "lucide-solid"
import { createMemo, createSignal, For, type JSX, Show } from "solid-js"
import { TypeFields } from "./fields.tsx"
import { read } from "./lake.ts"
import { createObject, nameOf, objectById, typeTagOf } from "./objects.ts"
import { createInlineText, InlineText, InlineTextError } from "./inlineText.tsx"
import { LIBRARY_TYPES_PATH, objectPath, typePath, typeSettingsPath } from "./paths.ts"
import { subtypesOf, typeById } from "./schema.ts"
import { renameType } from "./schemaForms.ts"
import { parentOf, tagList, treeRows } from "./typeTree.ts"
import { TypeChip, TypeTile } from "./typeMarks.tsx"

export function LakePage() {
  return (
    <>
      <h1 class="kos-title">Knowledge Lake</h1>
      {/* Search comes with keyword search; until then the field is shown but off. */}
      <label class="kos-search">
        <span class="sr-only">Search</span>
        <Search size={16} aria-hidden="true" />
        <input type="search" placeholder="Search objects" disabled title="Search isn't available yet" />
      </label>
      <p class="kos-hint">Search starts working once the Lake holds objects.</p>

      <Show
        when={subtypesOf(null).length > 0}
        fallback={
          <p class="kos-empty kos-section">
            No types yet. <A href={LIBRARY_TYPES_PATH}>Create the first one in the Library</A>.
          </p>
        }
      >
        <h2 id="kos-browse" class="kos-h2 kos-section">Browse by type</h2>
        <ul class="kos-families" aria-labelledby="kos-browse">
          <For each={subtypesOf(null)}>
            {(type) => (
              <li class="kos-family">
                <A href={typePath(type.id)} class="kos-family-link">
                  <TypeTile type={type} size="md" />
                  <span class="sr-only">#</span>
                  {type.name}
                </A>
                <span class="kos-chips">
                  <For each={treeRows(type.id)}>{(row) => <TypeChip type={row.type} />}</For>
                </span>
              </li>
            )}
          </For>
        </ul>
      </Show>
    </>
  )
}

// A type's page: its name, supertype and subtypes, then two tabs, each with its own address
// (src/paths.ts). Objects lists its objects, including those of its subtypes; Settings holds the
// fields it gives them. The tabs are drawn as the Library's are.
export function TypePage(props: RouteSectionProps) {
  const params = useParams()
  const type = () => typeById(params["id"] ?? "")
  return (
    <Show
      when={type()}
      fallback={
        <p class="kos-empty">
          There is no such type. <A href={LIBRARY_TYPES_PATH}>See all types in the Library</A>.
        </p>
      }
    >
      {(type) => {
        const parent = () => parentOf(type())
        const subtypes = () => subtypesOf(type().id)
        return (
          <>
            <header class="kos-type-head">
              <TypeTile type={type()} size="lg" />
              <Show when={type()} keyed>
                {(current) => <TypeTitle type={current} />}
              </Show>
            </header>
            <Show when={parent() !== undefined || subtypes().length > 0}>
              <div class="kos-facts">
                <Show when={parent()}>
                  {(parent) => (
                    <p class="kos-fact">
                      <span class="kos-fact-label">Subtype of</span>
                      <TypeChip type={parent()} />
                    </p>
                  )}
                </Show>
                <Show when={subtypes().length > 0}>
                  <p class="kos-fact">
                    <span class="kos-fact-label">Subtypes</span>
                    <span class="kos-chips">
                      <For each={subtypes()}>{(subtype) => <TypeChip type={subtype} />}</For>
                    </span>
                  </p>
                </Show>
              </div>
            </Show>
            <nav aria-label={`#${type().name}`} class="kos-segments kos-tabs">
              <A href={typePath(type().id)} end class="kos-segment kos-tab" activeClass="kos-segment-on" inactiveClass="">
                <List size={15} aria-hidden="true" />
                Objects
                <span class="kos-count">{read((lake) => lake.elementsOf(type().id))?.length ?? 0}</span>
              </A>
              <A
                href={typeSettingsPath(type().id)}
                end
                class="kos-segment kos-tab"
                activeClass="kos-segment-on"
                inactiveClass=""
              >
                <Settings size={15} aria-hidden="true" />
                Settings
              </A>
            </nav>
            {props.children}
          </>
        )
      }}
    </Show>
  )
}

// The tabs read the type from the address themselves; the page above shows them only when the
// type exists.
const useTypeInPath = () => {
  const params = useParams()
  return () => typeById(params["id"] ?? "")
}

export function TypeObjectsTab(): JSX.Element {
  const type = useTypeInPath()
  return (
    <Show when={type()}>
      {(type) => <ObjectList type={type()} descendants={treeRows(type().id).map((row) => row.type)} />}
    </Show>
  )
}

export function TypeSettingsTab(): JSX.Element {
  const type = useTypeInPath()
  return <Show when={type()}>{(type) => <TypeFields typeId={type().id} name={type().name} />}</Show>
}

// The title is the type's name, edited in place as in the Library. It is keyed by the type
// (above), so a draft never follows you to another type's page.
function TypeTitle(props: { readonly type: Type }) {
  const type = (): Type => props.type
  const name = createInlineText({ saved: () => type().name, save: renameType(type) })
  return (
    <div class="kos-title-field">
      <h1 class="kos-title">
        <InlineText field={name} label={`Name of #${type().name}`} class="kos-title-input" />
      </h1>
      <InlineTextError field={name} />
    </div>
  )
}

// The objects of the type and of its subtypes, in creation order. "+ New object" adds an unsaved
// row with the cursor in it; naming the row creates the object with this type, and Escape or an
// empty name takes the row away (docs/model.md, "Inline editing").
function ObjectList(props: { readonly type: Type; readonly descendants: ReadonlyArray<Type> }): JSX.Element {
  const ids = createMemo(
    () => (read((lake) => lake.elementsOf(props.type.id)) ?? []).map((object) => object.id),
    [],
    { equals: (a, b) => a.length === b.length && a.every((id, index) => id === b[index]) }
  )
  const [adding, setAdding] = createSignal(false)
  return (
    <table class="kos-grid kos-object-grid">
      <caption class="sr-only">Objects of #{props.type.name}</caption>
      <colgroup>
        <col />
        <col class="kos-col-parent" />
      </colgroup>
      <thead>
        <tr>
          <th scope="col">
            <span class="kos-th">
              <TextIcon size={14} aria-hidden="true" />
              Name
            </span>
          </th>
          <th scope="col">
            <span class="kos-th">
              <Hash size={14} aria-hidden="true" />
              Type
            </span>
          </th>
        </tr>
      </thead>
      <tbody>
        <For each={ids()}>
          {(id) => (
            <Show when={objectById(id)}>
              {(object) => (
                <tr class="kos-row">
                  <td>
                    <A href={objectPath(id)} class="kos-object-link">
                      <span class="kos-truncate">{nameOf(object())}</span>
                    </A>
                  </td>
                  <td class="kos-muted-cell">{typeTagOf(object())}</td>
                </tr>
              )}
            </Show>
          )}
        </For>
        <Show when={ids().length === 0 && !adding()}>
          <tr>
            <td colSpan={2} class="kos-grid-empty">
              No objects yet.
              <Show when={props.descendants.length > 0}>
                {" "}This list will include the objects of {tagList(props.descendants)} too.
              </Show>
            </td>
          </tr>
        </Show>
        <Show when={adding()}>
          <NewObjectRow typeId={props.type.id} done={() => setAdding(false)} />
        </Show>
        <tr class="kos-new-row">
          <td colSpan={2}>
            <button type="button" class="kos-new kos-new-object" onClick={() => setAdding(true)}>
              <Plus size={16} aria-hidden="true" />
              New object
            </button>
          </td>
        </tr>
      </tbody>
    </table>
  )
}

function NewObjectRow(props: { readonly typeId: string; readonly done: () => void }): JSX.Element {
  const name = createInlineText({
    saved: () => "",
    save: async (text) => text.trim() === "" ? undefined : createObject(text, props.typeId),
    onDone: props.done
  })
  return (
    <tr class="kos-row">
      <td colSpan={2}>
        <div class="kos-name-cell">
          <InlineText
            field={name}
            label="Name of the new object"
            placeholder="Name"
            class="kos-cell-input"
            ref={(element) => queueMicrotask(() => element.focus())}
          />
        </div>
        <InlineTextError field={name} />
      </td>
    </tr>
  )
}

export function NotFoundPage() {
  return (
    <p class="kos-empty">
      There is no page here. <A href="/">Go to the Knowledge Lake</A>.
    </p>
  )
}

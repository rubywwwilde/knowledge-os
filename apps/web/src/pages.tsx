// The Lake page, a type's page with its tabs, and the not-found page. The Library, where types are created, is
// in src/library.tsx. A type is renamed in place in either (src/inlineText.tsx).
import * as Queries from "@knowledge-os/lake/queries"
import type { LakeObject } from "@knowledge-os/lake/queries"
import type { Type } from "./schema.ts"
import { A, type RouteSectionProps, useParams } from "@solidjs/router"
import { CircleArrowRight, List, Plus, Search, Settings, Type as TextIcon } from "lucide-solid"
import { createMemo, createSignal, For, type JSX, Show } from "solid-js"
import { type ColumnSpec, createDataTable, DataTableView, focusFromCell, RowCells } from "./dataTable.tsx"
import { FieldValues, TypeProperties } from "./fields.tsx"
import { live } from "./lake/live.ts"
import { kindIcon } from "./typeMarks.tsx"
import { createObject, nameOf, objectById, renameObject, type ValueKind, valueKindOf } from "./objects.ts"
import { createInlineText, InlineText, InlineTextError } from "./inlineText.tsx"
import { LIBRARY_TYPES_PATH, objectPath, typePath, typeSettingsPath } from "./paths.ts"
import { subtypesOf, typeById } from "./schema.ts"
import { renameType } from "./schemaForms.ts"
import { parentOf, tagList, treeRows } from "./typeTree.ts"
import { ObjectTile, TypeChip, TypeTile } from "./typeMarks.tsx"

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
                <span class="kos-count">{live(Queries.elementsOf, type().id).length}</span>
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
    // Keyed, so another type's table starts with no sort and every column showing.
    <Show when={type()} keyed>
      {(type) => <ObjectList type={type} descendants={treeRows(type.id).map((row) => row.type)} />}
    </Show>
  )
}

export function TypeSettingsTab(): JSX.Element {
  const type = useTypeInPath()
  return <Show when={type()}>{(type) => <TypeProperties typeId={type().id} />}</Show>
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

// The objects of the type and of its subtypes, in creation order until a column sorts them, as
// every table does (src/dataTable.tsx). The columns are the object's name, then the fields the
// type gives its elements, as Settings lists them; a field only some objects have isn't a column.
// A field's cell edits its values as the object's page does. "+ New object" adds an unsaved row
// with the cursor in it; naming the row creates the object with this type, and Escape or an
// empty name takes the row away (docs/model.md, "Inline editing").
function ObjectList(props: { readonly type: Type; readonly descendants: ReadonlyArray<Type> }): JSX.Element {
  // A memo, so the rows stay subscribed: TanStack reads them outside Solid's tracking.
  const objects = createMemo(() => live(Queries.elementsOf, props.type.id))
  const fields = () => live(Queries.fieldsOf, props.type.id)
  const data = createDataTable<LakeObject>({
    rows: objects,
    rowId: (object) => object.id,
    columns: () => [nameColumn, ...fields().map((field) => fieldColumn(field.id, field.name))]
  })
  const [adding, setAdding] = createSignal(false)
  return (
    <DataTableView data={data} caption={`Objects of #${props.type.name}`} class="kos-object-grid">
      <For each={data.rowIds()}>{(id) => <ObjectRow id={id} columns={data.columnIds} />}</For>
      <Show when={data.rowIds().length === 0 && !adding()}>
        <tr>
          <td colSpan={data.span()} class="kos-grid-empty">
            No objects yet.
            <Show when={props.descendants.length > 0}>
              {" "}This list will include the objects of {tagList(props.descendants)} too.
            </Show>
          </td>
        </tr>
      </Show>
      <Show when={adding()}>
        <NewObjectRow typeId={props.type.id} span={data.span()} done={() => setAdding(false)} />
      </Show>
      <tr class="kos-new-row">
        <td colSpan={data.span()}>
          <button type="button" class="kos-new kos-new-object" onClick={() => setAdding(true)}>
            <Plus size={16} aria-hidden="true" />
            New object
          </button>
        </td>
      </tr>
    </DataTableView>
  )
}

const NAME_COLUMN = "name"

// Unnamed objects show as "Untitled" and sort with the empty values, last.
const nameColumn: ColumnSpec<LakeObject> = {
  id: NAME_COLUMN,
  label: "Name",
  icon: TextIcon,
  width: 280,
  sortValue: (object) => object.name === "" ? undefined : object.name,
  hideable: false
}

// A field's column, named by its property's ID. Numbers sort as numbers and dates by day; objects
// by their names, the first value first. A field with no values sorts last.
const fieldColumn = (propertyId: string, name: string): ColumnSpec<LakeObject> => {
  const kind = valueKindOf(propertyId)
  return {
    id: propertyId,
    label: name,
    icon: kindIcon[kind],
    width: 200,
    sortValue: (object) => sortValueOf(object.id, propertyId, kind),
    hideable: true
  }
}

const sortValueOf = (objectId: string, propertyId: string, kind: ValueKind): string | number | undefined => {
  const values = live(Queries.valuesOf, objectId)?.fields
    .find((entry) => entry.property.id === propertyId)?.values ?? []
  if (values.length === 0) return undefined
  if (kind === "numbers") return Number(values[0]?.object.name)
  return values.map((value) => nameOf(value.object)).join(", ")
}

// An object's row. Its values are read once for all its cells.
function ObjectRow(props: { readonly id: string; readonly columns: () => ReadonlyArray<string> }): JSX.Element {
  const values = () => live(Queries.valuesOf, props.id)
  const entry = (propertyId: string) => values()?.fields.find((each) => each.property.id === propertyId)
  return (
    <tr class="kos-row">
      <RowCells
        columns={props.columns}
        cell={(id) =>
          id === NAME_COLUMN ? <ObjectNameCell id={props.id} /> : (
            <td class="kos-values-cell">
              <div class="kos-cell-values">
                <FieldValues objectId={props.id} propertyId={id} entry={() => entry(id)} />
              </div>
            </td>
          )}
      />
    </tr>
  )
}

// An object's name cell works as a type's does in the Library: clicking anywhere in it edits the
// name, and the round arrow at its right edge opens the object's page. Its tile is an object's
// (src/typeMarks.tsx), in its type's colour, which tells the objects of a subtype from the rest.
function ObjectNameCell(props: { readonly id: string }): JSX.Element {
  let input: HTMLInputElement | undefined
  const object = () => objectById(props.id)
  const label = () => {
    const current = object()
    return current === undefined ? "Untitled" : nameOf(current)
  }
  const name = createInlineText({ saved: () => object()?.name ?? "", save: renameObject(props.id) })
  const type = () => {
    const typeId = object()?.typeIds[0]
    return typeId === undefined ? undefined : typeById(typeId)
  }
  return (
    <td>
      <div class="kos-name-cell" onMouseDown={(event) => focusFromCell(event, input)}>
        <ObjectTile type={type()} size="sm" />
        <InlineText
          field={name}
          label={`Name of ${label()}`}
          placeholder="Untitled"
          class="kos-cell-input"
          ref={(element) => (input = element)}
        />
        <A href={objectPath(props.id)} aria-label={`Open ${label()}`} title={`Open ${label()}`} class="kos-open">
          <CircleArrowRight size={17} aria-hidden="true" />
        </A>
      </div>
      <InlineTextError field={name} />
    </td>
  )
}

function NewObjectRow(props: { readonly typeId: string; readonly span: number; readonly done: () => void }): JSX.Element {
  const name = createInlineText({
    saved: () => "",
    save: async (text) => text.trim() === "" ? undefined : createObject(text, props.typeId),
    onDone: props.done
  })
  return (
    <tr class="kos-row">
      <td colSpan={props.span}>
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

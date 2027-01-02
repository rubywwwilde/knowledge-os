// The Lake page, a type's page with its tabs, and the not-found page. The Library, where types are created, is
// in src/library.tsx. A type is renamed in place in either (src/inlineText.tsx).
import * as Queries from "@knowledge-os/lake/queries"
import type { LakeObject, Value } from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import type { Type } from "./schema.ts"
import { A, type RouteSectionProps, useNavigate, useParams } from "@solidjs/router"
import { List, Plus, Search, Settings, Type as TextIcon } from "lucide-solid"
import { createMemo, For, type JSX, Show } from "solid-js"
import { AddFolder } from "./addFolder.tsx"
import { NewRow } from "./commands/object/index.ts"
import { type ColumnSpec, createDataTable, DataRow, DataTableView, focusFromCell, RowCells, type RowPlace } from "./dataTable.tsx"
import { FileCell, fileColumns, isFileColumn } from "./fileColumns.tsx"
import { FieldValues, TypeProperties } from "./fields.tsx"
import { live } from "./lake/live.ts"
import { kindIcon } from "./typeMarks.tsx"
import { editsInLine, nameEdit, nameOf, objectById, shownTypeOf, type ValueKind, valueKindOf } from "./objects.ts"
import { createInlineText, InlineText, InlineTextError } from "./inlineText.tsx"
import { LIBRARY_TYPES_PATH, objectPath, searchPath, typePath, typeSettingsPath } from "./paths.ts"
import { subtypesOf, typeById, types } from "./schema.ts"
import { Tab, Tabs } from "./tabs.tsx"
import { dispatch } from "./screen/CommandBus.ts"
import { screenElement } from "./screen/element.ts"
import { cellObjectOf, keys } from "./screen/keys.ts"
import { heldKeys, newObjectOpen } from "./screen/tab.ts"
import { isFileType, isFolderType, isRecordedType, isTextType, parentOf, tagList, treeRows } from "./typeTree.ts"
import { ObjectTile, OpenTile, TypeChip, TypeTile } from "./typeMarks.tsx"
import { UploadFile } from "./uploadFile.tsx"

export function LakePage() {
  const navigate = useNavigate()
  let field: HTMLInputElement | undefined
  const search = (event: SubmitEvent) => {
    event.preventDefault()
    const question = field?.value.trim() ?? ""
    if (question !== "") navigate(searchPath(question))
  }
  return (
    <>
      <h1 class="kos-title">Knowledge Lake</h1>
      <form role="search" onSubmit={search}>
        <label class="kos-search">
          <span class="sr-only">Search the notes</span>
          <Search size={16} aria-hidden="true" />
          <input ref={field} type="search" placeholder="Search the notes" />
        </label>
      </form>

      <Show when={types().length === 0}>
        <p class="kos-empty kos-section">
          No types of your own yet. <A href={LIBRARY_TYPES_PATH}>Create the first one in the Library</A>.
        </p>
      </Show>
      {/* Never empty: #text, #file and #folder are always there (src/schema.ts). */}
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
            <Tabs label={`#${type().name}`}>
              <Tab href={typePath(type().id)} icon={List} label="Objects" count={live(Queries.elementsOf, type().id).length} />
              <Tab href={typeSettingsPath(type().id)} icon={Settings} label="Settings" />
            </Tabs>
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

// The title is the type's name, edited in place as in the Library; `#text`, `#file` and `#folder`,
// which are built in, only show it. It is keyed by the type (above), so a draft never follows you to
// another type's page.
function TypeTitle(props: { readonly type: Type }) {
  const type = (): Type => props.type
  if (type().builtIn) return <h1 class="kos-title">{type().name}</h1>
  const name = createInlineText({
    key: keys.name("typeTitle", type().id),
    saved: () => type().name,
    target: { rename: type().id }
  })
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
// `#file`'s table has, after the name, what the Lake keeps about each file (src/fileColumns.tsx).
// A field's cell edits its values as the object's page does. "+ New object" adds an unsaved row
// with the cursor in it; naming the row creates the object with this type, and Escape or an
// empty name takes the row away (docs/model.md, "Inline editing"). In `#text` or a type under it
// the object created is a text, in plain text, and its page takes its words. Whether the row is
// open is the tab's state (src/screen/tables.ts, `newObjects`). `#file` and `#folder` have no
// "+ New object": their objects are the files the folder watch finds and the folders it watches
// (docs/model.md, "File" and "Folder"). `#folder` has "+ Add folder" in its place, which has the
// server watch one more folder (src/addFolder.tsx). `#file` has "Upload file" there, which sends
// one file of this device to the server (src/uploadFile.tsx).
//
// With `only`, the table lists those of the type's objects alone, as a folder's page lists its
// files in `#file`'s table (src/folderFiles.tsx): with their own caption and empty line, without
// "Upload file", and with the `hidden` columns hidden at first.
//
// The table draws only the rows near the screen (src/dataTable.tsx), so a type with tens of
// thousands of objects draws a screenful of rows, not all of them; it still reads every object.
// The lines after the rows are always drawn.
export function ObjectList(props: {
  readonly type: Type
  readonly descendants: ReadonlyArray<Type>
  readonly only?: {
    readonly rows: () => ReadonlyArray<LakeObject>
    readonly caption: string
    readonly empty: string
    readonly hidden: ReadonlyArray<string>
  }
}): JSX.Element {
  // A memo, so the rows stay subscribed: TanStack reads them outside Solid's tracking.
  const objects = createMemo(() => props.only?.rows() ?? live(Queries.elementsOf, props.type.id))
  const fields = () => live(Queries.fieldsOf, props.type.id)
  const data = createDataTable<LakeObject>({
    rows: objects,
    rowId: (object) => object.id,
    hidden: props.only?.hidden,
    columns: () => [
      nameColumn,
      ...(isFileType(props.type) ? fileColumns : []),
      ...fields().map((field) => fieldColumn(field.id, field.name))
    ]
  })
  // The rows the tab holds something for, as a refused value, which stay drawn when scrolled away.
  const kept = createMemo(() => new Set(heldKeys().flatMap((key) => cellObjectOf(key) ?? [])))
  const adding = () => newObjectOpen(props.type.id)
  const line = screenElement(keys.newObjectLine(props.type.id))
  const empty = (): JSX.Element =>
    props.only !== undefined
      ? props.only.empty
      : isFileType(props.type)
      ? (
        <>
          No files yet. <A href={typePath(SystemTypeId.folder)}>Add a folder</A>, and its files show here, or upload a file.
        </>
      )
      : isFolderType(props.type)
      ? "No folders yet. Add one, and the server keeps its files here."
      : "No objects yet."
  return (
    <DataTableView
      data={data}
      caption={props.only?.caption ?? `Objects of #${props.type.name}`}
      class="kos-object-grid"
      rows={{ ids: data.rowIds, row: (id, place) => <ObjectRow id={id} place={place} columns={data.columnIds} />, kept }}
      after={
        <>
          <Show when={data.rowIds().length === 0 && !adding()}>
            <tr>
              <td colSpan={data.span()} class="kos-grid-empty">
                {empty()}
                <Show when={props.descendants.length > 0}>
                  {" "}This list will include the objects of {tagList(props.descendants)} too.
                </Show>
              </td>
            </tr>
          </Show>
          <Show when={adding()}>
            <NewObjectRow type={props.type} span={data.span()} />
          </Show>
          <Show when={isFolderType(props.type)}>
            <tr class="kos-new-row">
              <td colSpan={data.span()}>
                <AddFolder />
              </td>
            </tr>
          </Show>
          <Show when={isFileType(props.type) && props.only === undefined}>
            <tr class="kos-new-row">
              <td colSpan={data.span()}>
                <UploadFile />
              </td>
            </tr>
          </Show>
          <Show when={!isRecordedType(props.type)}>
            <tr class="kos-new-row">
              <td colSpan={data.span()}>
                <button
                  ref={line.ref}
                  type="button"
                  class="kos-new kos-new-object"
                  onClick={() => dispatch(new NewRow({ typeId: props.type.id }))}
                >
                  <Plus size={16} aria-hidden="true" />
                  New object
                </button>
              </td>
            </tr>
          </Show>
        </>
      }
    />
  )
}

const NAME_COLUMN = "name"

// Unnamed objects show as "Untitled" and sort with the empty values, last. A text sorts by its
// words, which it shows in place of a name.
const nameColumn: ColumnSpec<LakeObject> = {
  id: NAME_COLUMN,
  label: "Name",
  icon: TextIcon,
  width: 280,
  sortValues: () => (object) => object.text ?? (object.name === "" ? undefined : object.name),
  hideable: false
}

// A field's column, named by its property's ID. Numbers sort as numbers and dates by day; objects
// by their names, the first value first. A field with no values sorts last. The sort reads the
// property's values on every object at once (`Queries.valuesOfPropertyOnAll`).
const fieldColumn = (propertyId: string, name: string): ColumnSpec<LakeObject> => {
  const kind = valueKindOf(propertyId)
  return {
    id: propertyId,
    label: name,
    icon: kindIcon[kind],
    width: 200,
    sortValues: () => {
      const valuesOn = new Map(live(Queries.valuesOfPropertyOnAll, propertyId).map((entry) => [entry.id, entry.values]))
      return (object) => sortValueOf(valuesOn.get(object.id) ?? [], kind)
    },
    hideable: true
  }
}

const sortValueOf = (values: ReadonlyArray<Value>, kind: ValueKind): string | number | undefined => {
  if (values.length === 0) return undefined
  if (kind === "numbers") return Number(values[0]?.object.name)
  return values.map((value) => nameOf(value.object)).join(", ")
}

// An object's row. Its values are read once for all its cells.
function ObjectRow(props: {
  readonly id: string
  readonly place: RowPlace
  readonly columns: () => ReadonlyArray<string>
}): JSX.Element {
  const values = () => live(Queries.valuesOf, props.id)
  const entry = (propertyId: string) => values()?.fields.find((each) => each.property.id === propertyId)
  return (
    <DataRow place={props.place} class="kos-row">
      <RowCells
        columns={props.columns}
        cell={(id) =>
          id === NAME_COLUMN
            ? <ObjectNameCell id={props.id} />
            : isFileColumn(id)
            ? <FileCell objectId={props.id} columnId={id} />
            : (
            <td class="kos-values-cell">
              <div class="kos-cell-values">
                <FieldValues place="cell" objectId={props.id} propertyId={id} entry={() => entry(id)} />
              </div>
            </td>
          )}
      />
    </DataRow>
  )
}

// An object's name cell works as a type's does in the Library: clicking anywhere in it edits the
// name, and its tile opens the object's page (docs/model.md, "Inline editing"). The tile is an
// object's (src/typeMarks.tsx), in its type's colour, which tells the objects of a subtype from
// the rest. A text without a name shows its words: the cell edits them, unless they have a line
// break, when they are edited on its page.
function ObjectNameCell(props: { readonly id: string }): JSX.Element {
  let input: HTMLInputElement | undefined
  const object = () => objectById(props.id)
  const label = () => {
    const current = object()
    return current === undefined ? "Untitled" : nameOf(current)
  }
  const edit = nameEdit(props.id, object)
  const name = createInlineText({
    key: keys.name("cell", props.id),
    saved: edit.saved,
    get target() {
      return edit.target
    }
  })
  const inLine = () => {
    const current = object()
    return current === undefined || editsInLine(current)
  }
  const type = () => {
    const current = object()
    const typeId = current === undefined ? undefined : shownTypeOf(current.typeIds)
    return typeId === undefined ? undefined : typeById(typeId)
  }
  return (
    <td>
      <div class="kos-control kos-name-cell" onMouseDown={(event) => focusFromCell(event, input)}>
        <OpenTile href={objectPath(props.id)} name={label()}>
          <ObjectTile type={type()} size="sm" open />
        </OpenTile>
        <Show when={inLine()} fallback={<span class="kos-ref-name">{label()}</span>}>
          <InlineText
            field={name}
            label={`Name of ${label()}`}
            placeholder="Untitled"
            class="kos-cell-input"
            ref={(element) => (input = element)}
          />
        </Show>
      </div>
      <InlineTextError field={name} />
    </td>
  )
}

// The row goes once its object is created, on Escape, or when it is left blank (text:save).
function NewObjectRow(props: { readonly type: Type; readonly span: number }): JSX.Element {
  const name = createInlineText({
    key: keys.newObject(props.type.id),
    saved: () => "",
    // A text written in the app is plain text: its page gives it no markup.
    target: { newObject: props.type.id, formatId: isTextType(props.type) ? SystemTypeId.plaintext : undefined }
  })
  return (
    <tr class="kos-row">
      <td colSpan={props.span}>
        <div class="kos-control kos-name-cell">
          <InlineText
            field={name}
            label="Name of the new object"
            placeholder="Name"
            class="kos-cell-input"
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

// A folder's files, under its page's sheet (docs/model.md, "Folder"), with two tabs, the switch
// a type's page has (src/tabs.tsx): Table, `#file`'s table with this folder's files alone, and
// Tree, the same files as a tree. Each tab has its own address (src/paths.ts), as a type's tabs
// do, so a reload keeps the tab, and Back goes to the one before.
//
// A stopgap: the Lake has no objects for subfolders (MAR-166) and no relation between a folder
// and its files (MAR-204), so the files are found here by their placement, and the tree is built
// from their paths, split at "/". Once MAR-166 makes subfolders objects, a subfolder here becomes
// one, with its tile and page, and once MAR-204 makes a file's folder its property, the files come
// from that property. Then this file goes, with the line of src/objectPage.tsx that uses it, the
// Tree tab's route (src/App.tsx, src/paths.ts) and the `only` of `ObjectList` (src/pages.tsx).
//
// Both tabs list the files in the folder now: not one that is gone from it, nor one whose object
// is in the trash (as `#file`'s table leaves those out). The table has every column `#file`'s
// has, in creation order until a column sorts it; its Folder column, the same folder in every
// row, starts hidden.
//
// The tree's root is the folder itself: its first level is what is directly in the folder. Each
// level lists its subfolders first, then its files, each by name, compared as the tables compare
// text: by the reader's language, ignoring case and accents, with numbers by their value ("note 2"
// before "note 10").
//
// A subfolder is a button that expands and collapses it, as a type's arrow does in the Library;
// it is not an object, so it has a folder icon and no tile, and opens no page. Every subfolder
// starts collapsed. Which are open holds while the page is open, across the tabs, and isn't
// remembered: leaving the page or a reload closes them, as a table's sort is forgotten. A file
// is a link to its page, its tile and its name, as the sidebar's types are links. The tree is
// nested lists, each subfolder's button saying whether it is expanded, so Tab, Enter and Space
// work as on any button and link, and a screen reader hears the levels.
//
// The tree is built only while the Tree tab shows: the Table tab of a folder of tens of thousands
// of files doesn't build it again after every change to the Lake. The Table tab is
// `DataTableView`, which draws only the rows near the screen (src/dataTable.tsx). A known limit:
// the tree has no such window, and draws every file of an expanded subfolder at once, so a
// subfolder with thousands of files is slow to open.
import * as Queries from "@knowledge-os/lake/queries"
import type { LakeObject } from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { A, useParams } from "@solidjs/router"
import { ChevronRight, Folder, FolderOpen, FolderTree as TreeIcon, Table } from "lucide-solid"
import { createMemo, createSignal, For, type JSX, Show } from "solid-js"
import { Dynamic } from "solid-js/web"
import { FOLDER_COLUMN } from "./fileColumns.tsx"
import { FolderState } from "./folderState.tsx"
import { live } from "./lake/live.ts"
import { nameOf, objectById, shownTypeOf } from "./objects.ts"
import { ObjectList } from "./pages.tsx"
import { folderTreePath, objectPath } from "./paths.ts"
import { typeById } from "./schema.ts"
import { Tab, Tabs } from "./tabs.tsx"
import { ObjectTile } from "./typeMarks.tsx"

// As the tables sort text (src/dataTable.tsx).
const byName = new Intl.Collator(undefined, { sensitivity: "base", numeric: true })

// Equal names in another case or spelling still come in one order.
const compare = (a: string, b: string): number => byName.compare(a, b) || (a < b ? -1 : a > b ? 1 : 0)

// A level of the tree: the folder itself, whose path is "", or a subfolder, by its path in the
// folder, such as "notes/2026".
interface Level {
  readonly name: string
  // The paths of its subfolders, and the IDs of its files, each in order.
  readonly subfolders: ReadonlyArray<string>
  readonly files: ReadonlyArray<string>
  // The files in it and in every subfolder under it.
  readonly count: number
}

interface Building {
  readonly name: string
  readonly subfolders: Set<string>
  readonly files: Array<LakeObject>
  count: number
}

const lastName = (path: string): string => path.slice(path.lastIndexOf("/") + 1)

// Every level, by its path.
const levelsOf = (placed: ReadonlyArray<{ readonly path: string; readonly object: LakeObject }>): ReadonlyMap<string, Level> => {
  const building = new Map<string, Building>()
  const level = (path: string, name: string): Building => {
    let found = building.get(path)
    if (found === undefined) {
      found = { name, subfolders: new Set(), files: [], count: 0 }
      building.set(path, found)
    }
    return found
  }
  for (const { path, object } of placed) {
    const names = path.split("/")
    let at = level("", "")
    let atPath = ""
    at.count++
    for (const name of names.slice(0, -1)) {
      const next = atPath === "" ? name : `${atPath}/${name}`
      at.subfolders.add(next)
      at = level(next, name)
      atPath = next
      at.count++
    }
    at.files.push(object)
  }
  return new Map(
    [...building].map(([path, each]) => [path, {
      name: each.name,
      subfolders: [...each.subfolders].sort((a, b) => compare(lastName(a), lastName(b))),
      files: each.files.sort((a, b) => compare(nameOf(a), nameOf(b))).map((object) => object.id),
      count: each.count
    }])
  )
}

// The files, on a folder's page, under how the folder is doing (src/folderState.tsx); nothing on any other object's.
export function FolderFiles(props: { readonly id: string }): JSX.Element {
  const isFolder = () => objectById(props.id)?.typeIds.includes(SystemTypeId.folder) === true
  return (
    <Show when={isFolder()}>
      <FolderPanel id={props.id} />
    </Show>
  )
}

const noFiles = "No files in this folder yet."

function FolderPanel(props: { readonly id: string }): JSX.Element {
  const params = useParams()
  const onTree = () => params["tab"] === "tree"
  // Every file not in the trash, in creation order, read once for both tabs.
  const all = createMemo(() => live(Queries.elementsOf, SystemTypeId.file))
  const objects = createMemo(() => new Map(all().map((object) => [object.id, object])))
  const placed = createMemo(() =>
    live(Queries.filesIn, props.id).flatMap((file) => {
      const object = objects().get(file.id)
      return file.gone || file.path === null || object === undefined ? [] : [{ path: file.path, object }]
    })
  )
  const rows = createMemo(() => {
    const here = new Set(placed().map(({ object }) => object.id))
    return all().filter((object) => here.has(object.id))
  })
  // Here rather than in the tree, so the open subfolders stay open while the table is shown.
  const [expanded, setExpanded] = createSignal<ReadonlySet<string>>(new Set())
  const toggle = (path: string) =>
    setExpanded((before) => {
      const after = new Set(before)
      if (!after.delete(path)) after.add(path)
      return after
    })
  const folderName = () => {
    const folder = objectById(props.id)
    return folder === undefined ? "the folder" : nameOf(folder)
  }
  const fileType = () => typeById(SystemTypeId.file)
  return (
    // No frame and no heading: the switch stands under the sheet as a type's tabs stand under its
    // title, and the table or the tree under the switch as on a type's page. The table follows
    // the switch directly, so the type page's spacing between them holds here too.
    <section class="kos-folder-files" aria-label="Files">
      <FolderState id={props.id} />
      {/* The page doesn't scroll to its top when a tab opens: these tabs are under the sheet. */}
      <Tabs label={`Files of ${folderName()}`}>
        <Tab href={objectPath(props.id)} icon={Table} label="Table" count={rows().length} noScroll />
        <Tab href={folderTreePath(props.id)} icon={TreeIcon} label="Tree" noScroll />
      </Tabs>
      <Show
        when={onTree()}
        fallback={
          <Show when={fileType()}>
            {(type) => (
              <ObjectList
                type={type()}
                descendants={[]}
                only={{ rows, caption: `Files of ${folderName()}`, empty: noFiles, hidden: [FOLDER_COLUMN] }}
              />
            )}
          </Show>
        }
      >
        <FolderTree placed={placed} objects={objects} expanded={(path) => expanded().has(path)} toggle={toggle} />
      </Show>
    </section>
  )
}

// The Tree tab: the tree is built here, so only while the tab shows.
function FolderTree(props: {
  readonly placed: () => ReadonlyArray<{ readonly path: string; readonly object: LakeObject }>
  readonly objects: () => ReadonlyMap<string, LakeObject>
  readonly expanded: (path: string) => boolean
  readonly toggle: (path: string) => void
}): JSX.Element {
  const levels = createMemo(() => levelsOf(props.placed()))
  const tree: Tree = { levels, objects: props.objects, expanded: props.expanded, toggle: props.toggle }
  return (
    <Show when={levels().has("")} fallback={<p class="kos-empty kos-folder-body">{noFiles}</p>}>
      <div class="kos-folder-body">
        <LevelList tree={tree} path="" />
      </div>
    </Show>
  )
}

interface Tree {
  readonly levels: () => ReadonlyMap<string, Level>
  readonly objects: () => ReadonlyMap<string, LakeObject>
  readonly expanded: (path: string) => boolean
  readonly toggle: (path: string) => void
}

// What is directly in a level. Its rows are keyed by paths and IDs, so they stay in the page,
// with the focus in them, while the Lake changes.
function LevelList(props: { readonly tree: Tree; readonly path: string }): JSX.Element {
  const level = () => props.tree.levels().get(props.path)
  return (
    <ul class="kos-folder-tree" classList={{ "kos-folder-nested": props.path !== "" }}>
      <For each={level()?.subfolders ?? []}>{(path) => <SubfolderRow tree={props.tree} path={path} />}</For>
      <For each={level()?.files ?? []}>{(id) => <FileRow tree={props.tree} id={id} />}</For>
    </ul>
  )
}

// A subfolder: its arrow, a folder icon, its name and how many files are under it. A screen
// reader hears the button as "notes, 12 files".
function SubfolderRow(props: { readonly tree: Tree; readonly path: string }): JSX.Element {
  const level = () => props.tree.levels().get(props.path)
  const open = () => props.tree.expanded(props.path)
  const count = () => level()?.count ?? 0
  return (
    <li>
      <button
        type="button"
        class="kos-control kos-folder-row"
        aria-expanded={open()}
        aria-label={`${level()?.name ?? ""}, ${count()} ${count() === 1 ? "file" : "files"}`}
        onClick={() => props.tree.toggle(props.path)}
      >
        <span class="kos-folder-arrow" aria-hidden="true">
          <ChevronRight size={14} />
        </span>
        <Dynamic component={open() ? FolderOpen : Folder} size={16} aria-hidden="true" class="kos-folder-icon" />
        <span class="kos-truncate">{level()?.name}</span>
        <span class="kos-count">{count()}</span>
      </button>
      <Show when={open()}>
        <LevelList tree={props.tree} path={props.path} />
      </Show>
    </li>
  )
}

// A file: a link to its page, with its tile in its type's colour and its name. The space before
// the tile is where a subfolder has its arrow, so tiles and folder icons line up.
function FileRow(props: { readonly tree: Tree; readonly id: string }): JSX.Element {
  const object = () => props.tree.objects().get(props.id)
  const name = () => {
    const shown = object()
    return shown === undefined ? "" : nameOf(shown)
  }
  const type = () => {
    const typeId = shownTypeOf(object()?.typeIds ?? [])
    return typeId === undefined ? undefined : typeById(typeId)
  }
  return (
    <li>
      <A href={objectPath(props.id)} class="kos-control kos-folder-row">
        <span class="kos-folder-arrow" aria-hidden="true" />
        <ObjectTile type={type()} size="sm" />
        <span class="kos-truncate">{name()}</span>
      </A>
    </li>
  )
}

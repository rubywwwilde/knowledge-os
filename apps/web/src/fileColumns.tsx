// `#file`'s table shows what the Lake keeps itself about each file, after the name: its folder,
// path, size, media type and modification time, and how many other files have the same content
// (docs/model.md, "File"). They look as property columns do, sort and hide as they do, but they
// aren't properties: their cells can't be edited.
// A stopgap until those facts become a file's properties (MAR-204); then this file goes, with the
// lines of src/pages.tsx that name it and `export` on `FolderValue` in src/fileRows.tsx.
//
// A cell reads and writes what the file's page does (src/fileRows.tsx): the folder as its tile and
// name, the last folder and path of a file that is gone from the folder, nothing for an uploaded
// file's folder and path, and nothing for the size, media type and time of a file whose first
// version hasn't arrived.
//
// The "Processing" column is the one that isn't a fact of the Lake: it shows the pipeline's state
// for the file's version, asked of the server (src/processing.ts, src/processingColumn.tsx). It
// can't be sorted, so it is written as an object literal, not through `column`.
//
// A cell reads its own file's facts. A sort reads every file's at once (`Queries.allFiles`), so
// sorting a table of tens of thousands of files is one query rather than one per file.
import * as Queries from "@knowledge-os/lake/queries"
import type { FileFacts, LakeObject } from "@knowledge-os/lake/queries"
import { Clock, Files, Folder, FolderTree, HardDrive, Shapes, Workflow } from "lucide-solid"
import { type JSX, Show } from "solid-js"
import type { ColumnSpec } from "./dataTable.tsx"
import { FolderValue } from "./fileRows.tsx"
import { exactSize, modifiedTime, roundSize } from "./files.ts"
import { live } from "./lake/live.ts"
import { nameOf, objectById } from "./objects.ts"
import { ProcessingCell } from "./processingColumn.tsx"
import { SameContentCell, sameContentOrder } from "./sameContent.tsx"

const factsOf = (objectId: string): FileFacts | undefined => live(Queries.file, objectId)

const folderOf = (facts: FileFacts | undefined): LakeObject | undefined =>
  facts?.folderId === null || facts?.folderId === undefined ? undefined : objectById(facts.folderId)

// Each column's ID starts so, which no property's ID does.
const PREFIX = "file:"

export const isFileColumn = (columnId: string): boolean => columnId.startsWith(PREFIX)

// The Folder column, which a folder's page hides at first (src/folderFiles.tsx).
export const FOLDER_COLUMN = `${PREFIX}folder`

interface FileColumn {
  readonly spec: ColumnSpec<LakeObject>
  readonly cell: (facts: FileFacts) => JSX.Element
}

const text = (shown: string, title?: string): JSX.Element => (
  <span class="kos-sheet-text kos-truncate" title={title ?? shown}>{shown}</span>
)

const column = (
  id: string,
  label: string,
  icon: ColumnSpec<LakeObject>["icon"],
  width: number,
  // Called once for a sort, so what it reads besides the facts, such as the folders' names, is
  // read for all the rows; it gives each file's value.
  sortValue: () => (facts: FileFacts) => string | number | undefined,
  cell: (facts: FileFacts) => JSX.Element
): FileColumn => ({
  spec: {
    id: PREFIX + id,
    label,
    icon,
    width,
    sortValues: () => {
      const facts = new Map(live(Queries.allFiles).map((each) => [each.id, each]))
      const valueOf = sortValue()
      return (object) => {
        const found = facts.get(object.id)
        return found === undefined ? undefined : valueOf(found)
      }
    },
    hideable: true
  },
  cell
})

// In the order of the file's page, but for Processing, which comes first after the name so that a
// person sees each file's name and state together without scrolling sideways. Size sorts as a number, Modified by the time.
const columns: ReadonlyArray<FileColumn> = [
  {
    spec: { id: `${PREFIX}processing`, label: "Processing", icon: Workflow, width: 170, hideable: true },
    cell: (facts) => <ProcessingCell facts={facts} />
  },
  // By the folder's name, which the sort reads for every folder, so renaming one sorts anew.
  column("folder", "Folder", Folder, 150, () => {
    const names = new Map(live(Queries.folders).map((folder) => [folder.id, nameOf(folder)]))
    return (facts) => facts.folderId === null ? undefined : names.get(facts.folderId)
  }, (facts) => <Show when={folderOf(facts)}>{(folder) => <FolderValue folder={folder()} />}</Show>),
  column("path", "Path", FolderTree, 240, () => (facts) => facts.path ?? undefined, (facts) =>
    <Show when={facts.path}>{(path) => text(path())}</Show>),
  // Sorted, the files that are here with one content stand together. The cell reads the counts itself, since another file's change moves them.
  column("sameContent", "Same content", Files, 170, sameContentOrder, (facts) => <SameContentCell facts={facts} />),
  column("size", "Size", HardDrive, 100, () => (facts) => facts.version?.size, (facts) =>
    <Show when={facts.version}>{(version) => text(roundSize(version().size), exactSize(version().size))}</Show>),
  column("mediaType", "Media type", Shapes, 150, () => (facts) => facts.version === null ? undefined : facts.mediaType, (facts) =>
    <Show when={facts.version}>{text(facts.mediaType)}</Show>),
  column("modified", "Modified", Clock, 190, () => (facts) => {
    const time = facts.version === null ? Number.NaN : Date.parse(facts.version.modifiedAt)
    return Number.isNaN(time) ? undefined : time
  }, (facts) =>
    <Show when={facts.version}>
      {(version) => (
        <span class="kos-sheet-text kos-truncate">
          <time dateTime={version().modifiedAt}>{modifiedTime(version().modifiedAt)}</time>
        </span>
      )}
    </Show>)
]

export const fileColumns: ReadonlyArray<ColumnSpec<LakeObject>> = columns.map((each) => each.spec)

// A file's cell in one of the columns above; empty for an object that isn't a file. Keyed by the
// file's facts, which keep their identity while they don't change (src/lake/live.ts), so the cell
// is drawn again only when they do.
export function FileCell(props: { readonly objectId: string; readonly columnId: string }): JSX.Element {
  const cell = columns.find((each) => each.spec.id === props.columnId)?.cell
  return (
    <td class="kos-values-cell">
      <div class="kos-cell-values">
        <Show when={cell !== undefined && factsOf(props.objectId)} keyed>
          {(facts) => cell?.(facts)}
        </Show>
      </div>
    </td>
  )
}

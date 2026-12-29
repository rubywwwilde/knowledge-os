// Files with the same content (docs/model.md, "File"). Two files with the same bytes stay two files, each with its own page
// and history, and each says so: on its page, in `#file`'s table and beside a search result. Worked out from the files'
// current versions (Queries.filesWithContent, Queries.repeatedContents), so it follows every change by itself.
//
// Another copy is a file that is here: the table and the search count those alone, as the search module does. The page also
// names the files gone from their folder and those in the trash, and says which they are. Empty files are no copies.
import * as Queries from "@knowledge-os/lake/queries"
import type { ContentHolder, FileFacts } from "@knowledge-os/lake/queries"
import { A } from "@solidjs/router"
import { createMemo, For, type JSX, Show } from "solid-js"
import { live } from "./lake/live.ts"
import { nameOf, objectById } from "./objects.ts"
import { objectPath } from "./paths.ts"
import { counted, moreFilesWords, sameContentWords } from "./search.ts"

// The files named before the rest are only counted.
const NAMED = 5

type Repeated = ReturnType<typeof Queries.repeatedContents.run>

// How many other files that are here have the file's content.
const othersHere = (facts: FileFacts, repeated: Repeated): number =>
  facts.version === null ? 0 : (repeated[facts.version.contentId]?.here ?? 0) - (facts.gone ? 0 : 1)

const folderNameOf = (id: string): string | undefined => {
  const folderId = live(Queries.file, id)?.folderId
  const folder = folderId === null || folderId === undefined ? undefined : objectById(folderId)
  return folder === undefined ? undefined : nameOf(folder)
}

// The other files that have the content of the file `id`, in the order the page names them.
export const otherFiles = (id: string, contentId: string): ReadonlyArray<ContentHolder> =>
  live(Queries.filesWithContent, contentId).filter((file) => file.id !== id)

// On a file's page: one line for each of the first others, with its folder and path, then how many more there are.
export function SameContentList(props: { readonly files: ReadonlyArray<ContentHolder> }): JSX.Element {
  return (
    <ul>
      <For each={props.files.slice(0, NAMED)}>{(file) => <li class="kos-sheet-text"><OtherFile file={file} /></li>}</For>
      <Show when={props.files.length > NAMED}>
        <li class="kos-sheet-text">{moreFilesWords(props.files.length - NAMED)}</li>
      </Show>
    </ul>
  )
}

// One of the others: its name, which opens its page, then where it is and whether it still is there. A file in the trash has
// no page to open.
function OtherFile(props: { readonly file: ContentHolder }): JSX.Element {
  const place = () =>
    [
      folderNameOf(props.file.id),
      live(Queries.file, props.file.id)?.path ?? undefined,
      props.file.state === "gone" ? "Gone from its folder" : props.file.state === "inTrash" ? "In the trash" : undefined
    ].filter((part) => part !== undefined).map((part) => ` · ${part}`).join("")
  return (
    <>
      <FileLink id={props.file.id} open={props.file.state !== "inTrash"} />
      {place()}
    </>
  )
}

function FileLink(props: { readonly id: string; readonly open: boolean }): JSX.Element {
  const name = () => {
    const object = objectById(props.id)
    return object === undefined ? "" : nameOf(object)
  }
  return <Show when={props.open} fallback={name()}><A class="underline" href={objectPath(props.id)}>{name()}</A></Show>
}

// In the table: how many other files that are here have the file's content; empty when none has.
export function SameContentCell(props: { readonly facts: FileFacts }): JSX.Element {
  const others = createMemo(() => othersHere(props.facts, live(Queries.repeatedContents)))
  return (
    <Show when={others() > 0}>
      <span class="kos-sheet-text kos-truncate">{counted(others(), "other file", "other files")}</span>
    </Show>
  )
}

// What the table sorts by: one number for each content, the least repeated first, so the files that are here with one content
// stand together, and none for a file that no other file here repeats, so those stay at the end either way.
export const sameContentOrder = (): (facts: FileFacts) => number | undefined => {
  const repeated = live(Queries.repeatedContents)
  const placeOf = new Map(
    Object.entries(repeated).sort(([a, x], [b, y]) => x.here - y.here || (a < b ? -1 : 1)).map(([contentId], index) => [contentId, index])
  )
  return (facts) => facts.version !== null && othersHere(facts, repeated) > 0 ? placeOf.get(facts.version.contentId) : undefined
}

// Under a search result: the other files that are here and have the content the passages are from. `fileId` is the file the
// result is shown under. A result stays on the page, or comes back with Back, after that file was trashed, moved away or
// changed; its copies are then named all the more. Only while the shown file itself is the one that has the content, as with
// nearly all results, are the files not looked through.
export function SameContentLine(props: { readonly fileId: string | undefined; readonly contentId: string }): JSX.Element {
  const alone = () =>
    live(Queries.repeatedContents)[props.contentId] === undefined && props.fileId !== undefined &&
    live(Queries.file, props.fileId)?.version?.contentId === props.contentId
  const others = createMemo(() =>
    alone() ? [] : live(Queries.filesWithContent, props.contentId).filter((file) => file.state === "here" && file.id !== props.fileId)
  )
  return (
    <Show when={others().length > 0}>
      <p class="kos-hint">
        {sameContentWords(others().length)}:{" "}
        <For each={others().slice(0, NAMED)}>
          {(file, index) => (
            <>
              {index() === 0 ? "" : ", "}
              <FileLink id={file.id} open />
              <Show when={folderNameOf(file.id)}>{(folder) => ` (${folder()})`}</Show>
            </>
          )}
        </For>
        <Show when={others().length > NAMED}>{` … ${moreFilesWords(others().length - NAMED)}`}</Show>
      </p>
    </Show>
  )
}

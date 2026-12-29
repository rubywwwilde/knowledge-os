// A file's own parts of its page (docs/model.md, "File").
//
// `FileRows` is what the Lake keeps itself about a file, as the first rows of the page's sheet
// (src/fields.tsx): which watched folder it is in and where in it, whether it is gone from it,
// its current version's size, its media type and modification time. A row here looks as a
// property's row does, with an icon and a name in the name column, but its name is plain text:
// it can't be renamed, so it doesn't answer the pointer. A file that is gone from the folder
// keeps its last folder and path, and says so. An uploaded file has neither. "Same content" names
// the other files that have the same bytes, when there are any (src/sameContent.tsx). The media
// type is what the file's name says of its bytes; "Modified" is the file's modification time when
// its current version was first seen.
//
// `FileContent` is a panel of its own under the sheet, a framed surface, with the bytes of the
// version shown: a bar with its title and the download icon, and under it the file itself when the
// browser can show it alone: a picture, a PDF, sound, video, or the start of a text
// (packages/lake, MediaType.ts, `shown`). The bytes come from the server (src/files.ts), so this
// panel needs the server,
// while the rest of the page works without it. It works for a file that is gone from the folder
// too: its bytes are kept.
import { shown } from "@knowledge-os/lake/MediaType"
import * as Queries from "@knowledge-os/lake/queries"
import type { LakeObject } from "@knowledge-os/lake/queries"
import {
  CircleOff,
  Clock,
  Download,
  File as FileIcon,
  Files,
  Folder,
  FolderTree,
  HardDrive,
  Shapes,
  Trash2
} from "lucide-solid"
import { createMemo, createResource, createSignal, type JSX, Match, Show, Switch } from "solid-js"
import { Dynamic } from "solid-js/web"
import {
  contentAddress,
  downloadName,
  exactSize,
  modifiedTime,
  readText,
  roundSize,
  textShown
} from "./files.ts"
import { FileHistory } from "./fileHistory.tsx"
import { live } from "./lake/live.ts"
import { nameOf, objectById, shownTypeOf } from "./objects.ts"
import { objectPath } from "./paths.ts"
import { otherFiles, SameContentList } from "./sameContent.tsx"
import { typeById } from "./schema.ts"
import { ObjectTile, OpenTile } from "./typeMarks.tsx"

// The file's rows, as a group of the sheet. Nothing for an object that isn't a file.
export function FileRows(props: { readonly id: string }): JSX.Element {
  const file = () => live(Queries.file, props.id)
  const folder = () => {
    const id = file()?.folderId
    return id === null || id === undefined ? undefined : objectById(id)
  }
  const others = createMemo(() => {
    const version = file()?.version
    return version === null || version === undefined ? [] : otherFiles(props.id, version.contentId)
  })
  return (
    <Show when={file()}>
      {(file) => (
        <dl class="kos-sheet-group" aria-label="File">
          <Show when={folder()}>
            {(folder) => (
              <Row icon={Folder} name="Folder">
                <FolderValue folder={folder()} />
              </Row>
            )}
          </Show>
          <Show when={file().path}>
            {(path) => (
              <Row icon={FolderTree} name="Path">
                <span class="kos-sheet-text">{path()}</span>
              </Row>
            )}
          </Show>
          <Show when={file().gone}>
            <Row icon={CircleOff} name="In the folder">
              <span class="kos-sheet-text">Gone from the watched folder. Its data is kept.</span>
            </Row>
          </Show>
          <Show when={others().length > 0}>
            <Row icon={Files} name="Same content">
              <SameContentList files={others()} />
            </Row>
          </Show>
          <Show when={file().version}>
            {(version) => (
              <>
                <Row icon={HardDrive} name="Size">
                  <span class="kos-sheet-text" title={exactSize(version().size)}>{roundSize(version().size)}</span>
                </Row>
                <Row icon={Shapes} name="Media type">
                  <span class="kos-sheet-text">{file().mediaType}</span>
                </Row>
                <Row icon={Clock} name="Modified">
                  <span class="kos-sheet-text">
                    <time dateTime={version().modifiedAt}>{modifiedTime(version().modifiedAt)}</time>
                  </span>
                </Row>
              </>
            )}
          </Show>
        </dl>
      )}
    </Show>
  )
}

// The file's content, as a section under the sheet. `name` is the object's name. Nothing for an
// object that isn't a file, or a file whose first version hasn't arrived.
export function FileContent(props: { readonly id: string; readonly name: string }): JSX.Element {
  const file = () => live(Queries.file, props.id)
  return (
    <Show when={file()}>
      {(file) => (
        <Show when={file().version}>
          {(version) => {
            const kind = () => shown(file().mediaType)
            // The file's own name, the last in its path, exactly as the folder has it.
            const name = () => downloadName(file().path, props.name)
            return (
              <>
              <section class="kos-file-content" aria-labelledby="kos-file-content">
                <div class="kos-file-head">
                  <h2 id="kos-file-content" class="kos-file-title">Content</h2>
                  {/* The icon alone; its name is for a screen reader and the pointer's tooltip. */}
                  <a
                    class="kos-control kos-file-download"
                    href={contentAddress(version().contentId)}
                    download={name()}
                    aria-label="Download"
                    title="Download"
                  >
                    <Download size={16} aria-hidden="true" />
                  </a>
                </div>
                {/* Keyed by the content, so a new version is loaded afresh. */}
                <Show
                  when={kind() !== undefined && version().contentId}
                  keyed
                  fallback={<p class="kos-file-note kos-file-none">This kind of file isn't shown here. Download it to open it.</p>}
                >
                  {(contentId) => (
                    <div class="kos-file-show" data-kind={kind()}>
                      <Shown
                        kind={kind()}
                        name={name()}
                        contentId={contentId}
                        size={version().size}
                        mediaType={file().mediaType}
                      />
                    </div>
                  )}
                </Show>
              </section>
              <FileHistory id={props.id} />
              </>
            )
          }}
        </Show>
      )}
    </Show>
  )
}

function Row(props: { readonly icon: typeof FileIcon; readonly name: string; readonly children: JSX.Element }): JSX.Element {
  return (
    <div class="kos-sheet-row">
      <dt class="kos-sheet-label">
        <span class="kos-sheet-fixed">
          <Dynamic component={props.icon} size={16} aria-hidden="true" />
          <span class="kos-truncate">{props.name}</span>
        </span>
      </dt>
      <dd class="kos-sheet-values">{props.children}</dd>
    </div>
  )
}

// The file's folder, as a value that is an object is shown in the sheet (ValueItem in
// src/fields.tsx): its tile opens the folder's page. A folder in the trash says so, and its tile
// opens nothing, because its page isn't shown. The name is plain text here. `#file`'s table shows
// it too (src/fileColumns.tsx).
export function FolderValue(props: { readonly folder: LakeObject }): JSX.Element {
  const type = () => {
    const typeId = shownTypeOf(props.folder.typeIds)
    return typeId === undefined ? undefined : typeById(typeId)
  }
  return (
    <div class="kos-value">
      <span class="kos-control kos-ref kos-ref-fixed" classList={{ "kos-ref-trashed": props.folder.trashed }}>
        <Show when={!props.folder.trashed} fallback={<ObjectTile type={type()} size="xs" />}>
          <OpenTile href={objectPath(props.folder.id)} name={nameOf(props.folder)}>
            <ObjectTile type={type()} size="xs" open />
          </OpenTile>
        </Show>
        <span class="kos-ref-name">{nameOf(props.folder)}</span>
        <Show when={props.folder.trashed}>
          <span class="kos-ref-trash">
            <Trash2 size={12} aria-hidden="true" />
            In trash
          </span>
        </Show>
      </span>
    </div>
  )
}

// The file itself, by the kind of thing the browser shows it as.
function Shown(props: {
  readonly kind: ReturnType<typeof shown>
  readonly name: string
  readonly contentId: string
  readonly size: number
  readonly mediaType: string
}): JSX.Element {
  // A picture, sound or video that didn't load: the server can't be reached or has no such
  // bytes, or the bytes aren't what the file's name says.
  const [failed, setFailed] = createSignal(false)
  const address = () => contentAddress(props.contentId, props.mediaType)
  const label = () => `Preview of ${props.name}`
  const fail = () => setFailed(true)
  return (
    <Show when={!failed()} fallback={<p class="kos-file-note">The browser couldn't show this file. Download still gives its bytes.</p>}>
      <Switch>
        <Match when={props.kind === "image"}>
          <img class="kos-file-image" src={address()} alt={label()} onError={fail} />
        </Match>
        <Match when={props.kind === "pdf"}>
          {/* The browser's own PDF reader, without its toolbar: the download icon is by the heading. */}
          <iframe class="kos-file-pdf" src={`${address()}#toolbar=0&navpanes=0`} title={label()} />
        </Match>
        <Match when={props.kind === "audio"}>
          <audio class="kos-file-audio" src={address()} controls preload="metadata" aria-label={label()} onError={fail} />
        </Match>
        <Match when={props.kind === "video"}>
          <video class="kos-file-video" src={address()} controls preload="metadata" aria-label={label()} onError={fail} />
        </Match>
        <Match when={props.kind === "text"}>
          <TextShown name={props.name} contentId={props.contentId} size={props.size} />
        </Match>
      </Switch>
    </Show>
  )
}

// The start of a text file, as written: no Markdown is rendered and no HTML is run.
function TextShown(props: { readonly name: string; readonly contentId: string; readonly size: number }): JSX.Element {
  const [read] = createResource(() => readText(props.contentId, props.size))
  return (
    <Switch>
      <Match when={read.error !== undefined}>
        <p class="kos-file-note">The file's text couldn't be read from the server. Download may still work.</p>
      </Match>
      <Match when={read()}>
        {(text) => (
          <>
            <Show when={text().text !== ""} fallback={<p class="kos-file-note">This file is empty.</p>}>
              <pre class="kos-file-text" aria-label={`Preview of ${props.name}`} tabindex="0">{text().text}</pre>
            </Show>
            <Show when={!text().whole}>
              <p class="kos-file-note kos-file-more">
                The first {roundSize(textShown)} of <span title={exactSize(props.size)}>{roundSize(props.size)}</span>. Download gives the rest.
              </p>
            </Show>
          </>
        )}
      </Match>
    </Switch>
  )
}

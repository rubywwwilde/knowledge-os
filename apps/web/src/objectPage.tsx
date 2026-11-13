// An individual object's page: its name, its type as a tag under it, and its fields with their
// values as a sheet below (src/fields.tsx). A text's page shows its words under its name and type,
// in a field of several lines that keeps their line breaks (docs/model.md, "Text"). A file's page
// shows where the file is and its current version there (docs/model.md, "File"). A folder's page
// is as any object's (docs/model.md, "Folder").
import { recordedTypeIds, SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { A, useParams } from "@solidjs/router"
import { ChevronDown } from "lucide-solid"
import { For, type JSX, Show, untrack } from "solid-js"
import { SetType } from "./commands/object/index.ts"
import { ObjectFields } from "./fields.tsx"
import { createInlineText, InlineText, InlineTextArea, InlineTextError } from "./inlineText.tsx"
import * as Queries from "@knowledge-os/lake/queries"
import { live } from "./lake/live.ts"
import { exactSize, modifiedTime, roundSize } from "./files.ts"
import { isText, nameOf, objectById, shownTypeOf } from "./objects.ts"
import { objectPath } from "./paths.ts"
import { typeById } from "./schema.ts"
import { dispatch } from "./screen/CommandBus.ts"
import { screenElement } from "./screen/element.ts"
import { keys } from "./screen/keys.ts"
import { refusalOf } from "./screen/tab.ts"
import { familyOf } from "./typeMarks.tsx"
import { isRecordedType, isTextType, treeRows } from "./typeTree.ts"

export function ObjectPage(): JSX.Element {
  const params = useParams()
  const shownId = () => live(Queries.individual, params["id"] ?? "")?.id
  return (
    <Show
      when={shownId()}
      keyed
      fallback={
        <p class="kos-empty">
          There is no such object. <A href="/">Go to the Knowledge Lake</A>.
        </p>
      }
    >
      {(id) => <ObjectView id={id} />}
    </Show>
  )
}

// Keyed by the object's ID (above), so a draft never follows you to another object's page.
function ObjectView(props: { readonly id: string }): JSX.Element {
  const object = () => objectById(props.id)
  // An object never stops being a text, nor becomes one, so this is read once.
  const text = untrack(() => {
    const current = object()
    return current !== undefined && isText(current)
  })
  const name = createInlineText({
    key: keys.name("title", props.id),
    saved: () => object()?.name ?? "",
    target: { rename: props.id }
  })
  const words = createInlineText({
    key: keys.words(props.id),
    saved: () => object()?.text ?? "",
    target: { setText: props.id },
    multiline: true
  })
  const label = () => {
    const current = object()
    return current === undefined ? "Untitled" : nameOf(current)
  }
  return (
    <>
      <header class="kos-object-head">
        <div class="kos-title-field">
          <h1 class="kos-title">
            <InlineText field={name} label="Name" placeholder="Untitled" class="kos-title-input" />
          </h1>
          <InlineTextError field={name} />
        </div>
        <TypeChoice id={props.id} />
      </header>
      <Show when={text}>
        <div class="kos-text-field">
          <InlineTextArea field={words} label="Text" class="kos-text-body" />
          <InlineTextError field={words} />
        </div>
      </Show>
      <FileFacts id={props.id} />
      <ObjectFields id={props.id} name={label()} />
    </>
  )
}

// What the Lake knows of a file: which watched folder it is in and where in it, and its current
// version. The folder's name opens the folder's page, unless the folder is in the trash, whose
// page isn't shown. A file that is gone from the folder keeps its last folder and path, and says
// so. An uploaded file has neither. The media type is what the file's name says of its bytes;
// "Modified" is the file's modification time when its current version was first seen. Nothing
// shows for an object that isn't a file.
function FileFacts(props: { readonly id: string }): JSX.Element {
  const file = () => live(Queries.file, props.id)
  const folder = () => {
    const id = file()?.folderId
    return id === null || id === undefined ? undefined : objectById(id)
  }
  return (
    <Show when={file()}>
      {(file) => (
        <dl class="kos-facts kos-file-facts" aria-label="File">
          <Show when={folder()}>
            {(folder) => (
              <div class="kos-fact">
                <dt class="kos-fact-label">Folder</dt>
                <dd class="kos-fact-value">
                  <Show when={!folder().trashed} fallback={nameOf(folder())}>
                    <A href={objectPath(folder().id)}>{nameOf(folder())}</A>
                  </Show>
                </dd>
              </div>
            )}
          </Show>
          <Show when={file().path}>
            {(path) => (
              <div class="kos-fact">
                <dt class="kos-fact-label">Path</dt>
                <dd class="kos-fact-value kos-file-path">{path()}</dd>
              </div>
            )}
          </Show>
          <Show when={file().gone}>
            <div class="kos-fact">
              <dt class="kos-fact-label">In the folder</dt>
              <dd class="kos-fact-value">Gone from the watched folder. Its data is kept.</dd>
            </div>
          </Show>
          <Show when={file().version}>
            {(version) => (
              <>
                <div class="kos-fact">
                  <dt class="kos-fact-label">Size</dt>
                  <dd class="kos-fact-value" title={exactSize(version().size)}>{roundSize(version().size)}</dd>
                </div>
                <div class="kos-fact">
                  <dt class="kos-fact-label">Media type</dt>
                  <dd class="kos-fact-value">{file().mediaType}</dd>
                </div>
                <div class="kos-fact">
                  <dt class="kos-fact-label">Modified</dt>
                  <dd class="kos-fact-value">
                    <time dateTime={version().modifiedAt}>{modifiedTime(version().modifiedAt)}</time>
                  </dd>
                </div>
              </>
            )}
          </Show>
        </dl>
      )}
    </Show>
  )
}

// *For now* an object shows one type, and changing it replaces every type it has
// (docs/model.md, "Object").
//
// The type shows as its tag in its family's colours, with an arrow. Over the tag lies a native
// select, transparent, so the keyboard, screen readers and the system's menu work as for any
// select, while the tag shows the name without the menu's indent. `#thing` has no family and
// shows neutral. A refused change shows under it until the next change (object:setType).
//
// A text is offered every type, and `#text` in place of `#thing`: it leaves the text with no type
// people made. Any other object isn't offered `#text` or the types under it, which are only for
// texts (docs/model.md, "Text"). A file is offered `#file` the same way, and a folder `#folder`,
// and no other object is.
function TypeChoice(props: { readonly id: string }): JSX.Element {
  const key = keys.typeChoice(props.id)
  const element = screenElement(key)
  const error = () => refusalOf(key)?.message
  const object = () => objectById(props.id)
  const current = () => shownTypeOf(object()?.typeIds ?? []) ?? SystemTypeId.thing
  const text = () => {
    const shown = object()
    return shown !== undefined && isText(shown)
  }
  const has = (typeId: string) => object()?.typeIds.includes(typeId) === true
  // A file or a folder: `#file` or `#folder` stands for "no type of its own", as `#text` does
  // for a text.
  const recorded = () => object()?.typeIds.some((typeId) => recordedTypeIds.has(typeId)) === true
  const offered = () =>
    treeRows().filter((row) => isTextType(row.type) ? text() : isRecordedType(row.type) ? has(row.type.id) : true)
  const type = () => typeById(current())
  return (
    <div class="kos-type-choice-field">
      <span class="kos-type-choice" data-family={type() === undefined ? undefined : familyOf(type()!)}>
        <span class="kos-truncate" aria-hidden="true">#{type()?.name ?? "thing"}</span>
        <ChevronDown size={14} aria-hidden="true" />
        <select
          ref={element.ref}
          class="kos-select"
          aria-label="Type"
          title="Change the type"
          value={current()}
          onChange={(event) => {
            const select = event.currentTarget
            dispatch(new SetType({ objectId: props.id, typeId: select.value }))
            // A refused change leaves the object's type as it was.
            select.value = current()
          }}
        >
          <Show when={!text() && !recorded()}>
            <option value={SystemTypeId.thing}>#thing (no type yet)</option>
          </Show>
          <For each={offered()}>
            {(row) => <option value={row.type.id}>{`${"\u2003".repeat(row.depth)}#${row.type.name}`}</option>}
          </For>
        </select>
      </span>
      <Show when={error()}>{(message) => <p role="alert" class="kos-error">{message()}</p>}</Show>
    </div>
  )
}

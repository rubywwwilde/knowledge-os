// An individual object's page: its name, its type as a tag under it, and its fields with their
// values as a sheet below (src/fields.tsx). A text's page shows its words under its name and type,
// in a field of several lines that keeps their line breaks (docs/model.md, "Text"). A file's page
// has, as the first rows of that sheet, where the file is and its current version there, and
// under the sheet a section with its content, to download and to look at (src/fileRows.tsx;
// docs/model.md, "File"). A folder's page has, under the sheet, its files, in a table
// or as a tree, each a tab with its own address (src/folderFiles.tsx; docs/model.md, "Folder").
import { recordedTypeIds, SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { A, useLocation, useParams } from "@solidjs/router"
import { ChevronDown } from "lucide-solid"
import { createMemo, createSignal, For, type JSX, onCleanup, onMount, Show, untrack } from "solid-js"
import { SetType } from "./commands/object/index.ts"
import { ObjectFields } from "./fields.tsx"
import { createInlineText, InlineText, InlineTextArea, InlineTextError } from "./inlineText.tsx"
import * as Queries from "@knowledge-os/lake/queries"
import { live } from "./lake/live.ts"
import { activate, generalSentence, missingObjectWords, report, selectedCitation, sentenceOf, verify, type Citation, type Verification } from "./citation.ts"
import { OriginalFragment } from "./originalFragment.tsx"
import { FileContent, FileRows } from "./fileRows.tsx"
import { FolderFiles } from "./folderFiles.tsx"
import { NotePanel } from "./notePanel.tsx"
import { isText, nameOf, objectById, shownTypeOf } from "./objects.ts"
import { typeById } from "./schema.ts"
import { dispatch } from "./screen/CommandBus.ts"
import { screenElement } from "./screen/element.ts"
import { keys } from "./screen/keys.ts"
import { graphViewPath, passageInSearch } from "./paths.ts"
import { refusalOf } from "./screen/tab.ts"
import { familyOf } from "./typeMarks.tsx"
import { isRecordedType, isTextType, treeRows } from "./typeTree.ts"

export function ObjectPage(): JSX.Element {
  const params = useParams()
  const shownId = () => live(Queries.individual, params["id"] ?? "")?.id
  const location = useLocation()
  // A trashed object has no page, but it is not unknown: say so, with the table's sentence when a place was being opened (SPEC-328, B5).
  const missing = () => missingObjectWords({ trashed: live(Queries.object, params["id"] ?? "")?.trashed === true, citing: passageInSearch(location.search) !== undefined })
  return (
    <Show
      when={shownId()}
      keyed
      fallback={
        <p class="kos-empty">
          {missing()} <A href="/">Go to the Knowledge Lake</A>.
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
  // A passage a search found, named in the address (src/paths.ts); the Note panel marks it.
  const location = useLocation()
  const passage = () => passageInSearch(location.search)
  const citation = createMemo(() => selectedCitation(props.id, location.pathname + location.search + location.hash, location.state))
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
        <A class="ml-auto self-center text-muted underline underline-offset-4" href={graphViewPath(props.id)}>Open in graph</A>
      </header>
      <Show when={text}>
        <div class="kos-text-field">
          <InlineTextArea field={words} label="Text" class="kos-text-body" />
          <InlineTextError field={words} />
        </div>
      </Show>
      <ObjectFields
        id={props.id}
        name={label()}
        facts={<FileRows id={props.id} />}
      />
      <Show when={citation()} keyed fallback={
        <>
          <FileContent id={props.id} name={object()?.name ?? ""} />
          <NotePanel id={props.id} passage={passage} />
        </>
      }>
        {(chosen) => <CitedFile citation={chosen} />}
      </Show>
      <FolderFiles id={props.id} />
    </>
  )
}

// Don't mount a preview (or ask for a note by content alone) while the scoped
// check is pending. A later replacement must also unmount an active player.
function CitedFile(props: { readonly citation: Citation }): JSX.Element {
  const { fileId, passage } = props.citation
  const file = () => live(Queries.file, fileId)
  const current = () => file()?.version?.contentId === passage.contentId && objectById(fileId)?.trashed === false
  const [outcome, setOutcome] = createSignal<Verification>()
  const leaving = new AbortController()
  let attempt = props.citation
  onCleanup(() => {
    leaving.abort()
    report(attempt, "FALLBACK", "interrupted", outcome()?.readId)
  })
  let generation = 0
  // A second choice ends the request before it (its reading and its worker on the server), as leaving the page does (SPEC-328, B4).
  let inflight: AbortController | undefined
  const [slow, setSlow] = createSignal(false)
  let slowTimer: ReturnType<typeof setTimeout> | undefined
  onCleanup(() => clearTimeout(slowTimer))
  const show = (choice?: number) => {
    if (choice !== undefined) {
      report(attempt, "FALLBACK", "interrupted", outcome()?.readId)
      attempt = activate({ ...props.citation, choice })
    }
    const version = file()?.version
    if (!version || !current() || leaving.signal.aborted) return report(attempt, "FALLBACK", "no_current_file")
    const requested = ++generation
    inflight?.abort()
    inflight = new AbortController()
    setOutcome(undefined)
    setSlow(false)
    clearTimeout(slowTimer)
    slowTimer = setTimeout(() => setSlow(true), 3000)
    void verify(attempt, AbortSignal.any([leaving.signal, inflight.signal]), choice).then((result) => {
      if (requested === generation && !leaving.signal.aborted && current()) {
        clearTimeout(slowTimer)
        setOutcome(result)
      }
    })
  }
  onMount(() => show())
  const verified = createMemo(() => {
    const result = outcome()
    if (leaving.signal.aborted || !current()) {
      leaving.abort()
      report(attempt, "FALLBACK", "no_current_file", result?.readId)
    } else if (result && "reason" in result) {
      report(attempt, "FALLBACK", result.reason, result.readId)
    } else return result
    return undefined
  })
  // Why nothing is shown: what the check said, or that the file changed or went to the trash while the page was open.
  const sentence = () => {
    const result = outcome()
    if (result && "reason" in result) return sentenceOf(result.reason)
    if (!current()) return sentenceOf(objectById(fileId)?.trashed === false ? "changed" : "in_trash")
    return generalSentence
  }
  const address = () => ({
    content: passage.contentId, note: passage.note.contentId, at: passage.range.offset, bytes: passage.range.bytes
  })
  return (
    <Show when={verified()} keyed fallback={
      <p role="status" class="kos-file-note">
        {!leaving.signal.aborted && current() && !outcome()
          ? slow() ? "Reading the original. A large file can take up to a minute and a half." : "Checking the selected version…"
          : sentence()}
      </p>
    }>
      {(source) => (
        <>
          <OriginalFragment source={source} onChoice={show} />
          <NotePanel id={fileId} passage={address} pinned={source.note} />
        </>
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
        <span class="kos-truncate" aria-hidden="true">#{type()?.name ?? "Thing"}</span>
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
            <option value={SystemTypeId.thing}>#Thing (no type yet)</option>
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

// The "Note" panel of a file's page, under "Content" (src/fileRows.tsx): the note of the version
// the page shows, or that version's state when it has none. It reads only `noteOf`
// (src/noteSource.ts), so its source can change without this file. The note is shown as text;
// generated Contents citations can also focus specific source lines. When the page's address names
// a passage a search found (src/paths.ts, `passagePath`), the panel is brought into view and, once
// the note is shown, marks the passage or says why it can't (SPEC-066, section 5).
import type { FileFacts } from "@knowledge-os/lake/queries"
import * as Queries from "@knowledge-os/lake/queries"
import { describesRecording, speakersWords } from "@knowledge-os/lake/Speakers"
import { createEffect, createMemo, createResource, createSignal, type JSX, Match, onCleanup, Show, Switch } from "solid-js"
import { live } from "./lake/live.ts"
import { noteContents } from "./noteContents.ts"
import { NoteContents, NoteNavigation } from "./noteContentsView.tsx"
import { domRange, judge, moveToRows } from "./notePassage.ts"
import type { PassageAddress } from "./paths.ts"
import { processingStore, ruleNameOf } from "./processing.ts"
import { enrichAgainWaiting } from "./processingWords.ts"
import { placeFor } from "./search.ts"
import { createEnrichAgainButton, descriptionStatus, enrichAgainOffer, cutNote, noteOf, noteRemark, noteShown, type NoteView } from "./noteSource.ts"

const sentence = (view: Extract<NoteView, { processing: unknown }>): string =>
  view.processing === undefined ? "" : view.processing.title

const highlightName = "kos-passage"

// The CSS Custom Highlight API, where the browser has it.
const registry = (): HighlightRegistry | undefined =>
  typeof CSS !== "undefined" && "highlights" in CSS ? CSS.highlights : undefined

const unmark = () => registry()?.delete(highlightName)

// The top of the passage's first line, or undefined when the range has no box to scroll to (collapsed,
// or in a hidden node): the start node's own box then, unless that is the whole note, which would
// only jump the scroll.
const firstLineTop = (range: Range, root: HTMLElement): number | undefined => {
  const box = Array.from(range.getClientRects()).find((rect) => rect.width > 0 || rect.height > 0)
  if (box !== undefined) return box.top
  const node = range.startContainer
  const element = node instanceof Element ? node : node.parentElement
  if (element === null || element === root) return undefined
  const rect = element.getBoundingClientRect()
  return rect.width > 0 || rect.height > 0 ? rect.top : undefined
}

const differentVersion =
  "The file's version here is not the one search found; this is the note of the version here."
const changedNote = "This note changed after search indexed it; the passage may have moved."
const pastCut = "The passage is past the part of the note shown here."
const notPlaced = "The passage couldn't be placed in this note."

export function NotePanel(props: {
  readonly id: string
  readonly pinned?: { readonly sha256: string; readonly markdown: string }
  // The passage a search found, when the page's address names one.
  readonly passage?: () => PassageAddress | undefined
}): JSX.Element {
  const file = () => live(Queries.file, props.id)
  return (
    <Show when={file()}>
      {(file) => (
        <Show when={file().version?.contentId} keyed>
          {(contentId) => <NoteOf file={file()} contentId={contentId} passage={props.passage} pinned={props.pinned} />}
        </Show>
      )}
    </Show>
  )
}

function NoteOf(props: {
  readonly file: FileFacts
  readonly pinned: { readonly sha256: string; readonly markdown: string } | undefined
  readonly contentId: string
  readonly passage: (() => PassageAddress | undefined) | undefined
}): JSX.Element {
  let section: HTMLElement | undefined
  // The address whose passage the panel was last brought into view for.
  let scrolledFor: string | undefined
  // Fixed for this panel: it is keyed by the content ID of the version shown.
  // A citation arrives with the exact note from the file-scoped check. Reading by
  // content here would both lose that binding and duplicate the request.
  const pinned = props.pinned
  const view = pinned ? (): NoteView => ({
    status: "shown", processing: undefined, markdown: pinned.markdown, sha256: pinned.sha256
  }) : noteOf(
    () => props.file.id,
    () => props.contentId,
    () => ruleNameOf(props.file.folderId, props.file.path)
  )
  // "Enrich again" (SPEC-114, S4): the request and what it says, apart from Solid in `createEnrichAgainButton`. It is fixed for this
  // panel, which is keyed by the content ID of the version shown, and the file the panel shows does not change under it.
  const [asked, setAsked] = createSignal(0)
  const again = createEnrichAgainButton(props.file.id, props.contentId, {
    recheck: () => processingStore().recheck({
      fileId: props.file.id, contentId: props.contentId, name: ruleNameOf(props.file.folderId, props.file.path)
    })
  }, () => setAsked((n) => n + 1))
  // The version's processing text, whatever the note's status: the button is shown whether the note is shown or not.
  const offered = () => enrichAgainOffer(view())
  // Under the head, where the button was: the server's refusal, the wait for the service to start, or that it is at work.
  const statusLine = (): string | undefined => {
    const own = again.line()
    if (own !== undefined) return own
    const processing = view().processing
    if (processing?.state === "queued" && processing.why === "enrich_again_waiting") return enrichAgainWaiting
    return asked() > 0 && processing?.state === "enriching" ? processing.title : undefined
  }
  return (
    <section class="kos-file-content kos-note-panel" aria-labelledby="kos-note-title" ref={section}>
      <div class="kos-file-head">
        <h2 id="kos-note-title" class="kos-file-title">Note</h2>
        <Show when={offered()}>
          {(processing) => (
            <button
              type="button"
              class="kos-control kos-note-enrich-again"
              title={processing().title}
              aria-describedby="kos-enrich-again-help"
              disabled={(asked(), again.busy())}
              onClick={() => void again.click()}
            >
              Enrich again
            </button>
          )}
        </Show>
      </div>
      <Show when={offered()}>
        {(offer) => <p id="kos-enrich-again-help" class="kos-file-note">{offer().title}</p>}
      </Show>
      <Show when={descriptionStatus(view())}>
        {(text) => <p class="kos-file-note kos-description-status">{text()}</p>}
      </Show>
      <Show when={(asked(), statusLine())}>
        {(line) => <p role="status" class="kos-file-note kos-enrich-again-status">{line()}</p>}
      </Show>
      <Switch>
        <Match when={view().status === "waiting"}>
          <p class="kos-file-note kos-file-none">Waiting for the pipeline's answer.</p>
        </Match>
        <Match when={view().status === "error" && (view() as Extract<NoteView, { status: "error" }>)}>
          {(error) => <p class="kos-file-note kos-file-none">{error().message}</p>}
        </Match>
        <Match when={view().status === "shown" && (view() as Extract<NoteView, { status: "shown" }>)}>
          {(shown) => {
            const markdown = createMemo(() => shown().markdown)
            const cut = () => cutNote(markdown())
            const [verifiedContents] = createResource(markdown, async (source) => ({
              source,
              rows: await noteContents(source, noteShown)
            }))
            const verifiedRows = createMemo(() => {
              if (verifiedContents.state !== "ready") return undefined
              const verified = verifiedContents()
              return verified.source === markdown() && verified.rows.length ? verified.rows : undefined
            })
            // Rows that replace text of the note (the Contents controls) and rows that only list a Harness note's sections and topics.
            const contents = createMemo(() => {
              const rows = verifiedRows()?.filter((row) => row.navigation === undefined)
              return rows?.length ? rows : undefined
            })
            const navigation = createMemo(() => {
              const rows = verifiedRows()?.filter((row) => row.navigation !== undefined)
              return rows?.length ? rows : undefined
            })
            const [status, setStatus] = createSignal<string | undefined>(undefined)
            // The passage is applied once the choice between the plain text and the Contents view
            // has settled: the plain text is replaced by the Contents view, which removes the
            // nodes a mark was made on.
            const settled = () =>
              verifiedContents.state === "errored" ||
              (verifiedContents.state === "ready" && verifiedContents().source === markdown())
            // What the passage depends on, compared by value: the processing store makes a new view
            // object on every poll, and a poll that changes none of these must neither mark again nor
            // take the scroll and the focus back from the person.
            const inputs = createMemo(() => ({
              address: props.passage?.(),
              sha256: shown().sha256,
              markdown: markdown(),
              text: cut().text,
              rows: contents(),
              ready: settled()
            }), undefined, {
              equals: (a, b) =>
                JSON.stringify(a.address) === JSON.stringify(b.address) && a.sha256 === b.sha256 &&
                a.markdown === b.markdown && a.text === b.text && a.rows === b.rows && a.ready === b.ready
            })
            // The drawn note the scroll and the focus were last given to, for this address.
            let placedIn: { readonly key: string; readonly root: HTMLElement } | undefined
            createEffect(() => {
              const { address, sha256, markdown: whole, text, rows, ready } = inputs()
              unmark()
              if (address === undefined || !ready) {
                placedIn = undefined
                return setStatus(undefined)
              }
              const key = JSON.stringify(address)
              if (scrolledFor !== key) {
                scrolledFor = key
                if (!pinned) section?.scrollIntoView({ block: "start" })
              }
              if (props.contentId !== address.content) return setStatus(differentVersion)
              if (`sha256:${sha256}` !== address.note) return setStatus(changedNote)
              const verdict = judge(whole, text.length, address.at, address.bytes)
              if (verdict.kind === "unplaced") return setStatus(notPlaced)
              if (verdict.kind === "past_cut") return setStatus(pastCut)
              const root = section?.querySelector<HTMLElement>('[aria-label="Note"]')
              const units = moveToRows(verdict, rows ?? [])
              const range = root === null || root === undefined ? undefined : domRange(root, units.start, units.end)
              if (root === null || root === undefined || range === undefined) return setStatus(notPlaced)
              const found = placeFor(address.note, address.at)
              const marks = registry()
              if (marks !== undefined) marks.set(highlightName, new Highlight(range))
              // Once per passage address and drawn note: a re-application (the note drawn again as
              // the Contents view) marks again but leaves the person's scroll and focus alone when
              // the element is the same.
              if (placedIn?.key !== key || placedIn.root !== root) {
                placedIn = { key, root }
                const top = firstLineTop(range, root)
                if (top !== undefined) root.scrollTop += top - root.getBoundingClientRect().top - 24
                if (!pinned) root.focus({ preventScroll: true })
              }
              setStatus(
                `Passage found by search${found === undefined ? "" : `: ${found}`}${
                  marks === undefined ? " (this browser can't mark it)" : ""
                }`
              )
            })
            onCleanup(unmark)
            return (
              <>
                <Show when={status()}>
                  {(line) => <p role="status" class="kos-file-note kos-passage-status">{line()}</p>}
                </Show>
                <Show when={navigation()} keyed>
                  {(rows) => <NoteNavigation rows={rows} root={() => section?.querySelector<HTMLElement>('[aria-label="Note"]') ?? undefined} />}
                </Show>
                <Show when={describesRecording(markdown())}><p class="kos-file-note">{speakersWords}</p></Show>
                <div class="kos-file-show">
                  <Show when={contents()} keyed fallback={
                    <pre class="kos-file-text" aria-label="Note" tabindex="0">{cut().text}</pre>
                  }>
                    {(rows) => <NoteContents text={cut().text} rows={rows} />}
                  </Show>
                </div>
                <Show when={noteRemark(shown())}>{(line) => <p class="kos-file-note kos-file-more">{line()}</p>}</Show>
                <Show when={cut().more}>{(line) => <p class="kos-file-note kos-file-more">{line()}</p>}</Show>
              </>
            )
          }}
        </Match>
        <Match when={view().status === "none" && (view() as Extract<NoteView, { status: "none" }>)}>
          {(none) => (
            <p class="kos-file-note kos-file-none">
              {none().processing.note ? "The note isn't there yet." : sentence(none())}
            </p>
          )}
        </Match>
      </Switch>
    </section>
  )
}

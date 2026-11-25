// The "Note" panel of a file's page, under "Content" (src/fileRows.tsx): the note of the version
// the page shows, or that version's state when it has none. It reads only `noteOf`
// (src/noteSource.ts), so its source can change without this file. The note is shown as text, as a
// text file is in `TextShown`: no Markdown is rendered and no HTML is run.
import type { FileFacts } from "@knowledge-os/lake/queries"
import * as Queries from "@knowledge-os/lake/queries"
import { type JSX, Match, Show, Switch } from "solid-js"
import { live } from "./lake/live.ts"
import { ruleNameOf } from "./processing.ts"
import { cutNote, noteOf, type NoteView } from "./noteSource.ts"

const sentence = (view: Extract<NoteView, { processing: unknown }>): string =>
  view.processing === undefined ? "" : view.processing.title

// The line under a shown note, when the state has something to say about it.
const remark = (view: Extract<NoteView, { status: "shown" }>): string | undefined => {
  const processing = view.processing
  if (view.remark !== undefined) return view.remark
  if (processing === undefined) return undefined
  if (processing.state === "enriching") return "Enriching; this is the note before enrichment."
  if (processing.state === "ready_base") return processing.title
  if (processing.state === "not_watched") return "This file isn't in a watched folder now; this is its last note."
  if (processing.state === "unavailable") return processing.title
  return undefined
}

export function NotePanel(props: { readonly id: string }): JSX.Element {
  const file = () => live(Queries.file, props.id)
  return (
    <Show when={file()}>
      {(file) => (
        <Show when={file().version?.contentId} keyed>
          {(contentId) => <NoteOf file={file()} contentId={contentId} />}
        </Show>
      )}
    </Show>
  )
}

function NoteOf(props: { readonly file: FileFacts; readonly contentId: string }): JSX.Element {
  // Fixed for this panel: it is keyed by the content ID of the version shown.
  const view = noteOf(
    () => props.file.id,
    () => props.contentId,
    () => ruleNameOf(props.file.folderId, props.file.path)
  )
  return (
    <section class="kos-file-content kos-note-panel" aria-labelledby="kos-note-title">
      <div class="kos-file-head">
        <h2 id="kos-note-title" class="kos-file-title">Note</h2>
      </div>
      <Switch>
        <Match when={view().status === "waiting"}>
          <p class="kos-file-note kos-file-none">Waiting for the pipeline's answer.</p>
        </Match>
        <Match when={view().status === "error" && (view() as Extract<NoteView, { status: "error" }>)}>
          {(error) => <p class="kos-file-note kos-file-none">{error().message}</p>}
        </Match>
        <Match when={view().status === "shown" && (view() as Extract<NoteView, { status: "shown" }>)}>
          {(shown) => {
            const cut = () => cutNote(shown().markdown)
            return (
              <>
                <div class="kos-file-show">
                  <pre class="kos-file-text" aria-label="Note" tabindex="0">{cut().text}</pre>
                </div>
                <Show when={remark(shown())}>{(line) => <p class="kos-file-note kos-file-more">{line()}</p>}</Show>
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

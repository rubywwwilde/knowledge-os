// Only the verified fragment travels here. An error or cancellation never
// falls through to a whole-file player or an unbound fetch by content ID.
import { createSignal, For, type JSX, onCleanup, onMount, Show } from "solid-js"
import { activate, clock, report, verify, type Citation, type Verified } from "./citation.ts"

export function OriginalFragment(props: {
  readonly source: Verified
  readonly onChoice: (choice: number) => void
}): JSX.Element {
  const { preview, citation, readId } = props.source
  let section: HTMLElement | undefined
  let message: HTMLParagraphElement | undefined
  const finish = (ready: boolean, reason: string) => {
    if (!section?.isConnected) return
    if (message && !ready) message.textContent = "Original fragment unavailable. See the passage below."
    report(citation, ready ? "OPENED" : "FALLBACK", reason, readId, preview)
  }
  onMount(() => {
    section?.focus({ preventScroll: true })
    section?.scrollIntoView({ block: "start" })
    if (preview.kind === "passage") report(citation, "FALLBACK", preview.reason, readId, preview)
    if (preview.kind === "paragraph" || preview.kind === "text") {
      finish(section?.querySelector("mark")?.textContent === preview.text, "text_marked")
    }
  })
  const fragment = () => {
    switch (preview.kind) {
      case "passage":
        return <><p role="status">{preview.choices?.length ? "Choose a location in the original." :
          "Exact position unavailable · " + preview.reason.replaceAll("_", " ") + ". See the passage below."}</p>
          <For each={preview.choices}>{(item, i) =>
            <button class="kos-original" type="button" onClick={() => props.onChoice(i() + 1)}>
              {i() + 1}. {item.kind === "paragraph" ? "Paragraph " + item.paragraph :
                item.kind === "time" ? clock(item.startMs) :
                item.kind === "frame" ? "Frame " + item.number :
                "Page " + item.number + " · " + Math.round(item.bbox.left) + ", " + Math.round(item.bbox.top) + " pt"}
            </button>}
          </For></>
      case "page":
      case "frame": {
        const label = (preview.kind === "page" ? (preview.precision === "page" ? "Page " : "Region on page ") : "Frame ") + preview.number
        return <><p>{label}</p>
          {preview.precision === "page" && <p role="note">The exact place is not marked. The whole page is shown.</p>}
          {preview.precision === "passage" && <p role="note">The statement does not single out one line, so the whole passage is marked.</p>}<img data-citation={preview.kind} data-page={preview.number} alt={label}
          style={{ "max-width": "100%", "max-height": "55vh", "object-fit": "contain" }}
          src={"data:image/png;base64," + preview.data}
          onError={() => finish(false, "preview_error")}
          onLoad={e => finish(e.currentTarget.naturalWidth > 0, "region_rendered")} /></>
      }
      case "paragraph":
      case "text":
        return <div style={{ "white-space": "pre-wrap", "overflow-wrap": "anywhere" }}>
          {preview.kind === "paragraph" && <><p>{preview.last ? "Paragraphs " + preview.paragraph + "–" + preview.last : "Paragraph " + preview.paragraph}</p>
            {preview.precision === "passage" && <p role="note">The statement does not single out one line, so the whole passage is marked.</p>}
            <p>{preview.before}</p></>}
          <mark data-citation={preview.kind} class="kos-original-mark"
            data-paragraph={preview.kind === "paragraph" ? preview.paragraph : undefined}>{preview.text}</mark>
          {preview.kind === "paragraph" && <p>{preview.after}</p>}
        </div>
      case "time":
        return <><p>Transcript {clock(preview.transcriptStartMs)} – {clock(preview.transcriptEndMs)}</p>
          <p>Playback {clock(preview.startMs)} – {clock(preview.endMs)}</p>
          <audio controls preload="metadata" data-citation="time" src={"data:audio/wav;base64," + preview.data}
            onError={() => finish(false, "preview_error")}
            onPlaying={e => report(citation, "PLAYING", "playing", readId, preview, Math.round(e.currentTarget.currentTime * 1000))}
            onLoadedMetadata={e => finish(Math.abs(e.currentTarget.duration * 1000 -
              (preview.endMs - preview.startMs)) <= 2, "clip_loaded")} />
          {preview.mode === "exact" && (preview.contextReference
            ? <Surrounding source={props.source} reference={preview.contextReference} />
            : <p>Surrounding audio unavailable · {(preview.contextUnavailable ?? "unverified").replaceAll("_", " ")}</p>)}</>
    }
  }
  return <section ref={section} tabindex="-1" class="kos-file-content" aria-label="Original fragment">
    <h2>{citation.context ? "Surrounding audio" : "Original"}</h2>
    <p>{citation.statement ? "Cited passage" : "Retrieved passage"} [{citation.passage.n}]</p>
    <p ref={message} role="status">{props.source.note.gone ? "Retained copy." : ""}</p>
    {fragment()}
  </section>
}

// Keep the exact player available while the independent context read runs.
function Surrounding(props: { source: Verified; reference: string }): JSX.Element {
  const [state, setState] = createSignal<"idle" | "loading" | "unavailable" | Verified>("idle")
  const leaving = new AbortController()
  let attempt: Citation | undefined
  onCleanup(() => {
    leaving.abort()
    if (attempt) report(attempt, "FALLBACK", "interrupted")
  })
  const open = async () => {
    if (state() !== "idle") return
    setState("loading")
    const { choice: _selected, ...parent } = props.source.citation
    attempt = activate({ ...parent, context: true, target: { ...parent.target, reference: props.reference } })
    const result = await verify(attempt, leaving.signal)
    if (leaving.signal.aborted) return
    const exact = props.source.preview
    if ("reason" in result || result.preview.kind !== "time" || exact.kind !== "time" ||
      result.preview.segment !== exact.segment || result.preview.audioStream !== exact.audioStream ||
      result.preview.transcriptStartMs !== exact.startMs || result.preview.transcriptEndMs !== exact.endMs) {
      report(attempt, "FALLBACK", "reason" in result ? result.reason : "unverified", result.readId)
      setState("unavailable")
    } else setState(result)
  }
  const verified = () => {
    const result = state()
    return typeof result === "string" ? undefined : result
  }
  return <>
    <p>Up to one second on each side. Speech can extend beyond this clip.</p>
    <Show when={state() === "idle"}><button type="button" class="kos-original" onClick={open}>
      Hear surrounding audio
    </button></Show>
    <Show when={state() === "loading"}><p role="status">Checking surrounding audio…</p></Show>
    <Show when={state() === "unavailable"}><p role="status">Surrounding audio unavailable.</p></Show>
    <Show when={verified()} keyed>{source => <OriginalFragment source={source} onChoice={() => {}} />}</Show>
  </>
}

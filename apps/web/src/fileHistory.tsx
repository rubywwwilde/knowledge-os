import { Schema } from "effect"
import { Download, History, RefreshCw } from "lucide-solid"
import { createResource, createSignal, For, type JSX, onCleanup, Show } from "solid-js"
import { contentAddress, downloadName, exactSize, modifiedTime } from "./files.ts"
import { api, workspace } from "./workspace.ts"
import { workspaceList } from "./workspaces.ts"

const placement = { folderId: Schema.NullOr(Schema.String), path: Schema.NullOr(Schema.String) }
const version = { ...placement, version: Schema.Int, name: Schema.String }
const stage = Schema.Struct({ state: Schema.String, reason: Schema.optionalKey(Schema.String) })
const decode = Schema.decodeUnknownSync(Schema.Struct({
  fileId: Schema.String, operationId: Schema.String,
  current: Schema.Struct({ ...version, gone: Schema.Boolean }),
  history: Schema.Array(Schema.Struct({ version: Schema.Int, recordedAt: Schema.String })),
  selected: Schema.Struct({
    ...version, contentId: Schema.String, size: Schema.Int, modifiedAt: Schema.String, recordedAt: Schema.String,
    epoch: Schema.NullOr(Schema.Int), noteContentId: Schema.NullOr(Schema.String),
    original: stage, conversion: stage, description: stage,
    // The ordinary install leaves both out: per version it does not know them.
    index: Schema.optionalKey(stage), graph: Schema.optionalKey(stage)
  })
}))
type Answer = ReturnType<typeof decode>

export function FileHistory(props: { readonly id: string }): JSX.Element {
  const [allowed] = createResource(async () => (await workspaceList())?.some(w => w.id === workspace.id && w.fileVersions))
  return <Show when={allowed() && props.id} keyed>{id => <Panel id={id} />}</Show>
}

function Panel(props: { readonly id: string }): JSX.Element {
  const [shown, setShown] = createSignal(false)
  const [data, setData] = createSignal<Answer>()
  const [message, setMessage] = createSignal("")
  const [busy, setBusy] = createSignal(false)
  let running: AbortController | undefined
  onCleanup(() => running?.abort())

  const load = async (version?: number) => {
    running?.abort()
    const mine = running = new AbortController()
    setBusy(true)
    setMessage("Checking the original and processing stages…")
    try {
      const response = await fetch(api("/files/versions"), {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ fileId: props.id, version }), cache: "no-store", signal: mine.signal
      })
      if (!response.ok) throw new Error()
      const answer = decode(await response.json())
      if (mine.signal.aborted) return
      if (answer.fileId !== props.id || answer.selected.version !== (version ?? answer.current.version)) throw new Error()
      setData(answer)
      setMessage("")
    } catch {
      if (!mine.signal.aborted) setMessage("This version is unavailable. Refresh to check again.")
    } finally {
      if (!mine.signal.aborted) setBusy(false)
    }
  }
  const [chosen, choose] = createSignal<number>()
  const select = (v?: number) => { choose(v); void load(v) }
  const toggle = () => {
    if (shown()) {
      running?.abort()
      setData(undefined)
      setShown(false)
    } else {
      setShown(true)
      select()
    }
  }
  return (
    <section class="kos-file-content kos-note-panel kos-history" aria-label="Version history">
      <div class="kos-file-head">
        <button type="button" class="kos-control" aria-expanded={shown()} onClick={toggle}><History size={16} /> History</button>
        <Show when={shown()}>
          <button type="button" class="kos-control" onClick={() => void load(chosen())}><RefreshCw size={15} /> Refresh</button>
        </Show>
      </div>
      <Show when={shown()}>
        <Show when={data()}>{answer => (
          <div class="kos-file-head">
            <select class="kos-control" aria-label="Version" onChange={e => select(Number(e.currentTarget.value))}>
              <For each={[...answer().history].reverse()}>{v =>
                <option value={v.version} selected={v.version === (chosen() ?? answer().selected.version)}>
                  #{v.version} · {modifiedTime(v.recordedAt)}{v.version === answer().current.version ? " · Current" : ""}
                </option>
              }</For>
            </select>
          </div>
        )}</Show>
        <Show when={message()}>{line => <p class="kos-file-note" role="status">{line()}</p>}</Show>
        <Show when={!busy() && !message() && data()} keyed>{answer => <Details answer={answer} />}</Show>
      </Show>
    </section>
  )
}

function Details(props: { readonly answer: Answer }): JSX.Element {
  const { current, selected: v } = props.answer
  const stages = ["original", "conversion", "description", "index", "graph"] as const
  const placementOf = (p: { path: string | null; folderId: string | null }) => p.path ? p.path + " · folder " + p.folderId : "Upload"
  return (
    <div class="kos-file-show kos-history-details">
      <p class="kos-hint">Current #{current.version} · {current.name} · {placementOf(current)}{current.gone ? " · Gone from folder" : ""}</p>
      <h3 class="kos-file-title">Saved #{v.version} · {v.name}</h3>
      <p>{placementOf(v)} · {exactSize(v.size)}</p>
      <p>Modified {v.modifiedAt} · Recorded {v.recordedAt}</p>
      <code>{v.contentId}</code>
      <dl>
        <For each={stages.filter(key => v[key] !== undefined)}>{key => <>
          <dt>{key}</dt><dd><strong>{v[key]?.state}</strong>{v[key]?.reason ? " · " + v[key]?.reason?.replaceAll("_", " ") : ""}</dd>
        </>}</For>
      </dl>
      <Show when={v.epoch !== null}><p>Processing epoch {v.epoch}</p></Show>
      <Show when={v.noteContentId}>{id => <code>Note {id()}</code>}</Show>
      <Show when={v.original.state === "verified"} fallback={<p role="alert">Original unavailable. The saved record is kept.</p>}>
        <a class="kos-control" href={contentAddress(v.contentId)} download={downloadName(v.path, v.name)}>
          <Download size={16} /> Download original #{v.version}
        </a>
      </Show>
      <p class="kos-hint">Check {props.answer.operationId}</p>
    </div>
  )
}

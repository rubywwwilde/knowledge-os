// The Models page, `/models` (SPEC-092): a read-only view of what each stage of processing is set to now, from the pipeline's own
// check at its last start. It has no control and writes nothing; "Refresh" asks the server again.
import { createSignal, For, type JSX, Match, onCleanup, onMount, Show, Switch } from "solid-js"
import {
  fetchModels,
  headLines,
  jobView,
  type Models,
  serverSilent,
  stageNote,
  stageWords,
  stateSentence,
  wordsOf
} from "./models.ts"

type Shown =
  | { readonly kind: "waiting" }
  | { readonly kind: "answer"; readonly answer: Models }
  | { readonly kind: "silent" }

export function ModelsPage(): JSX.Element {
  const [shown, setShown] = createSignal<Shown>({ kind: "waiting" })
  let running: AbortController | undefined
  const load = async () => {
    running?.abort()
    const mine = new AbortController()
    running = mine
    setShown({ kind: "waiting" })
    const outcome = await fetchModels(mine.signal)
    if (mine.signal.aborted) return
    running = undefined
    setShown(outcome.kind === "answer" ? { kind: "answer", answer: outcome.answer } : { kind: "silent" })
  }
  onMount(() => void load())
  onCleanup(() => running?.abort())

  return (
    <>
      <h1 class="kos-title">Models</h1>
      <p class="kos-hint">What each stage of processing is set to, which model does it, where it runs and what may leave this machine.</p>
      <p>
        <button type="button" class="kos-ask-button" onClick={() => void load()}>Refresh</button>
      </p>
      <Switch>
        <Match when={shown().kind === "waiting"}><p role="status" class="kos-hint">Loading…</p></Match>
        <Match when={shown().kind === "silent"}>
          <div class="kos-search-problem">
            <p role="alert" class="kos-error">{serverSilent}</p>
            <button type="button" class="kos-ask-button" onClick={() => void load()}>Try again</button>
          </div>
        </Match>
        <Match when={shown().kind === "answer" && (shown() as Extract<Shown, { kind: "answer" }>)}>
          {(done) => <Answer answer={done().answer} />}
        </Match>
      </Switch>
    </>
  )
}

function Answer(props: { readonly answer: Models }): JSX.Element {
  const sentence = () => stateSentence(props.answer)
  return (
    <Show
      when={sentence() === undefined}
      fallback={<p role="status" class="kos-hint">{sentence()}</p>}
    >
      <For each={headLines(props.answer)}>{(line) => <p class="kos-hint">{line}</p>}</For>
      <For each={props.answer.stages}>
        {(stage) => (
          <section class="kos-models-stage">
            <h2 class="kos-search-name">{wordsOf(stageWords, stage.stage)}</h2>
            <Show when={stageNote(stage)}>{(note) => <p class="kos-hint">{note()}</p>}</Show>
            <ul class="kos-models-jobs">
              <For each={stage.jobs}>
                {(job) => {
                  const view = () => jobView(job, props.answer)
                  return (
                    <li class="kos-models-job" classList={{ "kos-models-muted": view().muted }} style={view().muted ? { opacity: "0.55" } : undefined}>
                      <p class="kos-search-facts"><strong>{view().name}</strong> · {view().head}</p>
                      <For each={view().lines}>{(line) => <p class="kos-hint">{line}</p>}</For>
                    </li>
                  )
                }}
              </For>
            </ul>
          </section>
        )}
      </For>
    </Show>
  )
}

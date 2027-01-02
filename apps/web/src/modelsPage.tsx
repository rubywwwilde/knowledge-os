// The Models page, `/models` (SPEC-092): a read-only view of what each stage of processing is set to now, from the pipeline's own
// check at its last start. It has no control and writes nothing; "Refresh" asks the server again. Under it, whatever could be read of that, are the
// access keys (accessKeys.tsx), which are the whole installation's.
import { Menu, X } from "lucide-solid"
import { Portal } from "solid-js/web"
import { HealthPanel, OperationsPanel } from "./workspaceHealth.tsx"
import { createSignal, For, type JSX, Match, onCleanup, onMount, Show, Switch } from "solid-js"
import { AccessKeys } from "./accessKeys.tsx"
import { askEvery } from "./copyAge.ts"
import {
  fetchModels,
  headLines,
  jobView,
  readHealth,
  type Models,
  serverSilent,
  stageNote,
  stageWords,
  stateSentence,
  waitingLines,
  wordsOf
} from "./models.ts"

/** While a part of Knowledge OS is starting, as in the first seconds after a copy, an answer lacks what that part knows and is soon untrue. An open
 * page then keeps what it shows and asks again this soon, and takes such an answer only when the start lasts: a big library may need minutes. */
const askWhileStarting = 5000
const keepWhileStarting = 30_000
const isStarting = (answer: Models) => {
  const services = readHealth(answer)?.services
  return services !== undefined && Object.values(services).some((service) => service.state === "starting")
}

type Shown =
  | { readonly kind: "waiting" }
  | { readonly kind: "answer"; readonly answer: Models }
  | { readonly kind: "silent" }

// Keep the original links and workspace switcher in their native tab order.
// Unmounting Models removes the disclosure and restores the regular sidebar.
function ModelsNavigation() {
  const [head, setHead] = createSignal<HTMLElement>()
  const [expanded, setExpanded] = createSignal(false)
  let trigger: HTMLButtonElement | undefined
  onMount(() => {
    const sidebar = document.querySelector<HTMLElement>(".kos-shell > .kos-side")
    const workspace = sidebar?.querySelector<HTMLElement>(".kos-workspace")
    if (!sidebar || !workspace) return
    setHead(workspace)
    const close = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || !expanded() || event.defaultPrevented || !trigger?.offsetWidth) return
      setExpanded(false)
      trigger.focus()
    }
    sidebar.addEventListener("keydown", close)
    onCleanup(() => sidebar.removeEventListener("keydown", close))
  })
  return <Show when={head()}>{(target) =>
    <Portal mount={target()}>
      <button ref={trigger} type="button" class="kos-models-menu" aria-expanded={expanded()}
        onClick={() => setExpanded((open) => !open)}>
        <Show when={expanded()} fallback={<Menu size={18} aria-hidden="true" />}>
          <X size={18} aria-hidden="true" />
        </Show>
        Menu
      </button>
    </Portal>
  }</Show>
}

export function ModelsPage(): JSX.Element {
  const [shown, setShown] = createSignal<Shown>({ kind: "waiting" })
  let running: AbortController | undefined
  let timer: ReturnType<typeof setTimeout> | undefined
  let left = false
  let startingSince: number | undefined
  /** One reading at a time: a later one ends the one before it, so an older answer never takes the place of a newer. Undefined for the ended one. */
  const read = async () => {
    if (left) return undefined
    running?.abort()
    clearTimeout(timer)
    const mine = new AbortController()
    running = mine
    const outcome = await fetchModels(mine.signal)
    if (mine.signal.aborted) return undefined
    const starting = outcome.kind === "answer" && isStarting(outcome.answer)
    startingSince = starting ? startingSince ?? Date.now() : undefined
    timer = setTimeout(again, starting ? askWhileStarting : askEvery)
    return outcome
  }
  const load = async () => {
    setShown({ kind: "waiting" })
    const outcome = await read()
    if (outcome) setShown(outcome.kind === "answer" ? { kind: "answer", answer: outcome.answer } : { kind: "silent" })
  }
  /** Reads the answer again without the loading state, so that the panels keep their note after a press, and says whether it is shown. */
  const reread = async () => {
    if (shown().kind !== "answer") return false
    const outcome = await read()
    if (outcome?.kind !== "answer" || startingSince !== undefined && Date.now() - startingSince < keepWhileStarting) return false
    setShown({ kind: "answer", answer: outcome.answer })
    return true
  }
  // The schedule of the copies looks while this page is open too. What it has found is shown as soon as the notice above every page has it.
  const again = () => { if (!document.hidden) void reread() }
  document.addEventListener("visibilitychange", again)
  onMount(() => void load())
  onCleanup(() => {
    left = true
    running?.abort()
    clearTimeout(timer)
    document.removeEventListener("visibilitychange", again)
  })

  return (
    <>
      <ModelsNavigation />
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
          {(done) => <>
            <Show when={readHealth(done().answer)} fallback={<p class="kos-hint">Workspace health unavailable for this read.</p>}>
              {(health) => <><HealthPanel health={health()} changed={reread} /><OperationsPanel changed={reread} /></>}
            </Show>
            <Answer answer={done().answer} />
          </>}
        </Match>
      </Switch>
      <AccessKeys />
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
      <For each={waitingLines(props.answer)}>{(line) => <p role="status" class="kos-hint">{line}</p>}</For>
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

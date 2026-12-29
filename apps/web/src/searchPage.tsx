// The search page, `/search?q=<question>` (SPEC-066, section 4): a field to ask in, and under it what
// the search module answered, grouped by note. The question is in the address, so a reload asks again
// and Back returns to the results with the answer this tab already had. A search is never made while
// the person types: each may cost a reranking call. A passage opens its file's page at the passage
// (src/paths.ts, `passagePath`; the Note panel marks it).
import { A, useLocation, useNavigate } from "@solidjs/router"
import { AnswerEvidence } from "./AnswerEvidence.tsx"
import * as Queries from "@knowledge-os/lake/queries"
import { live } from "./lake/live.ts"
import { lake } from "./lake/runtime.ts"
import { activate, clock, located, original, report, sentenceOf, targetLabel, type Available } from "./citation.ts"
import { Search } from "lucide-solid"
import { createEffect, createMemo, createSignal, For, type JSX, Match, on, onCleanup, onMount, Show, Switch } from "solid-js"
import { nameOf, objectById } from "./objects.ts"
import { objectPath, passagePath, searchPath } from "./paths.ts"
import { SameContentLine } from "./sameContent.tsx"
import {
  type Answer,
  type Destination,
  type WrittenPassageType,
  ask,
  type Hit,
  announcementOf,
  documentsOf,
  askAnswer,
  askStatus,
  checkFailedWords,
  emptyQuestion,
  endsWithQuestion,
  graphOnIn,
  linksOf,
  marksOf,
  missingWords,
  moreWords,
  overflowStatements,
  noAnswerWords,
  passageDomId,
  passageKey,
  recallWritten,
  rememberWritten,
  removedByCitations,
  removedMeaningWords,
  missingRemovedWords,
  showsMissingRemoved,
  showsRemovedMeaning,
  removedWords,
  retryable,
  indexWords,
  showsBlock,
  sourcesWords,
  speakerUnmarked,
  linesWords,
  ownLinesWords,
  noLinesWords,
  showsLines,
  speakerWords,
  shownStatements,
  showsCheckFailed,
  stateWordsOf,
  writingWords,
  type Written,
  incompleteLine,
  isTooLong,
  lineOf,
  matchedWords,
  placeOf,
  recall,
  remember,
  tooLong,
  trimQuery,
  twoDecimals,
  type Unit
} from "./search.ts"

type Written_ =
  | { readonly kind: "none" }
  | { readonly kind: "waiting" }
  | { readonly kind: "done"; readonly written: Written }
  | { readonly kind: "problem"; readonly operationId?: string | undefined }

type Shown =
  | { readonly kind: "idle" }
  | { readonly kind: "waiting" }
  | { readonly kind: "answer"; readonly query: string; readonly answer: Answer }
  | { readonly kind: "problem"; readonly message: string; readonly operationId?: string | undefined; readonly again: boolean }

export function SearchPage(): JSX.Element {
  const location = useLocation()
  const navigate = useNavigate()
  // A memo, so what follows the question runs when `q` changes and not when only `answer` or `graph` does.
  const query = createMemo(() => trimQuery(new URLSearchParams(location.search).get("q") ?? ""))
  const [typed, setTyped] = createSignal(query())
  // Said in the live region when a search is submitted with no question in it.
  const [empty, setEmpty] = createSignal(false)
  const [shown, setShown] = createSignal<Shown>({ kind: "idle" })
  const wants = createMemo(() => new URLSearchParams(location.search).get("answer") === "1")
  // `graph=1` in the address asks for the graph's links in the answer; without it the page sends no `graph` (`graph=0` is retired).
  const graphOn = createMemo(() => graphOnIn(location.search))
  // Whether this server can write an answer: unknown until `GET /notes/answer` says.
  const [status, setStatus] = createSignal("unknown")
  const [written, setWritten] = createSignal<Written_>({ kind: "none" })
  // The passage a `[n]` took the reader to, marked in the results.
  const [marked, setMarked] = createSignal<string | undefined>(undefined)
  let writing: AbortController | undefined
  let writtenFor = ""
  let field: HTMLInputElement | undefined
  let running: AbortController | undefined
  // Set by a search the person makes (Enter, the button): it asks the server, whatever this tab
  // remembers. Back, Forward and a first arrival read the memory.
  let asking = false

  onMount(() => {
    field?.focus()
    const probe = new AbortController()
    onCleanup(() => probe.abort())
    void askStatus(probe.signal).then(setStatus)
  })
  onCleanup(() => {
    running?.abort()
    writing?.abort()
  })

  // Writes the answer for the search the page shows, when the question asks for it (a trailing `?`) or the person pressed the
  // button (`answer=1`). The results are already on the page: nothing here waits for them or holds them back.
  const writeAnswer = async (force: boolean) => {
    const now = shown()
    if (now.kind !== "answer" || now.answer.search.state !== "ready" || status() !== "configured") return
    if (!force && !(endsWithQuestion(now.query) || wants())) return
    const key = `${now.query}\n${now.answer.operationId}\n${graphOn()}`
    if (!force && writtenFor === key) return
    writing?.abort()
    writtenFor = key
    const kept = force ? undefined : recallWritten(now.query, graphOn())
    if (kept !== undefined) {
      setWritten({ kind: "done", written: kept })
      return
    }
    const mine = new AbortController()
    writing = mine
    setWritten({ kind: "waiting" })
    const on = graphOn()
    const outcome = await askAnswer(now.query, now.answer.operationId, mine.signal, undefined, undefined, on)
    if (mine.signal.aborted) return
    writing = undefined
    if (outcome.kind === "written") {
      rememberWritten(now.query, outcome.written, on)
      setWritten({ kind: "done", written: outcome.written })
    } else setWritten({ kind: "problem", operationId: outcome.kind === "failed" ? outcome.operationId : undefined })
  }
  // The address's `answer` and `graph` switches. An answer the address no longer asks for (Back from the pressed address, or
  // `graph=1` turned on or off for a question with no `?`) goes away with its request, so the button shows again; otherwise the
  // answer is written, or recalled, for the address as it is. The question itself is followed by the effect below.
  createEffect(on([status, wants, graphOn], () => {
    const now = shown()
    // Only for the question the page shows: a new question is the query effect's, and `run` writes for it, so this effect (which
    // may run before that one) never asks for the question that is being left.
    if (now.kind !== "answer" || now.query !== query()) return
    if (!wants() && !endsWithQuestion(now.query)) {
      writing?.abort()
      writing = undefined
      writtenFor = ""
      setWritten({ kind: "none" })
      return
    }
    void writeAnswer(false)
  }, { defer: true }))

  // A new search aborts the one still running; `fresh` asks the server even when this tab has the
  // answer.
  const run = async (question: string, fresh: boolean) => {
    setEmpty(false)
    running?.abort()
    running = undefined
    writing?.abort()
    writtenFor = ""
    setWritten({ kind: "none" })
    setMarked(undefined)
    if (question === "") {
      setShown({ kind: "idle" })
      return
    }
    if (isTooLong(question)) {
      setShown({ kind: "problem", message: tooLong, again: false })
      return
    }
    const kept = fresh ? undefined : recall(question)
    if (kept !== undefined) {
      setShown({ kind: "answer", query: question, answer: kept })
      void writeAnswer(false)
      return
    }
    const mine = new AbortController()
    running = mine
    setShown({ kind: "waiting" })
    const outcome = await ask(question, mine.signal)
    if (mine.signal.aborted) return
    running = undefined
    if (outcome.kind === "answer") {
      remember(question, outcome.answer)
      setShown({ kind: "answer", query: question, answer: outcome.answer })
      void writeAnswer(false)
    } else if (outcome.kind === "refused") {
      setShown({ kind: "problem", message: outcome.message, again: true })
    } else if (outcome.kind === "failed") {
      setShown({
        kind: "problem",
        message: "The search couldn't be answered.",
        operationId: outcome.operationId,
        again: true
      })
    } else {
      setShown({ kind: "problem", message: "The server didn't answer.", again: true })
    }
  }

  // The address is the question: the page follows it, on arrival, on Back and on a new search.
  createEffect(on(query, (question) => {
    setTyped(question)
    const fresh = asking
    asking = false
    void run(question, fresh)
  }))

  const announcement = () => {
    const now = shown()
    if (empty()) return emptyQuestion
    return now.kind === "waiting" ? "Searching…" : now.kind === "answer" ? announcementOf(now.query, now.answer) : ""
  }

  const submit = (event: SubmitEvent) => {
    event.preventDefault()
    setEmpty(false)
    const question = trimQuery(typed())
    if (question === "") {
      setEmpty(true)
      return
    }
    if (question === query()) void run(question, true)
    else {
      asking = true
      navigate(searchPath(question))
    }
  }

  return (
    <>
      <h1 class="kos-title">Search</h1>
      <form class="kos-ask" role="search" onSubmit={submit}>
        <label class="kos-search kos-ask-field">
          <span class="sr-only">Search the notes</span>
          <Search size={16} aria-hidden="true" />
          <input
            ref={field}
            type="search"
            placeholder="Search the notes"
            aria-label="Search the notes"
            value={typed()}
            onInput={(event) => setTyped(event.currentTarget.value)}
          />
        </label>
        <button type="submit" class="kos-ask-button">Search</button>
      </form>
      {/* One live region that stays on the page, so a screen reader hears what is written into it. */}
      <p role="status" class="kos-hint kos-search-state">{announcement()}</p>
      <Switch>
        <Match when={shown().kind === "problem" && (shown() as Extract<Shown, { kind: "problem" }>)}>
          {(problem) => (
            <div class="kos-search-problem">
              <p role="alert" class="kos-error">{problem().message}</p>
              <Show when={problem().operationId}>
                {(id) => <p class="kos-hint">Operation {id()}</p>}
              </Show>
              <Show when={problem().again}>
                <button type="button" class="kos-ask-button" onClick={() => void run(query(), true)}>Try again</button>
              </Show>
            </div>
          )}
        </Match>
        <Match when={shown().kind === "answer" && (shown() as Extract<Shown, { kind: "answer" }>)}>
          {(done) => (
            <>
              <Show when={status() === "configured" && done().answer.search.state === "ready"}>
                <AnswerBlock
                  search={done().answer}
                  written={written()}
                  asked={endsWithQuestion(done().query) || wants()}
                  onPress={() => navigate(`${searchPath(done().query)}&answer=1${graphOn() ? "&graph=1" : ""}`)}
                  onRetry={() => void writeAnswer(true)}
                  onCite={setMarked}
                />
              </Show>
              <Results answer={done().answer} marked={marked()} />
            </>
          )}
        </Match>
      </Switch>
    </>
  )
}

// The answer section above the results (SPEC-091): the statements, each followed by its `[n]`, plain text only. A `[n]` takes
// the reader to its passage in the results below and marks it; a passage the results do not show opens its note instead.
function AnswerBlock(props: {
  readonly search: Answer
  readonly written: Written_
  readonly asked: boolean
  readonly onPress: () => void
  readonly onRetry: () => void
  readonly onCite: (key: string | undefined) => void
}): JSX.Element {
  const retry = () => (
    <button type="button" class="kos-ask-button" onClick={props.onRetry}>Try again</button>
  )
  return (
    <section class="kos-answer" aria-live="polite" aria-labelledby="kos-answer-title">
      <h2 id="kos-answer-title" class="kos-answer-title">Answer</h2>
      <Switch>
        <Match when={props.written.kind === "none" && !props.asked}>
          <button type="button" class="kos-ask-button" onClick={props.onPress}>Write an answer</button>
        </Match>
        <Match when={props.written.kind === "waiting"}>
          <p class="kos-hint">{writingWords}</p>
        </Match>
        <Match when={props.written.kind === "problem"}>
          <p class="kos-hint">{noAnswerWords}</p>
          <Show when={(props.written as Extract<Written_, { kind: "problem" }>).operationId}>
            {(id) => <p class="kos-hint">Operation {id()}</p>}
          </Show>
          {retry()}
        </Match>
        <Match when={props.written.kind === "done" && (props.written as Extract<Written_, { kind: "done" }>).written}>
          {(written) => <WrittenText search={props.search} written={written()} retry={retry} onCite={props.onCite} />}
        </Match>
      </Switch>
    </section>
  )
}

function OriginalAction(props: {
  readonly operationId: string
  readonly statement: string | undefined
  readonly passage: WrittenPassageType
  readonly target: Destination
  readonly search: Answer
}): JSX.Element {
  const navigate = useNavigate()
  const [lost, setLost] = createSignal(false)
  const [unavailable, setUnavailable] = createSignal(false)
  const open = (target: Available, choice?: number) => {
    const passage = props.passage
    const fileId = props.target.fileId
    if (!fileId || !passage.fileIds.includes(fileId) || !target.reference ||
      props.target.contentId !== passage.contentId || props.target.noteContentId !== passage.note.contentId ||
      props.target.epoch !== passage.note.epoch) return setLost(true)
    const citation = activate({
      operationId: props.operationId, statement: props.statement, passage, fileId,
      ...(choice ? { choice } : {}), target: located(target, passage, props.search)
    })
    setUnavailable(false)
    try {
      if (lake().isStopped()) {
        report(citation, "FALLBACK", "storage_unavailable")
        return setUnavailable(true)
      }
      if (live(Queries.object, fileId)?.trashed !== false || live(Queries.file, fileId)?.version?.contentId !== passage.contentId) {
        report(citation, "FALLBACK", "no_current_file")
        return setLost(true)
      }
    } catch {
      report(citation, "FALLBACK", "storage_unavailable")
      return setUnavailable(true)
    }
    try {
      const { path, key } = original(citation)
      navigate(path, { state: key })
    } catch {
      report(citation, "FALLBACK", "navigation")
      setUnavailable(true)
    }
  }
  // The page already reads the object: a file in the trash says why its original cannot be opened (SPEC-328, B5).
  const trashed = () => props.target.fileId !== undefined && live(Queries.object, props.target.fileId)?.trashed === true
  const available = () => props.target.kind !== "unavailable" && props.target.reference && props.target.fileId && props.passage.fileIds.includes(props.target.fileId) ? props.target : undefined
  return (
    <Show when={!lost() && !trashed() && available()}
      fallback={<span class="kos-answer-marks">{trashed() ? sentenceOf("in_trash") : "Original unavailable"}</span>}>
      {(target) => (
        <>
          <button type="button" class="kos-original" onClick={() => open(target())}
            aria-label={`Original [${props.passage.n}]${targetLabel(target())}`}>
            Original{targetLabel(target())}
          </button>
          <Show when={unavailable()}>
            <span role="status">Could not open the original. Retry or reload this tab.</span>
          </Show>
          <Show when={props.target.kind === "passage" && props.target.choices}>
            {(choices) => (
              <span class="kos-answer-marks">
                Choose a time
                <For each={choices()}>{(row, index) => (
                  <button type="button" class="kos-original"
                    onClick={() => open({ passage: props.passage.n, kind: "time", ...row,
                      ...(props.target.reference ? { reference: props.target.reference } : {}) }, index() + 1)}>{clock(row.startMs)}</button>
                )}</For>
              </span>
            )}
          </Show>
        </>
      )}
    </Show>
  )
}

function WrittenText(props: {
  readonly search: Answer
  readonly written: Written
  readonly retry: () => JSX.Element
  readonly onCite: (key: string | undefined) => void
}): JSX.Element {
  const passageOf = (n: number) => props.written.answer.passages.find((each) => each.n === n)
  const cite = (n: number, selected?: string): JSX.Element => {
    const found = passageOf(n)
    const fileId = selected && found?.fileIds.includes(selected) ? selected : found?.fileIds[0]
    if (found === undefined || fileId === undefined) return <span class="kos-answer-cite">[{n}]</span>
    const key = passageKey(found.note.contentId, found.range.offset)
    const click = (event: MouseEvent) => {
      const target = document.getElementById(passageDomId(key))
      if (target === null) return
      event.preventDefault()
      props.onCite(key)
      const calm = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches
      target.scrollIntoView({ block: "center", behavior: calm ? "auto" : "smooth" })
      target.focus({ preventScroll: true })
    }
    return (
      <A
        class="kos-answer-cite"
        href={passagePath(fileId, {
          content: found.contentId,
          note: found.note.contentId,
          at: found.range.offset,
          bytes: found.range.bytes
        })}
        onClick={click}
      >
        [{n}]
      </A>
    )
  }
  const words = () => stateWordsOf(props.written)
  const statementItem = (statement: Written["answer"]["statements"][number]) => (
    <li>
      <Show when={statement.lines} fallback={<>{statement.text}{" "}</>}>
        <p class="kos-hint">{statement.lines!.length ? ownLinesWords : noLinesWords}</p>
        <For each={statement.lines!.length ? statement.text.split("\n") : []}>{(row) => {
          const time = /^\[[^\]]+\] /.exec(row)?.[0] ?? ""
          return <div><span style={{ "white-space": "nowrap" }}>{time}</span>{row.slice(time.length)}</div>
        }}</For>
      </Show>
      <For each={statement.cites}>{(n, index) => {
        const passage = passageOf(n)
        const target = statement.destinations?.[index()]
        return <>{cite(n, target?.fileId)}{passage && target?.passage === n &&
          <OriginalAction operationId={props.written.operationId} statement={statement.id}
            target={target} passage={passage} search={props.search} />}{" "}</>
      }}</For>
      <Show when={marksOf(statement).length > 0}>
        <span class="kos-answer-marks">{marksOf(statement).join(" · ")}</span>
      </Show>
    </li>
  )
  return (
    <Show when={showsBlock(props.written)} fallback={null}>
      <Show when={props.written.answer.statements.length > 0}>
        <ul class="kos-answer-statements">
          <For each={shownStatements(props.written)}>{statementItem}</For>
        </ul>
        <Show when={overflowStatements(props.written).length > 0}>
          <details class="kos-answer-more">
            <summary>{moreWords(overflowStatements(props.written).length)}</summary>
            <ul class="kos-answer-statements"><For each={overflowStatements(props.written)}>{statementItem}</For></ul>
          </details>
        </Show>
        <Show when={missingWords(props.written)}>{(missing) => <p class="kos-hint">{missing()}</p>}</Show>
      </Show>
      <AnswerEvidence graph={props.written.answer.graph} />
      <Show when={props.written.answer.statements.length === 0 && words()}>{(line) => <p class="kos-hint">{line()}</p>}</Show>
      <Show when={showsMissingRemoved(props.written)}>
        <p class="kos-hint">{missingRemovedWords}</p>
      </Show>
      <Show when={props.written.answer.state === "rejected" &&
        (props.written.answer.reason === "all_statements_removed" || props.written.answer.reason === "check_unavailable") &&
        props.written.answer.passages.length > 0}>
        <h3>Retrieved passages</h3>
        <p class="kos-hint">{props.written.answer.reason === "check_unavailable"
          ? "Nothing could be checked, so no statement is shown. Inspect these sources separately."
          : "No statement passed the checks. Inspect these sources separately."}</p>
        <ol>
          <For each={props.written.answer.passages}>{p => {
            const fileId = p.fileIds[0]
            return <li>
              <p>{p.text}</p>
              {fileId && <A class="kos-answer-cite" href={passagePath(fileId, {
                content: p.contentId, note: p.note.contentId, at: p.range.offset, bytes: p.range.bytes
              })}>Read note [{p.n}]</A>}{" "}
              {fileId && p.sourceReference
                ? <OriginalAction operationId={props.written.operationId} statement={undefined}
                  passage={p} search={props.search} target={{ kind: "passage", reason: "no_location", passage: p.n,
                    reference: p.sourceReference, fileId, contentId: p.contentId,
                    noteContentId: p.note.contentId, epoch: p.note.epoch }} />
                : <span class="kos-hint">Original unavailable · {(p.sourceUnavailable ?? "no location").replaceAll("_", " ")}</span>}
            </li>
          }}</For>
        </ol>
      </Show>
      <Show when={removedByCitations(props.written) > 0}>
        <p class="kos-hint">{removedWords(removedByCitations(props.written))}</p>
      </Show>
      <Show when={showsRemovedMeaning(props.written)}>
        <p class="kos-hint">{removedMeaningWords(props.written.answer.removedMeaning)}</p>
      </Show>
      <Show when={showsCheckFailed(props.written)}>
        <p class="kos-hint">{checkFailedWords}</p>
      </Show>
      <Show when={props.written.answer.statements.length > 0}>
        <p class="kos-hint">{sourcesWords(props.written.answer.passages.length, documentsOf(props.written), linksOf(props.written))}</p>
        <Show when={speakerUnmarked(props.written)}><p class="kos-hint">{showsLines(props.written) ? linesWords : speakerWords}</p></Show>
      </Show>
      <Show when={indexWords(props.written)}>{(line) => <p class="kos-hint">{line()}</p>}</Show>
      <Show when={retryable(props.written)}>{props.retry()}</Show>
    </Show>
  )
}

function Results(props: { readonly answer: Answer; readonly marked: string | undefined }): JSX.Element {
  const incomplete = () => incompleteLine(props.answer.index)
  const ready = () => props.answer.search.state === "ready"
  return (
    <div class="kos-search-results">
      <Show when={ready() && incomplete()}>{(words) => <p class="kos-hint">{words()}</p>}</Show>
      <For each={props.answer.notes}>{(hit) => <NoteGroup hit={hit} marked={props.marked} />}</For>
    </div>
  )
}

const titleOf = (hit: Hit): string | undefined => hit.topic ?? undefined

function NoteGroup(props: { readonly hit: Hit; readonly marked: string | undefined }): JSX.Element {
  // The first file's name in this browser's Lake; the Lake may not have the file yet.
  const fileId = () => props.hit.fileIds[0]
  const file = () => {
    const id = fileId()
    return id === undefined ? undefined : objectById(id)
  }
  const heading = () => {
    const found = file()
    return found === undefined ? titleOf(props.hit) ?? "A note without a title" : nameOf(found)
  }
  const details = () => {
    const parts: Array<string> = []
    const topic = titleOf(props.hit)
    if (topic !== undefined && topic !== heading()) parts.push(topic)
    parts.push(props.hit.kind)
    if (props.hit.docType !== null) parts.push(props.hit.docType)
    if (!props.hit.current) parts.push("earlier version")
    return parts.join(" · ")
  }
  return (
    <section class="kos-search-note">
      <h2 class="kos-search-name">
        <Show when={file()} fallback={heading()}>
          {(found) => <A href={objectPath(found().id)}>{heading()}</A>}
        </Show>
      </h2>
      <p class="kos-hint kos-search-meta">{details()}</p>
      <SameContentLine fileId={fileId()} contentId={props.hit.contentId} />
      <ol class="kos-search-units">
        <For each={props.hit.units}>{(unit) => <Passage hit={props.hit} unit={unit} marked={props.marked} />}</For>
      </ol>
    </section>
  )
}

function Passage(props: { readonly hit: Hit; readonly unit: Unit; readonly marked: string | undefined }): JSX.Element {
  const key = () => passageKey(props.hit.note.contentId, props.unit.range.offset)
  const id = () => props.hit.fileIds[0]
  const facts = () => {
    const parts = [`#${props.unit.rank}`]
    const place = placeOf(props.unit)
    if (place !== "") parts.push(place)
    parts.push(`score ${twoDecimals(props.unit.score)}`)
    if (props.unit.relevance !== undefined) parts.push(`relevance ${twoDecimals(props.unit.relevance)}`)
    parts.push(matchedWords(props.unit))
    return parts.join(" · ")
  }
  return (
    <li
      class="kos-search-unit"
      classList={{ "kos-search-unit-marked": props.marked === key() }}
      id={passageDomId(key())}
      tabindex="-1"
    >
      <p class="kos-search-facts">{facts()}</p>
      <Show
        when={id()}
        fallback={
          <>
            <p class="kos-search-text">{lineOf(props.unit)}</p>
            <p class="kos-hint">No file has this version now.</p>
          </>
        }
      >
        {(fileId) => (
          <A
            class="kos-search-text kos-search-passage"
            href={passagePath(fileId(), {
              content: props.hit.contentId,
              note: props.hit.note.contentId,
              at: props.unit.range.offset,
              bytes: props.unit.range.bytes
            })}
          >
            {lineOf(props.unit)}
          </A>
        )}
      </Show>
      <Show when={props.unit.context}>
        {(context) => <p class="kos-hint kos-search-context">{context()}</p>}
      </Show>
    </li>
  )
}

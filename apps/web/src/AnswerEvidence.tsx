import { For, Show } from "solid-js"
import { proofWords, type Written } from "./search.ts"
import type { ClaimEvidence } from "./ClaimEvidence.ts"

const words = (s: string) => s.replaceAll("_", " ")

function Span(props: { data: typeof ClaimEvidence.Type }) {
  const e = () => props.data
  return (
    <>
      <q>{e().wording}</q>
      <p class="kos-hint">
        {[e().kind, e().basis, e().negated && "negated", e().speaker && `Speaker · ${e().speaker}`,
          e().actor && `Actor · ${e().actor}`, `Note version ${e().epoch}`, e().unit,
          `${e().byteSpace} bytes ${e().start}–${e().end}`].filter(Boolean).join(" · ")}
      </p>
      <For each={e().dates}>{(d) => (
        <p>As written · {d.written}
          <Show when={d.inferred}>
            {" · Uncertain inference · "}{d.resolved} from {d.reference ?? "unknown reference"} ({words(d.rule)})
          </Show>
        </p>
      )}</For>
    </>
  )
}

export function AnswerEvidence(props: { graph: Written["answer"]["graph"] }) {
  const evidence = () => props.graph.facts.filter((fact) => (fact.verified || fact.evidenceStatus) && fact.evidence)
  return (
    <>
      <Show when={evidence().length}>
        <details open>
          <summary>Evidence</summary>
          <ul>
            <For each={evidence()}>{(fact) => (
              <li>
                <strong>[{fact.passage}] {fact.evidenceStatus ? proofWords(fact.evidenceStatus) : fact.current ? "Current" : "Superseded"} · {words(fact.relation ?? "claim")}</strong>{" "}
                <Show when={fact.evidence}>{(data) => <Span data={data()} />}</Show>
              </li>
            )}</For>
          </ul>
        </details>
      </Show>
      <For each={props.graph.calculations}>{(calc) => (
        <p>Calculated · {calc.operands.map((o) => `${o.value} [${o.passage}]`).join(` ${calc.operation} `)} = {calc.result}</p>
      )}</For>
      <Show when={props.graph.review?.length}>
        <details open>
          <summary>Needs review</summary>
          <ul>
            <For each={props.graph.review}>{(item) => (
              <li>
                <strong>[{item.passage}] {item.evidenceStatus ? proofWords(item.evidenceStatus) : "Unresolved"} · {words(item.reason)}</strong>{" "}
                <Span data={item.evidence} />
                <Show when={item.alternatives.length}>Alternatives · {item.alternatives.map(words).join(" / ")}</Show>
              </li>
            )}</For>
          </ul>
        </details>
      </Show>
    </>
  )
}

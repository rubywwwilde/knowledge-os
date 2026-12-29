import { For, Show } from "solid-js"
import { proofWords, type Written } from "./search.ts"
import type { ClaimEvidence } from "./ClaimEvidence.ts"

const words = (s: string) => s.replaceAll("_", " ")

// The other writings of a fact's date, as the note writes them. Only the mark `date_conflict` says that they disagree (SPEC-326 A1).
const alternativesWords = (fact: Written["answer"]["graph"]["facts"][number]) => {
  const written = (fact.alternatives ?? []).flatMap((a) => {
    const { asWritten, value } = typeof a === "object" && a ? a as { asWritten?: unknown; value?: unknown } : { asWritten: a, value: a }
    const text = asWritten ?? value
    return text === undefined || text === null || typeof text === "object" ? [] : [String(text)]
  })
  return written.length ? `${fact.marks?.includes("date_conflict") ? "Date conflict" : "Also written"} · ${written.join(" / ")}` : ""
}

function Span(props: { data: typeof ClaimEvidence.Type }) {
  const e = () => props.data
  return (
    <>
      <q>{e().wording}</q>
      <p class="kos-hint">
        {[e().kind, e().basis, e().modality && `Modality · ${words(e().modality!)}`, e().negated && "negated",
          ...(e().marks ?? []).map((m) => `Mark · ${words(m)}`),
          (!e().dates?.length || e().marks?.includes("date_unresolved")) && e().asWritten && `As written · ${e().asWritten}`,
          e().yearQualifier && `Year not written · ${e().yearQualifier!.written} (${words(e().yearQualifier!.basis)})`,
          e().candidates?.length && `May be the same as · ${e().candidates!.join(" / ")}`, e().speaker && `Speaker · ${e().speaker}`,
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
                <Show when={alternativesWords(fact)}>{(text) => <p class="kos-hint">{text()}</p>}</Show>
                <For each={(props.graph.review ?? []).filter((r) => r.reason === "date_conflict" && r.passage === fact.passage)}>{(r) => (
                  <p class="kos-hint">Date conflict · {r.alternatives.join(" / ")}</p>
                )}</For>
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

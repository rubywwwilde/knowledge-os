import { For, type JSX, Show } from "solid-js"
import type { NoteCitation, NoteContentsRow, NoteSourceLine } from "./noteContents.ts"
import { domRange } from "./notePassage.ts"

type Mark = { readonly kind: "contents"; readonly row: NoteContentsRow } |
  { readonly kind: "source"; readonly line: NoteSourceLine; readonly positions: ReadonlySet<number> }

type Part = Mark | { readonly kind: "text"; readonly text: string; readonly start: number; readonly end: number }

function layout(markdown: string, contents: ReadonlyArray<NoteContentsRow>): Array<Part> {
  const marks: Array<{ start: number; end: number; mark: Mark }> = []
  const lines = new Map<number, { line: NoteSourceLine; positions: Set<number> }>()
  for (const row of contents) {
    marks.push({ start: row.start, end: row.end, mark: { kind: "contents", row } })
    for (const reference of row.references) {
      for (const citation of reference.citations) {
        const line = lines.get(citation.line.start) ?? { line: citation.line, positions: new Set<number>() }
        line.positions.add(citation.position)
        lines.set(citation.line.start, line)
      }
    }
  }
  for (const entry of lines.values()) marks.push({ ...entry.line, mark: { kind: "source", ...entry } })
  marks.sort((a, b) => a.start - b.start)

  const parts: Array<Part> = []
  let end = 0
  for (const next of marks) {
    if (next.start > end) parts.push({ kind: "text", text: markdown.slice(end, next.start), start: end, end: next.start })
    parts.push(next.mark)
    end = next.end
  }
  if (end < markdown.length) parts.push({ kind: "text", text: markdown.slice(end), start: end, end: markdown.length })
  return parts
}

function sourceParts(text: string, { line, positions }: Extract<Mark, { kind: "source" }>) {
  const parts: Array<{ text: string; position?: number }> = []
  let cursor = line.start
  for (const position of [...positions].sort((a, b) => a - b)) {
    if (cursor < position) parts.push({ text: text.slice(cursor, position) })
    const width = (text.codePointAt(position) ?? 0) > 0xffff ? 2 : 1
    const end = Math.min(position + width, line.end)
    parts.push({ position, text: text.slice(position, end) })
    cursor = end
  }
  if (cursor < line.end) parts.push({ text: text.slice(cursor, line.end) })
  return parts
}

// Each part of the drawn note carries the slice of the Markdown it stands for (`data-md-start`,
// `data-md-end`, in UTF-16 units; a Contents row, drawn as other text, also `data-md-row`), so the
// panel can find a passage in what is drawn (src/notePassage.ts, `domRange`) without rewriting it.
export function NoteContents(props: {
  readonly text: string
  readonly rows: ReadonlyArray<NoteContentsRow>
}): JSX.Element {
  const lines = new Map<number, HTMLSpanElement>()
  const positions = new Map<number, HTMLSpanElement>()
  const parts = () => layout(props.text, props.rows)
  const follow = (citation: NoteCitation) => {
    lines.get(citation.line.start)?.focus({ preventScroll: true })
    positions.get(citation.position)?.scrollIntoView({ block: "nearest", inline: "nearest" })
  }

  return (
    <pre class="kos-file-text" aria-label="Note" tabindex="0">
      <For each={parts()}>
        {(part) => {
          if (part.kind === "text") return <span data-md-start={part.start} data-md-end={part.end}>{part.text}</span>
          if (part.kind === "source") {
            return (
              <span
                tabindex="-1"
                data-md-start={part.line.start}
                data-md-end={part.line.end}
                ref={(element) => lines.set(part.line.start, element)}
              >
                <For each={sourceParts(props.text, part)}>
                  {(source) => source.position === undefined ? source.text : (
                    <span ref={(element) => positions.set(source.position!, element)}>{source.text}</span>
                  )}
                </For>
              </span>
            )
          }
          return (
            <span data-md-start={part.row.start} data-md-end={part.row.end} data-md-row="">
              {part.row.text}
              <For each={part.row.references}>
                {(reference) => (
                  <>
                    <Show when={reference.literal}>{" " + reference.literal}</Show>
                    <For each={reference.citations}>
                      {(citation) => (
                        <>
                          {" "}
                          <button
                            type="button"
                            class="cursor-pointer underline underline-offset-2"
                            onClick={() => follow(citation)}
                          >
                            {citation.label}
                          </button>
                        </>
                      )}
                    </For>
                  </>
                )}
              </For>
            </span>
          )
        }}
      </For>
    </pre>
  )
}

// The sections and topics of a Harness note, listed above its text (SPEC-097 part 10). A click scrolls the text to the fragment the
// row stands for; `root` is the drawn note.
export function NoteNavigation(props: {
  readonly rows: ReadonlyArray<NoteContentsRow>
  readonly root: () => HTMLElement | undefined
}): JSX.Element {
  const follow = (row: NoteContentsRow) => {
    const root = props.root()
    const range = root === undefined ? undefined : domRange(root, row.start, row.start + 1)
    if (root === undefined || range === undefined) return
    const box = range.getBoundingClientRect()
    root.scrollTop += box.top - root.getBoundingClientRect().top - 24
    root.focus({ preventScroll: true })
  }
  return (
    <nav class="kos-file-note" aria-label="Note sections and topics">
      <ul>
        <For each={props.rows}>
          {(row) => (
            <li style={{ "padding-left": `${(row.navigation?.level ?? 1) - 1}rem` }} data-kind={row.navigation?.kind}>
              <button type="button" class="cursor-pointer underline underline-offset-2" onClick={() => follow(row)}>
                {row.text.replace(/^ *- /, "")}
              </button>
            </li>
          )}
        </For>
      </ul>
    </nav>
  )
}

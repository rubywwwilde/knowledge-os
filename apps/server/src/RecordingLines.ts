// A statement from a recording that names a person gives way to the recording's own lines: the transcript does not show who
// speaks. No list of words, names or languages: only letters, capitals and digits are compared.
import type { AnswerPassage, AnswerStatement } from "./McpAnswer.ts"
import { clock, type Spoken } from "./Citation.ts"

type Statement = typeof AnswerStatement.Type
/** What the resolver read of one cited passage: every row, which of them the passage holds, and the names (none known: undefined). */
export type Heard = { readonly rows: ReadonlyArray<Spoken>; readonly sent: ReadonlyArray<number>; readonly mentions: ReadonlyArray<string>; readonly names: ReadonlyArray<string> | undefined }

export const wordsOf = (text: string): Array<string> => text.normalize("NFC").match(/[\p{L}\p{N}]+/gu) ?? []
const digit = /\p{N}/u
const fold = (text: string) => text.toLowerCase().normalize("NFD").replace(/\p{M}/gu, "")
/** Words with a capital first letter that open neither the text nor a sentence of it. */
export function innerNames(raw: string): Array<string> {
  const text = raw.normalize("NFC")
  return [...text.matchAll(/[\p{L}\p{N}]+/gu)].filter((match) => {
    const before = text.slice(0, match.index).replace(/[^\p{L}\p{N}.!?…]+$/u, "")
    return /^\p{Lu}.*\P{Lu}/u.test(match[0]) && !digit.test(match[0]) && before !== "" && !/[.!?…]$/u.test(before)
  }).map((match) => match[0])
}
const large = (word: string) => !/^\p{Ll}/u.test(word) && !digit.test(word)
const isName = (word: string, names: ReadonlyArray<string>) => large(word) && names.map(fold).some((name) =>
  fold(word).startsWith(name.slice(0, name.length <= 3 ? 2 : Math.max(3, Math.ceil(name.length / 2)))))
export const opensWithName = (text: string, names: ReadonlyArray<string>) => wordsOf(text).some((word) => isName(word, names))
/** One word in two forms: the same opening letters, half of the longer and three at least; a number only when equal. */
function sameWord(a: string, b: string) {
  const n = Math.max(3, Math.ceil(Math.max(a.length, b.length) / 2))
  return a === b || a.length >= n && a.slice(0, n) === b.slice(0, n) && b.length >= n && !digit.test(a + b)
}
/** Whether a word may be a person's name: not one that another cited file writes too. With no names known, any word not written small may be. */
function namesSomebody(text: string, names: ReadonlyArray<string> | undefined, elsewhere: ReadonlyArray<string>) {
  const found = names ? [...innerNames(text), ...wordsOf(text).filter((word) => isName(word, names))] : wordsOf(text).filter(large)
  return found.some((word) => !elsewhere.some((each) => sameWord(fold(word), fold(each))))
}
/** At most two rows of the passage that each hold two of the statement's own words, the second two that the first does not. */
export function closest(text: string, { rows, sent, mentions }: Heard): Array<number> {
  let left = [...new Set(wordsOf(text).filter((word) => (word.length > 2 || /^\p{N}+$/u.test(word)) && !isName(word, mentions)).map(fold))]
  const chosen: Array<number> = []
  while (chosen.length < 2) {
    let best = -1, held: Array<string> = []
    for (const at of sent) {
      const row = wordsOf(rows[at]!.text).map(fold)
      const common = left.filter((word) => row.some((each) => sameWord(word, each)))
      if (common.length > held.length) [best, held] = [at, common]
    }
    if (held.length < 2) break
    chosen.push(best)
    left = left.filter((word) => !held.includes(word))
  }
  return chosen
}

type Line = NonNullable<Statement["lines"]>[number]
/** From the place `doubted` on, the statements were removed for doubt about the speaker: only their lines may be shown, never their words.
 * `tell` hears of every statement that gave way: its id, why, and the lines found for it. */
export function ownLines(statements: ReadonlyArray<Statement>, doubted: number, passages: ReadonlyArray<typeof AnswerPassage.Type>,
  heard: ReadonlyMap<number, Heard>, tell: (id: string, reason: string, lines: ReadonlyArray<Line>) => void): Array<Statement> {
  let out: Array<Statement> = []
  const passage = new Map(passages.map((p) => [p.n, p]))
  // One recording may stand in several passages: its place is that of the first.
  const home = (line: Line) => passages.findIndex((p) => p.contentId === passage.get(line.passage)!.contentId)
  const key = (line: Line) => `${home(line)} ${line.segment}`
  for (const [i, statement] of statements.entries()) {
    const cited = statement.cites.flatMap((n) => passage.get(n) ?? [])
    const media = cited.filter((p) => p.kind === "media")
    const elsewhere = cited.filter((p) => p.kind !== "media").flatMap((p) => wordsOf(p.sentText ?? p.text)).filter(large)
    const unknown = media.some((p) => !heard.get(p.n)?.names)
    if (i < doubted && !media.some((p) => namesSomebody(statement.text, heard.get(p.n)?.names, elsewhere))) { out.push(statement); continue }
    const linesOf = (choose: (at: Heard, p: typeof AnswerPassage.Type) => ReadonlyArray<number>) => media.flatMap((p): Array<Line> => {
      const at = heard.get(p.n)
      const chosen = at ? choose(at, p) : []
      return (at?.rows ?? []).filter((_, j) => chosen.includes(j)).map(({ text, position }) => ({ passage: p.n, ...position, text }))
    })
    let found = linesOf((at) => closest(statement.text, at).flatMap((each) => [each - 1, each, each + 1]))
    // Nothing matches: the short passage stands whole, a long one by its place only.
    if (!found.length && i < doubted) found = linesOf((at, p) => p.truncated ? [] : at.sent)
    tell(statement.id, i >= doubted ? "removed" : unknown ? "names_unknown" : "names_person", found)
    if (i >= doubted && !found.length) continue
    const same = out.filter(({ lines }) => lines && (found.length ? lines.some((a) => found.some((b) => key(a) === key(b))) : !lines.length))
    const first = same[0] ?? statement
    const lines = [...new Map([...same.flatMap((each) => each.lines ?? []), ...found].map((line) => [key(line), line])).values()]
      .sort((a, b) => home(a) - home(b) || a.segment - b.segment)
    const { yearQualifier: _a, yearQualifiers: _b, qualifier: _c, ...rest } = first
    const shown = { ...rest, lines, facts: [], kinds: [], cites: [...new Set([...same.flatMap((each) => each.cites), ...statement.cites])],
      marks: ["speaker_not_marked" as const], check: "not_needed" as const,
      // A row "…" parts lines that are not neighbours in the recording: something was said between them.
      text: lines.map((line, j) => (j && (home(line) !== home(lines[j - 1]!) || line.segment !== lines[j - 1]!.segment + 1) ? "…\n" : "") +
        `[${clock(line.startMs)}] ${line.text}`).join("\n") || "…" }
    const at = same.length ? out.indexOf(first) : out.length
    out = out.filter((each) => !same.includes(each)).toSpliced(at, 0, shown)
  }
  return out
}

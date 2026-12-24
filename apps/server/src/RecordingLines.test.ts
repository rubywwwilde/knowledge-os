// A sentence made from a recording that names a person gives way to the recording's own lines. Invented talks; the scenarios are
// the ones of apps/mdfy-pipeline/tests/test_recording_lines.py, so that the two copies of the rule do not drift apart.
import { assert, describe, it } from "@effect/vitest"
import type { AnswerPassage, AnswerStatement } from "./McpAnswer.ts"
import { type Heard, innerNames, ownLines } from "./RecordingLines.ts"

const ENGLISH = ["Hi, this is Nora.", "Hi Nora, Omar here.", "I booked the van.", "Omar, who brings the keys?", "I will, on Friday.", "Fine, no paint for now."]
const RUSSIAN = ["Это Вера.", "Иван отвечает за доставку палатки.", "Кто заберёт палатку со склада?", "Я заберу палатку в субботу."]
const KAZAKH = ["Бұл айсұлу.", "Айсұлу, шатырды кім әкеледі?", "Шатырды мен әкелемін, сенбіде.", "Жақсы, келістік."]
const GAPPED = ["Это Нора", "А", "Ключи принесу в пятницу", "Б", "В", "Г", "Краску купим потом", "Д"]
const CONTRACT = ["Договор подписали?", "Да, работы принимает Иван Петров.", "Оплата после приёмки, Вера."]
const DEED = "По договору работы принимает Иван Петров. Оплата после приёмки."

const heardOf = (rows: ReadonlyArray<string>, mentions: ReadonlyArray<string> | undefined): Heard => ({
  rows: rows.map((text, i) => ({ text, position: { segment: i + 1, startMs: i * 1000, endMs: i * 1000 + 900, noteRange: { offset: i * 10, bytes: 9 } } })),
  sent: rows.map((_, i) => i), mentions: mentions ?? [], names: mentions && [...mentions, ...rows.flatMap(innerNames)]
})
const recording = { n: 1, kind: "media", contentId: "sha256:a", truncated: false, text: "" } as typeof AnswerPassage.Type
const document = (text: string) => ({ n: 2, kind: "pdf", contentId: "sha256:b", truncated: false, text } as typeof AnswerPassage.Type)
const statement = (id: string, text: string, cites = [1]) => ({ id, text, cites, facts: [], kinds: [], marks: [], overflow: false, check: "supported", links: null } as unknown as typeof AnswerStatement.Type)

/** What each sentence becomes: "kept", or the segments shown ("-" for a gap; empty: the place only). */
const show = (mentions: ReadonlyArray<string> | undefined, rows: ReadonlyArray<string>, sentences: ReadonlyArray<string>, document_?: string) => {
  const told: Array<string> = []
  const out = ownLines(sentences.map((text, i) => statement(`s${i + 1}`, text, document_ ? [1, 2] : [1])), sentences.length,
    document_ ? [recording, document(document_)] : [recording], new Map([[1, heardOf(rows, mentions)]]), (id, reason, lines) => told.push(`${id} ${reason} ${lines.length}`))
  return { out: out.map((each) => each.lines === undefined ? "kept" : each.lines.map((line, j) => (j && line.segment !== each.lines![j - 1]!.segment + 1 ? "- " : "") + line.segment).join(" ")), told }
}

describe("the invented scenarios of the specification", () => {
  it("English: the lines of the deed, the whole short passage when nothing matches, a name nobody knows kept", () => {
    const { out, told } = show(["Nora", "Omar"], ENGLISH, ["Nora asked who brings the keys, and she will do it on Friday.", "Omar booked the van.", "The keys come on Friday.",
      "Omar likes tea.", "Nobody will buy paint for now.", "Priya brings the keys."])
    // All of them but the last two share lines, and "Omar likes tea." stands whole where nothing matches, so they are one block of lines 1 to 6.
    assert.deepStrictEqual(out, ["1 2 3 4 5 6", "kept", "kept"])
    assert.deepStrictEqual(show(["Nora", "Omar"], ENGLISH, ["Omar booked the van.", "The keys come on Friday."]).out, ["2 3 4 5"])
    assert.deepStrictEqual(show(["Nora", "Omar"], ENGLISH, ["Omar likes tea."]).out, ["1 2 3 4 5 6"])
    assert.deepStrictEqual(show(["Nora", "Omar"], ENGLISH, ["Omar likes tea."], undefined).told, ["s1 names_person 6"])
    const cut = ownLines([statement("s1", "Omar likes tea.")], 1, [{ ...recording, truncated: true }], new Map([[1, heardOf(ENGLISH, ["Nora", "Omar"])]]), () => {})
    assert.deepStrictEqual([cut[0]!.lines, cut[0]!.text], [[], "…"])
    assert.deepStrictEqual(told.map((line) => line.split(" ")[1]), ["names_person", "names_person", "names_person", "names_person"])
  })
  it("Russian and Kazakh: endings of a name, and an answer in another language from the recording", () => {
    assert.deepStrictEqual(show(["Иван", "Вера"], RUSSIAN, ["Доставка палатки поручена Ивану."]).out, ["1 2 3"])
    assert.deepStrictEqual(show(["Иван", "Вера"], RUSSIAN, ["Вера заберёт палатку со склада в субботу.", "Палатку заберут в субботу."]).out, ["2 3 4", "kept"])
    assert.deepStrictEqual(show(["айсұлу"], KAZAKH, ["Айсұлудың айтуынша, шатырды сенбіде өзі әкеледі.", "Шатырды сенбіде әкеледі."]).out, ["2 3 4", "kept"])
    assert.deepStrictEqual(show(["айсұлу"], KAZAKH, ["Айсулу привезёт палатку в субботу.", "Палатку привезут в субботу."]).out, ["1 2 3 4", "kept"])
  })
  it("a gap between lines that are not neighbours is marked, and in the text a row stands for it", () => {
    const { out } = show(["Нора"], GAPPED, ["Нора принесёт ключи в пятницу, а краску купит потом."])
    assert.deepStrictEqual(out, ["2 3 4 - 6 7 8"])
    const [one] = ownLines([statement("s1", "Нора принесёт ключи в пятницу, а краску купит потом.")], 1, [recording], new Map([[1, heardOf(GAPPED, ["Нора"])]]), () => {})
    assert.strictEqual(one!.text, "[0:00:01.000] А\n[0:00:02.000] Ключи принесу в пятницу\n[0:00:03.000] Б\n…\n[0:00:05.000] Г\n[0:00:06.000] Краску купим потом\n[0:00:07.000] Д")
    assert.deepStrictEqual([one!.facts, one!.kinds, one!.marks, one!.check], [[], [], ["speaker_not_marked"], "not_needed"])
  })
  it("a document beside the recording keeps the name it holds and gives way for the other; without a description every word counts", () => {
    assert.deepStrictEqual(show(["Иван", "Вера"], CONTRACT, ["По договору работы принимает Иван Петров."], DEED).out, ["kept"])
    assert.deepStrictEqual(show(["Иван", "Вера"], CONTRACT, ["Работы по договору принимает Вера."], DEED).out, ["1 2 3"])
    assert.deepStrictEqual(show(undefined, CONTRACT, ["Работы принимает Иван Петров."], DEED + " Работы идут в мае.").out, ["kept"])
    assert.deepStrictEqual(show(undefined, CONTRACT, ["Оплата после приёмки."]).out, ["2 3"])
  })
})

describe("a statement the check removed", () => {
  it("leaves its lines when some match, and nothing when none does, and tells so", () => {
    const told: Array<string> = []
    const kept = statement("s1", "Палатку заберут в субботу.")
    const out = ownLines([kept, statement("s2", "Вера заберёт палатку со склада в субботу."), statement("s3", "Это о другом.")], 1, [recording],
      new Map([[1, heardOf(RUSSIAN, ["Иван", "Вера"])]]), (id, reason, lines) => told.push(`${id} ${reason} ${lines.length}`))
    assert.deepStrictEqual(out.map((each) => each.id), ["s1", "s2"])
    assert.deepStrictEqual(out[1]!.lines!.map((line) => line.segment), [2, 3, 4])
    assert.deepStrictEqual(told, ["s2 removed 3", "s3 removed 0"])
    assert.notInclude(JSON.stringify(out), "Это о другом")
  })
})

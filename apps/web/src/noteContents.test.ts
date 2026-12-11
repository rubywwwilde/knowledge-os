import { createHash } from "node:crypto"
import { execFileSync } from "node:child_process"
import { mkdtempSync, readdirSync, readFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { describe, expect, test, vi } from "vitest"
import { noteContents } from "./noteContents.ts"

const prefix = "mdfy-v3-0-"
const link = `[§1](#${prefix}f1)`
const topic = `- Pump trial · Check the flow and action&#46; ${link} <!--${prefix}t1-->`
const flow = "42 L/min"
const action = "Clean the inlet strainer"
const first = `| Насос ⚙️ A | ${flow} | 50 L/min |`
const second = `Заметки 🚧: ${action} and repeat the trial.`
const source = [
  "## Slide 1 · Trial", "", first, "",
  "[Authored link](https://example.invalid/check) and <span>literal</span>", "",
  "## Slide 2 · Follow-up", "", second, ""
].join("\n")

const size = (value: string) => new TextEncoder().encode(value).length
const binding = ["guide", "t1", null, { title: [1, 2], description: [2] }]

function wire(body = source, row = topic, record: ReadonlyArray<unknown> = binding) {
  const spans = [flow, action].map((quote, index) => {
    const start = size(body.slice(0, body.indexOf(quote)))
    return [index + 1, start, start + size(quote)]
  })
  const hash = createHash("sha256").update(body).digest("hex")
  return [
    "---", "{",
    "  kind: pptx, media_type: application/vnd.openxmlformats-officedocument.presentationml.presentation, converter: pptx-ooxml/1,",
    "  enriched_by: fictional,",
    `  eligible_runs: [[0, ${size(body)}]],`,
    `  section_map_version: 4, evidence_version: 2, unmarked_body_sha256: ${hash}`,
    "}", "---", "",
    `<!--${prefix}guide-->`, "", "## Brief", "",
    `- A trial report ${link} <!--${prefix}b1-->`, "",
    "## Contents", "", row, "",
    `<!--${prefix}guide-end-->`, `<!--${prefix}open-f1--><a id="${prefix}f1"></a>`,
    body, "", `<!--${prefix}close-f1-->`, `<!--${prefix}index`,
    JSON.stringify(["fragment", 1, 0, size(body), { spans }]),
    '["guide","b1",null,{"statement":[1]}]', JSON.stringify(record), `${prefix}index-end-->`, ""
  ].join("\n")
}

describe("PPTX Contents", () => {
  test("one § in one physical fragment resolves distinct UTF-8 spans to both slides", async () => {
    const markdown = wire()
    const [row] = await noteContents(markdown, markdown.length)
    expect(row?.text).toBe("- Pump trial · Check the flow and action.")
    expect(row?.references).toHaveLength(1)
    expect(row?.references[0]?.literal).toBe("")
    const citations = row?.references[0]?.citations ?? []
    expect(citations.map(({ line }) => markdown.slice(line.start, line.end))).toEqual([first, second])
    expect(citations.map(({ position }, index) => markdown.slice(position, position + [flow, action][index]!.length)))
      .toEqual([flow, action])
    expect(citations.map(({ label }) => label)).toEqual([`Source 1 · ${flow}`, `Source 2 · ${action}`])
  })

  test("scroll positions remain distinct within one wrapped source line", async () => {
    const sameLine = `🚧 ${flow} ${"Elsewhere in the source line. ".repeat(100)} ${action}`
    const markdown = wire(sameLine)
    const citations = (await noteContents(markdown, markdown.length))[0]?.references[0]?.citations ?? []
    expect(citations).toHaveLength(2)
    expect(citations[0]?.line).toEqual(citations[1]?.line)
    expect(citations.map(({ position }) => markdown.slice(position, position + flow.length)))
      .toEqual([flow, action.slice(0, flow.length)])
    expect((citations[1]?.position ?? 0) - (citations[0]?.position ?? 0)).toBeGreaterThan(1000)
  })

  test("an evidence span or its line beyond the display cap leaves the reference as text", async () => {
    const markdown = wire()
    const span = (await noteContents(markdown, markdown.indexOf(action) + 1))[0]?.references[0]
    const line = (await noteContents(markdown, markdown.indexOf(action) + action.length))[0]?.references[0]
    expect(span?.literal).toBe(link)
    expect(line).toEqual(span)
    expect(span?.citations).toHaveLength(1)
    expect(span?.citations[0]?.label).toContain(flow)
    expect(await noteContents(markdown, markdown.indexOf(first) + 2)).toEqual([])
  })

  test("other formats and base PPTX notes keep all content literal", async () => {
    const markdown = wire()
    expect(await noteContents(markdown.replace("kind: pptx,", "kind: docx,"), markdown.length)).toEqual([])
    expect(await noteContents(markdown.replace("section_map_version: 4,", "section_map_version: 3,"), markdown.length))
      .toEqual([])
    expect(await noteContents("---\nkind: pptx\n---\n\n" + source, source.length)).toEqual([])
  })

  test("missing, ambiguous, malformed and non-eligible bindings produce no control", async () => {
    const markdown = wire()
    const spanStart = size(source.slice(0, source.indexOf(flow)))
    const variants = [
      wire(source, topic.replace("#mdfy-v3-0-f1", "#mdfy-v3-0-f2")),
      wire(source, topic + "\n- Duplicate missing its link <!--mdfy-v3-0-t1-->"),
      wire(source, topic, ["guide", "t1", null, { title: [1] }]),
      wire(source, topic, ["guide", "t1", null, { title: [1, 3], description: [2] }]),
      markdown.replace('["guide","t1",null', '["guide","t9",null'),
      markdown.replaceAll("t1", "t9"),
      markdown.replace('{"title":[1,2],"description":[2]}', '{"title":[1],"title":[1,2],"description":[2]}'),
      markdown.replace(`[[0, ${size(source)}]]`, "[[0, 10]]"),
      markdown.replace(/\[2,([0-9]+),([0-9]+)\]/u, "[1,$1,$2]"),
      markdown.replace(JSON.stringify([1, spanStart, spanStart + size(flow)]), "[1,27,39]")
    ]
    for (const variant of variants) expect(await noteContents(variant, variant.length)).toEqual([])
  })

  test("a fact with the wrong field shape stays literal beside its valid topic", async () => {
    const quantity = `  - **quantity** Flow was 42 L&#47;min&#46; · Amount=42 L&#47;min ${link} <!--${prefix}k1-->`
    const topicBinding = JSON.stringify(binding)
    const markdown = wire(source, topic + "\n" + quantity).replace(topicBinding,
      topicBinding + '\n["guide","k1","quantity",{"statement":[1],"amount":[1]}]')
    expect(await noteContents(markdown, markdown.length)).toHaveLength(2)
    const wrong = markdown.replace(" · Amount=42 L&#47;min ", " · Date=42 L&#47;min ")
      .replace('"amount":[1]', '"date":[1]')
    expect(await noteContents(wrong, wrong.length)).toHaveLength(1)
    expect(await noteContents(wrong.replace(" · Date=42 L&#47;min ", " ").replace(',"date":[1]', ""), wrong.length))
      .toHaveLength(1)
  })

  test("fact values must occur as complete literals in their own bound source", async () => {
    const quantity = `  - **quantity** Flow was 42 L&#47;min&#46; · Amount=42 L&#47;min ${link} <!--${prefix}k1-->`
    const topicBinding = JSON.stringify(binding)
    const valid = wire(source, topic + "\n" + quantity).replace(topicBinding,
      topicBinding + '\n["guide","k1","quantity",{"statement":[1],"amount":[1]}]')
    expect(await noteContents(valid, valid.length)).toHaveLength(2)
    for (const invalid of [
      valid.replace("Amount=42", "Amount=999"),
      valid.replace("Amount=42 L&#47;min", "Amount=42 L"),
      valid.replace('"amount":[1]', '"amount":[2]')
    ]) {
      expect(await noteContents(invalid, invalid.length)).toHaveLength(1)
    }
  })

  test("an identity row can repeat the exact value and sources of its indexed credit", async () => {
    const identity = `- **identity** Title=42 L&#47;min trial ${link} <!--${prefix}k1-->`
    const valid = wire(source, identity + "\n" + topic)
      .replace('["guide","b1"', '["credit","title","42 L/min trial",[1]]\n["guide","b1"')
      .replace(JSON.stringify(binding), '["guide","k1","identity",{"title":[1]}]\n' + JSON.stringify(binding))
    expect(await noteContents(valid, valid.length)).toHaveLength(2)
    const wrong = valid.replace('["credit","title","42 L/min trial",[1]]', '["credit","title","42 L/min trial",[2]]')
    expect(await noteContents(wrong, wrong.length)).toHaveLength(1)
  })

  test("a same-size edit to the unmarked body disables citations with the old hash and bindings", async () => {
    const markdown = wire()
    const changed = markdown.replace(flow, "43 L/min")
    expect(size(changed)).toBe(size(markdown))
    expect(await noteContents(changed, changed.length)).toEqual([])
    const otherLine = markdown.replace("<span>literal</span>", "<span>changed</span>")
    expect(size(otherLine)).toBe(size(markdown))
    expect(await noteContents(otherLine, otherLine.length)).toEqual([])
  })

  test("without a secure hashing API the contents stay literal", async () => {
    vi.stubGlobal("crypto", { subtle: undefined })
    try {
      const markdown = wire()
      expect(await noteContents(markdown, markdown.length)).toEqual([])
    } finally {
      vi.unstubAllGlobals()
    }
  })
})

const protectedText = "---\ntitle: Закрытые сведения 🔒\n---\n"
const nativeHeading = "## Повтор 🚀"
const multiline = "🧪 точная цитата\nсо второй строки"
const startsAtBlankLine = "\nЗаключение"
const setextHeading = "Следующий\ufeff раздел"
const lastSourceLine = "Исходник доступен."
const nativeBody = protectedText + [
  `  ${nativeHeading}  `, `🚧 До цитаты, ${multiline}`, "", "Заключение о проверке.",
  nativeHeading, "", setextHeading, "=================", lastSourceLine
].join("\n")
const firstHeadingBinding = '["guide","t1",null,{"title":[1],"description":[1]}]'

function directWire(body: string, eligibleStart: number, guide: {
  readonly ranges: ReadonlyArray<readonly [string, number]>
  readonly brief: string
  readonly contents: ReadonlyArray<string>
  readonly bindings: ReadonlyArray<string>
}) {
  const spans = guide.ranges.map(([quote, offset], index) => {
    const start = size(body.slice(0, offset))
    return [index + 1, start, start + size(quote)]
  })
  const digest = createHash("sha256").update(body).digest("hex")
  return [
    "---", "{", "  kind: text, media_type: text/plain, converter: utf8,",
    "  summary_method: direct_terra_v1,",
    `  eligible_runs: [[${eligibleStart}, ${size(body)}]],`,
    `  section_map_version: 4, evidence_version: 2, unmarked_body_sha256: ${digest}`,
    "}", "---", "", `<!--${prefix}guide-->`, "", "## Brief", "",
    `- ${guide.brief} ${link} <!--${prefix}b1-->`, "", "## Contents", "",
    ...guide.contents.map((heading, index) => `- ${heading} ${link} <!--${prefix}t${index + 1}-->`), "",
    `<!--${prefix}guide-end-->`, `<!--${prefix}open-f1--><a id="${prefix}f1"></a>`,
    body, "", `<!--${prefix}close-f1-->`, `<!--${prefix}index`,
    JSON.stringify(["fragment", 1, 0, size(body), { spans }]), ...guide.bindings, `${prefix}index-end-->`, ""
  ].join("\n")
}

function nativeWire() {
  return directWire(nativeBody, size(protectedText), {
    ranges: [
      [`${nativeHeading}  `, nativeBody.indexOf(nativeHeading)],
      [multiline, nativeBody.indexOf(multiline)],
      [startsAtBlankLine, nativeBody.indexOf(startsAtBlankLine)],
      [nativeHeading, nativeBody.lastIndexOf(nativeHeading)],
      [setextHeading, nativeBody.indexOf(setextHeading)],
      [lastSourceLine, nativeBody.indexOf(lastSourceLine)]
    ],
    brief: "Два фрагмента &#60;em&#62;вместе&#60;&#47;em&#62;&#46;",
    contents: ["Повтор 🚀 · Строка 4", "Повтор 🚀 · Строка 9", `${setextHeading} · Строка 11`],
    bindings: [
      '["guide","b1",null,{"statement":[2,3]}]', firstHeadingBinding,
      '["guide","t2",null,{"title":[4],"description":[4]}]',
      '["guide","t3",null,{"title":[5],"description":[5]}]'
    ]
  })
}

describe("direct Terra native navigation", () => {
  test("opens each verbatim Brief excerpt and repeated Contents heading at its own UTF-16 position", async () => {
    const markdown = nativeWire()
    const [brief, ...contents] = await noteContents(markdown, markdown.length)
    expect(brief?.text).toBe("- Два фрагмента <em>вместе</em>.")
    const excerpts = brief?.references[0]?.citations ?? []
    expect(excerpts.map(({ position }, index) =>
      markdown.slice(position, position + [multiline, startsAtBlankLine][index]!.length)))
      .toEqual([multiline, startsAtBlankLine])
    expect(excerpts.map(({ line }) => markdown.slice(line.start, line.end)))
      .toEqual(["🚧 До цитаты, 🧪 точная цитата\n", "\n"])
    expect(excerpts.map(({ label }) => label)).toEqual([
      "Source 2 · 🧪 точная цитата со второй строки", "Source 3 · Заключение"
    ])
    expect(contents.map((row) => row.references[0]?.citations[0]?.position)).toEqual([
      markdown.indexOf(nativeHeading), markdown.lastIndexOf(nativeHeading), markdown.lastIndexOf(setextHeading)
    ])
  })

  test("opens a heading-free fallback on its indented final source line without a trailing LF", async () => {
    const lead = "\n\t \u00a0"
    const line = "\ufeffПервый видимый фрагмент 🚧"
    const body = lead + line
    const markdown = directWire(body, 0, {
      ranges: [[line, lead.length]],
      brief: "\ufeffТочный пересказ",
      contents: ["Начало текста · Строка 2"],
      bindings: ['["guide","b1",null,{"statement":[1]}]', firstHeadingBinding]
    })
    const rows = await noteContents(markdown, markdown.length)
    expect(rows.map(({ text }) => text)).toEqual(["- \ufeffТочный пересказ", "- Начало текста · Строка 2"])
    const positions = rows.map((row) => row.references[0]?.citations[0]?.position)
    expect(positions).toEqual([markdown.indexOf(line), markdown.indexOf(line)])
  })

  test("builds the same Contents for a note written by the direct summary of any configured model (direct_v1)", async () => {
    const earlier = nativeWire()
    const current = earlier.replace("summary_method: direct_terra_v1,", "summary_method: direct_v1,")
    expect(current).not.toBe(earlier)
    const rows = await noteContents(current, current.length)
    expect(rows.length).toBeGreaterThan(0)
    // The header is shorter by the length of the names' difference, so offsets move; the rows' words do not.
    const before = await noteContents(earlier, earlier.length)
    expect(rows.map(({ text }) => text)).toEqual(before.map(({ text }) => text))
  })

  test("recognizes only marked notes with explicit eligible bytes and a verified body digest", async () => {
    const markdown = nativeWire()
    const variants = [
      markdown.replace("  summary_method: direct_terra_v1,\n", ""),
      markdown.replace("summary_method: direct_terra_v1,", "summary_method: other_v1,"),
      markdown.replace("summary_method: direct_terra_v1,", "summary_method: other_v1,\n  summary_method: direct_terra_v1,"),
      markdown.replace(/^  eligible_runs:.*\n/m, ""),
      markdown.replace(`[[${size(protectedText)},`, `[[${size(protectedText) + 3},`),
      markdown.replace("Закрытые сведения", "Скрытые сведения "),
      markdown.replace("section_map_version: 4,", "section_map_version: 3,")
    ]
    for (const variant of variants) expect(await noteContents(variant, variant.length)).toEqual([])
  })

  test("leaves malformed Brief bindings and mismatched Contents destinations literal", async () => {
    const markdown = nativeWire()
    const variants = [
      markdown.replace('"statement":[2,3]', '"statement":[2,999]'),
      markdown.replace('"statement":[2,3]', '"statement":[2,2]'),
      markdown.replace('"b1",null', '"b1","proposal"'),
      markdown.replace(`#${prefix}f1) <!--${prefix}b1-->`, `#${prefix}f2) <!--${prefix}b1-->`),
      markdown.replace(`<!--${prefix}b1-->`, `<!--${prefix}b1-->\n- Duplicate <!--${prefix}b1-->`)
    ]
    for (const variant of variants) {
      const rows = await noteContents(variant, variant.length)
      expect(rows.map(({ text }) => text)).toEqual(["- Повтор 🚀 · Строка 4", "- Повтор 🚀 · Строка 9",
        `- ${setextHeading} · Строка 11`])
    }
    const duplicateKey = markdown.replace('"statement":[2,3]', '"statement":[2],"statement":[2,3]')
    expect(await noteContents(duplicateKey, duplicateKey.length)).toEqual([])
    const mismatch = markdown.replace('"title":[1],"description":[1]', '"title":[1],"description":[4]')
    expect((await noteContents(mismatch, mismatch.length)).map(({ text }) => text))
      .toEqual(["- Два фрагмента <em>вместе</em>.", "- Повтор 🚀 · Строка 9", `- ${setextHeading} · Строка 11`])
  })

  test("checks the displayed outline line against full source byte coordinates", async () => {
    const markdown = nativeWire()
    const start = size(nativeBody.slice(0, nativeBody.indexOf(nativeHeading)))
    const end = start + size(`${nativeHeading}  `)
    const span = JSON.stringify([1, start, end])
    const variants = [
      // Keep both fields and the fragment link consistent while pointing them at another heading or prose line.
      markdown.replace(firstHeadingBinding, firstHeadingBinding.replaceAll("[1]", "[4]")),
      markdown.replace(firstHeadingBinding, firstHeadingBinding.replaceAll("[1]", "[6]")),
      markdown.replace("Строка 4", "Строка 9"),
      markdown.replace("Строка 4", "Строка 04"),
      markdown.replace(span, JSON.stringify([1, start + 1, end])),
      markdown.replace(span, JSON.stringify([1, start - 1, end])),
      markdown.replace(span, JSON.stringify([1, start, end - 1])),
      markdown.replace(span, JSON.stringify([1, start, end + 1]))
    ]
    for (const variant of variants) {
      const rows = await noteContents(variant, variant.length)
      expect(rows.map(({ text }) => text))
        .toEqual(["- Два фрагмента <em>вместе</em>.", "- Повтор 🚀 · Строка 9", `- ${setextHeading} · Строка 11`])
    }
  })

  test("leaves the literal fragment link beside visible excerpts when another excerpt is beyond the display cap", async () => {
    const markdown = nativeWire()
    const quoteStart = markdown.indexOf(multiline)
    const [beforeQuote] = await noteContents(markdown, quoteStart + 1)
    expect(beforeQuote?.text).toBe("- Повтор 🚀 · Строка 4")
    const [insideQuote] = await noteContents(markdown, quoteStart + multiline.length - 1)
    expect(insideQuote).toEqual(beforeQuote)
    const [afterQuote] = await noteContents(markdown, quoteStart + multiline.length)
    expect(afterQuote?.references[0]?.literal).toBe(link)
    expect(afterQuote?.references[0]?.citations.map(({ position }) => position)).toEqual([quoteStart])
  })
})

const header = "| # | A | B | C |"
const delimiter = "| --- | --- | --- | --- |"
const table = (...rows: Array<string>) => [header, delimiter, ...rows].join("\n")
const xlsxHeading = (number: number, name: string, eligible = true) => [
  [`## Sheet ${number} · ${name}`, eligible],
  [` <a id="mdfy-xlsx-4-s${number}"></a>\n\n`, false]
] as const

function sheetWire(
  kind: "xlsx" | "csv",
  parts: ReadonlyArray<readonly [string, boolean]>,
  quotes: ReadonlyArray<string>,
  cuts: ReadonlyArray<string> = []
) {
  const body = parts.map(([part]) => part).join("")
  let start = 0
  const runs = parts.flatMap(([part, eligible]) => {
    const low = start
    start += size(part)
    return eligible ? [[low, start]] : []
  })
  const spans = quotes.map((quote) => {
    const character = body.indexOf(quote)
    if (character < 0) throw new Error("Missing evidence in fixture")
    const low = size(body.slice(0, character))
    return [low, low + size(quote)] as const
  }).sort((a, b) => a[0] - b[0])
  const boundaries = [0, ...cuts.map((cut) => body.indexOf(cut)), body.length]
  let id = 0
  const groups = boundaries.slice(1).map((end, index) => {
    const at = boundaries[index]!
    const low = size(body.slice(0, at))
    const high = size(body.slice(0, end))
    const bindings = spans.filter(([start, stop]) => start >= low && stop <= high)
      .map(([start, stop]) => [++id, start - low, stop - low] as const)
    const fragment = index + 1
    return {
      index: JSON.stringify(["fragment", fragment, low, high, bindings.length ? { spans: bindings } : {}]),
      source: `<!--${prefix}open-f${fragment}--><a id="${prefix}f${fragment}"></a>\n${body.slice(at, end)}\n\n<!--${prefix}close-f${fragment}-->`,
      ref: bindings.length ? `[§${fragment}](#${prefix}f${fragment})` : "",
      ids: bindings.map(([id]) => id)
    }
  })
  if (id !== spans.length) throw new Error("Evidence crosses fragments in fixture")
  const media = kind === "xlsx" ? "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" : "text/csv"
  const reader = kind === "xlsx" ? "xlsx-ooxml/2" : "csv-rfc4180/1"
  const digest = createHash("sha256").update(body).digest("hex")
  const refs = groups.map((group) => group.ref).filter(Boolean).join(" ")
  const ids = groups.flatMap((group) => group.ids)
  return [
    "---", "{", `  kind: ${kind}, media_type: ${media}, converter: ${reader},`,
    `  eligible_runs: ${JSON.stringify(runs)},`,
    `  section_map_version: 4, evidence_version: 2, unmarked_body_sha256: ${digest}`, "}", "---", "",
    `<!--${prefix}guide-->`, "", "## Brief", "",
    `- A shipment report ${refs} <!--${prefix}b1-->`, "",
    "## Contents", "", `- Shipment · Inspection and release ${refs} <!--${prefix}t1-->`, "",
    `<!--${prefix}guide-end-->`, ...groups.map((group) => group.source), `<!--${prefix}index`,
    ...groups.map((group) => group.index),
    JSON.stringify(["guide", "b1", null, { statement: [id] }]),
    JSON.stringify(["guide", "t1", null, { title: ids, description: [id] }]),
    `${prefix}index-end-->`, ""
  ].join("\n")
}

describe("spreadsheet Contents", () => {
  test("keeps a unique sibling when two physical spans claim the same index ID", async () => {
    const first = "| 2 | Observation | 42 | receiving |"
    const second = "| 3 | Requirement | 50 | units |"
    const markdown = sheetWire("csv", [[table(first, second), true], ["\n", false]], ["42", "receiving", "50"])
      .replace('["guide","b1"', '["credit","title","Shipment",[1]]\n["guide","b1"')
    const firstSpan = /\[1,([0-9]+),([0-9]+)\]/u
    const secondSpan = /\[2,([0-9]+),([0-9]+)\]/u
    for (const indexed of [
      markdown.replace(secondSpan, "[1,$1,$2]"),
      markdown.replace(firstSpan, "[2,$1,$2]")
    ]) {
      const [row] = await noteContents(indexed, indexed.length)
      expect(row?.references[0]?.literal).toBe(link)
      const citations = row?.references[0]?.citations ?? []
      expect(citations.map(({ label }) => label)).toEqual(["Record 3 · 50"])
      expect(citations.map(({ line }) => indexed.slice(line.start, line.end))).toEqual([second])
    }
    for (const invalid of [markdown.replace(secondSpan, "[1,0,1]"), markdown.replace(secondSpan, "[9,$1,$2]")]) {
      expect(await noteContents(invalid, invalid.length)).toEqual([])
    }
  })

  test("keeps verified buttons and literal references when a canonical field includes a missing span ID", async () => {
    const first = "| 2 | Observation | 42 | units |"
    const second = "| 3 | Requirement | 50 | units |"
    const source = [[table(first, second), true], ["\n", false]] as const
    const one = sheetWire("csv", source, ["Observation", "42", "50"])
    const missing = one.replace('"title":[1,2,3]', '"title":[1,2,3,999]')
    const [single] = await noteContents(missing, missing.length)
    expect(single?.references[0]?.literal).toBe(link)
    expect(single?.references[0]?.citations.map(({ label }) => label))
      .toEqual(["Record 2 · Observation", "Record 2 · 42", "Record 3 · 50"])

    const two = sheetWire("csv", source, ["42", "50"], [second])
      .replace('"title":[1,2]', '"title":[1,2,999]')
    const [multiple] = await noteContents(two, two.length)
    expect(multiple?.references.map(({ literal }) => literal)).toEqual([link, `[§2](#${prefix}f2)`])
    expect(multiple?.references.flatMap(({ citations }) => citations).map(({ label }) => label))
      .toEqual(["Record 2 · 42", "Record 3 · 50"])
    const wrong = two.replace(`[§2](#${prefix}f2) <!--${prefix}t1-->`,
      `[§3](#${prefix}f3) <!--${prefix}t1-->`)
    expect(await noteContents(wrong, wrong.length)).toEqual([])
  })

  test("a sheet heading in a gap clears the previous address before other indexed tables", async () => {
    const first = "| 3 | QF-17 | 42 | units |"
    const second = "| 3 | QF-17 | 50 | units |"
    const third = "| 3 | QF-27 | 61 | units |"
    const workbook = (middleEligible: boolean) => sheetWire("xlsx", [
      ...xlsxHeading(1, "Inspections"),
      [table(first), true], ["\n\n", false],
      ...xlsxHeading(2, "Допуск 🚧", middleEligible),
      [table(second), true], ["\n\n", false],
      ...xlsxHeading(3, "Other lots"),
      [table(third), true], ["\n", false]
    ], ["42", "50", "61"])
    const genuine = workbook(true)
    const [valid] = await noteContents(genuine, genuine.length)
    expect(valid?.references[0]?.citations.map(({ label }) => label)).toEqual([
      "Sheet 1 · Inspections · Row 3 · 42", "Sheet 2 · Допуск 🚧 · Row 3 · 50", "Sheet 3 · Other lots · Row 3 · 61"
    ])
    const malformed = workbook(false)
    const [row] = await noteContents(malformed, malformed.length)
    expect(row?.references[0]?.literal).toBe(link)
    const citations = row?.references[0]?.citations ?? []
    expect(citations.map(({ line }) => malformed.slice(line.start, line.end))).toEqual([first, third])
    expect(citations.map(({ label }) => label)).toEqual([
      "Sheet 1 · Inspections · Row 3 · 42", "Sheet 3 · Other lots · Row 3 · 61"
    ])
  })

  test("locates equal XLSX row numbers by sheet and exact UTF-8 evidence", async () => {
    const inspectionRole = "| 1 | Lot | Units passed inspection | Unit |"
    const inspection = "| 3 | QF-17 🚧 | 42 | units |"
    const requirementRole = "| 1 | Lot | Minimum for release | Unit |"
    const requirement = "| 3 | QF-17 | 50 | units |"
    const markdown = sheetWire("xlsx", [
      ...xlsxHeading(1, String.raw`Проверки \& Inspections`),
      [table(inspectionRole, inspection), true], ["\n\n", false],
      ...xlsxHeading(2, "Release rules"),
      [table(requirementRole, requirement), true], ["\n", false]
    ], ["Units passed inspection", "42", "Minimum for release", "50"])
    const [row] = await noteContents(markdown, markdown.length)
    expect(row?.references[0]?.literal).toBe("")
    const citations = row?.references[0]?.citations ?? []
    expect(citations.map(({ label }) => label)).toEqual([
      "Sheet 1 · Проверки & Inspections · Row 1 · Units passed inspection",
      "Sheet 1 · Проверки & Inspections · Row 3 · 42",
      "Sheet 2 · Release rules · Row 1 · Minimum for release",
      "Sheet 2 · Release rules · Row 3 · 50"
    ])
    expect(citations.map(({ line }) => markdown.slice(line.start, line.end)))
      .toEqual([inspectionRole, inspection, requirementRole, requirement])
    expect(markdown.slice(citations[1]?.position, (citations[1]?.position ?? 0) + 2)).toBe("42")
  })

  test("preserves the literal § beside valid CSV records with quoted LF and escaped source syntax", async () => {
    const record2 = String.raw`| 2 | Observation 🚧 | Counted at<br>receiving | QF-17 \| 42 |`
    const record3 = "| 3 | Requirement | Minimum 50 units | QF-17 |"
    const record4 = "| 4 | Context | Sentinel record four | QF-27 |"
    const decoy = [
      String.raw`\| # \| A \| B \| C \|`,
      String.raw`\| --- \| --- \| --- \| --- \|`,
      String.raw`\| 99 \| Authored \[link\](https://example.invalid) \| decoy \| 12 \|`
    ].join("\n")
    const markdown = sheetWire("csv", [
      [table("| 1 | Kind | Note | Lot |", record2, record3, record4), true], ["\n\n", false],
      [decoy, true], ["\n\n", false],
      ["| Column | First row |\n| --- | --- |\n| C | Profile value |", true], ["\n\n", false],
      ["### Chart 1\n\n" + table("| 88 | chart value | category | 7 |"), true], ["\n", false]
    ], [header, delimiter, "receiving", "42 |\n| 3 | Requirement", "Minimum 50 units", "Sentinel record four",
      "Authored", "Profile value", "chart value"])
    const [row] = await noteContents(markdown, markdown.length)
    expect(row?.references[0]?.literal).toBe(link)
    const citations = row?.references[0]?.citations ?? []
    expect(citations.map(({ label }) => label)).toEqual([
      "Record 2 · receiving", "Record 3 · Minimum 50 units", "Record 4 · Sentinel record four"
    ])
    expect(citations.map(({ line }) => markdown.slice(line.start, line.end))).toEqual([record2, record3, record4])
    expect(markdown.slice(citations[0]?.position, (citations[0]?.position ?? 0) + "receiving".length))
      .toBe("receiving")
    const [clipped] = await noteContents(markdown, markdown.indexOf(record3) + record3.length - 1)
    expect(clipped?.references[0]?.literal).toBe(link)
    expect(clipped?.references[0]?.citations.map(({ label }) => label)).toEqual(["Record 2 · receiving"])
    expect(await noteContents(markdown.replace("Sentinel record four", "Sentinel record five"), markdown.length))
      .toEqual([])
  })

  test("uses the unmarked table across fragment wrappers and rejects a fragment cut through a row", async () => {
    const splitRow = "| 1 | partial evidence | continued here | now |"
    const wholeRow = "| 2 | intact evidence | 😀 | whole |"
    const lastRow = "| 3 | separate evidence | retained | whole |"
    const markdown = sheetWire("csv", [[table(splitRow, wholeRow, lastRow), true], ["\n", false]],
      ["partial evidence", "continued here", "intact evidence", "separate evidence"],
      [splitRow, "continued here", lastRow])
    const [row] = await noteContents(markdown, markdown.length)
    expect(row?.references.map((ref) => ref.literal)).toEqual([
      `[§2](#${prefix}f2)`, `[§3](#${prefix}f3)`, ""
    ])
    const citations = row?.references.flatMap((ref) => ref.citations) ?? []
    expect(citations.map(({ line }) => markdown.slice(line.start, line.end))).toEqual([wholeRow, lastRow])
  })

  test("rejects a counterfeit table without the renderer's delimiter, and an XLSX heading without its anchor", async () => {
    const malformed = [header, "| --- | --- |", "| 88 | wrong delimiter | 5 | 6 |"].join("\n")
    const valid = table("| 7 | intact evidence | 100 | sample |")
    const csv = sheetWire("csv", [[malformed, true], ["\n\n", false], [valid, true], ["\n", false]],
      ["wrong delimiter", "intact evidence"])
    const [row] = await noteContents(csv, csv.length)
    expect(row?.references[0]?.literal).toBe(link)
    expect(row?.references[0]?.citations.map(({ label }) => label)).toEqual(["Record 7 · intact evidence"])
    const xlsx = sheetWire("xlsx",
      [["## Sheet 1 · Counterfeit heading", true], ["\n\n", false], [valid, true], ["\n", false]],
      ["intact evidence"])
    expect(await noteContents(xlsx, xlsx.length)).toEqual([])
  })
})

// Version 6 (SPEC-073): the guide holds only Contents, topic rows show their title and the fragment links.
function wireV6(body = source, row = `- Pump trial ${link} <!--${prefix}t1-->`, record: ReadonlyArray<unknown> = binding, version = 6) {
  return wire(body, row, record)
    .replace("section_map_version: 4,", `section_map_version: ${version},`)
    .replace(`## Brief\n\n- A trial report ${link} <!--${prefix}b1-->\n\n`, "")
}

describe("version 6 Contents", () => {
  test("a topic row of titles and links gets one control that cites the spans of its index record", async () => {
    const markdown = wireV6()
    const [row, ...rest] = await noteContents(markdown, markdown.length)
    expect(rest).toHaveLength(0)
    expect(row?.text).toBe("- Pump trial")
    const citations = row?.references[0]?.citations ?? []
    expect(citations.map(({ line }) => markdown.slice(line.start, line.end))).toEqual([first, second])
  })

  test("a guide that still holds a Brief section, or a row with a description, gives no control", async () => {
    expect(await noteContents(wire().replace("section_map_version: 4,", "section_map_version: 6,"), 10 ** 6)).toEqual([])
    const described = wireV6(source, `- Pump trial · Check the flow ${link} <!--${prefix}t1-->`)
    expect(await noteContents(described, described.length)).toEqual([])
  })

  test("links that do not match the cited fragments, and the unknown version 5, give no control", async () => {
    const wrong = wireV6(source, `- Pump trial ${link} [§2](#${prefix}f2) <!--${prefix}t1-->`)
    expect(await noteContents(wrong, wrong.length)).toEqual([])
    const five = wireV6(source, undefined, binding, 5)
    expect(await noteContents(five, five.length)).toEqual([])
  })
})

describe("version 6 Contents: a structural fault of the guide, Contents or index shows no control at all", () => {
  const t1 = `- Pump trial ${link} <!--${prefix}t1-->`
  const t2 = (row = `- Second topic ${link} <!--${prefix}t2-->`) => row
  const rec1 = JSON.stringify(binding)
  const rec2 = JSON.stringify(["guide", "t2", null, { title: [1], description: [2] }])
  // Two topics whose rows and index records are as the writer emits them, with one fault applied.
  function two(row2 = t2(), records = [rec1, rec2]) {
    return wireV6().replace(t1, `${t1}\n${row2}`).replace(rec1, records.join("\n"))
  }
  const count = async (markdown: string) => (await noteContents(markdown, markdown.length)).length

  test("the clean two-topic note gives two controls", async () => {
    expect(await count(two())).toBe(2)
  })

  test("a Contents row with a description gives no control, not even for the clean row", async () => {
    expect(await count(two(t2(`- Second topic · A description ${link} <!--${prefix}t2-->`)))).toBe(0)
  })

  test("a link to a missing fragment gives no control", async () => {
    expect(await count(two(t2(`- Second topic ${link} [§9](#${prefix}f9) <!--${prefix}t2-->`)))).toBe(0)
  })

  test("guide records out of header order give no control", async () => {
    expect(await count(two(t2(), [rec2, rec1]))).toBe(0)
  })

  test("version 4 keeps today's row-by-row behaviour: a faulty row loses its control, the others keep theirs", async () => {
    const four = (row2: string, records = [rec1, rec2]) =>
      wire().replace(topic, `${topic}\n${row2}`).replace(rec1, records.join("\n"))
    const bad = `- Second topic · Wrong ${link} <!--${prefix}t2-->`
    // Version 4 rows need a description; a row without one is skipped, the first row still has its control.
    expect(await count(four(`- Second topic ${link} <!--${prefix}t2-->`))).toBe(1)
    expect(await count(four(bad.replace("Wrong", "Check the flow"), [rec2, rec1]))).toBe(2)
    expect(await count(four(bad.replace("Wrong", "Check the flow") + ` [§9](#${prefix}f9)`))).toBe(1)
  })
})

// The golden notes the Python writer keeps (one set of bytes pins both languages).
const fixtures = new URL("../../mdfy-pipeline/tests/fixtures/", import.meta.url)
const golden = (path: string) => readFileSync(new URL(path, fixtures), "utf8")

describe("golden notes", () => {
  test("a version-6 text note without eligible runs gives no controls, as a version-4 text note does", async () => {
    const v6 = golden("text_v6/facts.md")
    const v4 = golden("text_v4/facts.md")
    expect(await noteContents(v6, v6.length)).toEqual([])
    expect(await noteContents(v4, v4.length)).toEqual([])
  })

  test("the direct note of version 4 keeps its Brief and Contents controls, and its version-6 form keeps the topic control", async () => {
    const v4 = golden("earlier_v4/direct.md")
    const rows4 = await noteContents(v4, v4.length)
    expect(rows4.map((row) => row.text)).toEqual(["- Последняя строка сохранена.", "- Начало текста · Строка 6"])
    // The same note in the new form: marker 6, no Brief section, the topic row shows its title only.
    const v6 = v4.replace("section_map_version: 4,", "section_map_version: 6,")
      .replace(/## Brief\n\n.*\n\n/, "").replace(" · Строка 6 [", " [")
    const rows6 = await noteContents(v6, v6.length)
    expect(rows6.map((row) => row.text)).toEqual(["- Начало текста"])
    expect(rows6[0]!.references.map((ref) => ref.citations.map((c) => c.label)))
      .toEqual(rows4[1]!.references.map((ref) => ref.citations.map((c) => c.label)))
  })

  test("every earlier compact note gives the controls it gave before", async () => {
    const counts: Record<string, number> = {}
    for (const name of readdirSync(new URL("earlier_v4/", fixtures)).filter((file) => file.endsWith(".md"))) {
      const markdown = golden("earlier_v4/" + name)
      counts[name] = (await noteContents(markdown, markdown.length)).length
    }
    expect(counts).toEqual({
      "csv.md": 3, "direct.md": 2, "docx.md": 0, "epub.md": 0, "html.md": 0, "image.md": 0, "pptx.md": 1,
      "text_facts.md": 0, "text_plain.md": 0, "text_v3.md": 0, "xlsx.md": 1
    })
  })
})

// A long text's Contents tree (SPEC-076): part rows with their topic rows indented under them.
interface TreeEdit {
  rows: Array<string>
  records: Array<Array<unknown>>
}

/** A version-6 PPTX note of one-line fragments; `sizes` are the topics of each part (null: a note without parts). */
function treeNote(sizes: ReadonlyArray<number> | null, count = 0, edit: (parts: TreeEdit) => void = () => {}): string {
  const total = sizes ? sizes.reduce((sum, size) => sum + size, 0) : count
  const texts = Array.from({ length: total }, (_, index) => `Quay ${index + 1} stays open for visiting boats.`)
  const link = (number: number) => `[§${number}](#${prefix}f${number})`
  const rows: Array<string> = []
  const records: Array<Array<unknown>> = []
  let topicNumber = 0
  const topicRow = (indent: string) => {
    topicNumber++
    rows.push(`${indent}- Topic ${topicNumber} ${link(topicNumber)} <!--${prefix}t${topicNumber}-->`)
  }
  if (sizes) {
    let first = 1
    sizes.forEach((size, number) => {
      const last = first + size - 1
      rows.push(`- Part ${number + 1} ${link(first)}${last > first ? " " + link(last) : ""} <!--${prefix}p${number + 1}-->`)
      for (let at = 0; at < size; at++) topicRow("  ")
      first = last + 1
    })
  } else for (let at = 0; at < total; at++) topicRow("")
  for (let number = 1; number <= total; number++) records.push(["guide", `t${number}`, null, { title: [number], description: [number] }])
  if (sizes) {
    let first = 1
    sizes.forEach((size, number) => {
      records.push(["guide", `p${number + 1}`, null, { title: [first], summary: [first] }])
      first += size
    })
  }
  edit({ rows, records })
  let offset = 0
  const fragmentRecords = texts.map((text, index) => {
    const start = offset
    offset += size(text)
    return ["fragment", index + 1, start, offset, { spans: [[index + 1, 0, size(text)]] }]
  })
  const hash = createHash("sha256").update(texts.join("")).digest("hex")
  return [
    "---", "{",
    "  kind: pptx, media_type: application/vnd.openxmlformats-officedocument.presentationml.presentation, converter: pptx-ooxml/1,",
    `  eligible_runs: [[0, ${offset}]],`,
    `  section_map_version: 6, evidence_version: 2, unmarked_body_sha256: ${hash}`,
    "}", "---", "",
    `<!--${prefix}guide-->`, "", "## Contents", "", ...rows, "", `<!--${prefix}guide-end-->`,
    ...texts.flatMap((text, index) => [
      `<!--${prefix}open-f${index + 1}--><a id="${prefix}f${index + 1}"></a>`, text, "", `<!--${prefix}close-f${index + 1}-->`]),
    `<!--${prefix}index`, ...fragmentRecords.map((row) => JSON.stringify(row)),
    ...records.map((row) => JSON.stringify(row)), `${prefix}index-end-->`, ""
  ].join("\n")
}

describe("version 6 Contents tree", () => {
  const count = async (markdown: string) => noteContents(markdown, markdown.length)
  const base = [4, 1, 4]

  test("part rows are text and each topic row is a control whose text carries its indent", async () => {
    const rows = await count(treeNote(base))
    expect(rows).toHaveLength(9)
    expect(rows.map((row) => row.text)).toEqual(Array.from({ length: 9 }, (_, index) => `  - Topic ${index + 1}`))
    expect(rows.every((row) => row.references.every((ref) => ref.citations.length === 1))).toBe(true)
  })

  test("a note without parts keeps its unindented controls", async () => {
    const rows = await count(treeNote(null, 3))
    expect(rows.map((row) => row.text)).toEqual(["- Topic 1", "- Topic 2", "- Topic 3"])
  })

  test("600 topics in 65 parts give 600 controls", async () => {
    const sizes = Array.from({ length: 65 }, (_, index) => (index < 50 ? 9 : 10))
    expect(sizes.reduce((sum, size) => sum + size, 0)).toBe(600)
    expect(await count(treeNote(sizes))).toHaveLength(600)
  })

  const rejected: Record<string, string> = {
    "an unindented topic row under a part": treeNote(base, 0, ({ rows }) => { rows[2] = rows[2]!.trim() }),
    "an indented row without parts": treeNote(null, 3, ({ rows }) => { rows[1] = "  " + rows[1] }),
    "a topic row before the first part row": treeNote(base, 0, ({ rows }) => { [rows[0], rows[1]] = [rows[1]!, rows[0]!] }),
    "a part row with three links": treeNote(base, 0, ({ rows }) => {
      rows[0] = rows[0]!.replace(" <!--", ` [§3](#${prefix}f3) <!--`)
    }),
    "a part row with no topic row after it": treeNote(base, 0, ({ rows }) => {
      // p2's row is directly followed by p3's: rows are p1 t1-t4 p2 p3 t5 ...
      ;[rows[6], rows[7]] = [rows[7]!, rows[6]!]
    }),
    "p2 before p1": treeNote(base, 0, ({ rows }) => {
      rows[0] = rows[0]!.replace("-p1-->", "-p2-->")
      rows[5] = rows[5]!.replace("-p2-->", "-p1-->")
    }),
    "two parts whose link ranges overlap": treeNote(base, 0, ({ rows }) => {
      rows[5] = rows[5]!.replace(`[§5](#${prefix}f5)`, `[§4](#${prefix}f4) [§5](#${prefix}f5)`)
    }),
    "a topic row linking outside its part": treeNote(base, 0, ({ rows }) => {
      rows[1] = rows[1]!.replace(`[§1](#${prefix}f1)`, `[§5](#${prefix}f5)`)
    })
  }
  for (const [name, markdown] of Object.entries(rejected)) {
    test(`${name} gives no controls and no error`, async () => {
      expect(await count(markdown)).toEqual([])
    })
  }

  test("a note of kind text without a summary method shows its tree as plain text", async () => {
    const markdown = golden("text_v6/parts.md")
    expect(await noteContents(markdown, markdown.length)).toEqual([])
  })

  test("the small PPTX golden the writer keeps gives 9 controls", async () => {
    const markdown = golden("pptx_v6/parts.md")
    const rows = await noteContents(markdown, markdown.length)
    expect(rows).toHaveLength(9)
    expect(rows.every((row) => row.text.startsWith("  - "))).toBe(true)
  })

  test("the 600-topic note the writer generates gives 600 controls", async () => {
    let markdown: string
    try {
      const out = mkdtempSync(`${tmpdir()}/parts-`) + "/long.md"
      execFileSync("uv", ["run", "--locked", "python", "-B", "tests/parts_cases.py", "long", out],
        { cwd: new URL("../../mdfy-pipeline/", import.meta.url), stdio: "ignore", timeout: 300_000 })
      markdown = readFileSync(out, "utf8")
    } catch {
      return // no uv here: the hand-built 600-topic note above covers the panel
    }
    const rows = await noteContents(markdown, markdown.length)
    expect(rows).toHaveLength(600)
    expect(rows.filter((row) => !row.text.startsWith("  - "))).toEqual([])
  })
})

describe("Harness notes (SPEC-097 part 10)", () => {
  const ns = "mdfy-v3-0-"
  const halves = ["# Один\n\nAlpha text.\n\n", "## Two: part\n\nBeta text.\n"]
  const text = halves.join("")
  const hash = createHash("sha256").update(text).digest("hex")
  const common = (version: number) => [
    "kind: text", "media_type: text/markdown", "converter: t", "enriched_by: fictional", `enrich_format_version: ${version}`,
    `source_sha256: sha256:${hash}`, `source_bytes: ${size(text)}`, `eligible_runs: [[0, ${size(text)}]]`, "doc_type: note", "summary: S"
  ]
  const fragments = (marked: boolean) => halves.map((half, i) =>
    `<!--${ns}open-f${i + 1}--><a id="${ns}f${i + 1}"></a>\n${marked ? `^${ns}f${i + 1}\n\n` : ""}${half}<!--${ns}close-f${i + 1}-->\n`
  ).join("")
  const second = () => [
    "---", ...common(2), "section_map: model", "sections:",
    "- id: s1", "  level: 1", "  title: Один", `  anchor: ${ns}f1`, "  title_from: model", "  gist: A gist.", '  keywords: ["alpha"]',
    "- id: s2", "  level: 2", "  title: 'Two: part'", `  anchor: ${ns}f2`, "  title_from: model",
    "topics:", "- id: t1", `  anchors: ["${ns}f1", "${ns}f2"]`, "  at: [[0, 5], [10, 20]]", "  title: Themes", "  description: D", '  keywords: ["x"]',
    "navigation:", `- "[[#^${ns}f1|Один]]"`, `- "[[#^${ns}f2|Two: part]]"`, "---", "", fragments(true)
  ].join("\n")
  const first = () => [
    "---", ...common(1), "section_map: model",
    `sections: [{"id": "s1", "level": 1, "title": "Один", "anchor": "${ns}f1", "title_from": "model"}, ` +
      `{"id": "s2", "level": 2, "title": "Two: part", "anchor": "${ns}f2", "title_from": "model"}]`,
    "topics:", "- id: t1", "  anchors:", `  - ${ns}f1`, `  - ${ns}f2`, "  title: Themes", "---", "",
    `<!--${ns}guide-->\n## Contents\n- Один [§1](#${ns}f1) <!--${ns}s1-->\n<!--${ns}guide-end-->\n${fragments(false)}`
  ].join("\n")

  test("format 2: titles written as JSON strings read back with an apostrophe, DEL, ESC and an empty keywords list", async () => {
    const written = second().replace("  title: 'Two: part'", '  title: "It\'s \\u007f\\u001b \\u2028 \\u0085 \\u0000 ok"')
      .replace('  keywords: ["x"]', "  keywords: []")
    const rows = await noteContents(written, written.length)
    expect(rows.map((row) => row.text)).toEqual(["- Один", "  - It's \u007f\u001b \u2028 \u0085 \u0000 ok", "- Themes"])
  })

  test("format 2: a title in the single-quoted form with an apostrophe still reads", async () => {
    const written = second().replace("  title: 'Two: part'", "  title: 'It''s two'")
    expect((await noteContents(written, written.length)).map((row) => row.text)[1]).toBe("  - It's two")
  })

  for (const [name, note, marked] of [["format 1", first, false], ["format 2", second, true]] as const) {
    test(`${name}: one row per section by level, then one per topic, each at its fragment's opening`, async () => {
      const markdown = note()
      const rows = await noteContents(markdown, markdown.length)
      expect(rows.map((row) => row.text)).toEqual(["- Один", "  - Two: part", "- Themes"])
      expect(rows.map((row) => row.navigation)).toEqual([
        { kind: "section", level: 1 }, { kind: "section", level: 2 }, { kind: "topic", level: 1 }
      ])
      const opening = (n: number) => markdown.indexOf(`<!--${ns}open-f${n}-->`)
      expect(rows.map((row) => row.start)).toEqual([opening(1), opening(2), opening(1)])
      expect(rows.every((row) => row.start === row.end && row.references.length === 0)).toBe(true)
    })

    test(`${name}: a changed body, a missing mark or a wrong anchor shows no rows`, async () => {
      const markdown = note()
      for (const broken of [
        markdown.replace("Alpha", "Alpho"),
        markdown.replace(`<!--${ns}close-f1-->`, `<!--${ns}close-f9-->`),
        markdown.replace(`anchor: ${ns}f2`, `anchor: ${ns}f7`).replace(`"anchor": "${ns}f2"`, `"anchor": "${ns}f7"`),
        markdown.replace(`source_bytes: ${size(text)}`, `source_bytes: ${size(text) + 1}`),
        markdown.replace(/^enrich_format_version: \d$/m, "enrich_format_version: 3").replace("---\n", "---\nkind: pptx\n")
      ]) expect(await noteContents(broken, broken.length)).toEqual([])
      if (marked) {
        const unmarked = markdown.replaceAll(/\^mdfy-v3-0-f\d\n\n/g, "")
        expect(await noteContents(unmarked, unmarked.length)).toEqual([])
      }
    })

    test(`${name}: a row past the shown part is left out`, async () => {
      const markdown = note()
      const rows = await noteContents(markdown, markdown.indexOf(`<!--${ns}open-f2-->`))
      expect(rows.map((row) => row.text)).toEqual(["- Один", "- Themes"])
    })
  }
})

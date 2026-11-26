import { createHash } from "node:crypto"
import { describe, expect, test, vi } from "vitest"
import { pptxContents } from "./noteContents.ts"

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
    const [row] = await pptxContents(markdown, markdown.length)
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
    const citations = (await pptxContents(markdown, markdown.length))[0]?.references[0]?.citations ?? []
    expect(citations).toHaveLength(2)
    expect(citations[0]?.line).toEqual(citations[1]?.line)
    expect(citations.map(({ position }) => markdown.slice(position, position + flow.length)))
      .toEqual([flow, action.slice(0, flow.length)])
    expect((citations[1]?.position ?? 0) - (citations[0]?.position ?? 0)).toBeGreaterThan(1000)
  })

  test("an evidence span or its line beyond the display cap leaves the reference as text", async () => {
    const markdown = wire()
    const span = (await pptxContents(markdown, markdown.indexOf(action) + 1))[0]?.references[0]
    const line = (await pptxContents(markdown, markdown.indexOf(action) + action.length))[0]?.references[0]
    expect(span?.literal).toBe(link)
    expect(line).toEqual(span)
    expect(span?.citations).toHaveLength(1)
    expect(span?.citations[0]?.label).toContain(flow)
    expect(await pptxContents(markdown, markdown.indexOf(first) + 2)).toEqual([])
  })

  test("other formats and base PPTX notes keep all content literal", async () => {
    const markdown = wire()
    expect(await pptxContents(markdown.replace("kind: pptx,", "kind: docx,"), markdown.length)).toEqual([])
    expect(await pptxContents(markdown.replace("section_map_version: 4,", "section_map_version: 3,"), markdown.length))
      .toEqual([])
    expect(await pptxContents("---\nkind: pptx\n---\n\n" + source, source.length)).toEqual([])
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
      markdown.replace(JSON.stringify([1, spanStart, spanStart + size(flow)]), "[1,27,39]")
    ]
    for (const variant of variants) expect(await pptxContents(variant, variant.length)).toEqual([])
  })

  test("a fact with the wrong field shape stays literal beside its valid topic", async () => {
    const quantity = `  - **quantity** Flow was 42 L&#47;min&#46; · Amount=42 L&#47;min ${link} <!--${prefix}k1-->`
    const topicBinding = JSON.stringify(binding)
    const markdown = wire(source, topic + "\n" + quantity).replace(topicBinding,
      topicBinding + '\n["guide","k1","quantity",{"statement":[1],"amount":[1]}]')
    expect(await pptxContents(markdown, markdown.length)).toHaveLength(2)
    const wrong = markdown.replace(" · Amount=42 L&#47;min ", " · Date=42 L&#47;min ")
      .replace('"amount":[1]', '"date":[1]')
    expect(await pptxContents(wrong, wrong.length)).toHaveLength(1)
    expect(await pptxContents(wrong.replace(" · Date=42 L&#47;min ", " ").replace(',"date":[1]', ""), wrong.length))
      .toHaveLength(1)
  })

  test("fact values must occur as complete literals in their own bound source", async () => {
    const quantity = `  - **quantity** Flow was 42 L&#47;min&#46; · Amount=42 L&#47;min ${link} <!--${prefix}k1-->`
    const topicBinding = JSON.stringify(binding)
    const valid = wire(source, topic + "\n" + quantity).replace(topicBinding,
      topicBinding + '\n["guide","k1","quantity",{"statement":[1],"amount":[1]}]')
    expect(await pptxContents(valid, valid.length)).toHaveLength(2)
    for (const invalid of [
      valid.replace("Amount=42", "Amount=999"),
      valid.replace("Amount=42 L&#47;min", "Amount=42 L"),
      valid.replace('"amount":[1]', '"amount":[2]')
    ]) {
      expect(await pptxContents(invalid, invalid.length)).toHaveLength(1)
    }
  })

  test("an identity row can repeat the exact value and sources of its indexed credit", async () => {
    const identity = `- **identity** Title=42 L&#47;min trial ${link} <!--${prefix}k1-->`
    const valid = wire(source, identity + "\n" + topic)
      .replace('["guide","b1"', '["credit","title","42 L/min trial",[1]]\n["guide","b1"')
      .replace(JSON.stringify(binding), '["guide","k1","identity",{"title":[1]}]\n' + JSON.stringify(binding))
    expect(await pptxContents(valid, valid.length)).toHaveLength(2)
    const wrong = valid.replace('["credit","title","42 L/min trial",[1]]', '["credit","title","42 L/min trial",[2]]')
    expect(await pptxContents(wrong, wrong.length)).toHaveLength(1)
  })

  test("a same-size edit to the unmarked body disables citations with the old hash and bindings", async () => {
    const markdown = wire()
    const changed = markdown.replace(flow, "43 L/min")
    expect(size(changed)).toBe(size(markdown))
    expect(await pptxContents(changed, changed.length)).toEqual([])
    const otherLine = markdown.replace("<span>literal</span>", "<span>changed</span>")
    expect(size(otherLine)).toBe(size(markdown))
    expect(await pptxContents(otherLine, otherLine.length)).toEqual([])
  })

  test("without a secure hashing API the contents stay literal", async () => {
    vi.stubGlobal("crypto", { subtle: undefined })
    try {
      const markdown = wire()
      expect(await pptxContents(markdown, markdown.length)).toEqual([])
    } finally {
      vi.unstubAllGlobals()
    }
  })
})

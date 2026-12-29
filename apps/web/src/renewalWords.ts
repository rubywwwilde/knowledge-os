// The files an earlier version of the app made and that it would make better now, in words: how many, what the button does and costs, and
// what is left while it runs. The server's group is in apps/server/src/Renewal.ts; its MCP question says the same.

export interface RenewalFacts {
  readonly running: boolean
  readonly files: number
  readonly describedOnly: number
  readonly recordings: number
  readonly pages: number
  readonly notNow: ReadonlyArray<{ readonly part: "pages" | "speech" | "description" | "original"; readonly reason: string; readonly count: number }>
  readonly notRenewed: Readonly<Record<string, number>>
  readonly waiting: "update" | "pipeline" | "other_work" | null
  readonly ended: string | null
}

const whole = new Intl.NumberFormat("en")
const counted = (count: number, one: string, more = `${one}s`) => `${whole.format(count)} ${count === 1 ? one : more}`
const parts = { pages: "text of pictures or pages", speech: "transcript", description: "description", original: "original file" }
const waits = { update: "It waits for the update of the app to end.", pipeline: "It waits for the pipeline.", other_work: "Other work goes first." }

export const renewalWords = (
  facts: RenewalFacts,
  say: (code: string | null) => string
): { readonly first: string; readonly rest: string; readonly button: string | undefined } => {
  const reasons = (counts: Readonly<Record<string, number>>) => Object.entries(counts).map(([code, count]) => `${say(code)} (${whole.format(count)})`).join(", ")
  const held = facts.notNow.reduce((sum, { count }) => sum + count, 0)
  const inTheWay = `What stands in the way: ${facts.notNow.map(({ part, reason, count }) => `${parts[part]}, ${say(reason)} (${whole.format(count)})`).join("; ")}.`
  const kept = Object.values(facts.notRenewed).reduce((sum, count) => sum + count, 0)
  const keptWords = kept === 0 ? [] : [`${counted(kept, "file")} could not be renewed and ${kept === 1 ? "keeps the text it" : "keep the text they"} had: ${reasons(facts.notRenewed)}.`]
  if (facts.running) {
    return {
      first: `Renewing files made by an earlier version of the app: ${facts.files === 0 ? "the last one is being made" : `${whole.format(facts.files)} left`}.`,
      rest: [...(facts.waiting === null ? [] : [waits[facts.waiting]]), ...keptWords].join(" "),
      button: "Stop after this file"
    }
  }
  if (facts.files === 0) {
    return { first: `${counted(held, "file")} ${held === 1 ? "was" : "were"} made by an earlier version of the app and cannot be renewed now without a loss, so the present text stays.`,
      rest: inTheWay, button: undefined }
  }
  const read = facts.files - facts.describedOnly
  const they = facts.files === 1 ? "It is" : "They are"
  const what = facts.describedOnly === 0 ? `${they} read and described again`
    : read === 0 ? `${they} described again from the text that is there`
    : `${whole.format(read)} ${read === 1 ? "is" : "are"} read and described again, and ${whole.format(facts.describedOnly)} only described again`
  return {
    first: `${counted(facts.files, "file")} ${facts.files === 1 ? "was" : "were"} made by an earlier version of the app, which has a better way now.`,
    rest: [
      `${what}, one at a time, after all other work, so new files do not wait. It uses the models and takes time.`,
      ...(facts.recordings === 0 ? [] : [`${counted(facts.recordings, "recording")} ${facts.recordings === 1 ? "is" : "are"} transcribed again, which takes longest.`]),
      ...(read === 0 ? [] : [`A model that reads pictures reads up to 16 pictures or pages of a file again${facts.pages === 0 ? "" : ` (${whole.format(facts.pages)} of these files have text from it)`}.`]),
      `A cloud model bills for ${read === 0 ? "descriptions" : "pictures and descriptions"}; no figure is known before.`,
      "The present text of a file stays until the new one is ready, and for good if the new one fails or would have less.",
      ...(facts.ended === null ? [] : [`The last renewal ended early, after three failures in a row: ${say(facts.ended)}.`]),
      ...keptWords,
      ...(held === 0 ? [] : [`${whole.format(held)} more ${held === 1 ? "file" : "files"} cannot be renewed now without a loss, so the present text stays. ${inTheWay}`])
    ].join(" "),
    button: "Renew these files"
  }
}

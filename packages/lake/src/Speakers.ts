// A recording's transcript does not show who is speaking (SPEC-338). A note that describes a recording says so in its own header
// (`kind: media` and `enrich_format_version`), so the line is decided when the note is read and no stored note changes.
export const speakersWords = "This description was made from a recording's transcript, which does not show who is speaking. " +
  "Who said, promised or must do something may be a guess: listen to check."

export const describesRecording = (markdown: string): boolean => {
  const end = markdown.startsWith("---\n") ? markdown.indexOf("\n---\n", 4) : -1
  if (end < 0) return false
  const header = markdown.slice(4, end)
  return /^kind: media$/m.test(header) && /^enrich_format_version: /m.test(header)
}

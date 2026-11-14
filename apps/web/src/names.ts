// How a name is compared with what a person typed, wherever the app looks a name up: the pickers
// of values, of types and of a new property's name (docs/model.md, "Picker").

// A name as it is compared: in one Unicode form and one case. The same letter can be written two
// ways, "Ё" as one code point or as "Е" with a combining mark. A keyboard types the first, and
// Finder names files the second way (NFD), so a file's name has to be found by either.
export const nameKey = (name: string): string => name.normalize("NFC").toLocaleLowerCase()

// Whether every word typed starts a word of the name: "her fr" finds "Frank Herbert".
export const matchesWords = (name: string, query: string): boolean => {
  const words = nameKey(name).split(/\s+/)
  return nameKey(query).split(/\s+/).filter((word) => word !== "")
    .every((typed) => words.some((word) => word.startsWith(typed)))
}

// Whether the name starts with what was typed.
export const startsWithTyped = (name: string, typed: string): boolean => nameKey(name).startsWith(nameKey(typed))

export const sameName = (a: string, b: string): boolean => nameKey(a.trim()) === nameKey(b.trim())

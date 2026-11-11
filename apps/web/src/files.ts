// How a file's page writes a version's size and modification time (src/objectPage.tsx).

const units = ["kilobyte", "megabyte", "gigabyte", "terabyte"] as const

const whole = new Intl.NumberFormat("en")

// The size to one decimal in the largest unit that keeps it at 1 or more, in powers of 1000 as
// Finder counts: "1.2 MB". Under 1 kB it is the number of bytes.
export const roundSize = (bytes: number): string => {
  if (bytes < 1000) return exactSize(bytes)
  const power = Math.min(Math.floor(Math.log10(bytes) / 3), units.length)
  const unit = units[power - 1]!
  return new Intl.NumberFormat("en", { style: "unit", unit, maximumFractionDigits: 1 }).format(bytes / 1000 ** power)
}

// "1,234,567 bytes".
export const exactSize = (bytes: number): string => `${whole.format(bytes)} ${bytes === 1 ? "byte" : "bytes"}`

const dateTime = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" })

// A version's modification time (UTC, to the second) in the reader's time zone.
export const modifiedTime = (modifiedAt: string): string => {
  const time = new Date(modifiedAt)
  return Number.isNaN(time.getTime()) ? modifiedAt : dateTime.format(time)
}

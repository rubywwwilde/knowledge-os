// Numbers and dates (docs/model.md, "Text, number and date"). Their ID is
// computed from their value, so two devices that create the same number create
// the same object. Their name is their value in the same form as in the ID.

export const numberId = (value: string): string => `number:${value}`
export const dateId = (value: string): string => `date:${value}`

// The shortest exact decimal form of a decimal number written in digits: no
// leading zeros, no trailing zeros after the point, no point without digits
// after it, and no "-0". The number stays a string, so 0.1 stays exactly 0.1.
// Anything else, such as "1e3" or ".5", gives undefined.
export const normalizeNumber = (input: string): string | undefined => {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(input.trim())
  if (match === null) return undefined
  const integer = (match[2] ?? "").replace(/^0+(?=\d)/, "")
  const decimals = (match[3] ?? "").replace(/0+$/, "")
  const digits = decimals === "" ? integer : `${integer}.${decimals}`
  return digits === "0" ? "0" : `${match[1] ?? ""}${digits}`
}

// A calendar day, `YYYY-MM-DD`, that exists in the Gregorian calendar.
export const normalizeDate = (input: string): string | undefined => {
  const trimmed = input.trim()
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(trimmed)
  if (match === null) return undefined
  const year = Number(match[1])
  const month = Number(match[2])
  const day = Number(match[3])
  const leap = year % 4 === 0 && (year % 100 !== 0 || year % 400 === 0)
  const days = [31, leap ? 29 : 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][month - 1]
  return days !== undefined && day >= 1 && day <= days ? trimmed : undefined
}

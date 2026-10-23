// The hybrid logical clock (docs/events.md, "The clock"). Every event carries
// a timestamp from it, and every value an event can change keeps the timestamp
// of its last change, so "the later change wins" whatever order the events
// arrive in.
import { Schema } from "effect"

// The device's time in milliseconds, a counter and the device's ID. Event
// payloads check only this shape, never ranges, so an odd timestamp from
// another device decodes and is still ordered (see `key`).
export const Timestamp = Schema.Struct({ time: Schema.Finite, counter: Schema.Finite, device: Schema.String })
export type Timestamp = typeof Timestamp.Type

// The timestamp of the built-in objects. Every device creates them with it, so
// their creation events are the same everywhere and lose to any real change.
export const zero: Timestamp = { time: 0, counter: 0, device: "" }

// The next timestamp after `last`, given the device's clock reading `now`. It
// never goes backwards: when the clock reads no later than `last`, it keeps
// `last`'s time and raises the counter.
export const tick = (last: Timestamp, now: number, device: string): Timestamp =>
  now > last.time ? { time: now, counter: 0, device } : { time: last.time, counter: last.counter + 1, device }

// Time and counter as fixed-width decimals, then the device ID, so comparing two
// keys as strings compares the timestamps: by time, then counter, then device.
// A number outside 0..2^53, or not a number, is clamped, so every key has the
// same width and the comparison still holds.
const width = String(Number.MAX_SAFE_INTEGER).length
const digits = (n: number) =>
  String(Number.isFinite(n) ? Math.min(Math.max(Math.floor(n), 0), Number.MAX_SAFE_INTEGER) : 0).padStart(width, "0")

export const key = (at: Timestamp): string => `${digits(at.time)}.${digits(at.counter)}.${at.device}`

export const fromKey = (stored: string): Timestamp => ({
  time: Number(stored.slice(0, width)),
  counter: Number(stored.slice(width + 1, 2 * width + 1)),
  device: stored.slice(2 * width + 2)
})

// Whether a change stamped `at` replaces a value last changed at `stored`. Two
// distinct timestamps are never equal, so an equal key is the same change
// arriving twice, and applying it again would change nothing.
export const isLater = (at: string, stored: string): boolean => at > stored

// The later of two timestamps.
export const later = (a: Timestamp, b: Timestamp): Timestamp => (isLater(key(b), key(a)) ? b : a)

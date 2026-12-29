// The keys the worker waits for (`GET /v1/keys`): the provider, why, the jobs that wait, and the place where the key is expected. Never
// a key or any part of it. The place (a file and the name in it, a Keychain entry, a variable's name) is for the owner's own Models page
// alone: it goes into no log line, no health answer and no answer to an agent.
import { Effect, Schema } from "effect"
import { Operation } from "./PipelineResult.ts"

const Name = Schema.String.check(Schema.isPattern(/^[a-z][a-z0-9_]{0,39}$/))
const Text = Schema.String.check(Schema.isPattern(/^[\s\S]{1,4096}$/))
const WaitingKey = Schema.Struct({
  provider: Name,
  // The last three: a key is there and is not taken. The models file changed since the start, so that its rules may be others now; the
  // Keychain does not give it; the provider refused it.
  reason: Schema.Literals(["key_missing", "key_file_unsafe", "models_file_changed", "key_unreadable", "key_refused"]),
  jobs: Schema.Array(Name).check(Schema.isMaxLength(32)),
  place: Schema.Union([
    Schema.Struct({ source: Schema.Literal("file"), path: Text, name: Text }),
    Schema.Struct({ source: Schema.Literal("keychain"), service: Text, account: Text }),
    Schema.Struct({ source: Schema.Literal("env"), name: Text })
  ])
})
export type WaitingKey = typeof WaitingKey.Type
export const WaitingKeysReply = Schema.Struct({ operation: Operation, keys: Schema.Array(WaitingKey).check(Schema.isMaxLength(32)) })

/** Asks the worker; undefined while there is none. */
export type AskWaitingKeys = (operationId: string, signal: AbortSignal) => Promise<ReadonlyArray<WaitingKey>> | undefined

/** The keys waited for now, or undefined when the worker does not answer: then what the check saw at the last start stands. */
export const waitingKeysNow = (ask: AskWaitingKeys | undefined, operationId: string) =>
  Effect.promise(async (signal): Promise<ReadonlyArray<WaitingKey> | undefined> => {
    try {
      return await ask?.(operationId, signal)
    } catch {
      return undefined
    }
  })

/** The state of a job's key now. The check saw it when the pipeline last started; the worker looks again while it waits for one. */
export const keyNow = <State extends string | undefined>(job: string, seen: State, waiting: ReadonlyArray<WaitingKey> | undefined): State | "found" | "missing" | "unsafe" | "waiting" => {
  if (waiting === undefined) return seen
  const row = waiting.find((key) => key.jobs.includes(job))
  if (row !== undefined) return row.reason === "key_missing" ? "missing" : row.reason === "key_file_unsafe" ? "unsafe" : "waiting"
  return seen === "missing" || seen === "unsafe" ? "found" : seen
}

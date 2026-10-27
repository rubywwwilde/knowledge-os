// How an operation is made: a traced function that takes the write permit (Lake.ts), then runs
// its body: read, check, build drafts, commit once. A refused operation commits nothing, because a
// materializer can't refuse an event (docs/events.md); so every check runs before the commit.
import { Effect } from "effect"
import type { Caller } from "../../Caller.ts"
import { Lake, type LakeService } from "../../Lake.ts"

export const operation = <Args extends ReadonlyArray<unknown>, A, E>(
  name: string,
  body: (lake: LakeService, ...args: Args) => Effect.Effect<A, E, Caller>
): (...args: Args) => Effect.Effect<A, E, Lake | Caller> =>
  Effect.fn(name)(function*(...args: Args) {
    const lake = yield* Lake
    return yield* lake.exclusive(Effect.suspend(() => {
      // Its own Read, taken once the operation runs alone, and forgotten after its commit, so its
      // reads after the commit see what it committed.
      const read = lake.makeRead()
      const commit: LakeService["commit"] = (...drafts) => lake.commit(...drafts).pipe(Effect.tap(Effect.sync(read.forget)))
      return body({ read, commit, newId: lake.newId }, ...args)
    }))
  })

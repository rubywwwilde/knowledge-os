// A query: a read of this device's tables (Read.ts) with a name. Its key and the arguments
// identify it, so every subscriber to the same query with the same arguments shares one
// (LakeStore.ts, `live`). The key is the name made unique, so two queries never share by
// accident, even with one name. Queries are total: what isn't there reads as undefined or empty.
import type { Read } from "../Read.ts"

let made = 0

export type Argument = string | number

export interface Query<Args extends ReadonlyArray<Argument>, A> {
  readonly name: string
  readonly key: string
  readonly run: (read: Read, ...args: Args) => A
}

export const query = <Args extends ReadonlyArray<Argument>, A>(
  name: string,
  run: (read: Read, ...args: Args) => A
): Query<Args, A> => ({ name, key: `${name}#${++made}`, run })

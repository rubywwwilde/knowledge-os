// A relation's ID is computed from what it is (docs/model.md, "Relation"), so
// two devices that link the same two objects through the same relation class
// make one relation, and linking a pair again finds the relation it made before.
import { v5 } from "uuid"

// The Knowledge OS namespace for relation IDs. It never changes: every relation
// ID on every device is computed from it.
export const relationNamespace = "7eb49d89-c191-49b5-a692-3b12143a6bbb"

// A UUIDv5 (RFC 9562) of the JSON array [relation class ID, place 0 object ID,
// place 1 object ID].
export const relationId = (relationClassId: string, object0: string, object1: string): string =>
  v5(JSON.stringify([relationClassId, object0, object1]), relationNamespace)

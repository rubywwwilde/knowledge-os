// Saves an inline text field: Enter (`keep`, focus stays in the field) or the person leaving it.
//
// `text` is what was typed since the field last saved, or null when nothing was. Then the text
// refused last time is saved again, if there is one, so leaving a refused field keeps it refused
// and shown. A text equal to the saved one saves nothing and drops the refusal. A refused save
// keeps the text with the refusal's message (src/screen/tables.ts, `refusals`).
//
// A number or a date shown as a value is replaced by the one typed, in its place among the
// values (Values.replace). Its field goes with the old value; after Enter, focus goes to the new
// value's field. A text keeps its object and gets the words typed, exactly, spaces included
// (Texts.set).
//
// A new row saved blank creates nothing and goes away; named, it creates its type or object and
// goes away, its new row taking its place. After Enter, focus goes back to the line that added
// the row, so another is one press away. An object named in a type under `#text` is a text, with
// the format its row names and no words yet.
import { Objects, Texts, Types, Values } from "@knowledge-os/lake/operations"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { Data, Effect } from "effect"
import { currentRefusal, endAll, focus, forgetRefusal, releaseFocus, settle } from "../../screen/editors.ts"
import { keys } from "../../screen/keys.ts"
import type { TextTarget } from "./target.ts"

const tag = "text:save"

export class Save extends Data.TaggedClass(tag)<{
  readonly key: string
  readonly target: TextTarget
  readonly text: string | null
  // What the field shows when nothing is typed: the name it renames, or "" for a new row.
  readonly saved: string
  readonly keep: boolean
}> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: Save) {
    const { key, target } = command
    // Leaving the field: focus isn't meant for it any more, whatever the save does.
    if (!command.keep) yield* releaseFocus(key)
    const text = command.text ?? (yield* currentRefusal(key))?.text ?? null
    const editor = { key, text: text ?? "" }
    if ("rename" in target) {
      if (text === null) return
      if (text === command.saved) return yield* forgetRefusal(key)
      return yield* settle(editor, Objects.rename({ id: target.rename, name: text }), () => Effect.void)
    }
    if ("setText" in target) {
      if (text === null) return
      if (text === command.saved) return yield* forgetRefusal(key)
      return yield* settle(editor, Texts.set({ id: target.setText, text }), () => Effect.void)
    }
    if ("replace" in target) {
      if (text === null) return
      if (text.trim() === command.saved) return yield* forgetRefusal(key)
      const { place, objectId, relationId, kind } = target.replace
      const value = kind === "number" ? { number: text } : { date: text }
      return yield* settle(
        editor,
        Values.replace({ id: objectId, relationId, value }),
        (replaced) => command.keep ? focus(keys.valueName(place, objectId, replaced.relation.id)) : Effect.void
      )
    }
    const line = "newType" in target ? keys.newTypeLine(target.newType.parentId) : keys.newObjectLine(target.newObject)
    const done = Effect.andThen(endAll(key), command.keep ? focus(line) : Effect.void)
    if (text === null || text.trim() === "") return yield* done
    const create = "newType" in target
      ? Types.create({ name: text, supertypeId: target.newType.parentId ?? SystemTypeId.thing })
      : Objects.create({ name: text, typeId: target.newObject, formatId: target.formatId })
    return yield* settle(editor, create, () => done)
  })
}

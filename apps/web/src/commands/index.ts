// The screen commands (docs/architecture.md, "Screen commands"): what a key press or a click asks
// the app to do, as a value, dispatched through the command bus (src/screen/CommandBus.ts). Each
// is a class in its scope's folder with a static `handle`, as in teloi. A handler changes the
// tab's state through the screen service (src/screen/Screen.ts) and the Lake only through its
// operations (@knowledge-os/lake/operations), and catches the refusals it can show: what reaches
// the bus is a bug.
import type { Caller } from "@knowledge-os/lake/Caller"
import type * as LakeStore from "@knowledge-os/lake/LakeStore"
import type { Lake } from "@knowledge-os/lake/operations"
import type { Effect } from "effect"
import type { Screen } from "../screen/Screen.ts"
import * as Library from "./library/index.ts"
import * as Objects from "./object/index.ts"
import * as Properties from "./property/index.ts"
import * as ScreenCommands from "./screen/index.ts"
import * as Text from "./text/index.ts"
import * as Values from "./value/index.ts"

export { Library, Objects, Properties, ScreenCommands, Text, Values }

export type Command =
  | ScreenCommands.OpenPicker
  | ScreenCommands.ClosePicker
  | ScreenCommands.ReleaseFocus
  | ScreenCommands.Unmounted
  | ScreenCommands.DismissAlert
  | Text.Save
  | Text.Cancel
  | Values.Add
  | Values.Remove
  | Properties.RecordExisting
  | Properties.Create
  | Properties.SetType
  | Objects.SetType
  | Objects.NewRow
  | Library.NewType
  | Library.Toggle

// What a handler can use.
export type CommandServices = Lake | LakeStore.LakeStore | Caller | Screen

// Every command with its handler.
export const handle = (command: Command): Effect.Effect<void, never, CommandServices> => {
  switch (command._tag) {
    case "screen:openPicker":
      return ScreenCommands.OpenPicker.handle(command)
    case "screen:closePicker":
      return ScreenCommands.ClosePicker.handle(command)
    case "screen:releaseFocus":
      return ScreenCommands.ReleaseFocus.handle(command)
    case "screen:unmounted":
      return ScreenCommands.Unmounted.handle(command)
    case "screen:dismissAlert":
      return ScreenCommands.DismissAlert.handle(command)
    case "text:save":
      return Text.Save.handle(command)
    case "text:cancel":
      return Text.Cancel.handle(command)
    case "value:add":
      return Values.Add.handle(command)
    case "value:remove":
      return Values.Remove.handle(command)
    case "property:record":
      return Properties.RecordExisting.handle(command)
    case "property:create":
      return Properties.Create.handle(command)
    case "property:setType":
      return Properties.SetType.handle(command)
    case "object:setType":
      return Objects.SetType.handle(command)
    case "object:newRow":
      return Objects.NewRow.handle(command)
    case "library:newType":
      return Library.NewType.handle(command)
    case "library:toggle":
      return Library.Toggle.handle(command)
  }
}

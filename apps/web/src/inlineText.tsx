// Inline editing (docs/model.md): a value is edited where it is shown, by clicking it, with
// no Rename button, edit mode or dialog. Every inline text field in the app is this component,
// so the rules below are decided here once.
//
// - The field shows the saved value until you type; what you type is a draft.
// - Enter or leaving the field saves the draft. Nothing saves while you type: every save
//   commits an event, and a half-typed name can be another item's name.
// - Escape puts the saved value back.
// - A draft equal to the saved value saves nothing.
// - A refused save keeps the draft and shows the server's message until the next save or
//   Escape puts the saved value back, so nothing typed is lost.
// - Enter keeps you in the field, even when the save moves its row (a renamed type sorts anew):
//   the render guard gives focus back (src/lake/updates.ts).
//
// What is typed stays in the field until it saves: the save hands it to the screen command
// text:save (src/commands/text/), which renames or creates, or keeps the refused text with its
// message in the tab's state, so a reload keeps it. A field that leaves the page with something
// typed saves it, as leaving it would.
//
// The state (`createInlineText`) is apart from the markup (`InlineText`), so a page decides
// where the field and its message sit, and what saving means: renaming a type, creating one.
import { createSignal, createUniqueId, type JSX, Show } from "solid-js"
import type { Command } from "./commands/index.ts"
import { Cancel, Save, type TextTarget } from "./commands/text/index.ts"
import { dispatch } from "./screen/CommandBus.ts"
import { screenElement } from "./screen/element.ts"
import { onKey } from "./screen/KeyEventBus.ts"
import { refusalOf } from "./screen/tab.ts"
import { typedMark } from "./screen/typed.ts"

export interface InlineTextOptions {
  // The field's key in the tab's state (src/screen/keys.ts).
  readonly key: string
  readonly saved: () => string
  // What saving means.
  readonly target: TextTarget
  // Leaving the field saves it at once, unless the page puts the save off: `leave` gets the
  // save and the text it would save, and runs it when it chooses (the Library waits for a press
  // to end before a blank row goes away).
  readonly leave?: (save: () => void, text: string) => void
  // A field of several lines (`InlineTextArea`): Enter starts a new line, so only leaving the
  // field saves it.
  readonly multiline?: boolean
}

export type InlineTextField = ReturnType<typeof createInlineText>

export const createInlineText = (options: InlineTextOptions) => {
  // The message's element ID, so the field can point to it for screen readers.
  const errorId = createUniqueId()
  // What was typed since the field last saved, or null.
  const [typed, setTyped] = createSignal<string | null>(null)
  const refusal = () => refusalOf(options.key)
  const value = (): string => typed() ?? refusal()?.text ?? options.saved()
  const error = (): string | null => refusal()?.message ?? null
  // Whether the field shows a text that a save would still have to take, a refused one too. Its element says so to the page
  // that is about to be left (src/screen/typed.ts). Spaces count in a text's words, not in a name or a value (`Save`).
  const draft = (): "" | undefined =>
    "setText" in options.target ? (value() === options.saved() ? undefined : "") : typedMark(value(), options.saved())

  const save = (keep: boolean) =>
    new Save({ key: options.key, target: options.target, text: typed(), saved: options.saved(), keep })
  // The command takes the typed text: saved, the field shows the saved value; refused, the tab's
  // state holds the text. Only if the command didn't run to its end (a bug) does the field keep it.
  // It lets go first, so a field the command removes has nothing left to save as it goes.
  const run = (command: Command) => {
    const text = typed()
    setTyped(null)
    if (!dispatch(command)) setTyped(text)
  }

  const element = screenElement(options.key, {
    onUnmount: () => typed() === null ? undefined : save(false)
  })

  const onInput = (event: InputEvent & { currentTarget: HTMLInputElement | HTMLTextAreaElement }) => {
    setTyped(event.currentTarget.value)
  }

  const cancel = () => new Cancel({ key: options.key, target: options.target })
  const onKeyDown = (event: KeyboardEvent & { currentTarget: HTMLInputElement | HTMLTextAreaElement }) => {
    const input = event.currentTarget
    const handled = onKey(event, options.multiline === true ? { Escape: cancel } : { Enter: () => save(true), Escape: cancel }, run)
    // Escape also leaves the field, which shows the saved value again, on a page that takes no more changes too.
    if (handled && event.key === "Escape") {
      setTyped(null)
      if (input.isConnected) input.blur()
    }
  }

  const onBlur = () => {
    if (element.ignoring()) return
    const go = () => run(save(false))
    if (options.leave === undefined) go()
    else options.leave(go, typed() ?? refusal()?.text ?? "")
  }

  return { value, error, errorId, draft, ref: element.ref, onInput, onKeyDown, onBlur }
}

// The field. `class` styles it for its place: a table cell, a page title. Its message is a
// separate element (below), so a page can put the field in a heading and the message under it.
export function InlineText(props: {
  readonly field: InlineTextField
  readonly label: string
  readonly class: string
  readonly placeholder?: string | undefined
  readonly ref?: (element: HTMLInputElement) => void
}): JSX.Element {
  return (
    <input
      ref={(element) => {
        props.field.ref(element)
        props.ref?.(element)
      }}
      aria-label={props.label}
      title={props.field.value()}
      placeholder={props.placeholder}
      value={props.field.value()}
      aria-invalid={props.field.error() !== null}
      aria-describedby={props.field.error() !== null ? props.field.errorId : undefined}
      data-typed={props.field.draft()}
      onInput={props.field.onInput}
      onKeyDown={props.field.onKeyDown}
      onBlur={props.field.onBlur}
      class={`kos-inline ${props.class}`}
    />
  )
}

// The field for a text of several lines, such as a note's words on its page. It grows with its
// text; Enter starts a new line, and leaving the field saves it (`multiline` in the options).
export function InlineTextArea(props: {
  readonly field: InlineTextField
  readonly label: string
  readonly class: string
  readonly placeholder?: string | undefined
}): JSX.Element {
  return (
    <textarea
      ref={props.field.ref}
      aria-label={props.label}
      placeholder={props.placeholder}
      value={props.field.value()}
      aria-invalid={props.field.error() !== null}
      aria-describedby={props.field.error() !== null ? props.field.errorId : undefined}
      data-typed={props.field.draft()}
      onInput={props.field.onInput}
      onKeyDown={props.field.onKeyDown}
      onBlur={props.field.onBlur}
      class={`kos-inline ${props.class}`}
    />
  )
}

// The refusal's message while there is one.
export function InlineTextError(props: { readonly field: InlineTextField }): JSX.Element {
  return (
    <Show when={props.field.error()}>
      {(message) => (
        <p id={props.field.errorId} role="alert" class="kos-error kos-inline-error">
          {message()}
        </p>
      )}
    </Show>
  )
}

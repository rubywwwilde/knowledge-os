// The picker (docs/model.md): a field where you type, and below it what you can do with the text,
// such as an existing object to pick or a new one to create. The page decides the choices; the
// picker decides how they are chosen, the same way everywhere: a value, a new property's name
// and a property's type.
//
// - The choices follow the text as you type. Up and Down move between them, Enter takes the
//   marked one, and a click takes any.
// - The marked choice starts on the one whose label is the text, ignoring case, or else on the
//   current one, or else on the first fallback, such as "Create", or else on the first. So Enter
//   never takes a mere look-alike while there is a fallback.
// - A refused choice keeps the text and shows the refusal's message until the text changes.
// - Escape, or leaving the field, closes the picker. A choice that worked closes it too, unless
//   its command keeps it open, as a value's does so you can add the next one (docs/model.md,
//   "Inline editing"): then the picker starts afresh, empty. Enter with nothing typed and no
//   choice listed closes it, as Escape does.
//
// Whether the picker is open, and a refusal with its text, are the tab's state, under the
// picker's key (src/screen/), so a reload keeps them. A choice is the screen command it
// dispatches (src/commands/), which closes the picker or keeps the refusal. What is typed, and
// the choice Up and Down moved to, stay in the picker: they change with every key and matter to
// no one else (docs/architecture.md, "Typing").
//
// It has two looks. The well is a sunken track with the text on its top line, as a value is
// added. The line is plain, as a row of the sheet, and the choices sit in a sunken box under
// it that starts where the text does: a new property's row and a property's type use it.
import { createMemo, createSignal, createUniqueId, For, type JSX, Show, untrack } from "solid-js"
import type { Command } from "./commands/index.ts"
import { ClosePicker } from "./commands/screen/index.ts"
import { dispatch } from "./screen/CommandBus.ts"
import type { Editor } from "./screen/editors.ts"
import { screenElement } from "./screen/element.ts"
import { onKey } from "./screen/KeyEventBus.ts"
import { pickerOpen, refusalOf } from "./screen/tab.ts"

export type { Editor } from "./screen/editors.ts"

export interface Choice {
  // Unique among the choices shown together.
  readonly key: string
  readonly label: string
  // Drawn in place of the label, such as a type as its tag. The label is still what the text
  // is matched against. Like `detail`, a function, so it is drawn only when the option is.
  readonly display?: (() => JSX.Element) | undefined
  // Drawn before the label, such as what a property holds.
  readonly icon?: (() => JSX.Element) | undefined
  // Drawn after the label, at the option's right end, such as the object's type as a tag.
  readonly detail?: (() => JSX.Element) | undefined
  // What the picker changes holds now, such as a property's type: marked when no choice's
  // label is the text.
  readonly current?: boolean | undefined
  // Marked when no choice's label is the text and none is current.
  readonly fallback?: boolean | undefined
  // What taking it does.
  readonly command: Command
}

export function Picker(props: {
  // The picker's key in the tab's state (src/screen/keys.ts).
  readonly editor: string
  readonly label: string
  readonly placeholder: string
  // Called with the text trimmed ("" only when `openEmpty` is set), and the picker as the editor
  // its choices' commands come from.
  readonly choices: (text: string, editor: Editor) => ReadonlyArray<Choice>
  readonly look?: "well" | "line" | undefined
  // Lists the choices before anything is typed, such as every type.
  readonly openEmpty?: boolean | undefined
  // In the line look, drawn before the text, as a property's icon is before its name.
  readonly lead?: JSX.Element | undefined
}): JSX.Element {
  const id = createUniqueId()
  const element = screenElement(props.editor)
  const refusal = () => refusalOf(props.editor)
  // A picker opened again after a reload starts with the text it refused.
  const [text, setText] = createSignal(untrack(refusal)?.text ?? "")
  const error = () => {
    const refused = refusal()
    return refused !== undefined && refused.text === text() ? refused.message : null
  }
  // The key of the choice Up and Down moved to, or null for the default one. A key, so the mark
  // stays on its choice when a change from elsewhere reorders the list.
  const [moved, setMoved] = createSignal<string | null>(null)

  const choices = createMemo(() => {
    const query = text().trim()
    return query === "" && props.openEmpty !== true ? [] : props.choices(query, { key: props.editor, text: text() })
  })
  const marked = () => {
    const list = choices()
    const chosen = list.findIndex((choice) => choice.key === moved())
    if (chosen >= 0) return chosen
    const first = (found: number, next: () => number) => found >= 0 ? found : next()
    return first(
      list.findIndex((choice) => choice.label.toLocaleLowerCase() === text().trim().toLocaleLowerCase()),
      () =>
        first(
          list.findIndex((choice) => choice.current === true),
          () => first(list.findIndex((choice) => choice.fallback === true), () => list.length > 0 ? 0 : -1)
        )
    )
  }

  // Up and Down move the mark, round the list.
  const move = (step: 1 | -1) => {
    const list = choices()
    if (list.length === 0) return undefined
    const from = marked() < 0 ? (step === 1 ? -1 : 0) : marked()
    setMoved(list[(from + step + list.length) % list.length]!.key)
    return undefined
  }

  // Takes a choice. If it worked and the picker is still open, the next choice starts from
  // nothing.
  const take = (command: Command) => {
    dispatch(command)
    if (pickerOpen(props.editor) && refusal() === undefined) {
      setText("")
      setMoved(null)
    }
  }

  const onKeyDown = (event: KeyboardEvent) =>
    onKey(event, {
      ArrowDown: () => move(1),
      ArrowUp: () => move(-1),
      Enter: () =>
        choices()[marked()]?.command ??
          (text().trim() === "" ? new ClosePicker({ key: props.editor, refocus: true }) : undefined),
      Escape: () => new ClosePicker({ key: props.editor, refocus: true })
    }, take)

  const optionId = (index: number) => `${id}-${index}`
  const line = () => props.look === "line"
  const field = (
    <input
      ref={element.ref}
      role="combobox"
      aria-label={props.label}
      aria-expanded={choices().length > 0}
      aria-controls={`${id}-list`}
      aria-activedescendant={marked() >= 0 ? optionId(marked()) : undefined}
      aria-invalid={error() !== null}
      placeholder={props.placeholder}
      value={text()}
      class={line() ? "kos-track-input kos-picker-line-input" : "kos-track-input kos-picker-input"}
      onInput={(event) => {
        setText(event.currentTarget.value)
        setMoved(null)
      }}
      onKeyDown={onKeyDown}
      onBlur={() => {
        if (!element.ignoring()) dispatch(new ClosePicker({ key: props.editor, refocus: false }))
      }}
    />
  )
  const list = (
    <Show when={choices().length > 0}>
      <ul role="listbox" id={`${id}-list`} aria-label={props.label} class="kos-options">
        <For each={choices()}>
          {(choice, index) => (
            <li
              role="option"
              id={optionId(index())}
              aria-selected={index() === marked()}
              class="kos-option"
              classList={{ "kos-on": index() === marked() }}
              // On mousedown, before the field loses focus and closes the picker.
              onMouseDown={(event) => {
                event.preventDefault()
                take(choice.command)
              }}
            >
              <Show when={choice.icon}>{(icon) => icon()()}</Show>
              <Show when={choice.display} fallback={<span class="kos-truncate">{choice.label}</span>}>
                {(display) => display()()}
              </Show>
              <Show when={choice.detail}>{(detail) => <span class="kos-option-type">{detail()()}</span>}</Show>
            </li>
          )}
        </For>
      </ul>
    </Show>
  )
  const message = (
    <Show when={error()}>
      {(refusal) => <p role="alert" class="kos-error kos-inline-error">{refusal()}</p>}
    </Show>
  )
  return (
    <Show
      when={line()}
      fallback={
        <div class="kos-track kos-picker">
          {field}
          {list}
          {message}
        </div>
      }
    >
      <div class="kos-picker-line">
        <Show when={props.lead}>{(lead) => <span class="kos-picker-lead">{lead()}</span>}</Show>
        {field}
        <Show when={choices().length > 0}>
          <div class="kos-track kos-picker-list">{list}</div>
        </Show>
        {message}
      </div>
    </Show>
  )
}

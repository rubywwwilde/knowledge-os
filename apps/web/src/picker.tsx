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
// - A refused choice keeps the text and shows the refusal's message.
// - Escape, leaving the field, or a choice that worked closes the picker.
//
// It has two looks. The well is a sunken track with the text on its top line, as a value is
// added. The line is plain, as a row of the sheet, and the choices sit in a sunken box under
// it that starts where the text does: a new property's row and a property's type use it.
import { createMemo, createSignal, createUniqueId, For, type JSX, onMount, Show } from "solid-js"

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
  // Resolves to the refusal's message, or to undefined once done.
  readonly take: () => Promise<string | undefined>
}

export function Picker(props: {
  readonly label: string
  readonly placeholder: string
  // Called with the text trimmed; with "" only when `openEmpty` is set.
  readonly choices: (text: string) => ReadonlyArray<Choice>
  readonly close: () => void
  readonly look?: "well" | "line" | undefined
  // Lists the choices before anything is typed, such as every type.
  readonly openEmpty?: boolean | undefined
  // In the line look, drawn before the text, as a property's icon is before its name.
  readonly lead?: JSX.Element | undefined
}): JSX.Element {
  const id = createUniqueId()
  let input: HTMLInputElement | undefined
  const [text, setText] = createSignal("")
  const [error, setError] = createSignal<string | null>(null)
  const [pending, setPending] = createSignal(false)
  // The choice Up and Down moved to, or null for the default one.
  const [moved, setMoved] = createSignal<number | null>(null)
  // The picker closes once: taking the field away on Escape can blur it, which closes it too.
  let closed = false
  const close = () => {
    if (closed) return
    closed = true
    props.close()
  }

  const choices = createMemo(() => text().trim() === "" && props.openEmpty !== true ? [] : props.choices(text().trim()))
  const marked = () => {
    const list = choices()
    const chosen = moved()
    if (chosen !== null && chosen < list.length) return chosen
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

  const take = async (choice: Choice | undefined) => {
    if (choice === undefined || pending()) return
    setPending(true)
    try {
      const refusal = await choice.take()
      if (refusal === undefined) close()
      else setError(refusal)
    } finally {
      setPending(false)
    }
  }

  const onKeyDown = (event: KeyboardEvent) => {
    const count = choices().length
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault()
      if (count === 0) return
      const from = marked() < 0 ? (event.key === "ArrowDown" ? -1 : 0) : marked()
      setMoved((from + (event.key === "ArrowDown" ? 1 : count - 1)) % count)
    } else if (event.key === "Enter") {
      event.preventDefault()
      void take(choices()[marked()])
    } else if (event.key === "Escape") {
      event.preventDefault()
      if (!pending()) close()
    }
  }

  onMount(() => input?.focus())

  const optionId = (index: number) => `${id}-${index}`
  const line = () => props.look === "line"
  const field = (
    <input
      ref={input}
      role="combobox"
      aria-label={props.label}
      aria-expanded={choices().length > 0}
      aria-controls={`${id}-list`}
      aria-activedescendant={marked() >= 0 ? optionId(marked()) : undefined}
      aria-invalid={error() !== null}
      placeholder={props.placeholder}
      value={text()}
      readOnly={pending()}
      class={line() ? "kos-track-input kos-picker-line-input" : "kos-track-input kos-picker-input"}
      onInput={(event) => {
        setText(event.currentTarget.value)
        setMoved(null)
        setError(null)
      }}
      onKeyDown={onKeyDown}
      onBlur={() => {
        if (!pending()) close()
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
                void take(choice)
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

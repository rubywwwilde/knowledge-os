// The picker (docs/model.md): a field where you type, and below it what you can do with the text,
// such as an existing object to pick or a new one to create. The page decides the choices; the
// picker decides how they are chosen, the same way everywhere.
//
// - The choices follow the text as you type. Up and Down move between them, Enter takes the
//   marked one, and a click takes any.
// - The marked choice starts on the one whose label is the text, ignoring case, or else on the
//   first fallback, such as "Create". So Enter never takes a mere look-alike.
// - A refused choice keeps the text and shows the refusal's message.
// - Escape, leaving the field, or a choice that worked closes the picker.
import { createMemo, createSignal, createUniqueId, For, type JSX, onMount, Show } from "solid-js"

export interface Choice {
  // Unique among the choices shown together.
  readonly key: string
  readonly label: string
  // Drawn after the label, at the option's right end, such as the object's type as a tag. A
  // function, so it is drawn only when the option is.
  readonly detail?: (() => JSX.Element) | undefined
  // Marked when no choice's label is the text.
  readonly fallback?: boolean | undefined
  // Resolves to the refusal's message, or to undefined once done.
  readonly take: () => Promise<string | undefined>
}

export function Picker(props: {
  readonly label: string
  readonly placeholder: string
  readonly choices: (text: string) => ReadonlyArray<Choice>
  readonly close: () => void
}): JSX.Element {
  const id = createUniqueId()
  let input: HTMLInputElement | undefined
  const [text, setText] = createSignal("")
  const [error, setError] = createSignal<string | null>(null)
  const [pending, setPending] = createSignal(false)
  // The choice Up and Down moved to, or null for the default one.
  const [moved, setMoved] = createSignal<number | null>(null)

  const choices = createMemo(() => text().trim() === "" ? [] : props.choices(text().trim()))
  const marked = () => {
    const list = choices()
    const chosen = moved()
    if (chosen !== null && chosen < list.length) return chosen
    const exact = list.findIndex((choice) => choice.label.toLocaleLowerCase() === text().trim().toLocaleLowerCase())
    return exact >= 0 ? exact : list.findIndex((choice) => choice.fallback === true)
  }

  const take = async (choice: Choice | undefined) => {
    if (choice === undefined || pending()) return
    setPending(true)
    try {
      const refusal = await choice.take()
      if (refusal === undefined) props.close()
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
      if (!pending()) props.close()
    }
  }

  onMount(() => input?.focus())

  const optionId = (index: number) => `${id}-${index}`
  return (
    <div class="kos-track kos-picker">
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
        class="kos-track-input kos-picker-input"
        onInput={(event) => {
          setText(event.currentTarget.value)
          setMoved(null)
          setError(null)
        }}
        onKeyDown={onKeyDown}
        onBlur={() => {
          if (!pending()) props.close()
        }}
      />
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
                <span class="kos-truncate">{choice.label}</span>
                <Show when={choice.detail}>{(detail) => <span class="kos-option-type">{detail()()}</span>}</Show>
              </li>
            )}
          </For>
        </ul>
      </Show>
      <Show when={error()}>
        {(message) => <p role="alert" class="kos-error kos-inline-error">{message()}</p>}
      </Show>
    </div>
  )
}

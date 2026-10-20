// Inline editing (docs/glossary.md): a value is edited where it is shown, by clicking it, with
// no Rename button, edit mode or dialog. Every inline text field in the app is this component,
// so the rules below are decided here once.
//
// - The field shows the saved value until you type; what you type is a draft.
// - Enter or leaving the field saves the draft. Nothing saves while you type: every save
//   writes a change-log row, and a half-typed name can be another item's name.
// - Escape puts the saved value back.
// - A draft equal to the saved value saves nothing.
// - A refused save keeps the draft and shows the server's message until the draft is fixed
//   or Escape puts the saved value back, so nothing typed is lost.
//
// The state (`createInlineText`) is apart from the markup (`InlineText`), so a page decides
// where the field and its message sit, and what saving means: renaming a type, creating one.
import { createSignal, createUniqueId, type JSX, Show } from "solid-js"

export interface InlineTextOptions {
  readonly saved: () => string
  // Saves the text and resolves to the refusal's message, or to undefined once saved and
  // reloaded, so that `saved` already returns the new value.
  readonly save: (text: string) => Promise<string | undefined>
  // Called when the field has nothing left to hold: after a save, after leaving it with no
  // draft or a draft equal to the saved value, and after Escape. A new item's row uses it to go away.
  readonly onDone?: () => void
}

export type InlineTextField = ReturnType<typeof createInlineText>

export const createInlineText = (options: InlineTextOptions) => {
  // The message's element ID, so the field can point to it for screen readers.
  const errorId = createUniqueId()
  // null while the field shows the saved value.
  const [draft, setDraft] = createSignal<string | null>(null)
  const [error, setError] = createSignal<string | null>(null)
  // While a save runs the field is read-only and ignores another save, so nothing typed
  // meanwhile is lost and a slow save can't be sent twice.
  const [pending, setPending] = createSignal(false)

  const value = (): string => draft() ?? options.saved()

  const settle = () => {
    setDraft(null)
    setError(null)
    options.onDone?.()
  }

  const save = async () => {
    if (pending()) return
    const text = draft()
    if (text === null || text === options.saved()) {
      settle()
      return
    }
    setPending(true)
    try {
      const refusal = await options.save(text)
      if (refusal === undefined) settle()
      else setError(refusal)
    } finally {
      setPending(false)
    }
  }

  const onInput = (event: InputEvent & { currentTarget: HTMLInputElement }) => {
    setDraft(event.currentTarget.value)
  }

  const onKeyDown = (event: KeyboardEvent & { currentTarget: HTMLInputElement }) => {
    if (event.key === "Enter") {
      event.preventDefault()
      // Enter keeps you in the field. A save can move the field's row (a renamed type sorts
      // anew), and moving an element takes focus away, so focus comes back unless the field
      // has gone (a new item's row) or focus went somewhere on purpose.
      const input = event.currentTarget
      void save().then(() => {
        if (input.isConnected && document.activeElement === document.body) input.focus()
      })
    } else if (event.key === "Escape") {
      event.preventDefault()
      // A save already sent decides what the field shows.
      if (pending()) return
      const input = event.currentTarget
      settle()
      input.blur()
    }
  }

  return { value, error, errorId, pending, onInput, onKeyDown, onBlur: () => void save() }
}

// The field. `class` styles it for its place: a table cell, a page title. Its message is a
// separate element (below), so a page can put the field in a heading and the message under it.
export function InlineText(props: {
  readonly field: InlineTextField
  readonly label: string
  readonly class: string
  readonly placeholder?: string
  readonly ref?: (element: HTMLInputElement) => void
}): JSX.Element {
  return (
    <input
      ref={props.ref}
      aria-label={props.label}
      title={props.field.value()}
      placeholder={props.placeholder}
      value={props.field.value()}
      readOnly={props.field.pending()}
      aria-invalid={props.field.error() !== null}
      aria-describedby={props.field.error() !== null ? props.field.errorId : undefined}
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

// A new property, as a row in creation (docs/model.md, "Inline editing"): "+ Add property" puts it on
// the page at once, with the cursor in its name, in the column where a field's name goes. Once
// the name has text, the rest of the row opens into the chooser: a search at the top, what the
// field can hold below it, and a footer that says what finishing makes.
//
// - Typing a name suggests the properties that exist, so a second book's Author is the same
//   Author. They show at the top of the chooser while the name has focus. Enter takes a suggestion
//   whose name is the text; Up and Down move to any other.
// - Tab, or Enter when no suggestion matches, moves to the chooser's search. Typing there filters
//   the list; Up, Down and Enter pick, and so does a click. Shift+Tab goes back to the name.
// - Object turns the chooser into a search for the type its values have, such as #people. Enter
//   takes the first type that matches; a new type is made only by moving to "New type", clicking
//   it, or pressing Enter when no type matches. Backspace in the empty search goes back.
// - Date and Number create the field at once.
// - The footer says what finishing makes now. "Create property", Enter (except on Object, which
//   opens the type search) and leaving the row all make it, except that leaving never makes a
//   new type. With no name, leaving creates nothing. Escape, or "Cancel", takes the row away.
import { Binary, Calendar, ChevronRight, CornerDownLeft, Link2, type LucideProps, Plus, Search } from "lucide-solid"
import { createMemo, createSignal, createUniqueId, For, type JSX, onMount, Show } from "solid-js"
import { Dynamic } from "solid-js/web"
import { addField, createField, createTopType, matchesWords, properties, type ValueKind, valueKindOf } from "./objects.ts"
import { type Type, types } from "./schema.ts"
import { TypeTile } from "./typeMarks.tsx"

const MAX_MATCHES = 8

export const kindName: Record<ValueKind, string> = { objects: "objects", numbers: "numbers", dates: "dates" }

// The order Ruby set: Object, Date, Number. Text comes with text values.
const kinds: ReadonlyArray<{ readonly kind: ValueKind; readonly label: string }> = [
  { kind: "objects", label: "Object" },
  { kind: "dates", label: "Date" },
  { kind: "numbers", label: "Number" }
]

// The icon that says what a field holds: objects, numbers or dates. A table's header uses it too.
export const kindIcon: Record<ValueKind, (props: LucideProps) => JSX.Element> = {
  objects: Link2,
  numbers: Binary,
  dates: Calendar
}

// The icon beside a field's name.
export function KindIcon(props: { readonly kind: ValueKind }): JSX.Element {
  return <Dynamic component={kindIcon[props.kind]} size={16} aria-hidden="true" />
}

// What finishing the row makes: a field that exists, or a new one holding a kind of value, with
// the type of its objects, or the name of a type to create first.
type Plan =
  | { readonly existing: { readonly id: string; readonly name: string } }
  | { readonly kind: ValueKind; readonly type?: Type | { readonly newName: string } | undefined }

interface Option {
  readonly key: string
  readonly label: string
  readonly icon: () => JSX.Element
  readonly plan: Plan
  // Object, in the first list, opens the type search instead of creating.
  readonly opens?: boolean | undefined
}

const same = (a: string, b: string) => a.trim().toLocaleLowerCase() === b.trim().toLocaleLowerCase()

// Focus moves to the new field's "Add a value" once the Lake has drawn it, so the next thing to
// type is its first value. Where there is none, as on a type's Settings tab, focus stays where
// the picker left it.
const focusAddValue = (fieldName: string) => {
  let tries = 20
  const look = () => {
    const buttons = document.querySelectorAll<HTMLButtonElement>(`button[aria-label="${CSS.escape(`Add a value to ${fieldName}`)}"]`)
    const button = buttons[buttons.length - 1]
    if (button !== undefined) button.focus()
    else if (--tries > 0) requestAnimationFrame(look)
  }
  requestAnimationFrame(look)
}

function NewField(props: { readonly targetId: string; readonly targetName: string; readonly close: () => void }): JSX.Element {
  const id = createUniqueId()
  let row: HTMLDivElement | undefined
  let nameInput: HTMLInputElement | undefined
  let box: HTMLInputElement | undefined
  const [name, setName] = createSignal("")
  const [step, setStep] = createSignal<"kind" | "type">("kind")
  const [query, setQuery] = createSignal("")
  // The suggestion or option Up and Down moved to, or null for the default one.
  const [nameMoved, setNameMoved] = createSignal<number | null>(null)
  const [moved, setMoved] = createSignal<number | null>(null)
  const [pending, setPending] = createSignal(false)
  const [error, setError] = createSignal<string | null>(null)
  // Which of the two text fields has focus now, and which had it last. The suggestions and the
  // `Tab` key show only while the name has focus; the plan follows the one that had it last, so
  // it holds while a click on the footer is under way.
  const [focused, setFocused] = createSignal<"name" | "box" | null>(null)
  const [last, setLast] = createSignal<"name" | "box">("name")
  // The chooser opens once the name has text; before that there is nothing to choose for.
  const revealed = () => name().trim() !== ""
  // Set once the row goes, so the focus it loses on the way doesn't create the field.
  let closed = false
  const closeRow = () => {
    closed = true
    props.close()
  }

  // The property whose name is the text first, then those whose name starts with it, then the
  // rest; shorter names first within each, so "Au" offers Author before Author of.
  const suggestions = createMemo(() => {
    const text = name().trim()
    if (text === "") return []
    const rank = (each: string) => same(each, text) ? 0 : each.toLocaleLowerCase().startsWith(text.toLocaleLowerCase()) ? 1 : 2
    return properties()
      .filter((property) => matchesWords(property.name, text))
      .sort((a, b) => rank(a.name) - rank(b.name) || a.name.length - b.name.length || a.name.localeCompare(b.name))
      .slice(0, MAX_MATCHES)
  })
  const markedSuggestion = () => {
    const chosen = nameMoved()
    if (chosen !== null && chosen < suggestions().length) return chosen
    return suggestions().findIndex((property) => same(property.name, name()))
  }

  const options = createMemo((): ReadonlyArray<Option> => {
    const text = query().trim()
    if (step() === "kind") {
      return kinds
        .filter((each) => each.label.toLocaleLowerCase().startsWith(text.toLocaleLowerCase()))
        .map((each) => ({
          key: each.kind,
          label: each.label,
          icon: () => <KindIcon kind={each.kind} />,
          plan: { kind: each.kind },
          opens: each.kind === "objects"
        }))
    }
    const typeName = text.replace(/^#/, "").trim()
    // A type whose name is the text comes first, then the others that match.
    const matching = types().filter((type) => typeName === "" || matchesWords(type.name, typeName))
    const found = [
      ...matching.filter((type) => same(type.name, typeName)),
      ...matching.filter((type) => !same(type.name, typeName))
    ].slice(0, MAX_MATCHES)
    const typeOptions = found.map((type): Option => ({
      key: type.id,
      label: `#${type.name}`,
      icon: () => <TypeTile type={type} size="xs" />,
      plan: { kind: "objects", type }
    }))
    if (typeName === "") {
      return [{ key: "any", label: "Any object", icon: () => <Link2 size={16} aria-hidden="true" />, plan: { kind: "objects" } }, ...typeOptions]
    }
    const exact = found.some((type) => same(type.name, typeName))
    return exact ? typeOptions : [
      ...typeOptions,
      { key: "new", label: `New type #${typeName}`, icon: () => <Plus size={16} aria-hidden="true" />, plan: { kind: "objects", type: { newName: typeName } } }
    ]
  })
  // The default is the first option: in the type search, the type whose name is the text, or
  // else the first that matches, or "New type" when nothing does. So "pe" and Enter takes
  // #people rather than making #pe; a stray type is harder to make than a wrong pick is to fix.
  const marked = () => {
    const list = options()
    const chosen = moved()
    if (chosen !== null && chosen < list.length) return chosen
    return list.length > 0 ? 0 : -1
  }

  // What finishing makes now: the suggestion marked while the name had focus, or else the
  // option marked in the chooser, or else a field for objects of any type.
  const planned = () => last() === "name" ? suggestions()[markedSuggestion()] : undefined
  const plan = (): Plan => {
    const suggestion = planned()
    if (suggestion !== undefined) return { existing: suggestion }
    return options()[marked()]?.plan ?? { kind: "objects" }
  }
  const shownKind = (): ValueKind => {
    const now = plan()
    return "existing" in now ? valueKindOf(now.existing.id) : now.kind
  }
  // Whether Enter, where focus is, does what "Create property" does.
  const enterFinishes = () => {
    if (last() === "name") return markedSuggestion() >= 0
    return options()[marked()]?.opens !== true
  }

  const done = async (work: () => Promise<string | undefined>, fieldName: string) => {
    if (pending()) return
    setPending(true)
    try {
      const refusal = await work()
      if (refusal !== undefined) {
        setError(refusal)
        return
      }
      closeRow()
      focusAddValue(fieldName)
    } finally {
      setPending(false)
    }
  }

  const finish = (what: Plan) => {
    if ("existing" in what) {
      void done(() => addField(props.targetId, what.existing.id), what.existing.name)
      return
    }
    const fieldName = name().trim()
    if (fieldName === "") {
      setError("Enter the property's name first.")
      nameInput?.focus()
      return
    }
    const type = what.type
    void done(async () => {
      let typeId = type !== undefined && "id" in type ? type.id : undefined
      if (type !== undefined && "newName" in type) {
        const made = await createTopType(type.newName)
        if (!made.ok) return made.message
        typeId = made.value.id
      }
      return createField(props.targetId, fieldName, what.kind, typeId)
    }, fieldName)
  }

  const take = (option: Option) => {
    if (option.opens !== true) return finish(option.plan)
    setStep("type")
    setQuery("")
    setMoved(null)
    setError(null)
    box?.focus()
  }

  const cycle = (current: number, count: number, down: boolean) =>
    (current < 0 ? (down ? -1 : 0) : current) + (down ? 1 : count - 1)

  const onNameKeyDown = (event: KeyboardEvent) => {
    const count = suggestions().length
    if ((event.key === "ArrowDown" || event.key === "ArrowUp") && count > 0) {
      event.preventDefault()
      setNameMoved(cycle(markedSuggestion(), count, event.key === "ArrowDown") % count)
    } else if (event.key === "Enter") {
      event.preventDefault()
      const suggestion = suggestions()[markedSuggestion()]
      if (suggestion !== undefined) finish({ existing: suggestion })
      else if (revealed()) box?.focus()
    } else if (event.key === "Tab" && !event.shiftKey && revealed()) {
      // With no name, Tab leaves the row like any other way of leaving it.
      event.preventDefault()
      box?.focus()
    } else if (event.key === "Escape") {
      event.preventDefault()
      if (!pending()) closeRow()
    }
  }

  const onBoxKeyDown = (event: KeyboardEvent & { currentTarget: HTMLInputElement }) => {
    const count = options().length
    if ((event.key === "ArrowDown" || event.key === "ArrowUp") && count > 0) {
      event.preventDefault()
      setMoved(cycle(marked(), count, event.key === "ArrowDown") % count)
    } else if (event.key === "Enter") {
      event.preventDefault()
      const option = options()[marked()]
      if (option !== undefined) take(option)
    } else if (event.key === "Backspace" && step() === "type" && event.currentTarget.value === "") {
      event.preventDefault()
      setStep("kind")
      setMoved(null)
    } else if (event.key === "Escape") {
      event.preventDefault()
      if (!pending()) closeRow()
    }
  }

  // Leaving the row, not moving inside it, settles it: with no name it goes; otherwise it makes
  // what the footer says, but never a new type, which needs a deliberate choice.
  const onFocusOut = (event: FocusEvent) => {
    if (closed || pending() || (event.relatedTarget instanceof Node && row?.contains(event.relatedTarget))) return
    if (!revealed()) return closeRow()
    const now = plan()
    finish("existing" in now || now.type === undefined || "id" in now.type ? now : { kind: now.kind })
  }

  onMount(() => nameInput?.focus())

  // A press on the footer's buttons or an option keeps focus where it is, so the suggestions don't
  // close under the pointer and the plan stays the one the footer shows.
  const keepFocus = (event: MouseEvent) => event.preventDefault()

  const optionId = (index: number) => `${id}-option-${index}`
  const suggestionId = (index: number) => `${id}-suggestion-${index}`
  const suggesting = () => focused() === "name" && suggestions().length > 0
  const choosing = () => revealed() && options().length > 0

  return (
    <div ref={row} class="kos-sheet-row kos-new-field" onFocusOut={onFocusOut}>
      <div class="kos-sheet-label">
        <label class="kos-control kos-field-name kos-editing">
          <KindIcon kind={shownKind()} />
          <input
            ref={nameInput}
            role="combobox"
            aria-label="Name of the new property"
            aria-expanded={suggesting()}
            aria-controls={suggesting() ? `${id}-suggestions` : undefined}
            aria-activedescendant={suggesting() && markedSuggestion() >= 0 ? suggestionId(markedSuggestion()) : undefined}
            aria-describedby={`${id}-hint`}
            aria-invalid={error() !== null}
            placeholder="Property name"
            value={name()}
            readOnly={pending()}
            class="kos-new-field-input"
            onInput={(event) => {
              setName(event.currentTarget.value)
              setNameMoved(null)
              setError(null)
            }}
            onFocus={() => {
              setFocused("name")
              setLast("name")
            }}
            onBlur={() => setFocused(null)}
            onKeyDown={onNameKeyDown}
          />
          <Show when={focused() === "name"}>
            <kbd class="kos-key kos-new-field-tab" aria-hidden="true">Tab</kbd>
          </Show>
          <span id={`${id}-hint`} class="sr-only">Tab chooses what it holds.</span>
        </label>
      </div>
      <div class="kos-sheet-values">
        <Show when={revealed()}>
          <div class="kos-reveal">
            <div class="kos-track kos-chooser">
              <div
                class="kos-track-line"
                onMouseDown={(event) => {
                  // A press anywhere on the search's line, not only on its text, puts the cursor in it.
                  if (event.target !== box) {
                    event.preventDefault()
                    box?.focus()
                  }
                }}
              >
                <Search size={16} aria-hidden="true" />
                <Show when={step() === "type"}>
                  <span class="kos-chosen">
                    <Link2 size={14} aria-hidden="true" />
                    Object
                  </span>
                </Show>
                <input
                  ref={box}
                  role="combobox"
                  aria-label={step() === "kind" ? "What the new property holds" : "Type of the objects in the new property"}
                  aria-expanded={choosing()}
                  aria-controls={`${id}-options`}
                  aria-activedescendant={focused() === "box" && marked() >= 0 ? optionId(marked()) : undefined}
                  placeholder={step() === "kind" ? "What it holds" : "Search types"}
                  value={query()}
                  readOnly={pending()}
                  class="kos-track-input"
                  onInput={(event) => {
                    setQuery(event.currentTarget.value)
                    setMoved(null)
                    setError(null)
                  }}
                  onFocus={() => {
                    setFocused("box")
                    setLast("box")
                  }}
                  onBlur={() => setFocused(null)}
                  onKeyDown={onBoxKeyDown}
                />
              </div>
              <Show when={suggesting()}>
                <p class="kos-group-label" id={`${id}-suggestions-label`}>Properties that exist</p>
                <ul role="listbox" id={`${id}-suggestions`} aria-labelledby={`${id}-suggestions-label`} class="kos-options">
                  <For each={suggestions()}>
                    {(property, index) => (
                      <li
                        role="option"
                        id={suggestionId(index())}
                        aria-selected={index() === markedSuggestion()}
                        class="kos-option"
                        classList={{ "kos-on": planned() === property }}
                        onMouseDown={(event) => {
                          keepFocus(event)
                          finish({ existing: property })
                        }}
                      >
                        <KindIcon kind={valueKindOf(property.id)} />
                        <span class="kos-truncate">{property.name}</span>
                        <span class="kos-picker-detail">{kindName[valueKindOf(property.id)]}</span>
                      </li>
                    )}
                  </For>
                </ul>
                <p class="kos-group-label">New property</p>
              </Show>
              <ul
                role="listbox"
                id={`${id}-options`}
                aria-label={step() === "kind" ? "What the new property holds" : "Types"}
                class="kos-options"
              >
                <For each={options()}>
                  {(option, index) => (
                    <li
                      role="option"
                      id={optionId(index())}
                      aria-selected={index() === marked()}
                      class="kos-option"
                      classList={{ "kos-on": planned() === undefined && index() === marked() }}
                      onMouseDown={(event) => {
                        keepFocus(event)
                        take(option)
                      }}
                    >
                      {option.icon()}
                      <span class="kos-truncate">{option.label}</span>
                      <Show when={option.opens}>
                        <ChevronRight size={16} aria-hidden="true" class="kos-option-more" />
                      </Show>
                    </li>
                  )}
                </For>
              </ul>
              <Show when={options().length === 0}>
                <p class="kos-chooser-empty">A property holds objects, dates or numbers.</p>
              </Show>
              <Footer
                name={name().trim()}
                plan={plan()}
                enterFinishes={enterFinishes() && focused() !== null}
                pending={pending()}
                keepFocus={keepFocus}
                cancel={() => {
                  if (!pending()) closeRow()
                }}
                finish={() => finish(plan())}
              />
            </div>
          </div>
        </Show>
      </div>
      <Show when={error()}>
        {(message) => <p role="alert" class="kos-error kos-inline-error kos-new-field-error">{message()}</p>}
      </Show>
    </div>
  )
}

// What finishing makes, in words: "Author holds #people".
function PlanSummary(props: { readonly name: string; readonly plan: Plan }): JSX.Element {
  // Read in a function, so the words follow the plan as it changes.
  const words = (): JSX.Element => {
    const p = props.plan
    if ("existing" in p) return <>Adds <strong>{p.existing.name}</strong>, a property that exists</>
    const type = p.type
    const holds = (): JSX.Element => {
      if (p.kind === "dates") return "dates"
      if (p.kind === "numbers") return "numbers"
      if (type === undefined) return "any object"
      if ("newName" in type) return <><strong>#{type.newName}</strong>, a new type</>
      return <span class="kos-chooser-type"><TypeTile type={type} size="xs" /><strong>#{type.name}</strong></span>
    }
    return <><strong>{props.name}</strong> holds {holds()}</>
  }
  return <>{words()}</>
}

// The bottom of the chooser: what finishing makes now, Cancel, and the button that makes it. The
// button shows the Enter key while Enter, where focus is, does what it does; on Object, Enter
// opens the type search instead, so the key goes.
function Footer(props: {
  readonly name: string
  readonly plan: Plan
  readonly enterFinishes: boolean
  readonly pending: boolean
  readonly keepFocus: (event: MouseEvent) => void
  readonly cancel: () => void
  readonly finish: () => void
}): JSX.Element {
  return (
    <div class="kos-chooser-foot">
      <p class="kos-chooser-summary" aria-live="polite">
        <PlanSummary name={props.name} plan={props.plan} />
      </p>
      <button type="button" class="kos-control" onMouseDown={props.keepFocus} onClick={props.cancel}>
        Cancel
        <kbd class="kos-key" aria-hidden="true">Esc</kbd>
      </button>
      <button type="button" class="kos-control kos-on kos-create" disabled={props.pending} onMouseDown={props.keepFocus} onClick={props.finish}>
        {"existing" in props.plan ? "Add property" : "Create property"}
        <Show when={props.enterFinishes}>
          <kbd class="kos-key" aria-hidden="true"><CornerDownLeft size={13} /></kbd>
        </Show>
      </button>
    </div>
  )
}

// "+ Add property", which turns into the new field's row. On an object's page it is the sheet's last
// row; on a type's Settings tab it follows the type's fields.
export function AddField(props: {
  readonly targetId: string
  readonly targetName: string
  readonly variant?: "sheet" | undefined
}): JSX.Element {
  const [open, setOpen] = createSignal(false)
  let button: HTMLButtonElement | undefined
  let holder: HTMLDivElement | undefined
  // Escape hands focus back to the button, so another field is one press away.
  const close = () => {
    const hadFocus = holder?.contains(document.activeElement) ?? false
    setOpen(false)
    if (hadFocus) queueMicrotask(() => button?.focus())
  }
  return (
    <Show
      when={open()}
      fallback={
        <button
          ref={button}
          type="button"
          class={props.variant === "sheet" ? "kos-control kos-sheet-new" : "kos-control kos-add"}
          aria-label={`Add a property to ${props.targetName}`}
          onClick={() => setOpen(true)}
        >
          <Plus size={16} aria-hidden="true" />
          Add property
        </button>
      }
    >
      <div ref={holder} class="kos-new-field-holder">
        <NewField targetId={props.targetId} targetName={props.targetName} close={close} />
      </div>
    </Show>
  )
}

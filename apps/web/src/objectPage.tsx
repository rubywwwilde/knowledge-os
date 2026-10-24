// An individual object's page: its name, its type as a tag under it, and its fields with their
// values as a sheet below (src/fields.tsx). Bodies come later (MAR-117), below the sheet.
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { A, useParams } from "@solidjs/router"
import { ChevronDown } from "lucide-solid"
import { createSignal, For, type JSX, Show } from "solid-js"
import { ObjectFields } from "./fields.tsx"
import { createInlineText, InlineText, InlineTextError } from "./inlineText.tsx"
import { isIndividual, nameOf, objectById, renameObject, replaceType } from "./objects.ts"
import { typeById } from "./schema.ts"
import { familyOf } from "./typeMarks.tsx"
import { treeRows } from "./typeTree.ts"

export function ObjectPage(): JSX.Element {
  const params = useParams()
  const shownId = () => {
    const object = objectById(params["id"] ?? "")
    return object !== undefined && isIndividual(object) && !object.trashed ? object.id : undefined
  }
  return (
    <Show
      when={shownId()}
      keyed
      fallback={
        <p class="kos-empty">
          There is no such object. <A href="/">Go to the Knowledge Lake</A>.
        </p>
      }
    >
      {(id) => <ObjectView id={id} />}
    </Show>
  )
}

// Keyed by the object's ID (above), so a draft never follows you to another object's page.
function ObjectView(props: { readonly id: string }): JSX.Element {
  const object = () => objectById(props.id)
  const name = createInlineText({ saved: () => object()?.name ?? "", save: renameObject(props.id) })
  const label = () => {
    const current = object()
    return current === undefined ? "Untitled" : nameOf(current)
  }
  return (
    <>
      <header class="kos-object-head">
        <div class="kos-title-field">
          <h1 class="kos-title">
            <InlineText field={name} label="Name" placeholder="Untitled" class="kos-title-input" />
          </h1>
          <InlineTextError field={name} />
        </div>
        <TypeChoice id={props.id} />
      </header>
      <ObjectFields id={props.id} name={label()} />
    </>
  )
}

// *For now* an object shows one type, and changing it replaces every type it has
// (docs/model.md, "Object").
//
// The type shows as its tag in its family's colours, with an arrow. Over the tag lies a native
// select, transparent, so the keyboard, screen readers and the system's menu work as for any
// select, while the tag shows the name without the menu's indent. `#thing` has no family and
// shows neutral.
function TypeChoice(props: { readonly id: string }): JSX.Element {
  const [error, setError] = createSignal<string | undefined>()
  const current = () => objectById(props.id)?.typeIds[0] ?? SystemTypeId.thing
  const type = () => typeById(current())
  return (
    <div class="kos-type-choice-field">
      <span class="kos-type-choice" data-family={type() === undefined ? undefined : familyOf(type()!)}>
        <span class="kos-truncate" aria-hidden="true">#{type()?.name ?? "thing"}</span>
        <ChevronDown size={14} aria-hidden="true" />
        <select
          class="kos-select"
          aria-label="Type"
          title="Change the type"
          value={current()}
          onChange={(event) => {
            const select = event.currentTarget
            void replaceType(props.id, select.value).then((refusal) => {
              setError(refusal)
              // A refused change leaves the object's type as it was.
              select.value = current()
            })
          }}
        >
          <option value={SystemTypeId.thing}>#thing (no type yet)</option>
          <For each={treeRows()}>
            {(row) => <option value={row.type.id}>{`${"\u2003".repeat(row.depth)}#${row.type.name}`}</option>}
          </For>
        </select>
      </span>
      <Show when={error()}>{(message) => <p role="alert" class="kos-error">{message()}</p>}</Show>
    </div>
  )
}

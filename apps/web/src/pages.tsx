// The Lake page, a type's page and the not-found page. The Library, where types are created, is
// in src/library.tsx. A type is renamed in place in either (src/inlineText.tsx).
import type { Type } from "@knowledge-os/domain/Type"
import { A, useParams } from "@solidjs/router"
import { Search, Type as TextIcon } from "lucide-solid"
import { For, Show } from "solid-js"
import { createInlineText, InlineText, InlineTextError } from "./inlineText.tsx"
import { LIBRARY_TYPES_PATH, typePath } from "./paths.ts"
import { subtypesOf, typeById } from "./schema.ts"
import { renameType } from "./schemaForms.ts"
import { parentOf, schemaLoaded, tagList, treeRows } from "./typeTree.ts"
import { TypeChip, TypeTile } from "./typeMarks.tsx"

export function LakePage() {
  return (
    <>
      <h1 class="kos-title">Knowledge Lake</h1>
      {/* Search comes with keyword search; until then the field is shown but off. */}
      <label class="kos-search">
        <span class="sr-only">Search</span>
        <Search size={16} aria-hidden="true" />
        <input type="search" placeholder="Search objects" disabled title="Search isn't available yet" />
      </label>
      <p class="kos-hint">Search starts working once the Lake holds objects.</p>

      <Show
        when={subtypesOf(null).length > 0}
        fallback={
          <Show when={schemaLoaded()}>
            <p class="kos-empty kos-section">
              No types yet. <A href={LIBRARY_TYPES_PATH}>Create the first one in the Library</A>.
            </p>
          </Show>
        }
      >
        <h2 id="kos-browse" class="kos-h2 kos-section">Browse by type</h2>
        <ul class="kos-families" aria-labelledby="kos-browse">
          <For each={subtypesOf(null)}>
            {(type) => (
              <li class="kos-family">
                <A href={typePath(type.id)} class="kos-family-link">
                  <TypeTile type={type} size="md" />
                  <span class="sr-only">#</span>
                  {type.name}
                </A>
                <span class="kos-chips">
                  <For each={treeRows(type.id)}>{(row) => <TypeChip type={row.type} />}</For>
                </span>
              </li>
            )}
          </For>
        </ul>
      </Show>
    </>
  )
}

// Lists the objects of a type and its subtypes. There are no objects yet.
export function TypePage() {
  const params = useParams()
  const type = () => typeById(params["id"] ?? "")
  return (
    <Show
      when={type()}
      fallback={
        <Show when={schemaLoaded()}>
          <p class="kos-empty">
            There is no such type. <A href={LIBRARY_TYPES_PATH}>See all types in the Library</A>.
          </p>
        </Show>
      }
    >
      {(type) => {
        const parent = () => parentOf(type())
        const subtypes = () => subtypesOf(type().id)
        const descendants = () => treeRows(type().id).map((row) => row.type)
        return (
          <>
            <header class="kos-type-head">
              <TypeTile type={type()} size="lg" />
              <Show when={type()} keyed>
                {(current) => <TypeTitle type={current} />}
              </Show>
            </header>
            <Show when={parent() !== undefined || subtypes().length > 0}>
              <div class="kos-facts">
                <Show when={parent()}>
                  {(parent) => (
                    <p class="kos-fact">
                      <span class="kos-fact-label">Subtype of</span>
                      <TypeChip type={parent()} />
                    </p>
                  )}
                </Show>
                <Show when={subtypes().length > 0}>
                  <p class="kos-fact">
                    <span class="kos-fact-label">Subtypes</span>
                    <span class="kos-chips">
                      <For each={subtypes()}>{(subtype) => <TypeChip type={subtype} />}</For>
                    </span>
                  </p>
                </Show>
              </div>
            </Show>
            <table class="kos-objects">
              <caption class="sr-only">Objects of #{type().name}</caption>
              <thead>
                <tr>
                  <th scope="col">
                    <span class="kos-th">
                      <TextIcon size={14} aria-hidden="true" />
                      Name
                    </span>
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td class="kos-objects-empty">
                    No objects yet.
                    <Show when={descendants().length > 0}>
                      {" "}This list will include the objects of {tagList(descendants())} too.
                    </Show>
                  </td>
                </tr>
              </tbody>
            </table>
          </>
        )
      }}
    </Show>
  )
}

// The title is the type's name, edited in place as in the Library. It is keyed by the type
// (above), so a draft never follows you to another type's page.
function TypeTitle(props: { readonly type: Type }) {
  const type = (): Type => props.type
  const name = createInlineText({ saved: () => type().name, save: renameType(type) })
  return (
    <div class="kos-title-field">
      <h1 class="kos-title">
        <InlineText field={name} label={`Name of #${type().name}`} class="kos-title-input" />
      </h1>
      <InlineTextError field={name} />
    </div>
  )
}

export function NotFoundPage() {
  return (
    <p class="kos-empty">
      There is no page here. <A href="/">Go to the Knowledge Lake</A>.
    </p>
  )
}

// The pages. The behaviour (creating, renaming, reading the schema) lives in src/schemaForms.ts
// and src/typeTree.ts.
import type { Type } from "@knowledge-os/domain/Type"
import { A, useParams } from "@solidjs/router"
import { CornerLeftUp, Hash, KeyRound, Pencil, Search, Type as TextIcon } from "lucide-solid"
import { For, Show } from "solid-js"
import { cx } from "./lib/cva.ts"
import { typePath } from "./paths.ts"
import { subtypesOf, typeById, types } from "./schema.ts"
import { createRenameForm, createTypeForm, focusOnMount } from "./schemaForms.ts"
import { parentOf, schemaLoaded, tagList, treeRows } from "./typeTree.ts"
import { Button, buttonVariants } from "./ui/button.tsx"
import { inputClass } from "./ui/input.ts"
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
              No types yet. <A href="/schema">Create the first one in Schema</A>.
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
            There is no such type. <A href="/schema">See all types in Schema</A>.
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
              <h1 class="kos-title">
                <span class="sr-only">#</span>
                {type().name}
              </h1>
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

export function SchemaPage() {
  const form = createTypeForm()
  return (
    <>
      <h1 class="kos-title">Schema</h1>
      <p class="kos-lede">Types give objects their structure. An object of a subtype is also an object of its parent.</p>

      <div class="kos-section-head kos-section">
        <h2 class="kos-h2">Types</h2>
        <span class="kos-count">{types().length}</span>
      </div>
      <form class="kos-create" onSubmit={form.submit}>
        <input
          aria-label="New type name"
          placeholder="New type name"
          value={form.name()}
          readOnly={form.pending()}
          onInput={(event) => form.setName(event.currentTarget.value)}
          class={cx(inputClass, "kos-create-name")}
        />
        <select
          aria-label="Parent type"
          value={form.parentId()}
          onChange={(event) => form.setParentId(event.currentTarget.value)}
          class={cx(inputClass, "kos-create-parent pr-7")}
        >
          <option value="">No parent</option>
          <For each={types()}>{(type) => <option value={type.id}>Subtype of #{type.name}</option>}</For>
        </select>
        <Button type="submit" aria-disabled={form.pending()}>Create type</Button>
      </form>
      <Show when={form.error()}>{(message) => <p role="alert" class="kos-error">{message()}</p>}</Show>

      <Show when={types().length > 0}>
        <table class="kos-grid">
          <thead>
            <tr>
              <th scope="col" class="kos-col-name">
                <span class="kos-th">
                  <Hash size={14} aria-hidden="true" />
                  Name
                </span>
              </th>
              <th scope="col" class="kos-col-parent">
                <span class="kos-th">
                  <CornerLeftUp size={14} aria-hidden="true" />
                  Parent
                </span>
              </th>
              <th scope="col">
                <span class="kos-th">
                  <KeyRound size={14} aria-hidden="true" />
                  ID
                </span>
              </th>
              <th scope="col" class="kos-col-actions">
                <span class="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            <For each={types()}>{(type) => <TypeRow type={type} />}</For>
          </tbody>
        </table>
      </Show>
    </>
  )
}

function TypeRow(props: { readonly type: Type }) {
  let renameButton: HTMLButtonElement | undefined
  const rename = createRenameForm(() => props.type, () => queueMicrotask(() => renameButton?.focus()))
  const parent = () => parentOf(props.type)
  return (
    <tr class="kos-row">
      <td>
        <Show
          when={rename.editing()}
          fallback={
            <A href={typePath(props.type.id)} class="kos-row-name">
              <TypeTile type={props.type} size="sm" />
              <span class="sr-only">#</span>
              <span class="kos-truncate" title={props.type.name}>{props.type.name}</span>
            </A>
          }
        >
          <form class="kos-rename" onSubmit={rename.submit}>
            <input
              ref={focusOnMount}
              aria-label={`New name for #${props.type.name}`}
              value={rename.name()}
              readOnly={rename.pending()}
              onInput={(event) => rename.setName(event.currentTarget.value)}
              onKeyDown={rename.onKeyDown}
              class={cx(inputClass, "h-7")}
            />
            <Button type="submit" size="sm" aria-disabled={rename.pending()}>Save</Button>
            <Button type="button" size="sm" variant="ghost" onClick={rename.cancel}>Cancel</Button>
          </form>
          <Show when={rename.error()}>{(message) => <p role="alert" class="kos-error">{message()}</p>}</Show>
        </Show>
      </td>
      <td>
        <Show when={parent()}>{(parent) => <TypeChip type={parent()} />}</Show>
      </td>
      <td class="kos-id">
        <span title={props.type.id}>{props.type.id}</span>
      </td>
      <td class="kos-actions">
        <Show when={!rename.editing()}>
          <button
            ref={renameButton}
            type="button"
            aria-label={`Rename #${props.type.name}`}
            onClick={rename.start}
            class={buttonVariants({ variant: "ghost", size: "sm" })}
          >
            <Pencil size={13} aria-hidden="true" />
            Rename
          </button>
        </Show>
      </td>
    </tr>
  )
}

export function NotFoundPage() {
  return (
    <p class="kos-empty">
      There is no page here. <A href="/">Go to the Knowledge Lake</A>.
    </p>
  )
}

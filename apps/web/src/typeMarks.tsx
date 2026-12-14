// Type marks. Every type belongs to a family, the top-level type it descends from, and each
// family has one of six colours (`--fam-*` in styles/shell.css). The tile and the chip draw a
// type in its family's colour, so `#books` and `#articles` visibly belong to `#resources` in
// the sidebar, the breadcrumb, the pages and the schema table.
//
// An object's tile is a type's tile with a page in place of the `#`: the same square in its
// type's family colour, so a book shows it belongs with `#books`, but never to be taken for a
// type. An object with no type yet (`#thing`) has no family, so its tile is neutral.
import { type Type, typeById } from "./schema.ts"
import { A } from "@solidjs/router"
import { ArrowUpRight, Binary, Calendar, FileText, Hash, LetterText, Link2, type LucideProps } from "lucide-solid"
import { type JSX, Show } from "solid-js"
import { Dynamic } from "solid-js/web"
import { expectedTypeOf, shownTypeOf, type ValueKind, valueKindOf } from "./objects.ts"
import { typePath } from "./paths.ts"
import { rootOf } from "./typeTree.ts"

const FAMILIES = 6

// The family's colour comes from a hash (FNV-1a) of the top-level type's ID, so it never changes
// when types are added or renamed. Two families can share a colour; a colour chosen by the user
// and stored on the type would remove that, but the schema has no such field yet.
export const familyOf = (type: Type): string => {
  let hash = 0x811c9dc5
  for (const char of rootOf(type).id) {
    hash ^= char.charCodeAt(0)
    hash = Math.imul(hash, 0x01000193)
  }
  return String((hash >>> 0) % FAMILIES)
}

const ICON_SIZE = { xs: 10, sm: 12, md: 14, lg: 24 } as const

// A tile in an OpenTile (below) also holds the open arrow, which shows in place of its own mark
// while its card is hovered or the tile is focused.
const OpenMark = (props: { readonly size: keyof typeof ICON_SIZE; readonly open: boolean | undefined }) => (
  <Show when={props.open === true}>
    <ArrowUpRight class="kos-tile-open" size={ICON_SIZE[props.size] + 2} stroke-width={2.4} />
  </Show>
)

// A square in the family's tint with `#` in the family's ink. Decorative: the type's name is
// always written next to it.
export function TypeTile(props: { readonly type: Type; readonly size: keyof typeof ICON_SIZE; readonly open?: boolean }) {
  return (
    <span class={`kos-tile kos-tile-${props.size}`} data-family={familyOf(props.type)} aria-hidden="true">
      <Hash size={ICON_SIZE[props.size]} stroke-width={2.4} />
      <OpenMark size={props.size} open={props.open} />
    </span>
  )
}

// A system type's tile, such as `#date`'s: a type's tile, neutral, since a system type belongs to
// no family. Decorative too.
export function SystemTypeTile(props: { readonly size: keyof typeof ICON_SIZE }) {
  return (
    <span class={`kos-tile kos-tile-${props.size} kos-tile-system`} aria-hidden="true">
      <Hash size={ICON_SIZE[props.size]} stroke-width={2.4} />
    </span>
  )
}

// Decorative too: the object's name is always written next to it.
export function ObjectTile(props: {
  readonly type: Type | undefined
  readonly size: keyof typeof ICON_SIZE
  readonly open?: boolean
}) {
  return (
    <span
      class={`kos-tile kos-tile-${props.size} kos-tile-object`}
      data-family={props.type === undefined ? undefined : familyOf(props.type)}
      aria-hidden="true"
    >
      <FileText size={ICON_SIZE[props.size]} stroke-width={2.2} />
      <OpenMark size={props.size} open={props.open} />
    </span>
  )
}

// An object's tile that opens its page (docs/model.md, "Inline editing"): the name beside it is
// renamed by clicking it, so the tile is the way to the page. Hovering its card or focusing the
// tile swaps its mark for an open arrow without changing its shape or colour. Screen readers
// hear "Open Dune". `children` is the tile, made with `open`.
export function OpenTile(props: { readonly href: string; readonly name: string; readonly children: JSX.Element }) {
  return (
    <A href={props.href} class="kos-open-tile" aria-label={`Open ${props.name}`} title={`Open ${props.name}`}>
      {props.children}
    </A>
  )
}

// The type a property's values have, as its tile and name: the property's expected type, in its
// family's colours, or else the system type the web app gives them, `#date`, `#number`, `#text`,
// or `#thing` for any object, neutral. Wherever a property is shown with what it holds (the Settings
// cards, the new-property chooser), this is how. With `link`, a type people made links to its
// page; system types have none.
export function ValueTypeMark(props: { readonly propertyId: string; readonly link?: boolean }): JSX.Element {
  const kind = () => valueKindOf(props.propertyId)
  const expected = () => {
    const id = kind() === "objects" ? expectedTypeOf(props.propertyId) : undefined
    return id === undefined ? undefined : typeById(id)
  }
  const systemName = () => ({ dates: "Date", numbers: "Number", texts: "Text", objects: "Thing" })[kind()]
  return <TypeMark type={expected()} systemName={systemName()} link={props.link} />
}

// An object's type, as its tile and name: the type it shows (src/objects.ts, `shownTypeOf`), or
// `#thing`, neutral, when it has none yet. The value picker shows it after an object's name.
export function ObjectTypeMark(props: { readonly typeIds: ReadonlyArray<string> }): JSX.Element {
  const type = () => {
    const id = shownTypeOf(props.typeIds)
    return id === undefined ? undefined : typeById(id)
  }
  return <TypeMark type={type()} systemName="Thing" />
}

// The icon that says what a property holds: objects, numbers, dates or texts. Beside a property's name
// on an object's page and on a type's Settings card, and in a table's header.
export const kindIcon: Record<ValueKind, (props: LucideProps) => JSX.Element> = {
  objects: Link2,
  numbers: Binary,
  dates: Calendar,
  texts: LetterText
}

export function KindIcon(props: { readonly kind: ValueKind }): JSX.Element {
  return <Dynamic component={kindIcon[props.kind]} size={16} aria-hidden="true" />
}

// A type as its tile and name, in its family's colours, or a system type's, neutral.
export function TypeMark(props: {
  readonly type: Type | undefined
  readonly systemName: string
  readonly link?: boolean | undefined
}): JSX.Element {
  return (
    <Show
      when={props.type}
      fallback={
        <span class="kos-value-type kos-value-type-system">
          <SystemTypeTile size="xs" />
          <span class="sr-only">#</span>
          {props.systemName}
        </span>
      }
    >
      {(type) => {
        const content = () => (
          <>
            <TypeTile type={type()} size="xs" />
            <span class="sr-only">#</span>
            <span class="kos-truncate">{type().name}</span>
          </>
        )
        return (
          <Show
            when={props.link === true}
            fallback={<span class="kos-value-type" data-family={familyOf(type())}>{content()}</span>}
          >
            <A href={typePath(type().id)} class="kos-value-type" data-family={familyOf(type())}>{content()}</A>
          </Show>
        )
      }}
    </Show>
  )
}

// A link to a type, as a tag in the family's colours.
export function TypeChip(props: { readonly type: Type }) {
  return (
    <A href={typePath(props.type.id)} class="kos-chip" data-family={familyOf(props.type)}>
      #{props.type.name}
    </A>
  )
}

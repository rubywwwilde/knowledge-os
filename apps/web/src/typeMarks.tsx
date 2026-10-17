// Type marks. Every type belongs to a family, the top-level type it descends from, and each
// family has one of six colours (`--fam-*` in styles/shell.css). The tile and the chip draw a
// type in its family's colour, so `#books` and `#articles` visibly belong to `#resources` in
// the sidebar, the breadcrumb, the pages and the schema table.
import type { Type } from "@knowledge-os/domain/Type"
import { A } from "@solidjs/router"
import { Hash } from "lucide-solid"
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

// A square in the family's tint with `#` in the family's ink. Decorative: the type's name is
// always written next to it.
export function TypeTile(props: { readonly type: Type; readonly size: keyof typeof ICON_SIZE }) {
  return (
    <span class={`kos-tile kos-tile-${props.size}`} data-family={familyOf(props.type)} aria-hidden="true">
      <Hash size={ICON_SIZE[props.size]} stroke-width={2.4} />
    </span>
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

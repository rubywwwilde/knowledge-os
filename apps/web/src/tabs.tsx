// Tabs as a switch (src/styles/shell.css, "The switch"): a type's page, the Library and the files
// on a folder's page. Each tab is a link with its own address, so the address says which tab is
// open: a reload keeps it, and Back goes to the tab before. The current tab is the raised
// segment. A tab can show how many things it lists, as a type's Objects tab does.
import { A } from "@solidjs/router"
import type { LucideProps } from "lucide-solid"
import { type JSX, Show } from "solid-js"
import { Dynamic } from "solid-js/web"

// `label` names the switch for a screen reader.
export function Tabs(props: { readonly label: string; readonly children: JSX.Element }): JSX.Element {
  return (
    <nav aria-label={props.label} class="kos-segments kos-tabs">
      {props.children}
    </nav>
  )
}

// With `noScroll`, the page stays where it is when the tab opens: for tabs that aren't at the
// top of their page.
export function Tab(props: {
  readonly href: string
  readonly icon: (props: LucideProps) => JSX.Element
  readonly label: string
  readonly count?: number | undefined
  readonly noScroll?: boolean
}): JSX.Element {
  return (
    <A
      href={props.href}
      end
      noScroll={props.noScroll}
      class="kos-segment kos-tab"
      activeClass="kos-segment-on"
      inactiveClass=""
    >
      <Dynamic component={props.icon} size={15} aria-hidden="true" />
      {props.label}
      <Show when={props.count !== undefined}>
        <span class="kos-count">{props.count}</span>
      </Show>
    </A>
  )
}

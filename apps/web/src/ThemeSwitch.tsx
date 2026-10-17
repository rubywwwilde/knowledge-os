// The theme button: one button with three positions in a cycle, "like the system", light and
// dark. The icon shows the chosen position, not the effective theme: sun and moon for "like the
// system", sun for light, moon for dark. The leaving figure shrinks and fades while the arriving
// one appears, in 250 ms, together with the page's colour cross-fade. The figures carry
// `data-theme-figure` so the cross-fade rule in styles/app.css leaves their own transition alone.
//
// `showName` adds the position's name after the icon, for showing the button as a labelled row.
// The caller styles the button through `class`.
import { type LucideIcon, Moon, Sun, SunMoon } from "lucide-solid"
import { For, Show } from "solid-js"
import { cx } from "./lib/cva.ts"
import { type ThemeChoice, useTheme } from "./theme.ts"

const FIGURES: ReadonlyArray<{ readonly choice: ThemeChoice; readonly Icon: LucideIcon }> = [
  { choice: "system", Icon: SunMoon },
  { choice: "light", Icon: Sun },
  { choice: "dark", Icon: Moon }
]

const NAMES: Record<ThemeChoice, string> = { system: "System theme", light: "Light theme", dark: "Dark theme" }

export function ThemeSwitch(props: { readonly class?: string; readonly showName?: boolean }) {
  const theme = useTheme()
  // The accessible name starts with the visible name, as WCAG 2.5.3 asks.
  const label = () =>
    theme.choice() === "system" ? `${NAMES.system}, ${theme.systemTheme()} now` : NAMES[theme.choice()]
  const figure = (shown: boolean) =>
    cx(
      "col-start-1 row-start-1 transition-[opacity,scale] duration-250 ease-out motion-reduce:transition-none",
      shown ? "scale-100 opacity-100" : "scale-50 opacity-0"
    )
  return (
    <button
      type="button"
      title={`${label()}. Press to change.`}
      aria-label={label()}
      onClick={() => theme.cycle()}
      class={props.class}
    >
      <span class="grid size-4 shrink-0 place-items-center">
        <For each={FIGURES}>
          {({ choice, Icon }) => (
            <Icon size={16} class={figure(theme.choice() === choice)} data-theme-figure="" aria-hidden="true" />
          )}
        </For>
      </span>
      <Show when={props.showName}>
        <span>{NAMES[theme.choice()]}</span>
      </Show>
    </button>
  )
}

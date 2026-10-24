// The button from shadcn-solid on top of Kobalte. `default` is the main action in the primary
// colour, `outline` a quiet button with a hairline edge, `ghost` the quietest. Colours and the
// corner come from the tokens in styles/shell.css.
import { Root as ButtonPrimitive } from "@kobalte/core/button"
import type { VariantProps } from "cva"
import type { ComponentProps, ValidComponent } from "solid-js"
import { splitProps } from "solid-js"
import { cva } from "../lib/cva.ts"

export const buttonVariants = cva({
  base: [
    "inline-flex items-center justify-center gap-1.5 whitespace-nowrap font-medium transition-colors shrink-0",
    // `aria-disabled` keeps the button focusable while a form saves; the form ignores presses.
    "disabled:pointer-events-none disabled:opacity-60 aria-disabled:opacity-60 aria-disabled:cursor-default",
    "[&_svg]:pointer-events-none [&_svg]:shrink-0"
  ],
  variants: {
    variant: {
      default: "bg-primary text-on-primary hover:bg-primary-hover",
      outline: "bg-paper text-ink-2 shadow-[0_0_0_1px_var(--line-strong)] hover:bg-hover hover:text-ink",
      ghost: "text-muted hover:bg-hover hover:text-ink"
    },
    size: {
      default: "h-8 rounded-control px-3 text-[length:var(--text-s)]",
      sm: "h-7 rounded-control px-2 text-[length:var(--text-s)]"
    }
  },
  defaultVariants: {
    variant: "default",
    size: "default"
  }
})

export type ButtonProps<T extends ValidComponent = "button"> =
  & ComponentProps<typeof ButtonPrimitive<T>>
  & VariantProps<typeof buttonVariants>

export const Button = <T extends ValidComponent = "button">(props: ButtonProps<T>) => {
  const [, rest] = splitProps(props as ButtonProps, ["class", "variant", "size"])
  return (
    <ButtonPrimitive
      data-slot="button"
      class={buttonVariants({ variant: props.variant, size: props.size, class: props.class })}
      {...rest}
    />
  )
}

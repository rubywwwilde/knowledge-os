// Class helpers. `tailwind-merge` resolves conflicts, so a `class` prop passed to a component
// overrides the component's own classes instead of fighting them.
import { defineConfig } from "cva"
import { twMerge } from "tailwind-merge"

export const { cva, cx } = defineConfig({
  hooks: {
    onComplete: (className) => twMerge(className)
  }
})

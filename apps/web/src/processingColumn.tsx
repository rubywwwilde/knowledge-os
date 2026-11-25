// The "Processing" cell of `#file`'s table (src/fileColumns.tsx): the state of the version the
// row's file has now, from the page's processing store (src/processing.ts). The cell registers
// its version while it is drawn and leaves when it is not, as a windowed row scrolls away
// (src/dataTable.tsx). Nothing for a file with no version, and nothing before the first answer.
import type { FileFacts } from "@knowledge-os/lake/queries"
import { createEffect, type JSX, onCleanup, Show } from "solid-js"
import { processingStore, ruleNameOf, useSeen } from "./processing.ts"
import { shownOf } from "./processingWords.ts"

export function ProcessingCell(props: { readonly facts: FileFacts }): JSX.Element {
  // The name the hand-off rule goes by, read live: the path of a placed file, "" for an upload.
  // A changed path is a new key in the store, which asks again.
  const version = () =>
    props.facts.version === null ? undefined : {
      fileId: props.facts.id,
      contentId: props.facts.version.contentId,
      name: ruleNameOf(props.facts.folderId, props.facts.path)
    }
  createEffect(() => {
    const current = version()
    if (current === undefined) return
    onCleanup(processingStore().register(current))
  })
  const seen = useSeen(() => version() ?? { fileId: "", contentId: "", name: "" })
  const shown = () => version() === undefined ? undefined : shownOf(seen())
  return (
    <Show when={shown()}>
      {(shown) => (
        <span class="kos-sheet-text kos-truncate kos-processing" data-tone={shown().tone} title={shown().title}>
          {shown().label}
        </span>
      )}
    </Show>
  )
}

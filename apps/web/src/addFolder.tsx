// "Add folder", the line under `#folder`'s table (docs/model.md, "Folder"): it opens a window that
// shows the folders on the server's disk, to walk into and pick one, with the path in a field
// that takes a pasted one too. The server then watches the folder picked.
//
// The folder's object, its name and its files are in the Lake, and show as they arrive. Watching
// is a request to the server, which answers later, so it is not a screen command, which is
// synchronous (docs/architecture.md, "Screen commands"). What is open and typed in the window
// lasts as long as the window.
import { Dialog } from "@kobalte/core/dialog"
import { ArrowUp, Folder, Plus, X } from "lucide-solid"
import { createSignal, For, type JSX, onMount, Show } from "solid-js"
import { type Browsed, browseFolders, folderName, watchFolder } from "./folders.ts"
import { typedMark } from "./screen/typed.ts"
import { Button } from "./ui/button.tsx"
import { inputClass } from "./ui/input.ts"

const reasonOf = (error: unknown): string => error instanceof Error ? error.message : "Something went wrong."

export function AddFolder(): JSX.Element {
  const [open, setOpen] = createSignal(false)
  return (
    <>
      <button type="button" class="kos-new kos-new-object" onClick={() => setOpen(true)}>
        <Plus size={16} aria-hidden="true" />
        Add folder
      </button>
      <Dialog open={open()} onOpenChange={setOpen}>
        <Dialog.Portal>
          <Dialog.Overlay class="kos-dialog-veil" />
          <div class="kos-dialog-place">
            <Dialog.Content class="kos-dialog">
              <FolderChooser close={() => setOpen(false)} />
            </Dialog.Content>
          </div>
        </Dialog.Portal>
      </Dialog>
    </>
  )
}

// The window's content. It starts in the home directory of the user the server runs as. The
// list shows the folders inside the folder last opened; the field has that folder's path, and
// "Watch" takes whatever the field says, so a pasted path needn't be opened first.
//
// "Watch" is off until the person has picked a folder or typed a path: the folder the window
// opens in is where the picking starts, not a choice, and it is often the whole home directory.
// A watched folder's files stay in the Lake for good, so one press mustn't take that in.
function FolderChooser(props: { readonly close: () => void }): JSX.Element {
  const [shown, setShown] = createSignal<Browsed>()
  const [typed, setTyped] = createSignal("")
  const [picked, setPicked] = createSignal(false)
  const [refusal, setRefusal] = createSignal<string>()
  const [busy, setBusy] = createSignal(false)

  // Only the answer to what was asked last is shown, and none once the person has typed since:
  // a late answer would put another path into the field than the one they see.
  let asked = 0
  const show = async (path?: string) => {
    const mine = ++asked
    try {
      const found = await browseFolders(path)
      if (mine !== asked) return
      setShown(found)
      setTyped(found.path)
      setRefusal(undefined)
    } catch (error) {
      if (mine === asked) setRefusal(reasonOf(error))
    }
  }
  const pick = (path?: string) => {
    setPicked(true)
    void show(path)
  }
  onMount(() => void show())

  const watch = async () => {
    setBusy(true)
    try {
      await watchFolder(typed().trim())
      props.close()
    } catch (error) {
      setRefusal(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }
  const name = () => folderName(typed().trim())

  return (
    <>
      <header class="kos-dialog-head">
        <Dialog.Title class="kos-h2">Add a folder</Dialog.Title>
        <Dialog.CloseButton class="kos-control kos-dialog-close" aria-label="Close">
          <X size={16} aria-hidden="true" />
        </Dialog.CloseButton>
      </header>
      <Dialog.Description class="kos-dialog-lede">
        Pick a folder on the server's computer. The server keeps a copy of every file in it and follows what changes
        there. It only reads the folder.
      </Dialog.Description>
      <form
        class="kos-folder-path"
        onSubmit={(event) => {
          event.preventDefault()
          pick(typed().trim())
        }}
      >
        <button
          type="button"
          class="kos-control kos-folder-up"
          aria-label="Open the folder that holds this one"
          title="Up"
          disabled={shown()?.parent == null}
          onClick={() => pick(shown()?.parent ?? undefined)}
        >
          <ArrowUp size={16} aria-hidden="true" />
        </button>
        <input
          class={`${inputClass} kos-folder-field`}
          aria-label="Path of the folder"
          spellcheck={false}
          autocomplete="off"
          data-typed={typedMark(typed(), shown()?.path)}
          value={typed()}
          onInput={(event) => {
            asked += 1
            setPicked(true)
            setTyped(event.currentTarget.value)
          }}
        />
      </form>
      <div class="kos-folder-list" role="group" aria-label={`Folders in ${shown()?.path ?? "the folder"}`}>
        <For
          each={shown()?.folders}
          fallback={
            <p class="kos-folder-none">{shown() === undefined ? "Opening…" : "No folders inside this one."}</p>
          }
        >
          {(folder) => (
            <button type="button" class="kos-folder-item" onClick={() => pick(folder.path)}>
              <Folder size={16} aria-hidden="true" />
              <span class="kos-truncate">{folder.name}</span>
            </button>
          )}
        </For>
      </div>
      <Show when={refusal()}>{(message) => <p role="alert" class="kos-error kos-dialog-error">{message()}</p>}</Show>
      <footer class="kos-dialog-foot">
        <Button variant="outline" onClick={props.close}>Cancel</Button>
        <Button disabled={busy() || !picked() || typed().trim() === ""} onClick={() => void watch()}>
          <span class="kos-truncate">{!picked() || name() === "" ? "Watch a folder" : `Watch “${name()}”`}</span>
        </Button>
      </footer>
    </>
  )
}

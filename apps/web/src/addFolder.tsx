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
import { type Away, awayIn, type Browsed, browseFolders, folderName, isQuestionOver, type Setup, setupIn, watchFolder } from "./folders.ts"
import { nameOf, objectById } from "./objects.ts"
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
//
// While a watched folder isn't at its place, the server asks whether the one picked is that folder.
// The question stands for the path it was asked about, and goes when the path changes. An answer that
// is refused leaves it standing, so "Watch" doesn't come back and add without an answer what the person
// said is the same folder. Nor does it add it once the path was typed again or the window opened anew: the
// server remembers that answer. A new, empty library asks for its setup instead, before its first folder.
function FolderChooser(props: { readonly close: () => void }): JSX.Element {
  const [shown, setShown] = createSignal<Browsed>()
  const [typed, setTyped] = createSignal("")
  const [picked, setPicked] = createSignal(false)
  const [refusal, setRefusal] = createSignal<string>()
  // The folders it may be; undefined while nothing is asked, and empty once it can be none of them.
  const [away, setAway] = createSignal<ReadonlyArray<Away>>()
  const [setup, setSetup] = createSignal<Setup>()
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
      setAway(undefined)
    } catch (error) {
      if (mine === asked) setRefusal(reasonOf(error))
    }
  }
  const pick = (path?: string) => {
    setPicked(true)
    void show(path)
  }
  onMount(() => void show())

  const watch = async (sameAs?: string | null) => {
    setBusy(true)
    const path = typed()
    const asked = away()
    try {
      await watchFolder(path.trim(), sameAs)
      props.close()
    } catch (error) {
      const folders = awayIn(error)
      const needed = setupIn(error)
      setSetup(needed)
      // The question, and why an answer to it was refused, say nothing of the path that is in the field by now.
      const isStale = typed() !== path
      if (!isStale) setAway(folders ?? (isQuestionOver(error) ? (asked ?? []).filter(({ folderId }) => folderId !== sameAs) : asked))
      const isSaid = folders !== undefined || needed !== undefined || (isStale && asked !== undefined)
      setRefusal(isSaid ? undefined : reasonOf(error))
    } finally {
      setBusy(false)
    }
  }
  const name = () => folderName(typed().trim())
  const press = () => !picked() || name() === "" ? "Watch a folder" : `Watch “${name()}”`
  const nameOfFolder = ({ folderId, path }: Away) => {
    const folder = objectById(folderId)
    return folder === undefined ? folderName(path) : nameOf(folder)
  }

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
            setAway(undefined)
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
      <Show when={setup()}>
        {(needed) => (
          <div role="alert" class="kos-dialog-setup">
            <p>
              <strong>Set up the owner and the graph first.</strong> This library is new and empty. Set these up before the first
              folder, so that every file is read with them from the start. It takes the four commands of the install guide, "First
              start", step 2. They ask no model and cost nothing.{" "}
              Still missing: {needed().missing.map((each) => `the ${each}`).join(", ")}.
            </p>
            <Copyable label="Graph folder" value={needed().graphFolder} />
            <Copyable label="Address" value={needed().mcp} />
            <p>Nothing was added. When it is done, press <strong>{press()}</strong> again.</p>
          </div>
        )}
      </Show>
      <div class="kos-dialog-questions">
        <For each={away()}>
          {(folder) => (
            <div role="alert" class="kos-dialog-question">
              <p>
                {`“${nameOfFolder(folder)}” isn't at its place any more. Is this the same folder? ` +
                  `${folder.found} of its ${folder.known} known ${folder.known === 1 ? "file is" : "files are"} here.`}
                <span>It was at {folder.path}</span>
              </p>
              <Button disabled={busy() || folder.found === 0} onClick={() => void watch(folder.folderId)}>Same folder</Button>
            </div>
          )}
        </For>
      </div>
      <footer class="kos-dialog-foot">
        <Button variant="outline" onClick={props.close}>Cancel</Button>
        <Show
          when={away() === undefined}
          fallback={<Button variant="outline" disabled={busy()} onClick={() => void watch(null)}>Another folder</Button>}
        >
          <Button disabled={busy() || !picked() || typed().trim() === ""} onClick={() => void watch()}>
            <span class="kos-truncate">{press()}</span>
          </Button>
        </Show>
      </footer>
    </>
  )
}

// A value that a command in a terminal takes, with a button that copies it.
function Copyable(props: { readonly label: string; readonly value: string }): JSX.Element {
  const [copied, setCopied] = createSignal(false)
  const copy = () => {
    void navigator.clipboard.writeText(props.value).then(() => {
      setCopied(true)
      setTimeout(() => setCopied(false), 2000)
    }, () => undefined)
  }
  return (
    <p class="kos-dialog-copy">
      <span>{props.label}: <code>{props.value}</code></span>
      <Button variant="outline" size="sm" aria-label={`Copy: ${props.label}`} onClick={copy}>{copied() ? "Copied" : "Copy"}</Button>
    </p>
  )
}

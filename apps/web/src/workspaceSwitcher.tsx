// The workspace switcher, the head of the sidebar (SPEC-102). It shows the current workspace's
// name as a menu button. The menu lists the server's workspaces, the current one marked, each a
// plain link to its address, so switching is a full page load (a page is bound to one workspace
// for its life, src/workspace.ts) and a middle click opens it in another tab; under each, its MCP
// address to copy; at the end, "New workspace…", a window that makes one and opens it.
//
// Before the list arrives, or when it can't be read, the head shows `Knowledge OS` for the
// default workspace and the ID for another.
import { Dialog } from "@kobalte/core/dialog"
import { DropdownMenu } from "@kobalte/core/dropdown-menu"
import { Check, ChevronsUpDown, Copy, Plus, X } from "lucide-solid"
import { createResource, createSignal, For, type JSX, Show } from "solid-js"
import { typedMark } from "./screen/typed.ts"
import { Button } from "./ui/button.tsx"
import { inputClass } from "./ui/input.ts"
import { workspace } from "./workspace.ts"
import { logoLetter, makeWorkspaceOnServer, workspaceList } from "./workspaces.ts"

const DEFAULT_NAME = "Knowledge OS"

const reasonOf = (error: unknown): string => error instanceof Error ? error.message : "Something went wrong."

export function WorkspaceSwitcher(): JSX.Element {
  const [list] = createResource(workspaceList)
  const [making, setMaking] = createSignal(false)
  const [copied, setCopied] = createSignal<string>()
  const name = () => {
    const current = list()?.find((entry) => entry.id === workspace.id)
    return current?.name ?? (workspace.isDefault ? DEFAULT_NAME : workspace.id)
  }
  const copy = (id: string, address: string) => {
    void navigator.clipboard.writeText(address).then(() => {
      setCopied(id)
      setTimeout(() => setCopied((now) => now === id ? undefined : now), 2000)
    }, () => undefined)
  }
  return (
    <>
      <DropdownMenu gutter={4} placement="bottom-start" onOpenChange={(open) => open || setCopied(undefined)}>
        <DropdownMenu.Trigger class="kos-control kos-ws-trigger" aria-label={`Workspace: ${name()}`}>
          <span class="kos-logo" aria-hidden="true">{logoLetter(name())}</span>
          <span class="kos-item-name">{name()}</span>
          <ChevronsUpDown size={14} aria-hidden="true" class="kos-option-more" />
        </DropdownMenu.Trigger>
        <DropdownMenu.Portal>
          <DropdownMenu.Content class="kos-menu kos-ws-menu">
            <DropdownMenu.Group>
              <DropdownMenu.GroupLabel class="kos-group-label">Workspaces</DropdownMenu.GroupLabel>
              <For
                each={list()}
                fallback={
                  <DropdownMenu.Item class="kos-option kos-menu-item" disabled>
                    <span class="kos-truncate">The list can't be read now.</span>
                  </DropdownMenu.Item>
                }
              >
                {(entry) => (
                  <>
                    {/* `rel="external"` keeps the router's click handler off the link: a workspace is
                        another page, loaded whole, not a route of this one (the router would take
                        it for its own when its base is "" or a prefix of the address). */}
                    <DropdownMenu.Item
                      as="a"
                      href={entry.address}
                      rel="external"
                      class="kos-option kos-menu-item"
                      aria-current={entry.id === workspace.id ? "true" : undefined}
                    >
                      <span class="kos-truncate">{entry.name}</span>
                      <Show when={entry.id === workspace.id}>
                        <Check size={16} aria-hidden="true" class="kos-option-more" />
                        <span class="sr-only">(current)</span>
                      </Show>
                    </DropdownMenu.Item>
                    <DropdownMenu.Item
                      class="kos-option kos-menu-item kos-ws-mcp"
                      closeOnSelect={false}
                      aria-label={`Copy the MCP address of ${entry.name}`}
                      onSelect={() => copy(entry.id, `${location.origin}${entry.mcp}`)}
                    >
                      <span class="kos-truncate">{`${location.origin}${entry.mcp}`}</span>
                      <Show when={copied() === entry.id} fallback={<Copy size={14} aria-hidden="true" class="kos-option-more" />}>
                        <span class="kos-option-more">Copied</span>
                      </Show>
                    </DropdownMenu.Item>
                  </>
                )}
              </For>
            </DropdownMenu.Group>
            <DropdownMenu.Separator class="kos-menu-rule" />
            <DropdownMenu.Item class="kos-option kos-menu-item" onSelect={() => setMaking(true)}>
              <Plus size={16} aria-hidden="true" />
              <span class="kos-truncate">New workspace…</span>
            </DropdownMenu.Item>
          </DropdownMenu.Content>
        </DropdownMenu.Portal>
      </DropdownMenu>
      {/* Outside the menu, so the announcement is made whether or not the menu is open. */}
      <span class="sr-only" role="status">{copied() === undefined ? "" : "MCP address copied"}</span>
      <Dialog open={making()} onOpenChange={setMaking}>
        <Dialog.Portal>
          <Dialog.Overlay class="kos-dialog-veil" />
          <div class="kos-dialog-place">
            <Dialog.Content class="kos-dialog">
              <NewWorkspace close={() => setMaking(false)} />
            </Dialog.Content>
          </div>
        </Dialog.Portal>
      </Dialog>
    </>
  )
}

// The window's content. The server makes the workspace and answers with its address; the page
// goes there at once, as a switch does. The server has what was typed by then, so the browser doesn't ask (src/screen/typed.ts).
function NewWorkspace(props: { readonly close: () => void }): JSX.Element {
  const [name, setName] = createSignal("")
  const [id, setId] = createSignal("")
  const [refusal, setRefusal] = createSignal<string>()
  const [busy, setBusy] = createSignal(false)
  const make = async () => {
    setBusy(true)
    setRefusal(undefined)
    try {
      const made = await makeWorkspaceOnServer(name().trim(), id().trim())
      location.assign(made.address)
    } catch (error) {
      setRefusal(reasonOf(error))
      setBusy(false)
    }
  }
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault()
        if (!busy() && name().trim() !== "") void make()
      }}
    >
      <header class="kos-dialog-head">
        <Dialog.Title class="kos-h2">New workspace</Dialog.Title>
        <Dialog.CloseButton class="kos-control kos-dialog-close" aria-label="Close">
          <X size={16} aria-hidden="true" />
        </Dialog.CloseButton>
      </header>
      <Dialog.Description class="kos-dialog-lede">
        A workspace is a Knowledge Lake of its own on this server: its files, notes and objects are kept apart from the
        others'.
      </Dialog.Description>
      <label class="kos-ws-field">
        <span>Name</span>
        <input
          class={`${inputClass} kos-ws-input`}
          autocomplete="off"
          data-typed={busy() ? undefined : typedMark(name())}
          value={name()}
          onInput={(event) => setName(event.currentTarget.value)}
        />
      </label>
      <label class="kos-ws-field">
        <span>ID (optional)</span>
        <input
          class={`${inputClass} kos-ws-input`}
          autocomplete="off"
          spellcheck={false}
          aria-describedby="kos-ws-id-hint"
          data-typed={busy() ? undefined : typedMark(id())}
          value={id()}
          onInput={(event) => setId(event.currentTarget.value)}
        />
      </label>
      <p id="kos-ws-id-hint" class="kos-hint">
        Lowercase letters, digits and dashes, up to 32. It is in the workspace's address. Left empty, the server chooses one.
      </p>
      <Show when={refusal()}>{(message) => <p role="alert" class="kos-error kos-dialog-error">{message()}</p>}</Show>
      <footer class="kos-dialog-foot">
        <Button variant="outline" onClick={props.close}>Cancel</Button>
        <Button type="submit" disabled={busy() || name().trim() === ""}>Create</Button>
      </footer>
    </form>
  )
}

// How the folders are doing that the server watches (src/folderStateWords.ts): on a folder's page what is wrong with it and how
// to try again, and above "Upload file" a line that names the folders files may be missing from. The server knows it, not the
// Lake, so the page asks for it when it opens and once a minute while it is seen. It says nothing while the server can't be
// reached: the page works without it.
import { A } from "@solidjs/router"
import { type Accessor, createSignal, For, type JSX, onCleanup, onMount, Show } from "solid-js"
import { folderName, watchFolder } from "./folders.ts"
import { type FolderReport, folderWords, isTroubled, readFolders } from "./folderStateWords.ts"
import { nameOf, objectById } from "./objects.ts"
import { objectPath } from "./paths.ts"
import { browserFetch } from "./replica.ts"
import { Button } from "./ui/button.tsx"
import { api } from "./workspace.ts"

const everyMs = 60_000
// While what the page says of a folder is about to change, but for no longer than this at a time.
const closely = { everyMs: 1_000, forMs: 30_000 }
// The server is reading the folder, or is about to, and the page doesn't say that all is well; or files of it are taken in soon.
const isAboutToChange = ({ looking, state, waitingCount }: FolderReport): boolean => (looking && state !== "watching") || waitingCount > 0

const createFolders = (): { readonly folders: Accessor<ReadonlyArray<FolderReport>>; readonly lookAgain: (folder: FolderReport) => Promise<void> } => {
  const [folders, setFolders] = createSignal<ReadonlyArray<FolderReport>>([], {
    equals: (before, after) => JSON.stringify(before) === JSON.stringify(after)
  })
  let timer: ReturnType<typeof setTimeout> | undefined
  let isOver = false
  // Until when the page asks closely; undefined while there is nothing to wait for.
  let until: number | undefined
  const ask = async () => {
    clearTimeout(timer)
    try {
      const response = await browserFetch(api("/folders"), { cache: "no-store", signal: AbortSignal.timeout(closely.forMs) })
      const answer = readFolders(await response.json())
      if (!isOver && answer !== undefined) setFolders(answer)
    } catch { /* the server can't be reached: what the page says stays */ }
    if (isOver || document.hidden) return
    until = folders().some(isAboutToChange) ? until ?? performance.now() + closely.forMs : undefined
    clearTimeout(timer)
    timer = setTimeout(() => void ask(), until !== undefined && performance.now() < until ? closely.everyMs : everyMs)
  }
  onMount(() => {
    const seen = () => { if (!document.hidden) void ask() }
    document.addEventListener("visibilitychange", seen)
    onCleanup(() => {
      isOver = true
      clearTimeout(timer)
      document.removeEventListener("visibilitychange", seen)
    })
    void ask()
  })
  return {
    folders,
    // As adding the folder does, by its path: the watch that runs looks now, and one that doesn't run is started.
    lookAgain: async ({ path }) => {
      if (path === null) return
      await watchFolder(path)
      until = performance.now() + closely.forMs
      await ask()
    }
  }
}

const nameOfFolder = ({ folderId, path }: FolderReport): string => {
  const folder = objectById(folderId)
  return folder === undefined ? folderName(path ?? "") : nameOf(folder)
}

// On the page of the folder `id`.
export function FolderState(props: { readonly id: string }): JSX.Element {
  const { folders, lookAgain } = createFolders()
  const [refusal, setRefusal] = createSignal<string>()
  const [busy, setBusy] = createSignal(false)
  const folder = () => folders().find((each) => each.folderId === props.id)
  const press = async (which: FolderReport) => {
    setBusy(true)
    setRefusal(undefined)
    try {
      await lookAgain(which)
    } catch (error) {
      setRefusal(error instanceof Error ? error.message : "Something went wrong.")
    } finally {
      setBusy(false)
    }
  }
  return (
    <Show when={folder()}>
      {(shown) => {
        const words = () => folderWords(shown(), nameOfFolder(shown()))
        return (
          <div class="kos-folder-state" classList={{ "kos-alert": isTroubled(shown()) }}>
            <div role="status" class="kos-folder-said">
              <p>{words().before}</p>
              <Show when={words().entries.length > 0}>
                <ul>
                  <For each={words().entries}>{(entry) => <li><code>{entry.path}</code>{entry.words}</li>}</For>
                  <Show when={words().more}>{(more) => <li>{more()}</li>}</Show>
                </ul>
              </Show>
              <Show when={words().after}>{(after) => <p>{after()}</p>}</Show>
            </div>
            <Show when={words().canLook}>
              <Button variant="outline" size="sm" disabled={busy()} onClick={() => void press(shown())}>Look again now</Button>
            </Show>
            <Show when={refusal()}>{(message) => <p role="alert" class="kos-error">{message()}</p>}</Show>
          </div>
        )
      }}
    </Show>
  )
}

// The line above "Upload file": which folders files may be missing from. Nothing while all is well.
export function FolderTrouble(): JSX.Element {
  const { folders } = createFolders()
  const isUnlisted = (folder: FolderReport) => folder.code === "list_unusable"
  const troubled = () => folders().filter((folder) => isTroubled(folder) && !isUnlisted(folder))
  return (
    <div role="status">
      <Show when={troubled().length > 0}>
        <p class="kos-error kos-upload-refusal">
          Files may be missing from{" "}
          <For each={troubled()}>
            {(folder, at) => (
              <>
                {at() === 0 ? "" : at() === troubled().length - 1 ? " and " : ", "}
                <A class="underline" href={objectPath(folder.folderId)}>“{nameOfFolder(folder)}”</A>
              </>
            )}
          </For>.
        </p>
      </Show>
      <Show when={folders().some(isUnlisted)}>
        <p class="kos-error kos-upload-refusal">The server can't read its list of folders. New files may be missing.</p>
      </Show>
    </div>
  )
}

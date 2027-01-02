// The app shell: two panes floating on the window, the sidebar on the left and the page on the
// right (`.kos-pane` in styles/shell.css). The sidebar has the workspace name, the section
// switcher under it (where Notion puts Home), the Library and the type tree, and the theme as a
// labelled row at the bottom. Objects are created on their type's page. The page has a breadcrumb
// bar on top and a centred column below.
import type { TypeId } from "./schema.ts"
import { A, type RouteSectionProps, useLocation } from "@solidjs/router"
import { Brain, ChevronRight, Cpu, Inbox, LibraryBig, Pickaxe, Search, Waypoints, X } from "lucide-solid"
import { createEffect, createResource, createSignal, For, type JSX, Match, on, onCleanup, onMount, Show, Switch } from "solid-js"
import { AppUpdateNotice } from "./appUpdate.tsx"
import { inboxSummary, usePendingCount } from "./inbox.ts"
import { DismissAlert } from "./commands/screen/index.ts"
import { CopyNotice } from "./copyNotice.tsx"
import { lakeFailure, lakeInMemory, lakeReady, lakeReceiving, lakeReplaced, lakeStopped, lakeUnsaved, lakeWaiting } from "./lake/runtime.ts"
import { closeOldCopyNotice, loadRestoredHistory, oldCopyNotice, servedInstallation, unsentHere } from "./lake/restored.ts"
import { type Notice, wording } from "./lake/oldCopy.ts"
import { anotherInstallation, confirmLoss, whyUnsent } from "./lake/stopped.ts"
import { workspace as currentWorkspace } from "./workspace.ts"
import { nameOf, objectById, shownTypeOf } from "./objects.ts"
import {
  GRAPH_VIEW_PATH,
  INBOX_PATH,
  isGraphViewPath,
  isInboxPath,
  isLibraryPath,
  isModelsPath,
  isSearchPath,
  LIBRARY_PATH,
  MODELS_PATH,
  objectIdInPath,
  pageOfPath,
  SEARCH_PATH,
  typeIdInPath,
  typePath
} from "./paths.ts"
import { subtypesOf, typeById } from "./schema.ts"
import { dispatch } from "./screen/CommandBus.ts"
import { alertMessage } from "./screen/tab.ts"
import { StorageNotice } from "./storageNotice.tsx"
import { ThemeSwitch } from "./ThemeSwitch.tsx"
import { ancestorsOf } from "./typeTree.ts"
import { TypeTile } from "./typeMarks.tsx"
import { pathInWorkspace } from "./workspace.ts"
import { WorkspaceSwitcher } from "./workspaceSwitcher.tsx"

// The section switcher, a switch (`.kos-segments`, which every tab bar shares). The
// current section shows its icon and short name and
// links to its main page; "Knowledge" is short for the Knowledge Lake, whose full name is in the
// tooltip. Quarries doesn't exist yet: it stays focusable so its tooltip can be reached, and
// pressing it does nothing.
function SectionSwitcher() {
  return (
    <div role="group" aria-label="Sections" class="kos-segments kos-switcher">
      <A href="/" end class="kos-segment kos-segment-on" title="Knowledge Lake">
        <Brain size={16} aria-hidden="true" />
        Knowledge
      </A>
      <button
        type="button"
        aria-disabled="true"
        class="kos-segment kos-switcher-off"
        title="Quarries (not available yet)"
        aria-label="Quarries (not available yet)"
      >
        <Pickaxe size={16} aria-hidden="true" />
      </button>
    </div>
  )
}

// A subtype is indented by its parent's tile and the gap, so its tile sits under the parent's
// name.
function TypeTree(props: { readonly parentId: TypeId | null; readonly labelledBy?: string }) {
  return (
    <ul class="kos-list" classList={{ "kos-list-nested": props.parentId !== null }} aria-labelledby={props.labelledBy}>
      <For each={subtypesOf(props.parentId)}>
        {(type) => (
          <li>
            {/* Without `end`, so the type stays marked on its Settings tab, as the Library does. */}
            <A href={typePath(type.id)} class="kos-item" activeClass="kos-item-current" inactiveClass="">
              <TypeTile type={type} size="sm" />
              <span class="kos-item-name">{type.name}</span>
            </A>
            <Show when={subtypesOf(type.id).length > 0}>
              <TypeTree parentId={type.id} />
            </Show>
          </li>
        )}
      </For>
    </ul>
  )
}

function Separator() {
  return <ChevronRight size={14} class="kos-crumb-sep" aria-hidden="true" />
}

// Where the page is: the Knowledge Lake, then the Library, or a type's ancestors and the type,
// then, on an object's page, the object under its type. The search page shows "Search". The Library's tabs show which tab is
// open, so the breadcrumb stops at the Library.
function Breadcrumb() {
  const location = useLocation()
  // The router's pathname includes the workspace's base; the paths of the app don't.
  const pathname = () => pathInWorkspace(location.pathname)
  const object = () => {
    const id = objectIdInPath(pathname())
    return id === undefined || !lakeReady() ? undefined : objectById(id)
  }
  const current = () => {
    const id = typeIdInPath(pathname()) ?? shownTypeOf(object()?.typeIds ?? [])
    return id === undefined ? undefined : typeById(id)
  }
  return (
    <nav aria-label="Breadcrumb" class="kos-crumbs">
      <ol>
        <li>
          <A href="/" end class="kos-crumb">
            <Brain size={14} aria-hidden="true" />
            Knowledge Lake
          </A>
        </li>
        <Show when={isSearchPath(pathname())}>
          <li>
            <Separator />
            <span class="kos-crumb" aria-current="page">
              <Search size={14} aria-hidden="true" />
              Search
            </span>
          </li>
        </Show>
        <Show when={isModelsPath(pathname())}>
          <li>
            <Separator />
            <span class="kos-crumb" aria-current="page">
              <Cpu size={14} aria-hidden="true" />
              Models
            </span>
          </li>
        </Show>
        <Show when={isGraphViewPath(pathname())}>
          <li>
            <Separator />
            <span class="kos-crumb" aria-current="page">
              <Waypoints size={14} aria-hidden="true" />
              Graph
            </span>
          </li>
        </Show>
        <Show when={isInboxPath(pathname())}>
          <li>
            <Separator />
            <span class="kos-crumb" aria-current="page">
              <Inbox size={14} aria-hidden="true" />
              Inbox
            </span>
          </li>
        </Show>
        <Show when={isLibraryPath(pathname())}>
          <li>
            <Separator />
            <span class="kos-crumb" aria-current="page">
              <LibraryBig size={14} aria-hidden="true" />
              Library
            </span>
          </li>
        </Show>
        <Show when={current()}>
          {(type) => (
            <>
              <For each={ancestorsOf(type())}>
                {(ancestor) => (
                  <li>
                    <Separator />
                    <A href={typePath(ancestor.id)} class="kos-crumb" title={ancestor.name}>
                      <TypeTile type={ancestor} size="xs" />
                      <span class="kos-truncate">{ancestor.name}</span>
                    </A>
                  </li>
                )}
              </For>
              <li>
                <Separator />
                <Show
                  when={object() === undefined}
                  fallback={
                    <A href={typePath(type().id)} class="kos-crumb" title={type().name}>
                      <TypeTile type={type()} size="xs" />
                      <span class="kos-truncate">{type().name}</span>
                    </A>
                  }
                >
                  <span class="kos-crumb" aria-current="page" title={type().name}>
                    <TypeTile type={type()} size="xs" />
                    <span class="kos-truncate">{type().name}</span>
                  </span>
                </Show>
              </li>
            </>
          )}
        </Show>
        <Show when={object()}>
          {(shown) => (
            <li>
              <Separator />
              <span class="kos-crumb" aria-current="page" title={nameOf(shown())}>
                <span class="kos-truncate">{nameOf(shown())}</span>
              </span>
            </li>
          )}
        </Show>
      </ol>
    </nav>
  )
}

// The pages scroll inside the main pane, not the window, so the browser doesn't bring a page to
// its top. Each new page starts at its top here: a file opened from far down a long list of
// files would otherwise open scrolled past its name. The tabs of a folder's files, under its
// sheet, are no new page (src/paths.ts, `pageOfPath`), so opening one leaves the page where it is.
export function Layout(props: RouteSectionProps) {
  const location = useLocation()
  const pending = usePendingCount()
  // The count of pending entries beside the Inbox item (src/inbox.ts): asked while the app is open.
  onMount(() => onCleanup(inboxSummary().open()))
  let scroller: HTMLDivElement | undefined
  createEffect(on(() => pageOfPath(pathInWorkspace(location.pathname)), () => scroller?.scrollTo(0, 0), { defer: true }))
  return (
    <div class="kos-shell">
      <nav aria-label="Sidebar" class="kos-pane kos-side">
        <div class="kos-workspace">
          <WorkspaceSwitcher />
        </div>
        <SectionSwitcher />
        <div class="kos-side-scroll">
          <ul class="kos-list">
            <li>
              <A href={SEARCH_PATH} class="kos-item" activeClass="kos-item-current" inactiveClass="">
                <Search size={18} aria-hidden="true" />
                <span class="kos-item-name">Search</span>
              </A>
            </li>
            <li>
              {/* Without `end`, so the item is marked on every tab. The router writes
                  aria-current only on an exact match, so the mark is a class. */}
              <A href={LIBRARY_PATH} class="kos-item" activeClass="kos-item-current" inactiveClass="">
                <LibraryBig size={18} aria-hidden="true" />
                <span class="kos-item-name">Library</span>
              </A>
            </li>
            <li>
              <A href={MODELS_PATH} class="kos-item" activeClass="kos-item-current" inactiveClass="">
                <Cpu size={18} aria-hidden="true" />
                <span class="kos-item-name">Models</span>
              </A>
            </li>
            <li>
              <A href={GRAPH_VIEW_PATH} class="kos-item" activeClass="kos-item-current" inactiveClass="">
                <Waypoints size={18} aria-hidden="true" />
                <span class="kos-item-name">Graph</span>
              </A>
            </li>
            <li>
              <A href={INBOX_PATH} class="kos-item" activeClass="kos-item-current" inactiveClass="">
                <Inbox size={18} aria-hidden="true" />
                <span class="kos-item-name">Inbox</span>
                <Show when={(pending() ?? 0) > 0}>
                  <span class="kos-badge" aria-label={`${pending()} pending`}>{pending()}</span>
                </Show>
              </A>
            </li>
          </ul>
          <Show when={subtypesOf(null).length > 0}>
            <p id="kos-types-label" class="kos-group">Types</p>
            <TypeTree parentId={null} labelledBy="kos-types-label" />
          </Show>
        </div>
        <ThemeSwitch class="kos-theme" showName />
      </nav>
      <div class="kos-pane kos-main">
        <StorageNotice />
        <header class="kos-bar">
          <Breadcrumb />
        </header>
        {/* Both can be there at once. Together they leave the page half of the height, and scroll beyond that. */}
        <div class="max-h-[50dvh] flex-none overflow-y-auto">
          <AppUpdateNotice inMemory={lakeInMemory()} />
          <CopyNotice />
        </div>
        <div class="kos-scroll" ref={scroller}>
          <main class="kos-page">
            <LakeGate>{props.children}</LakeGate>
          </main>
        </div>
      </div>
    </div>
  )
}

// A press moves the focus, and on a stopped store the screen takes it back to where it was and scrolls there
// (screen/element.ts): a button of the alert would leave from under the pointer before the click. So a press on one leaves the
// focus alone, and one that waits is marked `aria-disabled`: a disabled one gets no press event, so the page would move again.
const keepFocus = (event: MouseEvent) => event.preventDefault()

// What a page says and offers that stopped because the server has another history than this browser's copy: `why`, and
// "Load restored history". That deletes the copy, which can't be undone, so the button only asks, and a second one deletes.
// The first stays where it is meanwhile, without effect, so a double click can't reach the second. Changes the server never
// took are told before any press. When the server has become another installation, a press only reloads, and the page says so.
function RestoredHistory(props: { readonly why: string }) {
  const [switched, setSwitched] = createSignal(false)
  const [unsent, setUnsent] = createSignal<Notice>()
  const [asking, setAsking] = createSignal(false)
  const [loading, setLoading] = createSignal(false)
  onMount(() => {
    void servedInstallation().then((served) => setSwitched(served === "another"))
    void unsentHere(currentWorkspace).then(setUnsent)
  })
  const load = async (confirmed?: Notice) => {
    if (loading()) return
    setLoading(true)
    try {
      const done = await loadRestoredHistory(currentWorkspace, confirmed)
      if (done === "reload") location.reload()
      else if (done === "offline") window.alert("Cannot verify the installation. Try again when the server is running.")
      else if (done === "busy") window.alert("Close the other tabs of Knowledge OS, then press the button again.")
      else {
        // The copy changed after the question: its new number is shown and the question closed, so that a second press of a
        // double click, or a held Enter, doesn't confirm what nobody has read.
        setUnsent(done)
        setAsking(confirmed === undefined)
        setSwitched(false)
      }
    } catch (error) {
      console.error("This browser's copy couldn't be removed", error)
      window.alert("This browser couldn't remove its copy, and a part of it may be gone. Reload the page and try again.")
    } finally {
      setLoading(false)
    }
  }
  return (
    <Show
      when={!switched()}
      fallback={<><p>{anotherInstallation(lakeUnsaved())}</p><button type="button" onMouseDown={keepFocus} onClick={() => void load()}>Reload</button></>}
    >
      <p>{props.why}</p>
      <Show when={unsent() && whyUnsent(unsent()!)}>{(why) => <p>{why()}</p>}</Show>
      <button type="button" class="aria-disabled:opacity-60" aria-disabled={asking()} onMouseDown={keepFocus} onClick={() => { if (!asking()) void load() }}>Load restored history</button>
      <Show when={asking() && unsent()}>
        {(found) => (
          <>
            <p>{confirmLoss(found())}</p>
            <button type="button" onMouseDown={keepFocus} onClick={() => void load(found())}>Delete and load the restored history</button>
            <button type="button" onMouseDown={keepFocus} onClick={() => setAsking(false)}>Keep this copy</button>
          </>
        )}
      </Show>
    </Show>
  )
}

// The pages read the Lake synchronously, so they are drawn only once this browser's copy is
// open. Opening it can fail where the browser lacks what LiveStore needs (OPFS, Web Locks,
// WebAssembly), or when it can't read the saved copy (src/lake/stopped.ts, `whyFailed`, says
// which in words). In a private window it opens in memory, and a reload loses everything, so the
// page says so above every page. Above them too, the tab's alert: a refusal that no field could
// show, such as a value that couldn't be removed, or a bug (src/screen/CommandBus.ts).
// A page that stays at opening waits for another one of this browser: a tab of the version before an update, or in Safari a shared worker that
// the browser was just ending. Neither a reload nor a new window helps then, so the page says what does.
const LONG_MS = 20_000
function LakeGate(props: { readonly children: JSX.Element }) {
  const [prior] = createResource(() => oldCopyNotice(currentWorkspace))
  const [closed, setClosed] = createSignal(false)
  const [long, setLong] = createSignal(false)
  const timer = setTimeout(() => setLong(true), LONG_MS)
  onCleanup(() => clearTimeout(timer))
  return (
    <Switch>
      <Match when={!lakeReady() && lakeFailure() === undefined}>
        <p class="kos-empty">Opening the Knowledge Lake…</p>
        <Show when={lakeReceiving()} fallback={
          <Show when={long()}>
            <p class="kos-hint" role="status">
              This takes longer than usual. Another window of Knowledge OS may be in the way. Copy what you typed there, close every window and tab
              of Knowledge OS in this browser, then open it again. If it still takes long with no other window open, leave this page open: a large
              library can need some minutes after an update.
            </p>
          </Show>
        }>
          <p class="kos-hint">
            This browser is getting the Lake from the server for the first time, so the server has to be running.
          </p>
        </Show>
      </Match>
      <Match when={lakeFailure()}>
        {(message) => (
          <div role="alert" class="kos-alert">
            <p>{message()}</p>
          </div>
        )}
      </Match>
      <Match when={lakeReady()}>
        <Show when={closed() || lakeWaiting() !== undefined ? undefined : prior()}>
          {(notice) => (
            <div role="status" class="kos-alert">
              <p>{wording(notice())}</p>
              <button type="button" onClick={() => { closeOldCopyNotice(notice()); setClosed(true) }}>Close</button>
            </div>
          )}
        </Show>
        <Show when={lakeStopped()}>
          {(message) => (
            <div role="alert" class="kos-alert">
              <Show when={lakeReplaced()} fallback={<><p>{message()}</p><button type="button" onMouseDown={keepFocus} onClick={() => location.reload()}>Reload</button></>}>
                <RestoredHistory why={message()} />
              </Show>
            </div>
          )}
        </Show>
        <Show when={lakeWaiting()}>
          {(message) => (
            <div role="alert" class="kos-alert">
              <p>{message()}</p>
            </div>
          )}
        </Show>
        <Show when={lakeInMemory()}>
          <div role="alert" class="kos-alert">
            <p>This browser isn't saving the Knowledge Lake, as in a private window. Everything here is lost when the page reloads.</p>
          </div>
        </Show>
        <Show when={alertMessage()}>
          {(message) => (
            <div role="alert" class="kos-alert">
              <p>{message()}</p>
              <button type="button" class="kos-alert-close" aria-label="Dismiss" title="Dismiss" onClick={() => dispatch(new DismissAlert())}>
                <X size={14} aria-hidden="true" />
              </button>
            </div>
          )}
        </Show>
        {props.children}
      </Match>
    </Switch>
  )
}

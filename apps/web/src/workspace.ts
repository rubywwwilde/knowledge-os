// The workspace this tab belongs to. One server holds several workspaces, each a Lake of its own
// (SPEC-102): the default at `/`, the others at `/w/<id>/`. The page reads its workspace from the
// address once, when it loads, and keeps it for its life: switching is a full page load to the
// other workspace's address (src/workspaceSwitcher.tsx). Every call of the server goes through
// `api`, the router's `base` is `base`, and a reading of the router's pathname goes through
// `pathInWorkspace` before the predicates of src/paths.ts.
import { firstSpaceId, workspaceStoreId } from "@knowledge-os/lake/LakeStore"

export const DEFAULT_WORKSPACE = "default"

const inAddress = /^\/w\/([a-z0-9-]{1,32})(\/|$)/

export interface Workspace {
  readonly id: string
  // Whether this is the server's default workspace, whether the page is at `/` or at `/w/default/`.
  readonly isDefault: boolean
  // Whether the address is under `/w` but names no possible workspace (`/w`, `/w/Default/`,
  // `/w/%61/`): such a page opens no Lake, not even the default's (src/index.tsx).
  readonly malformed: boolean
  // "" at `/`, `/w/<id>` otherwise (the default at `/w/default/` included).
  readonly base: string
  // A server path of this workspace: `/content/x` becomes `/w/<id>/content/x` outside the default.
  readonly api: (path: string) => string
  // The router's pathname with the base cut off; a path outside the base is returned as it is.
  readonly pathInWorkspace: (pathname: string) => string
  // The LiveStore store ID: the default's is the one a browser has always had.
  readonly storeId: string
  // What the sync backend is told when it connects; none for the default.
  readonly syncPayload: { readonly workspace: string } | undefined
}

export const makeWorkspace = (pathname: string): Workspace => {
  const found = inAddress.exec(pathname)?.[1]
  const id = found ?? DEFAULT_WORKSPACE
  const isDefault = id === DEFAULT_WORKSPACE
  const base = found === undefined ? "" : `/w/${found}`
  return {
    id,
    isDefault,
    malformed: found === undefined && (pathname === "/w" || pathname.startsWith("/w/")),
    base,
    api: (path) => `${base}${path}`,
    pathInWorkspace: (current) => {
      if (base === "") return current
      if (current === base) return "/"
      return current.startsWith(`${base}/`) ? current.slice(base.length) : current
    },
    storeId: isDefault ? firstSpaceId : workspaceStoreId(id),
    syncPayload: isDefault ? undefined : { workspace: id }
  }
}

// The workspace of this page. Outside a page (the unit tests in Node) it is the default.
export const workspace: Workspace = makeWorkspace(typeof location === "undefined" ? "/" : location.pathname)

export const { api, base, pathInWorkspace } = workspace

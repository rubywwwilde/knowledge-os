// The app's paths, so the pages and the navigation build and read them the same way. App.tsx
// declares the matching routes.

// The Library and its tabs. `/library` alone, and `/schema` from before the Library, go to the
// Types tab.
export const LIBRARY_PATH = "/library"
export const LIBRARY_TYPES_PATH = "/library/types"
export const LIBRARY_PROPERTIES_PATH = "/library/properties"

export const isLibraryPath = (pathname: string): boolean => /^\/library(\/|$)/.test(pathname)

// A type's page opens on its Objects tab; its Settings tab has its own address.
export const typePath = (id: string): string => `/types/${id}`
export const typeSettingsPath = (id: string): string => `/types/${id}/settings`

// The ID in the path of a type's page, on either tab, otherwise undefined. For parts of a layout
// that sit outside the route and so can't read its parameters, such as a breadcrumb.
export const typeIdInPath = (pathname: string): string | undefined =>
  /^\/types\/([^/]+)(?:\/settings)?\/?$/.exec(pathname)?.[1]

export const objectPath = (id: string): string => `/objects/${id}`

export const objectIdInPath = (pathname: string): string | undefined => /^\/objects\/([^/]+)\/?$/.exec(pathname)?.[1]

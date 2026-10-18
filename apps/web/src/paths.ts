// The app's paths, so the pages and the navigation build and read them the same way. App.tsx
// declares the matching routes.

// The Library and its tabs. `/library` alone, and `/schema` from before the Library, go to the
// Types tab.
export const LIBRARY_PATH = "/library"
export const LIBRARY_TYPES_PATH = "/library/types"
export const LIBRARY_PROPERTIES_PATH = "/library/properties"

export const isLibraryPath = (pathname: string): boolean => /^\/library(\/|$)/.test(pathname)

export const typePath = (id: string): string => `/types/${id}`

// The ID in a type page's path, otherwise undefined. For parts of a layout that sit outside the
// route and so can't read its parameters, such as a breadcrumb.
export const typeIdInPath = (pathname: string): string | undefined => /^\/types\/([^/]+)\/?$/.exec(pathname)?.[1]

import { lazy } from "solid-js"
import { Navigate, Route, Router, type RouteSectionProps } from "@solidjs/router"
import { Layout } from "./Layout.tsx"
import { LibraryPage, PropertiesTab, TypesTab } from "./library.tsx"
import { ObjectPage } from "./objectPage.tsx"
import { LakePage, NotFoundPage, TypeObjectsTab, TypePage, TypeSettingsTab } from "./pages.tsx"
import { InboxPage } from "./inboxPage.tsx"
import { ModelsPage } from "./modelsPage.tsx"
import { GRAPH_VIEW_PATH, INBOX_PATH, LIBRARY_PATH, LIBRARY_TYPES_PATH, MODELS_PATH, OBJECT_TABS, SEARCH_PATH } from "./paths.ts"
import { SearchPage } from "./searchPage.tsx"
import { createTheme, ThemeProvider } from "./theme.ts"
import { base } from "./workspace.ts"

// Sigma, graphology and ForceAtlas2 load with the Graph page, not with every page.
const GraphPage = lazy(() => import("./graphView/graphPage.tsx").then((module) => ({ default: module.GraphPage })))

// Replaces the address in the history, so Back skips the redirect.
function ToLibraryTypes() {
  return <Navigate href={LIBRARY_TYPES_PATH} />
}

function Root(props: RouteSectionProps) {
  const theme = createTheme()
  return (
    <ThemeProvider value={theme}>
      <Layout {...props} />
    </ThemeProvider>
  )
}

// The router's base is the workspace's (src/workspace.ts), so the links below stay as written.
export function App() {
  return (
    <Router root={Root} base={base}>
      <Route path="/" component={LakePage} />
      <Route path={SEARCH_PATH} component={SearchPage} />
      <Route path={MODELS_PATH} component={ModelsPage} />
      <Route path={GRAPH_VIEW_PATH} component={GraphPage} />
      <Route path={INBOX_PATH} component={InboxPage} />
      <Route path={LIBRARY_PATH} component={LibraryPage}>
        <Route path="/" component={ToLibraryTypes} />
        <Route path="/types" component={TypesTab} />
        <Route path="/properties" component={PropertiesTab} />
      </Route>
      <Route path="/schema" component={ToLibraryTypes} />
      <Route path="/types/:id" component={TypePage}>
        <Route path="/" component={TypeObjectsTab} />
        <Route path="/settings" component={TypeSettingsTab} />
      </Route>
      {/* One route for both tabs of a folder's files, so the page stays as it is when the tab
          changes: a name being edited keeps its draft and focus. */}
      <Route path="/objects/:id/:tab?" matchFilters={{ tab: OBJECT_TABS }} component={ObjectPage} />
      <Route path="*" component={NotFoundPage} />
    </Router>
  )
}

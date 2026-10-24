import { Navigate, Route, Router, type RouteSectionProps } from "@solidjs/router"
import { Layout } from "./Layout.tsx"
import { LibraryPage, PropertiesTab, TypesTab } from "./library.tsx"
import { ObjectPage } from "./objectPage.tsx"
import { LakePage, NotFoundPage, TypeObjectsTab, TypePage, TypeSettingsTab } from "./pages.tsx"
import { LIBRARY_PATH, LIBRARY_TYPES_PATH } from "./paths.ts"
import { createTheme, ThemeProvider } from "./theme.ts"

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

export function App() {
  return (
    <Router root={Root}>
      <Route path="/" component={LakePage} />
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
      <Route path="/objects/:id" component={ObjectPage} />
      <Route path="*" component={NotFoundPage} />
    </Router>
  )
}

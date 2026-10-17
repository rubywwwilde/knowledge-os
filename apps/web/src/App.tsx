import { Route, Router, type RouteSectionProps } from "@solidjs/router"
import { Layout } from "./Layout.tsx"
import { LakePage, NotFoundPage, SchemaPage, TypePage } from "./pages.tsx"
import { createTheme, ThemeProvider } from "./theme.ts"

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
      <Route path="/schema" component={SchemaPage} />
      <Route path="/types/:id" component={TypePage} />
      <Route path="*" component={NotFoundPage} />
    </Router>
  )
}

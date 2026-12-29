import { lazy, Suspense, type ReactNode } from 'react'
import { Link, RouterProvider, useRouter } from './lib/router'
import { UiProvider } from './lib/ui-store'
import { AuthProvider, useAuth } from './lib/auth'
import { Shell } from './components/Shell'
import { EvidenceDrawer } from './components/EvidenceDrawer'
import { Page } from './components/site'
import { Loading } from './components/ui'
import Overview from './views/Overview'
import Login, { ChangePassword, ResetPassword } from './views/Login'

const Companies = lazy(() => import('./views/Companies'))
const Company = lazy(() => import('./views/Company'))
const Merge = lazy(() => import('./views/Merge'))
const Needs = lazy(() => import('./views/Needs'))
const Leads = lazy(() => import('./views/Leads'))
const Territory = lazy(() => import('./views/Territory'))
const Radar = lazy(() => import('./views/Radar'))
const DataView = lazy(() => import('./views/Data'))
const Robots = lazy(() => import('./views/Robots'))
const Leaving = lazy(() => import('./views/Leaving'))
const Sources = lazy(() => import('./views/Sources'))
const QuoteView = lazy(() => import('./views/Quote'))
const QuoteList = lazy(() => import('./views/Quote').then((m) => ({ default: m.QuoteList })))
const Privacy = lazy(() => import('./views/Privacy'))

const Missing = ({ text }: { text: string }) => <Page title={text}><Link to="/" className="btn-primary">Back to the overview</Link></Page>

function Routes() {
  const { path, search } = useRouter()
  const { can } = useAuth()
  const [, first, second] = path.split('/')
  const id = Number(second) || null
  const screens: Record<string, ReactNode> = {
    '': <Overview />, 'index.html': <Overview />, companies: id ? <Company key={id} id={id} /> : <Companies />, merge: <Merge />, needs: <Needs />, leads: <Leads key={search.get('open') ?? ''} />, territory: <Territory />, radar: <Radar />, data: <DataView />,
    robots: <Robots />, leaving: <Leaving />, sources: <Sources />, quotes: id ? <QuoteView key={id} id={id} /> : <QuoteList />,
    privacy: can('privacy:manage') ? <Privacy /> : <Missing text="Your role does not include this screen" />, account: <ChangePassword />,
  }
  return screens[first] ?? <Missing text="Page not found" />
}

function Gate() {
  const { me, loading } = useAuth()
  const { path } = useRouter()
  if (path.startsWith('/reset-password')) return <ResetPassword />
  if (loading) return <div className="grid min-h-screen place-items-center"><Loading label="Starting" /></div>
  if (!me) return <Login />
  if (me.user.must_change_password) return <ChangePassword forced />
  if (path.startsWith('/account/password')) return <ChangePassword />
  return <><Shell><Suspense fallback={<Loading label="Opening" />}><Routes /></Suspense></Shell><EvidenceDrawer /></>
}

export default function App() {
  return <RouterProvider><UiProvider><AuthProvider><Gate /></AuthProvider></UiProvider></RouterProvider>
}

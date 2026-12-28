import { lazy, Suspense } from 'react'
import { RouterProvider, useRouter } from './lib/router'
import { UiProvider } from './lib/ui-store'
import { AuthProvider, useAuth } from './lib/auth'
import { Shell } from './components/Shell'
import { CommandPalette } from './components/CommandPalette'
import { EvidenceDrawer } from './components/EvidenceDrawer'
import CommandCenter from './views/CommandCenter'
import Today from './views/Today'
import Ask from './views/Ask'
import Meet from './views/Meet'
import Plan from './views/Plan'
import { QuoteList, QuoteNew, QuoteView } from './views/Quotes'
import { OrderList, OrderView } from './views/Orders'
import AccountBriefs from './views/AccountBriefs'
import Territory from './views/Territory'
import Leads from './views/Leads'
import Signals from './views/Signals'
import Resolution from './views/Resolution'
import Ingest from './views/Ingest'
import Login, { ChangePassword, ResetPassword } from './views/Login'
import { Empty, Loading } from './components/ui'
import { Link } from './lib/router'

// Heavier, less-frequent screens load on demand.
const KnowledgeGraph = lazy(() => import('./views/KnowledgeGraph'))
const Imports = lazy(() => import('./views/Imports'))
const Integrations = lazy(() => import('./views/Integrations'))
const AuditLog = lazy(() => import('./views/AuditLog'))
const Users = lazy(() => import('./views/Users'))
const Proof = lazy(() => import('./views/Proof'))
const Privacy = lazy(() => import('./views/Privacy'))
const SystemSettings = lazy(() => import('./views/SystemSettings'))

function Forbidden() {
  return <Empty>Your role does not include this screen. <Link to="/" className="text-cobalt underline">Back to Today</Link></Empty>
}

function Routes() {
  const { path, search } = useRouter()
  const { can } = useAuth()
  const gate = (perm: string, el: React.ReactNode) => (can(perm) ? el : <Forbidden />)
  const idIn = (n: number) => { const id = Number(path.split('/')[n]); return Number.isFinite(id) && id > 0 ? id : null }
  if (path === '/' || path === '/index.html') return <Today />
  if (path.startsWith('/ask')) return <Ask />
  if (path.startsWith('/meet')) return idIn(2) ? <Meet key={path} id={idIn(2)!} /> : <Ask />
  if (path.startsWith('/plan')) return <Plan />
  if (path.startsWith('/quotes/new')) return <QuoteNew key={search.get('account') ?? ''} />
  if (path.startsWith('/quotes')) return idIn(2) ? <QuoteView id={idIn(2)!} /> : <QuoteList />
  if (path.startsWith('/orders')) return idIn(2) ? <OrderView key={path} id={idIn(2)!} /> : <OrderList />
  if (path.startsWith('/command')) return <CommandCenter />
  if (path.startsWith('/proof')) return <Proof />
  if (path.startsWith('/privacy')) return gate('privacy:manage', <Privacy />)
  if (path.startsWith('/graph')) return <KnowledgeGraph />
  if (path.startsWith('/briefs')) {
    return <AccountBriefs accountId={idIn(2)} />
  }
  if (path.startsWith('/territory')) return <Territory />
  if (path.startsWith('/leads')) return <Leads />
  if (path.startsWith('/signals')) return <Signals />
  if (path.startsWith('/resolution')) return gate('audit:view', <Resolution />)
  if (path.startsWith('/ingest')) return gate('records:import', <Ingest />)
  if (path.startsWith('/imports')) return gate('records:import', <Imports />)
  if (path.startsWith('/integrations')) return gate('connectors:manage', <Integrations />)
  if (path.startsWith('/audit')) return gate('audit:view', <AuditLog />)
  if (path.startsWith('/users')) return gate('users:manage', <Users />)
  if (path.startsWith('/settings')) return gate('system:admin', <SystemSettings />)
  if (path.startsWith('/account/password')) return <ChangePassword />
  return <Empty>Page not found. <Link to="/" className="text-cobalt underline">Back to Today</Link></Empty>
}

function Gate() {
  const { me, loading } = useAuth()
  const { path } = useRouter()
  if (path.startsWith('/reset-password')) return <ResetPassword />
  if (loading) return <div className="grid min-h-screen place-items-center"><Loading label="Starting SUTRA" /></div>
  if (!me) return <Login />
  if (me.user.must_change_password) return <ChangePassword forced />
  return (
    <>
      <Shell>
        <Suspense fallback={<Loading label="Loading screen" />}>
          <Routes />
        </Suspense>
      </Shell>
      <CommandPalette />
      <EvidenceDrawer />
    </>
  )
}

export default function App() {
  return (
    <RouterProvider>
      <UiProvider>
        <AuthProvider>
          <Gate />
        </AuthProvider>
      </UiProvider>
    </RouterProvider>
  )
}

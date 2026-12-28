import { useEffect, useState, type ReactNode } from 'react'
import {
  Activity, BadgeCheck, Briefcase, ChevronLeft, ChevronRight, Command, FileUp, ListTodo, MapPin, Receipt, Scale, Search, UserX, FlaskConical, Gauge, History, KeyRound, LogOut, Map, Menu, Moon, Network,
  Plug, RotateCcw, Settings, ShieldCheck, Sun, Target, UserCog, X, Zap, CheckCircle2, AlertTriangle, XCircle, PlayCircle, Truck,
} from 'lucide-react'
import { Link, useRouter } from '../lib/router'
import { useUi } from '../lib/ui-store'
import { bumpData, post, useApi } from '../lib/api'
import { useAuth } from '../lib/auth'
import { ConfirmDialog, cx } from './ui'

interface NavEntry { to: string; label: string; icon: typeof Gauge; perm: string; group: string }

export const NAV: NavEntry[] = [
  { to: '/', label: 'Today', icon: ListTodo, perm: 'accounts:view', group: 'Sell' },
  { to: '/ask', label: 'Ask', icon: Search, perm: 'accounts:view', group: 'Sell' },
  { to: '/plan', label: 'Visit plan', icon: MapPin, perm: 'accounts:view', group: 'Sell' },
  { to: '/quotes', label: 'Quotes', icon: Receipt, perm: 'accounts:view', group: 'Sell' },
  { to: '/orders', label: 'Orders', icon: Truck, perm: 'accounts:view', group: 'Sell' },
  { to: '/briefs', label: 'Accounts', icon: Briefcase, perm: 'accounts:view', group: 'Explore' },
  { to: '/territory', label: 'Territory', icon: Map, perm: 'accounts:view', group: 'Explore' },
  { to: '/leads', label: 'Find new customers', icon: Target, perm: 'accounts:view', group: 'Explore' },
  { to: '/signals', label: 'Next needs', icon: Zap, perm: 'accounts:view', group: 'Explore' },
  { to: '/graph', label: 'Knowledge graph', icon: Network, perm: 'accounts:view', group: 'Explore' },
  { to: '/command', label: 'Overview', icon: Gauge, perm: 'accounts:view', group: 'Explore' },
  { to: '/proof', label: 'Proof', icon: Scale, perm: 'accounts:view', group: 'Trust' },
  { to: '/resolution', label: 'Matching review', icon: ShieldCheck, perm: 'audit:view', group: 'Trust' },
  { to: '/ingest', label: 'Live data test', icon: FlaskConical, perm: 'records:import', group: 'Trust' },
  { to: '/privacy', label: 'Delete a person', icon: UserX, perm: 'privacy:manage', group: 'Trust' },
]

export const ADMIN_NAV: NavEntry[] = [
  { to: '/imports', label: 'Imports', icon: FileUp, perm: 'records:import', group: 'Set up' },
  { to: '/integrations', label: 'Integrations', icon: Plug, perm: 'connectors:manage', group: 'Set up' },
  { to: '/audit', label: 'Audit log', icon: History, perm: 'audit:view', group: 'Set up' },
  { to: '/users', label: 'Users and territories', icon: UserCog, perm: 'users:manage', group: 'Set up' },
  { to: '/settings', label: 'System settings', icon: Settings, perm: 'system:admin', group: 'Set up' },
]

function NavItem({ n, collapsed, on }: { n: NavEntry; collapsed: boolean; on: boolean }) {
  const Icon = n.icon
  return (
    <Link to={n.to} title={n.label}
      className={cx('group flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium transition',
        on ? 'bg-blue-50 text-cobalt dark:bg-blue-950/60 dark:text-blue-300' : 'text-slate-600 hover:bg-slate-50 hover:text-ink dark:text-slate-400 dark:hover:bg-slate-900 dark:hover:text-slate-100')}>
      <Icon className={cx('h-[17px] w-[17px] shrink-0', on ? 'text-cobalt dark:text-blue-300' : 'text-slate-400 group-hover:text-slate-600')} />
      {!collapsed && <span className="truncate">{n.label}</span>}
    </Link>
  )
}

function Sidebar({ collapsed, onToggle, mobileOpen, onMobileClose }: { collapsed: boolean; onToggle: () => void; mobileOpen: boolean; onMobileClose: () => void }) {
  const { path } = useRouter()
  const { can } = useAuth()
  const active = (to: string) => (to === '/' ? path === '/' || path.startsWith('/meet') : path === to || path.startsWith(`${to}/`))
  const { data: status } = useApi<{ synthetic_only: boolean }>('/api/status')
  useEffect(() => { onMobileClose() }, [path]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
    {mobileOpen && <div className="fixed inset-0 z-40 bg-slate-900/40 lg:hidden" onClick={onMobileClose} aria-hidden />}
    <aside className={cx('fixed inset-y-0 left-0 z-50 flex h-screen shrink-0 flex-col border-r border-hairline bg-white transition-[width,transform] duration-200 lg:sticky lg:top-0 lg:translate-x-0 dark:border-slate-800 dark:bg-slate-950',
      collapsed ? 'w-[68px]' : 'w-[240px]', mobileOpen ? 'translate-x-0' : '-translate-x-full')}>
      <div className="flex h-14 items-center gap-2.5 border-b border-hairline px-4 dark:border-slate-800">
        <div className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-ink text-white dark:bg-blue-600">
          <svg viewBox="0 0 24 24" className="h-4.5 w-4.5" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="6" cy="6" r="2.2" /><circle cx="18" cy="6" r="2.2" /><circle cx="12" cy="18" r="2.2" /><path d="M7.8 7.2 10.8 16M16.2 7.2 13.2 16M8.2 6h7.6" /></svg>
        </div>
        {!collapsed && (
          <div className="min-w-0 leading-tight">
            <div className="truncate text-[13px] font-semibold tracking-tight">Think Robotics</div>
            <div className="truncate text-[11px] text-slate-500">Customer Knowledge Graph</div>
          </div>
        )}
      </div>
      <nav className="flex-1 space-y-0.5 overflow-y-auto p-2.5" aria-label="Main">
        {['Sell', 'Explore', 'Trust', 'Set up'].map((g) => {
          const items = [...NAV, ...ADMIN_NAV].filter((n) => n.group === g && can(n.perm))
          return items.length > 0 && (
            <div key={g} className="pb-2">
              {!collapsed && <div className="px-2.5 pb-1 pt-2 text-[12px] font-medium text-slate-400">{g}</div>}
              {items.map((n) => <NavItem key={n.to} n={n} collapsed={collapsed} on={active(n.to)} />)}
            </div>
          )
        })}
      </nav>
      <div className="border-t border-hairline p-2.5 dark:border-slate-800">
        {!collapsed && (
          <div className="mb-2 rounded-lg bg-slate-50 px-2.5 py-2 text-[11px] leading-snug text-slate-500 dark:bg-slate-900 dark:text-slate-400">
            SUTRA · Think Robotics<br />CODERED '26, Track 6<br />
            {status?.synthetic_only ? <span className="text-amber-600 dark:text-amber-400">Synthetic demo dataset</span> : <span className="text-slate-400">Mixed / imported data</span>}
          </div>
        )}
        <button onClick={onToggle} className="flex w-full items-center justify-center gap-1.5 rounded-lg px-2 py-1.5 text-[12px] text-slate-500 hover:bg-slate-50 dark:hover:bg-slate-900" aria-label="Toggle sidebar">
          {collapsed ? <ChevronRight className="h-4 w-4" /> : <><ChevronLeft className="h-4 w-4" />Collapse</>}
        </button>
      </div>
    </aside>
    </>
  )
}

interface Status { demo: boolean; accounts: number; over_merged_clusters: number; raw_records: number; synthetic_only: boolean }

function UserMenu() {
  const { me, logout } = useAuth()
  const { navigate } = useRouter()
  const [open, setOpen] = useState(false)
  if (!me) return null
  const initials = me.user.name.split(' ').map((w) => w[0]).slice(0, 2).join('').toUpperCase()
  return (
    <div className="relative">
      <button onClick={() => setOpen(!open)} className="flex items-center gap-2 rounded-lg px-1.5 py-1 hover:bg-slate-50 dark:hover:bg-slate-900" aria-haspopup="menu" aria-expanded={open}>
        <span className="grid h-7 w-7 place-items-center rounded-full bg-ink text-[11px] font-semibold text-white dark:bg-blue-600">{initials}</span>
        <span className="hidden text-left leading-tight xl:block"><span className="block text-[12.5px] font-medium">{me.user.name}</span><span className="block text-[11px] text-slate-500">{me.user.role_label}</span></span>
      </button>
      {open && (
        <div role="menu" className="card absolute right-0 top-10 z-50 w-64 p-1.5 shadow-lg" onMouseLeave={() => setOpen(false)}>
          <div className="px-2.5 py-2 text-[12px]"><div className="font-medium">{me.user.email}</div><div className="text-slate-500">{me.user.role_label}{me.user.territory_scoped && ` · ${me.user.territories.join(', ') || 'no territory'}`}</div>
            {me.user.masks_pii && <div className="mt-1 text-[11px] text-amber-600">Contact details are masked for your role</div>}</div>
          <button role="menuitem" className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-[13px] hover:bg-slate-50 dark:hover:bg-slate-800" onClick={() => { setOpen(false); navigate('/account/password') }}><KeyRound className="h-3.5 w-3.5" />Change password</button>
          <button role="menuitem" className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-[13px] text-red-600 hover:bg-red-50 dark:hover:bg-red-950/40" onClick={() => void logout()}><LogOut className="h-3.5 w-3.5" />Sign out</button>
        </div>
      )}
    </div>
  )
}

function TopBar({ onMenu }: { onMenu: () => void }) {
  const { dark, toggleDark, setPaletteOpen, walkthrough, setWalkthrough, toast } = useUi()
  const { can } = useAuth()
  const { navigate } = useRouter()
  const { data } = useApi<Status>('/api/status')
  const [resetting, setResetting] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const reset = async () => {
    setResetting(true)
    try { await post('/api/admin/reset', {}); bumpData(); toast('Demo baseline restored') } catch (e) { toast((e as Error).message, 'err') } finally { setResetting(false) }
  }
  return (
    <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-hairline bg-white/85 px-4 backdrop-blur sm:px-5 dark:border-slate-800 dark:bg-slate-950/85">
      <button onClick={onMenu} className="btn px-2 lg:hidden" aria-label="Open navigation"><Menu className="h-4 w-4" /></button>
      <button onClick={() => setPaletteOpen(true)} className="flex min-w-0 max-w-md flex-1 items-center gap-2 rounded-lg border border-hairline bg-slate-50 px-3 py-1.5 text-left text-[13px] text-slate-400 transition hover:border-slate-300 dark:border-slate-800 dark:bg-slate-900">
        <Command className="h-3.5 w-3.5" />
        <span className="flex-1 truncate">Search a customer, GSTIN or screen</span>
        <kbd className="hidden rounded border border-hairline bg-white px-1.5 font-mono text-[10.5px] text-slate-500 sm:inline dark:border-slate-700 dark:bg-slate-800">⌘K</kbd>
      </button>
      <div className="ml-auto flex shrink-0 items-center gap-2">
        {data && (
          <div className="hidden items-center gap-2 whitespace-nowrap rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-[12px] font-medium text-emerald-800 2xl:flex dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
            <span className="relative flex h-2 w-2"><span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-500" /></span>
            <span className="num">{data.accounts} Accounts</span><span className="text-emerald-300">·</span>
            <span className="num">{data.over_merged_clusters} Over-Merges</span><span className="text-emerald-300">·</span>
            <BadgeCheck className="h-3.5 w-3.5" />Mod-36 checked
          </div>
        )}
        {data?.demo && (
          <button onClick={() => { setWalkthrough(!walkthrough); if (!walkthrough) navigate('/') }} aria-pressed={walkthrough} className="btn px-2 sm:px-3" title="Guided tour">
            <PlayCircle className="h-4 w-4" /><span className="hidden sm:inline">Guided tour</span>
          </button>
        )}
        {can('system:admin') && data?.synthetic_only !== undefined && (
          <button onClick={() => setConfirm(true)} disabled={resetting} className="btn" title="Restore the synthetic demo baseline"><RotateCcw className={cx('h-3.5 w-3.5', resetting && 'animate-spin')} /><span className="hidden sm:inline">Reset demo</span></button>
        )}
        <button onClick={toggleDark} className="btn px-2" aria-label="Toggle dark mode">{dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}</button>
        <UserMenu />
      </div>
      <ConfirmDialog open={confirm} title="Reset to the demo baseline?" danger confirmLabel="Reset demo"
        body="This deletes every record, import, decision and correction and re-seeds the synthetic dataset. Users, integrations and the audit log are kept. It is refused outside demo mode."
        onConfirm={reset} onClose={() => setConfirm(false)} />
    </header>
  )
}

const STEPS = [
  { to: '/', title: 'Today', text: 'Who to call first and why, in rupees. Open one amount to see the sum behind it.' },
  { to: '/ask?q=vaayu%20autonomus', title: 'Ask', text: 'A misspelt name still finds Vayu. Then try procurement@gmail.com: it refuses to guess.' },
  { to: '/meet/1', title: 'Meeting brief', text: 'One phone screen: what to say, what to avoid, how sure we are, each with its proof.' },
  { to: '/quotes/new?account=1', title: 'Quote', text: 'Items filled in, GST split worked out. Give 10% off and it asks for a manager.' },
  { to: '/orders', title: 'Orders', text: 'What was sent, what is late, and a message that tells the customer before they have to ask.' },
  { to: '/territory?q=Karnataka%20and%20Pune%20accounts%20buying%20NVIDIA%20Jetson%20with%20spend%20%3E%205L', title: 'Territory', text: 'A plain question becomes filters you can edit.' },
  { to: '/leads', title: 'Find new customers', text: 'Paste a trade fair list. See who is already a customer, who is new and who to call first.' },
  { to: '/proof', title: 'Hard test', text: 'Pick any number, get 1,500 new messy records, see the score and every mistake.' },
  { to: '/proof?tab=off', title: 'Switch off a system', text: 'Turn the CRM off. Facts become unknown, and no companies get mixed up.' },
  { to: '/privacy', perm: 'privacy:manage', title: 'Delete a person', text: 'Find someone in every table, delete them, then search again to prove it.' },
]

function Walkthrough() {
  const { walkthrough, setWalkthrough } = useUi()
  const { path, search, navigate } = useRouter()
  const { can } = useAuth()
  const steps = STEPS.filter((s) => !('perm' in s) || can((s as { perm: string }).perm))
  const here = steps.findIndex((s) => { const u = new URL(s.to, 'http://x'); return u.pathname === path && (u.searchParams.get('tab') ?? '') === (search.get('tab') ?? '') })
  const [i, setI] = useState(Math.max(0, here))
  useEffect(() => { if (here >= 0) setI(here) }, [here])
  if (!walkthrough) return null
  const go = (n: number) => { setI(n); navigate(steps[n].to) }
  return (
    <section aria-label="Guided tour" className="no-print mb-4 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl bg-blue-50 px-4 py-3 text-blue-950 dark:bg-blue-950/50 dark:text-blue-100">
      <p className="min-w-0 flex-1 basis-72 text-[14px] leading-snug"><strong className="font-semibold">{steps[i].title}.</strong> {steps[i].text}</p>
      <div className="flex items-center gap-2">
        <span className="num text-[13px] opacity-70">{i + 1} of {steps.length}</span>
        <button className="btn" disabled={i === 0} onClick={() => go(i - 1)}>Back</button>
        {i < steps.length - 1 ? <button className="btn-primary" onClick={() => go(i + 1)}>Next</button> : <button className="btn-primary" onClick={() => setWalkthrough(false)}>Finish</button>}
        <button onClick={() => setWalkthrough(false)} className="rounded p-1.5 opacity-60 hover:opacity-100" aria-label="Close the tour"><X className="h-4 w-4" /></button>
      </div>
    </section>
  )
}

function Toasts() {
  const { toasts } = useUi()
  return (
    <div className="no-print pointer-events-none fixed bottom-20 left-1/2 lg:bottom-5 z-[70] flex -translate-x-1/2 flex-col items-center gap-2">
      {toasts.map((t) => (
        <div key={t.id} className="pointer-events-auto flex items-center gap-2 rounded-lg bg-ink px-3.5 py-2 text-[13px] text-white shadow-lg dark:bg-slate-800">
          {t.tone === 'ok' ? <CheckCircle2 className="h-4 w-4 text-emerald-400" /> : t.tone === 'warn' ? <AlertTriangle className="h-4 w-4 text-amber-400" /> : <XCircle className="h-4 w-4 text-red-400" />}
          {t.text}
        </div>
      ))}
    </div>
  )
}

const PHONE_TABS = ['/', '/ask', '/plan', '/quotes']
function BottomBar({ onMore }: { onMore: () => void }) {
  const { path } = useRouter()
  return (
    <nav aria-label="Main, phone" className="no-print fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-hairline bg-white pb-[env(safe-area-inset-bottom)] lg:hidden dark:border-slate-800 dark:bg-slate-950">
      {NAV.filter((n) => PHONE_TABS.includes(n.to)).map((n) => {
        const on = n.to === '/' ? path === '/' || path.startsWith('/meet') : path.startsWith(n.to)
        return <Link key={n.to} to={n.to} className={cx('flex h-14 flex-col items-center justify-center gap-0.5 text-[11.5px] font-medium', on ? 'text-cobalt dark:text-blue-300' : 'text-slate-500')}><n.icon className="h-5 w-5" />{n.label}</Link>
      })}
      <button onClick={onMore} className="flex h-14 flex-col items-center justify-center gap-0.5 text-[11.5px] font-medium text-slate-500"><Menu className="h-5 w-5" />More</button>
    </nav>
  )
}

export function Shell({ children }: { children: ReactNode }) {
  const [collapsed, setCollapsed] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const { setPaletteOpen } = useUi()
  const { navigate } = useRouter()
  const { can } = useAuth()
  const { data: status } = useApi<Status>('/api/status')
  useEffect(() => {
    const visible = NAV.filter((n) => can(n.perm))
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setPaletteOpen(true) }
      const tag = (e.target as HTMLElement)?.tagName
      if (e.altKey && /^[1-9]$/.test(e.key) && tag !== 'INPUT' && tag !== 'TEXTAREA' && visible[Number(e.key) - 1]) navigate(visible[Number(e.key) - 1].to)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [setPaletteOpen, navigate, can])
  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-[90] focus:rounded focus:bg-white focus:px-3 focus:py-2">Skip to content</a>
      <Sidebar collapsed={collapsed} onToggle={() => setCollapsed((c) => !c)} mobileOpen={mobileOpen} onMobileClose={() => setMobileOpen(false)} />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar onMenu={() => setMobileOpen(true)} />
        <main id="main" className="mx-auto w-full max-w-[1480px] flex-1 px-4 py-4 sm:px-6 sm:py-6">
          {status?.demo && <Walkthrough />}
          {children}
        </main>
        <footer className="no-print border-t border-hairline px-4 pb-20 pt-3 text-[12px] text-slate-500 sm:px-6 lg:pb-3 dark:border-slate-800">
          <span className="inline-flex items-center gap-1.5"><Activity className="h-3 w-3 shrink-0" />
            {status?.synthetic_only
              ? 'SUTRA · All customers, invoices and signals shown are synthetic demo data, not real business facts.'
              : 'SUTRA · Record origin (synthetic, imported, webhook, connector, news) is shown on every evidence record.'}
            {' '}GSTINs are checked offline (format + mod-36 checksum); registration status needs an authorised GST provider.</span>
        </footer>
      </div>
      <BottomBar onMore={() => setMobileOpen(true)} />
      <Toasts />
    </div>
  )
}

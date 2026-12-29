import { useEffect, useState, type ReactNode } from 'react'
import { AlertTriangle, Bot, Building2, CheckCircle2, FileSpreadsheet, HeartPulse, KeyRound, LayoutDashboard, LogOut, Map, Menu, Merge, Radar, ReceiptText, Search, Sparkles, ToggleRight, UserPlus, UserX, X, XCircle } from 'lucide-react'
import { Link, useRouter } from '../lib/router'
import { useUi } from '../lib/ui-store'
import { useAuth } from '../lib/auth'
import { Find } from './Find'
import { cx } from './ui'

interface Entry { to: string; label: string; short: string; icon: typeof Radar }
const GROUPS: { title: string | null; items: Entry[] }[] = [
  { title: null, items: [
    { to: '/', label: 'Overview', short: 'Overview', icon: LayoutDashboard },
    { to: '/companies', label: 'Companies', short: 'Companies', icon: Building2 },
    { to: '/merge', label: 'Record merging', short: 'Merging', icon: Merge }] },
  { title: 'Sell', items: [
    { to: '/robots', label: 'Robot view', short: 'Robots', icon: Bot },
    { to: '/needs', label: 'Next needs', short: 'Needs', icon: Sparkles },
    { to: '/leaving', label: 'Customers leaving', short: 'Leaving', icon: HeartPulse },
    { to: '/leads', label: 'Lead discovery', short: 'Leads', icon: UserPlus },
    { to: '/territory', label: 'Territory', short: 'Territory', icon: Map },
    { to: '/radar', label: 'Project Radar', short: 'Radar', icon: Radar },
    { to: '/quotes', label: 'Quotes', short: 'Quotes', icon: ReceiptText }] },
  { title: 'Data', items: [
    { to: '/data', label: 'Upload data', short: 'Data', icon: FileSpreadsheet },
    { to: '/sources', label: 'Source switch', short: 'Sources', icon: ToggleRight }] },
]
export const NAV: Entry[] = GROUPS.flatMap((g) => g.items)
const PHONE = ['/', '/companies', '/robots', '/needs']

export function Mark({ className = 'h-7 w-7' }: { className?: string }) {
  return <svg viewBox="0 0 24 24" className={cx('shrink-0', className)} fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden><circle cx="5" cy="5" r="2.4" /><circle cx="5" cy="12" r="2.4" /><circle cx="5" cy="19" r="2.4" /><path d="M7.4 5c5 0 4 7 8.6 7M7.4 12H16M7.4 19c5 0 4-7 8.6-7" /><circle cx="19" cy="12" r="2.9" fill="currentColor" /></svg>
}

function Account({ onNav }: { onNav: () => void }) {
  const { me, logout, can } = useAuth()
  if (!me) return null
  const row = 'flex min-h-9 w-full items-center gap-2.5 rounded-md px-2 text-[14px] text-slate-600 hover:bg-slate-50'
  return (
    <div className="border-t border-hairline p-3">
      <div className="px-2 pb-2"><div className="truncate text-[14px] font-medium">{me.user.name}</div><div className="truncate text-[13px] text-slate-500">{me.user.role_label}{me.user.territory_scoped ? `, ${me.user.territories.join(', ')}` : ''}</div></div>
      {can('privacy:manage') && <Link to="/privacy" className={row}><UserX className="h-4 w-4" />Delete a person's data</Link>}
      <Link to="/account/password" className={row}><KeyRound className="h-4 w-4" />Change password</Link>
      <button onClick={() => { onNav(); void logout() }} className={row}><LogOut className="h-4 w-4" />Sign out</button>
    </div>
  )
}

function Toasts() {
  const { toasts } = useUi()
  return (
    <div role="status" className="pointer-events-none fixed inset-x-4 bottom-20 z-[90] flex flex-col items-center gap-2 lg:bottom-6">
      {toasts.map((t) => <div key={t.id} className="flex items-center gap-2 rounded-md bg-ink px-4 py-2.5 text-[14px] text-white shadow-lg">{t.tone === 'ok' ? <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-300" /> : t.tone === 'warn' ? <AlertTriangle className="h-4 w-4 shrink-0 text-amber-300" /> : <XCircle className="h-4 w-4 shrink-0 text-red-300" />}{t.text}</div>)}
    </div>
  )
}

export function Shell({ children }: { children: ReactNode }) {
  const { path } = useRouter()
  const [open, setOpen] = useState(false)
  const [find, setFind] = useState(false)
  useEffect(() => { setOpen(false); setFind(false) }, [path])
  const on = (to: string) => (to === '/' ? path === '/' : path === to || path.startsWith(`${to}/`))
  const tab = (active: boolean) => cx('flex h-15 flex-col items-center justify-center gap-1 text-[12px] font-medium', active ? 'text-cobalt' : 'text-slate-500')
  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-[90] focus:rounded focus:bg-white focus:px-3 focus:py-2">Skip to content</a>
      {open && <div className="fixed inset-0 z-40 bg-ink/40 lg:hidden" onClick={() => setOpen(false)} aria-hidden />}
      <aside className={cx('fixed inset-y-0 left-0 z-50 flex h-dvh w-[250px] shrink-0 flex-col border-r border-hairline bg-white transition-transform duration-200 lg:visible lg:sticky lg:top-0 lg:translate-x-0', open ? 'translate-x-0' : 'invisible -translate-x-full')}>
        <Link to="/" className="flex h-16 shrink-0 items-center gap-2.5 px-5 text-cobalt"><Mark /><span className="text-[19px] font-semibold tracking-[-0.01em] text-ink">SUTRA</span></Link>
        <nav aria-label="Main" className="flex-1 space-y-0.5 overflow-y-auto px-3 pb-3">
          {GROUPS.map((g, i) => <div key={i} className={i ? 'pt-3' : ''}>{g.title && <div className="px-2.5 pb-1 text-[13px] text-slate-500">{g.title}</div>}
            {g.items.map((n) => <Link key={n.to} to={n.to} className={cx('flex min-h-9.5 items-center gap-3 rounded-md px-2.5 text-[14.5px] transition-colors', on(n.to) ? 'bg-tint font-semibold text-cobalt' : 'font-medium text-slate-600 hover:bg-slate-50 hover:text-ink')}><n.icon className="h-[18px] w-[18px] shrink-0" />{n.label}</Link>)}</div>)}
        </nav>
        <Account onNav={() => setOpen(false)} />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-hairline bg-white px-4 lg:h-16 lg:px-8">
          <Link to="/" className="flex items-center gap-2 text-cobalt lg:hidden"><Mark /><span className="text-[17px] font-semibold text-ink">SUTRA</span></Link>
          <div className="hidden w-full max-w-md lg:block"><Find /></div>
          <button onClick={() => setFind(!find)} aria-label="Search" aria-expanded={find} className="ml-auto grid h-10 w-10 place-items-center rounded-md text-slate-600 hover:bg-slate-50 lg:hidden">{find ? <X className="h-5 w-5" /> : <Search className="h-5 w-5" />}</button>
        </header>
        {find && <div className="sticky top-14 z-30 border-b border-hairline bg-white px-4 py-2.5 lg:hidden"><Find big onDone={() => setFind(false)} /></div>}
        <main id="main" className="mx-auto w-full max-w-[1280px] flex-1 px-4 pb-28 pt-6 sm:px-6 lg:px-8 lg:pb-14 lg:pt-8">{children}</main>
      </div>
      <nav aria-label="Main, phone" className="no-print fixed inset-x-0 bottom-0 z-30 grid grid-cols-5 border-t border-hairline bg-white pb-[env(safe-area-inset-bottom)] lg:hidden">
        {NAV.filter((n) => PHONE.includes(n.to)).map((n) => <Link key={n.to} to={n.to} className={tab(on(n.to))}><n.icon className="h-5 w-5" />{n.short}</Link>)}
        <button onClick={() => setOpen(true)} className={tab(NAV.some((n) => !PHONE.includes(n.to) && on(n.to)))}><Menu className="h-5 w-5" />More</button>
      </nav>
      <Toasts />
    </div>
  )
}

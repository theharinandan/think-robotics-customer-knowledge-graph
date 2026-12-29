import { useState } from 'react'
import { AlertTriangle, Check, FileSearch, Loader2 } from 'lucide-react'
import { Badge, ErrorBox, EvList, cx } from './ui'
import { api, bumpData, post } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, inr } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import { useUi } from '../lib/ui-store'

interface Part { sku: string; name: string; qty: number; unit_price: number; owned: number; evidence: string[]; waiting: boolean; asked?: string[]; note: string; qty_given?: boolean }
interface Result {
  tender: { title: string; org: string; ref: string; closes: string | null; days_left: number | null; budget: number | null; city: string | null; checks: { what: string; line: string }[] }
  who: null | {
    status: 'customer' | 'known' | 'new' | 'unsure' | 'skipped' | 'repeat'; why: string[]; vertical: string | null; account?: { account_id: number | null; name: string | null } | null; introducer?: { account_id: number; name: string } | null
    revenue?: number; orders?: number; last_order?: string | null; contact?: string | null; open_problems?: { subject: string; severity: string; evidence: string }[]
  }
  parts: Part[]; extra: Part[]; has: { sku: string; name: string; owned: number; evidence: string[] }[]
  others: { text: string; qty: number | null; note: string; quote: string }[]; skipped: { text: string; quote: string }[]; saved_to: number | null
}

const H = ({ children }: { children: React.ReactNode }) => <h2 className="text-[16px] font-semibold">{children}</h2>

function PartRow({ p, on, qty, toggle, setQty }: { p: Part; on: boolean; qty: number; toggle: () => void; setQty: (n: number) => void }) {
  return (
    <li className="flex gap-3 px-4 py-3.5">
      <input type="checkbox" checked={on} onChange={toggle} aria-label={`Include ${p.name}`} className="mt-0.5 h-5 w-5 shrink-0 accent-[var(--color-cobalt)]" />
      <div className="min-w-0 flex-1">
        <div className="text-[14.5px] font-medium leading-snug">{p.name}</div>
        {p.asked?.map((a) => <p key={a} className="mt-0.5 break-words text-[13px] text-slate-500">Tender: “{a.replace(/\s*\|\s*/g, ' · ')}”</p>)}
        {p.note && <p className="mt-0.5 text-[13px] text-slate-600 dark:text-slate-400">{p.note}.</p>}
        {p.qty_given === false && <p className="mt-0.5 text-[13px] text-amber-800 dark:text-amber-300">No quantity was found. Set it yourself.</p>}
        {p.owned > 0 && <p className="mt-1 flex flex-wrap items-center gap-1.5 text-[13px] font-medium text-verified dark:text-emerald-400">They already bought {p.owned} from us <EvList ids={p.evidence} /></p>}
        {p.waiting && <p className="mt-1 text-[13px] text-amber-800 dark:text-amber-300">Also in an enquiry they are waiting on. Do not quote it twice.</p>}
        <div className="mt-2 flex items-center justify-between gap-3">
          <label className="flex items-center gap-2 text-[13px] text-slate-500">Quantity<input type="number" min={1} max={100000} inputMode="numeric" value={qty || ''} onChange={(e) => setQty(Math.min(100000, Math.max(0, Math.floor(Number(e.target.value)))))} className="input num w-20 py-1.5 text-[16px] sm:text-[14px]" /></label>
          <span className={cx('num text-[14.5px] font-semibold', !on && 'text-slate-400')}>{inr(p.unit_price * qty)}</span>
        </div>
      </div>
    </li>
  )
}

function Who({ r }: { r: Result }) {
  const w = r.who
  if (!w) return <p className="text-[14px]">No organisation name was found. Add a line such as “Name of Organisation: ABC College” and read it again.</p>
  const mine = w.account?.account_id
  if (w.status === 'customer' || w.status === 'known') {
    if (!mine) return <p className="text-[14px]"><strong>{r.tender.org}</strong> belongs to another team. Ask your manager to pass this on.</p>
    return (
      <>
        <div className="flex flex-wrap items-center gap-2"><Badge tone="verified"><Check className="h-3 w-3" />{w.status === 'customer' ? 'Already a customer' : 'Already a prospect'}</Badge></div>
        <Link to={`/companies/${mine}`} className="mt-1.5 block text-[16px] font-semibold leading-snug text-cobalt hover:underline dark:text-blue-300">{w.account?.name}</Link>
        <p className="mt-0.5 text-[13.5px] text-slate-600 dark:text-slate-400">The tender says “{r.tender.org}”. Matched by {w.why[0]?.charAt(0).toLowerCase()}{w.why[0]?.slice(1)}.</p>
        {!!w.orders && <p className="mt-1.5 text-[14px]"><span className="num font-semibold">{inr(w.revenue)}</span> over {w.orders} orders, the last on {fmtDate(w.last_order)}.{w.contact && <> Call <strong className="font-semibold">{w.contact}</strong>.</>}</p>}
        {w.open_problems?.map((p) => <p key={p.evidence} className="mt-1.5 flex gap-1.5 text-[13.5px] text-alert dark:text-red-400"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />Fix this first: {p.subject}</p>)}
      </>
    )
  }
  return (
    <>
      <Badge tone={w.status === 'unsure' ? 'review' : 'cobalt'}>{w.status === 'unsure' ? 'Not sure who this is' : 'New to us'}</Badge>
      <div className="mt-1.5 text-[16px] font-semibold">{r.tender.org}</div>
      {w.status === 'unsure' && <p className="mt-0.5 text-[13.5px] text-slate-600 dark:text-slate-400">{w.why[0]}. Check before you quote.</p>}
      {w.introducer && <p className="mt-1.5 text-[14px]">Ask <Link to={`/companies/${w.introducer.account_id}`} className="font-medium text-cobalt hover:underline dark:text-blue-300">{w.introducer.name}</Link> for an introduction: same field, nearby, no open problem.</p>}
    </>
  )
}

export function Tender() {
  const [text, setText] = useState('')
  const [r, setR] = useState<Result | null>(null)
  const [pick, setPick] = useState<Record<string, { on: boolean; qty: number }>>({})
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const { navigate } = useRouter()
  const { toast } = useUi()
  const { can } = useAuth()

  const read = async (t: string) => {
    setBusy(true); setErr(null)
    try {
      const x = await post<Result>('/api/radar/read', { text: t })
      setR(x)
      setPick(Object.fromEntries([...x.parts.map((p) => [p.sku, { on: true, qty: p.qty }] as const), ...x.extra.map((p) => [p.sku, { on: false, qty: p.qty }] as const)]))
      window.scrollTo({ top: 0 })
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const sample = async () => { try { const s = await api<{ text: string }>('/api/radar/sample'); setText(s.text); await read(s.text) } catch (e) { setErr((e as Error).message) } }

  if (!r) return (
    <section className="card max-w-3xl p-4 sm:p-5">
      <h2 className="text-[17px] font-semibold">Read a public tender</h2>
      <p className="mt-0.5 text-[14.5px] text-slate-600">Paste its text. You see who is asking, whether they are a customer, which of our products they need and what they already have.</p>
      <form className="mt-4" onSubmit={(e) => { e.preventDefault(); void read(text) }}>
        <label className="sr-only" htmlFor="tender">Tender text</label>
        <textarea id="tender" rows={9} value={text} onChange={(e) => setText(e.target.value)} maxLength={60000} className="input mt-1 text-[16px] sm:text-[14px]" placeholder="Copy the text from the tender PDF or web page" />
        <div className="mt-3 flex flex-wrap gap-2"><button className="btn-primary" disabled={busy || text.trim().length < 20}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileSearch className="h-4 w-4" />}Read this tender</button><button type="button" className="btn" disabled={busy} onClick={sample}>Use an example</button></div>
      </form>
      {err && <div className="mt-3"><ErrorBox error={err} /></div>}
    </section>
  )

  const t = r.tender
  const rows = [...r.parts, ...r.extra]
  const chosen = rows.filter((p) => pick[p.sku]?.on && pick[p.sku].qty > 0)
  const total = chosen.reduce((s, p) => s + p.unit_price * pick[p.sku].qty, 0)
  const upd = (sku: string, x: Partial<{ on: boolean; qty: number }>) => setPick({ ...pick, [sku]: { ...pick[sku], ...x } })
  const row = (p: Part) => <PartRow key={p.sku} p={p} on={!!pick[p.sku]?.on} qty={pick[p.sku]?.qty ?? 1} toggle={() => upd(p.sku, { on: !pick[p.sku]?.on })} setQty={(qty) => upd(p.sku, { qty })} />
  const theirs = (r.who?.status === 'customer' || r.who?.status === 'known') && !r.who.account?.account_id
  const closed = t.days_left !== null && t.days_left < 0
  const save = async () => {
    setBusy(true)
    try {
      const a = await post<{ account_id: number; name: string }>('/api/radar/save', { text })
      bumpData(); toast(`Tender saved to ${a.name}`); navigate(`/companies/${a.account_id}`)
    } catch (e) { toast((e as Error).message, 'err') } finally { setBusy(false) }
  }
  return (
    <div className="pb-24 lg:pb-0">
      <button className="text-[13.5px] font-medium text-cobalt hover:underline dark:text-blue-300" onClick={() => setR(null)}>Read another tender</button>
      <h2 className="mt-1 text-[20px] font-semibold leading-snug tracking-tight">{t.title || `Tender from ${t.org || 'an unnamed buyer'}`}</h2>
      <p className="mt-1 text-[14px] text-slate-600 dark:text-slate-300">
        {t.closes ? <span className={cx('font-semibold', closed || (t.days_left ?? 99) <= 7 ? 'text-alert dark:text-red-400' : 'text-ink dark:text-slate-100')}>{closed ? `Closed on ${fmtDate(t.closes)}` : `${t.days_left} days left`}</span> : 'No closing date found'}
        {t.closes && !closed && `, closes ${fmtDate(t.closes)}`}{t.budget ? <> · Budget <span className="num">{inr(t.budget)}</span></> : ' · No budget found'}{t.ref && ` · ${t.ref}`}
      </p>
      <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px] lg:items-start">
        <div className="space-y-4">
          <section className="card p-4"><Who r={r} /></section>
          <section className="card overflow-hidden">
            <div className="border-b border-hairline px-4 py-3 dark:border-slate-800"><H>{r.parts.length ? `${r.parts.length} things they need that we sell` : 'Nothing here matches our catalogue'}</H></div>
            <ul className="divide-y divide-slate-100 dark:divide-slate-800">{r.parts.map(row)}</ul>
          </section>
          {r.extra.length > 0 && <section className="card overflow-hidden">
            <div className="border-b border-hairline px-4 py-3 dark:border-slate-800"><H>Worth suggesting</H><p className="text-[13px] text-slate-500">Our idea, not in the tender. They have never bought these from us.</p></div>
            <ul className="divide-y divide-slate-100 dark:divide-slate-800">{r.extra.map(row)}</ul>
          </section>}
          {r.has.length > 0 && <p className="px-1 text-[13.5px] text-slate-600 dark:text-slate-400">Not suggested, because they have it already: {r.has.map((h) => `${h.name} (${h.owned})`).join(', ')}.</p>}
        </div>
        <aside className="space-y-4 lg:sticky lg:top-18">
          {(r.others.length > 0 || r.skipped.length > 0) && <section className="card p-4">
            <H>Left out</H>
            <ul className="mt-2 space-y-2 text-[14px]">
              {r.others.map((o) => <li key={o.quote}>{o.text}{o.qty ? `, ${o.qty}` : ''}<div className="text-[13px] text-slate-500">{o.note}</div></li>)}
              {r.skipped.map((o) => <li key={o.quote}>{o.text}<div className="text-[13px] text-slate-500">The tender says it is not needed</div></li>)}
            </ul>
          </section>}
          {t.checks.length > 0 && <section className="card p-4">
            <H>Check before you bid</H>
            <ul className="mt-2 space-y-2.5 text-[14px]">{t.checks.map((c) => <li key={c.what}><span className="font-medium">{c.what}</span><div className="text-[13px] text-slate-500">“{c.line}”</div></li>)}</ul>
          </section>}
          <p className="px-1 text-[13px] text-slate-500">Read by fixed rules, so check it against the original. Prices are list prices before GST.</p>
        </aside>
      </div>
      <div className="fixed inset-x-0 bottom-[calc(3.75rem+env(safe-area-inset-bottom))] z-20 border-t border-hairline bg-white px-4 py-3 lg:sticky lg:bottom-0 lg:mt-4 lg:rounded-xl lg:border dark:border-slate-800 dark:bg-slate-950">
        <div className="mx-auto flex max-w-5xl items-center justify-between gap-3">
          <div className="min-w-0"><div className="num text-[18px] font-semibold leading-tight">{inr(total)}</div><div className="text-[12.5px] text-slate-500">{chosen.length} item{chosen.length === 1 ? '' : 's'}, before GST{t.budget && total > t.budget ? <span className="font-medium text-alert dark:text-red-400">, over budget</span> : null}</div></div>
          <button className="btn-primary px-5 py-3 text-[14.5px]" disabled={busy || !t.org || theirs || !can('signals:act')} onClick={save}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Check className="h-4 w-4" />}Save to the company</button>
        </div>
      </div>
    </div>
  )
}

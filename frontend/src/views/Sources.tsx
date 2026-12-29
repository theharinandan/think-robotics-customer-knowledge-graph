import { useEffect, useState } from 'react'
import { Check, Loader2, Power } from 'lucide-react'
import { api, useApi } from '../lib/api'
import { fmtDate, inr } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import { plural } from '../lib/site'
import { How, Page } from '../components/site'
import { Count } from '../components/visual'
import { ErrorBox, Loading, cx } from '../components/ui'

interface SourceRow { key: string; label: string; records: number; last_seen: string | null; only_source_of: number }
interface Facts { field: string; before: number; after: number; before_level: string; after_level: string; value: string | null; after_value: string | null }
type Levels = Record<'Confirmed' | 'Likely' | 'Weak' | 'Unknown', number>
interface Off { source: string; records_lost: number; accounts: number; facts: number; before: Levels; after: Levels; gone: { account_id: number; name: string }[]; changed: { account_id: number; name: string; facts: Facts[] }[]; revenue_hidden: number; machines_before: number; machines_after: number }

const LEVEL = { Confirmed: '#7BE3CF', Likely: '#3F9C8B', Weak: '#FFC266', Unknown: '#3A4A46' } as const
const daysOld = (a: string, b: string) => Math.max(0, Math.round((new Date(b).getTime() - new Date(a).getTime()) / 864e5))

export default function Sources() {
  const { data: d, error } = useApi<{ items: SourceRow[]; facts: number; one_source: number; disagree: number; today: string }>('/api/sources')
  const { search } = useRouter()
  const focus = Number(search.get('company')) || null
  const [off, setOff] = useState<string | null>(null)
  const [r, setR] = useState<Off | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [at, setAt] = useState(0)
  useEffect(() => {
    if (!off) { setR(null); return }
    let live = true
    setErr(null); setR(null); setAt(0)
    api<Off>(`/api/sources/off?source=${off}${focus ? `&focus=${focus}` : ''}`).then((x) => { if (live) setR(x) }).catch((e: Error) => { if (live) { setErr(e.message); setOff(null) } })
    return () => { live = false }
  }, [off, focus])
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Reading the sources" />
  const lv = r?.after
  const name = d.items.find((s) => s.key === off)?.label.toLowerCase()
  const rows = r?.changed.filter((c) => c.facts.length) ?? []
  const one = rows[Math.min(at, rows.length - 1)]
  const lost = r ? r.after.Unknown - r.before.Unknown : 0
  return (
    <Page title="Source switch" lead="Switch a source off and see what SUTRA still knows. Facts that only that source gave become “Unknown”. Everything else keeps working. Your data is not changed.">
      <section className="stage p-4 sm:p-6">
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-[repeat(auto-fit,minmax(150px,1fr))]">{d.items.map((s) => {
          const dead = off === s.key
          return (
            <li key={s.key}><button role="switch" aria-checked={!dead} aria-label={`${s.label}: ${dead ? 'off' : 'on'}`} disabled={!!off && !r} onClick={() => setOff(dead ? null : s.key)} className={cx('flex h-full w-full items-center gap-3 rounded-xl border p-3.5 text-left transition-colors lg:flex-col lg:items-start', dead ? 'border-[#FF9C8A] bg-[#2A1614]' : 'border-seam bg-plate/70 hover:border-glow')}>
              <span className={cx('flex h-7 w-12 shrink-0 items-center rounded-full p-1 transition-colors', dead ? 'bg-[#6B2A22]' : 'bg-[#1E8A78]')}><span className={cx('grid h-5 w-5 place-items-center rounded-full bg-white text-night transition-transform', !dead && 'translate-x-5')}>{dead && !r ? <Loader2 className="h-3 w-3 animate-spin" /> : <Power className="h-3 w-3" />}</span></span>
              <span><span className="block text-[15.5px] font-semibold leading-snug">{s.label}</span><span className="num block text-[13.5px] text-mist">{plural(s.records, 'record')}</span><span className="block text-[13.5px] text-mist">{s.last_seen ? `Newest ${fmtDate(s.last_seen)}, ${daysOld(s.last_seen, d.today) ? `${plural(daysOld(s.last_seen, d.today), 'day')} old` : 'up to date'}` : 'No dates'}</span></span></button></li>)
        })}</ul>
        <div className="mt-6" aria-live="polite">
          {off && !r ? <p className="flex items-center gap-2 text-[17px]"><Loader2 className="h-5 w-5 animate-spin text-glow" />Matching every record again without the {name}</p>
            : r ? <h2 className="text-[22px] font-semibold leading-snug sm:text-[26px]">Without the {name}, <span className="text-flare"><Count key={off} to={lost} /> facts</span> become unknown. {r.after.Confirmed + r.after.Likely + r.after.Weak > 0 && <><Count key={`${off}k`} to={r.facts - r.after.Unknown} /> are still known.</>}</h2>
              : <h2 className="text-[22px] font-semibold leading-snug sm:text-[26px]">All {d.items.length} sources are on. {d.one_source.toLocaleString('en-IN')} of {d.facts.toLocaleString('en-IN')} facts rest on one source alone.</h2>}
          {err && <div className="mt-3"><ErrorBox error={err} /></div>}
          {r && lv && <>
            <div className="mt-4 space-y-2">{([['Before', r.before], ['Now', lv]] as const).map(([t, v]) => <div key={t} className="flex items-center gap-3"><span className="w-13 shrink-0 text-[14px] text-mist">{t}</span><span className="flex h-5 min-w-0 flex-1 overflow-hidden rounded">{(Object.keys(LEVEL) as (keyof Levels)[]).map((k) => <span key={k} title={`${k}: ${v[k]}`} className="transition-all duration-1000" style={{ width: `${(v[k] / r.facts) * 100}%`, background: LEVEL[k] }} />)}</span></div>)}</div>
            <ul className="mt-2.5 flex flex-wrap gap-x-5 gap-y-1 text-[13.5px] text-mist sm:pl-16">{(Object.keys(LEVEL) as (keyof Levels)[]).map((k) => <li key={k} className="num flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: LEVEL[k] }} />{k} {r.before[k]} → <strong className="text-[#E8F3F0]">{lv[k]}</strong></li>)}</ul>
          </>}
        </div>
      </section>
      {r && <div className="join-in mt-5 grid gap-5 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)] lg:items-start">
        <section className="card p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="text-[17px] font-semibold">What happens to one company</h2>{rows.length > 1 && <select className="input !w-auto max-w-full" aria-label="Company" value={at} onChange={(e) => setAt(Number(e.target.value))}>{rows.map((c, i) => <option key={c.account_id} value={i}>{c.name}</option>)}</select>}</div>
          {one ? <><ul className="mt-4 grid gap-2.5 sm:grid-cols-2">{one.facts.map((f, i) => {
            const dead = f.after_level === 'Unknown'
            return <li key={one.account_id + f.field} className={cx('join-in rounded-lg border p-3', dead ? 'border-dashed border-slate-300 bg-canvas' : 'border-hairline')} style={{ animationDelay: `${i * 90}ms` }}><div className="text-[13.5px] text-slate-500">{f.field}</div><div className={cx('break-words text-[15.5px] font-semibold', dead && 'text-slate-400 line-through')}>{dead ? f.value : f.after_value ?? f.value}</div><div className={cx('num mt-0.5 text-[13.5px]', dead ? 'font-medium text-review' : 'text-slate-600')}>{dead ? 'Unknown now' : <>{f.before_level} {Math.round(f.before * 100)}% → {f.after_level} {Math.round(f.after * 100)}%</>}</div></li>
          })}</ul><p className="mt-4"><Link to={`/companies/${one.account_id}`} className="link text-[14.5px]">Open {one.name}</Link></p></> : <p className="mt-3 text-[15px] text-slate-600">No fact changed for the companies that remain.</p>}
        </section>
        <section className="card p-4 sm:p-5"><h2 className="text-[17px] font-semibold">What still works</h2>
          <ul className="mt-3 space-y-3 text-[15px]">{([
            [`${(r.accounts - r.gone.length).toLocaleString('en-IN')} of ${r.accounts.toLocaleString('en-IN')} companies are still found`, r.gone.length === 0],
            [r.revenue_hidden > 0 ? `${inr(r.revenue_hidden)} in sales ${r.source === 'ERP_GST_INVOICE' ? 'cannot be seen' : 'can no longer be tied to its company'}` : 'All sales can still be seen', r.revenue_hidden <= 0],
            [`${r.machines_after} of ${r.machines_before} robots are still recognised`, r.machines_after >= r.machines_before],
          ] as [string, boolean][]).map(([t, ok]) => <li key={t} className="flex gap-2.5"><span className={cx('mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full', ok ? 'bg-tint text-cobalt' : 'bg-amber-100 text-amber-900')}>{ok ? <Check className="h-3.5 w-3.5" /> : <span className="text-[13px] font-bold leading-none">!</span>}</span>{t}</li>)}</ul>
          <button className="btn mt-5" onClick={() => setOff(null)}><Power className="h-4 w-4" />Switch it on again</button></section>
      </div>}
      <div className="mt-6"><How title="How a fact gets its certainty">
        <p>Each source that agrees on a fact makes it more certain, and one that disagrees takes certainty away. Older information counts less. The parts are combined with Dempster-Shafer theory, so what no source says stays “Unknown” and is not filled in.</p>
        <p className="mt-3">Switching a source off runs the whole matching again on a copy without it, then compares every fact. {d.disagree > 0 && `Right now the sources disagree on ${plural(d.disagree, 'fact')}.`}</p>
      </How></div>
    </Page>
  )
}

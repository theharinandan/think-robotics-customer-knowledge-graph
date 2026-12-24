import { useState, type FormEvent } from 'react'
import { PlayBadge } from '../components/field'
import { Empty, ErrorBox, Loading } from '../components/ui'
import { useApi } from '../lib/api'
import { useAuth } from '../lib/auth'
import { inr } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import { pc, type PinInfo } from '../lib/sales'

interface Stop { account_id: number; kind: string; name: string; area: string | null; city: string | null; pin: string; km: number; leg_km?: number; order?: number; expected: number; play: string | null; play_name: string | null; headline: string; why: string[]; contact: string | null }
interface PlanData { origin: { pin: string; district: string; state: string } | null; pin_check?: PinInfo; stops: Stop[]; others: Stop[]; straight_km: number; expected_total: number; areas: [string, string][]; bad_pins?: { account_id: number; name: string; pin: string; note: string }[] }

export default function Plan() {
  const { search, navigate } = useRouter()
  const { me } = useAuth()
  const west = me?.user.territory_scoped && me.user.territories.includes('Pune')
  const pin = search.get('pin') ?? (west ? '411026' : '560100')
  const km = Number(search.get('km') ?? 15)
  const stops = Number(search.get('stops') ?? 5)
  const [typed, setTyped] = useState(pin)
  const { data: d, error } = useApi<PlanData>(`/api/plan?pin=${encodeURIComponent(pin)}&km=${km}&stops=${stops}`)
  const go = (p: string, k = km, s = stops) => { setTyped(p); navigate(`/plan?pin=${encodeURIComponent(p)}&km=${k}&stops=${s}`) }
  const submit = (e: FormEvent) => { e.preventDefault(); go(typed.trim()) }
  return (
    <div className="mx-auto max-w-3xl">
      <h1 className="text-[24px] font-semibold tracking-tight">Plan a day of visits</h1>
      <form onSubmit={submit} className="card mt-3 grid grid-cols-2 gap-3 p-4 sm:grid-cols-[1fr_1fr_1fr_auto] sm:items-end">
        <label className="col-span-2 text-[13px] font-medium sm:col-span-1">Start from PIN<input value={typed} onChange={(e) => setTyped(e.target.value)} inputMode="numeric" maxLength={6} className="input num mt-1 text-[16px]" /></label>
        <label className="text-[13px] font-medium">Within<select value={km} onChange={(e) => go(pin, Number(e.target.value))} className="input mt-1 text-[16px]">{[5, 15, 25, 50, 100].map((k) => <option key={k} value={k}>{k} km</option>)}</select></label>
        <label className="text-[13px] font-medium">Visits<select value={stops} onChange={(e) => go(pin, km, Number(e.target.value))} className="input mt-1 text-[16px]">{[3, 4, 5, 6, 8].map((k) => <option key={k}>{k}</option>)}</select></label>
        <button className="btn-primary col-span-2 h-[42px] justify-center px-4 sm:col-span-1">Plan</button>
      </form>
      {d && d.areas.length > 0 && <div className="mt-2.5 flex gap-1.5 overflow-x-auto pb-1">{d.areas.map(([p, n]) => <button key={p} onClick={() => go(p)} aria-pressed={p === pin} className={`whitespace-nowrap rounded-full border px-3 py-1.5 text-[13px] ${p === pin ? 'border-cobalt bg-blue-50 text-cobalt dark:bg-blue-950/50 dark:text-blue-300' : 'border-hairline bg-white text-slate-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300'}`}>{n.split('/')[0]}</button>)}</div>}
      {error ? <div className="mt-4"><ErrorBox error={error} /></div> : !d ? <Loading label="Planning" /> : !d.origin ? (
        <div className="mt-4"><p className="text-[15px] font-medium">{d.pin_check?.note ?? 'Type a 6-digit PIN'}.</p>
          <ul className="mt-2 space-y-2">{d.pin_check?.suggestions?.map((s) => <li key={s.pin}><button onClick={() => go(s.pin)} className="card flex w-full items-center gap-3 p-3.5 text-left"><span className="num text-[16px] font-semibold">{s.pin}</span><span className="flex-1 text-[13.5px]">{s.district}, {s.state}<span className="block text-slate-500">{s.why[0]}</span></span><span className="num text-[13px] text-slate-500">{pc(s.confidence)}</span></button></li>)}</ul></div>
      ) : d.stops.length === 0 ? <div className="mt-4"><Empty>No customer within {km} km of {d.origin.pin}. Try a wider distance.</Empty></div> : (
        <>
          <p className="mt-4 text-[14.5px] text-slate-600 dark:text-slate-300"><strong className="font-semibold text-ink dark:text-slate-100">{d.stops.length} visits worth about {inr(d.expected_total)}</strong>, about <span className="num">{d.straight_km}</span> km in straight lines from {d.origin.district}. Road distance will be longer.</p>
          <ol className="relative mt-3 space-y-3">{d.stops.map((s) => (
            <li key={s.account_id} className="flex gap-3">
              <div className="flex flex-col items-center"><span className="num grid h-7 w-7 shrink-0 place-items-center rounded-full bg-ink text-[13px] font-semibold text-white dark:bg-blue-600">{s.order}</span><span className="mt-1 w-px flex-1 bg-hairline dark:bg-slate-700" /></div>
              <Link to={s.kind === 'account' ? `/meet/${s.account_id}` : '/leads'} className="card min-w-0 flex-1 p-3.5 hover:border-slate-300">
                <div className="flex items-start justify-between gap-2"><span className="text-[15px] font-semibold leading-snug">{s.name}</span>{s.expected > 0 && <span className="num shrink-0 text-[14px] font-medium">{inr(s.expected)}</span>}</div>
                <div className="text-[13px] text-slate-500">{s.area} <span className="num">{s.pin}</span>{s.leg_km ? <> · <span className="num">{s.leg_km}</span> km from the last stop</> : ' · same area as the last stop'}</div>
                <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[13.5px]">{s.play && <PlayBadge play={s.play}>{s.play_name}</PlayBadge>}{s.headline}</div>
                {s.contact && <div className="mt-1 text-[13px] text-slate-500">Meet {s.contact}</div>}
              </Link>
            </li>
          ))}</ol>
          {d.others.length > 0 && <p className="mt-3 text-[13.5px] text-slate-600 dark:text-slate-300">Also nearby: {d.others.slice(0, 8).map((o, i) => <span key={o.account_id}>{i > 0 && ', '}<Link to={o.kind === 'account' ? `/meet/${o.account_id}` : '/leads'} className="text-cobalt hover:underline dark:text-blue-300">{o.name}</Link></span>)}</p>}
        </>
      )}
    </div>
  )
}

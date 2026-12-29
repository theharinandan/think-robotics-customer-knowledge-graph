import { useState } from 'react'
import { ArrowRight, RotateCcw } from 'lucide-react'
import { useApi } from '../lib/api'
import { Link } from '../lib/router'
import { fmtDate, inr, inrAxis } from '../lib/format'
import { plural, type Info, type Lead, type Machine, type Need, type Quiet } from '../lib/site'
import { Page, Proof, Tag } from '../components/site'
import { RobotDrawing } from '../components/Robot'
import { Count, Gather, Ring, SOURCE_DOT, type Group } from '../components/visual'
import { ErrorBox, Loading } from '../components/ui'

interface Home {
  groups: Group[]; robots: { customers: number; value: number; top: Machine | null }; leaving: { customers: number; at_risk: number; enough: boolean; top: Quiet[] }
  customers: number; sales: number; records: number; companies: number; needs: Need[]; needs_total: number; needs_value: number; leads: Lead[]; leads_total: number; call_now: number
  trend: { from: string; by: string; amount: number }[]; problems: { account_id: number; account: string; subject: string; severity: string; ev: string; date: string }[]
}

function Trend({ rows }: { rows: Home['trend'] }) {
  const top = Math.max(...rows.map((r) => r.amount), 1)
  const name = (r: Home['trend'][0]) => new Date(`${r.from}T00:00:00`).toLocaleDateString('en-IN', r.by === 'week' ? { day: 'numeric', month: 'short' } : { month: 'short' })
  return (
    <div className="flex h-44 items-end gap-1.5 sm:gap-3" role="img" aria-label={`Sales by ${rows[0]?.by}: ${rows.map((r) => `${name(r)} ${inr(r.amount)}`).join(', ')}`}>
      {rows.map((r) => (
        <div key={r.from} className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1" title={`${fmtDate(r.from)}: ${inr(r.amount)}`}>
          <span className="num text-[12px] text-slate-600">{inrAxis(r.amount)}</span>
          <span className="w-full max-w-16 rounded-t bg-cobalt" style={{ height: `${(r.amount / top) * 72}%` }} />
          <span className="whitespace-nowrap text-[12px] text-slate-500">{name(r)}</span>
        </div>
      ))}
    </div>
  )
}

export default function Overview() {
  const { data: d, error } = useApi<Home>('/api/home')
  const { data: info } = useApi<Info>('/api/data/info')
  const [run, setRun] = useState(0)
  if (error) return <ErrorBox error={error} />
  if (!d || !info) return <Loading label="Loading" />
  if (!d.records) return <Page title="Start with your data" lead="Upload an Excel file with your customers, orders, enquiries and support tickets. Everything else on this site is worked out from it."><Link to="/data" className="btn-primary">Upload data</Link></Page>
  const top = d.robots.top
  const gap = top?.parts.filter((p) => p.state === 'missing') ?? []
  const figures = [
    { to: '/companies', n: d.sales, t: `sold to ${plural(d.customers, 'customer')}`, f: inr },
    { to: '/robots', n: d.robots.value, t: `missing in ${plural(d.robots.customers, 'robot')} they build`, f: inr },
    { to: '/needs', n: d.needs_value, t: `in ${plural(d.needs_total, 'likely next need')}`, f: inr },
    d.leaving.enough ? { to: '/leaving', n: d.leaving.customers, t: 'customers gone quiet', f: undefined } : { to: '/leads', n: d.leads_total, t: `possible new customers, ${d.call_now} to call now`, f: undefined },
  ]
  return (
    <div>
      <section className="stage">
        <div className="grid lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1fr)]">
          <div className="p-5 pb-1 sm:p-7 lg:flex lg:flex-col lg:justify-between">
            <h1 className="text-[29px] font-semibold leading-[1.12] tracking-[-0.02em] sm:text-[40px]"><Count key={`a${run}`} to={d.records} ms={900} /> records are really <span className="text-glow"><Count key={`b${run}`} from={d.records} to={d.companies} ms={3300} /> companies</span></h1>
          <ul className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[13.5px] text-mist">{Object.entries(SOURCE_DOT).filter(([k]) => d.groups.some((g) => g.of.includes(k))).map(([k, v]) => <li key={k} className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: v.c }} />{v.t}</li>)}</ul></div>
          <div className="relative h-[300px] sm:h-[370px]"><Gather groups={d.groups} run={run} />
          <button onClick={() => setRun(run + 1)} aria-label="Play again" title="Play again" className="absolute bottom-3 right-3 grid h-10 w-10 place-items-center rounded-full border border-seam bg-night/70 text-mist hover:text-glow"><RotateCcw className="h-4 w-4" /></button></div>
        </div>
        <div className="grid grid-cols-2 gap-px border-t border-seam bg-seam lg:grid-cols-4">{figures.map((k) => (
          <Link key={k.to} to={k.to} className="block bg-night px-4 py-4 transition-colors hover:bg-plate sm:px-7"><div className="whitespace-nowrap text-[22px] font-semibold tracking-[-0.01em] sm:text-[27px]"><Count to={k.n} format={k.f} /></div><div className="text-[14px] text-mist">{k.t}</div></Link>))}</div>
      </section>
      <p className="mt-3 text-[14.5px] text-slate-600">From {plural(info.sources.length, 'source')}{info.from && <>, orders from {fmtDate(info.from)} to {fmtDate(info.to)}</>}. {info.sample && 'This is synthetic sample data. '}<Link to="/data" className="link">Change the data</Link></p>
      {top && <Link to={`/companies/${top.account_id}`} className="stage mt-5 grid items-center gap-x-8 p-5 transition-shadow hover:shadow-lg sm:grid-cols-[230px_minmax(0,1fr)] sm:p-6">
        <RobotDrawing machine={top.machine!} parts={top.parts} label="" className="mx-auto max-h-56" />
        <div><h2 className="text-[21px] font-semibold leading-snug sm:text-[25px]">{top.account} is {top.level.toLowerCase()} building {top.a}</h2><p className="mt-1.5 text-[15px] text-mist">They have {top.have} of {top.total} parts from you.{gap.length > 0 && <> Missing: <span className="text-flare">{gap.map((p) => p.label.toLowerCase()).join(', ')}</span>, worth {inr(top.value)}.</>}</p><span className="mt-3 inline-flex items-center gap-1.5 text-[15px] font-semibold text-glow">See their robot<ArrowRight className="h-4 w-4" /></span></div>
      </Link>}
      <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)] lg:items-start">
        <section className="card">
          <div className="flex items-baseline justify-between gap-3 border-b border-hairline px-4 py-3.5 sm:px-5"><h2 className="text-[17px] font-semibold">Most likely to buy next</h2><Link to="/needs" className="link text-[14px]">See all {d.needs_total}</Link></div>
          <ul className="divide-y divide-slate-100">{d.needs.map((n) => (
            <li key={`${n.account_id}${n.sku}`} className="px-4 py-3.5 sm:px-5">
              <div className="flex items-start gap-3.5"><Ring value={n.sure} size={46} text={`${n.sure}%`} label={`${n.sure}% likely`} />
                <div className="min-w-0 flex-1"><div className="flex items-baseline justify-between gap-3"><Link to={`/companies/${n.account_id}`} className="text-[15px] font-semibold hover:underline">{n.account}</Link><span className="num shrink-0 text-[14px] text-slate-600">{inr(n.value)}</span></div><div className="text-[14.5px]">{n.qty > 1 && `${n.qty} × `}{n.name}</div><p className="mt-0.5 text-[14px] text-slate-600">{n.reasons[0].text}</p></div>
              </div>
            </li>))}</ul>
        </section>
        <div className="space-y-6">
          {d.leaving.top.length > 0 && <section className="card"><div className="flex items-baseline justify-between gap-3 border-b border-hairline px-4 py-3.5 sm:px-5"><h2 className="text-[17px] font-semibold">Going quiet</h2><Link to="/leaving" className="link text-[14px]">See all {d.leaving.customers}</Link></div>
            <ul className="divide-y divide-slate-100">{d.leaving.top.map((r) => <li key={r.account_id} className="px-4 py-3 sm:px-5"><div className="flex items-baseline justify-between gap-3"><Link to={`/companies/${r.account_id}`} className="font-semibold hover:underline">{r.account}</Link><span className="num shrink-0 text-[14px] text-alert">{r.since} days</span></div><p className="text-[14px] text-slate-600">Usually orders every {r.usual} days.{r.why[0] && ` ${r.why[0].kind}.`}</p></li>)}</ul></section>}
          {d.trend.length > 1 && <section className="card p-4 sm:p-5"><h2 className="mb-3 text-[17px] font-semibold">Sales by {d.trend[0].by}</h2><Trend rows={d.trend} /></section>}
          <section className="card">
            <div className="flex items-baseline justify-between gap-3 border-b border-hairline px-4 py-3.5 sm:px-5"><h2 className="text-[17px] font-semibold">New customers to call</h2><Link to="/leads" className="link text-[14px]">See all</Link></div>
            <ul className="divide-y divide-slate-100">{d.leads.map((l) => <li key={l.account_id} className="px-4 py-3 sm:px-5"><div className="flex items-baseline justify-between gap-3"><Link to={`/leads?open=${l.account_id}`} className="font-semibold hover:underline">{l.name}</Link><span className="num shrink-0 text-[14px] text-slate-600">{l.score} of 100</span></div><p className="text-[14px] text-slate-600">{l.reasons[0].title}</p></li>)}</ul>
          </section>
          {d.problems.length > 0 && <section className="card">
            <h2 className="border-b border-hairline px-4 py-3.5 text-[17px] font-semibold sm:px-5">Fix before selling</h2>
            <ul className="divide-y divide-slate-100">{d.problems.map((p) => <li key={p.ev} className="px-4 py-3 sm:px-5"><div className="flex items-start justify-between gap-3"><Link to={`/companies/${p.account_id}`} className="font-semibold hover:underline">{p.account}</Link><Tag tone={p.severity === 'Critical' ? 'red' : 'amber'}>{p.severity}</Tag></div><p className="text-[14px] text-slate-600">{p.subject}</p><div className="mt-1"><Proof ids={[p.ev]} /></div></li>)}</ul>
          </section>}
        </div>
      </div>
    </div>
  )
}

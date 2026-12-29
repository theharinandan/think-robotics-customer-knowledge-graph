import { Phone } from 'lucide-react'
import { useApi } from '../lib/api'
import { inr } from '../lib/format'
import { Link } from '../lib/router'
import { plural, type LeavingPage, type Quiet } from '../lib/site'
import { How, Page, Proof, Tag } from '../components/site'
import { Count, Heartbeat } from '../components/visual'
import { ErrorBox, Loading, cx } from '../components/ui'

export function Reasons({ r, dark }: { r: Pick<Quiet, 'why'>; dark?: boolean }) {
  if (!r.why.length) return <p className={cx('text-[14.5px]', dark ? 'text-mist' : 'text-slate-600')}>No reason in the records. Call and ask how the last order went.</p>
  return <ul className="space-y-2.5">{r.why.map((w) => <li key={w.kind + w.ev} className="text-[14.5px]"><span className="font-semibold">{w.kind}.</span> {w.text}. <span className={dark ? 'text-flare' : 'font-medium text-cobalt'}>{w.do}</span> <Proof ids={[w.ev]} /></li>)}</ul>
}

export default function Leaving() {
  const { data: d, error } = useApi<LeavingPage>('/api/leaving')
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Listening to the order rhythm" />
  const gone = d.items.filter((r) => r.level === 'Leaving').length
  if (!d.enough) return (
    <Page title="Customers leaving" lead="Each customer is compared with their own order rhythm.">
      <section className="stage p-6 sm:p-8"><h2 className="text-[22px] font-semibold">This data covers {plural(d.span, 'day')}, which is too short</h2><p className="mt-2 max-w-[60ch] text-[15px] text-mist">A rhythm needs at least {d.need_days} days of orders and {d.need_orders} orders from a customer. We show nothing rather than guess. Load a longer file, or try the synthetic 12-month sample.</p><Link to="/data" className="btn-glow mt-5">Upload data</Link></section>
    </Page>)
  const t = d.tested
  return (
    <Page title="Customers leaving" lead="Each customer is compared with their own order rhythm. When the silence is unusual for them, they appear here with the likely reason.">
      <section className="stage p-5 sm:p-7">
        <dl className="flex flex-wrap gap-x-12 gap-y-4">
          {([['quiet for too long', <Count key="a" to={d.items.length} />], ['probably leaving', <Count key="b" to={gone} />], ['their sales in a year', <Count key="c" to={d.at_risk} format={(n) => inr(n)} />], ['customers watched', <Count key="d" to={d.watched} />]] as const).map(([k, v], i) => <div key={k} className="flex flex-col-reverse"><dt className="text-[14px] text-mist">{k}</dt><dd className={cx('text-[30px] font-semibold leading-tight', i === 1 && 'text-[#FF9C8A]')}>{v}</dd></div>)}
        </dl>
        {d.items[0] && <div className="mt-6 border-t border-seam pt-5"><div className="mb-1 flex flex-wrap items-baseline justify-between gap-x-4"><Link to={`/companies/${d.items[0].account_id}`} className="text-[19px] font-semibold hover:underline">{d.items[0].account}</Link><span className="text-[14.5px] text-mist">Orders every {d.items[0].usual} days, silent for {d.items[0].since}</span></div><Heartbeat r={d.items[0]} today={d.today} /><div className="mt-4"><Reasons r={d.items[0]} dark /></div>
          <div className="mt-4 flex flex-wrap gap-2">{d.items[0].phone && <a className="btn-glow" href={`tel:${d.items[0].phone}`}><Phone className="h-4 w-4" />Call {d.items[0].contact ?? d.items[0].phone}</a>}<Link to={`/companies/${d.items[0].account_id}`} className="btn">Open the company</Link></div></div>}
        {!d.items.length && <p className="mt-5 text-[16px]">Nobody. All {d.watched} customers with a rhythm are ordering as usual.</p>}
      </section>
      <ul className="mt-5 grid gap-4 lg:grid-cols-2">{d.items.slice(1).map((r) => (
        <li key={r.account_id} className="card p-4 sm:p-5">
          <div className="flex items-start justify-between gap-3"><div className="min-w-0"><Link to={`/companies/${r.account_id}`} className="text-[16.5px] font-semibold hover:underline">{r.account}</Link><p className="text-[14px] text-slate-600">{[r.industry, r.city].filter(Boolean).join(', ')}</p></div><div className="shrink-0 text-right"><Tag tone={r.level === 'Leaving' ? 'red' : 'amber'}>{r.level}</Tag><div className="num mt-1 text-[14px] text-slate-600">{inr(r.year_value)} a year</div></div></div>
          <p className="mt-2 text-[14.5px]">Orders every <strong className="num">{r.usual} days</strong>, now silent for <strong className="num">{r.since}</strong>.</p>
          <Heartbeat r={r} today={d.today} dark={false} />
          <div className="mt-3 border-t border-slate-100 pt-3"><Reasons r={r} /></div>
        </li>))}</ul>
      <div className="mt-6"><How>
        <ol className="list-decimal space-y-2 pl-5">
          <li><span className="font-medium">Their rhythm.</span> The middle number of days between their own orders. It needs {d.need_orders} orders, so new customers are not judged.</li>
          <li><span className="font-medium">What is unusual.</span> At 1.5 times their gap they are slowing down, at 2.2 times probably leaving. It must also be rare: we check how often customers in this data were silent for that long and still ordered again.</li>
          <li><span className="font-medium">Why.</span> We look for an open complaint, an enquiry without an order, an overdue payment or shrinking orders near that time. It is a likely reason, not a proven one.</li>
        </ol>
        {t && t.enough && t.right !== null && <p className="mt-4"><span className="font-medium">Tested by going back in time.</span> With only the orders known on earlier days, {t.flagged} alerts would have been raised. In <strong className="num">{Math.round(t.right * 100)}%</strong> of them the customer ordered nothing in the next 60 days. Without an alert that happened in <span className="num">{Math.round((t.normal ?? 0) * 100)}%</span>.</p>}
        {t && !t.enough && <p className="mt-4 text-slate-600">There are too few past alerts in this data to test it.</p>}
      </How></div>
    </Page>
  )
}

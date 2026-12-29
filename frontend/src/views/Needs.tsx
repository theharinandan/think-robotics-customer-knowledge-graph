import { useMemo, useState } from 'react'
import { useApi } from '../lib/api'
import { inr } from '../lib/format'
import { plural, type NeedsPage } from '../lib/site'
import { Bar, How, Page } from '../components/site'
import { NeedCard } from '../components/NeedCard'
import { Ring } from '../components/visual'
import { Empty, ErrorBox, Loading, cx } from '../components/ui'

const KIND: Record<string, string> = { ASKED: 'Asked for a price', REORDER: 'Time to reorder', ALSO_BUY: 'Also bought', NEWS: 'In the news', ENGINEER: 'Technical follow-on' }

export default function Needs() {
  const { data: d, error } = useApi<NeedsPage>('/api/needs')
  const [kind, setKind] = useState('all')
  const [n, setN] = useState(20)
  const rows = useMemo(() => (d?.items ?? []).filter((x) => kind === 'all' || x.reasons.some((r) => r.kind === kind)), [d, kind])
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Working out next needs" />
  const best = d.tested.methods.find((m) => m.method === d.tested.used)
  const kinds: [string, string][] = [
    ['Asked for a price', 'An enquiry with no order for that product since. Newer ones count more.'],
    ['Time to reorder', 'The middle number of days between their own orders of the product. If they bought once, the usual gap of other buyers.'],
    ['Also bought', `A recommendation model, learned from the orders in this data. ${best?.name ?? ''}. Shown only if at least 3 other customers did it and it is at least 1.2 times the normal rate.`],
    ['In the news', 'Funding, a tender or a new plant in the last 120 days.'],
    ['Technical follow-on', 'Rules written with product knowledge, for example a development kit that leads to a production module.']]
  return (
    <Page title="Next needs" lead={`What ${plural(d.customers, 'customer')} will probably need next, worth ${inr(d.value)} at list price if they all buy. Each one shows its reason and the records behind it.`}>
      <section className="stage mb-5 grid grid-cols-3 gap-px !bg-none !bg-seam sm:grid-cols-5">{Object.keys(KIND).map((k) => { const ks = d.items.filter((x) => x.reasons.some((r) => r.kind === k)); return <button key={k} disabled={!ks.length} aria-pressed={kind === k} onClick={() => { setKind(kind === k ? 'all' : k); setN(20) }} className={cx('flex flex-col items-center gap-2 px-2 py-4 text-center transition-colors disabled:cursor-default disabled:[&>*]:opacity-40 max-sm:last:col-span-1', kind === k ? 'bg-plate' : 'bg-night hover:bg-plate/70')}><Ring dark size={62} value={ks.length} max={d.items.length} text={ks.length} label={`${KIND[k]}: ${ks.length}`} /><span className="text-[14px] font-medium leading-tight">{KIND[k]}</span><span className="num text-[13.5px] text-mist">{inr(ks.reduce((s, x) => s + x.value, 0))}</span></button> })}</section>
      <div className="mt-3 grid gap-6 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)] lg:items-start">
        <section>
          {rows.length === 0 ? <div className="p-4"><Empty>Nothing here yet. It needs orders or enquiries in the data.</Empty></div> : <ul className="grid gap-3 [&>li]:rounded-lg [&>li]:border [&>li]:border-hairline [&>li]:bg-white">{rows.slice(0, n).map((x, i) => <NeedCard key={`${x.account_id}${x.sku}`} n={x} withCompany start={i === 0} />)}</ul>}
          {rows.length > n && <button className="btn mt-3 w-full" onClick={() => setN(n + 30)}>Show more ({rows.length - n} left)</button>}
        </section>
        <div className="space-y-6">
          {d.pairs.length > 0 && <section className="card p-4 sm:p-5">
            <h2 className="text-[17px] font-semibold">Bought together</h2>
            <p className="mt-0.5 text-[14px] text-slate-600">Customers who bought the first also bought the second.</p>
            <ul className="mt-3 space-y-3.5">{d.pairs.slice(0, 7).map((p) => <li key={p.a + p.b} className="text-[14.5px]"><div>{p.a} <span className="text-slate-500">and</span> {p.b}</div><div className="mt-1 flex items-center gap-2.5"><Bar value={p.share} max={1} className="flex-1" /><span className="num shrink-0 text-[13.5px] text-slate-600">{p.both} of {p.of} buyers</span></div></li>)}</ul>
          </section>}
          <How>
            <p>Every customer is checked for five kinds of reason. Two different reasons for the same product make it more likely.</p>
            <dl className="mt-3 space-y-2.5">{kinds.map(([a, b]) => <div key={a}><dt className="font-medium">{a}</dt><dd className="text-slate-600">{b}</dd></div>)}</dl>
            <h3 className="mt-5 font-semibold">Which model is best on this data</h3>
            {d.tested.enough ? <>
              <p className="mt-1 text-slate-600">We hid one bought product at a time ({d.tested.cases} times, {d.tested.customers} customers) and let each method guess it. The figure shows how often it was in the first three guesses. The best one is used.</p>
              <ul className="mt-3 space-y-2.5">{d.tested.methods.map((m) => <li key={m.method}><div className={cx('flex justify-between gap-3 text-[14px]', m.method === d.tested.used && 'font-semibold')}><span>{m.name.split(':')[0].split(' (')[0]}{m.method === d.tested.used && ' (in use)'}</span><span className="num">{Math.round((m.hit3 ?? 0) * 100)}%</span></div><Bar value={m.hit3 ?? 0} max={1} tone={m.method === d.tested.used ? 'accent' : 'grey'} className="mt-1" /></li>)}</ul>
              <p className="mt-2 text-[13.5px] text-slate-500">Three random guesses would be right about {Math.round(d.tested.random * 100)}% of the time.</p>
            </> : <p className="mt-1 text-slate-600">There are too few repeat customers in this data to test it yet.</p>}
            <p className="mt-4 text-[13.5px] text-slate-500">The percentage on each need is a score we set from these rules, not a promise. Won and lost deals would let it be tuned.</p>
          </How>
        </div>
      </div>
    </Page>
  )
}

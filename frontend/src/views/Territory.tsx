import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { Loader2, Search, X } from 'lucide-react'
import { post, useApi, useDataVersion, type Facet, type TerritoryResult } from '../lib/api'
import { fmtDate, inr } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import { plural, type Company } from '../lib/site'
import { Bar, How, Page, Proof, Tag } from '../components/site'
import { IndiaMap } from '../components/IndiaMap'
import { Empty, ErrorBox } from '../components/ui'

const most = (xs: (string | null)[]) => { const n: Record<string, number> = {}; xs.forEach((x) => { if (x) n[x] = (n[x] ?? 0) + 1 }); return Object.entries(n).sort((a, b) => b[1] - a[1]).map(([k]) => k) }

export default function Territory() {
  const { search, navigate } = useRouter()
  const asked = search.get('q') ?? ''
  const version = useDataVersion()
  const { data: all } = useApi<{ items: Company[] }>('/api/companies')
  const [q, setQ] = useState(asked)
  const [r, setR] = useState<TerritoryResult | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [n, setN] = useState(15)
  const run = async (body: { query: string; facets?: Facet[] }) => { setBusy(true); setErr(null); try { setR(await post<TerritoryResult>('/api/territory/query', body)) } catch (e) { setErr((e as Error).message) } finally { setBusy(false) } }
  useEffect(() => { setQ(asked); void run({ query: asked }) }, [asked, version]) // eslint-disable-line react-hooks/exhaustive-deps
  const examples = useMemo(() => {
    const c = (all?.items ?? []).filter((x) => x.customer)
    const cities = most(c.map((x) => x.city)), kinds = most(c.map((x) => x.industry))
    return cities.length && kinds.length ? [`${kinds[0]} customers in ${cities[0]}`, `${cities[1] ?? cities[0]} customers with open support tickets`, 'Customers with spend above 5 lakh', `Customers in ${cities[0]} who have not ordered in 2 weeks`] : []
  }, [all])
  const go = (t: string) => navigate(`/territory?q=${encodeURIComponent(t.trim())}`)
  const submit = (e: FormEvent) => { e.preventDefault(); if (q.trim() === asked) void run({ query: asked }); else go(q) }
  const top = Math.max(...(r?.hub_revenue ?? []).map((h) => h.revenue), 1)
  return (
    <Page title="Territory" lead="Ask in plain words by place, PIN code, industry, product, spend or last order. The result is ranked by sales, then by the latest order.">
      <IndiaMap shown={r ? new Set(r.rows.map((x) => x.account_id)) : null} filtered={!!r?.facets.length} onCity={(c) => go(`Customers in ${c}`)} />
      <form onSubmit={submit} role="search" className="mt-5 flex gap-2">
        <input className="input !h-12 !text-[16px]" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Territory question" placeholder="For example: drone companies in Pune with spend above 1 lakh" />
        <button className="btn-primary h-12 px-5" disabled={busy}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}<span className="max-sm:sr-only">Search</span></button>
      </form>
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {r && r.facets.length > 0 ? <><span className="text-[14px] text-slate-600">Understood as</span>{r.facets.map((f, i) => <button key={i} onClick={() => void run({ query: asked, facets: r.facets.filter((_, j) => j !== i) })} className="btn" aria-label={`Remove filter ${f.label}`}>{f.label}<X className="h-3.5 w-3.5 text-slate-500" /></button>)}{!!r.ignored?.length && <span className="text-[14px] text-review">Not understood: {r.ignored.join(', ')}</span>}</>
          : examples.map((x) => <button key={x} className="btn whitespace-normal text-left" onClick={() => go(x)}>{x}</button>)}
      </div>
      {err && <div className="mt-4"><ErrorBox error={err} /></div>}
      {r && <>
        <div className="mt-6 grid gap-6 lg:grid-cols-[minmax(0,2.2fr)_minmax(0,1fr)] lg:items-start">
          <section className="card overflow-hidden">
            <h2 className="border-b border-hairline px-4 py-3.5 text-[17px] font-semibold sm:px-5">{plural(r.kpis.matching_accounts, 'customer')}, {inr(r.kpis.total_revenue)} in sales</h2>
            {r.rows.length === 0 ? <div className="p-4"><Empty>No customer fits. Remove a filter to see more.</Empty></div> : <ol className="divide-y divide-slate-100">{r.rows.slice(0, n).map((x, i) => (
              <li key={x.account_id} className="flex gap-3 px-4 py-3.5 sm:px-5"><span className="num w-6 shrink-0 pt-0.5 text-[14px] text-slate-500">{i + 1}</span>
                <div className="min-w-0 flex-1"><div className="flex items-baseline justify-between gap-3"><Link to={`/companies/${x.account_id}`} className="text-[15.5px] font-semibold hover:underline">{x.name}</Link><span className="num shrink-0 font-semibold">{inr(x.revenue)}</span></div>
                  <div className="text-[14px] text-slate-600">{[x.vertical !== 'Unclassified' && x.vertical, x.city, x.pin].filter(Boolean).join(', ')}{x.last_order && `. Last order ${fmtDate(x.last_order)}`}</div>
                  <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1.5">{x.open_tickets > 0 && <Tag tone="amber">{plural(x.open_tickets, 'open problem')}</Tag>}{x.top_categories.map((c) => <Tag key={c}>{c}</Tag>)}<Proof ids={x.evidence} /></div></div></li>))}</ol>}
            {r.rows.length > n && <button className="w-full border-t border-hairline py-3.5 text-[14.5px] font-medium text-cobalt hover:bg-slate-50" onClick={() => setN(n + 30)}>Show more ({r.rows.length - n} left)</button>}
          </section>
          <div className="space-y-6">
            {r.hub_revenue.length > 0 && <section className="card p-4 sm:p-5"><h2 className="text-[17px] font-semibold">Sales by area</h2><ul className="mt-3 space-y-3">{r.hub_revenue.slice(0, 8).map((h) => <li key={h.region}><div className="flex justify-between gap-3 text-[14.5px]"><span>{h.region}</span><span className="num">{inr(h.revenue)}</span></div><Bar value={h.revenue} max={top} className="mt-1" /></li>)}</ul></section>}
            <How><p>Your words are turned into filters by fixed rules, with no language model, so the same question always gives the same answer. The product and industry words come from the loaded data. The filters then follow the links in the customer graph: place to customer, product to buyers, industry to customers.</p></How>
          </div>
        </div>
      </>}
    </Page>
  )
}

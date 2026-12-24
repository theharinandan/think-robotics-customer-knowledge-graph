import { useEffect, useMemo, useState } from 'react'
import { ArrowDownUp, Download, Loader2, Network, Search, X } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { downloadFrom, post, useApi, useDataVersion, type Facet, type TerritoryResult, type TerritoryRow } from '../lib/api'
import { useAuth } from '../lib/auth'
import { useUi } from '../lib/ui-store'
import { fmtDate, inr, inrAxis } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import { Badge, Card, CHART_GRID, CHART_INK, Empty, ErrorBox, EvList, Kpi, PageHeader, cx } from '../components/ui'

const FACET_TONE: Record<string, string> = {
  geo: 'border-blue-200 bg-blue-50 text-blue-800 dark:border-blue-900 dark:bg-blue-950/50 dark:text-blue-300',
  product: 'border-slate-300 bg-white text-ink dark:border-slate-600 dark:bg-slate-800 dark:text-slate-100',
  exclude_product: 'border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300',
  vertical: 'border-violet-200 bg-violet-50 text-violet-800 dark:border-violet-900 dark:bg-violet-950/40 dark:text-violet-300',
  trigger: 'border-teal-200 bg-teal-50 text-teal-800 dark:border-teal-900 dark:bg-teal-950/40 dark:text-teal-300',
  min_spend: 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300',
  max_spend: 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300',
  no_open_tickets: 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300',
  status: 'border-slate-300 bg-slate-100 text-slate-700 dark:border-slate-600 dark:bg-slate-800 dark:text-slate-200',
  purchased_within_days: 'border-cyan-200 bg-cyan-50 text-cyan-800 dark:border-cyan-900 dark:bg-cyan-950/40 dark:text-cyan-300',
  purchased_since: 'border-cyan-200 bg-cyan-50 text-cyan-800 dark:border-cyan-900 dark:bg-cyan-950/40 dark:text-cyan-300',
  pin: 'border-blue-200 bg-blue-50 text-blue-800 dark:border-blue-900 dark:bg-blue-950/50 dark:text-blue-300',
  open_tickets: 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300',
  text: 'border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300',
}

type SortKey = 'revenue' | 'health' | 'name' | 'open_pipeline' | 'signals'

export default function Territory() {
  const { search } = useRouter()
  const version = useDataVersion()
  const initial = search.get('q') ?? ''
  const summary = useApi<{ examples: string[] }>('/api/territory/summary')
  const [query, setQuery] = useState(initial)
  const { can } = useAuth()
  const { toast } = useUi()
  const [result, setResult] = useState<TerritoryResult | null>(null)
  const [facets, setFacets] = useState<Facet[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: 'revenue', dir: -1 })

  const run = async (q: string, f: Facet[] | null) => {
    setBusy(true)
    try {
      const r = await post<TerritoryResult>('/api/territory/query', f ? { query: q, facets: f } : { query: q })
      setResult(r); setFacets(r.facets); setErr(null)
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  useEffect(() => { void run(initial, null) }, [initial, version]) // eslint-disable-line react-hooks/exhaustive-deps

  const removeFacet = (i: number) => { const f = (facets ?? []).filter((_, j) => j !== i); void run(query, f) }
  const rows = useMemo(() => {
    const r = [...(result?.rows ?? [])]
    r.sort((a, b) => {
      const va = a[sort.key] as number | string, vb = b[sort.key] as number | string
      return (typeof va === 'string' ? va.localeCompare(String(vb)) : (va as number) - (vb as number)) * sort.dir
    })
    return r
  }, [result, sort])
  const th = (key: SortKey, label: string, right?: boolean) => (
    <th className={cx('table-head cursor-pointer select-none hover:text-ink', right && 'text-right')} onClick={() => setSort((s) => ({ key, dir: s.key === key ? (s.dir === 1 ? -1 : 1) : -1 }))}>
      <span className="inline-flex items-center gap-1">{label}{sort.key === key && <ArrowDownUp className="h-3 w-3" />}</span>
    </th>
  )
  const exportCsv = async () => {
    try { await downloadFrom('/api/territory/export', 'territory-query.csv', { query, facets }) } catch (e) { toast((e as Error).message, 'err') }
  }

  return (
    <div>
      <PageHeader eyebrow="Workflow 2" title="Territory Queries" subtitle="Ask in plain English. The transparent parser turns it into editable filter pills; free-text runs through a sanitized SQLite FTS5 index, so ESP32-S3, 6-DOF or stray quotes can't break the query." />
      <Card bodyClass="p-4">
        <form onSubmit={(e) => { e.preventDefault(); void run(query, null) }} className="flex gap-2">
          <div className="flex flex-1 items-center gap-2 rounded-lg border border-hairline bg-white px-3 focus-within:border-cobalt focus-within:ring-2 focus-within:ring-cobalt/15 dark:border-slate-700 dark:bg-slate-900">
            <Search className="h-4 w-4 text-slate-400" />
            <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="e.g. Karnataka and Pune accounts buying NVIDIA Jetson with spend > 5L" className="h-10 flex-1 bg-transparent text-[13.5px] outline-none" />
          </div>
          <button className="btn-primary px-4" disabled={busy}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : 'Run query'}</button>
        </form>
        <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
          <span className="text-[11.5px] text-slate-400">Try:</span>
          {(summary.data?.examples ?? []).map((ex) => <button key={ex} onClick={() => { setQuery(ex); void run(ex, null) }} className="rounded-full border border-hairline px-2.5 py-0.5 text-[11.5px] text-slate-600 hover:border-blue-200 hover:text-cobalt dark:border-slate-700 dark:text-slate-400">{ex}</button>)}
        </div>
        {facets && (
          <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-hairline pt-3 dark:border-slate-800">
            <span className="eyebrow mr-1">Parsed filters</span>
            {facets.length === 0 && <span className="text-[12px] text-slate-400">None — showing every account you can see</span>}
            {facets.map((f, i) => (
              <span key={`${f.type}-${i}`} className={cx('inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[12px] font-medium', FACET_TONE[f.type] ?? FACET_TONE.text)}>
                <span className="text-[10px] uppercase tracking-wide opacity-60">{f.type.replace(/_/g, ' ')}</span>{f.label}
                <button onClick={() => removeFacet(i)} className="ml-0.5 rounded-full p-0.5 hover:bg-black/5" aria-label={`Remove ${f.label}`}><X className="h-3 w-3" /></button>
              </span>
            ))}
            {result?.fts_query && <span className="ml-auto font-mono text-[11px] text-slate-400">FTS5 MATCH {result.fts_query}</span>}
          </div>
        )}
      </Card>

      {err && <div className="mt-4"><ErrorBox error={err} /></div>}
      {result && (
        <>
          <div className="mt-4 grid grid-cols-2 gap-3 xl:grid-cols-4">
            <Kpi label="Matching Accounts" value={result.kpis.matching_accounts} />
            <Kpi label="Total Revenue" value={inr(result.kpis.total_revenue)} />
            <Kpi label="High-Priority Signals" value={result.kpis.high_priority_signals} tone={result.kpis.high_priority_signals ? 'alert' : 'ink'} hint="Immediate or support-gated" />
            <Kpi label="Open Pipeline" value={inr(result.kpis.open_pipeline)} tone="cobalt" hint="RFQs + signal value" />
          </div>
          <div className="mt-4 grid gap-4 xl:grid-cols-[1fr_2.2fr]">
            <Card title="Regional Hub Revenue" eyebrow="Matching accounts only">
              {result.hub_revenue.length === 0 ? <Empty>No matching accounts.</Empty> : (
                <div className="h-[280px]">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={result.hub_revenue} layout="vertical" margin={{ top: 4, right: 12, left: 4, bottom: 4 }}>
                      <CartesianGrid horizontal={false} stroke={CHART_GRID} strokeDasharray="3 3" />
                      <XAxis type="number" xAxisId="rev" tickFormatter={inrAxis} tick={{ fontSize: 11, fill: CHART_INK }} axisLine={false} tickLine={false} />
                      <YAxis type="category" dataKey="region" tick={{ fontSize: 12, fill: CHART_INK }} axisLine={false} tickLine={false} width={74} />
                      <Tooltip formatter={(v) => [inr(Number(v)), 'Revenue']} contentStyle={{ borderRadius: 8, border: '1px solid #E2E8F0', fontSize: 12 }} />
                      <Bar xAxisId="rev" dataKey="revenue" fill="#1D4ED8" radius={[0, 6, 6, 0]} maxBarSize={28} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              )}
            </Card>
            <Card title="Accounts" eyebrow={`${rows.length} results · click headers to sort`} bodyClass="p-0" action={can('data:export') && <button className="btn" onClick={exportCsv} disabled={!rows.length} title="Export the full result (audited)"><Download className="h-3.5 w-3.5" />CSV</button>}>
              {rows.length === 0 ? <div className="p-4"><Empty>No accounts match. Remove a filter pill to widen the territory.</Empty></div> : (
                <div className="max-h-[520px] overflow-auto">
                  <table className="w-full">
                    <thead className="sticky top-0 bg-white dark:bg-slate-900"><tr>{th('name', 'Account')}<th className="table-head">Hub</th>{th('revenue', 'Revenue', true)}{th('open_pipeline', 'Pipeline', true)}{th('health', 'Health')}{th('signals', 'Signals')}<th className="table-head">Evidence</th><th className="table-head" /></tr></thead>
                    <tbody>{rows.map((r: TerritoryRow) => (
                      <tr key={r.account_id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                        <td className="table-cell"><Link to={`/briefs/${r.account_id}`} className="font-medium hover:text-cobalt">{r.name}</Link><div className="text-[11.5px] text-slate-500">{r.vertical} · {r.top_categories.join(', ')}</div></td>
                        <td className="table-cell text-[12px] text-slate-600 dark:text-slate-400">{r.area}<div className="num text-slate-400">{r.pin} · {r.branches} GSTIN</div></td>
                        <td className="table-cell num text-right">{inr(r.revenue)}<div className="text-[11px] text-slate-400">{fmtDate(r.last_order)}</div></td>
                        <td className="table-cell num text-right text-cobalt">{inr(r.open_pipeline)}</td>
                        <td className="table-cell num">{r.health}{r.open_tickets > 0 && <Badge tone="review" className="ml-1.5">{r.open_tickets} open</Badge>}</td>
                        <td className="table-cell num">{r.signals}</td>
                        <td className="table-cell"><EvList ids={r.evidence} max={2} /></td>
                        <td className="table-cell"><Link to={`/graph?account=${r.account_id}`} className="text-slate-400 hover:text-cobalt" title="Ego-graph"><Network className="h-4 w-4" /></Link></td>
                      </tr>
                    ))}</tbody>
                  </table>
                </div>
              )}
            </Card>
          </div>
        </>
      )}
    </div>
  )
}

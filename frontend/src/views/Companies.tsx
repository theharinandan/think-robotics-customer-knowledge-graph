import { useDeferredValue, useEffect, useMemo, useState } from 'react'
import { ChevronRight } from 'lucide-react'
import { useApi } from '../lib/api'
import { Link, useRouter } from '../lib/router'
import { fmtDate, inr } from '../lib/format'
import { plural, type Company } from '../lib/site'
import { Page, Pills, Tag } from '../components/site'
import { Empty, ErrorBox, Loading } from '../components/ui'

interface Data { items: Company[]; total: number; industries: string[]; cities: string[] }
type Show = 'all' | 'customers' | 'never' | 'attention'
const SHOW: Record<Show, (c: Company) => boolean> = { all: () => true, customers: (c) => c.customer, never: (c) => !c.customer, attention: (c) => c.open_problems > 0 }
const plain = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, '')

export default function Companies() {
  const { data, error } = useApi<Data>('/api/companies')
  const { navigate } = useRouter()
  const [q, setQ] = useState('')
  const [show, setShow] = useState<Show>('all')
  const [ind, setInd] = useState('')
  const [city, setCity] = useState('')
  const [sort, setSort] = useState('revenue')
  const [n, setN] = useState(40)
  const text = useDeferredValue(plain(q))
  useEffect(() => setN(40), [text, show, ind, city, sort])
  const rows = useMemo(() => {
    const r = (data?.items ?? []).filter((c) => SHOW[show](c) && (!ind || c.industry === ind) && (!city || c.city === city) && (!text || plain(c.name).includes(text) || plain(c.gstin ?? '').includes(text)))
    return sort === 'name' ? [...r].sort((a, b) => a.name.localeCompare(b.name)) : sort === 'recent' ? [...r].sort((a, b) => (b.last_order ?? '').localeCompare(a.last_order ?? '')) : r
  }, [data, text, show, ind, city, sort])
  if (error) return <ErrorBox error={error} />
  if (!data) return <Loading label="Loading companies" />
  const status = (c: Company) => c.open_problems ? <Tag tone="amber">{plural(c.open_problems, 'open problem')}</Tag> : c.open_enquiries ? <Tag tone="accent">Waiting for a price</Tag> : !c.customer ? <Tag>Never ordered</Tag> : null
  const count = (s: Show) => data.items.filter(SHOW[s]).length
  return (
    <Page title="Companies" lead="Each company once, with all its records joined. Open one for the full picture.">
      <div className="mb-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-[1.6fr_1fr_1fr_1fr]">
        <input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter by name or GSTIN" aria-label="Filter by name or GSTIN" />
        <select className="input" value={ind} onChange={(e) => setInd(e.target.value)} aria-label="Industry"><option value="">All industries</option>{data.industries.map((i) => <option key={i}>{i}</option>)}</select>
        <select className="input" value={city} onChange={(e) => setCity(e.target.value)} aria-label="City"><option value="">All cities</option>{data.cities.map((i) => <option key={i}>{i}</option>)}</select>
        <select className="input" value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort by"><option value="revenue">Highest sales first</option><option value="recent">Latest order first</option><option value="name">Name</option></select>
      </div>
      <Pills label="Show" value={show} onChange={setShow} items={[{ id: 'all', label: 'All', count: count('all') }, { id: 'customers', label: 'Customers', count: count('customers') }, { id: 'never', label: 'Never ordered', count: count('never') }, { id: 'attention', label: 'Open problems', count: count('attention') }]} />
      <section className="card mt-3 overflow-hidden">
        {rows.length === 0 ? <div className="p-4"><Empty>No company fits these filters.</Empty></div> : <>
          <table className="hidden w-full md:table">
            <thead><tr><th className="th pl-5">Company</th><th className="th">Place</th><th className="th text-right">Sales</th><th className="th text-right">Orders</th><th className="th">Last order</th><th className="th">Joined from</th><th className="th"><span className="sr-only">Status</span></th></tr></thead>
            <tbody>{rows.slice(0, n).map((c) => (
              <tr key={c.account_id} onClick={() => navigate(`/companies/${c.account_id}`)} className="cursor-pointer hover:bg-slate-50">
                <td className="td pl-5"><Link to={`/companies/${c.account_id}`} className="font-semibold">{c.name}</Link><div className="text-[13.5px] text-slate-500">{c.industry ?? 'Industry not known'}</div></td>
                <td className="td whitespace-nowrap">{c.city ?? 'Not known'}<div className="num text-[13.5px] text-slate-500">{c.pin}</div></td>
                <td className="td num text-right font-medium">{c.customer ? inr(c.revenue) : '–'}</td><td className="td num text-right">{c.orders || '–'}</td><td className="td whitespace-nowrap">{c.last_order ? fmtDate(c.last_order) : '–'}</td>
                <td className="td whitespace-nowrap text-slate-600">{plural(c.records, 'record')}</td><td className="td pr-5 text-right">{status(c)}</td>
              </tr>))}</tbody>
          </table>
          <ul className="divide-y divide-slate-100 md:hidden">{rows.slice(0, n).map((c) => (
            <li key={c.account_id}><button onClick={() => navigate(`/companies/${c.account_id}`)} className="flex w-full items-center gap-3 px-4 py-3.5 text-left">
              <span className="min-w-0 flex-1"><span className="block font-semibold leading-snug">{c.name}</span><span className="block text-[13.5px] text-slate-500">{[c.industry, c.city].filter(Boolean).join(', ')}</span><span className="mt-1 block text-[14px]">{c.customer && <><span className="num font-medium">{inr(c.revenue)}</span> in {plural(c.orders, 'order')} </>}{status(c)}</span></span>
              <ChevronRight className="h-4.5 w-4.5 shrink-0 text-slate-400" /></button></li>))}</ul>
          {rows.length > n && <button className="w-full border-t border-hairline py-3.5 text-[14.5px] font-medium text-cobalt hover:bg-slate-50" onClick={() => setN(n + 60)}>Show more ({rows.length - n} left)</button>}
        </>}
      </section>
    </Page>
  )
}

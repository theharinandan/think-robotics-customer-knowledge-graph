import { useMemo, useState } from 'react'
import { ExternalLink, Mail, MessageCircle, Phone } from 'lucide-react'
import { useApi } from '../lib/api'
import { fmtDate, inr } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import { plural, type Lead, type LeadsPage } from '../lib/site'
import { How, Page, Parts, Pills, Proof, Tag } from '../components/site'
import { Ring } from '../components/visual'
import { MessageSheet } from '../components/field'
import { Empty, ErrorBox, Loading, cx } from '../components/ui'

const TONE: Record<string, 'accent' | 'amber' | 'plain'> = { 'Call now': 'accent', 'Worth a call': 'amber', 'Keep watching': 'plain' }

export function LeadDetail({ l, titled = true }: { l: Lead; titled?: boolean }) {
  const [msg, setMsg] = useState(false)
  return (
    <div>
      {titled && <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div><h2 className="text-[20px] font-semibold leading-snug">{l.name}</h2><p className="text-[14.5px] text-slate-600">{[l.industry, l.city, l.pin].filter(Boolean).join(', ') || 'Place not known'}</p></div>
        <div className="text-right"><Ring value={l.score} size={68} label={`${l.score} of 100`} /><div className="mt-1"><Tag tone={TONE[l.level]}>{l.level}</Tag></div></div>
      </div>}
      <div className="flex flex-wrap gap-2">
        <button className="btn-primary" onClick={() => setMsg(true)}><MessageCircle className="h-4 w-4" />Write a message</button>
        {l.contact.phone && <a className="btn" href={`tel:${l.contact.phone}`}><Phone className="h-4 w-4" />{l.contact.phone}</a>}
        {l.contact.email && <a className="btn max-w-full overflow-hidden" href={`mailto:${l.contact.email}`}><Mail className="h-4 w-4 shrink-0" /><span className="truncate">{l.contact.email}</span></a>}
      </div>
      <h3 className="mt-6 text-[16px] font-semibold">Why now</h3>
      <ul className="mt-2 space-y-2.5">{l.reasons.map((r) => <li key={r.ev} className="text-[14.5px]"><span className="font-medium">{r.kind}.</span> {r.title}<div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13.5px] text-slate-500">{fmtDate(r.date)}<Proof ids={[r.ev]} />{r.url && <a href={r.url} target="_blank" rel="noreferrer" className="link inline-flex items-center gap-1">Open the source <ExternalLink className="h-3.5 w-3.5" /></a>}</div></li>)}</ul>
      <h3 className="mt-6 text-[16px] font-semibold">What to offer</h3>
      <ul className="mt-2 divide-y divide-slate-100">{l.offer.map((o) => <li key={o.sku} className="flex items-baseline justify-between gap-3 py-2 text-[14.5px]"><span>{o.name}<span className="block text-[13.5px] text-slate-500">{o.from.charAt(0).toUpperCase() + o.from.slice(1)}</span></span><span className="num shrink-0">{inr(o.price)}</span></li>)}</ul>
      {l.alike.length > 0 && <>
        <h3 className="mt-6 text-[16px] font-semibold">Customers like them</h3>
        <ul className="mt-2 space-y-2.5">{l.alike.map((a) => <li key={a.account_id} className="text-[14.5px]"><Link to={`/companies/${a.account_id}`} className="link">{a.name}</Link> <span className="num text-slate-500">{Math.round(a.similarity * 100)}% alike</span><div className="text-[13.5px] text-slate-600">Bought {a.bought.join(', ')}</div></li>)}</ul></>}
      <h3 className="mb-3 mt-6 text-[16px] font-semibold">How the {l.score} points add up</h3>
      <Parts parts={l.parts} />
      <p className="mt-5 text-[14px]"><Link to={`/companies/${l.account_id}`} className="link">Everything we know about {l.name}</Link></p>
      <MessageSheet open={msg} onClose={() => setMsg(false)} name={l.contact.name ?? l.name} message={l.message} />
    </div>
  )
}

export default function Leads() {
  const { data: d, error } = useApi<LeadsPage>('/api/newcustomers')
  const { search } = useRouter()
  const [level, setLevel] = useState('all')
  const [id, setId] = useState<number | null>(Number(search.get('open')) || null)
  const rows = useMemo(() => (d?.items ?? []).filter((l) => level === 'all' || l.level === level), [d, level])
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Looking for new customers" />
  const wide = window.innerWidth >= 1024
  const on = rows.find((l) => l.account_id === id) ?? (wide ? rows[0] : undefined)
  return (
    <Page title="Lead discovery" lead="Companies that have never ordered, from enquiries, your own lists and public information. Existing customers are matched first, so none of them appears here as new.">
      <Pills label="Level" value={level} onChange={setLevel} items={[{ id: 'all', label: 'All', count: d.items.length }, ...Object.keys(TONE).filter((k) => d.levels[k]).map((k) => ({ id: k, label: k, count: d.levels[k] }))]} />
      {rows.length === 0 ? <div className="mt-3"><Empty>No new companies in this data. <Link to="/radar" className="link">Project Radar</Link> can look for some in the news.</Empty></div> : (
        <div className="mt-3 grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)] lg:items-start">
          <ul className="card divide-y divide-slate-100 overflow-hidden">{rows.map((l) => (
            <li key={l.account_id}>
              <button onClick={() => setId(id === l.account_id && !wide ? null : l.account_id)} aria-expanded={on?.account_id === l.account_id} className={cx('block w-full px-4 py-3.5 text-left transition-colors', on?.account_id === l.account_id ? 'bg-tint' : 'hover:bg-slate-50')}>
                <span className="flex items-center gap-3.5"><Ring value={l.score} size={48} label={`${l.score} of 100`} /><span className="min-w-0 flex-1"><span className="block text-[15.5px] font-semibold leading-snug">{l.name}</span>
                <span className="block text-[13.5px] text-slate-500">{[l.industry, l.city].filter(Boolean).join(', ')}</span>
                <span className="mt-0.5 block text-[14px] text-slate-700">{l.reasons[0].title}</span></span></span>
              </button>
              {on?.account_id === l.account_id && <div className="border-t border-hairline p-4 lg:hidden"><LeadDetail l={l} titled={false} /></div>}
            </li>))}</ul>
          {on && <section className="card hidden max-h-[calc(100vh-6.5rem)] overflow-y-auto p-5 lg:sticky lg:top-20 lg:block"><LeadDetail key={on.account_id} l={on} /></section>}
        </div>
      )}
      <div className="mt-6"><How title="How leads are found and scored">
        <ol className="list-decimal space-y-2 pl-5">
          <li><span className="font-medium">Collect.</span> Every company with no invoice, from website enquiries, the customer list and public information.</li>
          <li><span className="font-medium">Match.</span> The same matching used for customers removes companies that already buy under another spelling.</li>
          <li><span className="font-medium">Compare.</span> Each one is compared with all {plural(d.customers, 'customer')} by text similarity (TF-IDF with cosine similarity): name, industry, enquiries and news. Rare words such as “cobot” count more than common ones. The closest five customers give the similarity and the products to offer.</li>
          <li><span className="font-medium">Score.</span> Up to 35 points for a reason to buy now, 35 for looking like customers who buy, and 10 each for a second source, customers in the same city, and contact details.</li>
        </ol>
        {d.tested.hit !== null && <p className="mt-4"><span className="font-medium">Does the similarity work?</span> We hid the orders of {d.tested.customers} customers and guessed three products from similar companies. At least one was right for <strong className="num">{Math.round(d.tested.hit * 100)}%</strong> of them. Always guessing the three best sellers gives <span className="num">{Math.round((d.tested.popular ?? 0) * 100)}%</span>.</p>}
        <p className="mt-3 text-slate-600">The similarity is learned from the data. The point limits are set by us.{d.held > 0 && ` ${plural(d.held, 'company is', 'companies are')} left out, because nothing is known except the name.`}</p>
      </How></div>
    </Page>
  )
}

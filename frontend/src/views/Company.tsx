import { useEffect, useState, type ReactNode } from 'react'
import { AlertTriangle, ExternalLink, Mail, Phone } from 'lucide-react'
import { useApi, type Brief, type LineageField, type PrepItem } from '../lib/api'
import { fmtDate, inr, SOURCE_LABEL } from '../lib/format'
import { Link } from '../lib/router'
import { plural, type CompanyNext, type Info } from '../lib/site'
import { Bar, Page, Pills, Proof, Tag } from '../components/site'
import { NeedCard } from '../components/NeedCard'
import { KitQuote } from '../components/KitQuote'
import { RobotStage } from '../components/Robot'
import { Heartbeat } from '../components/visual'
import { Reasons as Why } from './Leaving'
import { CustomerMap } from '../components/CustomerMap'
import { Loading, cx } from '../components/ui'
import { LeadDetail } from './Leads'

type Tab = 'overview' | 'orders' | 'identity' | 'links'

function Box({ title, aside, children, flush }: { title: string; aside?: ReactNode; children: ReactNode; flush?: boolean }) {
  return <section className="card overflow-hidden"><div className="flex items-baseline justify-between gap-3 border-b border-hairline px-4 py-3.5 sm:px-5"><h2 className="text-[17px] font-semibold">{title}</h2>{aside}</div><div className={flush ? '' : 'p-4 sm:p-5'}>{children}</div></section>
}
const Items = ({ rows }: { rows: PrepItem[] }) => <ul className="space-y-2.5">{rows.map((r) => <li key={r.text} className="text-[14.5px]">{r.text} <Proof ids={r.evidence.slice(0, 3)} /></li>)}</ul>

function Orders({ b }: { b: Brief }) {
  const [n, setN] = useState(8)
  const top = Math.max(...b.skus.map((s) => s.amount), 1)
  if (!b.invoices.length) return <p className="text-[15px]">They have never ordered.</p>
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)] lg:items-start">
      <Box title="What they buy"><ul className="space-y-4">{b.skus.map((s) => <li key={s.sku}><div className="flex items-baseline justify-between gap-3 text-[14.5px]"><span className="font-medium">{s.name}</span><span className="num shrink-0">{inr(s.amount)}</span></div><Bar value={s.amount} max={top} className="mt-1" /><div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13.5px] text-slate-500">{plural(s.qty, 'piece')} in {plural(s.orders, 'order')}<Proof ids={s.evidence} /></div></li>)}</ul></Box>
      <Box title="Orders" flush><ul className="divide-y divide-slate-100">{b.invoices.slice(0, n).map((i) => (
        <li key={i.ev} className="px-4 py-3 sm:px-5"><div className="flex items-baseline justify-between gap-3"><span className="font-medium">{fmtDate(i.date)}</span><span className="num font-semibold">{inr(i.amount)}</span></div><div className="text-[14px] text-slate-600">{i.lines.map((l) => `${l.qty} × ${l.name}`).join(', ')}</div><div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13.5px] text-slate-500">{i.invoice_no}{i.payment_status && <Tag tone={i.payment_status === 'Overdue' ? 'red' : 'plain'}>{i.payment_status}</Tag>}<Proof ids={[i.ev]} /></div></li>))}</ul>
        {b.invoices.length > n && <button className="w-full border-t border-hairline py-3 text-[14px] font-medium text-cobalt" onClick={() => setN(n + 20)}>Show {b.invoices.length - n} more</button>}</Box>
    </div>
  )
}

/** The newest thing each source says about one fact. */
function perSource(f: LineageField) {
  const by = new Map([[f.winning_source, { source: f.winning_source, value: f.golden_value, at: f.updated_at, same: true }]])
  for (const c of f.competing_values) {
    const same = c.value === f.golden_value || !f.disagree?.includes(c.source)
    const old = by.get(c.source)
    if (!old || (c.updated_at ?? '') > (old.at ?? '')) by.set(c.source, { source: c.source, value: c.value, at: c.updated_at, same })
  }
  return [...by.values()].sort((a, b) => Number(b.same) - Number(a.same))
}

function Identity({ b, id }: { b: Brief; id: number }) {
  const fields = Object.values(b.lineage).filter((f) => f.golden_value)
  return (
    <div className="space-y-6">
      <Box title="Who they are" aside={<Link to={`/merge/${id}`} className="link text-[14px]">See how the records merged</Link>} flush>
        <ul className="divide-y divide-slate-100">{fields.map((f) => (
          <li key={f.field} className="grid gap-x-6 gap-y-1 px-4 py-3 sm:grid-cols-[180px_minmax(0,1fr)_auto] sm:px-5">
            <span className="text-[14px] text-slate-500">{f.label}</span>
            <span className="min-w-0"><span className="break-words font-medium">{f.field === 'state_code' ? b.account.state_name ?? f.golden_value : f.golden_value}</span>
              {f.competing_values.some((c) => c.value !== f.golden_value) && <span className="block text-[13.5px] text-slate-500">Also seen: {[...new Set(f.competing_values.map((c) => c.value).filter((v) => v !== f.golden_value))].slice(0, 4).join(', ')}</span>}
              <span className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[13.5px] text-slate-600">{perSource(f).map((s) => <span key={s.source} className="inline-flex items-center gap-1.5" title={s.same ? 'Says the same' : `Says ${s.value}`}><span className={cx('h-2 w-2 rounded-full', s.same ? 'bg-cobalt' : 'bg-amber-500')} />{SOURCE_LABEL[s.source] ?? s.source}{s.at && `, last record ${fmtDate(s.at)}`}{!s.same && ' (disagrees)'}</span>)}<Proof ids={[f.source_record_id]} /></span></span>
            <span className="flex flex-wrap content-start gap-1.5 sm:justify-end">{f.single_source && <Tag>Only one source</Tag>}{perSource(f).some((s) => !s.same) ? <Tag tone="amber">Sources disagree</Tag> : !!f.disagree?.length && <Tag>{f.field === 'legal_name' ? 'Spelled in several ways' : 'Some older records differ'}</Tag>}{f.level && <Tag tone={f.level === 'Confirmed' ? 'accent' : f.level === 'Weak' ? 'amber' : 'plain'}>{f.level}{f.confidence !== undefined && ` ${Math.round(f.confidence * 100)}%`}</Tag>}</span>
          </li>))}</ul>
      </Box>
      {b.gstin_branches.length > 0 && <Box title={b.gstin_branches.length > 1 ? `${b.gstin_branches.length} GST registrations` : 'GST registration'}><ul className="space-y-3">{b.gstin_branches.map((g) => <li key={g.gstin} className="text-[14.5px]"><span className="num font-semibold">{g.gstin}</span><div className="text-slate-600">{[g.city, g.pin, g.state_name].filter(Boolean).join(', ')}, seen in {plural(g.record_ids.length, 'record')}</div></li>)}</ul><p className="mt-3 text-[13.5px] text-slate-500">The format and check digit are tested here. Whether a registration is active needs the GST portal.</p></Box>}
      <Box title="Where the records came from"><ul className="flex flex-wrap gap-2">{Object.entries(b.account.source_counts).map(([k, n]) => <li key={k}><Tag>{SOURCE_LABEL[k] ?? k}: {n}</Tag></li>)}</ul><Link to={`/sources?company=${id}`} className="btn mt-4">Switch a source off and see what stays known</Link></Box>
    </div>
  )
}

export default function Company({ id }: { id: number }) {
  const { data: b, error } = useApi<Brief>(`/api/briefs/${id}`)
  const { data: x } = useApi<CompanyNext>(`/api/companies/${id}/next`)
  const { data: info } = useApi<Info>('/api/data/info')
  const [tab, setTab] = useState<Tab>('overview')
  useEffect(() => { setTab('overview') }, [id])
  if (error) return <Page title="Company not found" lead="It may have been joined with another record, or belong to another territory."><Link to="/companies" className="btn-primary">All companies</Link></Page>
  if (!b || !x || b.account.account_id !== id || x.card.account_id !== id) return <Loading label="Opening the company" />
  const a = b.account
  const open = b.tickets.filter((t) => t.status !== 'Resolved')
  const asks = [...b.open_rfqs, ...b.active_quotes]
  const mail = b.contacts.find((c) => c.email)?.email
  const facts: [string, ReactNode][] = [['Sales', x.card.customer ? inr(a.lifetime_revenue) : 'None yet'], ['Orders', x.card.orders || 'None yet'], ['Last order', a.last_order_date ? fmtDate(a.last_order_date) : 'Never'], ['Buying stage', x.stage.stage], ['Records joined', <Link key="m" to={`/merge/${id}`} className="link">{a.record_ids.length}</Link>]]
  return (
    <Page title={a.name} lead={[a.vertical !== 'Unclassified' && a.vertical, a.area, a.city, a.pin, a.state_name].filter(Boolean).join(', ') || 'Place and industry not known'}
      action={<>{a.phone && <a className="btn" href={`tel:${a.phone}`}><Phone className="h-4 w-4" />{a.phone}</a>}{mail && <a className="btn max-w-full overflow-hidden" href={`mailto:${mail}`}><Mail className="h-4 w-4 shrink-0" /><span className="truncate">{mail}</span></a>}</>}>
      {x.rhythm?.level && info && <section className="stage mb-5 p-4 sm:p-6">
        <h2 className="text-[20px] font-semibold leading-snug">{x.rhythm.level === 'Leaving' ? 'They are probably leaving' : 'They are slowing down'}: silent for {x.rhythm.since} days, usually {x.rhythm.usual}</h2>
        <Heartbeat r={x.rhythm} today={info.as_of} /><div className="mt-4"><Why r={x.rhythm} dark /></div></section>}
      {x.robot?.machine && <div className="mb-5"><RobotStage r={x.robot} action={<KitQuote r={x.robot} />} /></div>}
      <dl className="card grid grid-cols-2 gap-x-4 gap-y-3 p-4 sm:grid-cols-3 sm:p-5 lg:grid-cols-5">{facts.map(([k, v]) => <div key={k}><dt className="text-[13.5px] text-slate-500">{k}</dt><dd className="num text-[18px] font-semibold leading-snug">{v}</dd></div>)}</dl>
      <div className="my-5"><Pills label="Part of the overview" value={tab} onChange={setTab} items={[{ id: 'overview', label: 'Brief' }, { id: 'orders', label: 'Orders', count: b.invoices.length }, { id: 'identity', label: 'Identity and evidence' }, { id: 'links', label: 'Connections' }]} /></div>

      {tab === 'overview' && <div className="grid gap-6 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)] lg:items-start">
        <div className="space-y-6">
          {x.needs.length > 0 && <Box title="What they will probably need next" flush><ul className="divide-y divide-slate-100">{x.needs.map((n, i) => <NeedCard key={n.sku} n={n} start={i === 0} />)}</ul></Box>}
          {x.lead && <Box title={`New customer score: ${x.lead.score} of 100`}><LeadDetail l={x.lead} titled={false} /></Box>}
          <Box title="Before you call">
            <h3 className="mb-1.5 text-[15px] font-semibold">Start with</h3><Items rows={[b.meeting_prep.opening_hook]} />
            <h3 className="mb-1.5 mt-5 text-[15px] font-semibold">Ask</h3><Items rows={b.meeting_prep.discovery_questions} />
            <h3 className="mb-1.5 mt-5 text-[15px] font-semibold">Watch out for</h3><Items rows={b.meeting_prep.risk_mitigation} />
          </Box>
        </div>
        <div className="space-y-6">
          {open.length > 0 && <Box title={plural(open.length, 'open problem')}><ul className="space-y-3">{open.map((t) => <li key={t.ev} className="text-[14.5px]"><div className="flex items-start gap-2"><AlertTriangle className={cx('mt-0.5 h-4 w-4 shrink-0', t.severity === 'Critical' ? 'text-alert' : 'text-review')} /><span className="font-medium">{t.subject}</span></div><div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 pl-6 text-[13.5px] text-slate-500">{t.severity}, {fmtDate(t.date)}<Proof ids={[t.ev]} /></div></li>)}</ul></Box>}
          {x.robot && !x.robot.machine && <Box title="What they build"><p className="text-[16px] font-semibold">Not sure yet</p><p className="mt-0.5 text-[14.5px] text-slate-600">{x.robot.why}{x.robot.guesses.length > 1 && ` It could be ${x.robot.guesses.slice(0, 3).map((g) => g.name.toLowerCase()).join(', ')}.`}</p></Box>}
          {x.rhythm && !x.rhythm.level && info && <Box title="Order rhythm"><p className="text-[14.5px]">Orders about every <strong className="num">{x.rhythm.usual} days</strong>. Last one {x.rhythm.since} days ago, as usual.</p><Heartbeat r={x.rhythm} today={info.as_of} dark={false} /></Box>}
          <Box title="Buying stage"><p className="text-[16px] font-semibold">{x.stage.stage}</p><p className="mt-0.5 text-[14.5px] text-slate-600">{x.stage.why}. <Proof ids={x.stage.evidence} /></p><p className="mt-2 text-[14.5px]">{x.stage.do}.</p></Box>
          {asks.length > 0 && <Box title="Open enquiries"><ul className="space-y-3">{asks.map((r) => <li key={r.ev} className="text-[14.5px]"><div className="font-medium">{r.items.map((i) => `${i.qty} × ${i.name}`).join(', ') || 'General enquiry'}</div><div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13.5px] text-slate-500">{[r.rfq_no, fmtDate(r.date), r.est_value ? inr(r.est_value) : null].filter(Boolean).join(', ')}<Proof ids={[r.ev]} /></div></li>)}</ul></Box>}
          {b.contacts.length > 0 && <Box title="People"><ul className="space-y-3">{b.contacts.slice(0, 6).map((c) => <li key={c.record_id + c.email + c.name} className="text-[14.5px]"><div className="font-medium">{c.name}</div><div className="break-words text-slate-600">{[c.title === '—' ? null : c.title, c.email].filter(Boolean).join(', ')}</div><Proof ids={[c.ev]} /></li>)}</ul></Box>}
          {b.public_momentum.length > 0 && <Box title="In the news"><ul className="space-y-3">{b.public_momentum.map((p) => <li key={p.ev} className="text-[14.5px]"><div className="font-medium">{p.title}</div><div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13.5px] text-slate-500">{p.kind}, {fmtDate(p.date)}<Proof ids={[p.ev]} />{/^https?:/.test(p.url ?? '') && <a href={p.url} target="_blank" rel="noreferrer" className="link inline-flex items-center gap-1">Source <ExternalLink className="h-3.5 w-3.5" /></a>}</div></li>)}</ul><p className="mt-3 text-[13.5px] text-slate-500">Reported by others and not checked by us.</p></Box>}
        </div>
      </div>}
      {tab === 'orders' && <Orders b={b} />}
      {tab === 'identity' && <Identity b={b} id={id} />}
      {tab === 'links' && <CustomerMap id={id} />}
    </Page>
  )
}

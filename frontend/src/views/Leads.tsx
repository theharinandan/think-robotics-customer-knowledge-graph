import { useState, type ReactNode } from 'react'
import { ArrowUpRight, ExternalLink, FileUp, ListChecks, Loader2, MessageCircle, UserPlus } from 'lucide-react'
import { api, bumpData, post, upload, useApi, type Lead } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, inr } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import type { Message } from '../lib/sales'
import { useUi } from '../lib/ui-store'
import { MessageSheet } from '../components/field'
import { Badge, Card, ErrorBox, EvList, Loading, PageHeader, cx } from '../components/ui'

type LeadWithMessage = Lead & { message: Message }
interface LeadsResp { prospects: LeadWithMessage[]; whitespace: LeadWithMessage[]; summary: { net_new: number; whitespace: number; est_value: number } }
type Status = 'new' | 'unsure' | 'customer' | 'known' | 'repeat' | 'skipped'
interface Row {
  row: number; name: string; city: string | null; note: string; contact: string | null; gstin_ok: boolean | null; given: Record<string, string>; status: Status; why: string[]; do_not_contact: boolean
  account?: { account_id: number | null; name: string | null; kind: string } | null; score?: number; level?: 'Call first' | 'Worth a call' | 'Later'; vertical?: string | null
  pitch?: { sku: string; name: string }[]; pitch_from?: 'asked' | 'similar' | null; first_order?: number | null; message?: Message
}
interface CheckResp { items: Row[]; summary: Record<Status | 'rows' | 'call_first', number> }
interface Profile { vertical: string; customers: number; first_order: number; lifetime: number; again: number; starts_with: { sku: string; name: string; count: number }[]; cities: Record<string, number> }
interface Intro { account_id: number; name: string; vertical: string; city: string | null; contact: string | null; orders: number; lifetime: number; why: string; message: Message }
interface WhereResp { profiles: Profile[]; introductions: Intro[]; places: { who: string; fits: string | null; why: string; links: { label: string; url: string }[] }[] }
type Say = (name: string, message: Message) => void

const LEVEL = { 'Call first': 'verified', 'Worth a call': 'cobalt', Later: 'slate' } as const
const short = (name: string) => name.split(' (')[0].split(' — ')[0]

// ---------------------------------------------------------------- check a list
function NewRow({ r, picked, onPick, say }: { r: Row; picked: boolean; onPick?: () => void; say: Say }) {
  return (
    <li className="card p-3.5">
      <div className="flex items-start gap-3">
        {onPick && <input type="checkbox" className="mt-1 h-5 w-5 shrink-0 accent-cobalt" checked={picked} onChange={onPick} aria-label={`Choose ${r.name}`} />}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-1.5">
            {r.level && <Badge tone={LEVEL[r.level]}>{r.level}</Badge>}
            {r.status === 'unsure' && <Badge tone="review">Check first</Badge>}
            {r.do_not_contact && <Badge tone="alert">Asked to be deleted, do not contact</Badge>}
            {r.gstin_ok === false && <Badge tone="review">GSTIN is not valid</Badge>}
          </div>
          <h3 className="mt-1 text-[15px] font-semibold leading-snug">{r.name}</h3>
          <div className="text-[12.5px] text-slate-500">{[r.vertical, r.city, r.contact].filter(Boolean).join(' · ') || 'Only a name in the list'}</div>
        </div>
        <div className="shrink-0 text-right"><div className="num text-[22px] font-semibold leading-none text-cobalt dark:text-blue-400">{r.score}</div><div className="mt-0.5 text-[11px] text-slate-400">out of 100</div></div>
      </div>
      {r.why.length > 0 && <ul className="mt-2 list-disc space-y-0.5 pl-4 text-[13px] leading-snug text-slate-700 marker:text-slate-300 dark:text-slate-300">{r.why.map((w) => <li key={w}>{w}</li>)}</ul>}
      {!!r.pitch?.length && (
        <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-[13px] dark:bg-slate-800/60">
          <b className="font-semibold">Talk about:</b> {r.pitch.map((p) => short(p.name)).join(', ')}
          <span className="block text-[12px] text-slate-500">{r.pitch_from === 'asked' ? 'They asked for this.' : 'Similar customers bought this in their first order.'}{r.first_order ? ` A usual first order in this field is ${inr(r.first_order)}.` : ''}</span>
        </p>
      )}
      <div className="mt-2.5 flex flex-wrap gap-2">
        {r.message && !r.do_not_contact && <button className="btn" onClick={() => say(r.name, r.message!)}><MessageCircle className="h-4 w-4" />Message</button>}
        {r.account?.account_id && <Link to={`/meet/${r.account.account_id}`} className="btn">Open {r.account.name}<ArrowUpRight className="h-3.5 w-3.5" /></Link>}
      </div>
    </li>
  )
}

function Known({ title, about, rows }: { title: string; about: string; rows: Row[] }) {
  if (!rows.length) return null
  return (
    <Card title={`${title} (${rows.length})`} className="mt-4">
      <p className="mb-2 text-[12.5px] text-slate-500">{about}</p>
      <ul className="divide-y divide-hairline dark:divide-slate-800">
        {rows.map((r) => (
          <li key={r.row} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 py-2 text-[13.5px]">
            <span className="min-w-0"><span className="font-medium">{r.name || `Row ${r.row}`}</span> <span className="text-[12.5px] text-slate-500">{r.why.join('. ')}</span></span>
            {r.account && (r.account.account_id ? <Link to={`/meet/${r.account.account_id}`} className="font-medium text-cobalt hover:underline dark:text-blue-400">{r.account.name}</Link> : <span className="text-slate-500">Looked after by another team</span>)}
          </li>
        ))}
      </ul>
    </Card>
  )
}

function CheckList({ say, onSaved }: { say: Say; onSaved: () => void }) {
  const [text, setText] = useState('')
  const [listName, setListName] = useState('')
  const [res, setRes] = useState<CheckResp | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState<'check' | 'save' | null>(null)
  const [picked, setPicked] = useState<Set<number>>(new Set())
  const { toast } = useUi()

  const run = async (body: { text?: string; file?: File }) => {
    setBusy('check'); setError(null)
    const form = new FormData()
    if (body.file) form.append('file', body.file); else form.append('text', body.text ?? '')
    try {
      const r = await upload<CheckResp>('/api/leads/check', form)
      setRes(r)
      setPicked(new Set(r.items.filter((x) => x.status === 'new' && x.level !== 'Later' && !x.do_not_contact).map((x) => x.row)))
      if (body.file) setListName((n) => n || body.file!.name.replace(/\.\w+$/, ''))
    } catch (e) { setRes(null); setError((e as Error).message) } finally { setBusy(null) }
  }
  const sample = async () => {
    try { const s = await api<{ text: string }>('/api/leads/sample'); setText(s.text); setListName('Pune robotics fair'); await run({ text: s.text }) } catch (e) { setError((e as Error).message) }
  }
  const by = (s: Status) => (res?.items ?? []).filter((x) => x.status === s)
  const chosen = by('new').filter((x) => picked.has(x.row))
  const save = async () => {
    setBusy('save')
    try {
      const r = await post<{ saved: number; outside_territory: number }>('/api/leads/save', { list_name: listName.trim() || 'My list', rows: chosen.map((x) => x.given) })
      toast(`${r.saved} added to new leads${r.outside_territory ? `. ${r.outside_territory} outside your usual area stay with you` : ''}`)
      setRes(null); setText(''); setListName(''); bumpData(); onSaved()
    } catch (e) { toast((e as Error).message, 'err') } finally { setBusy(null) }
  }
  const s = res?.summary
  return (
    <div>
      <section className="card p-4">
        <label htmlFor="list" className="text-[14px] font-semibold">Paste a list of companies</label>
        <p className="mt-0.5 text-[12.5px] text-slate-500">Trade fair visitors, IndiaMART enquiries, a school list. One company on each line, or copy the rows from Excel. Nothing is saved until you choose to.</p>
        <textarea id="list" value={text} onChange={(e) => setText(e.target.value)} rows={5} spellCheck={false} placeholder={'Shree Drones, Coimbatore, wants LiDAR\nCity Public School, Pune, tinkering lab'}
          className="mt-2 w-full rounded-lg border border-hairline bg-white p-3 text-[16px] leading-relaxed outline-none focus:border-cobalt sm:text-[13.5px] dark:border-slate-700 dark:bg-slate-900" />
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <button className="btn-primary" disabled={!text.trim() || busy !== null} onClick={() => run({ text })}>{busy === 'check' ? <Loader2 className="h-4 w-4 animate-spin" /> : <ListChecks className="h-4 w-4" />}Check the list</button>
          <label className="btn cursor-pointer focus-within:ring-2 focus-within:ring-cobalt/40"><FileUp className="h-4 w-4" />Choose a file<input type="file" accept=".csv,.xlsx" className="sr-only" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) run({ file: f }) }} /></label>
          <button className="btn" onClick={sample} disabled={busy !== null}>Try a messy sample</button>
        </div>
        <p className="mt-2 text-[12px] text-slate-500">Use only lists you are allowed to use. People who asked to be deleted are marked, so nobody calls them.</p>
      </section>
      {error && <div className="mt-4"><ErrorBox error={error} /></div>}
      {res && s && (
        <div className="mt-4">
          <h2 className="text-[17px] font-semibold">{s.new === 0 ? 'No new companies in this list' : `${s.new} of ${s.rows} rows are new companies${s.call_first ? `. Call ${s.call_first} of them first` : ''}`}</h2>
          <p className="mt-0.5 text-[13px] text-slate-500">{[s.customer && `${s.customer} already ${s.customer === 1 ? 'a customer' : 'customers'}`, s.known && `${s.known} known but not a customer yet`, s.unsure && `${s.unsure} to check first`, s.repeat && `${s.repeat} repeated`, s.skipped && `${s.skipped} without a name`].filter(Boolean).join(', ')}</p>
          {by('new').length > 0 && (
            <div className="card sticky top-16 z-10 mt-3 flex flex-wrap items-center gap-2 p-2.5">
              <input value={listName} onChange={(e) => setListName(e.target.value)} maxLength={80} placeholder="Name this list" aria-label="Name this list" className="h-9 min-w-0 flex-1 rounded-lg border border-hairline bg-white px-3 text-[16px] outline-none focus:border-cobalt sm:text-[13.5px] dark:border-slate-700 dark:bg-slate-900" />
              <button className="btn-primary" disabled={!chosen.length || busy !== null || listName.trim().length < 2} onClick={save}>{busy === 'save' ? <Loader2 className="h-4 w-4 animate-spin" /> : <UserPlus className="h-4 w-4" />}Add {chosen.length} to leads</button>
            </div>
          )}
          <ul className="mt-3 grid gap-3 lg:grid-cols-2">
            {by('new').map((r) => <NewRow key={r.row} r={r} say={say} picked={picked.has(r.row)} onPick={r.do_not_contact ? undefined : () => setPicked((p) => { const n = new Set(p); if (!n.delete(r.row)) n.add(r.row); return n })} />)}
          </ul>
          {by('unsure').length > 0 && <>
            <h2 className="mt-5 text-[15px] font-semibold">Check first ({by('unsure').length})</h2>
            <p className="text-[12.5px] text-slate-500">These may already be customers. Open the customer and compare before you call them as new.</p>
            <ul className="mt-2 grid gap-3 lg:grid-cols-2">{by('unsure').map((r) => <NewRow key={r.row} r={r} say={say} picked={false} />)}</ul>
          </>}
          <Known title="Already customers" about="Do not call them as new. Open them to see what they need next." rows={by('customer')} />
          <Known title="Known, not customers yet" about="They are in the news list or have asked before." rows={by('known')} />
          <Known title="Repeated in this list" about="The same company twice, so only one of you calls." rows={by('repeat')} />
          <Known title="Left out" about="These rows have no company name." rows={by('skipped')} />
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- companies from the news, a saved list, or existing customers
function LeadCard({ lead, say }: { lead: LeadWithMessage; say: Say }) {
  const { toast } = useUi()
  const { navigate } = useRouter()
  const [busy, setBusy] = useState(false)
  const { can } = useAuth()
  const promote = async () => {
    setBusy(true)
    try {
      const r = await post<{ account_id: number; name: string }>(`/api/leads/${lead.lead_id}/promote`, {})
      bumpData(); toast(`${r.name} is now a customer account`); navigate(`/meet/${r.account_id}`)
    } catch (e) { toast((e as Error).message, 'err') } finally { setBusy(false) }
  }
  return (
    <li className="card flex flex-col p-3.5">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="text-[15px] font-semibold leading-snug">{lead.name}</h3>
          <div className="text-[12.5px] text-slate-500">{[lead.vertical, lead.area, lead.city].filter(Boolean).join(' · ')}</div>
        </div>
        <div className="shrink-0 text-right"><div className="num text-[22px] font-semibold leading-none text-cobalt dark:text-blue-400">{lead.score}</div><div className="mt-0.5 text-[11px] text-slate-400">out of 100</div></div>
      </div>
      {lead.triggers.slice(0, 2).map((t) => (
        <p key={t.ev} className="mt-2 text-[13px] leading-snug"><Badge tone="teal">{t.kind}</Badge> {t.title} <span className="text-slate-400">{fmtDate(t.date)}</span> <EvList ids={[t.ev]} /></p>
      ))}
      {lead.reasoning.length > 0 && <ul className="mt-2 list-disc space-y-0.5 pl-4 text-[13px] leading-snug text-slate-700 marker:text-slate-300 dark:text-slate-300">{lead.reasoning.map((r) => <li key={r}>{r}</li>)}</ul>}
      {lead.recommended_bundle.length > 0 && (
        <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-[13px] dark:bg-slate-800/60"><b className="font-semibold">Talk about:</b> {lead.recommended_bundle.map((b) => short(b.name)).join(', ')}
          <span className="block text-[12px] text-slate-500">About {inr(lead.est_value)}. {lead.budget_note}.</span></p>
      )}
      <details className="mt-2 text-[12.5px] text-slate-500">
        <summary className="cursor-pointer">How the score is made</summary>
        <ul className="mt-1 space-y-0.5">{lead.breakdown.map((b) => <li key={b.factor} className="flex justify-between gap-3"><span>{b.factor}</span><span className="num">{b.score} of {b.max}</span></li>)}</ul>
        {lead.fact_status && <p className="mt-1">{lead.fact_status}</p>}
      </details>
      <div className="mt-auto flex flex-wrap gap-2 pt-3">
        <button className="btn-primary" onClick={() => say(lead.name, lead.message)}><MessageCircle className="h-4 w-4" />Message</button>
        {lead.promotable
          ? can('accounts:edit') && <button className="btn" onClick={promote} disabled={busy}>{busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <UserPlus className="h-4 w-4" />}Make it a customer</button>
          : <Link to={`/meet/${lead.account_id}`} className="btn">Open customer<ArrowUpRight className="h-3.5 w-3.5" /></Link>}
      </div>
    </li>
  )
}

const Grid = ({ children }: { children: ReactNode }) => <ul className="grid gap-3 lg:grid-cols-2 2xl:grid-cols-3">{children}</ul>

function Found({ items, say }: { items: LeadWithMessage[]; say: Say }) {
  const mine = items.filter((l) => l.triggers.some((t) => t.kind === 'List' || t.kind === 'Enquiry'))
  const news = items.filter((l) => !mine.includes(l))
  return <>
    {mine.length > 0 && <><h2 className="mb-2 text-[15px] font-semibold">From your lists ({mine.length})</h2><Grid>{mine.map((l) => <LeadCard key={l.lead_id} lead={l} say={say} />)}</Grid></>}
    {news.length > 0 && <><h2 className={cx('mb-2 text-[15px] font-semibold', mine.length > 0 && 'mt-5')}>From the news ({news.length})</h2><Grid>{news.map((l) => <LeadCard key={l.lead_id} lead={l} say={say} />)}</Grid></>}
  </>
}

function Introductions({ items, say }: { items: Intro[]; say: Say }) {
  if (!items.length) return <Card><p className="text-[13.5px] text-slate-500">Nobody fits right now. A customer appears here after three orders, with no open problem and nothing overdue.</p></Card>
  return <>
    <p className="mb-3 max-w-3xl text-[13.5px] text-slate-600 dark:text-slate-400">These customers are happy enough to ask. They buy again and again, have no open problem and owe nothing. Ask each of them for one name.</p>
    <Grid>{items.map((i) => (
      <li key={i.account_id} className="card flex flex-col p-3.5">
        <h3 className="text-[15px] font-semibold leading-snug">{i.name}</h3>
        <div className="text-[12.5px] text-slate-500">{[i.vertical, i.city, i.contact].filter(Boolean).join(' · ')}</div>
        <p className="mt-2 text-[13px] leading-snug text-slate-700 dark:text-slate-300">{i.why}</p>
        <div className="mt-auto flex flex-wrap gap-2 pt-3"><button className="btn-primary" onClick={() => say(i.name, i.message)}><MessageCircle className="h-4 w-4" />Ask for an introduction</button><Link to={`/meet/${i.account_id}`} className="btn">Open customer</Link></div>
      </li>
    ))}</Grid>
  </>
}

function Where({ d }: { d: WhereResp }) {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <Card title="Which kind of customer is worth most">
        <p className="mb-2 text-[12.5px] text-slate-500">From your own invoices. Look for more companies like the ones at the top.</p>
        <ul className="divide-y divide-hairline dark:divide-slate-800">
          {d.profiles.map((p) => (
            <li key={p.vertical} className="py-2.5 text-[13.5px]">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3"><b className="font-semibold">{p.vertical}</b><span className="num">{inr(p.lifetime)} each so far</span></div>
              <p className="text-[12.5px] leading-snug text-slate-600 dark:text-slate-400">First order about {inr(p.first_order)}. {p.again} of {p.customers} came back. They start with {p.starts_with.slice(0, 2).map((x) => short(x.name)).join(' or ')}.</p>
            </li>
          ))}
        </ul>
      </Card>
      <Card title="Where to find them">
        <p className="mb-2 text-[12.5px] text-slate-500">Public places. Make a list from them, then check it here.</p>
        <ul className="divide-y divide-hairline dark:divide-slate-800">
          {d.places.map((p) => (
            <li key={p.who} className="py-2.5 text-[13.5px]">
              <b className="font-semibold">{p.who}</b>
              <p className="text-[12.5px] leading-snug text-slate-600 dark:text-slate-400">{p.why}</p>
              {p.links.length > 0 && <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">{p.links.map((l) => <a key={l.url} href={l.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[12.5px] font-medium text-cobalt hover:underline dark:text-blue-400">{l.label}<ExternalLink className="h-3 w-3" /></a>)}</div>}
            </li>
          ))}
        </ul>
      </Card>
    </div>
  )
}

// ---------------------------------------------------------------- page
type Tab = 'check' | 'found' | 'intro' | 'where' | 'more'

export default function Leads() {
  const { can } = useAuth()
  const leads = useApi<LeadsResp>('/api/leads/discover')
  const where = useApi<WhereResp>('/api/leads/where')
  const [tab, setTab] = useState<Tab>(can('signals:act') ? 'check' : 'found')
  const [msg, setMsg] = useState<{ name: string; message: Message } | null>(null)
  const say: Say = (name, message) => setMsg({ name, message })
  const error = leads.error || where.error
  if (error) return <ErrorBox error={error} />
  if (!leads.data || !where.data) return <Loading label="Finding companies" />
  const tabs: [Tab, string][] = [
    ...(can('signals:act') ? [['check', 'Check a list'] as [Tab, string]] : []),
    ['found', `New companies (${leads.data.prospects.length})`], ['intro', `Introductions (${where.data.introductions.length})`], ['where', 'Where to look'], ['more', `Customers who could buy more (${leads.data.whitespace.length})`],
  ]
  return (
    <div>
      <PageHeader title="Find new customers" subtitle="Check any list against the customers you already have, call the best new ones first, and ask happy customers for introductions." />
      <div className="mb-4 flex gap-1.5 overflow-x-auto pb-1" role="tablist">
        {tabs.map(([t, label]) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)} className={cx('shrink-0 rounded-full border px-3.5 py-1.5 text-[13px] font-medium', tab === t ? 'border-ink bg-ink text-white dark:border-blue-600 dark:bg-blue-600' : 'border-hairline bg-white text-slate-600 hover:text-ink dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300')}>{label}</button>
        ))}
      </div>
      {tab === 'check' && <CheckList say={say} onSaved={() => setTab('found')} />}
      {tab === 'found' && (leads.data.prospects.length ? <Found items={leads.data.prospects} say={say} /> : <Card><p className="text-[13.5px] text-slate-500">Nothing here yet. Check a list or add news to find companies.</p></Card>)}
      {tab === 'intro' && <Introductions items={where.data.introductions} say={say} />}
      {tab === 'where' && <Where d={where.data} />}
      {tab === 'more' && <Grid>{leads.data.whitespace.map((l) => <LeadCard key={l.lead_id} lead={l} say={say} />)}</Grid>}
      {msg && <MessageSheet open onClose={() => setMsg(null)} name={msg.name} message={msg.message} />}
    </div>
  )
}

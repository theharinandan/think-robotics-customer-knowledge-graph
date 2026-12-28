import { useState } from 'react'
import { AlertTriangle, MessageCircle, Receipt, Truck } from 'lucide-react'
import { LevelBadge, MessageSheet, Section } from '../components/field'
import { Badge, ErrorBox, EvChip, EvList, Loading, cx } from '../components/ui'
import { useApi } from '../lib/api'
import { inr, SOURCE_LABEL } from '../lib/format'
import { Link } from '../lib/router'
import { ago, pc, type Fact, type Snapshot } from '../lib/sales'

const src = (s: string) => (SOURCE_LABEL[s] ?? s).split(' · ')[0].replace(' Master', '')

function FactRow({ f }: { f: Fact }) {
  return (
    <li className="flex items-start gap-2 border-t border-slate-100 py-2 first:border-t-0 dark:border-slate-800">
      <span className="w-24 shrink-0 text-[13px] text-slate-500">{f.field}</span>
      <span className="min-w-0 flex-1 text-[13.5px]">
        <span className={cx('break-words', f.value ? 'font-medium' : 'text-slate-400')}>{f.value ?? 'Unknown'}</span>{f.ev && <> <EvChip id={f.ev} /></>}
        {f.value && <span className="block text-[12.5px] text-slate-500">{f.agree.length > 1 ? `${f.agree.length} systems agree` : `Only from ${src(f.agree[0] ?? '')}`}{f.competing.length > 0 && <span className="text-amber-700 dark:text-amber-400">, but another record says {f.competing.join(' / ')}</span>}</span>}
      </span>
      <LevelBadge level={f.level} value={f.confidence} />
    </li>
  )
}

export default function Meet({ id }: { id: number }) {
  const { data: d, error } = useApi<Snapshot>(`/api/snapshot/${id}`)
  const [msg, setMsg] = useState(false)
  const [facts, setFacts] = useState(false)
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Preparing the brief" />
  const a = d.account
  const risk = d.open_tickets.some((t) => t.severity === 'Critical')
  const shaky = d.facts.filter((f) => f.level === 'Weak' || f.level === 'Unknown').length
  return (
    <div className="mx-auto max-w-5xl">
      <div className="mb-3">
        <h1 className="text-[21px] font-semibold leading-tight tracking-tight">{a.name}</h1>
        <p className="mt-0.5 text-[13.5px] text-slate-600 dark:text-slate-300">{[a.vertical, a.area, a.city].filter(Boolean).join(' · ')} <span className="num">{a.pin}</span></p>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <LevelBadge level={d.identity.level} value={d.identity.confidence} /><span className="text-[12.5px] text-slate-500">one company from {a.records} records{a.branches > 1 ? `, ${a.branches} GST states` : ''}</span>
        </div>
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <div className="space-y-3">
          <section className={cx('rounded-xl p-4', risk ? 'bg-red-700 text-white' : 'bg-ink text-white dark:bg-blue-950')}>
            <div className="flex items-start justify-between gap-3">
              <div>
                {d.stage.stage !== 'Unknown' && <div className="text-[13px] opacity-80">{d.stage.stage}</div>}
                <div className="mt-0.5 text-[17px] font-semibold leading-snug">{risk ? 'Fix their problem before selling' : d.action?.headline ?? d.stage.do}</div>
              </div>
              {d.action && <div className="shrink-0 text-right"><div className="num text-[17px] font-semibold">{inr(d.action.value)}</div><div className="text-[12px] opacity-80">{risk ? 'at risk' : d.action.play === 'DELIVERY' ? 'still to send' : 'order value'}</div></div>}
            </div>
            <p className="mt-2 text-[14px] leading-relaxed opacity-95">{d.action?.why[0] ?? d.stage.why}</p>
            <p className="mt-1 text-[13px] opacity-80">{d.stage.stage === 'Unknown' ? d.stage.do : `${d.stage.why}. ${d.stage.do}.`}</p>
            <div className="mt-3 flex flex-wrap gap-2">
              {d.action && <button onClick={() => setMsg(true)} className="inline-flex items-center gap-1.5 rounded-lg bg-white px-3.5 py-2 text-[13.5px] font-medium text-ink"><MessageCircle className="h-4 w-4" />Message</button>}
              {!risk && a.kind === 'account' && <Link to={`/quotes/new?account=${id}`} className="inline-flex items-center gap-1.5 rounded-lg border border-white/40 px-3.5 py-2 text-[13.5px] font-medium"><Receipt className="h-4 w-4" />Quote</Link>}
            </div>
          </section>

          <Section title="Say first"><p className="text-[14px] leading-relaxed">{d.say.text} <EvList ids={d.say.evidence} max={3} /></p></Section>
          <Section title="Ask">
            <ul className="space-y-2 text-[14px] leading-relaxed">{d.ask.map((x) => <li key={x.text}>{x.text} <EvList ids={x.evidence} max={2} /></li>)}</ul>
          </Section>
          <Section title="Watch out">
            {d.orders.filter((o) => o.late).map((o) => <p key={o.id} className="mb-1.5 flex gap-2 text-[14px] leading-relaxed"><Truck className="mt-1 h-4 w-4 shrink-0 text-alert" /><span><Link to={`/orders/${o.id}`} className="font-medium text-cobalt hover:underline dark:text-blue-300">{o.order_no}</Link> is {o.when}: {o.pending} of {o.qty} items still to send. Bring it up before they do.</span></p>)}
            <p className="flex gap-2 text-[14px] leading-relaxed">{d.open_tickets.length > 0 && <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-alert" />}<span>{d.avoid.text} <EvList ids={d.avoid.evidence} max={2} /></span></p>
          </Section>
        </div>

        <div className="space-y-3">
          <Section title="Looking at on the website">
            {d.browsing.length === 0 ? <p className="text-[14px] text-slate-500">Unknown. No visit could be tied to them.</p> : (
              <ul className="space-y-2">{d.browsing.slice(0, 2).map((b) => (
                <li key={b.when} className="text-[14px]">
                  <div className="flex items-start justify-between gap-2"><span>{b.items.map((i) => i.name).join(', ') || 'General pages'}{b.cart_value > 0 && <strong className="font-semibold">, {inr(b.cart_value)} in the cart</strong>}</span><span className="shrink-0 text-[13px] text-slate-500">{ago(b.days)}</span></div>
                  <div className="text-[12.5px] text-slate-500">{b.reason} ({pc(b.confidence)} sure)</div>
                </li>
              ))}</ul>
            )}
          </Section>
          <Section title="Buys from us" aside={<span className="num text-[13px]">{inr(a.lifetime_revenue)}</span>}>
            {d.bought.length === 0 ? <p className="text-[14px] text-slate-500">Nothing yet.</p> : <ul className="space-y-1 text-[14px]">{d.bought.slice(0, 3).map((b) => <li key={b.sku} className="flex justify-between gap-2"><span className="min-w-0 truncate">{b.name}</span><span className="num shrink-0 text-slate-500">×{b.qty}</span></li>)}</ul>}
            {d.cycles[0] && <p className="mt-1.5 text-[13px] text-slate-600 dark:text-slate-300">Orders {d.cycles[0].name.split(' (')[0]} about every {d.cycles[0].gap} days. Next {d.cycles[0].due_in < 0 ? `was due ${-d.cycles[0].due_in} days ago` : `due in ${d.cycles[0].due_in} days`}.</p>}
            {d.waiting.map((w) => <p key={w.no} className="mt-1.5 text-[13px]"><Badge tone="cobalt">{w.status}</Badge> {w.no}, {inr(w.value)}, {ago(w.days)} <EvChip id={w.ev} /></p>)}
            {d.orders.map((o) => <p key={o.id} className="mt-1.5 text-[13px]"><Link to={`/orders/${o.id}`} className="font-medium text-cobalt hover:underline dark:text-blue-300">{o.order_no}</Link> {o.pending ? `${o.pending} of ${o.qty} items still to send, promised for ${o.promised_text}` : o.status_label.toLowerCase()}</p>)}
            {d.quotes.map((q) => <p key={q.id} className="mt-1.5 text-[13px]"><Link to={`/quotes/${q.id}`} className="font-medium text-cobalt hover:underline dark:text-blue-300">{q.quote_no}</Link> {q.status}, {inr(q.total)}</p>)}
          </Section>
          <Section title="People">
            {d.contacts.length === 0 ? <p className="text-[14px] text-slate-500">Unknown. Ask who decides on hardware.</p> : <ul className="space-y-1 text-[14px]">{d.contacts.map((c) => <li key={c.email}><span className="font-medium">{c.name}</span>{c.title && c.title !== '—' && <span className="text-slate-500">, {c.title}</span>}</li>)}</ul>}
          </Section>
          <Section title="How sure are we" aside={<button onClick={() => setFacts(!facts)} aria-expanded={facts} className="text-[13px] font-medium text-cobalt dark:text-blue-300">{facts ? 'Hide' : 'Show all'}</button>}>
            <p className="text-[14px]">{shaky === 0 ? 'Every key fact is confirmed or likely.' : `${shaky} of ${d.facts.length} key facts ${shaky === 1 ? 'is' : 'are'} weak or unknown: ${d.facts.filter((f) => f.level === 'Weak' || f.level === 'Unknown').map((f) => f.field.toLowerCase().replace('pin', 'PIN').replace('pan', 'PAN')).join(', ')}.`}</p>
            {d.pin_issues.map((p) => <p key={p.ev} className="mt-1.5 text-[13px] text-amber-800 dark:text-amber-300">{p.note}. {p.suggestion && `Closest real PIN: ${p.suggestion.pin} (${p.suggestion.why[0]}).`} <EvChip id={p.ev} /></p>)}
            {facts && <ul className="mt-2">{d.facts.map((f) => <FactRow key={f.field} f={f} />)}</ul>}
          </Section>
        </div>
      </div>
      <p className="mt-4 text-[13.5px]"><Link to={`/briefs/${id}`} className="font-medium text-cobalt hover:underline dark:text-blue-300">Open the full account</Link>{' · '}<Link to={`/graph?account=${id}`} className="font-medium text-cobalt hover:underline dark:text-blue-300">See the graph</Link></p>
      {d.action && <MessageSheet open={msg} onClose={() => setMsg(false)} name={a.name} message={d.action.message} />}
    </div>
  )
}

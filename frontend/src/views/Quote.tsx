import { useState } from 'react'
import { Printer } from 'lucide-react'
import { bumpData, post, useApi } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, inr } from '../lib/format'
import { Link } from '../lib/router'
import { useUi } from '../lib/ui-store'
import { Page, Tag } from '../components/site'
import { Totals, type QuoteTotals } from '../components/KitQuote'
import { Empty, ErrorBox, Loading } from '../components/ui'

interface Quote {
  id: number; quote_no: string; account_id: number; account_name?: string; status: string; note: string | null; created_at: string; valid_until: string; created_by_name: string | null; approved_by_name: string | null; needs_approval: boolean; approval_above: number
  supplier: { name: string; state: string }; bill_to: { name: string; gstin: string | null; contact: string | null; area: string | null; city: string | null; pin: string | null; delivery_state_name: string }
  lines: { sku: string; name: string; qty: number; unit_price: number; discount: number; gst_rate: number; taxable: number }[]; totals: QuoteTotals; total: number
}
const STATUS: Record<string, { t: string; tone: 'plain' | 'accent' | 'amber' | 'red' }> = { draft: { t: 'Draft', tone: 'plain' }, sent: { t: 'Sent', tone: 'amber' }, won: { t: 'Won', tone: 'accent' }, lost: { t: 'Lost', tone: 'red' } }

export function QuoteList() {
  const { data: d, error } = useApi<{ items: Quote[]; summary: { open: number; won: number } }>('/api/quotes')
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Reading the quotes" />
  return (
    <Page title="Quotes" lead={d.items.length ? `${inr(d.summary.open)} open, ${inr(d.summary.won)} won.` : undefined}>
      {!d.items.length ? <Empty>No quote yet. Open a customer in the <Link to="/robots" className="link">Robot view</Link> and choose “Complete this robot”.</Empty> : <ul className="card divide-y divide-slate-100 overflow-hidden">{d.items.map((q) => <li key={q.id}><Link to={`/quotes/${q.id}`} className="flex items-center justify-between gap-4 px-4 py-3.5 hover:bg-slate-50 sm:px-5"><span className="min-w-0"><span className="block font-semibold">{q.account_name}</span><span className="num block text-[14px] text-slate-600">{q.quote_no}, {fmtDate(q.created_at)}</span></span><span className="shrink-0 text-right"><span className="num block font-semibold">{inr(q.total)}</span><Tag tone={STATUS[q.status].tone}>{STATUS[q.status].t}</Tag></span></Link></li>)}</ul>}
    </Page>
  )
}

export default function QuoteView({ id }: { id: number }) {
  const { data: q, error } = useApi<Quote>(`/api/quotes/${id}`)
  const { can } = useAuth()
  const { toast } = useUi()
  const [busy, setBusy] = useState(false)
  if (error) return <Page title="Quote not found"><Link to="/quotes" className="btn-primary">All quotes</Link></Page>
  if (!q) return <Loading label="Opening the quote" />
  const act = async (path: string, body: unknown, done: string) => { setBusy(true); try { await post(`/api/quotes/${id}/${path}`, body); bumpData(); toast(done) } catch (e) { toast((e as Error).message, 'err') } finally { setBusy(false) } }
  const b = q.bill_to
  return (
    <Page title={`Quote ${q.quote_no}`} lead={<><Link to={`/companies/${q.account_id}`} className="link">{b.name}</Link>, valid until {fmtDate(q.valid_until)}</>} action={<>
      <button className="btn" onClick={() => window.print()}><Printer className="h-4 w-4" />Print or save as PDF</button>
      {q.needs_approval && can('quotes:approve') && <button className="btn-primary" disabled={busy} onClick={() => act('approve', {}, 'Discount approved')}>Approve the discount</button>}
      {can('signals:act') && q.status === 'draft' && !q.needs_approval && <button className="btn-primary" disabled={busy} onClick={() => act('status', { status: 'sent' }, 'Marked as sent')}>Mark as sent</button>}
      {can('signals:act') && q.status === 'sent' && <><button className="btn" disabled={busy} onClick={() => act('status', { status: 'lost' }, 'Marked as lost')}>Lost</button><button className="btn-primary" disabled={busy} onClick={() => act('status', { status: 'won' }, 'Marked as won')}>Won</button></>}</>}>
      <section className="card p-5 sm:p-8">
        <div className="flex flex-wrap items-start justify-between gap-6">
          <div><div className="text-[20px] font-semibold">{q.supplier.name}</div><div className="text-[14px] text-slate-600">{q.supplier.state}</div></div>
          <div className="text-[14px] sm:text-right"><Tag tone={STATUS[q.status].tone}>{STATUS[q.status].t}</Tag><div className="num mt-1.5 font-medium">{q.quote_no}</div><div className="text-slate-600">{fmtDate(q.created_at)}</div></div>
        </div>
        <div className="mt-6 text-[14.5px]"><div className="text-slate-500">For</div><div className="text-[17px] font-semibold">{b.name}</div><div className="text-slate-700">{[b.contact, b.area, b.city, b.pin].filter(Boolean).join(', ')}</div><div className="num text-slate-700">{b.gstin ? `GSTIN ${b.gstin}` : 'No GSTIN given'}. Delivery to {b.delivery_state_name}</div></div>
        <div className="mt-6 overflow-x-auto"><table className="w-full min-w-[460px] text-[14.5px]"><thead><tr className="border-b border-slate-300 text-left text-[13.5px] text-slate-500"><th className="py-2 font-medium">Item</th><th className="py-2 pl-3 text-right font-medium">Pieces</th><th className="py-2 pl-3 text-right font-medium">Price each</th><th className="py-2 pl-3 text-right font-medium">Amount</th></tr></thead>
          <tbody>{q.lines.map((l) => <tr key={l.sku} className="border-b border-slate-100 align-top"><td className="py-2.5 font-medium">{l.name}<span className="block text-[13.5px] font-normal text-slate-500">{l.sku}, GST {l.gst_rate}%{l.discount > 0 && `, ${l.discount}% off`}</span></td><td className="num py-2.5 pl-3 text-right">{l.qty}</td><td className="num py-2.5 pl-3 text-right">{inr(l.unit_price, false)}</td><td className="num py-2.5 pl-3 text-right">{inr(l.taxable, false)}</td></tr>)}</tbody></table></div>
        <div className="ml-auto mt-5 max-w-sm"><Totals t={q.totals} /></div>
        {q.note && <p className="mt-6 text-[14.5px] text-slate-700">{q.note}</p>}
        <p className="mt-3 text-[13.5px] text-slate-500">Prepared by {q.created_by_name ?? 'a colleague'}{q.approved_by_name && `, discount approved by ${q.approved_by_name}`}. The GST rate is a default; check it for each item before sending.</p>
      </section>
    </Page>
  )
}

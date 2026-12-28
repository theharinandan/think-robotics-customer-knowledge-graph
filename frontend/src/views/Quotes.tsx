import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { AlertTriangle, FileText, Plus, Printer, Trash2, Truck } from 'lucide-react'
import { Badge, ConfirmDialog, Empty, ErrorBox, Loading, cx } from '../components/ui'
import { bumpData, post, useApi } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, inr, money } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import type { Order, PayPart, Quote, QuotePreview } from '../lib/sales'
import { useUi } from '../lib/ui-store'

const TONE = { draft: 'slate', sent: 'cobalt', won: 'verified', lost: 'alert' } as const

export function QuoteList() {
  const { data: d, error } = useApi<{ items: Quote[]; summary: { open: number; won: number; win_rate: number | null; waiting_approval: number } }>('/api/quotes')
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Loading quotes" />
  return (
    <div className="mx-auto max-w-4xl">
      <div className="mb-4 flex items-end justify-between gap-3"><h1 className="text-[24px] font-semibold tracking-tight">Quotes</h1><Link to="/" className="btn">Pick a customer from Today</Link></div>
      {d.items.length === 0 ? <Empty>No quotes yet. Open a customer and press Quote. The items are filled in from what they asked for or usually buy.</Empty> : (
        <>
          <p className="mb-3 text-[14px] text-slate-600 dark:text-slate-300">{inr(d.summary.open)} waiting for an answer, {inr(d.summary.won)} won{d.summary.win_rate !== null && ` (${Math.round(d.summary.win_rate * 100)}% of closed quotes)`}.{d.summary.waiting_approval > 0 && ` ${d.summary.waiting_approval} need a manager's approval.`}</p>
          <ul className="space-y-2">{d.items.map((q) => (
            <li key={q.id}><Link to={`/quotes/${q.id}`} className="card flex items-center gap-3 p-3.5 hover:border-slate-300">
              <div className="min-w-0 flex-1"><div className="truncate text-[15px] font-semibold">{q.account_name}</div><div className="num text-[12.5px] text-slate-500">{q.quote_no} · {fmtDate(q.created_at)}</div></div>
              {q.needs_approval && q.status === 'draft' && <Badge tone="review">Needs approval</Badge>}<Badge tone={TONE[q.status]}><span className="capitalize">{q.status}</span></Badge><span className="num text-[14.5px] font-medium">{inr(q.total)}</span>
            </Link></li>
          ))}</ul>
        </>
      )}
    </div>
  )
}

interface Options {
  name: string; gstins: { gstin: string; state_code: string; state: string }[]; delivery_state: string | null; contacts: string[]; suggested: { sku: string; qty: number }[]; play: string | null
  states: { code: string; name: string }[]; catalog: { sku: string; name: string; category: string; unit_price: number; price_from: string }[]
  terms: { key: string; label: string; credit_days: number }[]
}
interface Line { sku: string; qty: number; discount: number; gst_rate: number }

export function QuoteNew() {
  const { search, navigate } = useRouter()
  const { toast } = useUi()
  const { can } = useAuth()
  const id = Number(search.get('account'))
  const { data: o, error } = useApi<Options>(id ? `/api/quotes/options/${id}` : null)
  const [lines, setLines] = useState<Line[] | null>(null)
  const [gstin, setGstin] = useState('')
  const [state, setState] = useState('')
  const [contact, setContact] = useState('')
  const [note, setNote] = useState('')
  const [terms, setTerms] = useState('ADVANCE_100')
  const [calc, setCalc] = useState<QuotePreview | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    if (!o || lines) return
    setLines((o.suggested.length ? o.suggested : [{ sku: o.catalog[0].sku, qty: 1 }]).map((l) => ({ sku: l.sku, qty: l.qty, discount: 0, gst_rate: 18 })))
    const home = o.gstins.find((g) => g.state_code === o.delivery_state) ?? o.gstins[0]
    setGstin(home?.gstin ?? ''); setState(o.delivery_state ?? home?.state_code ?? ''); setContact(o.contacts[0] ?? '')
  }, [o, lines])
  const body = useMemo(() => ({ account_id: id, lines: lines ?? [], delivery_state: state, gstin: gstin || null, contact: contact || null, play: o?.play ?? null, note: note || null, terms }), [id, lines, state, gstin, contact, note, terms, o])
  useEffect(() => {
    if (!lines?.length || !state) return
    const t = setTimeout(() => { post<QuotePreview>('/api/quotes/preview', body).then((r) => { setCalc(r); setErr(null) }).catch((e: Error) => setErr(e.message)) }, 200)
    return () => clearTimeout(t)
  }, [body, lines, state])
  if (!id) return <Empty>Choose a customer first. <Link to="/" className="text-cobalt underline">Go to Today</Link></Empty>
  if (error) return <ErrorBox error={error} />
  if (!o || !lines) return <Loading label="Filling in the quote" />
  const set = (i: number, p: Partial<Line>) => setLines(lines.map((l, k) => (k === i ? { ...l, ...p } : l)))
  const save = async () => {
    setBusy(true)
    try { const q = await post<Quote>('/api/quotes', body); toast('Quote saved as a draft'); bumpData(); navigate(`/quotes/${q.id}`) } catch (e) { toast((e as Error).message, 'err') } finally { setBusy(false) }
  }
  const field = 'input mt-1 text-[16px] sm:text-[14px]'
  return (
    <div className="mx-auto max-w-4xl">
      <h1 className="text-[22px] font-semibold tracking-tight">Quote for {o.name}</h1>
      {o.suggested.length > 0 && <p className="mt-1 text-[14px] text-slate-600 dark:text-slate-300">Items are filled in from today's action. Change anything.</p>}
      <div className="mt-4 grid gap-4 lg:grid-cols-[minmax(0,1fr)_300px]">
        <div className="space-y-4">
          <div className="card divide-y divide-hairline dark:divide-slate-800">
            {lines.map((l, i) => {
              const c = o.catalog.find((x) => x.sku === l.sku)
              const row = calc?.lines[i]
              return (
                <div key={i} className="p-4">
                  <div className="flex items-end gap-2">
                    <label className="min-w-0 flex-1 text-[13px] font-medium">Item {i + 1}<select value={l.sku} onChange={(e) => set(i, { sku: e.target.value })} className={field}>{o.catalog.map((x) => <option key={x.sku} value={x.sku}>{x.name}</option>)}</select></label>
                    {lines.length > 1 && <button className="btn h-[42px] px-2.5 sm:h-[39px]" onClick={() => setLines(lines.filter((_, k) => k !== i))} aria-label={`Remove item ${i + 1}`}><Trash2 className="h-4 w-4" /></button>}
                  </div>
                  <div className="mt-2 grid grid-cols-3 gap-2">
                    <label className="text-[13px] font-medium">Quantity<input type="number" min={1} inputMode="numeric" value={l.qty || ''} onChange={(e) => set(i, { qty: Math.max(0, Math.floor(Number(e.target.value))) })} className={cx(field, 'num')} /></label>
                    <label className="text-[13px] font-medium">Discount %<input type="number" min={0} max={100} step={0.5} inputMode="decimal" value={l.discount} onChange={(e) => set(i, { discount: Math.min(100, Math.max(0, Number(e.target.value))) })} className={cx(field, 'num')} /></label>
                    <label className="text-[13px] font-medium">GST %<select value={l.gst_rate} onChange={(e) => set(i, { gst_rate: Number(e.target.value) })} className={cx(field, 'num')}>{[0, 5, 12, 18, 28, 40].map((r) => <option key={r}>{r}</option>)}</select></label>
                  </div>
                  <div className="mt-2 flex flex-wrap justify-between gap-x-3 text-[13px] text-slate-500"><span><span className="num">{money(c?.unit_price ?? 0)}</span> each ({c?.price_from})</span>{row && <span className="num">{money(row.taxable)} before tax</span>}</div>
                </div>
              )
            })}
            <div className="p-3"><button className="btn" onClick={() => setLines([...lines, { sku: o.catalog[0].sku, qty: 1, discount: 0, gst_rate: 18 }])}><Plus className="h-4 w-4" />Add item</button></div>
          </div>
          <div className="card grid gap-3 p-4 sm:grid-cols-2">
            <label className="text-[13px] font-medium">Bill to GSTIN<select value={gstin} onChange={(e) => setGstin(e.target.value)} className={cx(field, 'num')}><option value="">No GSTIN</option>{o.gstins.map((g) => <option key={g.gstin} value={g.gstin}>{g.gstin} ({g.state})</option>)}</select></label>
            <label className="text-[13px] font-medium">Deliver to<select value={state} onChange={(e) => setState(e.target.value)} className={field}><option value="">Choose a state</option>{o.states.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}</select></label>
            <label className="text-[13px] font-medium">Attention<input value={contact} onChange={(e) => setContact(e.target.value)} className={field} /></label>
            <label className="text-[13px] font-medium">Payment terms<select value={terms} onChange={(e) => setTerms(e.target.value)} className={field}>{o.terms.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}</select></label>
            <label className="text-[13px] font-medium">Note on the quote<input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Delivery time" className={field} /></label>
          </div>
        </div>
        <aside className="card h-fit p-4 lg:sticky lg:top-18">
          {err ? <p className="text-[13.5px] text-alert">{err}</p> : !calc ? <Loading label="Adding up" /> : (
            <>
              <Sum t={calc.totals} />
              <Parts parts={calc.schedule} />
              <p className="mt-2 text-[12.5px] text-slate-500">{calc.totals.why}.</p>
              {calc.warnings.map((w) => <p key={w} className="mt-2 flex gap-1.5 text-[13px] text-amber-800 dark:text-amber-300"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{w}</p>)}
              {calc.needs_approval && <p className="mt-2 text-[13px] text-amber-800 dark:text-amber-300">A manager has to approve the {calc.approval_for.join(' and ')} before this can be sent.</p>}
            </>
          )}
          <button className="btn-primary mt-3 w-full justify-center py-2.5" disabled={busy || !!err || !calc || !can('signals:act')} onClick={save}>Save quote</button>
          {!can('signals:act') && <p className="mt-2 text-[12.5px] text-slate-500">Your role can preview quotes but not save them.</p>}
        </aside>
      </div>
    </div>
  )
}

function Sum({ t }: { t: Quote['totals'] }) {
  const row = (k: string, v: number, strong?: boolean) => <div className={cx('flex justify-between gap-3 py-0.5', strong && 'mt-1 border-t border-hairline pt-2 text-[16px] font-semibold dark:border-slate-700')}><dt>{k}</dt><dd className="num">{money(v)}</dd></div>
  return <dl className="text-[14px]">{t.discount > 0 && <>{row('Items', t.gross)}{row('Discount', -t.discount)}</>}{row('Taxable value', t.taxable)}{t.igst > 0 || t.split === 'IGST' ? row('IGST', t.igst) : <>{row('CGST', t.cgst)}{row('SGST', t.sgst)}</>}{row('Total', t.total, true)}</dl>
}

/** What is paid when. */
function Parts({ parts }: { parts: PayPart[] }) {
  if (!parts.length) return null
  return <dl className="mt-2 border-t border-hairline pt-2 text-[13.5px] dark:border-slate-700">{parts.map((p) => <div key={p.part} className="flex justify-between gap-3 py-0.5"><dt>{p.when}</dt><dd className="num shrink-0">{money(p.amount)}</dd></div>)}</dl>
}

const isoDay = (plus: number) => { const d = new Date(); d.setDate(d.getDate() + plus); return d.toLocaleDateString('en-CA') }

function StartOrder({ q }: { q: Quote }) {
  const { navigate } = useRouter()
  const { toast } = useUi()
  const [date, setDate] = useState('')
  const [po, setPo] = useState('')
  const [busy, setBusy] = useState(false)
  const start = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try { const o = await post<Order>('/api/orders', { quote_id: q.id, promised_date: date, customer_po: po || null }); toast(`Order ${o.order_no} started`); bumpData(); navigate(`/orders/${o.id}`) } catch (x) { toast((x as Error).message, 'err') } finally { setBusy(false) }
  }
  return (
    <form onSubmit={start} className="no-print card mb-3 flex flex-wrap items-end gap-3 p-4">
      <p className="basis-full text-[14px]"><strong className="font-semibold">Won. When will it be sent?</strong> The date goes on the order, and Today warns you before it passes.</p>
      <label className="text-[13px] font-medium">Delivery date<input type="date" required min={isoDay(0)} max={isoDay(730)} value={date} onChange={(e) => setDate(e.target.value)} className="input num mt-1 text-[16px] sm:text-[14px]" /></label>
      <label className="min-w-0 flex-1 basis-52 text-[13px] font-medium">Their purchase order number<input value={po} maxLength={64} onChange={(e) => setPo(e.target.value)} placeholder="If they gave one" className="input mt-1 text-[16px] sm:text-[14px]" /></label>
      <button className="btn-primary py-2.5" disabled={busy || !date}>Start the order</button>
    </form>
  )
}

export function QuoteView({ id }: { id: number }) {
  const { search, navigate } = useRouter()
  const { data: q, error } = useApi<Quote>(`/api/quotes/${id}`)
  const { can } = useAuth()
  const { toast } = useUi()
  const [lost, setLost] = useState(false)
  if (error) return <ErrorBox error={error} />
  if (!q) return <Loading label="Opening the quote" />
  const run = async (path: string, body: unknown, ok: string) => { try { await post(path, body); toast(ok); bumpData() } catch (e) { toast((e as Error).message, 'err') } }
  const move = (status: string, ok: string, reason?: string) => run(`/api/quotes/${id}/status`, { status, reason }, ok)
  const act = can('signals:act')
  const pi = search.get('view') === 'proforma' ? q.proforma : null
  const makeProforma = async () => { try { await post(`/api/quotes/${id}/proforma`, {}); bumpData(); navigate(`/quotes/${id}?view=proforma`) } catch (e) { toast((e as Error).message, 'err') } }
  return (
    <div className="mx-auto max-w-3xl">
      {act && q.status === 'won' && !q.order_id && <StartOrder q={q} />}
      <div className="no-print mb-3 flex flex-wrap items-center gap-2">
        <Badge tone={TONE[q.status]}><span className="capitalize">{q.status}</span></Badge>
        {q.status === 'draft' && q.needs_approval && (can('quotes:approve') ? <button className="btn-primary" onClick={() => run(`/api/quotes/${id}/approve`, {}, 'Approved')}>Approve {q.approval_for.join(' and ')}</button> : <Badge tone="review">Waiting for a manager's approval</Badge>)}
        {act && q.status === 'draft' && !q.needs_approval && <button className="btn-primary" onClick={() => move('sent', 'Marked as sent')}>Mark as sent</button>}
        {act && q.status === 'sent' && <><button className="btn-primary" onClick={() => move('won', 'Won. The win rate has been updated.')}>Won</button><button className="btn" onClick={() => setLost(true)}>Lost</button></>}
        {q.order_id && <Link to={`/orders/${q.order_id}`} className="btn"><Truck className="h-4 w-4" />{q.order_no}</Link>}
        {pi ? <Link to={`/quotes/${id}`} className="btn">Back to the quotation</Link>
          : q.proforma ? <Link to={`/quotes/${id}?view=proforma`} className="btn"><FileText className="h-4 w-4" />Proforma invoice</Link>
          : act && (q.status === 'sent' || q.status === 'won') && <button className="btn" onClick={makeProforma}><FileText className="h-4 w-4" />Make proforma invoice</button>}
        <button className="btn ml-auto" onClick={() => window.print()}><Printer className="h-4 w-4" />Print or save PDF</button>
      </div>
      <article className="card p-5 sm:p-8">
        <div className="flex flex-wrap justify-between gap-4 border-b border-hairline pb-4 dark:border-slate-700">
          <div><div className="text-[17px] font-semibold">{q.supplier.name}</div><div className="text-[13px] text-slate-500">Supplied from {q.supplier.state} ({q.supplier.state_code})</div>{pi && <div className="text-[13px] text-slate-500">{q.supplier.address && <div>{q.supplier.address}</div>}<div className="num">{q.supplier.gstin ? `GSTIN ${q.supplier.gstin}` : 'Supplier GSTIN: to be added'}</div></div>}</div>
          <div className="sm:text-right"><div className="text-[17px] font-semibold">{pi ? 'Proforma invoice' : 'Quotation'}</div><div className="num text-[13px]">{pi?.no ?? q.quote_no}</div><div className="text-[13px] text-slate-500">{fmtDate(pi?.at ?? q.created_at)}, valid until {fmtDate(q.valid_until)}</div>{pi && <div className="num text-[13px] text-slate-500">Quotation {q.quote_no}</div>}</div>
        </div>
        <div className="mt-4 grid gap-4 text-[14px] sm:grid-cols-2">
          <div><div className="text-[13px] text-slate-500">Bill to</div><div className="font-semibold">{q.bill_to.name}</div><div>{[q.bill_to.area, q.bill_to.city, q.bill_to.pin].filter(Boolean).join(', ')}</div><div className="num text-[13px]">{q.bill_to.gstin ? `GSTIN ${q.bill_to.gstin}` : 'GSTIN not given'}</div>{q.bill_to.contact && <div className="text-[13px]">Attention: {q.bill_to.contact}</div>}</div>
          <div><div className="text-[13px] text-slate-500">Place of supply</div><div>{q.bill_to.delivery_state_name} ({q.bill_to.delivery_state})</div></div>
        </div>
        <div className="mt-5 overflow-x-auto"><table className="w-full min-w-[520px] text-[13.5px]">
          <thead><tr className="border-b border-hairline text-left text-[12.5px] text-slate-500 dark:border-slate-700"><th className="py-2 pr-2 font-medium">Item</th><th className="px-2 text-right font-medium">Qty</th><th className="px-2 text-right font-medium">Price</th><th className="px-2 text-right font-medium">Disc.</th><th className="px-2 text-right font-medium">GST</th><th className="pl-2 text-right font-medium">Taxable</th></tr></thead>
          <tbody>{q.lines.map((l, i) => <tr key={i} className="border-b border-slate-100 dark:border-slate-800"><td className="py-2 pr-2">{l.name}<div className="text-[12px] text-slate-500">HSN: to be confirmed</div></td><td className="num px-2 text-right">{l.qty}</td><td className="num px-2 text-right">{money(l.unit_price)}</td><td className="num px-2 text-right">{l.discount ? `${l.discount}%` : '0%'}</td><td className="num px-2 text-right">{l.gst_rate}%</td><td className="num pl-2 text-right">{money(l.taxable)}</td></tr>)}</tbody>
        </table></div>
        <div className="mt-4 ml-auto max-w-xs"><Sum t={q.totals} /></div>
        {pi && <p className="mt-3 text-[13.5px]"><span className="text-slate-500">Amount in words: </span>{pi.total_words}</p>}
        {q.terms_label && (
          <div className="mt-5 grid gap-4 text-[14px] sm:grid-cols-2">
            <div><div className="text-[13px] text-slate-500">Payment terms</div><div className="font-medium">{q.terms_label}</div><Parts parts={q.schedule} /></div>
            {pi && <div><div className="text-[13px] text-slate-500">Pay to</div>{pi.bank.length ? pi.bank.map((b) => <div key={b} className="num">{b}</div>) : <div className="text-amber-800 dark:text-amber-300">Bank details: to be added by accounts before this is sent</div>}</div>}
          </div>
        )}
        {q.note && <p className="mt-5 text-[14px]">{q.note}</p>}
        <p className="mt-6 border-t border-hairline pt-3 text-[12px] leading-relaxed text-slate-500 dark:border-slate-700">{pi ? 'This is a proforma invoice for payment or for raising a purchase order. It is not a tax invoice, so input tax credit cannot be claimed on it. The tax invoice comes with the goods.' : 'This is a quotation, not a tax invoice.'} GST rate and HSN code are to be confirmed at billing. Demo prices and synthetic customer data.{q.approved_by_name && ` ${q.approval_for.join(' and ').replace(/^./, (c) => c.toUpperCase())} approved by ${q.approved_by_name}.`}</p>
      </article>
      <ConfirmDialog open={lost} title="Mark this quote as lost?" needReason confirmLabel="Mark as lost" onConfirm={(r) => move('lost', 'Lost. The win rate has been updated.', r)} onClose={() => setLost(false)} />
    </div>
  )
}

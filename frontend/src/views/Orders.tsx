import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { AlertTriangle, Banknote, CalendarClock, MessageCircle, Truck, Undo2 } from 'lucide-react'
import { MessageSheet } from '../components/field'
import { Badge, ConfirmDialog, Empty, ErrorBox, Loading, Modal, ScoreBar, cx } from '../components/ui'
import { bumpData, post, useApi } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, inr, money } from '../lib/format'
import { Link } from '../lib/router'
import type { Order, OrderBook } from '../lib/sales'
import { useUi } from '../lib/ui-store'

const TONE = { open: 'slate', part: 'cobalt', sent: 'verified', cancelled: 'slate' } as const
const field = 'input mt-1 text-[16px] sm:text-[14px]'
const isoDay = (plus = 0) => { const d = new Date(); d.setDate(d.getDate() + plus); return d.toLocaleDateString('en-CA') }
const items = (n: number) => `${n} item${n === 1 ? '' : 's'}`

function StateBadge({ o }: { o: Order }) {
  if (o.late) return <Badge tone="alert">{o.when.replace(/^./, (c) => c.toUpperCase())}</Badge>
  return <Badge tone={o.due_soon ? 'review' : TONE[o.status]}>{o.due_soon ? `Due ${o.when}` : o.status_label}</Badge>
}

const left = (o: Order) => (o.status === 'cancelled' ? 'Cancelled' : o.pending ? `${o.pending} of ${items(o.qty)} still to send` : `All ${items(o.qty)} sent`)

export function OrderList() {
  const { data: d, error } = useApi<OrderBook>('/api/orders')
  if (error) return <ErrorBox error={error} />
  if (!d) return <Loading label="Loading orders" />
  const s = d.summary
  return (
    <div className="mx-auto max-w-4xl">
      <h1 className="text-[24px] font-semibold tracking-tight">Orders</h1>
      {d.items.length > 0 && (
        <p className="mt-1 text-[14.5px] text-slate-600 dark:text-slate-300">
          {s.late > 0 ? <strong className="font-semibold text-alert dark:text-red-400">{s.late === 1 ? '1 order is late.' : `${s.late} orders are late.`}</strong> : 'No order is late.'}{' '}
          {s.open > 0 && `${inr(s.pending_value)} still to send on ${s.open} open order${s.open === 1 ? '' : 's'}. `}{s.due > 0 && `${inr(s.due)} to collect. `}
          {s.done > 0 && `${s.on_time} of ${s.done} finished order${s.done === 1 ? '' : 's'} went out by the first date we gave.`}
        </p>
      )}
      {d.undated.length > 0 && (
        <section className="mt-4 rounded-xl bg-amber-50 p-3.5 dark:bg-amber-950/40">
          <h2 className="text-[14px] font-semibold text-amber-950 dark:text-amber-100">Won, but the customer has no delivery date yet</h2>
          <ul className="mt-1.5 space-y-1 text-[14px]">{d.undated.map((u) => <li key={u.quote_id} className="flex flex-wrap items-baseline justify-between gap-x-3"><span>{u.account_name}, {inr(u.total)}</span><Link to={`/quotes/${u.quote_id}`} className="font-medium text-cobalt hover:underline dark:text-blue-300">Set the date</Link></li>)}</ul>
        </section>
      )}
      <div className="mt-4">
        {d.items.length === 0 ? <Empty>No orders yet. Mark a quote as Won and give it a delivery date. It is then tracked here until everything is sent.</Empty> : (
          <ul className="space-y-2">{d.items.map((o) => (
            <li key={o.id}><Link to={`/orders/${o.id}`} className="card block p-3.5 hover:border-slate-300">
              <div className="flex items-start gap-3">
                <div className="min-w-0 flex-1"><div className="truncate text-[15px] font-semibold">{o.account_name}</div><div className="num text-[12.5px] text-slate-500">{o.order_no}{o.customer_po && ` · PO ${o.customer_po}`}</div></div>
                <StateBadge o={o} />
              </div>
              <div className="mt-2 flex flex-wrap items-baseline justify-between gap-x-3 text-[13.5px]"><span>{left(o)}{o.pending > 0 && `, promised for ${o.promised_text}`}</span>{o.money.due > 0 && <span className="text-slate-500"><span className="num">{inr(o.money.due)}</span> due</span>}</div>
              <ScoreBar className="mt-2" value={o.qty - o.lines.reduce((n, l) => n + l.pending, 0)} max={o.qty} tone={o.late ? 'alert' : o.status === 'sent' ? 'verified' : 'cobalt'} />
            </Link></li>
          ))}</ul>
        )}
      </div>
    </div>
  )
}

/** A small form in a dialog. Closes only when the save worked, so nothing typed is lost. */
function Sheet({ open, title, label, disabled, onClose, onSave, children }: { open: boolean; title: string; label: string; disabled?: boolean; onClose: () => void; onSave: () => Promise<boolean>; children: ReactNode }) {
  const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => { e.preventDefault(); setBusy(true); const ok = await onSave(); setBusy(false); if (ok) onClose() }
  return (
    <Modal open={open} title={title} onClose={onClose}>
      <form onSubmit={submit} className="space-y-3">{children}
        <div className="flex justify-end gap-2 pt-1"><button type="button" className="btn" onClick={onClose}>Close</button><button className="btn-primary" disabled={busy || disabled}>{label}</button></div>
      </form>
    </Modal>
  )
}

type Run = (what: string, body: unknown, ok: string) => Promise<boolean>

function DispatchForm({ o, open, onClose, run }: { o: Order; open: boolean; onClose: () => void; run: Run }) {
  const [qty, setQty] = useState<number[]>([])
  const [day, setDay] = useState('')
  const [courier, setCourier] = useState('')
  const [tracking, setTracking] = useState('')
  useEffect(() => { if (open) { setQty(o.lines.map((l) => l.pending)); setDay(isoDay()); setCourier(''); setTracking('') } }, [open]) // eslint-disable-line react-hooks/exhaustive-deps
  const n = qty.reduce((a, b) => a + b, 0)
  return (
    <Sheet open={open} title="What was sent?" label={`Save ${items(n)} as sent`} disabled={!n} onClose={onClose}
      onSave={() => run('dispatch', { lines: qty.map((q, line) => ({ line, qty: q })).filter((l) => l.qty), day, courier, tracking }, n === o.pending ? 'Everything on this order is sent' : 'Saved. The rest stays open.')}>
      {o.money.before_dispatch && <p className="flex gap-1.5 text-[13px] text-amber-800 dark:text-amber-300"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" /><span>{money(o.money.due)} is due before dispatch and is not recorded as received.</span></p>}
      {o.lines.map((l, i) => l.pending > 0 && (
        <label key={i} className="flex items-center justify-between gap-3 text-[13.5px]"><span className="min-w-0">{l.name}<span className="block text-[12.5px] text-slate-500">{l.pending} left to send</span></span>
          <input type="number" inputMode="numeric" min={0} max={l.pending} value={qty[i] ?? 0} onChange={(e) => setQty(qty.map((q, k) => (k === i ? Math.min(l.pending, Math.max(0, Math.floor(Number(e.target.value) || 0))) : q)))} className="input num w-20 shrink-0 text-right text-[16px] sm:text-[14px]" /></label>
      ))}
      <label className="block text-[13px] font-medium">Sent on<input type="date" required max={isoDay()} value={day} onChange={(e) => setDay(e.target.value)} className={cx(field, 'num')} /></label>
      <div className="grid grid-cols-2 gap-3">
        <label className="text-[13px] font-medium">Courier<input value={courier} maxLength={60} onChange={(e) => setCourier(e.target.value)} className={field} /></label>
        <label className="text-[13px] font-medium">Tracking number<input value={tracking} maxLength={60} onChange={(e) => setTracking(e.target.value)} className={field} /></label>
      </div>
    </Sheet>
  )
}

function PayForm({ o, open, onClose, run }: { o: Order; open: boolean; onClose: () => void; run: Run }) {
  const [amount, setAmount] = useState('')
  const [ref, setRef] = useState('')
  useEffect(() => { if (open) { setAmount(String(o.money.due || o.money.left)); setRef('') } }, [open]) // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Sheet open={open} title="Payment received" label="Save payment" disabled={!(Number(amount) > 0)} onClose={onClose} onSave={() => run('payment', { amount: Number(amount), ref: ref || null }, 'Payment saved')}>
      <label className="block text-[13px] font-medium">Amount in rupees<input type="number" inputMode="decimal" step="0.01" min={0.01} max={o.money.left} value={amount} onChange={(e) => setAmount(e.target.value)} className={cx(field, 'num')} /></label>
      <label className="block text-[13px] font-medium">Bank reference<input value={ref} maxLength={60} onChange={(e) => setRef(e.target.value)} className={field} /></label>
      <p className="text-[12.5px] text-slate-500">{money(o.money.left)} is left to pay. This records the payment here. It does not check the bank.</p>
    </Sheet>
  )
}

function DateForm({ open, onClose, run }: { open: boolean; onClose: () => void; run: Run }) {
  const [date, setDate] = useState('')
  const [reason, setReason] = useState('')
  useEffect(() => { if (open) { setDate(''); setReason('') } }, [open])
  return (
    <Sheet open={open} title="Give a new delivery date" label="Save the new date" disabled={!date || reason.trim().length < 3} onClose={onClose} onSave={() => run('date', { promised_date: date, reason }, 'New date saved. Now tell the customer.')}>
      <label className="block text-[13px] font-medium">New date<input type="date" required min={isoDay()} max={isoDay(730)} value={date} onChange={(e) => setDate(e.target.value)} className={cx(field, 'num')} /></label>
      <label className="block text-[13px] font-medium">Why it moved<input value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} className={field} /></label>
      <p className="text-[12.5px] text-slate-500">The first date we gave stays on file. The reason is for us and is not in the customer's message.</p>
    </Sheet>
  )
}

export function OrderView({ id }: { id: number }) {
  const { data: o, error } = useApi<Order>(`/api/orders/${id}`)
  const { can } = useAuth()
  const { toast } = useUi()
  const [form, setForm] = useState<'dispatch' | 'pay' | 'date' | 'message' | 'cancel' | null>(null)
  if (error) return <ErrorBox error={error} />
  if (!o) return <Loading label="Opening the order" />
  const run: Run = async (what, body, ok) => { try { await post(`/api/orders/${id}/${what}`, body); toast(ok); bumpData(); return true } catch (e) { toast((e as Error).message, 'err'); return false } }
  const act = can('signals:act')
  const close = () => setForm(null)
  const m = o.money
  const canUndo = o.history.some((h) => !h.undone)
  return (
    <div className="mx-auto max-w-4xl">
      <Link to={`/meet/${o.account_id}`} className="text-[21px] font-semibold leading-tight tracking-tight hover:text-cobalt">{o.account_name}</Link>
      <p className="num mt-0.5 text-[13px] text-slate-500">{o.order_no}{o.customer_po && ` · their PO ${o.customer_po}`}{o.quote_id && <> · <Link to={`/quotes/${o.quote_id}`} className="text-cobalt hover:underline dark:text-blue-300">{o.quote_no}</Link></>}</p>

      <section className={cx('mt-3 rounded-xl p-4 text-white', o.late ? 'bg-red-700' : 'bg-ink dark:bg-blue-950')}>
        <h1 className="text-[18px] font-semibold leading-snug">{left(o)}</h1>
        <p className="mt-1 text-[14px] opacity-95">
          {o.pending > 0 ? <>Promised for {o.promised_text}, {o.when}.{o.moves > 0 && ` First promised for ${fmtDate(o.first_promise)}.`}</> : o.status === 'sent' ? `Last parcel left on ${fmtDate(o.last_sent)}, ${o.when}.` : o.history.filter((h) => h.kind === 'cancel' && !h.undone)[0]?.text}
        </p>
        <div className="mt-3 flex flex-wrap gap-2">
          <button onClick={() => setForm('message')} className="inline-flex items-center gap-1.5 rounded-lg bg-white px-3.5 py-2 text-[13.5px] font-medium text-ink"><MessageCircle className="h-4 w-4" />Tell the customer</button>
          {act && o.pending > 0 && <>
            <button onClick={() => setForm('dispatch')} className="inline-flex items-center gap-1.5 rounded-lg border border-white/40 px-3.5 py-2 text-[13.5px] font-medium"><Truck className="h-4 w-4" />Record what was sent</button>
            <button onClick={() => setForm('date')} className="inline-flex items-center gap-1.5 rounded-lg border border-white/40 px-3.5 py-2 text-[13.5px] font-medium"><CalendarClock className="h-4 w-4" />Change the date</button>
          </>}
        </div>
      </section>

      <div className="mt-3 grid gap-3 lg:grid-cols-[minmax(0,1fr)_300px]">
        <section className="card p-4">
          <table className="w-full text-[13.5px]">
            <thead><tr className="border-b border-hairline text-left text-[12.5px] text-slate-500 dark:border-slate-700"><th className="py-1.5 pr-2 font-medium">Item</th><th className="px-2 text-right font-medium">Ordered</th><th className="px-2 text-right font-medium">Sent</th><th className="pl-2 text-right font-medium">Left</th></tr></thead>
            <tbody>{o.lines.map((l, i) => <tr key={i} className="border-b border-slate-100 last:border-0 dark:border-slate-800"><td className="py-2 pr-2">{l.name}</td><td className="num px-2 text-right">{l.qty}</td><td className="num px-2 text-right">{l.sent}</td><td className={cx('num pl-2 text-right', l.pending > 0 && o.status !== 'cancelled' && 'font-semibold', o.late && l.pending > 0 && 'text-alert dark:text-red-400')}>{l.pending}</td></tr>)}</tbody>
          </table>
        </section>
        <section className="card h-fit p-4">
          <h2 className="text-[13px] font-semibold text-slate-500 dark:text-slate-400">Payment</h2>
          <dl className="mt-1.5 text-[14px]">{([['Order total', m.total], ['Received', m.paid], ['Left to pay', m.left]] as const).map(([k, v]) => <div key={k} className="flex justify-between gap-3 py-0.5"><dt>{k}</dt><dd className="num">{money(v)}</dd></div>)}</dl>
          {m.due > 0
            ? <p className={cx('mt-2 rounded-lg p-2.5 text-[13.5px]', m.overdue ? 'bg-red-50 text-red-800 dark:bg-red-950/50 dark:text-red-200' : 'bg-slate-50 dark:bg-slate-800/60')}><span className="num font-semibold">{money(m.due)}</span> {m.why === 'Advance' ? 'advance is due' : `${m.overdue ? 'was' : 'is'} due ${m.why[0].toLowerCase()}${m.why.slice(1)}`}.</p>
            : <p className="mt-2 text-[13.5px] text-slate-600 dark:text-slate-300">{m.why}{/[.]$/.test(m.why) ? '' : '.'}</p>}
          {o.terms_label && <p className="mt-2 text-[12.5px] text-slate-500">Terms: {o.terms_label}</p>}
          {act && m.left > 0 && o.status !== 'cancelled' && <button className="btn mt-3 w-full justify-center py-2" onClick={() => setForm('pay')}><Banknote className="h-4 w-4" />Record a payment</button>}
        </section>
      </div>

      <section className="card mt-3 p-4">
        <div className="flex items-center justify-between gap-2"><h2 className="text-[13px] font-semibold text-slate-500 dark:text-slate-400">History</h2>
          {act && canUndo && <button className="btn" onClick={() => void run('undo', {}, 'Last entry crossed out')}><Undo2 className="h-3.5 w-3.5" />Undo the last entry</button>}</div>
        <ul className="mt-2 text-[14px]">
          <li className="flex gap-3 py-1.5"><span className="num w-24 shrink-0 text-[13px] text-slate-500">{fmtDate(o.created_at)}</span><span>Order started, promised for {fmtDate(o.first_promise)}{o.created_by_name && <span className="text-slate-500"> ({o.created_by_name})</span>}</span></li>
          {o.history.map((h) => (
            <li key={h.n} className="flex gap-3 border-t border-slate-100 py-1.5 dark:border-slate-800"><span className="num w-24 shrink-0 text-[13px] text-slate-500">{fmtDate(h.day)}</span>
              <span className="min-w-0 break-words"><span className={cx(h.undone && 'text-slate-400 line-through')}>{h.text}</span>{h.by && <span className="text-slate-500"> ({h.by})</span>}{h.undone && <span className="text-slate-500"> Undone{h.undone_by && ` by ${h.undone_by}`}</span>}</span></li>
          ))}
        </ul>
        {act && o.pending > 0 && <button className="mt-2 text-[13px] font-medium text-alert hover:underline dark:text-red-400" onClick={() => setForm('cancel')}>Cancel what is left</button>}
      </section>

      <DispatchForm o={o} open={form === 'dispatch'} onClose={close} run={run} />
      <PayForm o={o} open={form === 'pay'} onClose={close} run={run} />
      <DateForm open={form === 'date'} onClose={close} run={run} />
      <MessageSheet open={form === 'message'} onClose={close} name={o.account_name} message={o.message} />
      <ConfirmDialog open={form === 'cancel'} title="Cancel what is left on this order?" body={`${items(o.pending)} will not be sent. What was already sent and paid stays on file.`} danger needReason confirmLabel="Cancel the rest"
        onConfirm={async (reason) => { await run('cancel', { reason }, 'The rest is cancelled') }} onClose={close} />
    </div>
  )
}

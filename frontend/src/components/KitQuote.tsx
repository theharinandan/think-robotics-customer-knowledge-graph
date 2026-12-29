import { useEffect, useMemo, useState } from 'react'
import { AlertTriangle, Loader2, PackagePlus } from 'lucide-react'
import { bumpData, post, useApi } from '../lib/api'
import { useAuth } from '../lib/auth'
import { inr } from '../lib/format'
import { useRouter } from '../lib/router'
import type { Machine } from '../lib/site'
import { useUi } from '../lib/ui-store'
import { ErrorBox, Loading, Modal } from './ui'

interface Options { delivery_state: string | null; gstins: { gstin: string; state_code: string; state: string }[]; contacts: string[]; states: { code: string; name: string }[] }
export interface QuoteTotals { gross: number; discount: number; taxable: number; split: string; cgst: number; sgst: number; igst: number; tax: number; total: number; why: string }
interface Preview { totals: QuoteTotals; needs_approval: boolean; approval_above: number; warnings: string[] }

/** One tap: the missing parts of the machine become a GST quote. Every number can be changed before it is saved. */
export function KitQuote({ r }: { r: Machine }) {
  const { can } = useAuth()
  const { toast } = useUi()
  const { navigate } = useRouter()
  const [open, setOpen] = useState(false)
  const gap = useMemo(() => r.parts.filter((p) => p.state === 'missing' && p.sku), [r])
  const [lines, setLines] = useState<{ sku: string; name: string; price: number; qty: number; on: boolean }[]>([])
  const [discount, setDiscount] = useState(0)
  const [state, setState] = useState('')
  const { data: o } = useApi<Options>(open ? `/api/quotes/options/${r.account_id}` : null)
  const [pre, setPre] = useState<Preview | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  useEffect(() => { if (open) { setLines(gap.map((p) => ({ sku: p.sku!, name: p.products[0], price: p.price ?? 0, qty: p.qty, on: true }))); setDiscount(0); setErr(null); setPre(null) } }, [open, gap])
  useEffect(() => { if (o) setState(o.delivery_state ?? o.gstins[0]?.state_code ?? '29') }, [o])
  const gstin = o?.gstins.find((g) => g.state_code === state)?.gstin ?? o?.gstins[0]?.gstin ?? null
  const used = lines.filter((l) => l.on && l.qty >= 1)
  const body = JSON.stringify({ account_id: r.account_id, lines: used.map((l) => ({ sku: l.sku, qty: l.qty, discount })), delivery_state: state, gstin, contact: o?.contacts[0] ?? null, note: `Completes ${r.a}: ${used.map((l) => l.name).join(', ')}`.slice(0, 900) })
  useEffect(() => {
    if (!open || !state || !used.length) { setPre(null); return }
    let live = true
    const t = setTimeout(() => { post<Preview>('/api/quotes/preview', JSON.parse(body)).then((p) => { if (live) { setPre(p); setErr(null) } }).catch((e: Error) => { if (live) setErr(e.message) }) }, 200)
    return () => { live = false; clearTimeout(t) }
  }, [open, body]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!gap.length) return null
  const save = async () => { setBusy(true); try { const q = await post<{ id: number; quote_no: string }>('/api/quotes', JSON.parse(body)); bumpData(); toast(`Quote ${q.quote_no} is ready`); navigate(`/quotes/${q.id}`) } catch (e) { setErr((e as Error).message) } finally { setBusy(false) } }
  const set = (i: number, c: Partial<(typeof lines)[0]>) => setLines(lines.map((l, j) => (j === i ? { ...l, ...c } : l)))
  return (
    <>
      <button className="btn-glow" onClick={() => setOpen(true)}><PackagePlus className="h-4 w-4" />Complete this robot</button>
      <Modal wide open={open} title={`Quote for ${r.account}`} onClose={() => setOpen(false)} footer={<><button className="btn" onClick={() => setOpen(false)}>Cancel</button><button className="btn-primary" disabled={busy || !pre || !can('signals:act')} onClick={save}>{busy && <Loader2 className="h-4 w-4 animate-spin" />}Save the quote</button></>}>
        {!o ? <Loading label="Preparing the quote" /> : <div className="text-[15px]">
          <p className="text-slate-600">The missing parts for about {r.units === 1 ? 'one machine' : `${r.units} machines`}. Change anything before you save it.</p>
          <ul className="mt-3 divide-y divide-slate-100 border-y border-hairline">{lines.map((l, i) => (
            <li key={l.sku} className="flex flex-wrap items-center gap-x-3 gap-y-2 py-2.5"><label className="flex min-w-0 flex-1 basis-56 items-center gap-2.5"><input type="checkbox" className="h-4.5 w-4.5 shrink-0 accent-[var(--color-cobalt)]" checked={l.on} onChange={(e) => set(i, { on: e.target.checked })} /><span className="font-medium">{l.name}</span></label>
              <input type="number" min={1} max={100000} aria-label={`Pieces of ${l.name}`} className="input num !w-20 !py-1.5" value={l.qty || ''} onChange={(e) => set(i, { qty: Math.floor(Number(e.target.value)) })} /><span className="num w-32 text-right text-slate-600">× {inr(l.price, false)}</span></li>))}</ul>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            <label className="block text-[14px]"><span className="mb-1 block text-slate-600">Discount, %</span><input type="number" min={0} max={90} className="input num" value={discount || ''} placeholder="0" onChange={(e) => setDiscount(Math.min(90, Math.max(0, Number(e.target.value))))} /></label>
            <label className="block text-[14px]"><span className="mb-1 block text-slate-600">Deliver to</span><select className="input" value={state} onChange={(e) => setState(e.target.value)}>{o.states.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}</select></label>
          </div>
          {err && <div className="mt-3"><ErrorBox error={err} /></div>}
          {pre && <div className="mt-4 rounded-lg bg-canvas p-4"><Totals t={pre.totals} />
            {pre.needs_approval && <p className="mt-2 flex gap-1.5 text-[14px] text-review"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />A discount above {pre.approval_above}% needs a manager's approval before it is sent.</p>}
            {pre.warnings.map((w) => <p key={w} className="mt-2 flex gap-1.5 text-[14px] text-review"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />{w}</p>)}</div>}
        </div>}
      </Modal>
    </>
  )
}

export function Totals({ t }: { t: QuoteTotals }) {
  const row = (k: string, v: number, strong?: boolean) => <div className={strong ? 'flex justify-between border-t border-slate-300 pt-2 text-[18px] font-semibold' : 'flex justify-between'}><dt>{k}</dt><dd className="num">{inr(v, false)}</dd></div>
  return <><dl className="space-y-1.5">{t.discount > 0 && <>{row('List price', t.gross)}{row('Discount', -t.discount)}</>}{row('Before tax', t.taxable)}{t.igst > 0 ? row('IGST', t.igst) : <>{row('CGST', t.cgst)}{row('SGST', t.sgst)}</>}{row('Total', t.total, true)}</dl><p className="mt-1.5 text-[13.5px] text-slate-500">{t.why}</p></>
}

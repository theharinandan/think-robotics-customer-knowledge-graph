import { useState, type FormEvent } from 'react'
import { CheckCircle2, Download } from 'lucide-react'
import { Badge, ConfirmDialog, EvChip } from '../components/ui'
import { bumpData, post, useApi } from '../lib/api'
import { downloadText, fmtDate } from '../lib/format'
import { useUi } from '../lib/ui-store'

interface Found {
  identifier: string; kind: string; names: string[]; related: { kind: string; value: string; why: string }[]; accounts: { account_id: number; name: string }[]
  places: { place: string; count: number; items: { id: string; what: string[]; where: string; company: string | null }[] }[]; total: number; staff_user: boolean; erased_before: string | null; keeps: string[]
}
interface Receipt { receipt: string; rows_changed: number; visits_deleted: number; identifiers: number; remaining: number; verified: boolean; left_in_audit: number; at: string }

export default function Privacy() {
  const [q, setQ] = useState('')
  const [d, setD] = useState<Found | null>(null)
  const [r, setR] = useState<Receipt | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [ask, setAsk] = useState(false)
  const { toast } = useUi()
  const { data: log } = useApi<{ items: { at: string; by: string; receipt: string; rows_changed: number; remaining: number }[]; blocked: number }>('/api/privacy/log')
  const { data: sample } = useApi<{ contacts: { email: string }[] }>('/api/snapshot/1')
  const find = async (who: string) => { setErr(null); setR(null); setD(null); try { setD(await post<Found>('/api/privacy/find', { identifier: who })) } catch (e) { setErr((e as Error).message) } }
  const submit = (e: FormEvent) => { e.preventDefault(); void find(q) }
  const erase = async (reason: string) => {
    if (!d) return
    try { setR(await post<Receipt>('/api/privacy/erase', { identifier: d.identifier, reason })); setD(null); setQ(''); bumpData() } catch (e) { toast((e as Error).message, 'err') }
  }
  const eg = sample?.contacts[0]?.email
  return (
    <div className="mx-auto max-w-3xl">
      <h1 className="text-[24px] font-semibold tracking-tight">Find or delete a person</h1>
      <p className="mt-1 text-[14.5px] text-slate-600 dark:text-slate-300">For requests under the Digital Personal Data Protection Act 2023. Finds one person in every table, removes them, then searches again to prove it.</p>
      <form onSubmit={submit} className="mt-4 flex gap-2"><input value={q} onChange={(e) => setQ(e.target.value)} aria-label="E-mail or phone number" placeholder="Their e-mail or phone number" className="input h-11 text-[16px]" /><button className="btn-primary px-4" disabled={!q.trim()}>Find</button></form>
      {eg && !d && !r && <button className="mt-2 text-[13.5px] text-cobalt hover:underline dark:text-blue-300" onClick={() => { setQ(eg); void find(eg) }}>Try with {eg}</button>}
      {err && <p className="mt-3 text-[14px] text-alert">{err}</p>}
      {r && (
        <div className="card mt-5 p-4" role="status">
          <div className="flex items-center gap-2 text-[17px] font-semibold">{r.verified && <CheckCircle2 className="h-5 w-5 text-verified" />}{r.verified ? 'Deleted, and checked' : `${r.remaining} mentions are still there`}</div>
          <p className="mt-1.5 text-[14px]">{r.rows_changed} rows changed, {r.visits_deleted} website visit{r.visits_deleted === 1 ? '' : 's'} deleted. A second search of every table found {r.remaining}. {r.left_in_audit > 0 ? `${r.left_in_audit} older audit entries still mention them, because the audit log cannot be edited.` : 'The audit log holds no trace of who it was.'}</p>
          <p className="mt-1.5 text-[14px]">If a later import contains {r.identifiers === 1 ? 'this address' : `any of these ${r.identifiers} addresses`}, the personal details will be dropped on arrival.</p>
          <p className="mt-2 text-[13px] text-slate-500">Receipt <span className="num">{r.receipt}</span>, {fmtDate(r.at)}</p>
        </div>
      )}
      {d && (
        <div className="mt-5 space-y-3">
          {d.erased_before && <p className="text-[14px]">This person was deleted on {fmtDate(d.erased_before)}.</p>}
          {d.total === 0 ? <p className="text-[15px] font-medium">Nothing is stored about {d.identifier}.</p> : (
            <>
              <h2 className="text-[17px] font-semibold">{d.names[0] ?? d.identifier} appears in {d.total} places</h2>
              {d.accounts.length > 0 && <p className="text-[14px] text-slate-600 dark:text-slate-300">Linked to {d.accounts.map((a) => a.name).join(', ')}</p>}
              {d.related.length > 0 && <p className="text-[14px] text-slate-600 dark:text-slate-300">Will also remove: {d.related.map((x) => x.value).join(', ')} (same name at the same company).</p>}
              <div className="card divide-y divide-hairline dark:divide-slate-800">{d.places.map((p) => (
                <div key={p.place} className="p-3.5"><div className="flex justify-between text-[14px] font-medium"><span>{p.place}</span><span className="num">{p.count}</span></div>
                  {p.place === 'Source records' && <ul className="mt-1.5 space-y-1">{p.items.slice(0, 12).map((i) => <li key={i.id} className="flex flex-wrap items-center gap-1.5 text-[13px] text-slate-600 dark:text-slate-300"><EvChip id={i.id} />{i.where}: {i.what.join(', ')}</li>)}</ul>}
                </div>
              ))}</div>
              <div className="rounded-xl bg-slate-100 p-3.5 text-[13.5px] dark:bg-slate-800/60"><span className="font-medium">Stays:</span> {d.keeps.join('; ')}.</div>
              {d.staff_user ? <Badge tone="review">This is a SUTRA user. Disable the user first.</Badge> : (
                <div className="flex flex-wrap gap-2"><button className="btn-primary !bg-alert px-4 py-2" onClick={() => setAsk(true)}>Delete this person</button><button className="btn py-2" onClick={() => downloadText('person-data.json', JSON.stringify(d, null, 2), 'application/json')}><Download className="h-4 w-4" />Download what we hold</button></div>
              )}
            </>
          )}
        </div>
      )}
      {log && log.items.length > 0 && <div className="mt-8"><h2 className="text-[14px] font-semibold">Past deletions</h2><ul className="mt-2 space-y-1 text-[13.5px] text-slate-600 dark:text-slate-300">{log.items.map((l) => <li key={l.receipt + l.at}><span className="num">{l.receipt}</span> on {fmtDate(l.at)} by {l.by}: {l.rows_changed} rows, {l.remaining} left</li>)}</ul></div>}
      <ConfirmDialog open={ask} danger needReason title="Delete this person's data?" confirmLabel="Delete for good" body="This cannot be undone. Company invoices stay." onConfirm={erase} onClose={() => setAsk(false)} />
    </div>
  )
}

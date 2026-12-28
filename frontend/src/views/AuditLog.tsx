import { Fragment, useState } from 'react'
import { ShieldCheck, ShieldX } from 'lucide-react'
import { useApi } from '../lib/api'
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader, Pager } from '../components/ui'

interface AuditEvent { id: number; ts: string; user_email: string | null; action: string; entity_type: string | null; entity_id: string | null; before: unknown; after: unknown; reason: string | null; related: string[]; ip: string | null; hash: string }
interface Resp { items: AuditEvent[]; total: number; page: number; page_size: number; actions: string[] }

const TONE = (a: string): 'alert' | 'review' | 'verified' | 'cobalt' | 'slate' =>
  a.includes('failed') || a.includes('erased') || a.includes('rolled_back') || a.includes('revoked') ? 'alert'
    : a.startsWith('resolution') || a.startsWith('golden') ? 'review'
      : a.startsWith('auth') ? 'slate' : a.startsWith('import') || a.startsWith('ingest') ? 'cobalt' : 'verified'

function Json({ v }: { v: unknown }) {
  if (v === null || v === undefined) return <span className="text-slate-400">—</span>
  return <pre className="max-h-48 overflow-auto whitespace-pre-wrap break-all rounded bg-slate-50 p-2 text-[11px] dark:bg-slate-800">{JSON.stringify(v, null, 2)}</pre>
}

export default function AuditLog() {
  const [page, setPage] = useState(1)
  const [action, setAction] = useState('')
  const [user, setUser] = useState('')
  const [q, setQ] = useState('')
  const [since, setSince] = useState('')
  const [open, setOpen] = useState<number | null>(null)
  const params = new URLSearchParams({ page: String(page), page_size: '50' })
  if (action) params.set('action', action)
  if (user) params.set('user_email', user)
  if (q) params.set('q', q)
  if (since) params.set('since', `${since}T00:00:00Z`)
  const { data, error, loading } = useApi<Resp>(`/api/audit?${params}`)
  const verify = useApi<{ ok: boolean; checked: number; broken_at?: number }>('/api/audit/verify')
  return (
    <div>
      <PageHeader eyebrow="Governance" title="Audit Log" subtitle="Append-only history of sign-ins, imports, merges, splits, corrections, exports, configuration changes and deletions. Each event carries the hash of the previous one, so tampering is detectable."
        action={verify.data && (verify.data.ok
          ? <Badge tone="verified"><ShieldCheck className="h-3 w-3" />Chain intact · {verify.data.checked} events</Badge>
          : <Badge tone="alert"><ShieldX className="h-3 w-3" />Chain broken at event {verify.data.broken_at}</Badge>)} />
      <Card>
        <div className="mb-3 grid gap-2 md:grid-cols-4">
          <select className="input" value={action} onChange={(e) => { setAction(e.target.value); setPage(1) }} aria-label="Action">
            <option value="">All actions</option>{(data?.actions ?? []).map((a) => <option key={a} value={a}>{a}</option>)}</select>
          <input className="input" placeholder="User e-mail" value={user} onChange={(e) => { setUser(e.target.value); setPage(1) }} />
          <input className="input" placeholder="Search reason, record id…" value={q} onChange={(e) => { setQ(e.target.value); setPage(1) }} />
          <input className="input" type="date" value={since} onChange={(e) => { setSince(e.target.value); setPage(1) }} aria-label="Since" />
        </div>
        {error && <ErrorBox error={error} />}
        {loading && !data ? <Loading /> : (data?.items ?? []).length === 0 ? <Empty>No events match.</Empty> : (
          <div className="overflow-x-auto">
            <table className="w-full"><thead><tr><th className="table-head">Time (UTC)</th><th className="table-head">User</th><th className="table-head">Action</th><th className="table-head">Entity</th><th className="table-head">Reason</th><th className="table-head">IP</th></tr></thead>
              <tbody>{data!.items.map((e) => (
                <Fragment key={e.id}>
                  <tr className="cursor-pointer hover:bg-slate-50 dark:hover:bg-slate-900" onClick={() => setOpen(open === e.id ? null : e.id)}>
                    <td className="table-cell num whitespace-nowrap text-[12px]">{e.ts.replace('T', ' ').replace('Z', '')}</td>
                    <td className="table-cell text-[12px]">{e.user_email ?? 'system'}</td>
                    <td className="table-cell"><Badge tone={TONE(e.action)}>{e.action}</Badge></td>
                    <td className="table-cell num text-[12px]">{e.entity_type}{e.entity_id ? ` · ${e.entity_id}` : ''}</td>
                    <td className="table-cell max-w-[280px] truncate text-[12px]">{e.reason ?? ''}</td>
                    <td className="table-cell num text-[11.5px] text-slate-500">{e.ip ?? ''}</td>
                  </tr>
                  {open === e.id && (
                    <tr><td colSpan={6} className="border-b border-hairline bg-slate-50/50 p-3 dark:border-slate-800 dark:bg-slate-900/40">
                      <div className="grid gap-3 md:grid-cols-2"><div><div className="eyebrow mb-1">Previous state</div><Json v={e.before} /></div><div><div className="eyebrow mb-1">New state</div><Json v={e.after} /></div></div>
                      {e.related.length > 0 && <div className="mt-2 text-[12px]"><span className="eyebrow">Related records </span><span className="num">{e.related.join(', ')}</span></div>}
                      <div className="num mt-2 truncate text-[10.5px] text-slate-400">hash {e.hash}</div>
                    </td></tr>
                  )}
                </Fragment>
              ))}</tbody></table>
          </div>
        )}
        <Pager page={page} total={data?.total ?? 0} pageSize={50} onPage={setPage} />
      </Card>
    </div>
  )
}

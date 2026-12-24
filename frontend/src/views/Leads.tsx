import { useState } from 'react'
import { ArrowUpRight, ClipboardCopy, Loader2, Mail, Rocket, Sparkles, X } from 'lucide-react'
import { bumpData, post, useApi, type Lead } from '../lib/api'
import { useAuth } from '../lib/auth'
import { fmtDate, inr } from '../lib/format'
import { Link, useRouter } from '../lib/router'
import { useUi } from '../lib/ui-store'
import { Badge, Card, ErrorBox, EvList, Kpi, Loading, PageHeader, cx } from '../components/ui'

interface LeadsResp { prospects: Lead[]; whitespace: Lead[]; summary: { net_new: number; whitespace: number; est_value: number } }
interface Outreach { subject: string; markdown: string; evidence: string[] }

const FACTOR_COLOR = ['bg-cobalt', 'bg-teal-500', 'bg-violet-500', 'bg-emerald-500']

function ScoreStack({ lead }: { lead: Lead }) {
  return (
    <div>
      <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
        {lead.breakdown.map((b, i) => <div key={b.factor} className={FACTOR_COLOR[i]} style={{ width: `${b.score}%` }} title={`${b.factor}: ${b.score}/${b.max}`} />)}
      </div>
      <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1">
        {lead.breakdown.map((b, i) => (
          <div key={b.factor} className="flex items-center justify-between gap-2 text-[11.5px]">
            <span className="flex items-center gap-1.5 text-slate-600 dark:text-slate-400"><span className={cx('h-2 w-2 rounded-sm', FACTOR_COLOR[i])} />{b.factor}</span>
            <span className="num text-slate-500">{b.score}/{b.max}</span>
          </div>
        ))}
      </div>
    </div>
  )
}

function LeadCard({ lead, onOutreach }: { lead: Lead; onOutreach: (l: Lead) => void }) {
  const { toast } = useUi()
  const { navigate } = useRouter()
  const [busy, setBusy] = useState(false)
  const { can } = useAuth()
  const promote = async () => {
    setBusy(true)
    try {
      const r = await post<{ account_id: number; name: string }>(`/api/leads/${lead.lead_id}/promote`, {})
      bumpData(); toast(`${r.name} promoted to the active graph`); navigate(`/briefs/${r.account_id}`)
    } catch (e) { toast((e as Error).message, 'err') } finally { setBusy(false) }
  }
  return (
    <div className="card flex flex-col p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5"><Badge tone={lead.type === 'Net-New Prospect' ? 'teal' : 'violet'}>{lead.type}</Badge>{lead.category && <Badge>{lead.category}</Badge>}</div>
          <h3 className="mt-1.5 truncate text-[14.5px] font-semibold">{lead.name}</h3>
          <div className="text-[12px] text-slate-500">{lead.vertical} · {lead.area}, {lead.city} <span className="num">{lead.pin}</span></div>
        </div>
        <div className="text-right"><div className="num text-[26px] font-semibold leading-none text-cobalt">{lead.score}</div><div className="text-[10.5px] uppercase tracking-wide text-slate-400">fit / 100</div></div>
      </div>
      <div className="mt-3"><ScoreStack lead={lead} /></div>
      {lead.triggers.length > 0 && (
        <ul className="mt-3 space-y-1">{lead.triggers.slice(0, 2).map((t) => (
          <li key={t.ev} className="flex items-start gap-1.5 text-[12px]"><Badge tone="teal">{t.kind}</Badge><span className="min-w-0 flex-1 text-slate-700 dark:text-slate-300">{t.title} <span className="text-slate-400">· {fmtDate(t.date)}</span></span><EvList ids={[t.ev]} /></li>
        ))}</ul>
      )}
      <div className="mt-3 rounded-lg bg-slate-50 px-3 py-2 dark:bg-slate-800/60">
        <div className="eyebrow mb-1 flex items-center gap-1"><Sparkles className="h-3 w-3" />Graph-native lookalike reasoning</div>
        <ul className="space-y-0.5">{lead.reasoning.map((r, i) => <li key={i} className="text-[12px] leading-snug text-slate-700 dark:text-slate-300">{r}</li>)}</ul>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[12px]"><span className="text-slate-500">Bundle:</span>{lead.recommended_bundle.map((b) => <Badge key={b.sku} mono>{b.sku}</Badge>)}<span className="num ml-auto font-semibold">{inr(lead.est_value)}</span></div>
      <div className="mt-1 text-[11.5px] text-slate-500">{lead.budget_note} · <EvList ids={lead.evidence} max={4} /></div>
      {lead.fact_status && <div className="mt-1 text-[11px] italic text-slate-400">{lead.fact_status}</div>}
      <div className="mt-auto flex flex-wrap gap-2 pt-3">
        {lead.promotable && can('accounts:edit')
          ? <button className="btn-primary" onClick={promote} disabled={busy}>{busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Rocket className="h-3.5 w-3.5" />}Promote Lead to Active Graph</button>
          : !lead.promotable && <Link to={`/briefs/${lead.account_id}`} className="btn-primary">Open Account Brief<ArrowUpRight className="h-3.5 w-3.5" /></Link>}
        <button className="btn" onClick={() => onOutreach(lead)}><Mail className="h-3.5 w-3.5" />Generate Cold Outreach Brief</button>
      </div>
    </div>
  )
}

function OutreachModal({ lead, onClose }: { lead: Lead; onClose: () => void }) {
  const { data, error } = useApi<Outreach>(`/api/leads/${lead.lead_id}/outreach`)
  const { toast } = useUi()
  return (
    <div className="fixed inset-0 z-[55] grid place-items-center bg-slate-900/30 p-4" onClick={onClose}>
      <div className="w-full max-w-2xl rounded-xl border border-hairline bg-white shadow-2xl dark:border-slate-700 dark:bg-slate-900" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between border-b border-hairline px-5 py-3 dark:border-slate-800"><div><div className="eyebrow">Cold outreach brief</div><div className="text-[14px] font-semibold">{lead.name}</div></div><button onClick={onClose} className="rounded p-1 text-slate-400 hover:bg-slate-100 dark:hover:bg-slate-800" aria-label="Close"><X className="h-4 w-4" /></button></div>
        <div className="max-h-[60vh] overflow-y-auto px-5 py-4">
          {error ? <ErrorBox error={error} /> : !data ? <Loading label="Drafting outreach" /> : (
            <div className="space-y-3">
              <pre className="whitespace-pre-wrap font-sans text-[13px] leading-relaxed text-ink dark:text-slate-200">{data.markdown}</pre>
              <div className="flex items-center gap-2 border-t border-hairline pt-3 text-[12px] dark:border-slate-800"><span className="text-slate-500">Citations:</span><EvList ids={data.evidence} max={8} /></div>
            </div>
          )}
        </div>
        <div className="flex justify-end gap-2 border-t border-hairline px-5 py-3 dark:border-slate-800">
          <button className="btn" onClick={async () => { if (!data) return; try { await navigator.clipboard.writeText(data.markdown); toast('Outreach copied') } catch { toast('Clipboard unavailable in this browser', 'warn') } }}><ClipboardCopy className="h-3.5 w-3.5" />Copy</button>
          <button className="btn-primary" onClick={onClose}>Done</button>
        </div>
      </div>
    </div>
  )
}

export default function Leads() {
  const { data, error, loading } = useApi<LeadsResp>('/api/leads/discover')
  const [tab, setTab] = useState<'prospects' | 'whitespace'>('prospects')
  const [outreach, setOutreach] = useState<Lead | null>(null)
  if (error) return <ErrorBox error={error} />
  if (loading && !data) return <Loading label="Scoring leads against the graph" />
  if (!data) return null
  const list = tab === 'prospects' ? data.prospects : data.whitespace
  return (
    <div>
      <PageHeader eyebrow="Workflow 3" title="Lead Discovery" subtitle="Net-new prospects from public signals (funding, grants, tenders, ROS2/Isaac hiring, launches) plus expansion whitespace from corridor lookalikes. Every score breaks down into four explainable factors." />
      <div className="grid grid-cols-3 gap-3">
        <Kpi label="Net-New Prospects" value={data.summary.net_new} tone="cobalt" />
        <Kpi label="Expansion Whitespace" value={data.summary.whitespace} />
        <Kpi label="Est. Opportunity" value={inr(data.summary.est_value)} tone="verified" />
      </div>
      <div className="mt-4 flex gap-1 rounded-lg border border-hairline bg-white p-1 dark:border-slate-700 dark:bg-slate-900" style={{ width: 'fit-content' }}>
        {(['prospects', 'whitespace'] as const).map((t) => (
          <button key={t} onClick={() => setTab(t)} className={cx('rounded-md px-3 py-1.5 text-[12.5px] font-medium', tab === t ? 'bg-ink text-white dark:bg-blue-600' : 'text-slate-600 hover:text-ink dark:text-slate-400')}>
            {t === 'prospects' ? `Net-New Prospects (${data.prospects.length})` : `Expansion Whitespace (${data.whitespace.length})`}
          </button>
        ))}
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-2 2xl:grid-cols-3">
        {list.map((l) => <LeadCard key={l.lead_id} lead={l} onOutreach={setOutreach} />)}
      </div>
      {list.length === 0 && <Card><div className="text-[13px] text-slate-500">All prospects have been promoted — reset the demo to restore them.</div></Card>}
      {outreach && <OutreachModal lead={outreach} onClose={() => setOutreach(null)} />}
    </div>
  )
}

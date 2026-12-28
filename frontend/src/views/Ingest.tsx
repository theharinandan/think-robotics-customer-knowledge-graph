import { useState } from 'react'
import { ArrowRight, BadgeCheck, FlaskConical, GitBranch, Loader2, Network, Play, ShieldX, Upload, Zap } from 'lucide-react'
import { bumpData, post, useApi, type Metrics, type Pair, type Signal } from '../lib/api'
import { inr, pct } from '../lib/format'
import { Link } from '../lib/router'
import { useUi } from '../lib/ui-store'
import { Badge, Card, ErrorBox, EvChip, EvList, Loading, PageHeader, SourceTag, UrgencyBadge, cx } from '../components/ui'

interface Preset { id: string; title: string; description: string; records: Record<string, unknown>[] }
interface IngestResult {
  ingested: { record_id: string; ev: string; source: string; name: string; gstin_check: { gstin: string; valid: boolean; errors: string[]; state_name: string | null; pan: string | null } | null
    account_id: number; account_name: string; account_kind: string; merged_into_existing: boolean; existing_records_in_cluster: number; new_gstin_branch: boolean; links: Pair[] }[]
  metrics_before: Metrics; metrics_after: Metrics; signals_fired: Signal[]; affected_accounts: number[]
}

const SAMPLE_CSV = `source,name,gstin,email,phone,city,state_code,pin,payload.rfq_no,payload.status
WEB_RFQ,Neo Autonomy Labs,29AAACN1234B1ZX,buyer@neoautonomy.in,+91 98860 11223,Bengaluru,29,560103,RFQ-LIVE-1,Open`

const ICONS: Record<string, typeof GitBranch> = { multi_state_pan: GitBranch, freemail_trap: ShieldX, funding_hiring: Zap }

function Delta({ label, a, b, fmt = (v: number) => String(v), good = 'up' }: { label: string; a: number; b: number; fmt?: (v: number) => string; good?: 'up' | 'down' | 'zero' }) {
  const changed = a !== b
  const ok = good === 'zero' ? b === 0 : good === 'up' ? b >= a : b <= a
  return (
    <div className="rounded-lg border border-hairline px-3 py-2 dark:border-slate-700">
      <div className="eyebrow">{label}</div>
      <div className="mt-1 flex items-center gap-1.5 font-mono text-[13px] tabular-nums"><span className="text-slate-400">{fmt(a)}</span><ArrowRight className="h-3 w-3 text-slate-300" /><span className={cx('font-semibold', changed ? (ok ? 'text-verified' : 'text-alert') : 'text-ink dark:text-slate-100')}>{fmt(b)}</span></div>
    </div>
  )
}

export default function Ingest() {
  const presets = useApi<{ presets: Preset[] }>('/api/ingest/presets')
  const { toast } = useUi()
  const [mode, setMode] = useState<'json' | 'csv'>('json')
  const [text, setText] = useState('')
  const [busy, setBusy] = useState<string | null>(null)
  const [res, setRes] = useState<IngestResult | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [active, setActive] = useState<string | null>(null)

  const send = async (body: Record<string, unknown>, key: string) => {
    setBusy(key); setErr(null)
    try {
      const r = await post<IngestResult>('/api/ingest', body)
      setRes(r); bumpData()
      toast(`${r.ingested.length} record(s) validated, resolved and merged into the graph`)
    } catch (e) { setErr((e as Error).message) } finally { setBusy(null) }
  }
  const runPreset = (p: Preset) => { setActive(p.id); setText(JSON.stringify(p.records, null, 2)); setMode('json'); void send({ preset: p.id }, p.id) }
  const runCustom = () => {
    setActive(null)
    if (mode === 'csv') { void send({ csv: text }, 'custom'); return }
    try {
      const parsed: unknown = JSON.parse(text)
      const records = Array.isArray(parsed) ? parsed : (parsed as { records?: unknown[] }).records ?? [parsed]
      void send({ records }, 'custom')
    } catch (e) { setErr(`Invalid JSON: ${(e as Error).message}`) }
  }

  return (
    <div>
      <PageHeader title="Live data test" subtitle="Add a new record and watch it get checked, matched to a customer and added to the graph. An administrator can undo everything with Reset demo in the top bar." />
      <div className="grid gap-3 md:grid-cols-3">
        {presets.error && <ErrorBox error={presets.error} />}
        {(presets.data?.presets ?? []).map((p, i) => {
          const Icon = ICONS[p.id] ?? FlaskConical
          return (
            <button key={p.id} onClick={() => runPreset(p)} disabled={!!busy}
              className={cx('card group p-4 text-left transition hover:-translate-y-px hover:border-blue-200 hover:shadow-md', active === p.id && 'border-cobalt ring-2 ring-cobalt/15')}>
              <div className="flex items-center justify-between"><span className="grid h-8 w-8 place-items-center rounded-lg bg-blue-50 text-cobalt dark:bg-blue-950/60"><Icon className="h-4 w-4" /></span><span className="font-mono text-[11px] text-slate-400">PRESET {i + 1}</span></div>
              <div className="mt-2.5 text-[13.5px] font-semibold">{p.title}</div>
              <p className="mt-1 text-[12px] leading-snug text-slate-500 dark:text-slate-400">{p.description}</p>
              <div className="mt-3 inline-flex items-center gap-1.5 text-[12px] font-medium text-cobalt">{busy === p.id ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}Run live</div>
            </button>
          )
        })}
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-[1fr_1.35fr]">
        <Card title="Paste raw records" eyebrow="JSON array or CSV"
          action={<div className="flex rounded-lg border border-hairline p-0.5 dark:border-slate-700">{(['json', 'csv'] as const).map((m) => <button key={m} onClick={() => { setMode(m); if (m === 'csv' && !text.trim().startsWith('source')) setText(SAMPLE_CSV) }} className={cx('rounded-md px-2.5 py-0.5 text-[12px] font-medium uppercase', mode === m ? 'bg-ink text-white dark:bg-blue-600' : 'text-slate-500')}>{m}</button>)}</div>}>
          <textarea value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} rows={16}
            className="input resize-y font-mono text-[11.5px] leading-relaxed" aria-label="Raw records"
            placeholder={mode === 'json' ? '[{"source": "WEB_RFQ", "name": "Acme Robotics", "gstin": "27...", "email": "buyer@acme.in", "city": "Pune", "state_code": "27", "pin": "411026", "payload": {}}]' : SAMPLE_CSV} />
          <div className="mt-3 flex items-center justify-between gap-2">
            <span className="text-[11.5px] text-slate-500">Sources: ERP_GST_INVOICE · CRM_MASTER · SUPPORT_TICKET · WEB_RFQ · PUBLIC_EVIDENCE</span>
            <button className="btn-primary" onClick={runCustom} disabled={!!busy || !text.trim()}>{busy === 'custom' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}Ingest & resolve</button>
          </div>
          {err && <div className="mt-3"><ErrorBox error={err} /></div>}
        </Card>

        <Card title="Pipeline result" eyebrow="Validation · resolution · graph mutation · signals">
          {busy ? <Loading label="Validating, resolving and rebuilding the graph" /> : !res ? (
            <div className="grid h-full min-h-[300px] place-items-center text-center text-[13px] text-slate-400"><div><FlaskConical className="mx-auto mb-2 h-6 w-6" />Run a preset or ingest your own records to see the live pipeline trace.</div></div>
          ) : (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                <Delta label="Accounts" a={res.metrics_before.resolved_accounts} b={res.metrics_after.resolved_accounts} good="down" />
                <Delta label="Raw records" a={res.metrics_before.raw_records} b={res.metrics_after.raw_records} />
                <Delta label="Over-merged" a={res.metrics_before.over_merged_clusters} b={res.metrics_after.over_merged_clusters} good="zero" />
                <Delta label="Precision" a={res.metrics_before.pairwise_precision} b={res.metrics_after.pairwise_precision} fmt={(v) => pct(v)} />
              </div>
              <ul className="space-y-3">{res.ingested.map((r) => (
                <li key={r.record_id} className="rounded-xl border border-hairline p-3 dark:border-slate-700">
                  <div className="flex flex-wrap items-center gap-1.5"><SourceTag source={r.source} /><EvChip id={r.ev} /><span className="text-[13px] font-semibold">{r.name}</span></div>
                  {r.gstin_check && (
                    <div className={cx('mt-2 flex flex-wrap items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px]', r.gstin_check.valid ? 'bg-emerald-50 text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-300' : 'bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-300')}>
                      {r.gstin_check.valid ? <BadgeCheck className="h-3.5 w-3.5" /> : <ShieldX className="h-3.5 w-3.5" />}
                      <span className="num">{r.gstin_check.gstin}</span>
                      {r.gstin_check.valid ? <span>Mod-36 verified · {r.gstin_check.state_name} · PAN <span className="num">{r.gstin_check.pan}</span></span> : <span className="num">{r.gstin_check.errors.join(' · ')}</span>}
                    </div>
                  )}
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-[12.5px]">
                    <span className="text-slate-500">Resolved to</span>
                    <Link to={r.account_kind === 'account' ? `/briefs/${r.account_id}` : '/resolution'} className="font-semibold text-cobalt hover:underline">{r.account_name}</Link>
                    {r.merged_into_existing ? <Badge tone="verified">Merged with {r.existing_records_in_cluster} existing records</Badge> : <Badge tone="review">New cluster</Badge>}
                    {r.new_gstin_branch && <Badge tone="cobalt"><GitBranch className="h-3 w-3" />New GSTIN_BRANCH node</Badge>}
                  </div>
                  {r.links.length > 0 && (
                    <ul className="mt-2 space-y-1">{r.links.map((l) => {
                      const other = l.rec_a === r.record_id ? l.rec_b : l.rec_a
                      return (
                        <li key={`${l.rec_a}-${l.rec_b}`} className="flex flex-wrap items-center gap-1.5 text-[11.5px]">
                          <Badge tone={l.score === 0 ? 'alert' : l.band === 'auto' ? 'verified' : 'review'} mono>{l.score.toFixed(2)}</Badge><EvChip id={other} />
                          <span className="text-slate-500">{l.reasons.filter((x) => x.signal !== 'GUARD_NOTE').map((x) => x.signal.replace(/_/g, ' ').toLowerCase()).join(' + ')}</span>
                        </li>
                      )
                    })}</ul>
                  )}
                  {r.account_kind === 'account' && <Link to={`/graph?account=${r.account_id}`} className="mt-2 inline-flex items-center gap-1 text-[12px] font-medium text-cobalt hover:underline"><Network className="h-3.5 w-3.5" />See mutated ego-graph</Link>}
                </li>
              ))}</ul>
              <div>
                <div className="eyebrow mb-1.5 flex items-center gap-1"><Zap className="h-3 w-3" />Next-Need signals fired ({res.signals_fired.length})</div>
                {res.signals_fired.length === 0 ? <div className="text-[12.5px] text-slate-500">No new signals for the affected accounts.</div> : (
                  <ul className="space-y-2">{res.signals_fired.map((s) => (
                    <li key={s.id} className="rounded-lg border border-amber-200 bg-amber-50/50 px-3 py-2 dark:border-amber-900 dark:bg-amber-950/20">
                      <div className="flex flex-wrap items-center gap-2 text-[12.5px]"><Badge tone="cobalt">{s.title}</Badge><Link to={`/briefs/${s.account_id}`} className="font-semibold hover:text-cobalt">{s.account_name}</Link><UrgencyBadge urgency={s.urgency} /><span className="num ml-auto font-semibold">{inr(s.est_value)}</span></div>
                      <div className="mt-1 text-[12px] text-slate-600 dark:text-slate-400">{s.recommended.map((x) => x.name.split(' (')[0]).join(' + ')} <EvList ids={s.trigger_evidence} max={4} /></div>
                    </li>
                  ))}</ul>
                )}
              </div>
            </div>
          )}
        </Card>
      </div>
    </div>
  )
}

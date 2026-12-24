import { useEffect, useState } from 'react'
import { Eraser, FlaskConical, Save, Trash2 } from 'lucide-react'
import { bumpData, post, put, useApi } from '../lib/api'
import { useUi } from '../lib/ui-store'
import { fmtDate } from '../lib/format'
import { Badge, Card, ConfirmDialog, ErrorBox, Loading, PageHeader } from '../components/ui'

interface SettingsResp {
  environment: string; database: string; demo_mode: boolean; session_hours: number; cookie_secure: boolean; cors_origins: string[]
  rate_limit_per_minute: number; max_upload_mb: number; max_import_rows: number
  retention: { raw_days: number | null; webhook_days: number; session_days: number; last_run: string | null }
  pii_masked_roles: string[]; gst_provider_configured: boolean; smtp_configured: boolean; background_jobs: boolean; note: string
}
interface ErConfigResp { active: Record<string, number>; defaults: Record<string, number>; bounds: Record<string, [number, number]> }
interface EvalSide {
  config: Record<string, number>; auto_pairs: number; review_pairs: number; note: string
  synthetic_ground_truth: { pairwise_precision: number; pairwise_recall: number; pairwise_f1: number; negative_trap_checks: { checked: number; violations: number } } | null
  reviewer_decisions: { decisions: number; precision: number | null; recall: number | null; false_merge: number; missed_match: number }
}

const LABELS: Record<string, string> = {
  w_gstin: 'Exact valid GSTIN', w_pan: 'Shared PAN (different GSTIN)', w_domain: 'Corporate e-mail domain', w_name: 'Name similarity (max)',
  w_email: 'Same personal e-mail', w_shared_domain: 'Domain shared by several companies', w_other_business: 'Penalty: different business word', w_phone: 'Phone', w_geo: 'City + PIN', auto_merge: 'Auto-merge at or above', review_min: 'Send to review at or above',
  bridge_prune_below: 'Prune weak bridges below', name_min_similarity: 'Minimum name similarity',
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return <div className="flex items-start justify-between gap-4 border-b border-hairline py-2 text-[13px] last:border-0 dark:border-slate-800"><span className="text-slate-500">{k}</span><span className="text-right font-medium">{v}</span></div>
}
const yes = (b: boolean, on = 'Configured', off = 'Not configured') => <Badge tone={b ? 'verified' : 'slate'}>{b ? on : off}</Badge>
const pct = (n: number | null | undefined) => (n === null || n === undefined ? '—' : `${(n * 100).toFixed(1)}%`)

export default function SystemSettings() {
  const { data, error, loading, reload } = useApi<SettingsResp>('/api/admin/settings')
  const er = useApi<ErConfigResp>('/api/admin/er-config')
  const { toast } = useUi()
  const [draft, setDraft] = useState<Record<string, number>>({})
  const [evalRes, setEvalRes] = useState<{ current: EvalSide; proposed: EvalSide } | null>(null)
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState<'apply' | 'purge' | 'erase' | null>(null)
  const [eraseId, setEraseId] = useState('')

  useEffect(() => { if (er.data) setDraft(er.data.active) }, [er.data])

  if (error) return <ErrorBox error={error} />
  if ((loading && !data) || !data) return <Loading />

  const changed = er.data ? Object.keys(draft).filter((k) => draft[k] !== er.data!.active[k]) : []
  const evaluate = async () => {
    setBusy(true)
    try { setEvalRes(await post('/api/admin/er-config/evaluate', { config: draft })) } catch (e) { toast((e as Error).message, 'err') } finally { setBusy(false) }
  }
  const apply = async (reason: string) => {
    try { await put('/api/admin/er-config', { config: draft, reason }); toast('Matching configuration applied and graph rebuilt'); setEvalRes(null); er.reload(); bumpData() }
    catch (e) { toast((e as Error).message, 'err'); throw e }
  }
  const purge = async () => {
    try { const r = await post<Record<string, number>>('/api/admin/retention/purge', {}); toast(`Purged: ${Object.entries(r).map(([k, v]) => `${k} ${v}`).join(', ')}`); reload() }
    catch (e) { toast((e as Error).message, 'err'); throw e }
  }
  const erase = async (reason: string) => {
    try { const r = await post<{ erased_records: number }>(`/api/admin/accounts/${Number(eraseId)}/erase`, { reason }); toast(`Erased ${r.erased_records} source records`); setEraseId(''); bumpData() }
    catch (e) { toast((e as Error).message, 'err'); throw e }
  }

  return (
    <div className="space-y-4">
      <PageHeader title="System settings" subtitle={data.note} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Runtime">
          <Row k="Environment" v={<Badge tone={data.environment === 'production' ? 'verified' : 'review'}>{data.environment}</Badge>} />
          <Row k="Database" v={data.database === 'postgresql' ? 'PostgreSQL' : 'SQLite (development only)'} />
          <Row k="Demo mode" v={data.demo_mode ? <Badge tone="review">On: synthetic data and demo users</Badge> : <Badge tone="verified">Off</Badge>} />
          <Row k="Background jobs" v={yes(data.background_jobs, 'Running', 'Off')} />
          <Row k="Session lifetime" v={`${data.session_hours} h`} />
          <Row k="Secure cookies" v={yes(data.cookie_secure, 'HTTPS only', 'Off (local HTTP)')} />
          <Row k="Allowed CORS origins" v={data.cors_origins.length ? data.cors_origins.join(', ') : 'Same origin only'} />
          <Row k="Rate limit" v={`${data.rate_limit_per_minute} requests / min / client`} />
          <Row k="Upload limit" v={`${data.max_upload_mb} MB, ${data.max_import_rows.toLocaleString()} rows`} />
        </Card>
        <Card title="External services">
          <Row k="GST registration lookup (GSP)" v={yes(data.gst_provider_configured, 'Configured', 'Unavailable: no credentials')} />
          <Row k="Outgoing e-mail (password resets)" v={yes(data.smtp_configured, 'Configured', 'Not configured: reset links are logged')} />
          <Row k="PII masked for roles" v={data.pii_masked_roles.join(', ') || 'None'} />
          <p className="mt-3 text-[12px] text-slate-500">GSTINs are checked offline for format and checksum. Registration status is only shown as verified when a licensed GST Suvidha Provider is configured; the GST portal is never scraped.</p>
        </Card>
      </div>

      <Card title="Entity-resolution calibration" eyebrow="Matching weights and thresholds"
        action={<>
          <button className="btn" onClick={() => er.data && setDraft(er.data.defaults)}>Defaults</button>
          <button className="btn" disabled={busy} onClick={evaluate}><FlaskConical className="h-3.5 w-3.5" />Evaluate</button>
          <button className="btn-primary" disabled={!changed.length} onClick={() => setConfirm('apply')}><Save className="h-3.5 w-3.5" />Apply</button>
        </>}>
        {!er.data ? <Loading /> : (
          <>
            <div className="grid gap-x-6 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
              {Object.keys(er.data.defaults).map((k) => (
                <label key={k} className="block">
                  <span className="mb-1 flex justify-between text-[12px] text-slate-500"><span>{LABELS[k] ?? k}</span><span className="num font-medium text-ink dark:text-slate-200">{draft[k]?.toFixed(2)}</span></span>
                  <input type="range" min={0} max={1} step={0.01} value={draft[k] ?? 0} aria-label={LABELS[k] ?? k}
                    onChange={(e) => setDraft({ ...draft, [k]: Number(e.target.value) })} className="w-full accent-cobalt" />
                </label>
              ))}
            </div>
            <p className="mt-3 text-[12px] text-slate-500">Safety rules do not change with these numbers: two different valid PANs never merge automatically, free-mail domains are never identity evidence, and conflicting GSTIN evidence always goes to review.</p>
            {evalRes && (
              <div className="mt-4 overflow-x-auto">
                <table className="w-full"><thead><tr><th className="table-head">Measure</th><th className="table-head">Current</th><th className="table-head">Proposed</th></tr></thead>
                  <tbody>
                    {([
                      ['Pairs auto-merged', (s: EvalSide) => s.auto_pairs],
                      ['Pairs sent to review', (s: EvalSide) => s.review_pairs],
                      ['Synthetic F1', (s: EvalSide) => pct(s.synthetic_ground_truth?.pairwise_f1)],
                      ['Synthetic precision', (s: EvalSide) => pct(s.synthetic_ground_truth?.pairwise_precision)],
                      ['Synthetic recall', (s: EvalSide) => pct(s.synthetic_ground_truth?.pairwise_recall)],
                      ['Trap violations', (s: EvalSide) => s.synthetic_ground_truth?.negative_trap_checks.violations ?? '—'],
                      ['Reviewer decisions used', (s: EvalSide) => s.reviewer_decisions.decisions],
                      ['Agreement with reviewers (precision)', (s: EvalSide) => pct(s.reviewer_decisions.precision)],
                      ['Agreement with reviewers (recall)', (s: EvalSide) => pct(s.reviewer_decisions.recall)],
                    ] as [string, (s: EvalSide) => React.ReactNode][]).map(([label, f]) => (
                      <tr key={label}><td className="table-cell">{label}</td><td className="table-cell num">{f(evalRes.current)}</td><td className="table-cell num font-medium">{f(evalRes.proposed)}</td></tr>
                    ))}
                  </tbody></table>
                <p className="mt-2 text-[12px] text-slate-500">{evalRes.proposed.note}</p>
              </div>
            )}
          </>
        )}
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Data retention">
          <Row k="Raw source records" v={data.retention.raw_days ? `${data.retention.raw_days} days` : 'Kept'} />
          <Row k="Processed webhook payloads" v={`${data.retention.webhook_days} days`} />
          <Row k="Expired sessions" v={`${data.retention.session_days} days`} />
          <Row k="Last purge" v={data.retention.last_run ? fmtDate(data.retention.last_run) : 'Never'} />
          <button className="btn mt-3" onClick={() => setConfirm('purge')}><Trash2 className="h-3.5 w-3.5" />Run purge now</button>
        </Card>
        <Card title="Erase a customer's data">
          <p className="text-[13px] text-slate-600 dark:text-slate-300">Deletes every source record behind an account and scrubs its import rows. The audit log keeps only record ids and your reason. This cannot be undone.</p>
          <div className="mt-3 flex gap-2">
            <input className="input" inputMode="numeric" placeholder="Account id" value={eraseId} onChange={(e) => setEraseId(e.target.value.replace(/\D/g, ''))} aria-label="Account id to erase" />
            <button className="btn-primary !bg-alert hover:!bg-red-700" disabled={!eraseId} onClick={() => setConfirm('erase')}><Eraser className="h-3.5 w-3.5" />Erase</button>
          </div>
        </Card>
      </div>

      <ConfirmDialog open={confirm === 'apply'} title="Apply new matching configuration?" needReason confirmLabel="Apply and rebuild"
        body={`Changed: ${changed.map((k) => LABELS[k] ?? k).join(', ') || 'nothing'}. The graph is rebuilt immediately; reviewer decisions are kept.`}
        onConfirm={apply} onClose={() => setConfirm(null)} />
      <ConfirmDialog open={confirm === 'purge'} title="Run retention purge?" body="Expired sessions, reset tokens and old processed webhook payloads are deleted now." confirmLabel="Purge" danger
        onConfirm={purge} onClose={() => setConfirm(null)} />
      <ConfirmDialog open={confirm === 'erase'} title={`Erase account ${eraseId}?`} danger needReason confirmLabel="Erase permanently"
        body="All source records for this account are deleted. This cannot be undone." onConfirm={erase} onClose={() => setConfirm(null)} />
    </div>
  )
}
